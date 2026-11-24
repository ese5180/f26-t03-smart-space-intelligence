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

    def listed(self, records):
        import json
        return json.loads((records / store.REGISTRY).read_text(encoding="utf-8"))

    def aged(self, path, days=30):
        import os
        import time
        os.utime(path, (time.time() - days * 86400, time.time() - days * 86400))

    def test_recordings_there_before_are_kept_till_the_user_lets_the_hub_tidy_them(self):
        """Review P2X: those there when the list was begun were taken for an earlier Hub's by their names, and deleted:
        another Hub's copied in as they were named among them. Found from before, they are kept, and said; once the user
        lets the Hub tidy them, they go like its own."""
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            earlier = records / "gw-1-20261001T000000Z.jsonl"
            earlier.write_text('{"kind": 1}\n', encoding="utf-8")
            self.aged(earlier)
            hub = self.hub(folder, 10 ** 9)
            listed = self.listed(records)
            self.assertEqual(listed["files"], {})
            self.assertEqual(list(listed["earlier"]), [earlier.name])
            self.assertIn("earlier_found", listed)
            hub.settings.values["privacy"]["keep_days"] = 7
            self.assertEqual(hub.tidy_records(), [])
            self.assertTrue(earlier.exists())
            status = hub.recordings_status()
            self.assertEqual((status["earlier_files"], status["earlier_bytes"]), (1, earlier.stat().st_size))
            self.assertEqual(hub.adopt_earlier_recordings(), [earlier.name])
            self.assertEqual(hub.tidy_records(), [earlier.name])
            self.assertEqual(self.listed(records)["files"], {})

    def test_another_hubs_recording_copied_in_before_the_first_start_is_kept(self):
        """Review P2X: copied in as it was named before this Hub first ran, it was entered as migrated and deleted."""
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as elsewhere:
            other = Recorder(Path(elsewhere), free_floor=0)
            for n in range(20):
                other.write("gw-9", {"kind": 1, "seq": n})
            other.close()
            made = next(Path(elsewhere).glob("gw-9-*.jsonl"))
            records = Path(folder) / "records"
            records.mkdir()
            copied = records / made.name
            copied.write_bytes(made.read_bytes())
            self.aged(copied)
            hub = self.hub(folder, 1024)
            for n in range(100):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n})
            hub.settings.values["privacy"]["keep_days"] = 7
            hub.tidy_records()
            self.assertTrue(copied.exists(), "by age and by room")
            self.assertTrue(made.exists())
            self.assertLessEqual(self.own_bytes(hub), 1024)
            hub.recorder.close()

    def test_a_file_put_in_place_of_one_the_hub_closed_is_kept(self):
        """Review P2X: the list held names alone, and a file put in place of a closed recording was deleted for it."""
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            for n in range(5):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n})
            hub.recorder.close()
            closed = next(hub.recorder.directory.glob("gw-1-*.jsonl"))
            size = closed.stat().st_size
            self.assertEqual(self.listed(hub.recorder.directory)["files"][closed.name]["bytes"], size)
            closed.write_text('{"kind": 1, "restored": true}\n' * 9, encoding="utf-8")   # another size
            self.aged(closed)
            hub.settings.values["privacy"]["keep_days"] = 7
            hub.settings.values["privacy"]["max_gb"] = 1 / 1024 ** 3   # one byte of room
            self.assertEqual(hub.tidy_records(), [])
            self.assertTrue(closed.exists())
            # the same size, the content another
            twin = closed.with_name(closed.name)
            twin.write_bytes(b"y" * size)
            self.aged(twin)
            self.assertEqual(hub.tidy_records(), [])
            self.assertTrue(twin.exists())

    def test_a_list_that_cannot_be_read_is_set_aside_and_nothing_it_named_is_deleted(self):
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            earlier = records / "gw-1-20261001T000000Z.jsonl"
            earlier.write_text('{"kind": 1}\n' * 50, encoding="utf-8")
            self.aged(earlier)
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
            listed = self.listed(records)
            self.assertNotIn(earlier.name, listed["files"])
            self.assertIn(earlier.name, listed["earlier"], "found from before, kept till the user says")
            self.assertTrue(listed["files"], "a new list, of what this Hub made since")
            self.assertLessEqual(self.own_bytes(hub), 1024)
            hub.recorder.close()

    def test_a_list_that_cannot_be_set_aside_is_not_written_over_and_the_hub_starts(self):
        """Review P2X: moving it aside failed, was let pass, and a new list was written over the old bytes."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            broken = records / store.REGISTRY
            broken.write_text('{"files": ["gw-1-2026', encoding="utf-8")
            with mock.patch.object(store.os, "rename", side_effect=PermissionError("denied")):
                hub = self.hub(folder, 10 ** 9)
                self.assertIsNotNone(hub.recorder.problem)
                self.assertFalse(hub.recorder.write("gw-1", {"kind": 1}))
            self.assertEqual(broken.read_text(encoding="utf-8"), '{"files": ["gw-1-2026')
            self.assertEqual(list(records.glob("gw-1-*.jsonl")), [], "nothing recorded without a list")
            # once it can be set aside, recording goes on
            with mock.patch.object(store.time, "monotonic", return_value=store.time.monotonic() + store.PAUSE_S + 1):
                self.assertTrue(hub.recorder.write("gw-1", {"kind": 1}))
            self.assertEqual(len(list(records.glob(store.REGISTRY + ".unreadable-*"))), 1)
            hub.recorder.close()

    def test_two_lists_set_aside_in_one_second_keep_their_own_names(self):
        with tempfile.TemporaryDirectory() as folder:
            for text in ('{"cut', '[1, 2]'):
                (Path(folder) / store.REGISTRY).write_text(text, encoding="utf-8")
                store.set_aside_registry(folder)
            kept = sorted(path.read_text(encoding="utf-8") for path in Path(folder).glob(store.REGISTRY + ".unreadable-*"))
            self.assertEqual(kept, ['[1, 2]', '{"cut'])

    def test_a_folder_the_list_cannot_be_written_in_pauses_recording_and_the_hub_starts(self):
        """Review P2X: a list that could not be begun stopped the Hub being made, care rules and all."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            (records / "gw-1-20261001T000000Z.jsonl").write_text("{}\n", encoding="utf-8")
            with mock.patch.object(store, "write_registry", side_effect=PermissionError("read-only")):
                hub = self.hub(folder, 10 ** 9)
                self.assertIn("read-only", hub.recorder.problem)
                self.assertFalse(hub.recorder.write("gw-1", {"kind": 1}))
            with mock.patch.object(store.time, "monotonic", return_value=store.time.monotonic() + store.PAUSE_S + 1):
                self.assertTrue(hub.recorder.write("gw-1", {"kind": 1}))
            self.assertIn("gw-1-20261001T000000Z.jsonl", self.listed(records)["earlier"])
            hub.recorder.close()

    def test_a_smaller_room_closes_the_files_being_written_and_they_go_as_the_oldest(self):
        """Review P2X: with the room made smaller than the file being written, tidying passed over it and the folder
        stayed over its room."""
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 16384)   # segments of 1 KiB
            for n in range(10):
                self.assertTrue(hub.recorder.write("gw-1", {"kind": 1, "seq": n, "pad": "x" * 70}))
            self.assertEqual(len(hub.recorder.files), 1)
            self.assertGreater(self.own_bytes(hub), 512, "the one file being written is over the new room alone")
            hub.settings.values["privacy"]["max_gb"] = 512 / 1024 ** 3
            hub.tidy_records()
            self.assertLessEqual(self.own_bytes(hub), 512)
            self.assertTrue(hub.recorder.write("gw-1", {"kind": 1, "seq": 99}), "recording goes on in a new file")
            self.assertLessEqual(self.own_bytes(hub), 512)
            hub.recorder.close()

    def test_a_list_as_the_hub_wrote_it_before_is_read(self):
        """Version 1 (c6c0448): names, and those taken for an earlier Hub's, which are now found from before."""
        import json
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            mine, before = records / "gw-1-20261120T000000Z.jsonl", records / "gw-1-20261001T000000Z.jsonl"
            for path in (mine, before):
                path.write_text('{"kind": 1}\n', encoding="utf-8")
            (records / store.REGISTRY).write_text(json.dumps({"version": 1, "files": [mine.name, before.name],
                                                              "migrated": {"at": "x", "files": [before.name]}}), encoding="utf-8")
            self.hub(folder, 10 ** 9)
            listed = self.listed(records)
            self.assertEqual(listed["files"][mine.name]["bytes"], mine.stat().st_size)
            self.assertEqual(listed["earlier"][before.name]["bytes"], before.stat().st_size)

    def test_with_no_room_at_all_recording_pauses_and_says_why(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10)
            self.assertFalse(hub.recorder.write("gw-1", {"kind": 1, "seq": 1}))
            self.assertIn("limit", hub.recorder.problem)
            hub.recorder.close()


if __name__ == "__main__":
    unittest.main()
