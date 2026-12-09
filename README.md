<div align="center">

# HAMMER

### Async HTTP Load Testing · Live Terminal Dashboard

A Python-based HTTP testing utility with an interactive terminal interface, live metrics, and JSON/CSV reports.

[![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Async](https://img.shields.io/badge/IO-asyncio-6A5ACD)](https://docs.python.org/3/library/asyncio.html)
[![HTTP](https://img.shields.io/badge/HTTP-aiohttp-2C9C69)](https://docs.aiohttp.org/)
[![Terminal UI](https://img.shields.io/badge/Terminal-Rich-brightgreen)](https://github.com/Textualize/rich)

</div>

---

> **Authorized use only.** HAMMER sends real HTTP requests to the target you configure. Use it only against systems you own or have explicit, written permission to test. Do not use it to disrupt services, overload third-party infrastructure, or bypass access controls.

## Overview

HAMMER is an asynchronous HTTP testing tool built with `aiohttp` and `Rich`. It provides an interactive setup flow as well as command-line options, then displays request activity and performance measurements in a live terminal dashboard.

The project is intended for controlled testing, troubleshooting, and learning how an HTTP service behaves under a defined workload.

## Features

- **Interactive terminal UI** — choose a preset, configure a request, or load a saved profile.
- **Live dashboard** — monitor request totals, response codes, errors, throughput, and latency while a run is active.
- **Latency statistics** — view minimum, maximum, average, median, standard deviation, and percentile measurements.
- **Response breakdowns** — inspect HTTP status-code counts and connection/request error categories.
- **Charts in the terminal** — rolling latency histogram and RPS/latency sparklines.
- **Request configuration** — select an HTTP method and provide headers, a request body, Basic Authentication, and a custom User-Agent.
- **Controlled execution options** — configure worker count, test duration, per-request delay, timeout, and worker ramp-up.
- **Sitemap URL selection** — read URLs published in a site's sitemap and choose a URL to test; this is not a hidden-endpoint scanner.
- **Saved profiles** — store and reuse configuration profiles as JSON files.
- **Exportable reports** — save a JSON summary and a CSV latency file.
- **Graceful stop** — stop an active run with `Ctrl+C`.

## Requirements

- Python 3.9 or newer
- `aiohttp`
- `rich`

## Installation

### Windows

1. Install Python from [python.org](https://www.python.org/downloads/). During setup, enable **Add Python to PATH**.
2. Extract or clone this repository.
3. Run `!RUN.bat`, or install the dependencies manually:

```powershell
py -m pip install aiohttp rich
```

Then start HAMMER:

```powershell
py _.py
```

### Linux / macOS

```bash
python3 -m pip install aiohttp rich
python3 _.py
```

If your system restricts global package installation, create a virtual environment:

```bash
python3 -m venv .venv

# Linux / macOS
source .venv/bin/activate

# Windows PowerShell
.venv\Scripts\Activate.ps1

python -m pip install aiohttp rich
python _.py
```

## Quick start

For a safe first run, use a local service or a test environment that you control. For example, if a local web server is listening on port `8000`:

```bash
python _.py http://127.0.0.1:8000 --workers 2 --duration 10 --delay 1
```

This example uses a small worker count and a one-second delay between requests from each worker. Adjust settings only within the limits of your test environment and authorization.

To open the interactive menu:

```bash
python _.py
```

The menu offers:

| Option | Description |
|---|---|
| Quick Preset | Start from a built-in configuration |
| Sitemap Discovery | Read published sitemap URLs and select a target |
| Manual Setup | Enter request and execution settings |
| Load Saved Config | Reuse a previously saved profile |
| Help | Display the built-in usage notes |

## Command-line options

The script accepts the following arguments:

| Argument | Default | Description |
|---|---:|---|
| `url` | — | Target URL. Omit it to open the interactive menu. |
| `-w`, `--workers` | `50` | Number of asynchronous workers. |
| `-d`, `--duration` | `30` | Run duration in seconds. |
| `-n`, `--num-requests` | unlimited | Maximum number of requests to schedule. |
| `--delay` | `0` | Delay in seconds between requests made by each worker. |
| `-t`, `--timeout` | `10` | Per-request timeout in seconds. |
| `-m`, `--method` | `GET` | HTTP method, such as `GET` or `POST`. |
| `-H`, `--header` | — | Add a header. May be supplied more than once. |
| `-b`, `--body` | — | Request body. |
| `-a`, `--auth` | — | HTTP Basic Authentication in `username:password` form. |
| `-A`, `--user-agent` | — | Custom User-Agent value. |
| `--ramp-up` | `0` | Worker launch rate, in workers per second. |
| `--max-concurrent` | — | Semaphore setting exposed by the current CLI. See the implementation note below before using it. |
| `--insecure` | off | Disable HTTPS certificate verification. Avoid this outside isolated testing. |
| `-o`, `--output` | `stress_report` | Output filename prefix for report files. |
| `--no-banner` | off | Skip the startup banner. |

### Examples

Run a short, low-volume GET test against a local test service:

```bash
python _.py http://127.0.0.1:8000 --workers 2 --duration 10 --delay 1
```

Send a request with a custom header:

```bash
python _.py http://127.0.0.1:8000 \
  --workers 1 --duration 5 --delay 1 \
  -H "Accept: application/json"
```

Send a JSON body to a local test endpoint:

```bash
python _.py http://127.0.0.1:8000/api/test \
  --workers 1 --duration 5 --delay 1 \
  --method POST \
  -H "Content-Type: application/json" \
  --body "{\"check\": true}"
```

Export reports with a custom prefix:

```bash
python _.py http://127.0.0.1:8000 \
  --workers 1 --duration 5 --delay 1 \
  --output local_check
```

The last example creates `local_check.json` and `local_check.csv` in the current working directory.

## Understanding the dashboard

| Metric | Meaning |
|---|---|
| Total requests | Number of completed request attempts recorded by the tool. |
| Successful | Requests for which an HTTP response was received. This is a transport-level count; it does not mean the response status was `2xx`. |
| Failed | Requests that ended in a recorded timeout or client/connection error. |
| Live RPS | Approximate requests per second over the dashboard's recent rolling window. |
| Average latency | Mean time for requests that received an HTTP response. |
| Status codes | Distribution of HTTP response status codes, including error responses such as `4xx` and `5xx`. |
| Error types | Categories of request failures. |
| Data received | Total response-body bytes read by the client. |

Latency values are measured for requests that receive a response. Failed attempts are counted separately and are not included in the latency distribution.

## Reports

Each run writes two files using the selected output prefix:

- **`<prefix>.json`** — summary statistics, duration, throughput, latency measurements, status-code counts, and error categories.
- **`<prefix>.csv`** — one row per recorded response latency, in milliseconds.

The default prefix is `stress_report`.

## Saved configurations

Interactive configurations can be saved and loaded from the `configs/` directory next to the Python script. Profiles are stored as JSON files.

Do not store real passwords, API keys, session cookies, or other secrets in profiles that may be committed to a public repository.

## Project files

```text
.
├── _.py          # HAMMER application
├── !RUN.bat      # Windows launcher; installs dependencies and starts the app
├── configs/      # Created automatically for saved profiles
├── stress_report.json
└── stress_report.csv
```

The report files above are generated when the application runs; they are not required for installation.

## Safety and responsible testing

Before running a test:

1. Confirm that you own the target or have explicit permission from its owner.
2. Prefer localhost, a staging environment, or a dedicated test instance.
3. Agree on a test window and a conservative request budget with the system owner.
4. Start with a small worker count, short duration, and a non-zero delay.
5. Monitor server health, resource usage, application logs, and network capacity.
6. Stop immediately if the service becomes unstable or affects other users.

Do not use HAMMER against public websites, shared infrastructure, school or workplace systems, or any service without authorization. A publicly accessible URL or sitemap is not permission to test it.

### Important implementation notes

This README describes the behavior exposed by the supplied source files. A few options need additional engineering before they should be relied on in production:

- The current `--max-concurrent` implementation acquires a semaphore but does not release it after a request. Avoid this option until the request lifecycle is corrected.
- The `--insecure` option disables TLS certificate checks. It should remain off unless you are working in an isolated test environment with a specific reason.
- The tool currently classifies any received HTTP response as a successful request for its transport-level counters. Inspect the status-code breakdown separately to identify HTTP `4xx` and `5xx` responses.
- The built-in preset named `stress` and the preset named `spike` use much higher worker counts than the conservative examples in this README. Do not select them unless the system owner has explicitly approved the workload and its limits.

## Troubleshooting

**`ModuleNotFoundError: aiohttp` or `rich`**

Install the dependencies:

```bash
python -m pip install aiohttp rich
```

**`python` is not recognized on Windows**

Try the Python launcher:

```powershell
py _.py
```

If that also fails, reinstall Python and enable **Add Python to PATH**.

**The target cannot be reached**

Check that the URL includes `http://` or `https://`, the service is running, and your test machine is allowed to connect to it.

**HTTPS certificate errors**

Do not immediately disable certificate verification. First check the certificate, hostname, system clock, and trust configuration. The `--insecure` option removes an important security check and should not be used as a general fix.

## Contributing

Issues and pull requests are welcome. For changes involving request scheduling, concurrency, or reporting, include a description of the behavior change and tests performed against a local or dedicated test server.

## License

No license file was included in the supplied project archive. Until the repository owner adds a `LICENSE` file, the project should not be assumed to be open source or freely reusable.

---

<div align="center">

**HAMMER** · Built with Python, `aiohttp`, and `Rich`

</div>
