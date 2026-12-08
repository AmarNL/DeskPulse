"""DeskPulse v0.1.0 — Terminal live/one-shot dashboard for CPU, disk, network, host latency & uptime."""

from __future__ import annotations

import argparse
import concurrent.futures
import ctypes
import json
import os
import platform
import shutil
import socket
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


VERSION = "0.1.0"


def format_duration(seconds: float) -> str:
    """Format seconds into 'Xd Xh Xm Xs'."""
    total = max(0, int(seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours or days:
        parts.append(f"{hours}h")
    if mins or hours or days:
        parts.append(f"{mins}m")
    parts.append(f"{secs}s")
    return " ".join(parts)


def get_system_uptime_seconds() -> float | None:
    """Return OS uptime in seconds using stdlib/ctypes."""
    system = platform.system().lower()
    if system == "windows":
        try:
            get_tick = ctypes.windll.kernel32.GetTickCount64  # type: ignore[attr-defined]
            get_tick.restype = ctypes.c_uint64
            return round(get_tick() / 1000.0, 1)
        except Exception:
            return None
    proc_uptime = Path("/proc/uptime")
    if proc_uptime.exists():
        try:
            return round(float(proc_uptime.read_text(encoding="utf-8").split()[0]), 1)
        except Exception:
            return None
    return None


def _windows_cpu_times() -> tuple[int, int, int] | None:
    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]

    def to_int(ft: FILETIME) -> int:
        return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

    idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
    ok = ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))  # type: ignore[attr-defined]
    if not ok:
        return None
    return to_int(idle), to_int(kernel), to_int(user)


def get_cpu_metrics(sample_sec: float = 0.1) -> dict[str, Any]:
    """Collect CPU core count, utilization percent, and load average when available."""
    cores = os.cpu_count() or 1
    load_avg: list[float] | None = None
    if hasattr(os, "getloadavg"):
        try:
            load_avg = [round(x, 2) for x in os.getloadavg()]
        except OSError:
            load_avg = None

    cpu_percent: float | None = None
    if platform.system().lower() == "windows":
        t1 = _windows_cpu_times()
        if t1 is not None:
            time.sleep(max(0.02, sample_sec))
            t2 = _windows_cpu_times()
            if t2 is not None:
                idle_d = t2[0] - t1[0]
                total_d = (t2[1] - t1[1]) + (t2[2] - t1[2])
                if total_d > 0:
                    cpu_percent = round(max(0.0, min(100.0, (1.0 - idle_d / total_d) * 100.0)), 1)
    elif Path("/proc/stat").exists():
        try:
            def read_proc_stat() -> tuple[int, int]:
                parts = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0].split()[1:]
                vals = [int(x) for x in parts]
                idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
                return idle, sum(vals)

            i1, tot1 = read_proc_stat()
            time.sleep(max(0.02, sample_sec))
            i2, tot2 = read_proc_stat()
            dt = tot2 - tot1
            if dt > 0:
                cpu_percent = round(max(0.0, min(100.0, (1.0 - (i2 - i1) / dt) * 100.0)), 1)
        except Exception:
            cpu_percent = None

    if cpu_percent is None and load_avg is not None:
        cpu_percent = round(min(100.0, (load_avg[0] / cores) * 100.0), 1)

    return {"cores": cores, "percent": cpu_percent, "load_avg": load_avg}


def get_disk_metrics(path: str | None = None) -> dict[str, Any]:
    """Collect disk usage metrics for the given path (default: root/system drive)."""
    target = path or (os.environ.get("SystemDrive", "C:") + "\\" if platform.system().lower() == "windows" else "/")
    usage = shutil.disk_usage(target)
    gb = 1024**3
    pct = round((usage.used / usage.total) * 100.0, 1) if usage.total else 0.0
    return {
        "path": target,
        "total_gb": round(usage.total / gb, 2),
        "used_gb": round(usage.used / gb, 2),
        "free_gb": round(usage.free / gb, 2),
        "percent": pct,
    }


def get_network_metrics() -> dict[str, Any]:
    """Collect hostname, primary local IP, and optional Linux /proc/net/dev totals."""
    hostname = socket.gethostname()
    local_ip = "127.0.0.1"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("1.1.1.1", 80))
            local_ip = s.getsockname()[0]
    except OSError:
        try:
            local_ip = socket.gethostbyname(hostname)
        except OSError:
            pass

    rx_mb: float | None = None
    tx_mb: float | None = None
    proc_net = Path("/proc/net/dev")
    if proc_net.exists():
        try:
            rx_total = 0
            tx_total = 0
            for line in proc_net.read_text(encoding="utf-8").splitlines()[2:]:
                iface, rest = line.split(":", 1)
                if iface.strip() == "lo":
                    continue
                cols = rest.split()
                rx_total += int(cols[0])
                tx_total += int(cols[8])
            rx_mb = round(rx_total / (1024**2), 2)
            tx_mb = round(tx_total / (1024**2), 2)
        except Exception:
            pass

    return {"hostname": hostname, "local_ip": local_ip, "rx_mb": rx_mb, "tx_mb": tx_mb}


def probe_tcp_host(spec: str, timeout: float = 1.0) -> dict[str, Any]:
    """Probe a 'host:port' target via TCP connect and measure latency in ms."""
    if ":" in spec:
        host, port_s = spec.rsplit(":", 1)
        port = int(port_s)
    else:
        host, port = spec, 443
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            lat = round((time.perf_counter() - start) * 1000.0, 2)
            return {"target": f"{host}:{port}", "online": True, "latency_ms": lat, "error": None}
    except OSError as exc:
        return {"target": f"{host}:{port}", "online": False, "latency_ms": None, "error": str(exc)}


def collect_snapshot(
    targets: list[str],
    session_start: float,
    break_mins: int = 50,
    disk_path: str | None = None,
    timeout: float = 1.0,
) -> dict[str, Any]:
    """Collect a complete DeskPulse telemetry snapshot."""
    cpu = get_cpu_metrics()
    disk = get_disk_metrics(disk_path)
    network = get_network_metrics()
    sys_up = get_system_uptime_seconds()
    session_up = round(max(0.0, time.monotonic() - session_start), 1)
    break_due = session_up >= break_mins * 60

    hosts: list[dict[str, Any]] = []
    if targets:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(targets))) as pool:
            hosts = list(pool.map(lambda t: probe_tcp_host(t, timeout=timeout), targets))

    offline_count = sum(1 for h in hosts if not h["online"])
    health = "green"
    if offline_count > 0 or (disk["percent"] >= 90.0):
        health = "red" if offline_count == len(hosts) and hosts else "amber"
    elif cpu["percent"] is not None and cpu["percent"] >= 85.0:
        health = "amber"

    return {
        "version": VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "health": health,
        "cpu": cpu,
        "disk": disk,
        "network": network,
        "uptime": {
            "system_seconds": sys_up,
            "system_human": format_duration(sys_up) if sys_up is not None else "n/a",
            "session_seconds": session_up,
            "session_human": format_duration(session_up),
            "break_due": break_due,
        },
        "hosts": hosts,
    }


def _bar(percent: float | None, width: int = 20) -> str:
    if percent is None:
        return "[" + "?" * width + "]"
    filled = int(round((max(0.0, min(100.0, percent)) / 100.0) * width))
    return "[" + "#" * filled + "-" * (width - filled) + "]"


def render_terminal(snap: dict[str, Any]) -> str:
    """Render a clean terminal dashboard string from a snapshot."""
    cpu = snap["cpu"]
    disk = snap["disk"]
    net = snap["network"]
    up = snap["uptime"]
    cpu_pct = f"{cpu['percent']}%" if cpu["percent"] is not None else "n/a"
    lines = [
        f"=== DeskPulse v{snap['version']} [{snap['health'].upper()}] ===",
        f"Host: {net['hostname']} ({net['local_ip']})  |  Time: {snap['timestamp']}",
        f"CPU : {_bar(cpu['percent'])} {cpu_pct} ({cpu['cores']} cores)",
        f"Disk: {_bar(disk['percent'])} {disk['percent']}% ({disk['used_gb']}/{disk['total_gb']} GB @ {disk['path']})",
        f"Up  : System {up['system_human']}  |  Session {up['session_human']}" + ("  [BREAK DUE]" if up["break_due"] else ""),
    ]
    if net["rx_mb"] is not None and net["tx_mb"] is not None:
        lines.append(f"Net : RX {net['rx_mb']} MB  |  TX {net['tx_mb']} MB")
    if snap["hosts"]:
        lines.append("-- Host Latency --")
        for h in snap["hosts"]:
            state = "UP  " if h["online"] else "DOWN"
            lat = f"{h['latency_ms']} ms" if h["latency_ms"] is not None else "timeout"
            lines.append(f"  [{state}] {h['target']:<24} {lat}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deskpulse",
        description=f"DeskPulse v{VERSION} — terminal CPU, disk, network, host latency & uptime dashboard.",
    )
    parser.add_argument("--version", action="version", version=f"DeskPulse v{VERSION}")
    parser.add_argument("--live", action="store_true", help="Continuously refresh the terminal dashboard")
    parser.add_argument("--interval", type=float, default=2.0, help="Refresh interval in seconds for --live (default: 2.0)")
    parser.add_argument("--iterations", type=int, default=0, help="Max refresh iterations in --live mode (0 = infinite)")
    parser.add_argument("--target", action="append", help="Host[:port] to monitor (repeatable; default: 1.1.1.1:443)")
    parser.add_argument("--disk", help="Disk path to inspect")
    parser.add_argument("--break-mins", type=int, default=50, help="Session break reminder threshold in minutes (default: 50)")
    parser.add_argument("--timeout", type=float, default=1.0, help="Host TCP probe timeout in seconds (default: 1.0)")
    parser.add_argument("--json", action="store_true", help="Output telemetry snapshot as JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    targets = args.target if args.target is not None else ["1.1.1.1:443"]
    session_start = time.monotonic()

    if not args.live:
        snap = collect_snapshot(targets, session_start, break_mins=args.break_mins, disk_path=args.disk, timeout=args.timeout)
        print(json.dumps(snap, indent=2) if args.json else render_terminal(snap))
        return 0

    count = 0
    try:
        while True:
            snap = collect_snapshot(targets, session_start, break_mins=args.break_mins, disk_path=args.disk, timeout=args.timeout)
            if args.json:
                print(json.dumps(snap), flush=True)
            else:
                print("\033[2J\033[H" + render_terminal(snap), flush=True)
            count += 1
            if args.iterations > 0 and count >= args.iterations:
                break
            time.sleep(max(0.1, args.interval))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
