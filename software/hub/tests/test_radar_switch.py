"""S²I's switch stops the radar itself, as its gateway says (B-040), and nothing lights the strip round the switch and the
light rules (B-143)."""
import asyncio
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import hub as H
from s2i_hub import protocol as p
from s2i_hub.rooms import DEFAULT_RADAR
from s2i_hub.state import GatewayState
from tests.test_notes_isolated import hub_in


class Source:
    def __init__(self):
        self.sent = []

    def send(self, kind, payload):
        self.sent.append((kind, payload))
        return True

    def switches(self):
        return [payload[1] for kind, payload in self.sent if kind == p.RADAR_POWER]


class Protocol(unittest.TestCase):
    def test_the_switch_and_what_comes_back(self):
        self.assertEqual(p.encode_radar_power(False), bytes([1, 0]))
        packet = p.decode(p.envelope(p.RADAR_STATE, bytes([1, 0, 1])))
        self.assertEqual((packet["wanted"], packet["measuring"]), (False, True))
        with self.assertRaises(ValueError):
            p.decode(p.envelope(p.RADAR_STATE, bytes([1, 2, 0])))

    def test_the_radar_nodes_own_word_on_its_radar(self):
        base = p.STATUS.pack(1, 0, 7, 1000, 17, 0, 0, 0, 500000, 0, 0) + bytes([0]) + bytes(2) + bytes(8) + (100).to_bytes(2, "little")
        self.assertEqual(len(base), 51)
        self.assertIsNone(p.decode(p.envelope(p.NODE_STATUS, base))["radar_state"])               # an older node
        self.assertEqual(p.decode(p.envelope(p.NODE_STATUS, base + bytes([0])))["radar_state"], "idle")
        self.assertEqual(p.decode(p.envelope(p.NODE_STATUS, base + bytes([2])))["radar_state"], "streaming")


class Switch(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.clock = [1_000_000]
        patch = mock.patch.object(H, "wall_ms", lambda: self.clock[0])
        patch.start()
        self.addCleanup(patch.stop)
        self.hub = hub_in(self.folder.name)
        self.hub._record = lambda *args: None   # no timeline before start
        self.state = GatewayState("gw-1", "gateway", "x", [], self.hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
        self.hub.states[self.state.id] = self.state
        self.source = self.hub.sources[self.state.id] = Source()

    def answer(self, wanted, measuring, after_ms=500):
        self.clock[0] += after_ms
        self.hub._radar_state(self.state, {"kind": p.RADAR_STATE, "wanted": wanted, "measuring": measuring}, self.clock[0])

    def switch(self, on):
        async def run():
            with mock.patch.object(self.hub, "_tell_staff", mock.AsyncMock()):
                self.hub.update_settings({"system": {"on": on}})
                await asyncio.sleep(0)
        asyncio.run(run())

    def says(self, radar, seconds=1, boot=7):
        """The radar node's status once a second, with what its control thread says of the radar (None: too old to say)."""
        for _ in range(seconds):
            self.clock[0] += 1000
            self.hub._radar_frames(self.state, {"node_boot_id": boot, "rx_frames": 17, "radar_state": radar}, self.clock[0])

    def test_switching_off_tells_the_gateway_and_the_page_says_stopped_only_once_the_radar_node_does(self):
        """Codex's reviews of 9067454 and 1196308: the gateway letting go of the targets, then a frame count standing
        still while UART errors rose, were both taken for the radar stopped."""
        self.switch(False)
        self.assertEqual(self.source.switches(), [0])
        self.assertEqual(self.hub.radar_running("gw-1"), "unknown")   # no word from the radar node yet
        self.answer(False, False)                                     # the gateway let go: not proof
        self.says("streaming", seconds=3)
        self.assertEqual(self.hub.radar_running("gw-1"), "stopping")
        self.says("error", seconds=2)                                 # a fault is no stop
        self.assertEqual(self.hub.radar_running("gw-1"), "stopping")
        self.says("idle")
        self.assertEqual(self.hub.radar_running("gw-1"), "stopped")
        self.switch(True)
        self.assertEqual(self.source.switches(), [0, 1])

    def test_a_radar_still_streaming_long_after_is_said_to_be_running(self):
        self.switch(False)
        self.says("streaming", seconds=40)
        self.assertEqual(self.hub.radar_running("gw-1"), "running")

    def test_a_radar_node_too_old_to_say_is_never_said_stopped(self):
        self.switch(False)
        self.says(None, seconds=10)
        self.assertEqual(self.hub.radar_running("gw-1"), "unconfirmed")

    def test_a_radar_node_gone_quiet_or_its_link_gone_says_nothing_known(self):
        self.switch(False)
        self.says("idle", seconds=2)
        self.assertEqual(self.hub.radar_running("gw-1"), "stopped")
        self.clock[0] += 10_000
        self.assertEqual(self.hub.radar_running("gw-1"), "unknown")
        self.says("idle", seconds=2)
        self.hub.on_connection("gw-1", False)
        self.assertEqual(self.hub.radar_running("gw-1"), "unknown")

    def test_a_switch_the_link_refused_is_sent_again_at_the_next_chance(self):
        self.source.send = lambda kind, payload: self.source.sent.append((kind, payload)) and False
        self.switch(False)
        self.clock[0] += 1000
        self.hub._send_radar_power(self.state, self.clock[0])
        self.assertEqual(self.source.switches(), [0, 0])

    def test_pausing_sensing_stops_the_radar_too(self):
        async def run():
            self.hub.update_settings({"privacy": {"paused": True}})
        asyncio.run(run())
        self.assertEqual(self.source.switches(), [0])

    def test_a_gateway_that_restarted_on_is_told_again_at_once(self):
        self.switch(False)
        self.answer(False, False)
        self.answer(True, True, after_ms=60_000)       # it restarted, and starts on
        self.assertEqual(self.source.switches(), [0, 0])

    def test_a_gateway_that_never_answers_is_told_again_now_and_then_not_every_time(self):
        self.switch(False)
        for _ in range(5):
            self.clock[0] += 5_000
            self.hub._send_radar_power(self.state, self.clock[0])
        self.assertEqual(self.source.switches(), [0])
        self.clock[0] += H.RADAR_RESEND_MS
        self.hub._send_radar_power(self.state, self.clock[0])
        self.assertEqual(self.source.switches(), [0, 0])
        self.assertEqual(self.hub.radar_running("gw-1"), "unknown")   # the page does not say it stopped

    def test_a_new_session_is_told_the_switch(self):
        self.switch(False)
        self.hub.on_connection("gw-1", False)
        self.hub._send_radar_power(self.state, self.clock[0])
        self.assertEqual(self.source.switches(), [0, 0])

    def test_on_and_agreed_sends_nothing(self):
        self.answer(True, True)
        self.assertEqual(self.source.switches(), [])
        self.assertEqual(self.hub.radar_running("gw-1"), "measuring")


class NoLightByHand(unittest.TestCase):
    def test_there_is_no_way_round_the_light_rules(self):
        from fastapi.testclient import TestClient
        from s2i_hub.api import create_app
        with tempfile.TemporaryDirectory() as folder:
            client = TestClient(create_app(hub_in(folder)))
            answer = client.post("/api/light", json={"gateway": "gw-1", "brightness": 100})
            self.assertIn(answer.status_code, (404, 405))


if __name__ == "__main__":
    unittest.main()
