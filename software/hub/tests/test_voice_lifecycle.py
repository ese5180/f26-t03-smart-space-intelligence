"""The assistant is started and stopped one at a time, follows the room that is there, and closing ends it for good
(backend review, 11/21)."""
import asyncio
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

from s2i_hub.hub import Config, Hub
from s2i_hub.voice import lmstudio
from s2i_hub.voice.service import VoiceService


class FakeService:
    """Starts at once and takes a second to let go of the speaker's port, as the real one can."""
    made = []

    def __init__(self, hub, models, python):
        self.link = None
        self.alive = False
        FakeService.made.append(self)

    async def start(self):
        await asyncio.sleep(.01)
        self.alive = True

    async def shut_down(self):
        await asyncio.sleep(.3)
        self.alive = False


class OneAssistantAtATime(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.folder.name), voice_models=Path(self.folder.name) / "models"))
        FakeService.made = []
        patcher = mock.patch("s2i_hub.voice.service.VoiceService", FakeService)
        patcher.start()
        self.addCleanup(patcher.stop)
        await self.hub._restart_voice(self.hub.voice_wanted)

    async def asyncTearDown(self):
        await asyncio.gather(*self.hub.tasks, return_exceptions=True)
        self.folder.cleanup()

    def alive(self):
        return [service for service in FakeService.made if service.alive]

    async def test_two_quick_changes_leave_one_assistant_and_it_is_the_hubs(self):
        """The first new one kept the speaker's port while the Hub talked to the second, which made no sound."""
        self.hub.update_settings({"voice": {"speaker": "vivian"}})
        await asyncio.sleep(.1)
        self.hub.update_settings({"voice": {"style": "calm"}})
        await asyncio.gather(*self.hub.tasks)
        self.assertEqual(self.alive(), [self.hub.voice])
        self.assertEqual(len(FakeService.made), 2, "the first change's start was skipped for the later one")

    async def test_off_and_on_again_waits_for_the_old_one_to_let_go(self):
        old = self.hub.voice
        self.hub.update_settings({"voice": {"enabled": False}})
        await asyncio.sleep(.05)
        self.hub.update_settings({"voice": {"enabled": True}})
        await asyncio.sleep(.05)
        self.assertEqual(len(FakeService.made), 1, "nothing new while the old one still holds the port")
        await asyncio.gather(*self.hub.tasks)
        self.assertFalse(old.alive)
        self.assertEqual(self.alive(), [self.hub.voice])

    async def test_closing_during_a_restart_starts_nothing_and_says_whether_the_model_went(self):
        """A restart under way started a new assistant after closing, which loaded the model again."""
        self.hub.update_settings({"voice": {"speaker": "dylan"}})
        await asyncio.sleep(.05)
        with mock.patch("s2i_hub.voice.lmstudio.release", return_value=False):
            done = await self.hub.close_down()
        await asyncio.gather(*self.hub.tasks)
        self.assertIsNone(self.hub.voice)
        self.assertEqual(self.alive(), [])
        self.assertFalse(done["model_released"], "nothing was loaded, so nothing is said to be unloaded")


    def holding(self):
        """LM Studio's backend has the settings' model on its account, as a loading by this Hub puts it (review of
        P3AX: the Hub lets go of only what it loaded)."""
        from s2i_hub.voice.llamaserver import LmStudio
        if isinstance(self.hub.llm, LmStudio):
            voice = self.hub.settings["voice"]
            self.hub.llm._hold(voice["llm_url"], self.hub.llm.own_name(voice["llm_model"]), True)

    async def loading(self, seconds):
        """A loading of the model under way, holding the Hub's one lock for it as the assistant's loader does."""
        self.holding()

        async def load():
            async with self.hub.llm_lock():
                await asyncio.sleep(seconds)
        task = asyncio.create_task(load())
        await asyncio.sleep(0)   # it has the lock
        self.assertTrue(self.hub.llm_lock().locked())
        return task

    async def test_closing_lets_the_model_go_only_once_it_has_loaded(self):
        """Third review, 11/21: let go while still loading, it finished loading after and stayed with no Hub running.
        Review of P3AV: by the Hub's one lock, which the loading holds (the assistant's shut-down takes 0.3 s here)."""
        loading = await self.loading(.8)
        seen = []
        with mock.patch("s2i_hub.voice.lmstudio.release", side_effect=lambda url, model: seen.append(loading.done()) or True):
            done = await self.hub.close_down()
        self.assertEqual(seen, [True])
        self.assertTrue(done["model_released"])
        self.assertIs(done.get("model_unsure"), False)

    async def test_closing_past_a_loading_stuck_ends_in_time_and_says_it_is_unsure(self):
        """Review of P3AV: closing never waits past its time on the loading; it lets go anyway, by the backend's own
        lock, and says it is unsure, so stop.ps1 looks again once the Hub is gone."""
        loading = await self.loading(5)
        seen = []
        began = time.monotonic()
        with mock.patch("s2i_hub.hub.QUIT_MODEL_WAIT_S", .2), \
                mock.patch("s2i_hub.voice.lmstudio.release", side_effect=lambda url, model: seen.append(loading.done()) or False):
            done = await self.hub.close_down()
        self.assertLess(time.monotonic() - began, 3)
        self.assertEqual(seen, [False], "let go anyway, the loading still under way")
        self.assertIs(done.get("model_unsure"), True)
        loading.cancel()

    async def test_closing_with_an_unload_that_failed_is_unsure_and_says_what_was_left(self):
        """Review of P3AW: with the lock taken, an unload that failed without raising read as nothing to do, and stop.ps1
        did not look again. Unsure, it says the very address and model this Hub used."""
        self.hub.settings["voice"]["llm_url"] = "http://127.0.0.1:1234/v1"
        self.holding()
        with mock.patch("s2i_hub.voice.lmstudio.release", return_value=None):
            done = await self.hub.close_down()
        self.assertFalse(done["model_released"])
        self.assertIs(done.get("model_unsure"), True)
        self.assertEqual(done.get("models_left"), [{"url": "http://127.0.0.1:1234/v1",
                                                    "model": self.hub.llm.own_name(self.hub.settings["voice"]["llm_model"])}])

    async def test_closing_with_the_installs_own_server_leaves_nothing_for_stop_ps1(self):
        """Its llama-server goes with the Hub's job: nothing is left for stop.ps1 to unload by name, even past a
        loading stuck (review of P3AW)."""
        backend = mock.Mock(outlives_hub=False)
        backend.release.return_value = False
        self.hub.llm = backend
        loading = await self.loading(5)
        with mock.patch("s2i_hub.hub.QUIT_MODEL_WAIT_S", .2):
            done = await self.hub.close_down()
        backend.release.assert_called_once()
        self.assertIs(done.get("model_unsure"), False)
        self.assertNotIn("models_left", done)
        loading.cancel()

    async def test_closing_lets_go_of_only_what_this_hub_loaded(self):
        """Review of P3AX: closing let go of the settings' model in LM Studio, loaded by this Hub or not (another
        program's, or the Hub in rules-only mode that never loaded it)."""
        released = []
        with mock.patch("s2i_hub.voice.lmstudio.release", side_effect=lambda url, model: released.append(model) or True):
            done = await self.hub.close_down()
        self.assertEqual(released, [])
        self.assertFalse(done["model_released"])

    async def test_switching_s2i_off_lets_the_model_go_only_once_the_loading_has_ended(self):
        """Review of P3AV: S2I's own switch let the model go beside a loading under way, which could load it again."""
        await self.hub._stop_voice()
        self.hub.settings["system"]["on"] = False
        loading = await self.loading(.5)   # with the model on the backend's account
        seen = []
        with mock.patch("s2i_hub.voice.lmstudio.release", side_effect=lambda url, model: seen.append(loading.done()) or True):
            await self.hub._switched(False)
        self.assertEqual(seen, [True])

    async def test_switching_s2i_off_past_a_loading_stuck_leaves_it_to_that_loading(self):
        """Past the wait it does not let go beside the loading: that loading lets go itself as it ends (its assistant
        shut down, none after it)."""
        await self.hub._stop_voice()
        self.hub.settings["system"]["on"] = False
        loading = await self.loading(5)
        seen = []
        with mock.patch("s2i_hub.hub.QUIT_MODEL_WAIT_S", .2), \
                mock.patch("s2i_hub.voice.lmstudio.release", side_effect=lambda url, model: seen.append(loading.done()) or True):
            await self.hub._switched(False)
        self.assertEqual(seen, [])
        self.assertTrue(self.hub.llm_lock().locked(), "the loading still holds it")
        loading.cancel()


class LmStudioListAndAddress(unittest.TestCase):
    """Review of P3AX: an unread list was taken for "not loaded", and lms, which knows only this computer's own LM
    Studio, unloaded there whatever address the Hub had looked at."""
    URL = "http://127.0.0.1:1234/v1"

    def answer(self, body=None, error=None, ok=True):
        reply = mock.Mock(is_success=ok)
        if error is not None:
            reply.json.side_effect = error
        else:
            reply.json.return_value = body
        return mock.patch.object(lmstudio.httpx, "get", return_value=reply)

    def test_loaded_is_said_only_from_a_list_read(self):
        with mock.patch.object(lmstudio.httpx, "get", side_effect=lmstudio.httpx.ConnectError("down")):
            self.assertIsNone(lmstudio.loaded(self.URL, "m"), "no answer")
        with self.answer(error=ValueError("not JSON")):
            self.assertIsNone(lmstudio.loaded(self.URL, "m"), "not JSON")
        with self.answer({}):
            self.assertIsNone(lmstudio.loaded(self.URL, "m"), "no list")
        with self.answer({"data": "x"}):
            self.assertIsNone(lmstudio.loaded(self.URL, "m"), "not a list")
        with self.answer(["data"]):
            self.assertIsNone(lmstudio.loaded(self.URL, "m"), "not an object")
        with self.answer({"data": []}):
            self.assertIs(lmstudio.loaded(self.URL, "m"), False)
        with self.answer({"data": [{"id": "m", "state": "not-loaded"}]}):
            self.assertIs(lmstudio.loaded(self.URL, "m"), False)
        with self.answer({"data": [{"id": "m", "state": "loaded"}]}):
            self.assertIs(lmstudio.loaded(self.URL, "m"), True)
        # review of P3AY: an error page with a list, and the model listed with no state, say nothing of it
        with self.answer({"data": []}, ok=False):
            self.assertIsNone(lmstudio.loaded(self.URL, "m"), "an error page")
        with self.answer({"data": [{"id": "m"}]}):
            self.assertIsNone(lmstudio.loaded(self.URL, "m"), "no state")
        with self.answer({"data": [{"id": "m", "state": "loading"}]}):
            self.assertIsNone(lmstudio.loaded(self.URL, "m"), "a state it cannot tell by")
        with self.answer({"data": [{"id": "other"}]}):
            self.assertIs(lmstudio.loaded(self.URL, "m"), False, "another model's entry says this one is not there")

    def test_a_release_is_said_done_only_once_a_list_read_shows_it(self):
        with mock.patch.object(lmstudio, "LMS", mock.Mock(exists=lambda: True)), \
                mock.patch.object(lmstudio, "_lms") as lms:
            with mock.patch.object(lmstudio, "loaded", return_value=None):
                self.assertIsNone(lmstudio.release(self.URL, "m"), "the list not read: not unloaded, not known")
            lms.assert_not_called()
            with mock.patch.object(lmstudio, "loaded", side_effect=[True, None]):
                self.assertIsNone(lmstudio.release(self.URL, "m"), "unloaded, but the list after not read")
            with mock.patch.object(lmstudio, "loaded", side_effect=[True, False]):
                self.assertIs(lmstudio.release(self.URL, "m"), True)

    def test_a_load_process_not_made_is_told_apart_from_a_load_not_known(self):
        """Reviews of P3BA, P3BB: only Windows making no lms load process says nothing was loaded; an error met while
        waiting for one made, or its time running out, leaves what became of the load not known."""
        made = mock.Mock()
        waits_failing = mock.Mock(**{"communicate.side_effect": OSError(6, "The handle is invalid")})
        waits_too_long = mock.Mock(**{"communicate.side_effect": [lmstudio.subprocess.TimeoutExpired("lms", 120), ("", "")]})
        # OSError(0, text, None, winerror) is what Windows' CreateProcess and handle calls raise
        cases = ((OSError(0, "Access is denied", None, 5), ["before", "not started"]),
                 (OSError(0, "The system cannot find the file specified", None, 2), ["before", "not started"]),
                 (OSError(0, "The handle is invalid", None, 6), ["before"]),   # Popen past CreateProcess: not known
                 (OSError("no winerror"), ["before"]),
                 (waits_failing, ["before"]),
                 (waits_too_long, ["before"]))
        with mock.patch.object(lmstudio, "LMS", mock.Mock(exists=lambda: True)), \
                mock.patch.object(lmstudio, "loaded", return_value=False), \
                mock.patch.object(lmstudio, "_lms", return_value=made):   # lms server start
            for start, said in cases:
                calls = []
                started = mock.patch.object(lmstudio.subprocess, "Popen",
                                            side_effect=start if isinstance(start, Exception) else None,
                                            return_value=None if isinstance(start, Exception) else start)
                with started:
                    problem = lmstudio.ensure(self.URL, "m", identifier="s2i-hub-1-r-m",
                                              before_load=lambda: calls.append("before"),
                                              not_started=lambda: calls.append("not started"))
                self.assertIsNotNone(problem)
                self.assertEqual(calls, said, start)
        waits_too_long.kill.assert_called_once()   # a load past its time is stopped, as subprocess.run did

    def test_a_load_is_said_finished_only_once_waited_out_and_its_stopping_never_escapes(self):
        """Review of P3BC: kill() raising left the load function, and ended the voice's model task; and the second
        wait running out too, or failing, is let be. finished() comes only once lms load was waited out."""
        ended = mock.Mock(**{"communicate.return_value": ("", "")})
        kill_fails = mock.Mock(**{"communicate.side_effect": [lmstudio.subprocess.TimeoutExpired("lms", 120), ("", "")],
                                  "kill.side_effect": OSError(5, "Access is denied")})
        both_time_out = mock.Mock(**{"communicate.side_effect": lmstudio.subprocess.TimeoutExpired("lms", 5)})
        wait_fails_twice = mock.Mock(**{"communicate.side_effect": OSError(6, "The handle is invalid")})
        cases = ((ended, ["before", "finished"]), (kill_fails, ["before"]), (both_time_out, ["before"]),
                 (wait_fails_twice, ["before"]))
        with mock.patch.object(lmstudio, "LMS", mock.Mock(exists=lambda: True)), \
                mock.patch.object(lmstudio, "loaded", return_value=False), \
                mock.patch.object(lmstudio, "_lms", return_value=mock.Mock()):
            for process, said in cases:
                calls = []
                with mock.patch.object(lmstudio.subprocess, "Popen", return_value=process):
                    problem = lmstudio.ensure(self.URL, "m", identifier="s2i-hub-1-r-m",
                                              before_load=lambda: calls.append("before"),
                                              not_started=lambda: calls.append("not started"),
                                              finished=lambda: calls.append("finished"))
                self.assertIsInstance(problem, str)
                self.assertEqual(calls, said, process)
        kill_fails.kill.assert_called_once()
        wait_fails_twice.kill.assert_called_once()   # a wait that failed is stopped too

    def test_this_computers_own_lm_studio_is_127_0_0_1_or_localhost_at_1234(self):
        self.assertTrue(lmstudio.this_computers("http://127.0.0.1:1234/v1"))
        self.assertTrue(lmstudio.this_computers("http://localhost:1234"))
        for other in ("http://127.0.0.1:1235/v1", "http://127.0.0.1/v1", "http://192.168.1.5:1234/v1"):
            self.assertFalse(lmstudio.this_computers(other), other)

    def test_lms_is_used_only_for_this_computers_own_lm_studio(self):
        with mock.patch.object(lmstudio, "LMS", mock.Mock(exists=lambda: True)), \
                mock.patch.object(lmstudio, "_lms") as lms:
            with mock.patch.object(lmstudio, "loaded", return_value=True):
                self.assertIsNone(lmstudio.release("http://127.0.0.1:1235/v1", "m"), "loaded there: not unloaded here")
            with mock.patch.object(lmstudio, "loaded", return_value=False):
                problem = lmstudio.ensure("http://127.0.0.1:1235/v1", "m")
                self.assertIn("127.0.0.1:1234", problem)
            with mock.patch.object(lmstudio, "loaded", return_value=True):
                self.assertIsNone(lmstudio.ensure("http://127.0.0.1:1235/v1", "m"), "loaded there already: used as it is")
            lms.assert_not_called()


class LmStudioAccount(unittest.TestCase):
    """Reviews of P3AX and P3AY: the Hub let go of, and stop.ps1 unloaded, models by the model's name, whatever this Hub
    had loaded. What it loads now has a name of its own (s2i-hub-<pid>-<model>), and only such names are let go."""
    URL = "http://127.0.0.1:1234/v1"

    def setUp(self):
        from s2i_hub.voice.llamaserver import LmStudio
        self.folder = tempfile.TemporaryDirectory()
        self.record = Path(self.folder.name) / "llm-loaded-1.json"
        self.backend = LmStudio(record=self.record)
        self.own = self.backend.own_name
        self.loaded = set()      # names loaded in the stand-in LM Studio
        self.unknown = set()     # names whose state cannot be read
        self.offline = set()     # addresses where nothing can be read
        self.released, self.loads = [], []

        def ensure(url, model, identifier=None, before_load=None, not_started=None, finished=None):
            if before_load is not None:
                before_load()
            self.loads.append(identifier or model)
            self.loaded.add(identifier or model)
            if finished is not None:
                finished()

        def release(url, name):
            self.released.append(name)
            if name in self.loaded:
                self.loaded.discard(name)
                return True
            return False
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(lmstudio, "ensure", ensure).start()
        mock.patch.object(lmstudio, "release", release).start()
        mock.patch.object(lmstudio, "loaded", lambda url, name: None if name in self.unknown or url in self.offline
                          else name in self.loaded).start()

    def tearDown(self):
        self.folder.cleanup()

    def written(self):
        import json
        return json.loads(self.record.read_text(encoding="utf-8")) if self.record.exists() else None

    def test_what_it_loads_has_a_name_of_its_own_written_down_and_let_go_of(self):
        import os
        self.backend.ensure(self.URL, "a")
        self.assertEqual(self.loads, [self.own("a")])
        self.assertTrue(self.own("a").startswith(f"s2i-hub-{os.getpid()}-{self.backend.run}-"))
        self.assertEqual(self.backend.name_for(self.URL, "a"), self.own("a"), "its requests go to that name")
        self.assertEqual(self.written(), {"pid": os.getpid(), "started": self.backend.started, "run": self.backend.run,
                                          "models": [{"url": self.URL, "model": self.own("a"), "pending_since": None}]})
        self.assertIs(self.backend.release_held(), True)
        self.assertEqual(self.released, [self.own("a")])
        self.assertIsNone(self.written(), "nothing held, no record")

    def test_a_model_changed_lets_the_one_before_go_first(self):
        self.backend.ensure(self.URL, "a")
        self.backend.ensure(self.URL, "b")
        self.assertEqual(self.released, [self.own("a")])
        self.assertEqual(self.backend.held(), [(self.URL, self.own("b"))])
        self.assertEqual([m["model"] for m in self.written()["models"]], [self.own("b")])

    def test_a_model_changed_is_not_loaded_beside_one_not_known_gone(self):
        """Review of P3AY: the next one was loaded whatever became of the one before, and both could stay loaded."""
        self.backend.ensure(self.URL, "a")
        with mock.patch.object(lmstudio, "release", return_value=None):
            problem = self.backend.ensure(self.URL, "b")
        self.assertIn("could not be known to be let go", problem)
        self.assertEqual(self.loads, [self.own("a")], "b not loaded")
        self.assertEqual(self.backend.held(), [(self.URL, self.own("a"))])

    def test_only_what_it_loaded_is_let_go(self):
        self.loaded.update({"a", "theirs"})   # loaded by someone else, under their own names
        self.assertIs(self.backend.release_held(), False)
        self.assertIs(self.backend.release(self.URL, "a"), False)
        self.assertEqual(self.released, [])
        self.assertEqual(self.loaded, {"a", "theirs"})

    def test_a_model_not_known_let_go_stays_on_the_record(self):
        self.backend.ensure(self.URL, "a")
        with mock.patch.object(lmstudio, "release", return_value=None):
            self.assertIsNone(self.backend.release_held())
        self.assertEqual(self.backend.held(), [(self.URL, self.own("a"))])
        self.assertEqual([m["model"] for m in self.written()["models"]], [self.own("a")])

    def test_a_model_loaded_by_someone_else_is_used_and_never_let_go(self):
        """Loaded already under the model's own name (LM Studio's window, another program): the Hub's requests go to it,
        and neither it nor stop.ps1 unloads it."""
        self.loaded.add("a")
        self.assertIsNone(self.backend.ensure(self.URL, "a"))
        self.assertEqual(self.loads, [], "not loaded again")
        self.assertEqual(self.backend.name_for(self.URL, "a"), "a")
        self.assertEqual(self.backend.held(), [])
        self.assertIsNone(self.written())
        self.assertIs(self.backend.release_held(), False)
        self.assertIn("a", self.loaded)

    def test_a_first_look_that_could_not_be_read_never_makes_someone_elses_model_its_own(self):
        """Review of P3AY: the first look unread, the loading's own look found the model already loaded and loaded
        nothing, and the Hub took it for its own. Now it loads its own copy under its own name, and lets go of only that."""
        self.loaded.add("a")
        self.unknown.add("a")
        self.backend.ensure(self.URL, "a")
        self.assertEqual(self.loads, [self.own("a")])
        self.assertEqual(self.backend.held(), [(self.URL, self.own("a"))])
        self.backend.release_held()
        self.assertIn("a", self.loaded, "someone else's model is still loaded")
        self.assertNotIn("a", self.released)

    def test_a_hub_stopped_before_it_loaded_has_only_its_own_name_written_down(self):
        """Its name is on the record from just before the loading: stopped there, stop.ps1 can find only that name, which
        nothing else is loaded under (review of P3AY)."""
        seen = []

        def ensure(url, model, identifier=None, before_load=None, not_started=None, finished=None):
            before_load()
            seen.append(self.written())   # as lms load runs
        with mock.patch.object(lmstudio, "ensure", ensure):
            self.backend.ensure(self.URL, "a")
        self.assertEqual([m["model"] for m in seen[0]["models"]], [self.own("a")])
        self.assertIsNotNone(seen[0]["models"][0]["pending_since"], "under way: it may still come if the Hub stops now")

    def test_a_model_this_hub_loaded_stays_its_own_when_asked_again(self):
        self.backend.ensure(self.URL, "a")
        self.backend.ensure(self.URL, "a")
        self.assertEqual(self.backend.held(), [(self.URL, self.own("a"))])
        self.assertEqual(self.backend.name_for(self.URL, "a"), self.own("a"))

    def test_a_loading_that_left_nothing_loaded_is_not_held(self):
        with mock.patch.object(lmstudio, "ensure", return_value="the model did not load"):
            self.backend.ensure(self.URL, "a")
        self.assertEqual(self.backend.held(), [])
        self.assertIsNone(self.written())

    def test_a_later_run_with_the_same_process_id_never_takes_an_earlier_ones_model(self):
        """Review of P3AZ: by the process id alone, a later Hub given the same id found the earlier one's copy loaded under
        the very same name and took it for its own."""
        from s2i_hub.voice.llamaserver import LmStudio
        self.backend.ensure(self.URL, "a")
        earlier = self.own("a")
        later = LmStudio(record=self.record)   # the same process id, another start
        self.assertNotEqual(later.own_name("a"), earlier)
        later.ensure(self.URL, "a")
        self.assertEqual(later.held(), [(self.URL, later.own_name("a"))])
        later.release_held()
        self.assertIn(earlier, self.loaded, "the earlier run's copy is not the later one's to let go")

    def test_another_lm_studio_not_answering_puts_nothing_on_the_account_and_stops_nothing_after(self):
        """Review of P3AZ: an address lms does not load at went on the account, could never be let go, and stopped every
        loading after it, back at this computer's own LM Studio too."""
        other = "http://127.0.0.1:1235/v1"
        self.offline.add(other)                    # that LM Studio not running: nothing can be read there
        real = lmstudio.this_computers

        def ensure(url, model, identifier=None, before_load=None, not_started=None, finished=None):
            if not real(url):
                return "the Hub loads models only into this computer's own LM Studio"
            before_load()
            self.loaded.add(identifier)
        with mock.patch.object(lmstudio, "ensure", ensure):
            problem = self.backend.ensure(other, "a")
            self.assertIn("this computer's own", problem)
            self.assertEqual(self.backend.held(), [])
            self.assertIsNone(self.written())
            self.assertIsNone(self.backend.ensure(self.URL, "a"), "back at the default address it loads")
        self.assertEqual(self.backend.held(), [(self.URL, self.own("a"))])

    def test_no_lms_load_run_puts_nothing_on_the_account(self):
        """Review of P3AZ: with no lms, or LM Studio's server not starting, nothing was loaded, yet the name stayed on the
        account when the list could not be read either, and stopped every loading after it."""
        self.offline.add(self.URL)
        for problem in ("LM Studio is not installed", "LM Studio did not answer: timed out"):
            with mock.patch.object(lmstudio, "ensure", return_value=problem):
                self.assertEqual(self.backend.ensure(self.URL, "a"), problem)
            self.assertEqual(self.backend.held(), [], problem)
            self.assertIsNone(self.written())

    def test_an_lms_load_windows_made_no_process_for_comes_off_the_account(self):
        """Review of P3BA: lms there, its load not made at all (not found, not allowed): nothing loaded, yet the name
        stayed on the account when the list could not be read, and stopped every loading after it."""
        self.offline.add(self.URL)

        def ensure(url, model, identifier=None, before_load=None, not_started=None, finished=None):
            before_load()
            not_started()
            return "lms load could not be run: [WinError 5] Access is denied"
        with mock.patch.object(lmstudio, "ensure", ensure):
            self.backend.ensure(self.URL, "a")
        self.assertEqual(self.backend.held(), [])
        self.assertIsNone(self.written())

    def test_a_load_not_run_leaves_what_this_run_loaded_before_on_the_account(self):
        self.backend.ensure(self.URL, "a")
        self.loaded.discard(self.own("a"))
        self.offline.add(self.URL)

        def ensure(url, model, identifier=None, before_load=None, not_started=None, finished=None):
            before_load()
            not_started()
            return "lms load could not be run"
        with mock.patch.object(lmstudio, "ensure", ensure):
            self.backend.ensure(self.URL, "a")
        self.assertEqual(self.backend.held(), [(self.URL, self.own("a"))], "the earlier load's, not this call's")

    def test_the_record_is_named_by_this_process_and_its_start(self):
        import os
        from s2i_hub.voice import llamaserver
        started = llamaserver.process_started()
        self.assertIsInstance(started, int)
        self.assertEqual(started % 10, 0, "to the microsecond, as CIM gives it")
        self.assertEqual(llamaserver.record_name(), f"llm-loaded-{os.getpid()}-{started}.json")
        with mock.patch.object(llamaserver, "process_started", return_value=None):
            self.assertIsNone(llamaserver.record_name(), "no start read, no record")

    def test_a_load_not_waited_out_stays_on_the_account_whatever_the_list_says(self):
        """Review of P3BC: its wait failed or its time ran out, and a list read without it took it off the account; the
        load could still come after."""
        def ensure(url, model, identifier=None, before_load=None, not_started=None, finished=None):
            before_load()
            return "lms load was started, and waiting for it failed"   # no finished()
        with mock.patch.object(lmstudio, "ensure", ensure):   # the list read: it is not there (yet)
            self.backend.ensure(self.URL, "a")
        self.assertEqual(self.backend.held(), [(self.URL, self.own("a"))])

    def gave_up(self):
        """A load of "a" given up before it ended (its wait failed): on the account, pending."""
        def ensure(url, model, identifier=None, before_load=None, not_started=None, finished=None):
            before_load()
            return "lms load was started, and waiting for it failed"
        with mock.patch.object(lmstudio, "ensure", ensure):
            self.backend.ensure(self.URL, "a")

    def test_a_load_given_up_stays_pending_through_switching_and_closing(self):
        """Review of P3BD: pending lived only inside ensure(): switching and closing let it go at the next list without
        it, and the load could still come after."""
        self.gave_up()
        problem = self.backend.ensure(self.URL, "b")   # switching at once
        self.assertIn("could not be known to be let go", str(problem))
        self.assertEqual(self.loads, [], "b not loaded beside it")
        self.assertIsNone(self.backend.release_held(), "closing at once: not known")
        self.assertEqual(self.backend.held(), [(self.URL, self.own("a"))])
        self.assertIsNotNone(self.written()["models"][0].get("pending_since"), "and so for stop.ps1")

    def test_a_load_given_up_that_comes_later_is_let_go(self):
        self.gave_up()
        self.loaded.add(self.own("a"))   # it came after all
        self.assertIs(self.backend.release_held(), True)
        self.assertIn(self.own("a"), self.released)
        self.assertEqual(self.backend.held(), [])

    def test_a_load_given_up_and_never_come_is_gone_once_settled(self):
        from s2i_hub.voice import llamaserver
        self.gave_up()
        later = llamaserver.time.time() + llamaserver.SETTLE_S + 1
        with mock.patch.object(llamaserver.time, "time", return_value=later):
            self.assertIs(self.backend.release_held(), False)
            self.assertIsNone(self.backend.ensure(self.URL, "b"), "and switching goes on")
        self.assertEqual(self.backend.held(), [(self.URL, self.own("b"))])

    def test_a_load_that_ended_and_is_not_listed_comes_off_the_account(self):
        def ensure(url, model, identifier=None, before_load=None, not_started=None, finished=None):
            before_load()
            finished()
            return "the model did not load"
        with mock.patch.object(lmstudio, "ensure", ensure):
            self.backend.ensure(self.URL, "a")
        self.assertEqual(self.backend.held(), [])
        self.assertIsNone(self.written())

    def test_an_lms_load_run_whose_end_is_not_known_stays_on_the_account(self):
        self.offline.add(self.URL)

        def ensure(url, model, identifier=None, before_load=None, not_started=None, finished=None):
            before_load()
            return "LM Studio did not answer: timed out"   # lms load ran, and what became of it is not known
        with mock.patch.object(lmstudio, "ensure", ensure):
            self.backend.ensure(self.URL, "a")
        self.assertEqual(self.backend.held(), [(self.URL, self.own("a"))])

    def test_only_names_of_its_own_go_on_the_account(self):
        with self.assertRaises(ValueError):
            self.backend._hold(self.URL, "a", True)


class LmStudioOneAtATime(unittest.TestCase):
    def test_a_release_waits_for_a_loading_under_way(self):
        """Review of P3AV: LM Studio had no lock of its own, unlike the bundled llama-server: a release beside a loading
        found nothing loaded yet, and the loading then left it loaded."""
        from s2i_hub.voice.llamaserver import LmStudio
        backend = LmStudio()
        gate, said = threading.Event(), []

        def ensure(url, model, identifier=None, before_load=None, not_started=None, finished=None):
            before_load()
            said.append("loading")
            gate.wait(2)
            said.append("loaded")

        # never the real LM Studio: not loaded until this loading says so
        with mock.patch.object(lmstudio, "ensure", ensure), mock.patch.object(lmstudio, "loaded", return_value=False), \
                mock.patch.object(lmstudio, "release", lambda url, model: said.append("let go") or True):
            loading = threading.Thread(target=backend.ensure, args=("http://127.0.0.1:1234", "m"))
            loading.start()
            time.sleep(.05)
            letting_go = threading.Thread(target=backend.release, args=("http://127.0.0.1:1234", "m"))
            letting_go.start()
            time.sleep(.1)
            self.assertEqual(said, ["loading"], "the release waits")
            gate.set()
            loading.join(2)
            letting_go.join(2)
        self.assertEqual(said, ["loading", "loaded", "let go"])


class FollowsTheRoomThatIsThere(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.folder.name)))
        self.service = VoiceService(self.hub, Path(self.folder.name) / "models", link=mock.Mock(), worker=mock.Mock())

    def tearDown(self):
        self.folder.cleanup()

    def room(self, connected, concerns=()):
        return mock.Mock(kind="gateway", connected=connected, open_concerns=lambda: dict.fromkeys(concerns))

    def test_on_auto_a_connected_gateway_before_one_still_searching(self):
        """The live command line names the gateway twice; the assistant followed gw-1 while only gw-2 was connected."""
        self.hub.states = {"gw-1": self.room(False), "gw-2": self.room(True), "sim": mock.Mock(kind="simulator", connected=True)}
        self.assertEqual(self.service.gateway(), "gw-2")
        heard = []
        self.service.assistant.care = lambda kind, detail, now: heard.append(kind)
        self.service.care("gw-2", "care.check", {"track": 3, "floor": True, "still_s": 20}, 0)
        self.assertEqual(heard, ["care.check"])

    def test_another_rooms_check_in_does_not_take_the_speaker_and_a_named_gateway_is_kept(self):
        """Third review, 11/21: following the room with a check-in, a "fine" in the speaker's room ended the other's."""
        self.hub.states = {"gw-1": self.room(True), "gw-2": self.room(True, concerns=[3])}
        self.assertEqual(self.service.gateway(), "gw-1")
        self.hub.settings["voice"]["gateway"] = "gw-2"
        self.assertEqual(self.service.gateway(), "gw-2")

    def test_on_auto_the_room_with_the_speaker_node(self):
        """B-103: two gateways, the speaker node on the second: its room, not whichever was connected first."""
        self.hub.states = {"gw-1": self.room(True), "gw-2": self.room(True)}
        self.hub.gateway_nodes = {"gw-1": {"speaker": None, "light": None},
                                  "gw-2": {"speaker": {"address": "C0:00:00:00:00:02", "type": 1}, "light": None}}
        self.assertEqual(self.service.gateway(), "gw-2")
        self.hub.states["gw-2"] = self.room(False)
        self.assertEqual(self.service.gateway(), "gw-2", "the speaker's room, even while its link is down")

    def test_a_conversation_keeps_its_room_while_the_links_change(self):
        """B-103: a link blinking in the middle of a conversation, a question or an alarm does not move it."""
        self.hub.states = {"gw-1": self.room(True), "gw-2": self.room(True)}
        self.assertEqual(self.service.gateway(), "gw-1")
        for busy in ("awake", "alarm", "asking"):
            with self.subTest(busy=busy):
                self.hub.states.update({"gw-1": self.room(True), "gw-2": self.room(False)})
                self.assertEqual(self.service.gateway(), "gw-1")
                assistant = self.service.assistant   # each room has its own (review 22A)
                if busy == "awake":
                    assistant.awake_until = 10 ** 15
                elif busy == "alarm":
                    assistant.alarm = True
                else:
                    assistant.concerns = {"gw-1:3": "check"}
                self.hub.states.update({"gw-1": self.room(False), "gw-2": self.room(True)})
                self.assertEqual(self.service.gateway(), "gw-1", "kept while " + busy)
                assistant.awake_until, assistant.alarm, assistant.concerns = None, False, {}
                self.assertEqual(self.service.gateway(), "gw-2", "and given up once it is over")


    def test_home_assistant_also_reports_the_connected_one(self):
        rooms = {"gw-1": self.room(False), "gw-2": self.room(True)}
        self.hub.states.clear()
        self.hub.states.update(rooms)
        self.assertIs(self.hub.homeassistant._source(), rooms["gw-2"])
        rooms["gw-2"].connected = False
        self.assertIs(self.hub.homeassistant._source(), rooms["gw-1"], "the first real one while none is connected")


class ReleasingTheModel(unittest.TestCase):
    def test_it_says_whether_the_model_was_unloaded(self):
        with mock.patch.object(lmstudio, "LMS", mock.Mock(exists=lambda: True)), \
                mock.patch.object(lmstudio, "_lms") as lms:
            with mock.patch.object(lmstudio, "loaded", return_value=False):
                self.assertFalse(lmstudio.release("http://127.0.0.1:1234/v1", "m"))
            lms.assert_not_called()
            with mock.patch.object(lmstudio, "loaded", side_effect=[True, False]):
                self.assertTrue(lmstudio.release("http://127.0.0.1:1234/v1", "m"))
            with mock.patch.object(lmstudio, "loaded", side_effect=[True, True]):
                # review of P3AW: not "nothing to do", but not known to be let go
                self.assertIsNone(lmstudio.release("http://127.0.0.1:1234/v1", "m"), "still loaded after the unload")
            lms.side_effect = lmstudio.subprocess.TimeoutExpired("lms", 60)
            with mock.patch.object(lmstudio, "loaded", return_value=True):
                self.assertIsNone(lmstudio.release("http://127.0.0.1:1234/v1", "m"), "the unload timed out")
        with mock.patch.object(lmstudio, "LMS", mock.Mock(exists=lambda: False)), \
                mock.patch.object(lmstudio, "loaded", return_value=True):
            self.assertIsNone(lmstudio.release("http://127.0.0.1:1234/v1", "m"), "loaded, and no lms to unload it with")


if __name__ == "__main__":
    unittest.main()
