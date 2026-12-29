import unittest
from unittest import mock

from support import load_script_module


status_json = load_script_module("Scripts/status_json.py", "train_recorder_status_json")


class StatusJsonTests(unittest.TestCase):
    def test_journal_routes_service_and_manager_records_once(self):
        import json

        rows = [
            {"_SYSTEMD_UNIT": "vox@a.service", "MESSAGE": "Saved /tmp/a.mp3 (20 bytes)", "__REALTIME_TIMESTAMP": "100000000"},
            {"UNIT": "sync.service", "_SYSTEMD_UNIT": "init.scope", "MESSAGE": "Finished sync.service", "__REALTIME_TIMESTAMP": "101000000"},
        ]
        with mock.patch.object(status_json, "run_cmd", return_value={"ok": True, "stdout": "\n".join(map(json.dumps, rows))}) as cmd, mock.patch.object(status_json.time, "time", return_value=120):
            index = status_json.journal_index(["vox@a.service", "sync.service"], 60)
            self.assertEqual(len(status_json.indexed_lines(index, ["vox@a.service"] * 2, 60)), 1)
            self.assertIn("Finished", status_json.indexed_lines(index, ["sync.service"], 60)[0])
            self.assertFalse(status_json.indexed_lines(index, ["sync.service"], 0))
            cmd.assert_called_once()

    def test_timer_remote_must_be_current_and_match(self):
        from datetime import datetime, timezone

        env = {"RCLONE_REMOTE": "test:path"}
        probe = {"generated_at": datetime.now(timezone.utc).isoformat(), "checks": [{"name": "rclone", "ok": True, "details": {"remote": "test:path"}}]}
        with mock.patch.object(status_json, "rclone_status") as remote:
            self.assertTrue(status_json.dashboard_remote(env, probe)["reachable"])
            remote.assert_not_called()
            status_json.dashboard_remote({"RCLONE_REMOTE": "different:"}, probe)
            status_json.dashboard_remote(env, dict(probe, generated_at="2000-01-01T00:00:00Z"))
            self.assertEqual(remote.call_count, 2)

    def test_optional_units_and_missing_state(self):
        with mock.patch.object(status_json, "run_cmd", return_value={"stdout": "Id=a.timer\nActiveState=active\nUnitFileState=enabled\n\nId=b.timer\nActiveState=inactive\nUnitFileState=disabled"}):
            states = status_json.service_states(["a.timer", "b.timer", "missing"])
        self.assertTrue(states["a.timer"]["ok"])
        self.assertEqual(states["b.timer"]["enabled"], "disabled")
        self.assertFalse(states["missing"]["ok"])

    def test_recent_recordings_filters_suffix_and_deduplicates(self):
        lines = [
            "1000 host unit: Saved /tmp/20260618_120000_160.545.mp3 (100 bytes)",
            "1000 host unit: Saved /tmp/20260618_120000_160.545.mp3 (100 bytes)",
            "1005 host unit: Saved /tmp/20260618_120500_161.265.mp3 (200 bytes)",
        ]
        with mock.patch.object(status_json, "journal_lines", return_value=lines), mock.patch.object(status_json.time, "time", return_value=1010):
            summary = status_json.recent_recordings(["vox@freq160545.service"], 60, "_160.545")

        self.assertEqual(summary["count"], 1)
        self.assertEqual(summary["total_bytes"], 100)
        self.assertEqual(summary["latest"]["name"], "20260618_120000_160.545.mp3")

    def test_hourly_counts_exclude_old_and_duplicate_events(self):
        end = 100000
        lines = [f"{stamp} host unit: Saved /tmp/{stamp}.mp3 (80 bytes)" for stamp in [1, end - 86400, end - 3600, end - 3600, end - 1]]
        with mock.patch.object(status_json, "journal_lines", return_value=lines):
            data = status_json.recent_recordings([], 10080, "", end)
            short = status_json.recent_recordings([], 60, "", end)
        self.assertEqual(data["count"], 4)
        self.assertEqual(data["hourly_saves"], [1] + [0] * 22 + [2])
        self.assertEqual(short["hourly_saves"], [None] * 23 + [2])

    def test_clipping_summary_tracks_max_samples_and_thresholds(self):
        lines = [
            "Jun 18 10:00:00 recorder sox[1]: balancing clipped 8 samples",
            "Jun 18 10:01:00 recorder sox[1]: balancing clipped 32 samples",
            "Jun 18 10:02:00 recorder sox[1]: unrelated line",
        ]
        with mock.patch.object(status_json, "journal_lines", return_value=lines):
            summary = status_json.clipping_summary(["vox@freq160545.service"], 60, warn_count=2, warn_max_samples=40)

        self.assertEqual(summary["count"], 2)
        self.assertEqual(summary["max_samples"], 32)
        self.assertFalse(summary["ok"])


if __name__ == "__main__":
    unittest.main()
