import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import load_script_module

r = load_script_module("Scripts/reliability.py", "reliability_test")


class ReliabilityTests(unittest.TestCase):
    def test_stream_coverage(self):
        events = [[100, "Stream connected"], [120, "Stream disconnected"], [125, "Stream retry"], [130, "Stream connected"], [140, "Stream state unknown"], [150, "Boot observed"]]
        s = r.stream_summary(events, 160)
        self.assertEqual(s["availability_pct_observed"], 75)
        self.assertEqual(s["unknown_s_24h"], 86400 - 40)
        self.assertEqual(s["downtime_s_24h"], 10)
        self.assertEqual(s["retries_24h"], 1)
        self.assertEqual(s["state"], "unknown")
        self.assertIsNone(r.stream_summary([], 100)["availability_pct_observed"])

    def test_carry_state_at_window_start(self):
        s = r.stream_summary([[1, "Stream connected"], [90000, "Stream disconnected"]], 90010)
        self.assertEqual(s["downtime_s_24h"], 10)
        self.assertEqual(s["unknown_s_24h"], 0)

    def test_fixed_labels(self):
        self.assertEqual(r.classify({"_TRANSPORT": "kernel", "MESSAGE": "I/O error, dev mmcblk0"}), "Storage error")
        self.assertEqual(r.classify({"UNIT": "vox@freq.service", "MESSAGE": "Failed with result 'exit-code'"}), "Recorder failed")
        self.assertIsNone(r.classify({"MESSAGE": "Connected to private"}))
        self.assertEqual(r.classify({"_SYSTEMD_UNIT": "rtl_airband.service", "MESSAGE": "Connected to private"}), "Stream connected")

    def test_journal_order_retention_and_redaction(self):
        rows = [
            json.dumps({"MESSAGE": msg, "_SYSTEMD_UNIT": unit + ".service", "__REALTIME_TIMESTAMP": t * 1000000})
            for t, unit, msg in [(99, "train-recorder-wifi-check", "network=ok"), (94, "train-recorder-wifi-check", "network=ok"), (92, "train-recorder-wifi-check", "network=fail"), (90, "rtl_airband", "Connected to secret")]
        ]
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(r, "STATE", Path(folder) / "state"),
            patch.object(r, "boot_epoch", return_value=80),
            patch.object(r, "hardware", return_value={"undervoltage_since_boot": False, "throttled_since_boot": False}),
            patch.object(r.time, "time", return_value=100),
            patch.object(r, "command", return_value="\n".join(rows)),
        ):
            r.update()
            self.assertNotIn("secret", r.STATE.read_text())
            self.assertEqual(r.load()["events"][-1], [94, "Network ok"])
            self.assertEqual(r.report()["stream"]["state"], "connected")
            with patch.object(r, "command", return_value=""), patch.object(r.time, "time", return_value=120):
                r.update()
                self.assertEqual(r.load()["through"], 120)
                self.assertEqual(r.report()["stream"]["state"], "connected")

    def test_power_flags(self):
        with patch.object(r, "command", return_value="throttled=0x50001"):
            h = r.hardware()
        self.assertTrue(h["undervoltage"])
        self.assertTrue(h["throttled_since_boot"])
        self.assertFalse(h["throttled"])
