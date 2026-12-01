"""S²I's own on/off switch (the user, 11/21: "在hub里加一个开关，启动雷达灯带和语音助手的"): off, the radar is not
read, the light strip is dark and the voice assistant stops; on, each comes back as it was set."""
import asyncio
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.api import create_app
from s2i_hub.care import ALERT, Watch
from s2i_hub.hub import Config, Hub
from s2i_hub.settings import DEFAULTS, sensing_off, system_on
from s2i_hub.sources.fake_gateway import FakeGateway


async def wait_for(condition, timeout=8):
    for _ in range(int(timeout / .05)):
        if condition():
            return
        await asyncio.sleep(.05)
    raise AssertionError("Condition not reached in time")


class Meaning(unittest.TestCase):
    def test_on_by_default_and_for_settings_from_before_the_switch(self):
        self.assertTrue(system_on(DEFAULTS))
        self.assertTrue(system_on({"privacy": {"paused": False}}))
        self.assertFalse(sensing_off({"privacy": {"paused": False}}))

    def test_off_or_paused_is_not_sensing(self):
        self.assertTrue(sensing_off({"system": {"on": False}, "privacy": {"paused": False}}))
        self.assertTrue(sensing_off({"system": {"on": True}, "privacy": {"paused": True}}))


class Switching(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.fake = FakeGateway(version=(0, 2, 0), hz=20)
        await self.fake.start()
        self.hub = Hub(Config(Path(self.folder.name), [f"127.0.0.1:{self.fake.port}"]))
        await self.hub.start()
        self.state = self.hub.states["gw-1"]
        self.director = self.hub.directors["gw-1"]
        await wait_for(lambda: self.director.online and self.fake.lights and self.state.frame)

    async def asyncTearDown(self):
        await self.hub.stop()
        await self.fake.stop()
        self.folder.cleanup()

    async def test_off_the_strip_goes_dark_over_an_alarm_and_the_scene_comes_back_on(self):
        scene = {**DEFAULTS["lights"]["scene"], "on": True, "effect": "wave", "brightness": 45}
        self.hub.update_settings({"lights": {"scene": scene}})
        await wait_for(lambda: self.fake.lights[-1].get("effect") == "wave")
        self.hub._notes(self.state, [("care.alert", {"track": 7, "floor": True, "still_s": 60})], 0)
        await wait_for(lambda: self.fake.lights[-1].get("effect") == "blink")
        self.hub.update_settings({"system": {"on": False}})
        await wait_for(lambda: self.fake.lights[-1]["brightness"] == 0 and self.director.pending is None)
        self.assertEqual(self.director.snapshot()["wanted"], "off")
        self.hub.update_settings({"system": {"on": True}})
        await wait_for(lambda: self.fake.lights[-1].get("effect") == "wave")
        self.assertEqual(self.hub.settings["lights"]["scene"]["brightness"], 45, "the scene is kept as it was set")

    async def test_off_the_radar_is_not_read_and_an_open_alarm_ends(self):
        watch = Watch(1.0, 2.0, 0)
        watch.stage, watch.floor = ALERT, True
        self.state.care.watches[7] = watch
        self.hub.update_settings({"system": {"on": False}})
        cleared = [e["detail"] for e in self.hub.timeline.list("gw-1") if e["kind"] == "care.cleared"]
        self.assertEqual(cleared[-1]["reason"], "off")
        await asyncio.sleep(.3)   # frames keep coming from the gateway
        self.assertIsNone(self.state.frame)
        self.assertEqual(self.state.care.snapshot(0), None)
        self.assertIn("FallSentry is switched off", self.hub.start_drill("gw-1", "fall"))
        self.hub.update_settings({"system": {"on": True}})
        await wait_for(lambda: self.state.frame)

    async def test_staff_hear_that_it_was_switched_off_and_on(self):
        told = []

        async def send(notify_settings, title, message, urgent=False):
            told.append((title, urgent))
            return [("ntfy", None)]

        self.hub.settings.update({"notify": {"ntfy_url": "https://ntfy.example/room"}})
        with mock.patch("s2i_hub.hub.notify.send", send):
            self.hub.update_settings({"system": {"on": False}})
            await wait_for(lambda: told)
            await self.hub.close_down()   # already told it is not watching: not told again
            self.hub.update_settings({"system": {"on": True}})
            await wait_for(lambda: len(told) >= 2 and "watching Demo room" in told[-1][0] and "again" in told[-1][0])
        # watching again only on a frame since it was switched on: told at once if one has come, else not yet and then
        # once one comes (review 20B)
        self.assertEqual(told[0], ("FallSentry stopped watching Demo room", False))
        self.assertIn(told[1:], ([("FallSentry is watching Demo room again", False)],
                                 [("FallSentry is on, but not watching Demo room yet", False),
                                  ("FallSentry is watching Demo room for falls again", False)]))

    async def test_staff_hear_that_watching_for_falls_was_switched_off_and_on(self):
        """B-053: switched off on its own, S2I staying on, it went only into History."""
        told = []

        async def send(notify_settings, title, message, urgent=False):
            told.append((title, urgent))
            return [("ntfy", None)]

        self.hub.settings.update({"notify": {"ntfy_url": "https://ntfy.example/room"}})
        with mock.patch("s2i_hub.hub.notify.send", send):
            self.hub.update_settings({"care": {"enabled": False}})
            await wait_for(lambda: told)
            self.hub.update_settings({"care": {"enabled": True}})
            await wait_for(lambda: len(told) >= 2 and told[-1][0] == "FallSentry is watching Demo room for falls again")
        self.assertEqual(told[0], ("FallSentry stopped watching Demo room for falls", False))
        self.assertIn(told[1:], ([("FallSentry is watching Demo room for falls again", False)],
                                 [("FallSentry is not watching Demo room yet", False),
                                  ("FallSentry is watching Demo room for falls again", False)]))

    async def test_the_assistant_is_off_while_switched_off_and_its_model_let_go(self):
        self.hub.config.voice_models = Path(self.folder.name)
        started, released = [], []

        async def start_voice():
            started.append(True)

        voice = self.hub.settings["voice"]
        self.hub.llm._hold(voice["llm_url"], self.hub.llm.own_name(voice["llm_model"]), True)   # loaded by this Hub
        with mock.patch.object(self.hub, "_start_voice", start_voice), \
                mock.patch("s2i_hub.voice.lmstudio.release", lambda url, model: released.append(model) or True):
            self.hub.update_settings({"system": {"on": False}})
            self.assertFalse(self.hub.voice_on())
            await wait_for(lambda: released)
            self.assertEqual(started, [])
            self.hub.update_settings({"system": {"on": True}})
            await wait_for(lambda: started)
        self.assertTrue(self.hub.settings["voice"]["enabled"], "the assistant's own switch is left as it was")


class Page(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.folder.name), simulate=True))
        self.client = TestClient(create_app(self.hub), base_url="http://127.0.0.1")
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.folder.cleanup()

    def test_the_switch_is_a_setting_shown_with_what_keeps_watch_and_kept_in_history(self):
        self.assertTrue(self.client.get("/api/state").json()["safety"]["system"])
        self.assertEqual(self.client.put("/api/settings", json={"system": {"on": "sometimes"}}).status_code, 422)
        self.assertEqual(self.client.put("/api/settings", json={"system": {"on": False}}).status_code, 200)
        state = self.client.get("/api/state").json()
        self.assertFalse(state["safety"]["system"])
        self.assertTrue(state["safety"]["sensing"], "sensing keeps its own setting")
        changes = [e["detail"] for e in self.hub.timeline.list("sim") if e["kind"] == "settings.safety"]
        self.assertEqual(changes, [{"what": "system", "on": False}])
        checks = {c["name"]: c["good"] for c in self.client.get("/api/check").json()}
        self.assertFalse(checks["FallSentry is switched on"])


if __name__ == "__main__":
    unittest.main()
