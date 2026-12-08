# DeskPulse

> **Guide & Preview:** [amarnl.github.io/guides/deskpulse.html](https://amarnl.github.io/guides/deskpulse.html) · **Hub:** [amarnl.github.io](https://amarnl.github.io/)

> **Status:** v0.1.0 (Working)

Lightweight terminal dashboard for CPU utilization, disk usage, network info, host TCP latency, and system/coding-session uptime — built with Python 3.12 stdlib.

## Features (v0.1.0)

- One-shot and `--live` auto-refreshing terminal dashboard
- CPU core count & utilization, disk usage, and primary network interface/IP metrics
- Concurrent TCP host latency probes (`--target host:port`) with `green`/`amber`/`red` health status
- System uptime + coding session uptime with break reminder (`--break-mins`)
- Machine-readable `--json` output mode

## Usage

```bash
# One-shot terminal dashboard
python src/main.py --target 1.1.1.1:443 --target 127.0.0.1:8080

# Live refreshing terminal dashboard (every 2s)
python src/main.py --live --interval 2 --target 1.1.1.1:443

# JSON snapshot output
python src/main.py --target 1.1.1.1:443 --json
```

## Testing

```bash
python -m unittest discover -s tests -v
```
