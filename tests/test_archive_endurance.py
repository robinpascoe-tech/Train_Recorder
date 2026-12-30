"""Exercise the real timer archive formats in isolated temporary directories."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from support import load_script_module

history = load_script_module("Scripts/status_history.py", "endurance_history")
START = 1767225600  # 2026-01-01 UTC


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.saves = root / "recording-hours.json"
        self.metrics = root / "hourly-history.json"
        self.enterContext(patch.multiple(history, SAVES_FILE=self.saves, HOURLY_FILE=self.metrics))

    def test_year_of_hourly_observations(self):
        # Batch by week to exercise repeated disk checkpoints without a year of timer runs.
        stop = START + 365 * 86400
        for start in range(START, stop, 7 * 86400):
            until = min(start + 7 * 86400, stop)
            hours = range(start, until, 3600)
            channels = {str(i): [t + i + 1 for t in hours] for i in range(4)}
            if until == stop:
                del channels["3"]
            counts = history.recording_hours(channels, persist=True, now=until - 1)
            snapshots = [dict(generated_at=datetime.fromtimestamp(t, timezone.utc).isoformat(), pending_recordings=100000, services_ok={"vox@a.service": True}) for t in hours]
            trends = history.trend_hours(snapshots, True, now=until - 1)
            self.assertLessEqual(len(counts), 720)
            self.assertLessEqual(len(trends), 720)
            # Close the last partial hour at the boundary.
            history.trend_hours(snapshots[-1:], True, now=until)
        self.assertEqual(len(counts), 720)
        self.assertEqual(len(trends), 720)
        self.assertEqual(min(counts), stop - 30 * 86400)
        self.assertEqual(counts[stop - 3600], {"0": 1, "1": 1, "2": 1})
        self.assertEqual(counts[min(counts)]["3"], 1)
        self.assertEqual(trends[-1]["metrics"]["pending_recordings"], [100000, 1])

    def test_malformed_and_interrupted_files(self):
        for raw in (b'{"snapshots":', b'{"snapshots":42}', b"\xff", b'[{"epoch":[]},{"generated_at":false}]'):
            self.saves.write_bytes(raw)
            self.assertEqual(history.recording_hours({}, now=START), {})
            self.assertEqual(history.prune_history(history.load_history(self.saves), 24), [])
        history.write_history([{"epoch": START, "channels": {"a": [1, None]}}], self.saves)
        history.write_history([{"epoch": START, "metrics": {"bad": ["x", 2]}, "samples": 1}], self.metrics)
        self.assertEqual(history.trend_hours([], now=START + 3600), [])
        expected = history.recording_hours({"a": [START]}, persist=True, now=START)
        with patch.object(Path, "replace", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            history.recording_hours({"a": [START + 1]}, persist=True, now=START + 2)
        self.assertEqual(history.recording_hours({}, now=START + 3), expected)
        self.assertEqual(set(self.saves.parent.iterdir()), {self.saves, self.metrics})

    def test_clock_rollback_preserves_checkpoints(self):
        history.recording_hours({"a": [START]}, persist=True, now=START)
        history.trend_hours([{"generated_at": "2026-01-01T00:00:00Z", "temperature_c": 45}], True, now=START + 3600)
        history.recording_hours({"a": []}, persist=True, now=START - 86400)
        history.trend_hours([], True, now=START - 86400)
        self.assertEqual(history.recording_hours({}, now=START), {START: {"a": 1}})
        self.assertEqual(history.trend_hours([], now=START + 3600)[0]["metrics"]["temperature_c"], [45, 1])

    def test_concurrent_readers_see_only_complete_checkpoints(self):
        history.recording_hours({"a": []}, persist=True, now=START)

        def read():
            return [history.recording_hours({}, now=START + 60)[START]["a"] for _ in range(60)]

        with ThreadPoolExecutor(4) as pool:
            readers = [pool.submit(read) for _ in range(4)]
            for i in range(30):
                history.recording_hours({"a": [START + i]}, persist=True, now=START + i)
            for result in readers:
                values = result.result()
                self.assertEqual(values, sorted(values))
        self.assertEqual(history.recording_hours({}, now=START + 60)[START]["a"], 30)
