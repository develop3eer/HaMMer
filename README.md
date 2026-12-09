<div align="center">

# ⚡ HAMMER

### Async HTTP Load Testing & Monitoring Tool

**Terminal UI Edition · v2.0**

A terminal-based HTTP testing utility with a live dashboard, performance metrics, and JSON/CSV reports.

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Async](https://img.shields.io/badge/Async- asyncio-6C5CE7?style=for-the-badge)](https://docs.python.org/3/library/asyncio.html)
[![Interface](https://img.shields.io/badge/Interface-Rich-00A98F?style=for-the-badge)](https://github.com/Textualize/rich)

</div>

---

## Overview

**HAMMER** is an asynchronous command-line tool for running controlled HTTP load tests against systems you own or are explicitly authorized to test.

It provides a live terminal dashboard for monitoring request counts, response times, HTTP status codes, connection errors, and request rates. When a test finishes, HAMMER can export results as JSON and CSV files for further analysis.

> [!IMPORTANT]
> Use HAMMER only against systems you own or have explicit permission to test. Do not run load tests against public websites, third-party APIs, or infrastructure without authorization. Start with a local or staging environment and conservative limits.

## Features

- **Live terminal dashboard** with continuously updated metrics.
- **HTTP status breakdown** for successful, redirected, client-error, and server-error responses.
- **Latency statistics**, including minimum, maximum, mean, median, P50, P90, P95, and P99.
- **Error classification** for timeout, DNS, SSL, disconnection, and client errors.
- **Terminal visualizations**, including latency histograms and RPS sparklines.
- **Configurable requests** with HTTP methods, headers, request bodies, and Basic Authentication.
- **Execution controls** for duration, request limits, timeouts, delays, and gradual worker startup.
- **Saved profiles** in JSON format.
- **Sitemap URL listing** based on sitemap files published by the site owner.
- **JSON and CSV reports** after each completed run.
- **Graceful stop** with `Ctrl+C`.

## Preview

The terminal interface is organized around:

| Panel | Information |
|---|---|
| Live Stats | Elapsed time, total requests, success/failure counts, RPS, latency, received data, workers |
| Status Codes | HTTP response codes, counts, percentages, and bars |
| Errors | Error categories and counts |
| Latency Histogram | Distribution of response times |
| RPS History | Recent request-rate trend |
| Average Latency | Recent latency trend |

## Requirements

- Python **3.10 or newer**
- `aiohttp`
- `rich`

## Installation

Clone the repository:

```bash
git clone https://github.com/USERNAME/REPOSITORY.git
cd REPOSITORY
```

Install dependencies:

```bash
python -m pip install aiohttp rich
```

Run HAMMER:

```bash
python hammer.py
```

Replace `USERNAME/REPOSITORY` with your GitHub repository path and `hammer.py` with the actual Python filename if it differs.

## Getting Started

Run the program without a target URL to open the interactive menu:

```bash
python hammer.py
```

The menu provides the following options:

| Option | Description |
|---|---|
| Quick Preset | Select a predefined configuration |
| Sitemap Discovery | List URLs published in the target site's sitemap |
| Manual Setup | Configure the test manually |
| Load Saved Config | Load a previously saved profile |
| Help | Display the built-in help |

Before execution, HAMMER displays a configuration summary. Review the target and limits carefully before confirming.

## Configuration Reference

| Parameter | Description |
|---|---|
| `workers` | Number of asynchronous workers |
| `duration` | Test duration in seconds |
| `num_requests` | Maximum total request count |
| `timeout` | Per-request timeout in seconds |
| `delay` | Delay between requests made by each worker |
| `ramp_up` | Worker startup rate |
| `max_concurrent` | Maximum number of in-flight requests |
| `method` | HTTP method |
| `header` | Custom HTTP headers |
| `body` | Request body |
| `auth` | Basic Authentication credentials |
| `user_agent` | Custom User-Agent header |
| `output` | Base name for report files |

### Safe testing recommendations

For an initial test, use a local or staging service, a small worker count, a short duration, a defined request limit, and a conservative concurrency cap.

Increase test intensity only in small steps, while monitoring the application, host resources, and service logs. Avoid unlimited runs and sudden traffic spikes.

## Command-Line Usage

HAMMER also supports command-line arguments.

```bash
python hammer.py --help
```

Common arguments include:

```text
-w, --workers          Number of workers
-d, --duration         Test duration in seconds
-n, --num-requests     Maximum number of requests
-t, --timeout          Per-request timeout
-m, --method           HTTP method
-H, --header           Custom header (repeatable)
-b, --body             Request body
-a, --auth             Basic authentication
-A, --user-agent       Custom User-Agent
--max-concurrent       Maximum in-flight requests
--ramp-up              Worker startup rate
--insecure             Disable SSL certificate verification
-o, --output           Report filename base
--no-banner            Skip the startup banner
```

Use command-line options only with a target and limits appropriate for an authorized test environment. The `--insecure` option disables certificate verification and should generally be avoided.

## Reports

After a run, HAMMER writes two report files:

| File | Contents |
|---|---|
| `stress_report.json` | Summary metrics, latency statistics, status-code counts, and error counts |
| `stress_report.csv` | Per-request latency samples |

The output base name can be changed with the `--output` argument or through the interactive configuration.

## Understanding the Metrics

- **RPS:** Requests recorded per second. A higher value does not automatically mean better service performance.
- **Latency:** Time taken to receive a response.
- **P95:** 95% of recorded successful latency samples are at or below this value.
- **Status Codes:** Distribution of HTTP response codes.
- **Failed Requests:** Requests that did not complete successfully because of a connection or client-side error.

For a useful performance assessment, compare these metrics with CPU usage, memory consumption, network activity, application logs, and database health.

## Project Structure

```text
HAMMER/
├── hammer.py
├── configs/
│   └── saved-profile.json
├── stress_report.json
└── stress_report.csv
```

The `configs/` directory stores saved profiles. Report files are created in the program's working directory.

## Security & Responsible Use

- Test only systems you own or are explicitly authorized to assess.
- Prefer local, development, or staging environments.
- Set request and duration limits before starting.
- Coordinate tests with the people responsible for the service.
- Do not commit passwords, tokens, or private credentials to Git.
- Avoid disabling TLS certificate verification.
- Stop the test if the target becomes unstable or unexpected impact appears.
- Do not interpret a single test as a definitive measure of production capacity.

## Troubleshooting

<details>
<summary><strong>Missing Python dependencies</strong></summary>

Install the required packages:

```bash
python -m pip install aiohttp rich
```

</details>

<details>
<summary><strong>Python version issue</strong></summary>

Check your installed version:

```bash
python --version
```

Use Python 3.10 or newer.

</details>

<details>
<summary><strong>Connection or SSL errors</strong></summary>

Verify the target URL, DNS resolution, network access, service availability, and TLS certificate configuration. Do not attempt to solve connection problems by blindly increasing request volume.

</details>

## Contributing

Contributions, bug reports, and suggestions are welcome.

1. Fork the repository.
2. Create a feature branch.
3. Make and test your changes in a controlled environment.
4. Open a pull request describing the change.

Please do not include credentials, private target details, or sensitive test data in issues or pull requests.

## License

No license has been specified yet. Add a `LICENSE` file before presenting this project as open source, and choose a license that matches your intended terms.

---

<div align="center">

**HAMMER**

*Measure responsibly. Understand deeply.*

</div>
