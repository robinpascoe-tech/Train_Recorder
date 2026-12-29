#!/usr/bin/env python3
"""Small read-only Flask dashboard for RailWave Pi."""

from __future__ import annotations

import os
import platform
import time
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path

from flask import Flask, jsonify, render_template

import status_history
import status_json


app = Flask(__name__, root_path=str(Path(__file__).resolve().parent))

DASHBOARD_STATUS_CACHE_SECONDS = float(os.environ.get("DASHBOARD_STATUS_CACHE_SECONDS", "10"))
_STATUS_CACHE: dict[str, object] = {
    "expires_at": 0.0,
    "payload": None,
}


@lru_cache(maxsize=1)
def software_versions():
    versions = {"Python": platform.python_version(), "Flask": version("flask"), "Kernel": platform.release()}
    packages = status_json.run_cmd(["dpkg-query", "-W", "-f=${Package}\t${Version}\n", "pulseaudio", "sox", "rclone"], timeout=2)
    for line in packages["stdout"].splitlines():
        name, separator, value = line.partition("\t")
        if separator:
            versions[name] = value
    return versions


def dashboard_status(force: bool = False) -> dict:
    now = time.monotonic()
    cached = _STATUS_CACHE.get("payload")
    expires_at = float(_STATUS_CACHE.get("expires_at", 0.0))
    if not force and isinstance(cached, dict) and now < expires_at:
        return dict(cached)

    payload = status_json.collect_status()
    payload["site"] = os.environ.get("DASHBOARD_SITE_NAME") or payload.get("host")
    payload["software"] = software_versions()
    payload["history"] = status_history.read_payload()
    _STATUS_CACHE["payload"] = payload
    _STATUS_CACHE["expires_at"] = now + max(0.0, DASHBOARD_STATUS_CACHE_SECONDS)
    return dict(payload)


def render_page() -> str:
    with app.app_context():
        return render_template("dashboard.html", overall=dashboard_status()["overall"])


@app.route("/api/trends")
def api_trends():
    return jsonify(status_history.trend_hours(status_history.load_history()))


@app.route("/")
def index() -> str:
    return render_page()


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
