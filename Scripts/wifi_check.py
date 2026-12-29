#!/usr/bin/env python3
"""Check network health and optionally try conservative Wi-Fi recovery."""

from __future__ import annotations

import argparse
import json
import os
import platform
import pwd
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen


CONFIG_DIR = Path(os.environ.get("CONFIG_DIR", "/etc/train-recorder"))
STATE_DIR = Path(os.environ.get("STATE_DIR", "/var/lib/train-recorder"))
STATE_FILE = Path(os.environ.get("WIFI_CHECK_STATE", str(STATE_DIR / "wifi-check.json")))
RUN_USER = os.environ.get("RUN_USER", "pi")
DASHBOARD_PORT = int(os.environ.get("DASHBOARD_PORT", "8080"))
DNS_TEST_HOST = os.environ.get("WIFI_CHECK_DNS_HOST", "rclone.org")
CORE_NETWORK_FAILURES = {"ip-address", "gateway", "dns"}


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def runtime_env() -> dict[str, str]:
    env: dict[str, str] = {}
    env.update(read_env_file(CONFIG_DIR / "common.env"))
    env.update(read_env_file(CONFIG_DIR / "sync.env"))
    return env


def run_cmd(command: list[str], timeout: int = 10) -> dict[str, Any]:
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True, timeout=timeout)
        return {
            "ok": result.returncode == 0,
            "returncode": result.returncode,
            "stdout": result.stdout.strip(),
            "stderr": result.stderr.strip(),
            "command": command,
        }
    except FileNotFoundError:
        return {"ok": False, "returncode": None, "stdout": "", "stderr": "command not found", "command": command}
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": None, "stdout": "", "stderr": "command timed out", "command": command}


def command_exists(name: str) -> bool:
    return command_path(name) is not None


def command_path(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for directory in ("/usr/sbin", "/sbin", "/usr/bin", "/bin"):
        candidate = Path(directory) / name
        if candidate.exists():
            return str(candidate)
    return None


def bool_env(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def bool_value(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def int_value(value: str | None, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def ip_addresses() -> list[str]:
    result = run_cmd(["hostname", "-I"])
    if result["ok"] and result["stdout"]:
        return [item for item in result["stdout"].split() if item]
    return []


def default_gateway() -> str:
    result = run_cmd(["ip", "route", "show", "default"])
    if not result["stdout"]:
        return ""
    parts = result["stdout"].split()
    if "via" in parts:
        idx = parts.index("via")
        if idx + 1 < len(parts):
            return parts[idx + 1]
    return ""


def wifi_status() -> dict[str, Any]:
    iwgetid = command_path("iwgetid")
    if iwgetid:
        result = run_cmd([iwgetid, "-r"])
        if result["ok"] and result["stdout"]:
            return {"ssid": result["stdout"].splitlines()[0].strip(), "source": "iwgetid", "connected": True}

    iw = command_path("iw")
    if iw:
        result = run_cmd([iw, "dev"])
        if result["stdout"]:
            for line in result["stdout"].splitlines():
                line = line.strip()
                if line.startswith("ssid "):
                    return {"ssid": line.removeprefix("ssid ").strip(), "source": "iw", "connected": True}

    nmcli = command_path("nmcli")
    if nmcli:
        result = run_cmd([nmcli, "-t", "-f", "active,ssid", "dev", "wifi"])
        if result["stdout"]:
            for line in result["stdout"].splitlines():
                active, _, ssid = line.partition(":")
                if active == "yes" and ssid:
                    return {"ssid": ssid, "source": "nmcli", "connected": True}

    wpa_cli = command_path("wpa_cli")
    if wpa_cli:
        result = run_cmd([wpa_cli, "status"])
        if result["stdout"]:
            fields = dict(line.split("=", 1) for line in result["stdout"].splitlines() if "=" in line)
            ssid = fields.get("ssid", "")
            state = fields.get("wpa_state", "")
            if ssid:
                return {"ssid": ssid, "source": "wpa_cli", "connected": state == "COMPLETED"}

    return {"ssid": "", "source": "", "connected": False}


def check_result(name: str, ok: bool, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"name": name, "ok": ok, "message": message, "details": details or {}}


def load_state() -> dict[str, Any]:
    if not STATE_FILE.exists():
        return {}
    try:
        data = json.loads(STATE_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def failure_snapshot(checks: list[dict[str, Any]], generated_at: str) -> dict[str, Any] | None:
    failures = [item for item in checks if not item.get("ok")]
    if not failures:
        return None
    return {
        "generated_at": generated_at,
        "failed_checks": [
            {
                "name": item.get("name", ""),
                "message": item.get("message", ""),
            }
            for item in failures
        ],
        "summary": f"{len(failures)} failed check(s): " + ", ".join(str(item.get("name", "")) for item in failures),
    }


def consecutive_failures(previous_state: dict[str, Any], failures: list[dict[str, Any]]) -> int:
    if not failures:
        return 0
    previous_count = previous_state.get("summary", {}).get("consecutive_failures", 0)
    if previous_state.get("overall") != "fail":
        return 1
    try:
        return max(0, int(previous_count)) + 1
    except (TypeError, ValueError):
        return 1


def check_gateway(gateway: str) -> dict[str, Any]:
    if not gateway:
        return check_result("gateway", False, "no default gateway")
    result = run_cmd(["ping", "-c", "1", "-W", "3", gateway], timeout=6)
    return check_result("gateway", result["ok"], f"default gateway {gateway}", {"gateway": gateway})


def check_dns() -> dict[str, Any]:
    result = run_cmd(["getent", "hosts", DNS_TEST_HOST])
    return check_result("dns", result["ok"], f"resolve {DNS_TEST_HOST}", {"host": DNS_TEST_HOST})


def current_user() -> str:
    try:
        return pwd.getpwuid(os.geteuid()).pw_name
    except KeyError:
        return os.environ.get("USER", "")


def check_rclone(env: dict[str, str]) -> dict[str, Any]:
    remote = env.get("RCLONE_REMOTE", "")
    if not remote:
        return check_result("rclone", True, "rclone remote not configured", {"configured": False})
    if not command_exists("rclone"):
        return check_result("rclone", False, "rclone is not installed", {"configured": True, "remote": remote})

    if current_user() == RUN_USER:
        command = ["rclone", "lsd", remote]
    else:
        command = ["sudo", "-n", "-u", RUN_USER, "rclone", "lsd", remote]
    result = run_cmd(command, timeout=20)
    return check_result(
        "rclone",
        result["ok"],
        "rclone remote reachable" if result["ok"] else "rclone remote not reachable",
        {"configured": True, "remote": remote, "stderr": result["stderr"]},
    )


def check_dashboard() -> dict[str, Any]:
    if not service_is_active("train-recorder-dashboard.service"):
        enabled = run_cmd(["systemctl", "is-enabled", "train-recorder-dashboard.service"])["stdout"] == "enabled"
        return check_result("dashboard", not enabled, "enabled dashboard inactive" if enabled else "dashboard not enabled", {"configured": enabled})
    try:
        with urlopen(f"http://127.0.0.1:{DASHBOARD_PORT}/api/status", timeout=15) as response:
            ok = response.status == 200
            return check_result("dashboard", ok, f"dashboard HTTP {response.status}", {"configured": True, "port": DASHBOARD_PORT})
    except URLError as exc:
        return check_result("dashboard", False, "dashboard not reachable", {"configured": True, "port": DASHBOARD_PORT, "error": str(exc)})
    except TimeoutError:
        return check_result("dashboard", False, "dashboard check timed out", {"configured": True, "port": DASHBOARD_PORT})


def service_is_active(name: str) -> bool:
    return run_cmd(["systemctl", "is-active", name])["stdout"] == "active"


def reboot_policy(
    env: dict[str, str],
    previous_state: dict[str, Any],
    failures: list[dict[str, Any]],
    consecutive_failure_count: int,
) -> dict[str, Any]:
    allowed = bool_value(env.get("WIFI_CHECK_ALLOW_REBOOT"), False)
    threshold = max(1, int_value(env.get("WIFI_CHECK_REBOOT_FAILURE_THRESHOLD"), 3))
    core_failures = [item.get("name", "") for item in failures if item.get("name") in CORE_NETWORK_FAILURES]
    previously_latched = bool(previous_state.get("remedy", {}).get("reboot_latched_until_success", False))

    policy = {
        "allowed": allowed,
        "requested": False,
        "threshold": threshold,
        "reason": "",
        "reboot_latched_until_success": False,
        "core_failures": core_failures,
    }

    if not failures:
        policy["reason"] = "no failures; reboot latch cleared"
        return policy

    if not allowed:
        policy["reason"] = "reboot disabled"
        return policy

    if not core_failures:
        policy["reboot_latched_until_success"] = previously_latched
        policy["reason"] = "non-core failure; reboot not considered"
        return policy

    if previously_latched:
        policy["reboot_latched_until_success"] = True
        policy["reason"] = "reboot already attempted; waiting for a successful check before retrying"
        return policy

    if consecutive_failure_count < threshold:
        policy["reason"] = f"waiting for {threshold} consecutive failed checks before reboot ({consecutive_failure_count}/{threshold})"
        return policy

    policy["requested"] = True
    policy["reboot_latched_until_success"] = True
    policy["reason"] = f"reboot requested after {consecutive_failure_count} consecutive failed checks"
    return policy


def trigger_reboot() -> dict[str, Any]:
    result = run_cmd(["systemctl", "reboot"], timeout=15)
    return {
        "action": "systemctl reboot",
        "ok": result["ok"],
        "output": result["stdout"] or result["stderr"] or "reboot requested",
    }


def remedy_actions(stage: int) -> list[dict[str, Any]]:
    # One step per eligible run. Never tear down a working connection
    # immediately after requesting a reconnect.
    command = ["wpa_cli", "reconnect"]
    if stage or not command_exists("wpa_cli"):
        if service_is_active("NetworkManager.service"):
            command = ["nmcli", "device", "connect", "wlan0"]
        elif service_is_active("dhcpcd.service"):
            command = ["dhcpcd", "-n", "wlan0"]
        elif service_is_active("wpa_supplicant.service"):
            command = ["systemctl", "restart", "wpa_supplicant.service"]
        else:
            return []
    result = run_cmd(command, timeout=20)
    return [{"action": " ".join(command), "ok": result["ok"] and result["stdout"] != "FAIL", "output": result["stdout"] or result["stderr"]}]


def probe(env):
    gateway = default_gateway()
    wifi = wifi_status()
    addresses = ip_addresses()
    dns = check_dns()
    if not dns["ok"]:
        dns = check_dns()
    checks = [
        check_result("ip-address", bool(addresses), "at least one IP address assigned", {"ip_addresses": addresses}),
        check_gateway(gateway),
        dns,
        check_rclone(env),
        check_dashboard(),
    ]
    return gateway, wifi, addresses, checks


def confirmed_loss(checks):
    by_name = {item["name"]: item for item in checks}
    remote = by_name["rclone"]
    if remote["ok"] and remote.get("details", {}).get("configured"):
        return False
    missing_route = by_name["gateway"]["message"] == "no default gateway"
    return not by_name["ip-address"]["ok"] or missing_route or (not by_name["gateway"]["ok"] and not by_name["dns"]["ok"])


def collect(remedy: bool = False) -> dict[str, Any]:
    env = runtime_env()
    previous_state = load_state()
    generated_at = datetime.now(timezone.utc).isoformat()
    gateway, wifi, addresses, checks = probe(env)
    previous = previous_state.get("remedy", {})
    now = int(time.time())
    last_action = int_value(previous.get("last_action_epoch"), 0)
    stage = int_value(previous.get("stage"), 0)
    actions = []
    eligible = not last_action or not 0 <= now - last_action < 600
    lost = confirmed_loss(checks)
    initial_failure = failure_snapshot(checks, generated_at)
    recovery_step = remedy and lost and eligible and stage < 2
    if recovery_step:
        actions = remedy_actions(stage)
        last_action = now
        stage += 1
        if actions:
            time.sleep(3)
            gateway, wifi, addresses, checks = probe(env)
            lost = confirmed_loss(checks)

    failures = [item for item in checks if not item["ok"]]
    warning = bool(gateway) and [item["name"] for item in failures] == ["gateway"]
    overall = "warn" if warning else "fail" if failures else "ok"
    consecutive_failure_count = consecutive_failures(previous_state, failures if not warning else [])
    loss_count = int_value(previous.get("loss_count"), 0) + 1 if lost else 0
    policy = reboot_policy(env, previous_state, failures if lost else [], loss_count)
    if not (remedy and lost and eligible and not recovery_step):
        policy["requested"] = False
        policy["reboot_latched_until_success"] = bool(previous.get("reboot_latched_until_success")) and bool(failures)
        if not remedy or not lost or loss_count >= policy["threshold"]:
            policy["reason"] = "check only, connectivity available or recovery in progress"
    if remedy and lost and policy["allowed"]:
        actions.append({"action": "reboot gate", "ok": policy["requested"], "output": policy["reason"]})
    if remedy and stage >= 2 and eligible and not recovery_step and (not policy["allowed"] or policy["reboot_latched_until_success"]):
        stage = 0

    last_failure = failure_snapshot(checks, generated_at) or initial_failure or previous_state.get("last_failure")
    return {
        "generated_at": generated_at,
        "host": platform.node(),
        "overall": overall,
        "remedy_requested": remedy,
        "network": {
            "hostname": platform.node(),
            "ip_addresses": addresses,
            "default_gateway": gateway,
            "wifi_ssid": wifi["ssid"],
            "wifi_ssid_source": wifi["source"],
            "wifi_connected": wifi["connected"],
        },
        "summary": {
            "failures": len(failures),
            "checks": len(checks),
            "actions": len(actions),
            "consecutive_failures": consecutive_failure_count,
        },
        "checks": checks,
        "actions": actions,
        "remedy": {
            "requested": remedy,
            "last_action_epoch": last_action,
            "stage": stage if lost else 0,
            "loss_count": loss_count,
            "reboot_allowed": policy["allowed"],
            "reboot_requested": policy["requested"],
            "reboot_latched_until_success": policy["reboot_latched_until_success"],
            "reboot_failure_threshold": policy["threshold"],
            "reboot_reason": policy["reason"],
        },
        "last_failure": last_failure,
    }


def write_state(data: dict[str, Any]) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        tmp.replace(STATE_FILE)
    except OSError as exc:
        data.setdefault("state_error", str(exc))


def main() -> int:
    parser = argparse.ArgumentParser(description="Check RailWave Pi network/Wi-Fi health")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a short text summary")
    parser.add_argument("--remedy", action="store_true", help="try conservative recovery actions if checks fail")
    parser.add_argument("--no-write-state", action="store_true", help="do not write the state file")
    args = parser.parse_args()

    remedy = not args.no_write_state and (args.remedy or bool_env("WIFI_CHECK_REMEDY", False))
    data = collect(remedy=remedy)
    if not args.no_write_state:
        write_state(data)

    if remedy and data["remedy"]["reboot_requested"] and not data.get("state_error"):
        reboot_action = trigger_reboot()
        data["actions"].append(reboot_action)
        data["summary"]["actions"] = len(data["actions"])
        if not args.no_write_state:
            write_state(data)

    if args.json:
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        print(f"network={data['overall']} failures={data['summary']['failures']} actions={data['summary']['actions']}")
        for check in data["checks"]:
            print(f"{'ok' if check['ok'] else 'fail'} {check['name']}: {check['message']}")
        for action in data["actions"]:
            print(f"action {'ok' if action['ok'] else 'fail'} {action['action']}: {action['output']}")

    return 1 if data["overall"] == "fail" else 0


if __name__ == "__main__":
    raise SystemExit(main())
