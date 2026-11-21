"""Recording never stops the room being watched, and finishes a file each day (fifth review, 11/21)."""
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from s2i_hub import store
from s2i_hub.store import Recorder


class Recording(unittest.TestCase):
    def test_a_full_disk_pauses_recording_without_raising_and_it_comes_back(self):
        free = {"bytes": 10}
        with tempfile.TemporaryDirectory() as folder:
            recorder = Recorder(Path(folder), free_floor=100, disk_usage=lambda path: SimpleNamespace(free=free["bytes"]))
            self.assertFalse(recorder.write("gw-1", {"kind": 1}))
            self.assertIn("nearly full", recorder.problem)
            free["bytes"] = 1000
            self.assertFalse(recorder.write("gw-1", {"kind": 1}), "paused for a while after")
            with mock.patch.object(store.time, "monotonic", return_value=store.time.monotonic() + store.PAUSE_S + 1):
                self.assertTrue(recorder.write("gw-1", {"kind": 1}))
            self.assertIsNone(recorder.problem)
            recorder.close()

    def test_a_new_file_each_day(self):
        days = iter([datetime(2026, 11, 21, 23, 59, tzinfo=timezone.utc)] * 2 + [datetime(2026, 11, 22, 0, 1, tzinfo=timezone.utc)] * 2)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return next(days)

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(store, "datetime", Clock):
            recorder = Recorder(Path(folder))
            recorder.write("gw-1", {"kind": 1, "n": 1})
            recorder.write("gw-1", {"kind": 1, "n": 2})
            recorder.close()
            files = sorted(Path(folder).glob("gw-1-*.jsonl"))
            self.assertEqual([f.name for f in files], ["gw-1-20261121T235900Z.jsonl", "gw-1-20261122T000100Z.jsonl"])
            self.assertEqual([json.loads(f.read_text())["n"] for f in files], [1, 2])


class WholeFiles(unittest.TestCase):
    def test_a_file_is_replaced_whole_and_no_temporary_is_left(self):
        from s2i_hub.files import write_whole
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "day.json")
            write_whole(path, '{"a": 1}')
            write_whole(path, b'{"a": 2}')
            self.assertEqual(json.loads(path.read_text()), {"a": 2})
            self.assertEqual([p.name for p in Path(folder).iterdir()], ["day.json"])


if __name__ == "__main__":
    unittest.main()
