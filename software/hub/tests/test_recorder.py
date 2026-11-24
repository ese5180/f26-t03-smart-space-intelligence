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


class KeptToTheirRoom(unittest.TestCase):
    """Review P2V, B-111: the file being written went on past the room, and tidying took a file the Hub never made."""

    def hub(self, folder, room_bytes):
        from tests.test_notes_isolated import hub_in
        hub = hub_in(folder)
        hub.settings.values["privacy"].update(keep_days=0, max_gb=room_bytes / 1024 ** 3)
        hub.recorder.free_floor = 0
        self.addCleanup(hub.recorder.close)
        return hub

    def own_bytes(self, hub):
        own, _ = store.own_recordings(hub.recorder.directory)
        return sum(path.stat().st_size for path in own)

    def test_the_file_being_written_keeps_to_the_room(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 1024)
            for n in range(200):
                self.assertTrue(hub.recorder.write("gw-1", {"kind": 1, "seq": n}), n)
                self.assertLessEqual(self.own_bytes(hub), 1024, n)
            own, _ = store.own_recordings(hub.recorder.directory)
            self.assertGreater(len(own), 1, "closed in segments, the oldest gone")
            hub.recorder.close()

    def test_a_file_the_hub_did_not_make_is_never_deleted(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 1024)
            hub.recorder.directory.mkdir(parents=True, exist_ok=True)
            imported = hub.recorder.directory / "archived-review.jsonl"
            imported.write_text('{"kind": 1}\n' * 400, encoding="utf-8")
            import os
            import time
            os.utime(imported, (time.time() - 30 * 86400, time.time() - 30 * 86400))
            for n in range(100):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n})
            hub.settings.values["privacy"]["keep_days"] = 7
            hub.tidy_records()
            self.assertTrue(imported.exists(), "by room or by age")
            self.assertLessEqual(self.own_bytes(hub), 1024)
            hub.recorder.close()

    def test_another_hubs_recordings_copied_in_as_named_are_kept(self):
        """Review P2W, B-111: another Hub's recording copied in under its own name was taken for this Hub's, by the
        name alone, and deleted; by age, by room, and by both."""
        import os
        import time
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as elsewhere:
            hub = self.hub(folder, 1024)
            other = Recorder(Path(elsewhere), free_floor=0)
            for n in range(20):
                other.write("gw-9", {"kind": 1, "seq": n})
            other.close()
            made = next(Path(elsewhere).glob("gw-9-*.jsonl"))
            hub.recorder.directory.mkdir(parents=True, exist_ok=True)
            copied = hub.recorder.directory / made.name
            copied.write_bytes(made.read_bytes())
            os.utime(copied, (time.time() - 30 * 86400, time.time() - 30 * 86400))
            for n in range(100):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n})
            self.assertTrue(copied.exists(), "by room")
            hub.settings.values["privacy"]["keep_days"] = 7
            hub.tidy_records()
            self.assertTrue(copied.exists(), "by age and room")
            self.assertLessEqual(self.own_bytes(hub), 1024)
            hub.recorder.close()   # before its folder goes

    def test_recordings_an_earlier_hub_made_here_are_entered_once(self):
        """Those there when this list is begun were made by an earlier Hub here: entered, said so, and theirs to go."""
        import json
        import os
        import time
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            earlier = records / "gw-1-20261001T000000Z.jsonl"
            earlier.write_text('{"kind": 1}\n', encoding="utf-8")
            os.utime(earlier, (time.time() - 30 * 86400, time.time() - 30 * 86400))
            hub = self.hub(folder, 10 ** 9)
            listed = json.loads((records / store.REGISTRY).read_text(encoding="utf-8"))
            self.assertEqual(listed["files"], [earlier.name])
            self.assertEqual(listed["migrated"]["files"], [earlier.name])
            hub.settings.values["privacy"]["keep_days"] = 7
            self.assertEqual(hub.tidy_records(), [earlier.name])
            self.assertEqual(json.loads((records / store.REGISTRY).read_text(encoding="utf-8"))["files"], [])

    def test_a_list_that_cannot_be_read_is_set_aside_and_nothing_it_named_is_deleted(self):
        import json
        import os
        import time
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            earlier = records / "gw-1-20261001T000000Z.jsonl"
            earlier.write_text('{"kind": 1}\n' * 50, encoding="utf-8")
            os.utime(earlier, (time.time() - 30 * 86400, time.time() - 30 * 86400))
            (records / store.REGISTRY).write_text('{"files": ["gw-1-2026', encoding="utf-8")   # cut short
            hub = self.hub(folder, 1024)
            for n in range(60):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n})
            hub.settings.values["privacy"]["keep_days"] = 7
            hub.tidy_records()
            self.assertTrue(earlier.exists(), "named only on the list that could not be read")
            aside = list(records.glob(store.REGISTRY + ".unreadable-*"))
            self.assertEqual(len(aside), 1)
            self.assertEqual(aside[0].read_text(encoding="utf-8"), '{"files": ["gw-1-2026')
            listed = json.loads((records / store.REGISTRY).read_text(encoding="utf-8"))["files"]
            self.assertNotIn(earlier.name, listed)
            self.assertTrue(listed, "a new list, of what this Hub made since")
            self.assertLessEqual(self.own_bytes(hub), 1024)
            hub.recorder.close()

    def test_with_no_room_at_all_recording_pauses_and_says_why(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10)
            self.assertFalse(hub.recorder.write("gw-1", {"kind": 1, "seq": 1}))
            self.assertIn("limit", hub.recorder.problem)
            hub.recorder.close()


if __name__ == "__main__":
    unittest.main()
