#!/usr/bin/env python3
"""Small read-only Flask dashboard for RailWave Pi."""

from __future__ import annotations

import os
import platform
import re
import time
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path
from threading import Lock

from flask import Flask, jsonify, render_template

import status_history
import status_json


app = Flask(__name__, root_path=str(Path(__file__).resolve().parent))

DASHBOARD_STATUS_CACHE_SECONDS = float(os.environ.get("DASHBOARD_STATUS_CACHE_SECONDS", "10"))
_COLLECT_LOCK = Lock()
_STATUS_CACHE: dict[str, object] = {
    "expires_at": 0.0,
    "payload": None,
}


@lru_cache(maxsize=1)
def software_versions():
    versions = {"RailWave Pi": "v1.6.0-dev", "Python": platform.python_version(), "Flask": version("flask"), "Kernel": platform.release()}
    try:
        versions["Operating system"] = platform.freedesktop_os_release().get("PRETTY_NAME")
    except OSError:
        versions["Operating system"] = None
    root = Path(__file__).resolve().parent.parent
    for label, args in (("Git commit", ["rev-parse", "--short", "HEAD"]), ("Git branch", ["branch", "--show-current"])):
        versions[label] = None
        if (root / ".git").exists():
            result = status_json.run_cmd(["git", "-C", str(root), *args], timeout=2)
            if result["ok"]:
                versions[label] = result["stdout"] or "Detached"
    # Read the startup banner. Invoking the receiver can contend for the SDR.
    banner = status_json.run_cmd(["journalctl", "-b", "-u", "rtl_airband.service", "--grep=^RTLSDR-Airband version ", "-n", "1", "-o", "cat", "--no-pager"], timeout=3)
    match = re.match(r"RTLSDR-Airband version ([A-Za-z0-9._+-]+)", banner["stdout"])
    versions["RTLSDR-Airband"] = match[1] if match else None
    packages = status_json.run_cmd(["dpkg-query", "-W", "-f=${Package}\t${Version}\n", "pulseaudio", "sox", "rclone"], timeout=2)
    for line in packages["stdout"].splitlines():
        name, separator, value = line.partition("\t")
        if separator:
            versions[name] = value
    return versions


def dashboard_status(force: bool = False) -> dict:
    # Flask serves concurrent requests. Collapse a burst into one collection.
    with _COLLECT_LOCK:
        return _cached_status(force)


def _cached_status(force):
    now = time.monotonic()
    cached = _STATUS_CACHE.get("payload")
    expires_at = float(_STATUS_CACHE.get("expires_at", 0.0))
    if not force and isinstance(cached, dict) and now < expires_at:
        return dict(cached)

    recordings = {}
    payload = status_json.collect_status(dashboard=True, recordings=recordings)
    status_history.add_recording_counts(payload, recordings)
    payload["site"] = os.environ.get("DASHBOARD_SITE_NAME") or payload.get("identity", {}).get("name") or payload.get("host")
    payload["software"] = software_versions()
    payload["history"] = status_history.read_payload()
    history = payload["history"]["summary"]
    enabled = any(t["name"] == "train-recorder-status-history.timer" and t["ok"] for t in payload["timers"])
    if (enabled or history.get("latest_generated_at")) and not status_json.fresh_timestamp(history.get("latest_generated_at")):
        status_json.add_check(payload["checks"], "History", "warn", False, "History sample missing or older than 15 minutes")
        payload["summary"]["warnings"] += 1
        payload["summary"]["checks"] = len(payload["checks"])
        if payload["overall"] == "ok":
            payload["overall"] = "warn"
    _STATUS_CACHE["payload"] = payload
    _STATUS_CACHE["expires_at"] = time.monotonic() + max(0.0, DASHBOARD_STATUS_CACHE_SECONDS)
    return dict(payload)


def render_page() -> str:
    with app.app_context():
        return render_template("dashboard.html")


@app.route("/api/trends")
def api_trends():
    rows = {row["epoch"]: row for row in status_history.trend_hours(status_history.load_history())}
    for hour, counts in status_history.recording_hours({}).items():
        rows.setdefault(hour, {"epoch": hour, "metrics": {}, "samples": 0})["saves"] = counts
    return jsonify([rows[key] for key in sorted(rows)])


@app.route("/")
def index() -> str:
    return render_page()


@app.route("/api/overview")
def api_overview():
    payload = dashboard_status()
    # Charts load their own samples on demand. Keep /api/status compatible.
    payload["history"] = {key: value for key, value in payload.get("history", {}).items() if key != "snapshots"}
    return jsonify(payload)


@app.route("/api/status")
def api_status():
    return jsonify(dashboard_status())


@app.route("/api/history")
def api_history():
    return jsonify(status_history.read_payload())


def main() -> None:
    host = os.environ.get("DASHBOARD_HOST", "0.0.0.0")
    port = int(os.environ.get("DASHBOARD_PORT", "8080"))
    app.run(host=host, port=port)


if __name__ == "__main__":
    main()
