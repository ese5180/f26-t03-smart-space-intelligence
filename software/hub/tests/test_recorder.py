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
            hub.settings.values["privacy"]["ask_before_delete"] = False   # the deleting itself, unasked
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

    def test_a_list_as_the_hub_wrote_it_before_names_only_recordings_found_from_before(self):
        """Versions 1 and 2 named files by name, or by their ends: nothing on them shows a file is still what the Hub
        wrote, so all they named is found from before (review P2Y)."""
        import json
        for listed_before in ({"version": 1, "files": ["gw-1-20261120T000000Z.jsonl", "gw-1-20261001T000000Z.jsonl"],
                               "migrated": {"at": "x", "files": ["gw-1-20261001T000000Z.jsonl"]}},
                              {"version": 2, "files": {"gw-1-20261120T000000Z.jsonl": {"bytes": 12, "ends": "0" * 64}},
                               "earlier": {"gw-1-20261001T000000Z.jsonl": {}}}):
            with tempfile.TemporaryDirectory() as folder:
                records = Path(folder) / "records"
                records.mkdir()
                for name in ("gw-1-20261120T000000Z.jsonl", "gw-1-20261001T000000Z.jsonl"):
                    (records / name).write_text('{"kind": 1}\n', encoding="utf-8")
                (records / store.REGISTRY).write_text(json.dumps(listed_before), encoding="utf-8")
                self.hub(folder, 10 ** 9)
                listed = self.listed(records)
                self.assertEqual(listed["version"], store.REGISTRY_VERSION)
                self.assertEqual(listed["files"], {})
                self.assertEqual(sorted(listed["earlier"]), ["gw-1-20261001T000000Z.jsonl", "gw-1-20261120T000000Z.jsonl"])

    def test_a_list_that_is_not_text_is_set_aside_and_the_hub_starts(self):
        """Review P2Y: bytes that are not UTF-8 raised past the list's check and stopped the Hub being made."""
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            (records / store.REGISTRY).write_bytes(b'{"version": 3, "files": {"\xff\xfe": {}}}')
            hub = self.hub(folder, 10 ** 9)
            self.assertTrue(hub.recorder.write("gw-1", {"kind": 1}))
            aside = list(records.glob(store.REGISTRY + ".unreadable-*"))
            self.assertEqual(len(aside), 1)
            self.assertEqual(aside[0].read_bytes(), b'{"version": 3, "files": {"\xff\xfe": {}}}')
            hub.recorder.close()

    def test_an_entry_not_as_the_hub_writes_it_makes_the_list_unreadable(self):
        import json
        with tempfile.TemporaryDirectory() as folder:
            for known in ({"bytes": 1}, {"bytes": 1, "mtime_ns": 1, "file_id": 1, "sha256": "x"},
                          {"bytes": -1, "mtime_ns": 1, "file_id": 1, "sha256": "0" * 64}, "gw-1"):
                (Path(folder) / store.REGISTRY).write_text(json.dumps({"version": 3, "files": {"a.jsonl": known}}), encoding="utf-8")
                with self.assertRaises(store.RegistryUnreadable, msg=known):
                    store.read_registry(folder)

    def test_a_recording_is_known_by_all_of_it_as_written(self):
        """Its SHA-256 worked out as it is written, of the bytes on the disk: closing it reads nothing."""
        import hashlib
        import os
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            for n in range(30):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n})
            hub.recorder.close()
            path = next(hub.recorder.directory.glob("gw-1-*.jsonl"))
            known = self.listed(hub.recorder.directory)["files"][path.name]
            self.assertEqual(known["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(known["bytes"], path.stat().st_size)
            self.assertTrue(path.read_bytes().endswith(os.linesep.encode()))

    def test_a_long_recording_changed_in_the_middle_is_kept_and_no_longer_counted(self):
        """Review P2Y: only its first and last 64 KiB were compared, and a change between them was deleted. Kept, it
        held the Hub's room too, and recording stayed paused."""
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            for n in range(400):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n, "pad": "x" * 480})
            hub.recorder.close()
            path = next(hub.recorder.directory.glob("gw-1-*.jsonl"))
            size = path.stat().st_size
            self.assertGreater(size, 3 * store.HASH_CHUNK // 16)
            data = bytearray(path.read_bytes())
            middle = size // 2
            data[middle] = ord("y") if data[middle] != ord("y") else ord("z")
            path.write_bytes(bytes(data))   # the same size, a later time
            hub.settings.values["privacy"]["max_gb"] = 1024 / 1024 ** 3
            self.assertEqual(hub.tidy_records(), [])
            self.assertTrue(path.exists())
            self.assertNotIn(path.name, self.listed(hub.recorder.directory)["files"])
            status = hub.recordings_status()
            self.assertEqual(status["own_bytes"], 0)
            self.assertEqual(status["others_bytes"], size)
            self.assertTrue(hub.recorder.write("gw-1", {"kind": 1, "seq": 1}), "recording goes on")
            hub.recorder.close()

    def test_a_file_touched_but_unchanged_is_still_the_hubs(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            for n in range(5):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n})
            hub.recorder.close()
            path = next(hub.recorder.directory.glob("gw-1-*.jsonl"))
            self.aged(path)
            hub.settings.values["privacy"]["keep_days"] = 7
            hub.settings.values["privacy"]["ask_before_delete"] = False   # the deleting itself, unasked
            self.assertEqual(hub.tidy_records(), [path.name])

    def test_one_left_open_by_a_hub_that_ended_is_found_from_before(self):
        """Review P2Y: a file put in its place after the Hub ended was entered as it was then, and deleted at 7 days."""
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            hub.recorder.write("gw-1", {"kind": 1})
            path = next(hub.recorder.directory.glob("gw-1-*.jsonl"))
            self.assertEqual(self.listed(hub.recorder.directory)["files"][path.name], {})
            hub.recorder.files.pop("gw-1").close()   # the Hub ended without closing it
            path.write_text('{"restored": true}\n' * 5, encoding="utf-8")
            self.aged(path)
            again = self.hub(folder, 10 ** 9)
            listed = self.listed(again.recorder.directory)
            self.assertNotIn(path.name, listed["files"])
            self.assertIn(path.name, listed["earlier"])
            again.settings.values["privacy"]["keep_days"] = 7
            again.settings.values["privacy"]["ask_before_delete"] = False   # the deleting itself, unasked
            self.assertEqual(again.tidy_records(), [])
            self.assertTrue(path.exists())

    def test_one_changed_after_it_was_found_is_not_taken_when_the_user_applies_the_limits(self):
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            kept, changed = records / "gw-1-20261001T000000Z.jsonl", records / "gw-1-20261002T000000Z.jsonl"
            for path in (kept, changed):
                path.write_text('{"kind": 1}\n', encoding="utf-8")
            hub = self.hub(folder, 10 ** 9)
            changed.write_text('{"kind": 2}\n{"kind": 2}\n', encoding="utf-8")
            self.assertEqual(hub.adopt_earlier_recordings(), [kept.name])
            listed = self.listed(records)
            self.assertEqual(list(listed["files"]), [kept.name])
            self.assertEqual(listed["earlier"], {})
            self.assertEqual(hub.recordings_status()["others_bytes"], changed.stat().st_size)

    def test_the_page_is_told_how_many_from_before_are_past_the_days_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            for day, age in (("01", 30), ("02", 1)):
                path = records / f"gw-1-202610{day}T000000Z.jsonl"
                path.write_text("{}\n", encoding="utf-8")
                self.aged(path, age)
            hub = self.hub(folder, 10 ** 9)
            hub.settings.values["privacy"]["keep_days"] = 7
            status = hub.recordings_status()
            self.assertEqual((status["earlier_files"], status["earlier_older"], status["keep_days"]), (2, 1, 7))

    def closed_one(self, hub, packets=40):
        for n in range(packets):
            hub.recorder.write("gw-1", {"kind": 1, "seq": n, "pad": "x" * 40})
        hub.recorder.close()
        return next(hub.recorder.directory.glob("gw-1-*.jsonl"))

    def test_a_change_that_keeps_size_and_time_is_still_found(self):
        """Review P2Z: the file system's word (size, time, id) was taken, and a change with its time put back deleted."""
        import os
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            path = self.closed_one(hub)
            before = os.stat(path)
            data = bytearray(path.read_bytes())
            data[len(data) // 2] ^= 1
            with open(path, "r+b") as stream:   # in place: the same file, the same size
                stream.write(bytes(data))
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.assertEqual((os.stat(path).st_size, os.stat(path).st_mtime_ns, os.stat(path).st_ino),
                             (before.st_size, before.st_mtime_ns, before.st_ino))
            hub.settings.values["privacy"]["max_gb"] = 1 / 1024 ** 3
            self.assertEqual(hub.tidy_records(), [])
            self.assertTrue(path.exists())
            self.assertNotIn(path.name, self.listed(hub.recorder.directory)["files"])

    def test_a_change_made_while_it_was_written_is_found(self):
        """Review P2Z: another writer changed the file being written; closing it put the Hub's digest beside the file
        system's word of the changed file, and it was deleted."""
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            for n in range(20):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n})
            path = next(hub.recorder.directory.glob("gw-1-*.jsonl"))
            with open(path, "r+b") as other:   # another handle, the same length
                other.seek(3)
                other.write(b"Z")
            hub.recorder.close()
            self.aged(path)
            hub.settings.values["privacy"]["keep_days"] = 7
            self.assertEqual(hub.tidy_records(), [])
            self.assertTrue(path.exists())

    def test_the_room_is_kept_on_the_next_recording_after_the_limits_are_applied(self):
        """Review P2Z: the recorder kept the total it had before, and the next frame went past the room."""
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            for day in ("01", "02", "03"):
                (records / f"gw-1-202610{day}T000000Z.jsonl").write_text('{"kind": 1, "pad": "' + "x" * 120 + '"}\n',
                                                                      encoding="utf-8")
            hub = self.hub(folder, 512)
            self.assertTrue(hub.recorder.write("gw-1", {"kind": 1, "seq": 0}))
            token = hub.recordings_status()["earlier_token"]
            self.assertEqual(len(hub.adopt_earlier_recordings(token)), 3)
            self.assertTrue(hub.recorder.write("gw-1", {"kind": 1, "seq": 1}))
            self.assertLessEqual(self.own_bytes(hub), 512)
            hub.recorder.close()

    def test_the_limits_are_applied_only_to_the_recordings_shown(self):
        """Review P2Z: one found after the page asked was taken with those the user was shown."""
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            shown = records / "gw-1-20261001T000000Z.jsonl"
            shown.write_text("{}\n", encoding="utf-8")
            hub = self.hub(folder, 10 ** 9)
            token = hub.recordings_status()["earlier_token"]
            later = records / "gw-1-20261002T000000Z.jsonl"
            later.write_text("{}\n", encoding="utf-8")
            store.change_registry(records, lambda listed: listed["earlier"].__setitem__(later.name, store._seen(later.stat())))
            with self.assertRaises(store.EarlierChanged):
                hub.adopt_earlier_recordings(token)
            self.assertEqual(self.listed(records)["files"], {}, "nothing taken")
            self.assertEqual(sorted(hub.adopt_earlier_recordings(hub.recordings_status()["earlier_token"])),
                             [shown.name, later.name])

    @unittest.skipUnless(__import__("os").name == "nt", "Windows' handles")
    def test_one_open_elsewhere_is_kept_and_goes_next_time(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            path = self.closed_one(hub)
            known = self.listed(hub.recorder.directory)["files"][path.name]
            with open(path, "ab"):
                self.assertEqual(store.delete_if_same(path, known), "busy")
            self.assertTrue(path.exists())
            self.assertEqual(store.delete_if_same(path, known), "deleted")
            self.assertFalse(path.exists())

    def test_the_hub_tidies_its_recordings_off_its_own_thread(self):
        """Each is read whole before it goes: never on the thread the care rules run on (review P2Z)."""
        import asyncio
        import threading
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            path = self.closed_one(hub)
            self.aged(path)
            hub.settings.values["privacy"]["keep_days"] = 7
            hub.settings.values["privacy"]["ask_before_delete"] = False   # the deleting itself, unasked
            threads = []
            real = store.delete_if_same

            def watched(*args):
                threads.append(threading.get_ident())
                return real(*args)

            async def run():
                with mock.patch("s2i_hub.hub.delete_if_same", watched):
                    self.assertFalse(hub._tidy_soon(), "not done before it returns")
                    await hub._tidy_task
            asyncio.run(run())
            self.assertFalse(path.exists())
            self.assertTrue(threads)
            self.assertNotIn(threading.get_ident(), threads)

    def test_a_total_looked_at_again_from_another_thread_never_stops_a_write(self):
        """Review P3A: a tidy on another thread cleared the total as a write added to it, and the write raised."""
        import threading
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            stop = threading.Event()

            def again():
                while not stop.is_set():
                    hub.recorder.invalidate()
            other = threading.Thread(target=again)
            other.start()
            try:
                written = [hub.recorder.write("gw-1", {"kind": 1, "seq": n}) for n in range(120)]
            finally:
                stop.set()
                other.join()
            self.assertTrue(all(written))
            hub.recorder.close()

    def test_whatever_recording_meets_it_never_raises(self):
        """The frame is handed to the care rules after it is recorded: nothing may be raised past write (review P3A)."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            with mock.patch.object(hub.recorder, "_keep_to", side_effect=TypeError("unsupported operand")):
                self.assertFalse(hub.recorder.write("gw-1", {"kind": 1}))
            self.assertIn("Recording failed", hub.recorder.problem)
            hub.recorder.close()

    def test_a_tidy_closing_files_does_not_hold_the_hubs_thread_through_the_list(self):
        """Review P3A: closing files for a smaller room held the recorder's lock through writing the list."""
        import threading
        import time as clock
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            for n in range(5):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n})
                hub.recorder.write("gw-2", {"kind": 1, "seq": n})
            real = store.write_registry

            def slow(*args):
                clock.sleep(.3)
                return real(*args)
            with mock.patch.object(store, "write_registry", slow):
                closing = threading.Thread(target=hub.recorder.close_all)
                closing.start()
                clock.sleep(.05)
                began = clock.monotonic()
                with hub.recorder.lock:
                    waited = clock.monotonic() - began
                closing.join()
            self.assertLess(waited, .1)
            self.assertEqual(len([k for k in self.listed(hub.recorder.directory)["files"].values() if k]), 2)

    def test_a_closing_that_could_not_be_entered_is_entered_later_and_goes(self):
        """Review P3A: the list could not be written as a file was closed; its entry stayed as being written and held
        the room for good."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            for n in range(20):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n})
            path = next(hub.recorder.directory.glob("gw-1-*.jsonl"))
            with mock.patch.object(store, "change_registry", side_effect=PermissionError("read-only for a moment")):
                hub.recorder.close()
            self.assertEqual(self.listed(hub.recorder.directory)["files"][path.name], {})
            self.assertEqual(len(hub.recorder.to_enter), 1, "kept to be entered")
            hub.settings.values["privacy"]["max_gb"] = 1 / 1024 ** 3
            self.assertEqual(hub.tidy_records(), [path.name], "entered, then gone by room")

    def test_an_entry_left_open_that_no_one_here_writes_is_found_from_before(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            hub.recorder.directory.mkdir(parents=True, exist_ok=True)
            stray = hub.recorder.directory / "gw-7-20261101T000000Z.jsonl"
            stray.write_text("{}\n", encoding="utf-8")
            store.change_registry(hub.recorder.directory, lambda listed: listed["files"].__setitem__(stray.name, {}))
            hub.tidy_records()
            listed = self.listed(hub.recorder.directory)
            self.assertNotIn(stray.name, listed["files"])
            self.assertIn(stray.name, listed["earlier"])

    def test_the_page_and_the_hub_take_the_same_recordings_from_before(self):
        """Review P3A: one found from before then changed was left out of the page's token and kept in the Hub's, and
        every token the page brought was refused."""
        import os
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            records.mkdir()
            same, changed = records / "gw-1-20261001T000000Z.jsonl", records / "gw-1-20261002T000000Z.jsonl"
            for path in (same, changed):
                path.write_text("{}\n", encoding="utf-8")
            hub = self.hub(folder, 10 ** 9)
            changed.write_text("{}\n{}\n", encoding="utf-8")
            status = hub.recordings_status()
            self.assertEqual(status["earlier_files"], 1)
            self.assertEqual(hub.adopt_earlier_recordings(status["earlier_token"]), [same.name])

    def test_a_link_in_place_of_a_recording_is_not_followed(self):
        """Review P3A: the handle was opened on what a link led to, and that was compared and deleted."""
        import os
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as elsewhere:
            hub = self.hub(folder, 10 ** 9)
            path = self.closed_one(hub)
            known = self.listed(hub.recorder.directory)["files"][path.name]
            target = Path(elsewhere) / "kept.jsonl"
            target.write_bytes(path.read_bytes())   # every byte the recording's
            path.unlink()
            try:
                os.symlink(target, path)
            except OSError as exc:
                self.skipTest(f"no symbolic links here: {exc}")
            self.assertEqual(store.delete_if_same(path, known), "changed")
            self.assertTrue(target.exists())
            self.assertNotIn(path, store.recordings_in(hub.recorder.directory)["own"])

    @unittest.skipUnless(__import__("os").name == "nt", "a Windows junction")
    def test_a_junction_in_place_of_a_recording_is_not_followed(self):
        import subprocess
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as elsewhere:
            hub = self.hub(folder, 10 ** 9)
            path = self.closed_one(hub)
            known = self.listed(hub.recorder.directory)["files"][path.name]
            kept = Path(elsewhere) / "kept.txt"
            kept.write_text("someone else's", encoding="utf-8")
            path.unlink()
            subprocess.run(["cmd", "/c", "mklink", "/J", str(path), elsewhere], check=True, capture_output=True)
            try:
                self.assertIn(store.delete_if_same(path, known), ("changed", "busy"))
                self.assertTrue(kept.exists())
                self.assertNotIn(path, store.recordings_in(hub.recorder.directory)["own"])
                hub.settings.values["privacy"]["max_gb"] = 1 / 1024 ** 3   # a room it would have to go for
                self.assertEqual(hub.tidy_records(), [])
                self.assertTrue(kept.exists())
            finally:
                subprocess.run(["cmd", "/c", "rmdir", str(path)], check=True)   # the junction only, never /s

    def test_a_recording_reached_another_way_is_not_deleted_there(self):
        """The handle's own file must be in the recordings' folder: one named through another folder is not."""
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as elsewhere:
            hub = self.hub(folder, 10 ** 9)
            path = self.closed_one(hub)
            known = self.listed(hub.recorder.directory)["files"][path.name]
            self.assertEqual(store.delete_if_same(path, known, directory=elsewhere), "changed")
            self.assertTrue(path.exists())

    def test_a_closing_that_fails_in_any_branch_stays_to_be_entered_with_the_rest(self):
        """Review P3B: a file gone before it was entered, and the list not to be written just then, let the whole queue
        go; the others were left as being written for good, and held the room."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            for n in range(5):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n})
                hub.recorder.write("gw-2", {"kind": 1, "seq": n})
            first, second = (next(hub.recorder.directory.glob(f"{gw}-*.jsonl")) for gw in ("gw-1", "gw-2"))
            with mock.patch.object(store, "change_registry", side_effect=PermissionError("read-only")):
                hub.recorder.close()
            self.assertEqual(len(hub.recorder.to_enter), 2)
            first.unlink()   # gone before it could be entered
            real, calls = store.change_registry, []

            def once(*args):
                calls.append(1)
                if len(calls) == 1:
                    raise PermissionError("read-only once more")
                return real(*args)
            with mock.patch.object(store, "change_registry", once):
                hub.recorder.enter_closed()
            self.assertEqual(len(hub.recorder.to_enter), 1, "the one that failed stays; the other was entered")
            hub.recorder.enter_closed()
            self.assertEqual(hub.recorder.to_enter, [])
            listed = self.listed(hub.recorder.directory)["files"]
            self.assertNotIn(first.name, listed)
            self.assertIn("sha256", listed[second.name])
            hub.settings.values["privacy"]["max_gb"] = 1 / 1024 ** 3
            self.assertEqual(hub.tidy_records(), [second.name])

    def test_a_new_file_that_cannot_be_opened_is_taken_back_off_the_list(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            real = Path.open

            def recording_denied(path, *args, **kwargs):
                if path.suffix == ".jsonl":
                    raise PermissionError("denied")
                return real(path, *args, **kwargs)
            # the recording's file cannot be opened, the list can be written
            with mock.patch.object(Path, "open", autospec=True, side_effect=recording_denied):
                self.assertFalse(hub.recorder.write("gw-1", {"kind": 1}))
            self.assertEqual(hub.recorder.open_names(), set())
            self.assertEqual(self.listed(hub.recorder.directory)["files"], {})
            # nothing can be opened, the list neither: a passing refusal, and the list is not set aside for it
            hub.recorder.paused_until = 0
            denied = PermissionError("denied")
            with mock.patch.object(Path, "open", side_effect=denied), mock.patch.object(Path, "read_bytes", side_effect=denied):
                self.assertFalse(hub.recorder.write("gw-1", {"kind": 1}))
            self.assertEqual(hub.recorder.open_names(), set())
            self.assertEqual(self.listed(hub.recorder.directory)["files"], {})
            self.assertEqual(list(hub.recorder.directory.glob(store.REGISTRY + ".unreadable-*")), [])

    def test_the_hubs_thread_only_hands_packets_over_once_it_runs(self):
        """Review P3B: opening a file waited on the list while a tidy wrote it, on the Hub's thread."""
        import threading
        import time as clock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            hub.recorder.threaded = True
            held, go = threading.Event(), threading.Event()

            def slow_list():
                with store._LOCK:   # a tidy writing the list, slowly
                    held.set()
                    go.wait(5)
            other = threading.Thread(target=slow_list)
            other.start()
            held.wait(5)
            began = clock.monotonic()
            self.assertTrue(hub.recorder.submit("gw-9", {"kind": 1, "seq": 1}))   # a new gateway: a new file
            self.assertLess(clock.monotonic() - began, .05)
            go.set()
            other.join()
            self.assertTrue(hub.recorder.drain())
            self.assertEqual(len(list(hub.recorder.directory.glob("gw-9-*.jsonl"))), 1)
            self.assertTrue(hub.recorder.close())
            hub.recorder.worker.join(1)
            self.assertFalse(hub.recorder.worker.is_alive(), "the recording thread stops once it has closed")

    def test_a_recording_thread_far_behind_is_said_and_the_hub_goes_on(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            hub.recorder.threaded = True
            hub.recorder.queue = store.queue.Queue(1)
            with mock.patch.object(hub.recorder, "_start_worker"):   # a thread that never takes anything
                self.assertTrue(hub.recorder.submit("gw-1", {"kind": 1}))
                self.assertFalse(hub.recorder.submit("gw-1", {"kind": 1}))
            self.assertEqual(hub.recorder.problem, store.BEHIND)

    def test_whatever_recording_meets_the_packet_goes_on_to_the_care_rules(self):
        """Review P3B: recording comes before the care rules in a packet's way, and a failure there kept the frame from
        them."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            with mock.patch.object(hub.recorder, "submit", side_effect=RuntimeError("anything")):
                hub._keep_packet("gw-1", {"kind": 1})   # does not raise

    @unittest.skipUnless(__import__("os").name == "nt", "Windows' handles")
    def test_a_recording_that_could_not_be_deleted_is_counted_once(self):
        """Review P3B: past its days and over the room, one file kept open was counted twice."""
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            path = self.closed_one(hub)
            self.aged(path)
            hub.settings.values["privacy"].update(keep_days=7, max_gb=1 / 1024 ** 3)
            with open(path, "ab"):
                self.assertEqual(hub.tidy_records(), [])
            self.assertEqual(hub.recordings_status()["busy_files"], 1)

    def test_a_tidy_asked_for_and_the_recorder_at_its_room_both_finish(self):
        """Review P3C: the recording thread, holding its lock at the room's edge, waited for the tidy's lock, which a
        tidy on another thread held while it waited for the recorder's. Now every tidy is the recording thread's."""
        import threading
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 4096)
            hub.recorder.threaded = True
            stop = threading.Event()

            def ask():
                while not stop.is_set():
                    hub._tidy_soon()
                    stop.wait(.05)
            asking = threading.Thread(target=ask)
            asking.start()
            try:
                for n in range(300):
                    hub.recorder.submit("gw-1", {"kind": 1, "seq": n, "pad": "x" * 40})
                drained = hub.recorder.drain(20)
            finally:
                stop.set()
                asking.join()
            self.assertTrue(drained, "neither waited on the other")
            self.assertTrue(hub.recorder.drain(20))
            self.assertLessEqual(self.own_bytes(hub), 4096)
            self.assertTrue(hub.recorder.close())

    def test_a_tidy_under_way_elsewhere_is_not_waited_on_by_the_recorder(self):
        import threading
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 2048)
            hub.recorder.threaded = True
            with hub._tidying:   # a tidy under way on another thread
                for n in range(100):
                    hub.recorder.submit("gw-1", {"kind": 1, "seq": n, "pad": "x" * 40})
                self.assertTrue(hub.recorder.drain(10), "the recorder went on: paused for room, never stuck")
            self.assertTrue(hub.recorder.close())

    def test_closing_gives_up_in_time_on_a_recording_thread_that_does_not_stop(self):
        """Review P3C: closing waited on the thread for good, and forgot it was still running."""
        import threading
        import time as clock
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            hub.recorder.threaded = True
            stuck = threading.Event()
            with mock.patch.object(hub.recorder, "write", lambda *args: stuck.wait(30)):
                hub.recorder.submit("gw-1", {"kind": 1})
                began = clock.monotonic()
                self.assertFalse(hub.recorder.close(timeout=.5))
                self.assertLess(clock.monotonic() - began, 2)
                self.assertIsNotNone(hub.recorder.worker, "still known to be running")
            stuck.set()
            self.assertTrue(hub.recorder.close())

    def test_the_hub_closes_recording_off_its_loop_and_within_its_time(self):
        """Review P3C: Hub.stop closed the recorder on the event loop, and the loop waited on the recording thread.
        Review P3D: the last entering, on the loop's executor, went on after the wait gave up, and asyncio.run's end
        waited on the executor: with that entering slowed to 400 ms, the run took 415 ms to end."""
        import asyncio
        import time as clock
        from unittest import mock
        from s2i_hub import hub as hub_module
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            hub.recorder.threaded = True
            for n in range(20):
                hub.recorder.submit("gw-1", {"kind": 1, "seq": n})
            self.assertTrue(hub.recorder.drain(5))
            real = store.write_registry

            def slow(directory, listed):
                clock.sleep(.4)
                real(directory, listed)

            async def run():
                late = []
                loop = asyncio.get_running_loop()
                asked = loop.time()
                loop.call_later(.02, lambda: late.append(loop.time() - asked))
                closed = await hub._close_recorder()
                return closed, late
            with mock.patch.object(store, "write_registry", slow), mock.patch.object(hub_module, "RECORDER_CLOSE_S", .1):
                began = clock.monotonic()
                closed, late = asyncio.run(run())
                ended = clock.monotonic() - began
                self.assertFalse(closed, "not entered in time, and said so")
                self.assertLess(ended, .3, "the loop's end waits on nothing of recording's")
                self.assertTrue(late and late[0] < .15, late)
                self.assertTrue(hub.recorder.closed.wait(5), "the recording thread goes on and closes")
            self.assertTrue(hub.recorder.closed_ok)
            listed = store.read_registry(hub.recorder.directory)
            self.assertTrue(listed["files"] and all(entry.get("sha256") for entry in listed["files"].values()))

    def test_the_recorder_closes_what_it_was_handed_and_says_so(self):
        """Closing after many packets: every one written, every file entered, before closed is said."""
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            hub.recorder.threaded = True
            for n in range(500):
                self.assertTrue(hub.recorder.submit(f"gw-{n % 3}", {"kind": 1, "seq": n}))
            self.assertTrue(hub.recorder.close(10))
            self.assertFalse(hub.recorder.submit("gw-1", {"kind": 1}), "nothing taken once it is closing")
            lines = sum(len(path.read_bytes().splitlines()) for path in hub.recorder.directory.glob("gw-*.jsonl"))
            self.assertEqual(lines, 500)
            listed = store.read_registry(hub.recorder.directory)
            self.assertEqual(len(listed["files"]), 3)
            self.assertTrue(all(entry.get("sha256") for entry in listed["files"].values()))
            hub.recorder.reopen()
            self.assertTrue(hub.recorder.submit("gw-1", {"kind": 1}), "a Hub started again records again")
            self.assertTrue(hub.recorder.close(10))

    def test_work_handed_over_as_a_closing_begins_is_done_before_it_or_not_taken(self):
        """Review P3E: a thread that had seen no closing was held up; the closing was done and its thread gone; let go, it
        handed its work to a recording thread of its own, which did it after the files were closed (True, and closed)."""
        import threading
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            hub.recorder.threaded = True
            handing, go = threading.Event(), threading.Event()

            class Held(store.queue.Queue):
                def put_nowait(self, item):
                    if item[0] == "task":   # held up as it hands its work over
                        handing.set()
                        go.wait(5)
                    return super().put_nowait(item)
            hub.recorder.queue = Held(store.QUEUE_MAX)   # before any recording thread waits on the queue
            hub.recorder.submit("gw-1", {"kind": 1})
            self.assertTrue(hub.recorder.drain(5))
            ran, taken = [], []
            work = lambda: ran.append(hub.recorder.closed.is_set())   # noqa: E731
            giver = threading.Thread(target=lambda: taken.append(hub.recorder.submit_task(work)))
            giver.start()
            self.assertTrue(handing.wait(5))
            closer = threading.Thread(target=hub.recorder.ask_close)
            closer.start()
            closer.join(.3)
            self.assertTrue(closer.is_alive(), "the closing waits for the handing over under way")
            go.set()
            giver.join(5)
            closer.join(5)
            self.assertTrue(hub.recorder.closed.wait(5))
            self.assertEqual((taken, ran), ([True], [False]), "taken, and done before the files were closed")
            self.assertTrue(hub.recorder.closed_ok)
            late = []
            self.assertFalse(hub.recorder.submit_task(lambda: late.append(1)), "nothing taken once it is closing")
            self.assertFalse(hub.recorder.submit("gw-1", {"kind": 1}))
            hub.recorder.worker.join(2)
            self.assertFalse(hub.recorder.worker.is_alive())
            self.assertIsNone(hub.recorder._live, "and no thread of its own started")
            self.assertEqual(late, [])

    def test_started_again_while_a_slow_closing_is_still_entering_records_once_it_is_done(self):
        """Review P3E: reopen() asked while the last entering was slower than the closing's time was lost, and the
        packets after it were refused until reopen() was asked again."""
        import time as clock
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            hub.recorder.threaded = True
            hub.recorder.submit("gw-1", {"kind": 1, "seq": 0})
            self.assertTrue(hub.recorder.drain(5))
            real = store.write_registry

            def slow(directory, listed):
                clock.sleep(.4)
                real(directory, listed)
            with mock.patch.object(store, "write_registry", slow):
                self.assertFalse(hub.recorder.close(timeout=.05), "not done in time")
                hub.recorder.reopen()
                self.assertFalse(hub.recorder.submit("gw-1", {"kind": 1}), "not while it is still closing")
                self.assertTrue(hub.recorder.closed.wait(5))
            self.assertTrue(hub.recorder.submit("gw-1", {"kind": 1, "seq": 1}), "taken again, with no second reopen")
            self.assertTrue(hub.recorder.drain(5))
            self.assertTrue(hub.recorder.close(5))
            lines = [json.loads(line) for path in sorted(hub.recorder.directory.glob("gw-1-*.jsonl"))
                     for line in path.read_bytes().splitlines()]
            self.assertEqual(sorted(line.get("seq") for line in lines), [0, 1])   # two files begun in one second

    def test_a_recorder_not_threaded_takes_nothing_once_closed(self):
        """Review P3F: not threaded, submit() wrote on after close(), opening a new file with closed still set."""
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            self.assertFalse(hub.recorder.threaded)
            self.assertTrue(hub.recorder.submit("gw-1", {"kind": 1}))
            self.assertTrue(hub.recorder.close(5))
            files = sorted(hub.recorder.directory.glob("gw-*.jsonl"))
            self.assertFalse(hub.recorder.submit("gw-2", {"kind": 1}))
            self.assertEqual(sorted(hub.recorder.directory.glob("gw-*.jsonl")), files, "no new file")
            self.assertEqual(hub.recorder.files, {}, "none open")
            self.assertTrue(hub.recorder.closed.is_set())

    def test_a_recorder_not_threaded_keeps_to_its_closing_time_while_it_writes(self):
        """Review P3G: a write here and now held the closing's lock, and close(0.05) waited 325 ms for it. The closing
        waits for it on its own thread, and closes the file it wrote once it is done."""
        import threading
        import time as clock
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            self.assertTrue(hub.recorder.submit("gw-1", {"kind": 1, "seq": 0}))
            real = hub.recorder._write

            def slow(gateway, packet):
                clock.sleep(.3)
                return real(gateway, packet)
            with mock.patch.object(hub.recorder, "_write", slow):
                writer = threading.Thread(target=hub.recorder.submit, args=("gw-1", {"kind": 1, "seq": 1}))
                writer.start()
                clock.sleep(.05)   # the write under way
                began = clock.monotonic()
                self.assertFalse(hub.recorder.close(.05), "not done in its time")
                self.assertLess(clock.monotonic() - began, .2)
                writer.join(5)
                self.assertTrue(hub.recorder.closed.wait(5))
            self.assertTrue(hub.recorder.closed_ok)
            self.assertEqual(hub.recorder.files, {}, "the file it wrote closed")
            lines = [json.loads(line) for path in hub.recorder.directory.glob("gw-1-*.jsonl") for line in path.read_bytes().splitlines()]
            self.assertEqual(sorted(line["seq"] for line in lines), [0, 1])
            self.assertFalse(hub.recorder.submit("gw-1", {"kind": 1}))

    def test_a_recorder_not_threaded_closes_only_after_its_idle_closing_is_entered(self):
        """Review P3H: not threaded, close() said all was entered while closing an idle file was still entering it, and
        that entering then failed once and was left to be entered after."""
        import threading
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            self.assertTrue(hub.recorder.submit("gw-1", {"kind": 1}))
            real = store.write_registry
            entering, go, calls = threading.Event(), threading.Event(), []

            def held_once(directory, listed):
                calls.append(1)
                if len(calls) == 1:   # the idle closing's entering, held, and then failing once
                    entering.set()
                    go.wait(5)
                    raise OSError("the disk is busy just now")
                real(directory, listed)
            with mock.patch.object(store, "write_registry", held_once):
                idle = threading.Thread(target=hub.recorder.submit_close_idle, args=(0,))
                idle.start()
                self.assertTrue(entering.wait(5))
                self.assertFalse(hub.recorder.close(.3), "not said closed while the idle closing is being entered")
                go.set()
                idle.join(5)
                self.assertTrue(hub.recorder.closed.wait(5))
            self.assertTrue(hub.recorder.closed_ok, "entered after all, by the closing")
            self.assertEqual(hub.recorder.to_enter, [])
            listed = store.read_registry(hub.recorder.directory)
            self.assertTrue(listed["files"] and all(entry.get("sha256") for entry in listed["files"].values()), listed)

    def test_closed_again_after_a_reopen_stays_closed(self):
        """The last asked of the two stands: reopen() and then a closing, both while a slow closing is entering."""
        import time as clock
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            hub.recorder.threaded = True
            hub.recorder.submit("gw-1", {"kind": 1})
            self.assertTrue(hub.recorder.drain(5))
            real = store.write_registry

            def slow(directory, listed):
                clock.sleep(.4)
                real(directory, listed)
            with mock.patch.object(store, "write_registry", slow):
                self.assertFalse(hub.recorder.close(timeout=.05))
                hub.recorder.reopen()
                hub.recorder.ask_close()
                self.assertTrue(hub.recorder.closed.wait(5))
            self.assertFalse(hub.recorder.submit("gw-1", {"kind": 1}))

    def test_a_hub_whose_last_entering_is_stuck_still_ends_in_time_and_is_found_from_before_at_the_next_start(self):
        """Review P3D, in a process of its own: the list's last write stuck for 30 s, the process ends within the
        recorder's time and not after it; the next start finds the file it left open as one from before, not lost."""
        import subprocess
        import sys
        import textwrap
        import time as clock
        here = Path(__file__).resolve().parents[1]
        script = textwrap.dedent(f"""
            import asyncio, sys, time
            from types import SimpleNamespace
            sys.path.insert(0, {str(here)!r})
            from s2i_hub import hub as hub_module, store
            recorder = store.Recorder(store.Path(sys.argv[1]))
            recorder.threaded = True
            for n in range(20):
                recorder.submit("gw-1", {{"kind": 1, "seq": n}})
            assert recorder.drain(5)
            store.write_registry = lambda directory, listed: time.sleep(30)   # the last entering stuck
            hub_module.RECORDER_CLOSE_S = .3
            print("closed", asyncio.run(hub_module.Hub._close_recorder(SimpleNamespace(recorder=recorder))), flush=True)
        """)
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records"
            began = clock.monotonic()
            done = subprocess.run([sys.executable, "-X", "utf8", "-c", script, str(records)], capture_output=True,
                                  text=True, timeout=25)
            took = clock.monotonic() - began
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("closed False", done.stdout)
            self.assertLess(took, 10, "ended within its time, not after the stuck write")
            listed = store.read_registry(records)
            self.assertEqual(list(listed["files"].values()), [{}], "left entered as being written")
            moved = store.settle_left_open(records, set)   # the next start's tidy
            self.assertEqual(len(moved), 1)
            found = store.recordings_in(records)
            self.assertEqual(len(found["earlier"]), 1, found)
            self.assertFalse(found["own"])

    def test_a_list_not_read_just_now_is_not_taken_for_no_recordings(self):
        """Review P3C: with the list not read, what the recordings take was counted as nothing, and recording went on
        past a room made smaller."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10 ** 9)
            for n in range(30):
                hub.recorder.write("gw-1", {"kind": 1, "seq": n, "pad": "x" * 30})
            taken = self.own_bytes(hub)
            self.assertGreater(taken, 512)
            hub.settings.values["privacy"]["max_gb"] = 512 / 1024 ** 3
            hub.recorder.invalidate()
            real = store.recordings_in

            def unread(directory):
                found = real(directory)
                return {**found, "own": {}, "own_bytes": 0, "problem": "the list of this Hub's recordings cannot be read"}
            # the list unreadable for the recorder and for the Hub's tidy alike
            with mock.patch.object(store, "recordings_in", unread), mock.patch("s2i_hub.hub.recordings_in", unread):
                self.assertFalse(hub.recorder.write("gw-1", {"kind": 1, "seq": 99}))
            self.assertIsNotNone(hub.recorder.problem, "paused, and why said")
            self.assertEqual(self.own_bytes(hub), taken, "nothing added past the room")
            hub.recorder.close()

    def test_with_nothing_known_and_the_list_not_read_recording_pauses_and_says_why(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 4096)
            real = store.recordings_in
            with mock.patch.object(store, "recordings_in", lambda d: {**real(d), "problem": "cannot be read just now"}):
                self.assertFalse(hub.recorder.write("gw-1", {"kind": 1}))
            self.assertIn("cannot be read just now", hub.recorder.problem)
            hub.recorder.close()

    def test_with_no_room_at_all_recording_pauses_and_says_why(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder, 10)
            self.assertFalse(hub.recorder.write("gw-1", {"kind": 1, "seq": 1}))
            self.assertIn("limit", hub.recorder.problem)
            hub.recorder.close()


if __name__ == "__main__":
    unittest.main()
