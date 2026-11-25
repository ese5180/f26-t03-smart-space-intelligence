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


    async def loading(self, seconds):
        """A loading of the model under way, holding the Hub's one lock for it as the assistant's loader does."""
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
        with mock.patch("s2i_hub.voice.lmstudio.release", return_value=None):
            done = await self.hub.close_down()
        self.assertFalse(done["model_released"])
        self.assertIs(done.get("model_unsure"), True)
        self.assertEqual(done.get("model_left"), {"url": "http://127.0.0.1:1234/v1", "model": self.hub.settings["voice"]["llm_model"]})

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
        self.assertNotIn("model_left", done)
        loading.cancel()

    async def test_switching_s2i_off_lets_the_model_go_only_once_the_loading_has_ended(self):
        """Review of P3AV: S2I's own switch let the model go beside a loading under way, which could load it again."""
        await self.hub._stop_voice()
        self.hub.settings["system"]["on"] = False
        loading = await self.loading(.5)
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


class LmStudioOneAtATime(unittest.TestCase):
    def test_a_release_waits_for_a_loading_under_way(self):
        """Review of P3AV: LM Studio had no lock of its own, unlike the bundled llama-server: a release beside a loading
        found nothing loaded yet, and the loading then left it loaded."""
        from s2i_hub.voice.llamaserver import LmStudio
        backend = LmStudio()
        gate, said = threading.Event(), []

        def ensure(url, model):
            said.append("loading")
            gate.wait(2)
            said.append("loaded")

        with mock.patch.object(lmstudio, "ensure", ensure), \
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
