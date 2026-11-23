"""Codex's review 15: each microphone stream is its own (B-103), a node begun again is a new stream (B-074)."""
import asyncio
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.hub import Config, Hub
from s2i_hub.voice import gateway_link as GL
from s2i_hub.voice import worker as WK
from s2i_hub.voice.service import VoiceService
from tests.test_gateway_audio import mic_frame, tone


def frames(seqs, flags=None, at=0):
    """Real ADPCM microphone frames, each its own tone so whose it is can be told from its bytes."""
    out, state = [], (0, 0)
    for i, seq in enumerate(seqs):
        frame, state = mic_frame(seq, tone(GL.MIC_SAMPLES, (at + i) * GL.MIC_SAMPLES), state, (flags or {}).get(seq, 0))
        out.append(frame)
    return out


def status(uptime_s):
    return bytes([GL.UP_STATUS]) + struct.pack("<BBBBHIIIIII", 1, 0xC0, 0, 50, 0, 0, 0, 0, 0, 0, uptime_s)


def link():
    return GL.GatewayLink(mock.Mock(sources={}), lambda: "gw-1", on_status=lambda status: None)


def blocks(link):
    out = []
    link._deliver()
    while not link.mic.empty():
        out.append(link.mic.get_nowait())
    return out


class Streams(unittest.TestCase):
    def test_another_rooms_frames_waiting_do_not_go_with_the_next_rooms(self):
        """Codex's review 15: gw-1's 20-23 and gw-2's 24 went out as one block, four fifths of it gw-1's."""
        mic = link()
        for frame in frames([20, 21, 22, 23]):
            mic.feed(frame, ("gw-1", 1, "A"))
        for frame in frames([24], at=50):
            mic.feed(frame, ("gw-2", 1, "B"))
        out = blocks(mic)
        self.assertEqual(len(out), 1)
        seq, flags, pcm = out[0]
        self.assertEqual(len(pcm), 2 * GL.MIC_SAMPLES, "gw-2's one frame only")
        self.assertTrue(flags & GL.MIC_NEW)

    def test_the_next_rooms_numbering_is_its_own(self):
        """Codex's review 15: gw-2 from 0, after gw-1's 1003, was taken for an old frame."""
        mic = link()
        for frame in frames([1000, 1001, 1002, 1003]):
            mic.feed(frame, ("gw-1", 1, "A"))
        for frame in frames([0, 1, 2], flags={0: GL.MIC_RESUMED}):
            mic.feed(frame, ("gw-2", 1, "B"))
        self.assertEqual((mic.heard_frames, mic.mic_seq), (7, 2))

    def test_the_same_room_connected_again_is_a_new_stream(self):
        mic = link()
        for frame in frames([5, 6]):
            mic.feed(frame, ("gw-1", 1, "A"))
        for frame in frames([7]):
            mic.feed(frame, ("gw-1", 2, "A"))
        self.assertTrue(blocks(mic)[0][1] & GL.MIC_NEW)

    def test_one_stream_is_one(self):
        mic = link()
        for frame in frames(range(10)):
            mic.feed(frame, ("gw-1", 1, "A"))
        out = blocks(mic)
        self.assertEqual([bool(flags & GL.MIC_NEW) for _, flags, _ in out], [True, False])


class NodeBegunAgain(unittest.TestCase):
    def test_a_node_restarted_numbers_from_0_and_is_heard(self):
        """Codex's review 15: after 10000, a restart's 0 (resumed) to 4 were all taken for old frames."""
        mic = link()
        for frame in frames([10000]):
            mic.feed(frame)
        for frame in frames([0, 1, 2, 3, 4], flags={0: GL.MIC_RESUMED}):
            mic.feed(frame)
        self.assertEqual((mic.heard_frames, mic.mic_seq, mic.heard_gaps), (6, 4, 0))

    def test_its_status_saying_so_begins_a_new_stream(self):
        mic = link()
        mic.feed(status(100))
        for frame in frames([30, 31]):
            mic.feed(frame)
        mic.feed(status(101))
        self.assertEqual(mic.mic_seq, 31, "the same node, running on")
        mic.feed(status(2))   # its uptime went back: it restarted
        self.assertIsNone(mic.mic_seq)
        for frame in frames([0, 1], flags={0: GL.MIC_RESUMED}):
            mic.feed(frame)
        self.assertEqual(mic.mic_seq, 1)

    def test_a_frame_come_late_is_still_dropped(self):
        mic = link()
        for frame in frames([0, 1, 2], flags={1: GL.MIC_RESUMED}):
            mic.feed(frame)
        for frame in frames([1], flags={1: GL.MIC_RESUMED}):
            mic.feed(frame)
        self.assertEqual((mic.heard_frames, mic.mic_seq), (3, 2))


class WorkerHearsOneStream(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.hub = Hub(Config(Path(self.folder.name)))
        self.worker = mock.Mock()
        self.service = VoiceService(self.hub, Path(self.folder.name) / "models", link=mock.Mock(), worker=self.worker)

    def test_a_new_stream_resets_the_worker_and_what_it_heard_before_is_let_go(self):
        self.service._mic(0, GL.MIC_NEW, b"\0" * 640)
        self.assertIn(mock.call(("reset", 1)), self.worker.send.call_args_list)
        heard = []

        async def hear(*args, **kwargs):
            heard.append(args[0])
        self.service.assistant.heard = hear

        async def run():
            self.service.loop = asyncio.get_running_loop()
            self.service._handle(("sentence", {"text": "救命", "lang": "zh", "stream": 0}))   # the last room's
            self.service._handle(("sentence", {"text": "开灯", "lang": "zh", "stream": 1}))
            await asyncio.sleep(0)
        asyncio.run(run())
        self.assertEqual(heard, ["开灯"])

    def test_a_new_worker_is_told_the_stream(self):
        self.service.stream = 4
        self.service._handle(("ready", {"mode": "full"}))
        self.assertIn(mock.call(("reset", 4)), self.worker.send.call_args_list)

    def test_the_worker_says_which_stream_it_heard_in(self):
        worker = WK.Worker.__new__(WK.Worker)
        worker.send_lock, worker.conn, worker.stream = threading.Lock(), mock.Mock(), 3
        worker.send("sentence", {"text": "hi"})
        worker.send("hearing", True)
        self.assertEqual(worker.conn.send.call_args_list[0], mock.call(("sentence", {"text": "hi", "stream": 3})))
        self.assertEqual(worker.conn.send.call_args_list[1], mock.call(("hearing", True)))


class HubSaysWhose(unittest.TestCase):
    def test_the_hub_gives_the_room_its_connection_and_its_speaker(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = Hub(Config(Path(folder)))
            hub.voice = mock.Mock()
            hub.voice.link = mock.Mock(room=lambda: "gw-2")
            hub.node_ok = lambda gateway, kind: True
            hub.gateway_nodes = {"gw-2": {"speaker": {"address": "C0:00:00:00:00:02", "type": 1}}}
            state = mock.Mock(kind="gateway", id="gw-2", connected_ms=1234)
            hub._audio(state, b"x")
            hub.voice.link.feed.assert_called_once_with(b"x", ("gw-2", 1234, "C0:00:00:00:00:02"))
            hub._audio(mock.Mock(kind="gateway", id="gw-1", connected_ms=1), b"y")
            self.assertEqual(hub.voice.link.feed.call_count, 1, "another room's is not fed")


class MarkerSaysItsPort(unittest.TestCase):
    def test_the_running_marker_names_the_port_and_the_folder(self):
        """Codex's review 15 (B-104): one data folder can serve a Hub on another port, and stop.ps1 took that one."""
        import json
        from s2i_hub.running import Running
        with tempfile.TemporaryDirectory() as folder:
            Running(Path(folder)).start(5, 8791)
            marker = json.loads((Path(folder) / "running.json").read_text(encoding="utf-8"))
            self.assertEqual(marker["port"], 8791)
            self.assertEqual(Path(marker["data_dir"]), Path(folder).resolve())


if __name__ == "__main__":
    unittest.main()
