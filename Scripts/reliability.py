"""Bounded, sanitized recorder evidence. Only the history timer writes state."""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

STATE = Path(os.getenv("TRAIN_RECORDER_STATE_DIR", "/var/lib/train-recorder")) / "incidents.json"
DAY = 86400
STREAM = {
    "Connected to ": "Stream connected",
    "Lost connection to ": "Stream disconnected",
    "Could not connect to ": "Stream connection failed",
    "Trying to reconnect to ": "Stream retry",
}
KERNEL = {
    r"under.voltage detected": "Undervoltage",
    r"mmc.*(error|timeout)|I/O error.*mmc|EXT4-fs error": "Storage error",
    r"usb .*disconnect|usb .*error|device descriptor read": "USB fault or removal",
    r"watchdog.*(lockup|timeout detected)": "Watchdog warning",
    r"out of memory:|oom-kill:": "Out of memory",
}
PATTERN = "|".join([*STREAM, *KERNEL, "CTRL-EVENT-DISCONNECTED", "Failed with result", "Stopped rtl_airband", "Starting rtl_airband", "Started rtl_airband", "rtlsdr.*(error|failed|lost)", "action (ok|fail)", "network=(ok|warn|fail)"])


def read(path):
    try:
        return Path(path).read_text().strip("\x00 \n")
    except OSError:
        return ""


def command(*args):
    try:
        return subprocess.check_output(args, timeout=8, text=True, stderr=subprocess.PIPE).strip()
    except subprocess.CalledProcessError as exc:
        # journalctl --grep exits 1 on an empty interval.
        if args[0] == "journalctl" and exc.returncode == 1 and not exc.stderr:
            return ""
        return None
    except (OSError, subprocess.SubprocessError):
        return None


def stamp(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds") if epoch else None


def hardware():
    mem = {key: int(value) // 1024 for key, value in re.findall(r"^(\w+):\s+(\d+)", read("/proc/meminfo"), re.M)}
    signal = re.search(r"^\s*\S+:\s+\w+\s+\S+\s+(-?\d+)", read("/proc/net/wireless"), re.M)
    revision = re.search(r"^Revision\s*:\s*(\w+)", read("/proc/cpuinfo"), re.M)
    temp = read("/sys/class/thermal/thermal_zone0/temp")
    raw = command("vcgencmd", "get_throttled") or ""
    bits = int(raw.split("=")[1], 16) if re.fullmatch(r"throttled=0x[\da-fA-F]+", raw) else None
    wd = "/sys/class/watchdog/watchdog0/"
    result = {
        "model": read("/proc/device-tree/model") or None,
        "revision": revision[1] if revision else None,
        "temperature_c": round(int(temp) / 1000, 1) if temp.isdigit() else None,
        "signal_dbm": int(signal[1]) if signal else None,
        "watchdog_config": command("systemctl", "show", "-p", "RuntimeWatchdogUSec", "--value"),
        "watchdog_state": read(wd + "state") or None,
        "watchdog_timeout_s": read(wd + "timeout") or None,
        "watchdog_bootstatus": read(wd + "bootstatus") or None,
        "boot_time": stamp(boot_epoch()),
    }
    for name, free in (("Mem", "MemAvailable"), ("Swap", "SwapFree")):
        total = mem.get(name + "Total")
        result[name.lower() + "_total_mib"] = total
        result[name.lower() + "_used_mib"] = total - mem[free] if total is not None and free in mem else None
    for name, bit in (("undervoltage", 0), ("throttled", 2)):
        for suffix, offset in (("", 0), ("_since_boot", 16)):
            result[name + suffix] = bool(bits & (1 << (bit + offset))) if bits is not None else None
    return result


def boot_epoch():
    match = re.search(r"^btime (\d+)", read("/proc/stat"), re.M)
    return int(match[1]) if match else None


def classify(record):
    """Only return fixed labels. Journal messages can contain stream credentials."""
    msg = record.get("MESSAGE")
    if not isinstance(msg, str):
        return None
    unit = record.get("UNIT") or record.get("_SYSTEMD_UNIT", "")
    if record.get("_TRANSPORT") == "kernel":
        return next((label for pattern, label in KERNEL.items() if re.search(pattern, msg, re.I)), None)
    if unit == "rtl_airband.service":
        for prefix, label in STREAM.items():
            if msg.startswith(prefix):
                return label
        if msg.startswith(("Stopped ", "Starting ", "Started ")) or "Failed with result" in msg:
            return "Stream state unknown"
        if re.search("rtlsdr.*(error|failed|lost)", msg, re.I):
            return "SDR error"
    if "Failed with result" in msg:
        if unit.startswith("vox@"):
            return "Recorder failed"
        return {"pulseaudio.service": "PulseAudio failed", "train-recorder-sync.service": "Sync failed"}.get(unit)
    if unit == "wpa_supplicant.service" and "CTRL-EVENT-DISCONNECTED" in msg:
        return "Wi-Fi disconnected"
    if unit == "train-recorder-wifi-check.service":
        if msg.startswith(("action ok ", "action fail ")) and "reboot gate" not in msg:
            return "Network recovery attempted"
        for state in ("ok", "warn", "fail"):
            if msg.startswith("network=" + state):
                return "Network " + state
    return None


def load():
    try:
        data = json.loads(read(STATE))
        if isinstance(data, dict) and isinstance(data.get("events"), list):
            return data
    except ValueError:
        pass
    return {"events": []}


def update():
    now = int(time.time())
    state = load()
    events = state["events"]
    boot = read("/proc/sys/kernel/random/boot_id")
    start = now - DAY
    last = state.get("through", 0)
    boot_marker = None
    if state.get("boot") != boot:
        if last:
            events.append([last, "Stream state unknown"])
        # The Pi may correct its clock after starting the stream. Order the
        # boot marker before the earliest current-boot journal evidence.
        events.append([boot_epoch() or now, "Boot observed"])
        boot_marker = events[-1]
        state["boot"] = boot
        state["network"] = None
        state["power"] = []
    elif last <= now:
        start = max(start, last)
        if now - last > 900:
            events.append([last, "Stream state unknown"])
    output = command("journalctl", "-b", "--since", f"@{start}", "--until", f"@{now}", "--no-pager", "--case-sensitive=no", "-g", PATTERN, "-n", "501", "-o", "json", "--output-fields=MESSAGE,_SYSTEMD_UNIT,UNIT,_TRANSPORT")
    if output is None:
        print("Incident journal unavailable. Keeping previous evidence.", file=sys.stderr)
        return
    rows = output.splitlines()
    if len(rows) > 500:
        events.append([start, "Stream state unknown"])
        events.append([now, "Journal sample truncated"])
    # journalctl -g -n implies reverse order.
    for line in reversed(rows):
        record = json.loads(line)
        label = classify(record)
        when = int(record["__REALTIME_TIMESTAMP"]) // 1000000
        if boot_marker:
            boot_marker[0] = min(boot_marker[0], when)
        if not label or when >= now:
            continue
        if label in ("Network ok", "Network warn", "Network fail"):
            if label == state.get("network"):
                continue
            state["network"] = label
        if label == "Network recovery attempted" and events and events[-1] == [when, label]:
            continue
        events.append([when, label])
    host = hardware()
    power = [key for key in ("undervoltage_since_boot", "throttled_since_boot") if host[key]]
    for flag in power:
        if flag not in state.get("power", []):
            events.append([now, flag.replace("_", " ").capitalize()])
    state["power"] = power
    state["events"] = sorted(events, key=lambda item: item[0])[-512:]
    state["through"] = now
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=STATE.parent, delete=False) as tmp:
        json.dump(state, tmp)
    Path(tmp.name).chmod(0o644)
    Path(tmp.name).replace(STATE)


def stream_summary(events, through):
    start = through - DAY
    cursor = start
    status = "unknown"
    durations = {"connected": 0, "disconnected": 0, "unknown": 0}
    transitions = {"Stream connected": "connected", "Stream disconnected": "disconnected", "Stream connection failed": "disconnected", "Stream retry": "disconnected", "Boot observed": "unknown", "Stream state unknown": "unknown"}
    connected = lost = None
    retries = 0
    for when, label in events:
        if label not in transitions or when > through:
            continue
        durations[status] += max(start, when) - cursor
        cursor = max(start, when)
        status = transitions[label]
        if label == "Stream connected":
            connected = when
        if label == "Stream disconnected":
            lost = when
        retries += int(label == "Stream retry" and when >= start)
    durations[status] += through - cursor
    known = DAY - durations["unknown"]
    return {
        "state": status,
        "as_of": stamp(through),
        "last_connected": stamp(connected),
        "last_loss": stamp(lost),
        "retries_24h": retries,
        "downtime_s_24h": durations["disconnected"],
        "unknown_s_24h": durations["unknown"],
        "availability_pct_observed": round(100 * durations["connected"] / known, 2) if known else None,
    }


def report():
    state = load()
    events = state["events"]
    through = state.get("through", 0)
    stream = stream_summary(events, through)
    if state.get("boot") != read("/proc/sys/kernel/random/boot_id") or not 0 <= time.time() - through <= 900:
        stream["state"] = "unknown"
    host = hardware()
    for label, key in (("Storage error", "storage_errors_24h"), ("USB fault or removal", "usb_events_24h")):
        host[key] = sum(t >= through - DAY and event == label for t, event in events) if through else None
    return {"hardware": host, "stream": stream, "incidents": [{"time": stamp(t), "event": event} for t, event in reversed(events[-20:])]}


if __name__ == "__main__":
    for section, fields in report().items():
        print(section.title())
        if section == "incidents":
            for event in fields[:5]:
                print(" ", event["time"], event["event"])
        else:
            for key, value in fields.items():
                print(" ", key, value if value is not None else "unknown")
