import json
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
from unittest import mock

from support import load_script_module


status_json_module = load_script_module("Scripts/status_json.py", "train_recorder_status_json_for_dashboard")
sys.modules["status_json"] = status_json_module
status_history = load_script_module("Scripts/status_history.py", "train_recorder_status_history")
sys.modules["status_history"] = status_history
dashboard = load_script_module("Scripts/dashboard.py", "train_recorder_dashboard")


class StatusHistoryTests(unittest.TestCase):
    def test_compact_snapshot_separates_operational_and_clipping(self):
        status = {
            "generated_at": "2026-06-18T15:00:00+00:00",
            "overall": "warn",
            "summary": {"failures": 0, "warnings": 2},
            "checks": [
                {"name": "recent sync", "ok": False, "level": "fail"},
                {"name": "SOX clipping", "ok": False, "level": "warn"},
                {"name": "Wi-Fi/network check", "ok": False, "level": "warn"},
            ],
            "events": {"sync": {"age_seconds": 90}, "health": {"age_seconds": 30}},
            "network": {"latest_check": {"available": True, "overall": "fail"}},
            "storage": {"pending_recordings": {"count": 3, "total_bytes": 900}},
            "clipping": {"count": 12, "ok": False},
            "runtime": {"uptime_seconds": 1234},
        }

        snapshot = status_history.compact_snapshot(status)

        self.assertEqual(snapshot["operational_failures"], 1)
        self.assertEqual(snapshot["operational_warnings"], 1)
        self.assertEqual(snapshot["operational_overall"], "fail")
        self.assertEqual(snapshot["clipping_count"], 12)
        self.assertFalse(snapshot["clipping_ok"])

    def test_snapshot_feeds_hardware_and_service_trends(self):
        sample = status_history.compact_snapshot(
            {
                "generated_at": "2026-12-29T09:57:00+00:00",
                "reliability": {"hardware": {"temperature_c": 44.1, "signal_dbm": -50}},
                "services": [{"name": "rtl_airband.service", "ok": True}],
                "channels": [{"service": {"name": "vox@a.service", "ok": False}}],
            }
        )
        metrics = next(iter(status_history.aggregate_hours([sample]).values()))["metrics"]
        self.assertEqual(metrics["temperature_c"], [44.1, 1])
        self.assertEqual(metrics["signal_dbm"], [-50, 1])
        self.assertEqual(metrics["rtl_airband.service"], [1, 1])
        self.assertEqual(metrics["vox@a.service"], [0, 1])

    def test_hourly_metrics_use_observed_counts(self):
        hour = "2026-06-18T15:00:00+00:00"
        snapshots = [{"generated_at": hour, "signal_dbm": -42, "services_ok": {"vox.service": True}}, {"generated_at": hour, "signal_dbm": None, "services_ok": {"vox.service": False}}, {"generated_at": hour, "pending_recordings": 0}]
        row = next(iter(status_history.aggregate_hours(snapshots).values()))
        self.assertEqual(row["samples"], 3)
        self.assertEqual(row["metrics"], {"signal_dbm": [-42, 1], "vox.service": [1, 2], "pending_recordings": [0, 1]})

    def test_hourly_archive_keeps_complete_hours_and_expires_old_ones(self):
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        snapshots = [{"generated_at": (now - timedelta(hours=h)).isoformat(), "temperature_c": 40} for h in [721, 1, 1, 0]]
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(status_history, "HOURLY_FILE", Path(folder) / "hourly.json"):
            first = status_history.trend_hours(snapshots, persist=True)
            self.assertEqual([r["samples"] for r in first], [2, 1])
            self.assertEqual(len(status_history.load_history(status_history.HOURLY_FILE)), 1)
            with mock.patch.object(status_history, "write_history") as write:
                self.assertEqual(status_history.trend_hours(snapshots[-2:], persist=True), first)
                write.assert_not_called()

    def test_save_totals_survive_repeated_windows_rotation_and_reboot(self):
        now = 3600 * 1000
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(status_history, "SAVES_FILE", Path(folder) / "saves.json"):
            old = {"a": [now - 720 * 3600, now - 3, now - 2, now - 1], "b": []}
            status_history.recording_hours(old, persist=True, now=now - 1)
            first = status_history.recording_hours({"a": [now - 1, now + 1], "b": []}, persist=True, now=now + 2)
            self.assertEqual(first[now - 3600]["a"], 3)
            self.assertEqual(first[now], {"a": 1, "b": 0})
            self.assertNotIn(now - 720 * 3600, first)
            preview = status_history.recording_hours({"a": [now + 5]}, now=now + 6)
            self.assertEqual(preview[now]["a"], 2)
            self.assertEqual(status_history.recording_hours({}, now=now + 6), first)
            self.assertEqual(status_history.recording_hours({}, now=now + 720 * 3600), {})

    def test_summarize_reports_latest_and_trends(self):
        now = datetime.now(timezone.utc)
        snapshots = [
            {
                "generated_at": (now - timedelta(minutes=20)).isoformat(),
                "overall": "ok",
                "operational_overall": "ok",
                "failures": 0,
                "warnings": 0,
                "operational_failures": 0,
                "operational_warnings": 0,
                "wifi_check_overall": "ok",
                "pending_recordings": 1,
                "clipping_count": 2,
                "clipping_ok": True,
            },
            {
                "generated_at": (now - timedelta(minutes=5)).isoformat(),
                "overall": "warn",
                "operational_overall": "warn",
                "failures": 0,
                "warnings": 1,
                "operational_failures": 0,
                "operational_warnings": 1,
                "wifi_check_overall": "fail",
                "pending_recordings": 4,
                "clipping_count": 5,
                "clipping_ok": False,
            },
        ]

        summary = status_history.summarize(snapshots)

        self.assertEqual(summary["snapshots"], 2)
        self.assertEqual(summary["warning_snapshots"], 1)
        self.assertEqual(summary["wifi_failure_snapshots"], 1)
        self.assertEqual(summary["max_pending_recordings"], 4)
        self.assertEqual(summary["clipping_total"], 7)
        self.assertEqual(summary["latest_operational_overall"], "warn")
        self.assertIsNotNone(summary["latest_age_seconds"])


class DashboardTests(unittest.TestCase):
    def setUp(self):
        dashboard._STATUS_CACHE["payload"] = None
        dashboard._STATUS_CACHE["expires_at"] = 0.0
        self.status_payload = {
            "generated_at": "2026-06-18T15:00:00+00:00",
            "overall": "warn",
            "host": "recorder",
            "summary": {"failures": 0, "warnings": 1},
            "services": [],
            "timers": [],
            "checks": [],
            "channels": [],
            "storage": {"pending_recordings": {"count": 0, "total_bytes": 0}, "filesystems": []},
            "network": {
                "hostname": "recorder",
                "ip_addresses": [],
                "wifi_ssid": "",
                "wifi_connected": False,
                "latest_check": {"available": False},
            },
            "runtime": {"uptime_seconds": 1234},
            "events": {"sync": None, "cleanup": None, "health": None},
            "config": {"vox_channels": []},
            "rclone": {"configured": False, "reachable": None},
            "pulse": {"sources": []},
            "clipping": {"count": 0, "max_samples": 0, "ok": True},
        }
        self.history_payload = {"retention_hours": 24, "summary": {"snapshots": 1}}

    def test_shell_never_waits_for_status(self):
        with mock.patch.object(dashboard, "dashboard_status") as collect:
            html = dashboard.render_page()
        collect.assert_not_called()
        self.assertIn(">Loading</span>", html)
        self.assertIn("Checking", html)

    def test_concurrent_requests_collect_once_and_warn_on_stale_history(self):
        from concurrent.futures import ThreadPoolExecutor

        payload = dict(self.status_payload, overall="ok")
        history = {"summary": {"latest_generated_at": "2000-01-01T00:00:00Z"}, "snapshots": [{}]}
        with mock.patch.object(dashboard.status_json, "collect_status", return_value=payload) as collect, mock.patch.object(dashboard.status_history, "read_payload", return_value=history):
            with ThreadPoolExecutor(4) as pool:
                results = list(pool.map(lambda _: dashboard.dashboard_status(), range(8)))
            client = dashboard.app.test_client()
            self.assertNotIn("snapshots", client.get("/api/overview").get_json()["history"])
            self.assertIn("snapshots", client.get("/api/status").get_json()["history"])
        self.assertEqual(collect.call_count, 1)
        self.assertTrue(all(d["overall"] == "warn" for d in results))

    def test_dashboard_serves_local_assets_and_read_only_trends(self):
        client = dashboard.app.test_client()
        with mock.patch.object(dashboard, "dashboard_status", return_value=self.status_payload):
            page = client.get("/").get_data(as_text=True)
        for asset in ("/static/dashboard.css", "/static/dashboard.js", "/static/railwave-pi-logo.png"):
            self.assertIn(asset, page)
            with client.get(asset) as response:
                self.assertEqual(response.status_code, 200)
        with mock.patch.object(status_history, "load_history", return_value=[]), mock.patch.object(status_history, "write_history") as write:
            self.assertEqual(client.get("/api/trends").get_json(), [])
            self.assertEqual(client.post("/api/trends").status_code, 405)
            write.assert_not_called()

    def test_api_status_and_history_return_expected_payloads(self):
        with (
            mock.patch.object(
                dashboard.status_json,
                "collect_status",
                return_value=dict(self.status_payload),
            ),
            mock.patch.object(
                dashboard.status_history,
                "read_payload",
                return_value=self.history_payload,
            ),
        ):
            client = dashboard.app.test_client()
            status_response = client.get("/api/status")
            history_response = client.get("/api/history")

        self.assertEqual(status_response.status_code, 200)
        self.assertEqual(history_response.status_code, 200)
        status_data = json.loads(status_response.data)
        history_data = json.loads(history_response.data)
        self.assertEqual(status_data["history"], self.history_payload)
        self.assertEqual(history_data, self.history_payload)

    def test_api_status_reuses_cached_snapshot_within_ttl(self):
        payload = dict(self.status_payload)
        with (
            mock.patch.object(
                dashboard.status_json,
                "collect_status",
                return_value=payload,
            ) as collect_status,
            mock.patch.object(
                dashboard.status_history,
                "read_payload",
                return_value=self.history_payload,
            ),
            mock.patch.object(dashboard.time, "monotonic", return_value=100.0),
        ):
            dashboard._STATUS_CACHE["payload"] = None
            dashboard._STATUS_CACHE["expires_at"] = 0.0
            client = dashboard.app.test_client()
            first = client.get("/api/status")
            second = client.get("/api/status")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(collect_status.call_count, 1)


if __name__ == "__main__":
    unittest.main()
