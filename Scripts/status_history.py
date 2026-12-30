#!/usr/bin/env python3
"""Maintain a small rolling status history for the dashboard."""

from __future__ import annotations

import argparse
import json
import math
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import reliability
import status_json


STATE_DIR = Path(os.environ.get("TRAIN_RECORDER_STATE_DIR", "/var/lib/train-recorder"))
HISTORY_FILE = Path(os.environ.get("STATUS_HISTORY_FILE", str(STATE_DIR / "status-history.json")))
DEFAULT_RETENTION_HOURS = int(os.environ.get("STATUS_HISTORY_RETENTION_HOURS", "24"))


def parse_time(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else None
    except (AttributeError, TypeError, ValueError):
        return None


def compact_snapshot(status: dict[str, Any]) -> dict[str, Any]:
    hardware = status.get("reliability", {}).get("hardware", {})
    services = list(status.get("services", []))
    services.extend(c["service"] for c in status.get("channels", []) if "service" in c)
    latest_network = status.get("network", {}).get("latest_check", {})
    checks = [item for item in status.get("checks", []) if isinstance(item, dict)]
    operational_issues = [item for item in checks if not item.get("ok") and item.get("name") != "SOX clipping"]
    operational_failures = sum(1 for item in operational_issues if item.get("level") == "fail")
    operational_warnings = sum(1 for item in operational_issues if item.get("level") == "warn")
    operational_overall = "fail" if operational_failures else "warn" if operational_warnings else "ok"
    return {
        "generated_at": status.get("generated_at"),
        "signal_dbm": hardware.get("signal_dbm"),
        "temperature_c": hardware.get("temperature_c"),
        "services_ok": {service["name"]: service["ok"] for service in services},
        "overall": status.get("overall"),
        "operational_overall": operational_overall,
        "operational_failures": operational_failures,
        "operational_warnings": operational_warnings,
        "failures": status.get("summary", {}).get("failures", 0),
        "warnings": status.get("summary", {}).get("warnings", 0),
        "sync_age_seconds": (status.get("events", {}).get("sync") or {}).get("age_seconds"),
        "health_age_seconds": (status.get("events", {}).get("health") or {}).get("age_seconds"),
        "wifi_check_overall": latest_network.get("overall") if latest_network.get("available") and not latest_network.get("stale") else None,
        "pending_recordings": status.get("storage", {}).get("pending_recordings", {}).get("count", 0),
        "pending_bytes": status.get("storage", {}).get("pending_recordings", {}).get("total_bytes", 0),
        "clipping_count": status.get("clipping", {}).get("count", 0),
        "clipping_ok": status.get("clipping", {}).get("ok", True),
        "uptime_seconds": status.get("runtime", {}).get("uptime_seconds"),
    }


def load_history(path: Path = HISTORY_FILE) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError, RecursionError):
        return []
    if isinstance(data, dict):
        data = data.get("snapshots", [])
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def prune_history(snapshots: list[dict[str, Any]], retention_hours: int) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=retention_hours)
    kept: list[dict[str, Any]] = []
    for item in snapshots:
        generated = parse_time(str(item.get("generated_at", "")))
        if generated and cutoff <= generated <= now and all(type(item.get(k, 0)) is int for k in ("pending_recordings", "clipping_count")):
            kept.append(item)
    return kept


def write_history(snapshots: list[dict[str, Any]], path: Path = HISTORY_FILE, retention_hours: int = DEFAULT_RETENTION_HOURS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "retention_hours": retention_hours,
        "snapshots": snapshots,
    }
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
            tmp_path = Path(tmp.name)
            json.dump(payload, tmp, indent=2, sort_keys=True)
            tmp.write("\n")
        tmp_path.chmod(0o644)
        tmp_path.replace(path)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def summarize(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    failures = sum(1 for item in snapshots if item.get("failures", 0))
    warnings = sum(1 for item in snapshots if item.get("warnings", 0))
    operational_failures = sum(1 for item in snapshots if item.get("operational_failures", 0))
    operational_warnings = sum(1 for item in snapshots if item.get("operational_warnings", 0))
    wifi_failures = sum(1 for item in snapshots if item.get("wifi_check_overall") == "fail")
    clipping_snapshots = sum(1 for item in snapshots if item.get("clipping_count", 0))
    clipping_warning_snapshots = sum(1 for item in snapshots if item.get("clipping_ok") is False)
    max_pending = max((int(item.get("pending_recordings") or 0) for item in snapshots), default=0)
    clipping_total = sum(int(item.get("clipping_count") or 0) for item in snapshots)
    latest = snapshots[-1] if snapshots else {}
    latest_time = parse_time(str(latest.get("generated_at", ""))) if latest else None
    latest_age = None
    if latest_time:
        latest_age = max(0, int((datetime.now(timezone.utc) - latest_time).total_seconds()))
    return {
        "snapshots": len(snapshots),
        "latest_generated_at": latest.get("generated_at"),
        "latest_age_seconds": latest_age,
        "latest_overall": latest.get("overall"),
        "latest_operational_overall": latest.get("operational_overall", latest.get("overall")),
        "failure_snapshots": failures,
        "warning_snapshots": warnings,
        "operational_failure_snapshots": operational_failures,
        "operational_warning_snapshots": operational_warnings,
        "wifi_failure_snapshots": wifi_failures,
        "clipping_snapshots": clipping_snapshots,
        "clipping_warning_snapshots": clipping_warning_snapshots,
        "max_pending_recordings": max_pending,
        "clipping_total": clipping_total,
    }


HOURLY_FILE = STATE_DIR / "hourly-history.json"
SAVES_FILE = STATE_DIR / "recording-hours.json"


def number(value):
    return (type(value) is int and value.bit_length() <= 63) or (type(value) is float and math.isfinite(value))


def valid_hour(row, field):
    epoch = row.get("epoch")
    values = row.get(field)
    if type(epoch) is not int or epoch % 3600 or not isinstance(values, dict):
        return False
    for pair in values.values():
        if not isinstance(pair, list) or len(pair) != 2 or not all(number(n) for n in pair):
            return False
        if field == "channels":
            count, last = pair
            if type(count) is not int or count < 0:
                return False
            if (count == 0 and last != 0) or (count > 0 and not epoch <= last < epoch + 3600):
                return False
        elif type(pair[1]) is not int or pair[1] <= 0:
            return False
    return field == "channels" or (type(row.get("samples")) is int and row["samples"] > 0)


def recording_hours(recordings, *, persist=False, now=None):
    """Merge deduplicated journal epochs with the last timer checkpoint.

    Each hour has its own high-water mark per channel. Losing older journal
    lines, including during a reboot, must never subtract a recorded save.
    No recording paths, filenames or individual event lists are persisted.
    """
    current = int(now if now is not None else datetime.now(timezone.utc).timestamp()) // 3600 * 3600
    saved = [row for row in load_history(SAVES_FILE) if valid_hour(row, "channels")]
    rows = {item["epoch"]: item for item in saved if current - 720 * 3600 < item.get("epoch", 0) <= current}
    changed = len(rows) != len(saved)
    for name, times in recordings.items():
        for stamp in sorted(times):
            hour = int(stamp) // 3600 * 3600
            if not current - 720 * 3600 < hour <= current:
                continue
            values = rows.setdefault(hour, {"epoch": hour, "channels": {}})["channels"]
            count, last = values.get(name, [0, 0])
            if stamp > last:
                values[name] = [count + 1, stamp]
                changed = True
        # Only infer a quiet hour when a successful probe actually ran.
        current_values = rows.setdefault(current, {"epoch": current, "channels": {}})["channels"]
        if name not in current_values:
            current_values[name] = [0, 0]
            changed = True
    # A Pi can start with a stale clock. Keep the newer checkpoint intact until time catches up.
    if persist and changed and not any(row["epoch"] > current for row in saved):
        write_history([rows[k] for k in sorted(rows)], SAVES_FILE, retention_hours=720)
    return {hour: {name: pair[0] for name, pair in row["channels"].items()} for hour, row in rows.items()}


def add_recording_counts(payload, recordings):
    """Overlay current journal data on the persisted hourly series without writing."""
    end = (int(parse_time(payload["generated_at"]).timestamp()) // 3600 + 1) * 3600
    hours = recording_hours(recordings, now=end - 1)
    for channel in payload["channels"]:
        recent = channel["recent_recordings"]
        recent["hourly_end_epoch"] = end
        recent["hourly_saves"] = [hours.get(hour, {}).get(channel["name"]) for hour in range(end - 86400, end, 3600)]


def aggregate_hours(snapshots):
    """Keep sums and sample counts so multi-hour means weight observations equally."""
    hours = {}
    for snap in snapshots:
        at = parse_time(snap.get("generated_at", ""))
        if not at:
            continue
        hour = int(at.timestamp()) // 3600 * 3600
        row = hours.setdefault(hour, {"epoch": hour, "samples": 0, "metrics": {}})
        row["samples"] += 1
        values = {key: snap.get(key) for key in ("temperature_c", "signal_dbm", "pending_recordings")}
        if snap.get("wifi_check_overall") in ("ok", "warn", "fail"):
            values["network_ok"] = snap["wifi_check_overall"] == "ok"
        values["clipping_ok"] = snap.get("clipping_ok")
        if isinstance(snap.get("services_ok"), dict):
            values.update(snap["services_ok"])
        for key, value in values.items():
            if not isinstance(value, bool) and not number(value):
                continue
            pair = row["metrics"].setdefault(key, [0, 0])
            pair[0] += value
            pair[1] += 1
    return hours


def trend_hours(snapshots, persist=False, *, now=None):
    # Archive completed hours once. Never rewrite an old hour with just
    # the tail still present in the rolling snapshot file.
    now = int(now if now is not None else datetime.now(timezone.utc).timestamp()) // 3600 * 3600
    saved = [row for row in load_history(HOURLY_FILE) if valid_hour(row, "metrics")]
    hours = {row["epoch"]: row for row in saved if now - 720 * 3600 < row.get("epoch", 0) < now}
    recent = aggregate_hours(snapshots)
    for hour, row in recent.items():
        if now - 720 * 3600 < hour < now:
            hours.setdefault(hour, row)
    complete = [hours[key] for key in sorted(hours)]
    if persist and complete != saved and not any(row["epoch"] >= now for row in saved):
        write_history(complete, HOURLY_FILE, retention_hours=720)
    return complete + ([recent[now]] if now in recent else [])


def append_snapshot(retention_hours: int = DEFAULT_RETENTION_HOURS) -> dict[str, Any]:
    snapshots = prune_history(load_history(), retention_hours)
    reliability.update()
    recordings = {}
    snapshots.append(compact_snapshot(status_json.collect_status(recordings=recordings)))
    recording_hours(recordings, persist=True)
    snapshots = prune_history(snapshots, retention_hours)
    write_history(snapshots, retention_hours=retention_hours)
    trend_hours(snapshots, persist=True)
    return {"path": str(HISTORY_FILE), "summary": summarize(snapshots)}


def read_payload(retention_hours: int = DEFAULT_RETENTION_HOURS) -> dict[str, Any]:
    snapshots = prune_history(load_history(), retention_hours)
    return {
        "path": str(HISTORY_FILE),
        "retention_hours": retention_hours,
        "summary": summarize(snapshots),
        "snapshots": snapshots,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Maintain RailWave Pi status history")
    parser.add_argument("--json", action="store_true", help="print the current history as JSON")
    parser.add_argument("--no-write", action="store_true", help="do not append a new snapshot")
    parser.add_argument("--retention-hours", type=int, default=DEFAULT_RETENTION_HOURS)
    args = parser.parse_args()

    if args.no_write:
        payload = read_payload(args.retention_hours)
    else:
        payload = append_snapshot(args.retention_hours)

    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        summary = payload["summary"]
        print("history snapshots={snapshots} failures={failure_snapshots} warnings={warning_snapshots} wifi_failures={wifi_failure_snapshots} max_pending={max_pending_recordings}".format(**summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
