"""The Hub's core after the review of 11/23: closing tells staff first and keeps to its time (B-041), and settings are
written before they are used (B-042)."""
import asyncio
import json
import os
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


class Review9(unittest.TestCase):
    """Review 9 of the Hub's core."""

    def test_a_step_that_raises_does_not_keep_the_hub_from_quitting(self):
        """B-041: the assistant's shutdown raising returned 500, and the Hub's own quit never ran."""
        from s2i_hub import api

        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                quits = []
                hub.on_quit = lambda: quits.append(1)

                async def broken():
                    raise OSError(5, "the pipe broke")
                hub.voice = mock.Mock(link=None, model_task=None, shut_down=broken)
                told = []

                async def tell(title, message):
                    told.append(title)
                app = api.create_app(hub)
                quit_hub = next(route.endpoint for route in app.routes if getattr(route, "path", "") == "/api/quit")
                with mock.patch.object(hub, "_tell_staff", tell):
                    done = await quit_hub()
                    again = await hub.close_once()   # the app ending after: the same one close
                return quits, done, again, told
        quits, done, again, told = asyncio.run(run())
        self.assertEqual(quits, [1])
        self.assertIn("model_released", done)
        self.assertIs(done, again)
        self.assertEqual(len(told), 1)

    def test_a_quieting_that_raises_skips_nothing_else(self):
        """Review 10: voice.stop raising skipped the assistant's shutdown and the lights."""
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                shut, closed = [], []

                def stop():
                    raise OSError(5, "the speaker is gone")

                async def shut_down():
                    shut.append(1)
                hub.voice = mock.Mock(link=object(), model_task=None, stop=stop, shut_down=shut_down)
                director = mock.Mock(online=True)
                director.close = lambda now: closed.append(now)
                director.closed = mock.Mock(side_effect=RuntimeError("no answer"))
                hub.directors["gw-1"] = director
                with mock.patch.object(hub, "_tell_staff", mock.AsyncMock()), mock.patch.object(H, "QUIT_LIGHT_WAIT_S", .1),                         mock.patch("sys.stderr"):
                    done = await hub.close_once()
                return shut, closed, done
        shut, closed, done = asyncio.run(run())
        self.assertEqual((len(shut), len(closed)), (1, 1))
        self.assertEqual(done["lights_not_answering"], ["gw-1"])

    def test_a_save_that_fails_keeps_the_good_copy(self):
        """B-042: a damaged settings.json was copied over a good settings.json.bak by a save that then failed."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            backup = Path(folder) / "settings.json.bak"
            path.write_text('{"room_name": "Cut sh', encoding="utf-8")
            backup.write_text(json.dumps({"room_name": "Last known good room"}), encoding="utf-8")
            settings = Settings(path)
            self.assertEqual(settings["room_name"], "Last known good room")
            real = os.replace

            def last_fails(source, target):
                if Path(target) == path:
                    raise OSError(28, "No space left on device")
                return real(source, target)
            with mock.patch("s2i_hub.settings.os.replace", last_fails):
                with self.assertRaises(OSError):
                    settings.update({"room_name": "New"})
            self.assertEqual(settings["room_name"], "Last known good room")
            self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))["room_name"], "Last known good room")
            self.assertEqual(Settings(path)["room_name"], "Last known good room", "and after a restart")

    def test_a_loop_cancelled_by_anything_but_closing_starts_again(self):
        """B-043: a cancelled loop stayed stopped for good."""
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                runs = []

                async def loop():
                    runs.append(1)
                    await asyncio.sleep(60)
                with mock.patch.object(H, "TASK_AGAIN_S", .05), mock.patch("sys.stderr"):
                    task = hub._spawn(loop(), "the test loop", again=loop)
                    await asyncio.sleep(0)
                    task.cancel()
                    await asyncio.sleep(.2)
                    ran = len(runs)
                    hub.stopping = True
                    for each in list(hub.tasks):
                        each.cancel()
                    await asyncio.sleep(.2)
                return ran, len(runs)
        ran, after_stop = asyncio.run(run())
        self.assertEqual(ran, 2)
        self.assertEqual(after_stop, 2, "not once the Hub is stopping")

    def test_a_bad_row_is_marked_on_every_read_and_the_good_ones_still_come(self):
        """B-044: History and the incident list raised on a row cut short."""
        import sqlite3
        from s2i_hub.store import Timeline
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "hub.db"
            timeline = Timeline(path)
            timeline.add("gw", "care.alert", {"track": 1}, 1_000, persist=True)
            timeline.add("gw", "care.alert", {"track": 2}, 2_000, persist=True)
            timeline.db.close()
            db = sqlite3.connect(path)
            db.execute("UPDATE timeline SET detail = '{\"track\": ' WHERE id = 1")
            db.commit()
            db.close()
            again = Timeline(path)
            again.stored.add("gw")
            listed = again.history("gw", ["care.alert"])
            self.assertEqual([e["detail"] for e in listed], [{"track": 2}, {"unreadable": True}])
            self.assertEqual([e["detail"] for e in again.list("gw")], [{"unreadable": True}, {"track": 2}])
            again.db.close()

    def test_a_database_kept_aside_twice_in_a_second_keeps_both(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "hub.db"
            names = []
            for _ in range(2):
                path.write_bytes(b"x" * 4096)
                names.append(H.set_aside(path).name)
            self.assertEqual(len(set(names)), 2)

    def real_wal(self, folder):
        """A database in WAL mode with rows committed but not yet checkpointed, copied while open: its -wal holds them."""
        import shutil
        import sqlite3
        live = Path(folder) / "live"
        live.mkdir()
        db = sqlite3.connect(live / "hub.db")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute("CREATE TABLE timeline (id INTEGER PRIMARY KEY, t_ms INTEGER, gateway TEXT, kind TEXT, detail TEXT)")
        for n in range(40):
            db.execute("INSERT INTO timeline VALUES (?, ?, 'gw', 'care.alert', '{}')", (n, n))
        db.commit()
        target = Path(folder) / "data"
        target.mkdir()
        for name in ("hub.db", "hub.db-wal"):
            shutil.copy2(live / name, target / name)
        db.close()
        wal = (target / "hub.db-wal").read_bytes()
        self.assertGreater(len(wal), 4096)
        return target / "hub.db", wal

    def test_a_database_that_is_not_one_is_kept_with_its_wal_unopened(self):
        """Review 10: opening the damaged database let SQLite drop a real -wal before it was kept."""
        with tempfile.TemporaryDirectory() as folder:
            path, wal = self.real_wal(folder)
            path.write_bytes(b"not a database" * 300)
            hub = hub_in(folder)
            with mock.patch("sys.stderr"):
                timeline = hub._open_timeline(path)
            kept = Path(folder) / "data" / (hub.history_lost["kept"] + "-wal")
            self.assertEqual(kept.read_bytes(), wal, "the -wal kept as it was")
            timeline.db.close()

    def test_a_wal_that_opening_takes_away_is_kept_from_its_copy(self):
        """A database whose header is good but whose pages are not: SQLite may deal with the -wal before saying so."""
        import sqlite3
        with tempfile.TemporaryDirectory() as folder:
            path, wal = self.real_wal(folder)
            real = H.Timeline
            calls = []

            def opens_badly(where):
                calls.append(1)
                if len(calls) == 1:
                    Path(str(where) + "-wal").unlink()   # as SQLite might, before it finds the damage
                    error = sqlite3.DatabaseError("database disk image is malformed")
                    error.sqlite_errorname = "SQLITE_CORRUPT"
                    raise error
                return real(where)
            hub = hub_in(folder)
            with mock.patch.object(H, "Timeline", opens_badly), mock.patch("sys.stderr"):
                timeline = hub._open_timeline(path)
            data = Path(folder) / "data"
            self.assertEqual((data / (hub.history_lost["kept"] + "-wal")).read_bytes(), wal)
            self.assertEqual([p.name for p in data.iterdir() if H.BEFORE_OPEN in p.name], [], "no copy left behind")
            timeline.db.close()

    def test_a_wal_that_opening_cut_short_is_kept_as_it_was_before(self):
        """Review 11: opening left a 0-byte -wal, and only that was kept."""
        import sqlite3
        with tempfile.TemporaryDirectory() as folder:
            path, wal = self.real_wal(folder)
            real = H.Timeline
            calls = []

            def opens_badly(where):
                calls.append(1)
                if len(calls) == 1:
                    Path(str(where) + "-wal").write_bytes(b"")   # cut short by opening, still there
                    error = sqlite3.DatabaseError("database disk image is malformed")
                    error.sqlite_errorname = "SQLITE_CORRUPT"
                    raise error
                return real(where)
            hub = hub_in(folder)
            with mock.patch.object(H, "Timeline", opens_badly), mock.patch("sys.stderr"):
                timeline = hub._open_timeline(path)
            kept = Path(folder) / "data" / (hub.history_lost["kept"] + "-wal")
            self.assertEqual(kept.read_bytes(), b"", "as opening left it")
            self.assertEqual(Path(str(kept) + H.BEFORE_OPEN).read_bytes(), wal, "and as it was before")
            timeline.db.close()

    def test_a_database_that_opens_leaves_no_copies(self):
        with tempfile.TemporaryDirectory() as folder:
            path, _ = self.real_wal(folder)
            hub = hub_in(folder)
            timeline = hub._open_timeline(path)
            self.assertIsNone(hub.history_lost)
            self.assertEqual([p.name for p in path.parent.iterdir() if H.BEFORE_OPEN in p.name], [])
            self.assertEqual(len(timeline.entries), 40, "the rows in the -wal are there")
            timeline.db.close()

    def test_a_part_that_cannot_be_moved_puts_the_rest_back(self):
        """A -wal left behind would be read into the new database."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "hub.db"
            path.write_bytes(b"x" * 4096)
            (Path(folder) / "hub.db-wal").write_bytes(b"w" * 100)
            real = os.replace

            def wal_held(source, target):
                if str(source).endswith("-wal"):
                    raise PermissionError(13, "in use")
                return real(source, target)
            with mock.patch("s2i_hub.hub.os.replace", wal_held), self.assertRaises(OSError):
                H.set_aside(path)
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ["hub.db", "hub.db-wal"])
            hub = hub_in(folder)

            def held(source, target):   # SQLite itself deletes a -wal it cannot read: here the database is held
                if str(source).endswith("hub.db"):
                    raise PermissionError(13, "in use")
                return real(source, target)
            with mock.patch("s2i_hub.hub.os.replace", held), self.assertRaises(OSError):
                hub._open_timeline(path)
            self.assertIsNone(hub.history_lost, "nothing claimed")


class PlainLight(unittest.TestCase):
    def test_a_steady_colour_goes_in_the_old_format(self):
        """B-092: the light node from before effects takes only the 7-byte command."""
        from types import SimpleNamespace
        from s2i_hub import protocol
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            sent = []
            hub.sources["gw-1"] = SimpleNamespace(send=lambda kind, payload: sent.append((kind, payload)) or True)
            command = {"effect": "blink", "mask": 15, "brightness": 100, "color": (255, 0, 0), "color2": (0, 0, 0),
                       "speed": 200, "param": 0}
            with mock.patch.object(hub, "node_ok", lambda *args: True):
                hub._send_light("gw-1", {**command, "plain": True})
                hub._send_light("gw-1", command)
            self.assertEqual([len(payload) for _, payload in sent], [protocol.LIGHT_COMMAND_PAYLOAD.size, protocol.LIGHT_EFFECT_PAYLOAD.size])


class KeptToTheLimit(unittest.TestCase):
    def test_the_days_totals_go_with_the_privacy_limit(self):
        """B-145: the day files, with each day's bathroom visits, were kept for good."""
        from s2i_hub.insights import Insights
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            for day in ("2026-01-01", "2026-11-01", "2026-11-20"):
                (Path(folder) / f"{day}.json").write_text("{}", encoding="utf-8")
            insights.waiting["2026-01-02"] = {}
            (Path(folder) / "2026-01-02.json").write_text("{}", encoding="utf-8")
            self.assertEqual(insights.prune("2026-11-10"), ["2026-01-01", "2026-01-02", "2026-11-01"])
            self.assertEqual(insights.days(), ["2026-11-20"])
            self.assertEqual(insights.waiting, {}, "one past the limit is not written back")

    def test_the_last_day_seen_is_no_shield_against_the_limit(self):
        """Review 11: a Hub that saw nothing after 1 November kept that day for good."""
        from s2i_hub.insights import Insights
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            from datetime import datetime
            insights.event("routine.bathroom_visit", int(datetime(2026, 11, 1, 3).timestamp() * 1000))
            insights.flush()
            self.assertEqual(insights.days(), ["2026-11-01"])
            self.assertEqual(insights.prune("2026-11-20"), ["2026-11-01"])
            insights.flush()
            self.assertEqual(insights.days(), [], "and not written back")

    def recordings(self, hub, sizes):
        """Recording files of these sizes, oldest first, a minute apart."""
        import os
        import time
        hub.recorder.directory.mkdir(parents=True, exist_ok=True)
        paths = []
        for n, size in enumerate(sizes):
            path = hub.recorder.directory / f"gw-1-2026112{n}T000000Z.jsonl"
            path.write_bytes(b"x" * size)
            when = time.time() - 3600 + n * 60
            os.utime(path, (when, when))
            paths.append(path)
        from s2i_hub import store
        store.write_registry(hub.recorder.directory, [path.name for path in paths])   # made by this Hub
        return paths

    def test_the_oldest_recordings_go_while_they_take_more_than_their_room(self):
        """Review C1-20, B-111: 90 days of recordings were about 100 GB, with nothing to keep them from a small disk."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            hub.settings.values["privacy"].update(keep_days=90, max_gb=2500 / 1024 ** 3)
            paths = self.recordings(hub, [1000, 1000, 1000])
            self.assertEqual(hub.tidy_records(), [paths[0].name])
            self.assertEqual([path.exists() for path in paths], [False, True, True])

    def test_their_room_is_kept_with_no_limit_on_days_and_the_one_being_written_stays(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            hub.settings.values["privacy"].update(keep_days=0, max_gb=2500 / 1024 ** 3)
            paths = self.recordings(hub, [1000, 1000, 1000])

            class Open:
                name = str(paths[0])
            hub.recorder.files["gw-1"] = Open()   # the oldest is still being written
            try:
                self.assertEqual(hub.tidy_records(), [paths[1].name])
            finally:
                hub.recorder.files.pop("gw-1")
            self.assertEqual([path.exists() for path in paths], [True, False, True])

    def test_by_default_their_room_is_a_share_of_the_disk_up_to_100_gb(self):
        from s2i_hub import hub as hub_module
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            self.assertEqual(hub.settings.values["privacy"]["max_gb"], 0)
            with mock.patch.object(hub_module.shutil, "disk_usage", return_value=mock.Mock(total=256 * 1024 ** 3)):
                self.assertEqual(hub.recordings_room(), int(256 * 1024 ** 3 * hub_module.RECORDINGS_SHARE))
            with mock.patch.object(hub_module.shutil, "disk_usage", return_value=mock.Mock(total=4000 * 1024 ** 3)):
                self.assertEqual(hub.recordings_room(), 100 * 1024 ** 3)

    def test_the_hub_prunes_them_with_history(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            hub.settings.values["privacy"]["keep_days"] = 30
            with mock.patch.object(hub.insights, "prune") as pruned:
                hub.tidy_records()
            self.assertEqual(len(pruned.call_args.args[0]), 10)

    def test_a_gateway_gone_quiet_has_its_file_closed_so_the_limit_reaches_it(self):
        """B-149: the last file of a gateway that stopped stayed open, and tidying passed it over."""
        from s2i_hub.store import Recorder
        with tempfile.TemporaryDirectory() as folder:
            recorder = Recorder(Path(folder), free_floor=0)
            recorder.write("gw-1", {"kind": 1})
            recorder.write("gw-2", {"kind": 1})
            recorder.last_write["gw-1"] -= 700
            recorder.close_idle(600)
            self.assertEqual(sorted(recorder.files), ["gw-2"])
            recorder.write("gw-1", {"kind": 1})   # it sends again: a new file
            self.assertEqual(sorted(recorder.files), ["gw-1", "gw-2"])
            recorder.close()


if __name__ == "__main__":
    unittest.main()
