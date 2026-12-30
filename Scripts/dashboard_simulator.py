#!/usr/bin/env python3
"""Loopback-only dashboard demo. No recorder modules, probes or persistent state."""

import argparse
import secrets
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from random import Random
from threading import Lock

from flask import Flask, abort, jsonify, redirect, render_template, request

CHANNELS = {"160545": "Road", "161265": "Dispatcher", "160215": "Yard", "161415": "Maintenance"}
FAULTS = {
    "healthy": "Healthy",
    "stream": "Broadcastify disconnected",
    "cloud": "OneDrive backlog",
    "wifi": "Wi-Fi disconnected",
    "heat": "Temperature warning",
    "power": "Undervoltage",
    "sdr": "SDR disconnected",
    "vox": "Recorder failed",
    "reboot": "Reboot",
}


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


@lru_cache(maxsize=3000)
def traffic(hour, channel, mode):
    # Stable across refreshes. Daytime trains arrive in bursts with several replies.
    rng = Random(hour + channel)
    trains = rng.randrange(3, 10) if 6 <= datetime.fromtimestamp(hour).hour < 21 else rng.randrange(3)
    if mode == "quiet":
        return []
    if mode == "busy":
        trains = 60
    starts = [hour + rng.randrange(3480) for _ in range(trains)]
    return sorted(t + rng.randrange(120) for t in starts for _ in range(rng.randrange(1, 6)))


def service(name, ok=True):
    return dict(name=name, ok=ok, active="active" if ok else "failed", enabled="enabled")


class Simulator:
    def __init__(self, channels, now, mode="normal"):
        self.mode = mode
        self.channels = list(CHANNELS)[:channels]
        self.boot = now - 864000
        self.events = [(now - 900, "Network ok"), (now - 960, "Wi-Fi disconnected"), (self.boot, "Boot observed")]
        self.changes = [(now, "healthy")]

    def change(self, fault, now):
        if fault == "reboot":
            self.boot = now
        self.events.insert(0, (now, "Boot observed" if fault == "reboot" else "Recovery complete" if fault == "healthy" else FAULTS[fault]))
        del self.events[20:]
        self.changes.append((now, "healthy" if fault == "reboot" else fault))
        # Retain fault intervals so a stopped receiver leaves a gap after recovery.
        while len(self.changes) > 1 and self.changes[1][0] < now - 720 * 3600:
            self.changes.pop(0)

    def readings(self, now, length):
        end = now // 3600 * 3600
        rows, latest = [], {}
        outages = [(a, b, k) for (a, k), (b, _) in zip(self.changes, self.changes[1:] + [(now + 1, None)]) if k in ("vox", "sdr")]
        for hour in range(end - (length - 1) * 3600, end + 1, 3600):
            # One synthetic observation at each hour's end, or now for the current hour.
            at = min(hour + 3599, now)
            start, fault = next(((t, k) for t, k in reversed(self.changes) if t <= at), (0, "healthy"))
            pending = 45 + (at - start) // 30 if fault in ("wifi", "cloud") else at // 60 % 4
            metrics = {
                "temperature_c": [85 if fault == "heat" else 42 + (at // 15 + hour // 3600) % 9, 1],
                "network_ok": [int(fault != "wifi"), 1],
                "pending_recordings": [pending, 1],
                "clipping_ok": [1, 1],
                "rtl_airband.service": [int(fault != "sdr"), 1],
            }
            if fault != "wifi":
                metrics["signal_dbm"] = [-55 + (at // 15 + hour // 3600) % 8, 1]
            saves = {}
            for i, f in enumerate(self.channels):
                key = "freq" + f
                times = [t for t in traffic(hour, i, self.mode) if t <= now and not any(a <= t < b and (k == "sdr" or i == 0) for a, b, k in outages)]
                if times:
                    latest[key] = times[-1]
                saves[key] = len(times)
                metrics[f"vox@{key}.service"] = [int(fault != "vox" or i != 0), 1]
            rows.append(dict(epoch=hour, saves=saves, metrics=metrics, samples=1))
        return rows, latest

    def status(self, now):
        rows, latest = self.readings(now, 24)
        metrics = rows[-1]["metrics"]
        start, fault = self.changes[-1]
        net = fault != "wifi"
        cloud = net and fault != "cloud"
        stream = net and fault not in ("stream", "sdr")
        pending = metrics["pending_recordings"][0]
        level = "ok" if fault == "healthy" else "warn" if fault in ("heat", "power", "cloud") else "fail"
        channels = []
        for i, f in enumerate(self.channels):
            name = "freq" + f
            counts = [r["saves"][name] for r in rows]
            last = latest.get(name)
            recent = dict(hourly_saves=counts, hourly_end_epoch=rows[-1]["epoch"] + 3600, count=sum(counts), window_minutes=1440, total_bytes=sum(counts) * 60000, latest={"name": f"{name}-{last}.mp3"} if last else None)
            channels.append(
                dict(
                    name=name,
                    configured_name=name,
                    display_name=CHANNELS[f],
                    frequency_mhz=f[:3] + "." + f[3:],
                    pulse_monitor=name + ".monitor",
                    pulse_source_exists=True,
                    service=service(f"vox@{name}.service", fault != "vox" or i != 0),
                    recent_recordings=recent,
                    last_save={"age_seconds": now - last} if last else None,
                )
            )
        hardware = dict(
            model="Simulated Raspberry Pi",
            boot_time=iso(self.boot),
            temperature_c=metrics["temperature_c"][0],
            signal_dbm=metrics.get("signal_dbm", [None])[0],
            mem_used_mib=411,
            mem_total_mib=2048,
            watchdog_state="active",
            undervoltage=fault == "power",
            undervoltage_since_boot=any(t >= self.boot and k == "power" for t, k in self.changes),
            throttled=fault == "heat",
        )
        return dict(
            site="North Junction · Simulator",
            identity={"description": f"{self.mode.capitalize()} traffic"},
            host="demo",
            generated_at=iso(now),
            overall=level,
            runtime={"uptime_seconds": now - self.boot},
            channels=channels,
            services=[service("rtl_airband.service", fault != "sdr"), service("pulseaudio.service")],
            timers=[service("train-recorder-sync.timer")],
            pulse={"sources": [c["pulse_monitor"] for c in channels]},
            storage=dict(filesystems=[], pending_recordings=dict(count=pending, total_bytes=pending * 60000)),
            network=dict(ip_addresses=["192.0.2.1"] if net else [], wifi_ssid="Demo LAN" if net else None, latest_check=dict(overall="ok" if net else "fail", generated_at=iso(now))),
            rclone=dict(configured=True, reachable=cloud),
            events={"sync": {"age_seconds": now % 300 if cloud else 3600 + now - start}},
            reliability=dict(hardware=hardware, stream=dict(state="connected" if stream else "disconnected", as_of=iso(now)), incidents=[dict(time=iso(t), event=e) for t, e in self.events]),
            checks=[dict(name="Simulation", ok=fault == "healthy", message=FAULTS[fault], level=level)],
            software={"RailWave Pi": "Simulator"},
        )


def create_app(channels=2, mode="normal"):
    app = Flask(__name__, root_path=str(Path(__file__).resolve().parent))
    sim = Simulator(channels, int(time.time()), mode)
    lock = Lock()
    token = secrets.token_urlsafe()

    @app.get("/")
    def index():
        return render_template("dashboard.html", simulator=True, faults=FAULTS, selected=sim.changes[-1][1], token=token)

    @app.post("/simulate")
    def change():
        if request.form.get("token") != token or request.form.get("fault") not in FAULTS:
            abort(400)
        with lock:
            sim.change(request.form["fault"], int(time.time()))
        return redirect("/", 303)

    @app.get("/api/status")
    @app.get("/api/overview")
    def status():
        with lock:
            return jsonify(sim.status(int(time.time())))

    @app.get("/api/trends")
    def trends():
        with lock:
            return jsonify(sim.readings(int(time.time()), 720)[0])

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channels", type=int, choices=range(1, 5), default=2)
    parser.add_argument("--traffic", choices=("normal", "busy", "quiet"), default="normal")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    create_app(args.channels, args.traffic).run(host="127.0.0.1", port=args.port, debug=False)
