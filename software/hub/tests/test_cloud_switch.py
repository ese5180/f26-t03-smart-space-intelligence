"""Whether a gateway's Memfault may install a newer release by itself is the Hub's switch, off by default: a release
deployed on Memfault went in round the Hub's checks and its list of withdrawn releases (B-058; the user, 11/25: "最好能够
通过hub控制这个开关，就像选择是否自动更新一样")."""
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
        return [payload[1] for kind, payload in self.sent if kind == p.CLOUD_UPDATES]


class Protocol(unittest.TestCase):
    def test_the_switch_and_what_comes_back(self):
        self.assertEqual(p.encode_cloud_updates(True), bytes([1, 1]))
        self.assertEqual(p.encode_cloud_updates(False), bytes([1, 0]))
        said = p.decode(p.envelope(p.CLOUD_STATE, bytes([1, 1, 0])))
        self.assertEqual((said["allowed"], said["kept"]), (True, False))
        for bad in (bytes([1, 2, 1]), bytes([2, 0, 1]), bytes([1, 0]), bytes([1, 0, 2])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                p.decode(p.envelope(p.CLOUD_STATE, bad))


class Switch(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.clock = [1_000_000]
        patch = mock.patch.object(H, "wall_ms", lambda: self.clock[0])
        patch.start()
        self.addCleanup(patch.stop)
        self.hub = hub_in(self.folder.name)
        self.hub._record = lambda *args: None
        self.state = GatewayState("gw-1", "gateway", "x", [], self.hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
        self.hub.states[self.state.id] = self.state
        self.source = self.hub.sources[self.state.id] = Source()

    def answer(self, allowed, after_ms=500, kept=True):
        self.clock[0] += after_ms
        self.hub.cloud_state[self.state.id] = {"allowed": allowed, "kept": kept, "t_ms": self.clock[0]}
        self.hub._send_cloud_updates(self.state, self.clock[0])

    def test_off_by_default_and_told_once_a_session(self):
        self.assertFalse(self.hub.settings["cloud_updates"])
        self.hub._send_cloud_updates(self.state, self.clock[0])
        self.assertEqual(self.source.switches(), [0])
        self.hub._send_cloud_updates(self.state, self.clock[0] + 1000)
        self.assertEqual(self.source.switches(), [0], "asked already, not answered yet: not every packet")
        self.answer(False)
        self.assertEqual(self.source.switches(), [0], "it says what was asked")
        self.assertEqual(self.hub.cloud_updates("gw-1"), {"allowed": False, "kept": True})

    def test_off_but_not_kept_in_its_flash_is_told_again(self):
        """Review of P3AS: it answered off from memory while its flash still said on; a restart turned it back on."""
        self.hub._send_cloud_updates(self.state, self.clock[0])
        self.answer(False, kept=False)
        self.assertEqual(self.source.switches(), [0], "not at once")
        self.clock[0] += H.RADAR_RESEND_MS + 1
        self.hub._send_cloud_updates(self.state, self.clock[0])
        self.assertEqual(self.source.switches(), [0, 0], "again, so it tries to keep it")
        self.answer(False, kept=True)
        self.clock[0] += H.RADAR_RESEND_MS + 1
        self.hub._send_cloud_updates(self.state, self.clock[0])
        self.assertEqual(self.source.switches(), [0, 0], "kept: done")

    def test_a_gateway_that_says_otherwise_is_told_again(self):
        self.hub._send_cloud_updates(self.state, self.clock[0])
        self.answer(True, after_ms=RADAR_ACK_MS + 1)   # restarted with it on in flash, from an older Hub's switch
        self.assertEqual(self.source.switches(), [0, 0])

    def test_one_that_never_answers_is_told_again_every_half_minute(self):
        self.hub._send_cloud_updates(self.state, self.clock[0])
        self.clock[0] += H.RADAR_RESEND_MS - 1
        self.hub._send_cloud_updates(self.state, self.clock[0])
        self.assertEqual(self.source.switches(), [0])
        self.clock[0] += 2
        self.hub._send_cloud_updates(self.state, self.clock[0])
        self.assertEqual(self.source.switches(), [0, 0])
        self.assertIsNone(self.hub.cloud_updates("gw-1"), "before 0.3.22 it never says")

    def test_the_settings_switch_reaches_every_gateway_at_once(self):
        self.hub._send_cloud_updates(self.state, self.clock[0])
        self.answer(False)
        self.hub.update_settings({"cloud_updates": True})
        self.assertEqual(self.source.switches(), [0, 1])
        self.answer(True)
        self.assertEqual(self.hub.cloud_updates("gw-1"), {"allowed": True, "kept": True})
        snapshot = next(g for g in self.hub.snapshot()["gateways"] if g["id"] == "gw-1")
        self.assertEqual(snapshot["cloud_updates"], {"allowed": True, "kept": True})

    def test_a_new_session_is_told_again(self):
        self.hub._send_cloud_updates(self.state, self.clock[0])
        self.answer(False)
        self.hub.on_connection("gw-1", False, "gone")
        self.assertIsNone(self.hub.cloud_updates("gw-1"))
        self.hub._send_cloud_updates(self.state, self.clock[0] + 10)
        self.assertEqual(self.source.switches(), [0, 0])


RADAR_ACK_MS = H.RADAR_ACK_MS

if __name__ == "__main__":
    unittest.main()
