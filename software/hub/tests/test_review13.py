"""Codex's review 13: what a link held goes back in the order it came (B-028), a copy kept from before is never
written over (B-044), and the voice's edges (B-031, B-067, B-069, B-074)."""
import collections
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import hub as H
from s2i_hub import protocol
from s2i_hub.voice import worker_client as W
from s2i_hub.voice.assistant import Assistant
from s2i_hub.voice.gateway_link import GAP_FILL_S, MIC_HEADER, MIC_SAMPLES, GatewayLink
from s2i_hub.voice.link import RATE
from tests.test_gateway_audio import mic_frame, tone
from tests.test_review12 import Room, identity, info, packet
from tests.test_worker_client import FakeProc, wait_for


class HeldInOrder(Room):
    def test_a_frame_between_the_handshake_is_not_taken_for_an_old_one(self):
        """INFO, a frame, BOOT_KEY, RADAR_STATE, then IDENTITY: the frame went back after the handshake, out of order."""
        self.hub.on_packet("gw-1", info(1))
        self.hub.on_packet("gw-1", packet(99, 2, unknown=True))
        self.hub.on_packet("gw-1", packet(protocol.BOOT_KEY, 3, boot_key="ab" * 32))
        self.hub.on_packet("gw-1", packet(protocol.RADAR_STATE, 4, wanted=True, measuring=True))
        self.hub.on_packet("gw-1", identity(5, "GW-A"))
        self.assertEqual(self.state.out_of_order, 0)
        self.assertEqual((self.state.version, self.state.boot_key), ("0.3.21", "ab" * 32))

    def test_a_bound_room_holding_its_info_does_not_say_it_never_came(self):
        """Codex's review 13: with the INFO held for a room's own board, tick said "version unreported"."""
        self.own("GW-A")
        self.hub.on_packet("gw-1", info(1))
        notes = self.state.tick(self.state.connected_ms + 4001)
        self.assertNotIn("gateway.version_unreported", [kind for kind, _ in notes])


class CopyKept(unittest.TestCase):
    def test_a_copy_left_from_before_is_not_written_over(self):
        """B-044: a copy kept because it could not be moved was copied over at the next start."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "hub.db"
            left = Path(folder) / ("hub.db-wal" + H.BEFORE_OPEN)
            left.write_bytes(b"unique evidence")
            (Path(folder) / "hub.db-wal").write_bytes(b"second start")
            copies = H.copy_companions(path)
            self.assertEqual(left.read_bytes(), b"unique evidence")
            self.assertNotEqual(copies["-wal"], left)
            self.assertEqual(copies["-wal"].read_bytes(), b"second start")


class Sending(unittest.TestCase):
    def client(self):
        voice = W.WorkerClient("python", ".", "full", lambda message: None, popen=None)
        voice.conn = object()   # as if connected: nothing is written, only queued
        return voice

    def test_a_reset_lets_go_of_the_sound_before_it_and_keeps_the_order(self):
        """Codex's review 13: audio (old), reset, echo (new) went out reset, old audio, echo."""
        voice = self.client()
        voice.send(("audio", b"old" * 10))
        voice.send(("reset",))
        voice.send(("echo", b"new" * 10))
        self.assertEqual([message[0] for message in voice.queue], ["reset", "echo"])

    def test_sound_waiting_is_kept_to_two_seconds(self):
        """Codex's review 13: 100 messages of 100 ms each were 10 s."""
        voice = self.client()
        block = bytes(2 * 1600)   # 100 ms
        for _ in range(100):
            voice.send(("audio", block))
        voice.send(("speak", 1, "hello", "en", False))
        waiting = sum(len(m[1]) for m in voice.queue if m[0] in W.SOUND) / W.BYTES_S
        self.assertLessEqual(waiting, W.SOUND_KEPT_S)
        self.assertEqual(voice.queue[-1][0], "speak", "nothing else is let go")


class NeverReady(unittest.TestCase):
    def test_a_worker_that_connects_and_never_says_ready_is_ended(self):
        """Codex's review 13: stuck while loading, it was never ended."""
        from multiprocessing.connection import Client
        proc = FakeProc()

        def popen(args, env, **_):
            port, key = int(args[args.index("--port") + 1]), bytes.fromhex(env["S2I_VOICE_KEY"])

            def run():
                conn = Client(("127.0.0.1", port), authkey=key)
                proc.ended.wait(10)
                conn.close()
            threading.Thread(target=run, daemon=True).start()
            return proc
        voice = W.WorkerClient("python", ".", "full", lambda message: None, popen=popen)
        with mock.patch.object(W, "end_tree", lambda p, port=None, seen=None: p.ended.set() or True), mock.patch.object(W, "READY_S", .5), \
                mock.patch.object(W, "RESTART_S", 60):
            voice.start()
            self.assertTrue(wait_for(lambda: proc.ended.is_set(), 6))
            self.assertIn("did not finish loading", voice.error)
            voice.running = False


class AfterFine(unittest.TestCase):
    def test_a_denial_is_no_call_after_im_fine(self):
        """Codex's review 13: "他不是没有反应" just after "I'm fine" told staff."""
        for said in ("他不是没有反应", "她不是叫不醒"):
            self.assertIsNone(Assistant._call_after_fine(said), said)
        for said in ("他叫不醒", "他没有反应了"):
            self.assertIsNotNone(Assistant._call_after_fine(said), said)


class Gaps(unittest.TestCase):
    def link(self):
        return GatewayLink(mock.Mock(), lambda: "gw-1")

    def feed(self, link, seqs):
        state = (0, 0)
        for seq in seqs:
            frame, state = mic_frame(seq, tone(MIC_SAMPLES, seq * MIC_SAMPLES), state)
            link.feed(frame)
        link._deliver()
        out = b""
        while not link.mic.empty():
            out += link.mic.get_nowait()[2]
        return out

    def test_a_short_gap_is_its_silence_and_a_long_one_ends_the_sentence(self):
        frame_bytes = 2 * MIC_SAMPLES
        short = self.feed(self.link(), [0, 1, 3, 4])
        self.assertEqual(len(short), 5 * frame_bytes, "one frame of silence where one was lost")
        long = self.feed(self.link(), [0, 1, 20, 21])
        self.assertGreaterEqual(len(long) - 4 * frame_bytes, int(GAP_FILL_S * RATE) * 2, "more than the worker's pause")

    def test_a_frame_again_or_from_before_is_no_gap(self):
        """Codex's review 13: a repeated or old number would have stood for a gap of 65535 frames."""
        link = self.link()
        out = self.feed(link, [0, 1, 1, 0, 2])
        self.assertEqual(len(out), 3 * 2 * MIC_SAMPLES)
        self.assertEqual(link.heard_gaps, 0)


if __name__ == "__main__":
    unittest.main()
