"""The Hub's core after the review of 11/23: closing tells staff first and keeps to its time (B-041), and settings are
written before they are used (B-042)."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import hub as H
from s2i_hub.settings import Settings
from tests.test_notes_isolated import hub_in


class Closing(unittest.TestCase):
    def test_staff_are_told_first_and_a_stuck_model_does_not_hold_it_past_its_time(self):
        """Told last, after the lights and up to 80 s of the language model, the message was cut off by stop.ps1 at 30 s."""
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                hub.config.voice_models = Path(folder)
                told = []

                async def tell(title, message):
                    told.append((time.monotonic(), title))

                def stuck(url, model):
                    time.sleep(3)
                    return True
                with mock.patch.object(hub, "_tell_staff", tell), mock.patch("s2i_hub.voice.lmstudio.release", stuck), \
                        mock.patch.object(H, "CLOSE_RELEASE_S", .3):
                    began = time.monotonic()
                    done = await hub.close_down()
                    took = time.monotonic() - began
                return told, done, took, began
        told, done, took, began = asyncio.run(run())
        self.assertEqual(len(told), 1)
        self.assertTrue(told[0][1].startswith("S2I stopped watching"), told)
        self.assertLess(told[0][0] - began, .5, "staff are told before anything else is waited for")
        self.assertFalse(done["model_released"])
        self.assertLess(took, 3)


class SettingsWritten(unittest.TestCase):
    def test_a_change_that_cannot_be_written_changes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            settings.update({"system": {"on": True}})
            with mock.patch("s2i_hub.settings.os.replace", side_effect=OSError(28, "No space left on device")):
                with self.assertRaises(OSError):
                    settings.update({"system": {"on": False}})
            self.assertTrue(settings["system"]["on"], "in memory as on disk")
            self.assertTrue(json.loads((Path(folder) / "settings.json").read_text(encoding="utf-8"))["system"]["on"])

    def test_a_file_that_cannot_be_opened_falls_back_to_its_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            settings = Settings(path)
            settings.update({"room_name": "Room 7"})
            settings.update({"room_name": "Room 8"})            # the copy keeps Room 7
            real = Path.read_text

            def held(self, *args, **kwargs):
                if self == path:
                    raise PermissionError(13, "in use")
                return real(self, *args, **kwargs)
            with mock.patch.object(Path, "read_text", held):
                again = Settings(path)
            self.assertEqual(again["room_name"], "Room 7")


class OwnTasks(unittest.TestCase):
    def test_a_loop_that_fails_is_said_and_started_again_and_finished_ones_leave(self):
        """A Home Assistant link or stall watch that failed stayed stopped, unseen, and every finished task was kept."""
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                runs = []

                async def loop():
                    runs.append(time.monotonic())
                    if len(runs) == 1:
                        raise RuntimeError("lost the link")
                    await asyncio.sleep(60)

                async def once():
                    return 1
                with mock.patch.object(H, "TASK_AGAIN_S", .05), mock.patch("sys.stderr") as said:
                    hub._spawn(loop(), "the test loop", again=loop)
                    hub._spawn(once(), "a one-off")
                    await asyncio.sleep(.3)
                    printed = "".join(str(call.args[0]) for call in said.write.call_args_list if call.args)
                    left = len(hub.tasks)
                    for task in list(hub.tasks):
                        task.cancel()
                    await asyncio.sleep(0)
                return runs, printed, left
        runs, printed, left = asyncio.run(run())
        self.assertEqual(len(runs), 2, "started again after failing")
        self.assertIn("the test loop failed", printed)
        self.assertIn("lost the link", printed)
        self.assertEqual(left, 1, "only the loop running now is kept")

    def test_nothing_is_started_again_once_the_hub_is_closing(self):
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                runs = []

                async def loop():
                    runs.append(1)
                    raise RuntimeError("stopped")
                with mock.patch.object(H, "TASK_AGAIN_S", .05), mock.patch("sys.stderr"):
                    hub._spawn(loop(), "the test loop", again=loop)
                    await asyncio.sleep(0)
                    hub.closing = True
                    await asyncio.sleep(.2)
                return runs
        self.assertEqual(asyncio.run(run()), [1])


class HistoryDamaged(unittest.TestCase):
    def test_a_file_that_is_not_a_database_is_kept_aside_and_a_new_one_started(self):
        """A damaged hub.db kept the Hub from starting at all, so nobody was watching."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            path = Path(folder) / "hub.db"
            path.write_bytes(b"this is not an SQLite file" * 200)
            with mock.patch("sys.stderr"):
                timeline = hub._open_timeline(path)
            timeline.add("hub", "hub.started", {"pid": 1}, 1_000, persist=True)
            self.assertEqual(len(timeline.entries), 1)
            kept = [p for p in Path(folder).iterdir() if p.name.startswith("hub-unreadable-")]
            self.assertEqual(len(kept), 1, kept)
            self.assertTrue(kept[0].read_bytes().startswith(b"this is not"), "the old file is kept as it was")
            self.assertEqual(hub.history_lost["kept"], kept[0].name)
            timeline.db.close()

    def test_staff_hear_that_history_was_started_again(self):
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                (Path(folder) / "hub.db").write_bytes(b"x" * 4096)
                told = []

                async def tell(title, message):
                    told.append((title, message))
                with mock.patch.object(hub, "_tell_staff", tell), mock.patch("sys.stderr"):
                    hub.timeline = hub._open_timeline(Path(folder) / "hub.db")
                    hub.running = mock.Mock(before=None)
                    await hub._when_listening()
                kinds = [entry["kind"] for entry in hub.timeline.entries]
                hub.timeline.db.close()
                return told, kinds
        told, kinds = asyncio.run(run())
        self.assertIn("hub.history_lost", kinds)
        self.assertEqual(len(told), 1)
        self.assertIn("History", told[0][0])
        self.assertIn("hub-unreadable-", told[0][1])

    def test_a_database_that_is_busy_is_left_where_it_is(self):
        """Held by another program is not damaged: moving it aside would lose a good History."""
        import sqlite3
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            path = Path(folder) / "hub.db"
            busy = sqlite3.OperationalError("database is locked")
            with mock.patch.object(H, "Timeline", side_effect=busy):
                with self.assertRaises(sqlite3.OperationalError):
                    hub._open_timeline(path)
            self.assertIsNone(hub.history_lost)

    def test_one_row_that_cannot_be_read_does_not_stop_the_rest(self):
        import sqlite3
        from s2i_hub.store import Timeline
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "hub.db"
            timeline = Timeline(path)
            timeline.add("gw-1", "care.check", {"track": 1}, 1_000, persist=True)
            timeline.db.close()
            db = sqlite3.connect(path)
            db.execute("INSERT INTO timeline VALUES (2, 2000, 'gw-1', 'care.alert', '{\"track\": 1, ')")
            db.commit()
            db.close()
            again = Timeline(path)
            self.assertEqual([entry["kind"] for entry in again.entries], ["care.check", "care.alert"])
            self.assertEqual(again.entries[1]["detail"], {"unreadable": True})
            self.assertEqual(again.next_id, 3)
            again.db.close()


if __name__ == "__main__":
    unittest.main()
