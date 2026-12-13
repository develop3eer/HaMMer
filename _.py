#!/usr/bin/env python3
"""
============================================================
  HAMMER  -  Async HTTP Stress Tester  (Terminal UI Edition)
============================================================
  Beautiful interactive TUI for HTTP load testing.

  Features:
    * ASCII splash banner with gradient
    * Interactive prompt menu OR full CLI flags
    * Live multi-panel dashboard:
        - Main stats panel
        - Status code distribution with bar charts
        - Error type breakdown
        - Real-time ASCII latency histogram (rolling)
        - Sparkline RPS history
    * Percentile stats (p50/p90/p95/p99)
    * JSON + CSV reports
    * Graceful Ctrl+C
    * Ramp-up, rate limiting, POST/headers/auth

  WARNING: Use ONLY on systems you own or have explicit
           permission to test.
============================================================
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import math
import os
import re
import signal
import ssl
import statistics
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Optional

try:
    import aiohttp
except ImportError:
    print("Missing dependency: pip install aiohttp rich", file=sys.stderr)
    sys.exit(1)

try:
    from rich.align import Align
    from rich.console import Console, Group
    from rich.live import Live
    from rich.panel import Panel
    from rich.prompt import Confirm, IntPrompt, Prompt, FloatPrompt
    from rich.table import Table
    from rich.text import Text
    from rich import box
    from rich.rule import Rule
except ImportError:
    print("Missing dependency: pip install rich", file=sys.stderr)
    sys.exit(1)


console = Console()

# Folder for saved configs
CONFIG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "configs")


# --------------------------------------------------------------------------- #
#  Constants / Branding                                                       #
# --------------------------------------------------------------------------- #
BANNER = r"""
 _   _ _   _ _ __ ___   ___ _ __ ___  ___
| | | | | | | '_ ` _ \ / _ \ '__/ _ \/ __|
| |_| | |_| | | | | | |  __/ | | (_) \__ \
 \__, |\__,_|_| |_| |_|\___|_|  \___/|___/
 |___/
"""

VERSION = "v2.0  ·  Terminal UI Edition"

# Latency histogram buckets (ms)
LATENCY_BUCKETS_MS = [
    0, 50, 100, 150, 200, 300, 400, 500, 750, 1000, 1500, 2000, 3000,
    5000, 10000,
]
BAR_CHARS_FULL = "█"
BAR_CHARS_EMPTY = "░"


# --------------------------------------------------------------------------- #
#  Metrics                                                                    #
# --------------------------------------------------------------------------- #
@dataclass
class Metrics:
    latencies: list[float] = field(default_factory=list)
    status_codes: Counter = field(default_factory=Counter)
    error_types: Counter = field(default_factory=Counter)
    bytes_received: int = 0
    total_requests: int = 0
    success_requests: int = 0
    failed_requests: int = 0
    started_at: float = 0.0
    finished_at: float = 0.0

    # rolling windows for live views
    _recent: deque = field(default_factory=lambda: deque(maxlen=5000))
    _rps_history: deque = field(default_factory=lambda: deque(maxlen=120))
    _latency_history: deque = field(default_factory=lambda: deque(maxlen=120))

    def record_success(self, latency: float, status: int, size: int) -> None:
        self.latencies.append(latency)
        self.status_codes[status] += 1
        self.bytes_received += size
        self.total_requests += 1
        self.success_requests += 1
        now = time.perf_counter()
        self._recent.append(now)

    def record_failure(self, err_type: str) -> None:
        self.error_types[err_type] += 1
        self.total_requests += 1
        self.failed_requests += 1
        self._recent.append(time.perf_counter())

    def tick(self) -> None:
        """Called periodically to snapshot history."""
        self._rps_history.append(self.live_rps())
        recent_lats = list(self.latencies[-200:])
        if recent_lats:
            self._latency_history.append(
                statistics.mean(recent_lats) * 1000)

    def live_rps(self, window_s: float = 3.0) -> float:
        if not self._recent:
            return 0.0
        cutoff = time.perf_counter() - window_s
        count = sum(1 for t in self._recent if t >= cutoff)
        return count / window_s if window_s > 0 else 0.0


# --------------------------------------------------------------------------- #
#  Worker                                                                     #
# --------------------------------------------------------------------------- #
async def worker(
    session: aiohttp.ClientSession,
    url: str,
    method: str,
    headers: dict,
    body: Optional[bytes],
    metrics: Metrics,
    stop_event: asyncio.Event,
    max_requests: Optional[int],
    request_counter: list[int],
    counter_lock: asyncio.Lock,
    delay: float,
    timeout: float,
    rate_limiter: Optional[asyncio.Semaphore],
    connect_timeout: Optional[float] = None,
) -> None:
    timeout_obj = aiohttp.ClientTimeout(
        total=timeout, sock_connect=connect_timeout,
    )
    method = method.upper()

    while not stop_event.is_set():
        if max_requests is not None:
            async with counter_lock:
                if request_counter[0] >= max_requests:
                    return
                request_counter[0] += 1

        if rate_limiter is not None:
            await rate_limiter.acquire()

        start = time.perf_counter()
        try:
            async with session.request(
                method, url, headers=headers,
                data=body, timeout=timeout_obj,
            ) as resp:
                content = await resp.read()
                elapsed = time.perf_counter() - start
                metrics.record_success(elapsed, resp.status, len(content))

        except asyncio.TimeoutError:
            metrics.record_failure("timeout")
        except aiohttp.ClientConnectorDNSError:
            metrics.record_failure("dns_error")
        except aiohttp.ClientConnectorCertificateError:
            metrics.record_failure("ssl_error")
        except aiohttp.ServerDisconnectedError:
            metrics.record_failure("server_disconnected")
        except aiohttp.ClientOSError as e:
            metrics.record_failure(f"conn_error:{type(e).__name__}")
        except aiohttp.ClientError as e:
            metrics.record_failure(f"client_error:{type(e).__name__}")
        except Exception as e:  # noqa: BLE001
            metrics.record_failure(f"other:{type(e).__name__}")
        finally:
            if rate_limiter is not None:
                rate_limiter.release()

        if delay > 0:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass


# --------------------------------------------------------------------------- #
#  UI: splash + menu                                                          #
# --------------------------------------------------------------------------- #
def show_banner() -> None:
    """Render the splash banner with gradient colors."""
    colors = ["bright_red", "bright_yellow", "bright_green",
              "bright_cyan", "bright_blue", "bright_magenta"]
    lines = BANNER.strip("\n").splitlines()
    styled = []
    for i, line in enumerate(lines):
        color = colors[i % len(colors)]
        styled.append(Text(line, style=color))
    body = Group(*styled, Text(VERSION, style="bold white on blue",
                               justify="center"))
    console.print(Panel(
        Align.center(body),
        border_style="bright_cyan",
        box=box.DOUBLE,
        padding=(1, 4),
    ))


def _make_ns(**kw) -> argparse.Namespace:
    """Build a Namespace with full default set."""
    base = dict(
        url="", workers=50, duration=30, num_requests=None,
        delay=0.0, timeout=10.0, method="GET",
        header=[], body=None, auth=None,
        user_agent=None, max_concurrent=None,
        ramp_up=0, insecure=False, output=None,
        connect_timeout=None,
    )
    base.update(kw)
    return argparse.Namespace(**base)


# --------------------------------------------------------------------------- #
#  Sitemap discovery (only from sitemap.xml published by site owner)          #
# --------------------------------------------------------------------------- #
async def fetch_sitemap_urls(site_url: str) -> list[str]:
    """Fetch /sitemap.xml (and referenced sub-sitemaps) and return all URLs.

    This ONLY reads what the site owner has explicitly published in
    sitemap.xml - it does NOT probe, scan, or guess hidden endpoints.
    """
    if site_url.endswith("/"):
        site_url = site_url[:-1]
    candidates = [
        f"{site_url}/sitemap.xml",
        f"{site_url}/sitemap_index.xml",
        f"{site_url}/sitemap-index.xml",
    ]

    urls: list[str] = []
    timeout = aiohttp.ClientTimeout(total=20)
    async with aiohttp.ClientSession(timeout=timeout) as sess:
        # try each candidate sitemap location
        sitemap_xml: Optional[str] = None
        for c in candidates:
            try:
                async with sess.get(c) as r:
                    if r.status == 200:
                        sitemap_xml = await r.text()
                        break
            except Exception:
                continue
        if sitemap_xml is None:
            return []

        # parse and recursively follow sitemap index files
        seen: set[str] = set()
        queue = ["__root__"]
        root = ET.fromstring(sitemap_xml)
        ns_sm = "{http://www.sitemaps.org/schemas/sitemap/0.9}"

        def parse_one(elem):
            out = []
            for loc in elem.iter(f"{ns_sm}loc"):
                t = (loc.text or "").strip()
                if t:
                    out.append(t)
            return out

        found = parse_one(root)
        # decide if these are sub-sitemaps or final URLs
        for entry in found:
            if entry.endswith(".xml"):
                # sub-sitemap -> fetch it
                try:
                    async with sess.get(entry) as r:
                        if r.status == 200:
                            sub = await r.text()
                            sub_root = ET.fromstring(sub)
                            for u in parse_one(sub_root):
                                if u not in seen:
                                    seen.add(u)
                                    urls.append(u)
                except Exception:
                    continue
            else:
                if entry not in seen:
                    seen.add(entry)
                    urls.append(entry)

    return urls


def list_saved_configs() -> list[str]:
    if not os.path.isdir(CONFIG_DIR):
        return []
    return sorted(f for f in os.listdir(CONFIG_DIR) if f.endswith(".json"))


def save_config(name: str, ns: argparse.Namespace) -> str:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    safe = re.sub(r"[^\w\-.]", "_", name)
    if not safe.endswith(".json"):
        safe += ".json"
    path = os.path.join(CONFIG_DIR, safe)
    data = {
        "url": ns.url, "workers": ns.workers, "duration": ns.duration,
        "num_requests": ns.num_requests, "delay": ns.delay,
        "timeout": ns.timeout, "method": ns.method,
        "header": ns.header, "body": ns.body, "auth": ns.auth,
        "user_agent": ns.user_agent,
        "max_concurrent": ns.max_concurrent,
        "ramp_up": ns.ramp_up, "insecure": ns.insecure,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return path


def load_config(name: str) -> argparse.Namespace:
    safe = re.sub(r"[^\w\-.]", "_", name)
    if not safe.endswith(".json"):
        safe += ".json"
    path = os.path.join(CONFIG_DIR, safe)
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    ns = _make_ns()
    for k, v in data.items():
        setattr(ns, k, v)
    return ns


# --------------------------------------------------------------------------- #
#  Presets                                                                    #
# --------------------------------------------------------------------------- #
PRESETS = {
    "homepage": {
        "desc": "Simple homepage GET test (gentle)",
        "kwargs": dict(method="GET", workers=10, duration=20,
                       delay=0.0, timeout=10.0, ramp_up=0),
    },
    "stress": {
        "desc": "Heavy stress test (find breaking point)",
        "kwargs": dict(method="GET", workers=100, duration=60,
                       delay=0.0, timeout=10.0, ramp_up=5),
    },
    "spike": {
        "desc": "Sudden spike (instant high load)",
        "kwargs": dict(method="GET", workers=200, duration=15,
                       delay=0.0, timeout=5.0, ramp_up=0),
    },
    "soak": {
        "desc": "Long soak test (sustained moderate load)",
        "kwargs": dict(method="GET", workers=20, duration=300,
                       delay=0.5, timeout=15.0, ramp_up=2),
    },
    "api-get": {
        "desc": "API GET endpoint test",
        "kwargs": dict(method="GET", workers=30, duration=30,
                       delay=0.0, timeout=10.0, ramp_up=3),
    },
    "api-post": {
        "desc": "API POST endpoint test (you provide body)",
        "kwargs": dict(method="POST", workers=20, duration=30,
                       delay=0.0, timeout=10.0, ramp_up=2),
    },
}


def interactive_menu() -> argparse.Namespace:
    """Top-level interactive menu with presets, sitemap discovery,
    saved configs, and manual configuration."""

    while True:
        console.print(Rule("[bold bright_cyan] MAIN MENU [/]",
                           style="bright_cyan"))

        menu = Table(show_header=True, header_style="bold bright_yellow",
                     box=box.ROUNDED, padding=(0, 2))
        menu.add_column("#", style="bold bright_cyan", justify="right")
        menu.add_column("Option", style="bold white")
        menu.add_column("Description", style="dim")
        menu.add_row("1", "Quick Preset",     "Fast setup using a template")
        menu.add_row("2", "Sitemap Discovery",
                     "Auto-list URLs from /sitemap.xml")
        menu.add_row("3", "Manual Setup",     "Configure every option by hand")
        menu.add_row("4", "Load Saved Config",
                     "Reuse a previously saved configuration")
        menu.add_row("5", "Help",             "Show usage help")
        menu.add_row("0", "Exit",             "Quit")
        console.print(menu)

        choice = Prompt.ask("\n[bold bright_cyan]Choose[/]",
                            default="1",
                            choices=["0", "1", "2", "3", "4", "5"])

        if choice == "0":
            console.print("[dim]Goodbye![/]")
            sys.exit(0)
        elif choice == "5":
            _show_help()
            continue
        elif choice == "1":
            ns = _menu_preset()
            if ns:
                return ns
        elif choice == "2":
            ns = _menu_sitemap()
            if ns:
                return ns
        elif choice == "3":
            ns = _menu_manual()
            if ns:
                return ns
        elif choice == "4":
            ns = _menu_load()
            if ns:
                return ns


def _show_help() -> None:
    console.print(Panel(
        "[bold]HAMMER[/bold] - HTTP stress/load testing tool.\n\n"
        "[cyan]Presets[/]: quick start templates for common scenarios.\n"
        "[cyan]Sitemap Discovery[/]: reads /sitemap.xml of YOUR site\n"
        "  (the file you publish for search engines) and lets you pick\n"
        "  which URL to test. Does NOT probe or guess hidden endpoints.\n"
        "[cyan]Manual Setup[/]: configure every parameter yourself.\n"
        "[cyan]Save/Load[/]: after any test setup you can save it as\n"
        "  a named profile and reuse later.\n\n"
        "[bright_red]WARNING:[/] Only test servers you own or have\n"
        "explicit permission to test.",
        title="[bold bright_yellow]❓ HELP[/]",
        border_style="bright_yellow", box=box.ROUNDED, padding=(1, 2),
    ))


def _ask_url(default: str = "") -> str:
    url = Prompt.ask("[bold cyan]Target URL[/bold cyan]",
                     default=default if default else None)
    while not url or not url.startswith(("http://", "https://")):
        url = Prompt.ask("[red]Invalid URL. Try again[/red]")
    return url


def _menu_preset() -> Optional[argparse.Namespace]:
    console.print(Rule("[bold bright_green] Quick Preset [/]",
                       style="bright_green"))

    t = Table(show_header=True, header_style="bold bright_magenta",
              box=box.ROUNDED, padding=(0, 2))
    t.add_column("Key", style="bold cyan")
    t.add_column("Preset", style="bold white")
    t.add_column("Description")
    for k, v in PRESETS.items():
        t.add_row(k, k, v["desc"])
    console.print(t)

    key = Prompt.ask("\n[bold cyan]Pick a preset[/]",
                     default="homepage",
                     choices=list(PRESETS.keys()))
    preset = PRESETS[key]

    url = _ask_url()

    ns = _make_ns(url=url, **preset["kwargs"])

    # POST needs a body
    if ns.method in ("POST", "PUT", "PATCH"):
        body = Prompt.ask("[bold cyan]Request body (JSON/text)[/bold cyan]",
                          default="")
        ns.body = body or None

    # Optional headers / auth / UA
    if Confirm.ask("[bold cyan]Add headers / auth?[/bold cyan]",
                   default=False):
        ns = _ask_extras(ns)

    # Show summary & confirm
    if not _confirm_summary(ns):
        return None
    return ns


def _menu_sitemap() -> Optional[argparse.Namespace]:
    console.print(Rule("[bold bright_blue] Sitemap Discovery [/]",
                       style="bright_blue"))
    console.print(
        "[dim]This reads /sitemap.xml of YOUR site (the file you publish\n"
        "for search engines) and lists the URLs. It does NOT scan or probe\n"
        "for hidden endpoints.[/]\n"
    )

    site = Prompt.ask("[bold cyan]Site root URL[/bold cyan] "
                      "(e.g. https://example.com)")
    while not site.startswith(("http://", "https://")):
        site = Prompt.ask("[red]Invalid URL. Try again[/red]")

    console.print(f"\n[cyan]Fetching sitemap for[/] [bold]{site}[/]...")
    try:
        urls = asyncio.run(fetch_sitemap_urls(site))
    except Exception as e:
        console.print(f"[red]Failed to fetch sitemap: {e}[/red]")
        return None

    if not urls:
        console.print(
            "[yellow]No sitemap.xml found at /sitemap.xml,\n"
            "/sitemap_index.xml, or /sitemap-index.xml.\n"
            "Make sure your site publishes one. You can still use\n"
            "Manual Setup to test specific URLs.[/yellow]"
        )
        return None

    console.print(f"[bright_green]✓ Found {len(urls)} URLs[/]\n")

    # Show paginated list (max 50 at a time)
    PAGE_SIZE = 30
    selected_idx = None
    for start in range(0, len(urls), PAGE_SIZE):
        end = min(start + PAGE_SIZE, len(urls))
        t = Table(show_header=True, header_style="bold bright_magenta",
                  box=box.SIMPLE, padding=(0, 1))
        t.add_column("#", style="bold cyan", justify="right")
        t.add_column("URL")
        for i in range(start, end):
            t.add_row(str(i + 1), urls[i])
        console.print(t)
        if end < len(urls):
            if not Confirm.ask(
                    f"[dim]Show next {min(PAGE_SIZE, len(urls)-end)} URLs?[/]",
                    default=True):
                break

    pick = Prompt.ask(
        f"\n[bold cyan]Pick URL # to test (1-{len(urls)})[/bold cyan] "
        "or 'r' to retry / 'm' for manual")
    if pick == "r":
        return _menu_sitemap()
    if pick == "m":
        return None
    try:
        idx = int(pick) - 1
        if 0 <= idx < len(urls):
            url = urls[idx]
        else:
            console.print("[red]Out of range[/red]")
            return None
    except ValueError:
        console.print("[red]Invalid input[/red]")
        return None

    console.print(f"\n[green]Selected:[/] {url}\n")
    ns = _make_ns(url=url, workers=20, duration=30, ramp_up=2)

    if Confirm.ask("[bold cyan]Customize load parameters?[/bold cyan]",
                   default=False):
        ns = _ask_load_params(ns)
    if Confirm.ask("[bold cyan]Add headers / auth?[/bold cyan]",
                   default=False):
        ns = _ask_extras(ns)

    if not _confirm_summary(ns):
        return None
    return ns


def _menu_manual() -> Optional[argparse.Namespace]:
    console.print(Rule("[bold bright_magenta] Manual Setup [/]",
                       style="bright_magenta"))

    url = _ask_url()

    method = Prompt.ask("[bold cyan]HTTP method[/bold cyan]",
                        default="GET",
                        choices=["GET", "POST", "PUT", "DELETE",
                                 "PATCH", "HEAD"],
                        show_choices=True)

    ns = _make_ns(url=url, method=method)
    ns = _ask_load_params(ns)

    if method in ("POST", "PUT", "PATCH"):
        body = Prompt.ask("[bold cyan]Request body[/bold cyan] "
                          "(blank=none)", default="")
        ns.body = body or None

    if Confirm.ask("[bold cyan]Add headers / auth?[/bold cyan]",
                   default=False):
        ns = _ask_extras(ns)

    if not _confirm_summary(ns):
        return None
    return ns


def _menu_load() -> Optional[argparse.Namespace]:
    console.print(Rule("[bold bright_yellow] Load Saved Config [/]",
                       style="bright_yellow"))
    configs = list_saved_configs()
    if not configs:
        console.print("[yellow]No saved configs yet. Run a test first and "
                      "save it.[/yellow]")
        return None

    t = Table(show_header=True, header_style="bold bright_magenta",
              box=box.ROUNDED, padding=(0, 2))
    t.add_column("#", justify="right", style="bold cyan")
    t.add_column("Config file")
    for i, c in enumerate(configs, 1):
        t.add_row(str(i), c)
    console.print(t)

    pick = Prompt.ask("\n[bold cyan]Pick #[/bold cyan] (0=cancel)",
                      default="0")
    try:
        idx = int(pick)
        if idx == 0:
            return None
        name = configs[idx - 1]
    except (ValueError, IndexError):
        console.print("[red]Invalid choice[/red]")
        return None

    try:
        ns = load_config(name)
    except Exception as e:
        console.print(f"[red]Failed to load: {e}[/red]")
        return None

    console.print(f"[green]Loaded:[/] {name}")
    if not _confirm_summary(ns):
        return None
    return ns


def _ask_load_params(ns: argparse.Namespace) -> argparse.Namespace:
    ns.workers = IntPrompt.ask("[bold cyan]Concurrent workers[/bold cyan]",
                               default=ns.workers)
    ns.duration = FloatPrompt.ask(
        "[bold cyan]Duration (s, 0=until Ctrl+C)[/bold cyan]",
        default=ns.duration)
    nr = IntPrompt.ask("[bold cyan]Total requests (0=unlimited)[/bold cyan]",
                       default=ns.num_requests or 0)
    ns.num_requests = nr or None
    ns.timeout = FloatPrompt.ask("[bold cyan]Per-request timeout (s)[/bold cyan]",
                                 default=ns.timeout)
    ns.delay = FloatPrompt.ask(
        "[bold cyan]Delay between requests (s)[/bold cyan]",
        default=ns.delay)
    ns.ramp_up = IntPrompt.ask(
        "[bold cyan]Ramp-up workers/sec (0=instant)[/bold cyan]",
        default=ns.ramp_up)
    mc = IntPrompt.ask(
        "[bold cyan]Max in-flight requests (0=unlimited)[/bold cyan]",
        default=ns.max_concurrent or 0)
    ns.max_concurrent = mc or None
    if ns.url.startswith("https://"):
        ns.insecure = Confirm.ask(
            "[bold cyan]Disable SSL verification?[/bold cyan]",
            default=ns.insecure)
    ns.output = Prompt.ask(
        "[bold cyan]Report base name[/bold cyan] (blank=auto)",
        default=ns.output or "") or None
    return ns


def _ask_extras(ns: argparse.Namespace) -> argparse.Namespace:
    if Confirm.ask("[bold cyan]Add custom headers?[/bold cyan]",
                   default=False):
        ns.header = list(ns.header or [])
        while True:
            h = Prompt.ask("Header (e.g. 'Content-Type: application/json') "
                           "[dim]blank to stop[/dim]", default="")
            if not h.strip():
                break
            ns.header.append(h)

    if Confirm.ask("[bold cyan]Use Basic Auth?[/bold cyan]",
                   default=False):
        ns.auth = Prompt.ask("user:password")

    if Confirm.ask("[bold cyan]Custom User-Agent?[/bold cyan]",
                   default=False):
        ns.user_agent = Prompt.ask("User-Agent string")
    return ns


def _confirm_summary(ns: argparse.Namespace) -> bool:
    """Show summary panel and ask for confirmation. Returns True if user
    wants to proceed, False if they want to go back to main menu.
    Optionally saves config."""
    t = Table(show_header=False, box=box.SIMPLE, padding=(0, 2))
    t.add_column(style="bold cyan")
    t.add_column(style="white")
    t.add_row("Target",    ns.url)
    t.add_row("Method",    ns.method.upper())
    t.add_row("Workers",   str(ns.workers))
    t.add_row("Duration",  f"{ns.duration}s" if ns.duration else "until Ctrl+C")
    t.add_row("Max reqs",  str(ns.num_requests or "∞"))
    t.add_row("Timeout",   f"{ns.timeout}s")
    t.add_row("Delay",     f"{ns.delay}s")
    t.add_row("Concurrent", str(ns.max_concurrent or "∞"))
    t.add_row("Ramp-up",   f"{ns.ramp_up}/s" if ns.ramp_up else "instant")
    if ns.header:
        t.add_row("Headers", str(ns.header))
    if ns.body:
        b = ns.body if isinstance(ns.body, str) else ns.body.decode()
        t.add_row("Body", b[:60] + ("..." if len(b) > 60 else ""))
    if ns.auth:
        t.add_row("Auth", "Basic (hidden)")

    console.print(Panel(
        t, title="[bold bright_green]TEST CONFIGURATION[/]",
        border_style="bright_green", box=box.DOUBLE, padding=(1, 2),
    ))

    action = Prompt.ask(
        "\n[bold bright_cyan][R]un  ·  [S]ave & run  ·  [B]ack to menu[/]",
        default="R",
        choices=["R", "r", "S", "s", "B", "b"],
        show_choices=False,
    ).upper()

    if action == "B":
        return False
    if action == "S":
        name = Prompt.ask("[bold cyan]Config name[/bold cyan]")
        if name.strip():
            path = save_config(name, ns)
            console.print(f"[green]Saved:[/] {path}")
    return True


# --------------------------------------------------------------------------- #
#  UI: dashboard panels                                                       #
# --------------------------------------------------------------------------- #
def _bar(value: float, max_val: float, width: int = 20) -> str:
    if max_val <= 0:
        return BAR_CHARS_EMPTY * width
    filled = int(round(width * value / max_val))
    filled = max(0, min(width, filled))
    return BAR_CHARS_FULL * filled + BAR_CHARS_EMPTY * (width - filled)


def _color_for_status(code: int) -> str:
    if 200 <= code < 300:
        return "bright_green"
    if 300 <= code < 400:
        return "bright_cyan"
    if 400 <= code < 500:
        return "bright_yellow"
    return "bright_red"


def make_main_panel(m: Metrics, elapsed: float,
                    target_dur: Optional[float],
                    config: argparse.Namespace) -> Panel:
    table = Table.grid(padding=(0, 2))
    table.add_column(style="bold cyan", no_wrap=True)
    table.add_column()

    rps = m.live_rps()
    lats = m.latencies
    avg = statistics.mean(lats) * 1000 if lats else 0
    recent = lats[-200:]
    cur_lat = statistics.mean(recent) * 1000 if recent else 0

    progress = ""
    if target_dur and target_dur > 0:
        pct = min(elapsed / target_dur, 1.0) * 100
        bar_len = 24
        filled = int(bar_len * pct / 100)
        bar = BAR_CHARS_FULL * filled + BAR_CHARS_EMPTY * (bar_len - filled)
        progress = f"  [bright_blue][{bar}][/] {pct:5.1f}%"

    success_pct = (m.success_requests / m.total_requests * 100
                   if m.total_requests else 0)
    fail_pct = 100 - success_pct if m.total_requests else 0

    table.add_row("Elapsed",     f"[white]{elapsed:7.2f}s[/white]{progress}")
    table.add_row("Total reqs",   f"[bold white]{m.total_requests:,}[/bold white]")
    table.add_row("Successful",  f"[bright_green]{m.success_requests:,}[/bright_green]  ({success_pct:.1f}%)")
    table.add_row("Failed",      f"[bright_red]{m.failed_requests:,}[/bright_red]  ({fail_pct:.1f}%)")
    table.add_row("Live RPS",    f"[bold yellow]{rps:9.1f}[/bold yellow]")
    table.add_row("Avg latency", f"{avg:7.2f} ms")
    table.add_row("Cur latency", f"{cur_lat:7.2f} ms")
    table.add_row("Data recv",   f"{m.bytes_received/1024:9.2f} KB")
    table.add_row("Workers",     f"{config.workers}")

    return Panel(table, title="[bold bright_yellow]LIVE STATS[/]",
                 border_style="bright_blue", box=box.ROUNDED, padding=(1, 2))


def make_status_panel(m: Metrics) -> Panel:
    if not m.status_codes:
        return Panel("[dim]No responses yet...[/]",
                     title="[bold]Status codes[/]",
                     border_style="bright_magenta",
                     box=box.ROUNDED, padding=(1, 2))

    table = Table(show_header=True, header_style="bold magenta",
                  box=box.SIMPLE_HEAVY, padding=(0, 1))
    table.add_column("Code", style="bold")
    table.add_column("Count", justify="right")
    table.add_column("%", justify="right")
    table.add_column("Bar")

    total = m.total_requests or 1
    max_count = max(m.status_codes.values())

    for code, n in sorted(m.status_codes.items()):
        color = _color_for_status(code)
        pct = n / total * 100
        bar = _bar(n, max_count, 18)
        table.add_row(f"[{color}]{code}[/]", f"{n:,}",
                      f"{pct:.1f}%", f"[{color}]{bar}[/]")

    return Panel(table, title="[bold bright_magenta]STATUS CODES[/]",
                 border_style="bright_magenta", box=box.ROUNDED, padding=(1, 1))


def make_error_panel(m: Metrics) -> Panel:
    if not m.error_types:
        return Panel("[bright_green]✓ No errors so far[/]",
                     title="[bold]Errors[/]",
                     border_style="bright_red",
                     box=box.ROUNDED, padding=(1, 2))

    table = Table(show_header=True, header_style="bold red",
                  box=box.SIMPLE_HEAVY, padding=(0, 1))
    table.add_column("Error type", style="bright_red")
    table.add_column("Count", justify="right")
    table.add_column("Bar")

    max_count = max(m.error_types.values())
    for err, n in m.error_types.most_common(10):
        bar = _bar(n, max_count, 16)
        table.add_row(err, f"{n:,}", f"[bright_red]{bar}[/]")

    return Panel(table, title="[bold bright_red]ERRORS[/]",
                 border_style="bright_red", box=box.ROUNDED, padding=(1, 1))


def make_latency_histogram(m: Metrics) -> Panel:
    if not m.latencies:
        return Panel("[dim]Collecting samples...[/]",
                     title="[bold]Latency distribution[/]",
                     border_style="bright_green",
                     box=box.ROUNDED, padding=(1, 2))

    buckets = [0] * (len(LATENCY_BUCKETS_MS))
    for lat in m.latencies:
        ms = lat * 1000
        idx = len(LATENCY_BUCKETS_MS) - 1
        for i, b in enumerate(LATENCY_BUCKETS_MS):
            if ms < b:
                idx = i - 1
                break
        idx = max(0, min(len(buckets) - 1, idx))
        buckets[idx] += 1

    max_b = max(buckets) or 1
    lines = []
    for i, count in enumerate(buckets):
        if count == 0:
            continue
        lo = LATENCY_BUCKETS_MS[i - 1] if i > 0 else 0
        hi = LATENCY_BUCKETS_MS[i] if i < len(LATENCY_BUCKETS_MS) else 99999
        bar = _bar(count, max_b, 28)
        if hi >= 99999:
            label = f">{lo:>5}ms"
        else:
            label = f"{lo:>4}-{hi:>4}ms"
        lines.append(f"[dim]{label:12s}[/] [bright_green]{bar}[/] {count}")

    if not lines:
        lines = ["[dim]No samples in buckets[/]"]

    body = Text("\n".join(str(l) for l in lines), style="white")
    return Panel(body, title="[bold bright_green]LATENCY HISTOGRAM[/]",
                 border_style="bright_green", box=box.ROUNDED, padding=(1, 2))


def make_sparkline(history: deque, color: str = "bright_yellow",
                   label: str = "RPS") -> Panel:
    """ASCII sparkline of recent values."""
    if not history:
        return Panel(f"[dim]Awaiting {label} data...[/]",
                     title=f"[bold]{label}[/]",
                     border_style=color, box=box.ROUNDED, padding=(1, 2))

    vals = list(history)
    max_v = max(vals) or 1
    min_v = min(vals)
    rng = max_v - min_v or 1
    width = 60

    # downsample / pad
    if len(vals) > width:
        step = len(vals) / width
        sampled = []
        for i in range(width):
            idx = int(i * step)
            sampled.append(vals[idx])
        vals = sampled
    elif len(vals) < width:
        vals = [0] * (width - len(vals)) + vals

    blocks = " ▁▂▃▄▅▆▇█"
    chars = []
    for v in vals:
        norm = (v - min_v) / rng if rng > 0 else 0
        idx = int(norm * (len(blocks) - 1))
        idx = max(0, min(len(blocks) - 1, idx))
        chars.append(blocks[idx])

    spark = "".join(chars)
    body = Group(
        Text(f"max={max_v:.1f}  min={min_v:.1f}  now={vals[-1]:.1f}",
             style="dim"),
        Text(spark, style=color),
    )
    return Panel(body, title=f"[bold]{label}  ({len(history)} samples)[/]",
                 border_style=color, box=box.ROUNDED, padding=(1, 2))


def render_dashboard(m: Metrics, elapsed: float,
                     target_dur: Optional[float],
                     config: argparse.Namespace) -> Group:
    main = make_main_panel(m, elapsed, target_dur, config)
    status = make_status_panel(m)
    errors = make_error_panel(m)
    hist = make_latency_histogram(m)
    rps_spark = make_sparkline(m._rps_history, "bright_yellow", "RPS history")
    lat_spark = make_sparkline(m._latency_history, "bright_cyan",
                               "Avg latency (ms)")

    # Layout: top row has main + (status + errors stacked)
    top_right = Group(status, errors)
    top = Table.grid(expand=True, padding=(1, 2))
    top.add_column(ratio=2)
    top.add_column(ratio=3)
    top.add_row(main, top_right)

    # Second row: histogram + sparklines
    bottom = Table.grid(expand=True, padding=(1, 2))
    bottom.add_column(ratio=1)
    bottom.add_column(ratio=1)
    bottom.add_row(hist, Group(rps_spark, lat_spark))

    header = Text(f"  HAMMER  ·  {config.method.upper()}  {config.url}",
                  style="bold white on bright_blue")
    footer = Text("  Press Ctrl+C to stop  ", style="dim italic",
                  justify="center")

    return Group(
        header,
        Rule(style="bright_blue"),
        top,
        bottom,
        Rule(style="bright_blue"),
        footer,
    )


# --------------------------------------------------------------------------- #
#  Report                                                                     #
# --------------------------------------------------------------------------- #
def compute_stats(m: Metrics) -> dict:
    lats = m.latencies
    elapsed = m.finished_at - m.started_at

    def pct(p):
        if not lats:
            return 0
        k = max(0, min(len(lats) - 1, int(round(p / 100 * (len(lats) - 1)))))
        s = sorted(lats)
        return s[k]

    return {
        "total_requests":   m.total_requests,
        "successful":       m.success_requests,
        "failed":           m.failed_requests,
        "duration_s":       round(elapsed, 3),
        "rps_overall":      round(m.total_requests / elapsed, 2) if elapsed else 0,
        "bytes_received":   m.bytes_received,
        "latency_ms": {
            "min":    round(min(lats) * 1000, 3) if lats else 0,
            "max":    round(max(lats) * 1000, 3) if lats else 0,
            "mean":   round(statistics.mean(lats) * 1000, 3) if lats else 0,
            "median": round(statistics.median(lats) * 1000, 3) if lats else 0,
            "stdev":  round(statistics.pstdev(lats) * 1000, 3) if len(lats) > 1 else 0,
            "p50":    round(pct(50) * 1000, 3),
            "p90":    round(pct(90) * 1000, 3),
            "p95":    round(pct(95) * 1000, 3),
            "p99":    round(pct(99) * 1000, 3),
        },
        "status_codes": dict(m.status_codes),
        "error_types":  dict(m.error_types),
    }


def print_report(stats: dict) -> None:
    console.print()
    console.rule("[bold bright_yellow]⚡ FINAL REPORT ⚡[/bold bright_yellow]")

    t = Table(show_header=True, header_style="bold bright_magenta",
              box=box.DOUBLE_EDGE, title="Summary")
    t.add_column("Metric", style="cyan", no_wrap=True)
    t.add_column("Value", justify="right", style="white")
    t.add_row("Total requests",  f"{stats['total_requests']:,}")
    t.add_row("Successful",      f"[bright_green]{stats['successful']:,}[/]")
    t.add_row("Failed",          f"[bright_red]{stats['failed']:,}[/]")
    t.add_row("Duration",        f"{stats['duration_s']} s")
    t.add_row("Overall RPS",     f"[bold yellow]{stats['rps_overall']}[/]")
    t.add_row("Data received",   f"{stats['bytes_received']/1024:.2f} KB")
    console.print(t)

    if stats["latency_ms"]["mean"] > 0:
        lt = Table(show_header=True, header_style="bold bright_magenta",
                   box=box.ROUNDED, title="Latency (ms)")
        lt.add_column("Stat", style="cyan")
        lt.add_column("Value", justify="right", style="white")
        for k, v in stats["latency_ms"].items():
            color = "bright_green" if k in ("min", "p50") else \
                    "bright_yellow" if k in ("p90", "p95") else \
                    "bright_red" if k in ("max", "p99") else "white"
            lt.add_row(k, f"[{color}]{v}[/{color}]")
        console.print(lt)

    if stats["status_codes"]:
        ct = Table(show_header=True, header_style="bold bright_magenta",
                   box=box.ROUNDED, title="Status codes")
        ct.add_column("Code", style="bold")
        ct.add_column("Count", justify="right")
        ct.add_column("%", justify="right")
        for code, n in sorted(stats["status_codes"].items()):
            color = _color_for_status(code)
            pct = n / stats["total_requests"] * 100
            ct.add_row(f"[{color}]{code}[/]", f"{n:,}", f"{pct:.2f}%")
        console.print(ct)

    if stats["error_types"]:
        et = Table(show_header=True, header_style="bold bright_red",
                   box=box.ROUNDED, title="Errors")
        et.add_column("Error type", style="bright_red")
        et.add_column("Count", justify="right")
        for k, v in sorted(stats["error_types"].items(), key=lambda x: -x[1]):
            et.add_row(k, f"{v:,}")
        console.print(et)


def save_reports(stats: dict, csv_path: str, json_path: str,
                 latencies: list[float]) -> None:
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2, ensure_ascii=False)
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["request_index", "latency_ms"])
        for i, lat in enumerate(latencies):
            w.writerow([i, round(lat * 1000, 3)])

    console.print(f"\n[bright_green]✓ Reports saved:[/bright_green]")
    console.print(f"  [cyan]JSON[/] -> {json_path}")
    console.print(f"  [cyan]CSV [/] -> {csv_path}")


# --------------------------------------------------------------------------- #
#  Run                                                                        #
# --------------------------------------------------------------------------- #
async def run(args: argparse.Namespace) -> int:
    url = args.url
    # Parse header strings like "Key: Value" into a dict
    headers = {}
    for h in (args.header or []):
        if ":" in h:
            k, v = h.split(":", 1)
            headers[k.strip()] = v.strip()
    if args.body and "Content-Type" not in headers and \
            "content-type" not in headers:
        headers["Content-Type"] = "application/json"
    body = args.body.encode() if args.body else None

    metrics = Metrics()
    metrics.started_at = time.perf_counter()
    stop_event = asyncio.Event()
    request_counter = [0]
    counter_lock = asyncio.Lock()

    rate_limiter = (asyncio.Semaphore(args.max_concurrent)
                    if args.max_concurrent else None)

    ssl_ctx = None
    if args.insecure and url.startswith("https://"):
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE

    connector = aiohttp.TCPConnector(
        limit=0, limit_per_host=args.workers,
        ssl=ssl_ctx, enable_cleanup_closed=True,
        ttl_dns_cache=300, use_dns_cache=True,
        keepalive_timeout=30, force_close=False,
    )
    auth = None
    if args.auth:
        u, _, p = args.auth.partition(":")
        auth = aiohttp.BasicAuth(u, p)

    timeout_obj = aiohttp.ClientTimeout(total=args.timeout)
    session_kwargs = dict(connector=connector, timeout=timeout_obj)
    if auth:
        session_kwargs["auth"] = auth
    if args.user_agent:
        headers.setdefault("User-Agent", args.user_agent)

    timeout_s = args.duration if args.duration else None

    def _on_sig(*_):
        stop_event.set()
        console.print("\n[yellow]Stop signal received...[/yellow]")
    try:
        loop = asyncio.get_running_loop()
        for s in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(s, _on_sig)
    except NotImplementedError:
        signal.signal(signal.SIGINT, lambda *_: stop_event.set())

    # Config summary panel
    cfg_table = Table(show_header=False, box=box.SIMPLE, padding=(0, 2))
    cfg_table.add_column(style="bold cyan")
    cfg_table.add_column(style="white")
    cfg_table.add_row("Target",    url)
    cfg_table.add_row("Method",    args.method.upper())
    cfg_table.add_row("Workers",   str(args.workers))
    cfg_table.add_row("Duration",  f"{timeout_s}s" if timeout_s else "until Ctrl+C")
    cfg_table.add_row("Max reqs",  str(args.num_requests or "∞"))
    cfg_table.add_row("Timeout",   f"{args.timeout}s")
    cfg_table.add_row("Delay",     f"{args.delay}s")
    cfg_table.add_row("Concurrent", str(args.max_concurrent or "∞"))
    cfg_table.add_row("Ramp-up",   f"{args.ramp_up}/s" if args.ramp_up else "instant")
    if headers:
        cfg_table.add_row("Headers", str(headers))
    if body:
        cfg_table.add_row("Body",    body.decode()[:60] + ("..." if len(body) > 60 else ""))
    if auth:
        cfg_table.add_row("Auth",    "Basic (hidden)")

    console.print(Panel(
        cfg_table,
        title="[bold bright_green]LAUNCH CONFIGURATION[/]",
        border_style="bright_green", box=box.DOUBLE, padding=(1, 2),
    ))

    # Countdown
    for i in range(3, 0, -1):
        console.print(f"[bold bright_yellow]  Starting in {i}...[/]",
                      end="\r")
        await asyncio.sleep(0.5)
    console.print(" " * 40, end="\r")

    ramp_step = (max(1, args.workers // max(1, args.ramp_up))
                 if args.ramp_up else args.workers)
    all_tasks = []

    async with aiohttp.ClientSession(**session_kwargs) as session:

        with Live(
            render_dashboard(metrics, 0, timeout_s, args),
            console=console, refresh_per_second=4, screen=True,
        ) as live:

            launched = 0
            while launched < args.workers and not stop_event.is_set():
                batch = min(ramp_step, args.workers - launched)
                for _ in range(batch):
                    t = asyncio.create_task(worker(
                        session, url, args.method, headers, body,
                        metrics, stop_event, args.num_requests,
                        request_counter, counter_lock,
                        args.delay, args.timeout, rate_limiter,
                        args.connect_timeout,
                    ))
                    all_tasks.append(t)
                launched += batch
                if args.ramp_up:
                    await asyncio.sleep(1.0 / args.ramp_up)
                live.update(render_dashboard(
                    metrics, time.perf_counter() - metrics.started_at,
                    timeout_s, args))

            start = time.perf_counter()
            last_tick = 0
            while not stop_event.is_set():
                now = time.perf_counter()
                if timeout_s and (now - start) >= timeout_s:
                    break
                if now - last_tick >= 0.5:
                    metrics.tick()
                    last_tick = now
                live.update(render_dashboard(
                    metrics, now - metrics.started_at, timeout_s, args))
                await asyncio.sleep(0.25)

            stop_event.set()
            for t in all_tasks:
                t.cancel()
            await asyncio.gather(*all_tasks, return_exceptions=True)

            metrics.finished_at = time.perf_counter()
            live.update(render_dashboard(
                metrics, metrics.finished_at - metrics.started_at,
                timeout_s, args))

    stats = compute_stats(metrics)
    print_report(stats)

    out_base = args.output or "stress_report"
    save_reports(stats, f"{out_base}.csv", f"{out_base}.json",
                 metrics.latencies)

    return 0


# --------------------------------------------------------------------------- #
#  CLI                                                                        #
# --------------------------------------------------------------------------- #
def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="HAMMER - Async HTTP stress tester with TUI.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="WARNING: Use only on systems you own or have permission to test.",
    )
    p.add_argument("url", nargs="?", help="Target URL (skip for interactive mode)")
    p.add_argument("-w", "--workers", type=int, default=50)
    p.add_argument("-d", "--duration", type=float, default=30)
    p.add_argument("-n", "--num-requests", type=int, default=None)
    p.add_argument("--delay", type=float, default=0.0)
    p.add_argument("-t", "--timeout", type=float, default=10.0)
    p.add_argument("--connect-timeout", type=float, default=None,
                   help="Fail a connection attempt after N seconds "
                        "(separate from --timeout); speeds up retries "
                        "against a host that is silently dropping packets")
    p.add_argument("-m", "--method", default="GET")
    p.add_argument("-H", "--header", action="append", default=[])
    p.add_argument("-b", "--body", default=None)
    p.add_argument("-a", "--auth", default=None)
    p.add_argument("-A", "--user-agent", default=None)
    p.add_argument("--max-concurrent", type=int, default=None)
    p.add_argument("--ramp-up", type=int, default=0)
    p.add_argument("--insecure", action="store_true")
    p.add_argument("-o", "--output", default=None)
    p.add_argument("--no-banner", action="store_true",
                   help="Skip splash banner")
    return p.parse_args()


def main() -> int:
    args = parse_args()

    if not args.no_banner:
        show_banner()
        console.print()

    if not args.url:
        # interactive mode
        args = interactive_menu()

    if not args.url:
        console.print("[red]Error: target URL required[/red]")
        return 1
    if args.workers <= 0:
        console.print("[red]Error: workers must be > 0[/red]")
        return 1

    console.print(
        "[bold bright_red]⚠  DISCLAIMER:[/] Use this tool ONLY on "
        "servers you own or have permission to test.\n"
    )

    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted.[/yellow]")
        return 130


if __name__ == "__main__":
    sys.exit(main())
