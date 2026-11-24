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
        seq, flags, pcm, stream = out[0]
        self.assertEqual(len(pcm), 2 * GL.MIC_SAMPLES, "gw-2's one frame only")
        self.assertEqual(stream, mic.stream_no)

    def test_the_next_rooms_numbering_is_its_own(self):
        """Codex's review 15: gw-2 from 0, after gw-1's 1003, was taken for an old frame."""
        mic = link()
        for frame in frames([1000, 1001, 1002, 1003]):
            mic.feed(frame, ("gw-1", 1, "A"))
        for frame in frames([0, 1, 2], flags={0: GL.MIC_RESUMED}):
            mic.feed(frame, ("gw-2", 1, "B"))
        self.assertEqual((mic.heard_frames, mic.mic_seq), (7, 2))

    def test_a_new_stream_is_said_at_once_and_every_block_carries_its_number(self):
        """Codex's review 16: said with its first block, the stream changed only once five frames had come, and
        that block could be pushed out of a full queue."""
        began = []
        mic = GL.GatewayLink(mock.Mock(sources={}), lambda: "gw-1", on_status=lambda status: None,
                             on_stream=lambda: began.append(len(began) + 1) or len(began))
        for frame in frames([5, 6]):
            mic.feed(frame, ("gw-1", 1, "A"))
        self.assertEqual(began, [1])
        for frame in frames([7]):
            mic.feed(frame, ("gw-1", 2, "A"))   # connected again
        self.assertEqual(began, [1, 2], "before any block of it")
        for frame in frames(range(8, 8 + 5 * (GL.QUEUE_BLOCKS + 1))):
            mic.feed(frame, ("gw-1", 2, "A"))
        self.assertEqual({stream for *_, stream in blocks(mic)}, {2}, "the first pushed out, the rest still say so")


class StreamsInTheService(unittest.TestCase):
    """The real VoiceService and GatewayLink, the Hub's answers to the care rules recorded."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.hub = Hub(Config(Path(self.folder.name)))
        self.hub.states = {g: mock.Mock(kind="gateway", connected=True, connected_ms=1, open_concerns=dict)
                           for g in ("gw-1", "gw-2")}   # no concerns open in either room
        self.told = []
        self.hub.spoken = lambda gateway, answer: self.told.append((gateway, answer)) or []
        self.hub.voice_note = lambda *args: None
        self.worker = mock.Mock()
        self.service = VoiceService(self.hub, Path(self.folder.name) / "models", link=None, worker=self.worker)
        self.mic = GL.GatewayLink(self.hub, self.service.gateway, on_mic=self.service._mic,
                                  on_status=lambda status: None, on_stream=self.service.new_stream)
        self.service.link = self.mic

    def heard(self, text, stream):
        async def run():
            self.service.loop = asyncio.get_running_loop()
            self.service._handle(("sentence", {"text": text, "lang": "zh", "stream": stream}))
            for _ in range(5):
                await asyncio.sleep(0)
        asyncio.run(run())

    def test_the_last_rooms_call_heard_late_is_told_for_that_room(self):
        """Codex's review 16: gw-1's "救命", heard after gw-2's first frame and before its first block, was told as
        gw-2's."""
        self.assertEqual(self.service.gateway(), "gw-1")
        for frame in frames(range(5)):
            self.mic.feed(frame, ("gw-1", 1, None))
        first = self.service.stream
        self.hub.states["gw-1"].connected = False   # gw-1 gone: gw-2 is the room now
        self.assertEqual(self.service.gateway(), "gw-2")
        for frame in frames([0], flags={0: GL.MIC_RESUMED}):
            self.mic.feed(frame, ("gw-2", 1, None))
        self.assertGreater(self.service.stream, first)
        self.heard("救命", first)
        self.assertEqual(self.told, [("gw-1", "help")], "for the room it was heard in")

    def test_a_room_named_in_voice_begins_a_new_stream_too(self):
        """Codex's review 17: from auto's gw-1 to gw-2 named in Voice, the stream stayed, and gw-1's "救命" heard late
        was told as gw-2's."""
        self.assertEqual(self.service.gateway(), "gw-1")
        for frame in frames(range(5)):
            self.mic.feed(frame, ("gw-1", 1, None))
        first = self.service.stream
        self.hub.settings["voice"]["gateway"] = "gw-2"
        self.assertEqual(self.service.gateway(), "gw-2")
        self.assertGreater(self.service.stream, first)
        self.heard("救命", first)
        self.assertEqual(self.told, [("gw-1", "help")])

    def test_a_call_to_be_asked_about_first_heard_late_is_written_down_not_raised(self):
        """Codex's review 17: "快来看" heard late went straight to an alarm; heard in time it is asked about first."""
        notes = []
        self.hub.voice_note = lambda room, detail, text: notes.append((room, detail["meaning"], text))
        self.assertEqual(self.service.gateway(), "gw-1")
        first = self.service.new_stream()
        self.service.new_stream()
        self.heard("快来看", first)
        self.assertEqual(self.told, [], "no alarm")
        self.assertEqual(notes, [("gw-1", "unconfirmed_help", "快来看")])

    def test_the_last_rooms_other_words_are_not_answered(self):
        self.assertEqual(self.service.gateway(), "gw-1")
        first = self.service.new_stream()
        self.service.new_stream()
        heard = []

        async def hear(*args, **kwargs):
            heard.append(args[0])
        self.service.assistant.heard = hear
        self.heard("我没事", first)
        self.assertEqual((heard, self.told), ([], []))

    def test_a_block_of_the_last_stream_on_its_way_is_dropped(self):
        old = self.service.new_stream()
        self.service.new_stream()
        self.worker.send.reset_mock()
        self.service._mic(0, 0, bytes(640), old)
        self.assertEqual(self.worker.send.call_args_list, [])
        self.service._mic(1, 0, bytes(640), self.service.stream)
        self.assertEqual(self.worker.send.call_args_list[0][0][0][0], "audio")

    def test_a_call_being_thought_about_when_the_stream_changed_goes_to_its_room(self):
        stream = self.service.new_stream()
        self.service._voice_room = "gw-2"

        async def run():
            self.service.loop = asyncio.get_running_loop()

            async def hear(*args, **kwargs):
                self.service.new_stream()            # the room moved on while the model thought
                self.service.spoken("help")
                self.service.spoken("fine")
            self.service.assistant.heard = hear
            await self.service._hear(stream, "救命", "zh", 0)
        self.service.stream_rooms[stream] = "gw-1"
        asyncio.run(run())
        self.assertEqual(self.told, [("gw-1", "help")], "the call to its room, the fine to none")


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

    def test_its_status_coming_late_while_its_sound_comes_is_no_new_stream(self):
        """Codex's review 16: a status 4.28 s after the last, with the sound coming all the while, let go of it."""
        mic = link()
        mic.feed(status(100))
        for frame in frames(range(10, 20)):
            mic.feed(frame)
        streams, waiting = mic.streams, len(mic.parts)
        with mock.patch.object(GL.time, "monotonic", return_value=GL.time.monotonic() + GL.STATUS_FRESH_S + 2):
            mic.feed(status(104))
        self.assertEqual((mic.streams, mic.mic_seq, len(mic.parts)), (streams, 19, waiting))

    def test_another_nodes_first_status_is_not_taken_for_a_restart(self):
        """Codex's review 17: gw-1's node at uptime 100, then gw-2's node's first status at 20 let go of gw-2's
        frames: the uptime is each node's own."""
        mic = link()
        mic.feed(status(100), ("gw-1", 1, "A"))
        for frame in frames([0, 1, 2, 3], flags={0: GL.MIC_RESUMED}):
            mic.feed(frame, ("gw-2", 1, "B"))
        streams = mic.streams
        mic.feed(status(20), ("gw-2", 1, "B"))
        self.assertEqual((mic.streams, mic.mic_seq, len(mic.parts)), (streams, 3, 4))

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
        self.service.new_stream()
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


class StillCalling(unittest.TestCase):
    def test_staff_are_told_again_at_most_once_a_minute(self):
        """B-068: with staff told, each call heard after sent another message, a sentence of the television each."""
        with tempfile.TemporaryDirectory() as folder:
            hub = Hub(Config(Path(folder)))
            state = mock.Mock(kind="gateway", id="gw-1")
            sent = []
            hub._send_spoken = lambda state, words: sent.append(words)
            hub._kept = lambda *args: False
            for now in (0, 5_000, 30_000, 59_000, 61_000, 90_000, 125_000):
                hub._notes(state, [("care.called_again", {"track": None})], now)
            self.assertEqual(len(sent), 3, "at 0, 61 s and 125 s")
            hub._notes(mock.Mock(kind="gateway", id="gw-2"), [("care.called_again", {"track": None})], 126_000)
            self.assertEqual(len(sent), 4, "another room's are its own")


class EachRoomLearnsItsOwn(unittest.TestCase):
    def test_two_rooms_learn_into_files_of_their_own(self):
        """B-056: one profile for all, two rooms' people were learned as one."""
        with tempfile.TemporaryDirectory() as folder:
            hub = Hub(Config(Path(folder)))
            with mock.patch.object(hub, "_spawn", lambda work, *args, **kwargs: work.close()):
                hub._add_gateway("gw-1", "gateway", None, 7000)
                hub._add_gateway("gw-2", "gateway", None, 7000)
            one, two = hub.states["gw-1"].rest.profile, hub.states["gw-2"].rest.profile
            self.assertIsNot(one, two)
            self.assertEqual(one.path.name, "rest-learned.json", "the first room keeps the file there was")
            self.assertEqual(two.path.name, "rest-learned-gw-2.json")
            one.add("sofa", 3_600_000)
            self.assertEqual(two.samples["sofa"], [])


class LookedUpOffTheLoop(unittest.TestCase):
    def test_the_computers_networks_are_looked_up_in_a_thread(self):
        """B-063: the host name was looked up on the event loop, and everything waited on it."""
        from s2i_hub import discover
        from s2i_hub.sources.gateway import GatewaySource
        where = []
        with mock.patch.object(discover, "local_networks", lambda: where.append(threading.current_thread()) or []):
            asyncio.run(GatewaySource._networks())
        self.assertIsNot(where[0], threading.main_thread())


class CommandsFirst(unittest.TestCase):
    def test_the_speakers_frames_do_not_take_the_commands_places(self):
        """B-065: 16 places for everything; the speaker's frames filled them and a light command was refused."""
        from s2i_hub import protocol
        from s2i_hub.sources.gateway import AUDIO_OUTBOX, OUTBOX, GatewaySource
        source = GatewaySource("gw-1", "192.168.1.70", 7402, None)
        sent = [source.send(protocol.AUDIO_COMMAND, bytes(80)) for _ in range(AUDIO_OUTBOX + 5)]
        self.assertEqual(sent.count(True), AUDIO_OUTBOX)
        self.assertTrue(all(source.send(protocol.LIGHT_COMMAND, bytes(7)) for _ in range(OUTBOX)), "all the commands still go")


class WorkerLog(unittest.TestCase):
    def test_the_log_is_kept_to_a_size_each_line_with_its_time(self):
        """B-048: no time on anything, a block at a time, and it grew for ever."""
        import io
        from s2i_hub.voice import worker_client as WC
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "voice-worker.log"
            log.write_bytes(b"x" * (WC.LOG_MAX_BYTES + 1))
            with WC.start_log(log) as out:
                out.write(b"2026-11-23 10:40:01 it stopped here\n")
            self.assertTrue((Path(folder) / "voice-worker.log.1").exists())
            self.assertLess(log.stat().st_size, 200)
            self.assertEqual(WC.last_line(log), "it stopped here")
        stream = io.StringIO()
        stamped = WK.Stamped(stream)
        stamped.write("one\ntw")
        stamped.write("o\n")
        lines = stream.getvalue().splitlines()
        self.assertRegex(lines[0], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d one$")
        self.assertRegex(lines[1], r" two$")
        self.assertEqual(len(lines), 2)


class ModelsThere(unittest.TestCase):
    def test_every_model_it_will_load_is_looked_for(self):
        """B-073: only two were looked for; a worker without its speech model started, and stopped."""
        import os
        import sys as system
        from s2i_hub.voice.worker_client import missing
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HF_HOME": folder, "HF_HUB_CACHE": folder}):
            models = Path(folder)
            self.whole(models, WK.KWS_DIR, WK.KWS_FILES)
            self.whole(models, WK.SENSEVOICE_DIR, WK.SENSEVOICE_FILES)
            gaps = missing(system.executable, models, "full", "0.6B")
            self.assertEqual(len(gaps), 1)
            self.assertIn("Qwen3-TTS-12Hz-0.6B", gaps[0])
            self.assertEqual(missing(system.executable, models, "light", "0.6B"), [], "light speaks with nothing loaded")
            self.snapshot(models, "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
            self.assertEqual(missing(system.executable, models, "full", "0.6B"), [])
            for name in WK.SENSEVOICE_FILES.values():
                (models / WK.SENSEVOICE_DIR / name).unlink()
            self.assertEqual(len(missing(system.executable, models, "light", "0.6B")), 1, "nothing to write down speech")

    @staticmethod
    def whole(models, folder, files):
        for name in files.values():
            path = models / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if name == "tokenizer":
                path.mkdir()
            else:
                path.write_bytes(b"x")

    @staticmethod
    def snapshot(models, repo, weights=True):
        snapshot = models / "hf" / ("models--" + repo.replace("/", "--")) / "snapshots" / "abc"
        snapshot.mkdir(parents=True)
        (snapshot / "config.json").write_text("{}", encoding="utf-8")
        if weights:
            (snapshot / "model.safetensors").write_bytes(b"x")
        return snapshot

    def test_empty_folders_are_not_models(self):
        """Codex's review 19B: two empty folders passed, and the worker needs the files in them."""
        import os
        import sys as system
        from s2i_hub.voice.worker_client import missing
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HF_HOME": folder, "HF_HUB_CACHE": folder}):
            models = Path(folder)
            (models / WK.KWS_DIR).mkdir()
            (models / WK.SENSEVOICE_DIR).mkdir()
            gaps = missing(system.executable, models, "light", "0.6B")
            self.assertEqual(len(gaps), 2, gaps)
            self.assertIn("tokens.txt", gaps[0])

    def test_a_cpu_model_left_half_installed_is_said(self):
        """The worker takes the CPU one whenever its folder is there: an install that stopped part way left it to fail."""
        import os
        import sys as system
        from s2i_hub.voice.worker_client import missing
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HF_HOME": folder, "HF_HUB_CACHE": folder}):
            models = Path(folder)
            self.whole(models, WK.KWS_DIR, WK.KWS_FILES)
            self.whole(models, WK.SENSEVOICE_DIR, WK.SENSEVOICE_FILES)
            (models / WK.ASR_CPU_DIR).mkdir()
            (models / WK.ASR_CPU_DIR / "encoder.int8.onnx").write_bytes(b"x")
            gaps = missing(system.executable, models, "light", "0.6B")
            self.assertEqual(len(gaps), 1)
            self.assertIn("not whole", gaps[0])
            self.whole(models, WK.ASR_CPU_DIR, {k: v for k, v in WK.ASR_CPU_FILES.items() if k != "encoder"})
            self.assertEqual(missing(system.executable, models, "light", "0.6B"), [])

    def test_the_check_and_the_worker_choose_the_same_recogniser(self):
        """Codex's review 22C: CUDA, no GPU model here and SenseVoice here: the check said SenseVoice would do, and the
        worker went to fetch the GPU model."""
        import os
        import sys as system
        from s2i_hub.voice import worker_client
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HF_HOME": folder, "HF_HUB_CACHE": folder}):
            models = Path(folder)
            self.whole(models, WK.KWS_DIR, WK.KWS_FILES)
            self.whole(models, WK.SENSEVOICE_DIR, WK.SENSEVOICE_FILES)
            self.snapshot(models, "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
            self.assertEqual(WK.recogniser(models, "full", True), "sensevoice", "no GPU model here: not fetched")
            with mock.patch.object(worker_client, "has_cuda", return_value=True):
                self.assertEqual(worker_client.missing(system.executable, models, "full", "0.6B"), [])
            self.snapshot(models, WK.ASR_MODEL)
            self.assertEqual(WK.recogniser(models, "full", True), "gpu")
            self.assertEqual(WK.recogniser(models, "full", False), "sensevoice")
            self.assertEqual(WK.recogniser(models, "light", True), "sensevoice")
            (models / WK.ASR_CPU_DIR).mkdir()
            self.assertEqual(WK.recogniser(models, "full", True), "cpu", "the CPU one whenever its folder is here")

    def test_the_gpu_model_by_the_driver_still_needs_sensevoice_for_a_torch_without_cuda(self):
        """Codex's review 23C: the check finds CUDA by the driver, the worker by its own torch: told the GPU model would
        do, a worker whose torch saw no CUDA took SenseVoice, which was not there."""
        import os
        import sys as system
        from s2i_hub.voice import worker_client
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HF_HOME": folder, "HF_HUB_CACHE": folder}):
            models = Path(folder)
            self.whole(models, WK.KWS_DIR, WK.KWS_FILES)
            self.snapshot(models, WK.ASR_MODEL)
            self.snapshot(models, "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
            with mock.patch.object(worker_client, "has_cuda", return_value=True):
                gaps = worker_client.missing(system.executable, models, "full", "0.6B")
                self.assertEqual(len(gaps), 1)
                self.assertIn(WK.SENSEVOICE_DIR, gaps[0])
                self.whole(models, WK.SENSEVOICE_DIR, WK.SENSEVOICE_FILES)
                self.assertEqual(worker_client.missing(system.executable, models, "full", "0.6B"), [])
            self.assertEqual(WK.recogniser(models, "full", False), "sensevoice", "what a torch without CUDA takes")

    def test_a_model_with_its_config_alone_is_not_here(self):
        """Codex's review 24C: a GPU snapshot of config.json alone was taken for the model; the worker loaded it, failed,
        and never took the SenseVoice that was here."""
        import json
        import os
        import sys as system
        from s2i_hub.voice import worker_client
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HF_HOME": folder, "HF_HUB_CACHE": folder}):
            models = Path(folder)
            self.whole(models, WK.KWS_DIR, WK.KWS_FILES)
            self.whole(models, WK.SENSEVOICE_DIR, WK.SENSEVOICE_FILES)
            self.snapshot(models, "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
            gpu = self.snapshot(models, WK.ASR_MODEL, weights=False)
            self.assertEqual(WK.local_model(models, WK.ASR_MODEL), WK.ASR_MODEL, "not here")
            self.assertEqual(WK.recogniser(models, "full", True), "sensevoice")
            with mock.patch.object(worker_client, "has_cuda", return_value=True):
                self.assertEqual(worker_client.missing(system.executable, models, "full", "0.6B"), [])
            (gpu / "model.safetensors.index.json").write_text(json.dumps(
                {"weight_map": {"a": "model-00001-of-00002.safetensors", "b": "model-00002-of-00002.safetensors"}}),
                encoding="utf-8")
            (gpu / "model-00001-of-00002.safetensors").write_bytes(b"x")
            self.assertEqual(WK.recogniser(models, "full", True), "sensevoice", "one part of two")
            (gpu / "model-00002-of-00002.safetensors").write_bytes(b"x")
            self.assertEqual(WK.recogniser(models, "full", True), "gpu", "every part")

    def test_an_index_with_a_part_that_is_no_name_is_a_snapshot_not_whole(self):
        """Codex's review 25C: a null among the parts raised in the check, and the voice never started."""
        import json
        import os
        import sys as system
        from s2i_hub.voice import worker_client
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HF_HOME": folder, "HF_HUB_CACHE": folder}):
            models = Path(folder)
            self.whole(models, WK.KWS_DIR, WK.KWS_FILES)
            self.whole(models, WK.SENSEVOICE_DIR, WK.SENSEVOICE_FILES)
            self.snapshot(models, "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
            gpu = self.snapshot(models, WK.ASR_MODEL, weights=False)
            for parts in ({"a": None}, {"a": ""}, {"a": "../model.safetensors"}, [1, 2], {}):
                (gpu / "model.safetensors.index.json").write_text(json.dumps({"weight_map": parts}), encoding="utf-8")
                self.assertFalse(WK.whole(gpu), parts)
                with mock.patch.object(worker_client, "has_cuda", return_value=True):
                    self.assertEqual(worker_client.missing(system.executable, models, "full", "0.6B"), [], parts)

    def test_whole_weights_in_one_file_are_taken_whatever_index_is_left_beside(self):
        """Codex's review 26C: model.safetensors whole, an index left beside it with a part that is no name: not here."""
        import json
        with tempfile.TemporaryDirectory() as folder:
            snapshot = self.snapshot(Path(folder), WK.ASR_MODEL)   # config and model.safetensors
            (snapshot / "model.safetensors.index.json").write_text(json.dumps({"weight_map": {"a": None}}), encoding="utf-8")
            self.assertTrue(WK.whole(snapshot))
            (snapshot / "model.safetensors").unlink()
            self.assertFalse(WK.whole(snapshot), "the index alone, and bad")

    def test_pytorch_in_one_file_is_not_taken_when_the_loader_takes_safetensors_parts(self):
        """Codex's review 27C: pytorch_model.bin whole and a safetensors index whose parts are missing: the loader takes
        the index, and failed on the missing part, while the check had said the model was here."""
        import json
        with tempfile.TemporaryDirectory() as folder:
            snapshot = self.snapshot(Path(folder), WK.ASR_MODEL)
            (snapshot / "model.safetensors").unlink()
            (snapshot / "pytorch_model.bin").write_bytes(b"weights")
            part = "model-00001-of-00001.safetensors"
            (snapshot / "model.safetensors.index.json").write_text(json.dumps({"weight_map": {"a": part}}), encoding="utf-8")
            self.assertFalse(WK.whole(snapshot), "the safetensors parts the loader takes are missing")
            (snapshot / part).write_bytes(b"weights")
            self.assertTrue(WK.whole(snapshot), "and with them")
            (snapshot / part).unlink()
            (snapshot / "model.safetensors.index.json").unlink()
            self.assertTrue(WK.whole(snapshot), "PyTorch's one file, with no safetensors at all")

    def test_a_read_of_the_settings_after_a_save_has_it(self):
        """The settings page reads the settings again after every save (Codex's reviews 26C to 31C): through the real
        interface, a read asked after a save's answer has what was saved."""
        from fastapi.testclient import TestClient
        from s2i_hub import api
        from tests.test_notes_isolated import hub_in
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        hub = hub_in(folder.name)
        try:
            client = TestClient(api.create_app(hub))
            first = client.get("/api/settings")
            saved = client.put("/api/settings", json={"room_name": "East wing"})
            self.assertEqual(saved.status_code, 200)
            after = client.get("/api/settings")
            self.assertEqual(after.json()["room_name"], "East wing")
            # each answer says which change it shows, counted in this run, and which run (Codex's review 33C)
            version = lambda answer: int(answer.headers["X-Settings-Version"])
            self.assertEqual((version(saved), version(after)), (version(first) + 1, version(first) + 1))
            self.assertEqual({first.headers["X-Hub-Run"], saved.headers["X-Hub-Run"], after.headers["X-Hub-Run"]},
                             {first.headers["X-Hub-Run"]})
            refused = client.put("/api/settings", json={"rest": {"night_from": "nope"}})
            self.assertEqual(refused.status_code, 422)
            self.assertEqual(version(client.get("/api/settings")), version(after), "nothing changed, nothing counted")
            again = hub_in(folder.name)
            try:
                self.assertNotEqual(TestClient(api.create_app(again)).get("/api/settings").headers["X-Hub-Run"],
                                    first.headers["X-Hub-Run"], "another run, another name")
            finally:
                again.recorder.close()
        finally:
            hub.recorder.close()

    def test_a_check_that_fails_says_so_and_the_hub_goes_on(self):
        from s2i_hub.voice import service as S
        service = S.VoiceService.__new__(S.VoiceService)
        service.worker, service.problem = None, None
        service.python, service.models = "python", "models"
        service.hub = mock.Mock(settings={"voice": {"tts": "0.6B", "volume": 50, "gpu": False}})
        service.link = mock.Mock()
        with mock.patch.object(S, "missing", side_effect=TypeError("a part that is no name")):
            asyncio.run(service.start())
        self.assertIn("could not be checked", service.problem)
        self.assertIsNone(service.worker)

    def test_the_gpu_model_failing_to_load_falls_back_to_sensevoice(self):
        sent = []
        worker = WK.Worker.__new__(WK.Worker)
        worker.models, worker.mode = Path(tempfile.gettempdir()), "full"
        worker.torch, worker.np = mock.Mock(), mock.Mock()
        worker.send = lambda *message: sent.append(message)
        with mock.patch.dict("sys.modules", {"transformers": mock.Mock(
                AutoProcessor=mock.Mock(from_pretrained=mock.Mock(side_effect=OSError("no weights"))))}):
            self.assertFalse(worker.load_gpu_asr())
        self.assertIn("SenseVoice in its place", sent[-1][1])

    def test_the_gpu_model_alone_needs_cuda(self):
        import os
        import sys as system
        from s2i_hub.voice import worker_client
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HF_HOME": folder, "HF_HUB_CACHE": folder}):
            models = Path(folder)
            self.whole(models, WK.KWS_DIR, WK.KWS_FILES)
            self.snapshot(models, WK.ASR_MODEL)
            self.snapshot(models, "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
            for cuda in (True, False):   # with CUDA by the driver too: the worker's torch may not see it (23C)
                with mock.patch.object(worker_client, "has_cuda", return_value=cuda):
                    gaps = worker_client.missing(system.executable, models, "full", "0.6B")
                self.assertEqual(len(gaps), 1, "SenseVoice is what it loads without CUDA, and it is not there")
                self.assertIn(WK.SENSEVOICE_DIR, gaps[0])


class DayCounts(unittest.TestCase):
    def test_two_gateways_each_count_their_own_frames(self):
        """B-109: one time for all, two gateways at 10 a second were a link at 200%."""
        from s2i_hub.insights import Insights
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            start = 1_763_900_000_000
            for k in range(600):   # 60 s, each gateway 10 frames a second, between each other's
                insights.frame([], start + k * 100, 10, "gw-1")
                insights.frame([], start + k * 100 + 50, 10, "gw-2")
            day = insights.report(insights.today["day"])
            self.assertAlmostEqual(day["watched_s"], 59.95, delta=.2, msg="watched once, by either")
            self.assertAlmostEqual(day["frames"] / day["due_frames"], 1.0, delta=.01)

    def test_a_day_written_before_due_frames_keeps_its_own(self):
        """Codex's review 19B: a day file from before, 100 frames in 20 s at 10 a second (50%), and 10 more frames
        after the update read 100%, all 110 set against the 9 come due since."""
        import json
        from datetime import datetime
        from s2i_hub.insights import Insights
        with tempfile.TemporaryDirectory() as folder:
            start = 1_763_900_000_000
            day = datetime.fromtimestamp(start / 1000).strftime("%Y-%m-%d")
            (Path(folder) / f"{day}.json").write_text(json.dumps(
                {"day": day, "frames": 100, "watched_s": 20.0, "expected_fps": 10.0}), encoding="utf-8")
            insights = Insights(Path(folder))
            for k in range(10):
                insights.frame([], start + k * 100, 10, "gw-1")
            report = insights.report(day)
            self.assertEqual(report["frames"], 110)
            self.assertAlmostEqual(report["due_frames"], 200 + 9, delta=.01)   # 20 s at 10 a second, then 9 gaps of 0.1 s

    def test_cells_count_the_time_as_it_comes(self):
        """B-093: rounded each frame, 0.08 s a frame counted 0.1 at 12.5 a second, and 0.05 counted nothing at 20."""
        from s2i_hub.insights import Insights
        with tempfile.TemporaryDirectory() as folder:
            for fps in (10, 12.5, 20):
                insights = Insights(Path(folder) / str(fps))
                start = 1_763_900_000_000
                for k in range(int(100 * fps)):
                    insights.frame([{"x_mm": 500, "y_mm": 500}], start + round(k * 1000 / fps), fps, "gw-1")
                cells = insights.report(insights.today["day"])["cells"]
                self.assertAlmostEqual(sum(cells.values()), 100, delta=.5, msg=fps)


class MeasuredStripFirst(unittest.TestCase):
    def test_the_strip_measured_is_the_one_followed(self):
        """B-091: [A, B] drawn, A measured: [B, A'], and following went by B."""
        from s2i_hub import strips
        a = {"wall": 0, "at": .5, "length": 1.0, "height": .3, "leds": 30}
        b = {"wall": 2, "at": .2, "length": 2.0, "height": .4, "leds": 60}
        shape = {"outline": [[0, 0], [4, 0], [4, 3], [0, 3]], "lights": [a, b]}
        lights = strips.with_measured(shape, {"wall": 0, "at": .6, "length": 1.1})["lights"]
        self.assertEqual([(s["wall"], s["at"]) for s in lights], [(0, .6), (2, .2)])
        self.assertEqual((lights[0]["height"], lights[0]["leds"]), (.3, 30), "the drawn one's height and LEDs kept")
        lights = strips.with_measured(shape, {"wall": 2, "at": .3, "length": 1.8})["lights"]
        self.assertEqual([(s["wall"], s["at"]) for s in lights], [(2, .3), (0, .5)], "the node's strip was B")


class OldSettingsKept(unittest.TestCase):
    def test_an_earlier_hubs_care_is_fitted_and_its_switch_kept(self):
        """Codex's review 18A: care off, 110 and 400 s, 15 s: opened, it was on, 20, 60 and 0."""
        import json
        from s2i_hub.api import checked_settings
        from s2i_hub.settings import Settings
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text(json.dumps({"care": {"enabled": False, "check_s": 900, "alert_s": 1800, "abrupt_check_s": 110,
                                                 "abrupt_alert_s": 400, "fall_within_s": 15}}), encoding="utf-8")
            care = Settings(path, check=checked_settings)["care"]
            self.assertEqual((care["enabled"], care["abrupt_check_s"], care["abrupt_alert_s"], care["fall_within_s"]),
                             (False, 110, 300, 15))
            path.write_text(json.dumps({"care": {"enabled": False, "check_s": 900, "alert_s": 1800, "abrupt_check_s": 200,
                                                 "abrupt_alert_s": 100, "fall_within_s": 15}}), encoding="utf-8")
            care = Settings(path, check=checked_settings)["care"]
            self.assertEqual((care["enabled"], care["abrupt_check_s"], care["abrupt_alert_s"], care["fall_within_s"]),
                             (False, 20, 60, 15), "the pair the wrong way round put back as a pair, nothing else")


class StaffToldAsItIs(unittest.IsolatedAsyncioTestCase):
    async def test_what_staff_hear_says_whether_the_room_is_watched(self):
        """Codex's review 18A: care switched on with sensing paused was told as watching again."""
        with tempfile.TemporaryDirectory() as folder:
            hub = Hub(Config(Path(folder)))
            told = []

            async def tell(title, body):
                told.append(title)
            hub._tell_staff = tell
            hub._room_observed = lambda now: True   # frames coming from the room
            room = hub.settings["room_name"]
            for change in ({"privacy": {"paused": True}}, {"care": {"enabled": False}}, {"care": {"enabled": True}},
                           {"privacy": {"paused": False}}):
                hub.update_settings(change)
                for _ in range(5):
                    await asyncio.sleep(0)
            self.assertEqual(told, [f"S2I stopped watching {room} for falls", f"S2I is still not watching {room}",
                                    f"S2I is watching {room} for falls again"])
            for task in list(hub.tasks):
                task.cancel()


class NotWatchingYet(unittest.IsolatedAsyncioTestCase):
    async def test_switched_on_with_the_gateway_away_is_not_watching_again(self):
        """Codex's review 19A: sensing back on with the gateway never connected was told as watching again."""
        with tempfile.TemporaryDirectory() as folder:
            hub = Hub(Config(Path(folder)))
            told = []

            async def tell(title, body):
                told.append(title)
            hub._tell_staff = tell
            hub._room_observed = lambda now: False   # the gateway away
            room = hub.settings["room_name"]
            for change in ({"privacy": {"paused": True}}, {"privacy": {"paused": False}}):
                hub.update_settings(change)
                for _ in range(5):
                    await asyncio.sleep(0)
            self.assertEqual(told, [f"S2I stopped watching {room} for falls", f"S2I is not watching {room} yet"])
            for task in list(hub.tasks):
                task.cancel()



class WatchingAgainOnANewFrame(unittest.IsolatedAsyncioTestCase):
    """Codex's review 20B: a frame from just before sensing was paused was still fresh when it came back on, and staff
    heard it was watching again on it. Real GatewayState frames here."""

    async def asyncSetUp(self):
        from s2i_hub.clock import wall_ms
        from s2i_hub.state import GatewayState
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.folder.name)))
        self.told = []

        async def tell(title, body):
            self.told.append(title)
        self.hub._tell_staff = tell
        self.hub._send_radar_power = lambda *args, **kwargs: None
        self.room = self.hub.settings["room_name"]
        self.state = self.hub.states["gw-1"] = GatewayState("gw-1", "gateway", zones=[], settings=self.hub.settings)
        self.hub.on_connection("gw-1", True, t_ms=wall_ms())
        self.hub.gateway_nodes["gw-1"] = {}   # it has said which nodes it has: none to certify
        self.seq = 0
        self.wall_ms = wall_ms

    async def asyncTearDown(self):
        for task in list(self.hub.tasks):
            task.cancel()
        self.hub.recorder.close()
        self.folder.cleanup()

    def frame(self):
        from tests.test_found import frame, person
        self.seq += 1
        self.hub.on_packet("gw-1", {**frame(self.seq, person()), "gateway_uptime_ms": 1000 + 100 * self.seq},
                           t_ms=self.wall_ms())   # one after another, as a gateway sends them

    async def settle(self):
        for _ in range(10):
            await asyncio.sleep(0)

    async def switch(self, change):
        self.hub.update_settings(change)
        await self.settle()

    async def test_paused_and_back_on_a_frame_from_before_is_not_watching(self):
        self.frame()
        self.assertTrue(self.state.reporting(self.wall_ms()))
        await self.switch({"privacy": {"paused": True}})
        await self.switch({"privacy": {"paused": False}})
        self.assertEqual(self.told, [f"S2I stopped watching {self.room} for falls", f"S2I is not watching {self.room} yet"])
        self.frame()   # the first frame since
        await self.settle()
        self.assertEqual(self.told[2:], [f"S2I is watching {self.room} for falls again"])
        self.frame()
        await self.settle()
        self.assertEqual(len(self.told), 3, "told once")

    async def test_the_radar_slow_to_start_again_is_not_watching_until_it_sends(self):
        self.frame()
        await self.switch({"care": {"enabled": False}})
        await self.switch({"care": {"enabled": True}})
        await asyncio.sleep(.05)
        await self.settle()
        self.assertEqual(self.told[-1], f"S2I is not watching {self.room} yet")
        self.frame()
        await self.settle()
        self.assertEqual(self.told[-1], f"S2I is watching {self.room} for falls again")

    async def test_the_gateway_away_stays_not_watching(self):
        await self.switch({"privacy": {"paused": True}})
        await self.switch({"privacy": {"paused": False}})
        await asyncio.sleep(.05)
        await self.settle()
        self.assertEqual(self.told, [f"S2I stopped watching {self.room} for falls", f"S2I is not watching {self.room} yet"])

    async def test_paused_again_while_waiting_says_nothing_of_watching(self):
        self.frame()
        await self.switch({"privacy": {"paused": True}})
        await self.switch({"privacy": {"paused": False}})
        await self.switch({"privacy": {"paused": True}})
        self.frame()
        await self.settle()
        self.assertNotIn(f"S2I is watching {self.room} for falls again", self.told)
        self.assertEqual(self.told[-1], f"S2I stopped watching {self.room} for falls")

    async def test_paused_again_after_the_new_frame_before_it_is_told(self):
        """Codex's review 21A: the first frame queued "watching again", and paused before it went, it went all the same."""
        self.frame()
        await self.switch({"privacy": {"paused": True}})
        await self.switch({"privacy": {"paused": False}})
        self.frame()                                                  # queues the telling
        self.hub.update_settings({"privacy": {"paused": True}})      # before it runs
        await self.settle()
        self.assertNotIn(f"S2I is watching {self.room} for falls again", self.told)
        self.assertEqual(self.told[-1], f"S2I stopped watching {self.room} for falls")

    async def test_switches_in_a_row_tell_only_what_is_still_so(self):
        self.frame()
        for paused in (True, False, True):   # none told before the next
            self.hub.update_settings({"privacy": {"paused": paused}})
        await self.settle()
        self.assertFalse(self.hub.watch_back_pending, "nothing waited for with sensing paused")
        self.assertNotIn(f"S2I is not watching {self.room} yet", self.told)
        self.assertEqual(self.told[-1], f"S2I stopped watching {self.room} for falls")

    async def test_s2i_switched_off_before_its_on_is_told(self):
        self.frame()
        await self.switch({"system": {"on": False}})
        self.hub.update_settings({"system": {"on": True}})
        self.hub.update_settings({"system": {"on": False}})
        await self.settle()
        self.assertFalse(any(title.startswith("S2I is on") for title in self.told))
        self.assertFalse(self.hub.watch_back_pending)

    async def test_a_frame_let_go_by_the_next_ones_tracks_is_from_before(self):
        """Codex's review 23A: with own_summaries the tracks wait for their cloud; frame 2's came before the pause, and
        frame 3's tracks, after it, let frame 2 go: told as watching again on frame 2."""
        from s2i_hub import protocol
        self.hub.update_settings({"tracking": {"own_summaries": True}})
        await self.settle()

        def tracks(k):
            self.hub.on_packet("gw-1", {"kind": protocol.TARGETS, "gateway_boot_id": 1, "gateway_seq": 10 * k,
                                        "gateway_uptime_ms": 1000 + 100 * k, "source": "live_radar", "seq": 0,
                                        "frame": k, "targets": [{"id": 1, "x_mm": 100, "y_mm": 2000}]},
                               t_ms=self.wall_ms())

        def cloud(k):
            body = [[dx, 2000, -300, 800, 88] for dx in (-60, -20, 20, 60)]
            for part in (0, 1):
                self.hub.on_packet("gw-1", {"kind": protocol.POINTS, "gateway_boot_id": 1, "gateway_seq": 10 * k + 1 + part,
                                            "gateway_uptime_ms": 1000 + 100 * k + 5 * (part + 1), "frame": k,
                                            "part": part, "parts": 2, "points": body[2 * part:2 * part + 2]},
                                   t_ms=self.wall_ms())
        tracks(1)
        cloud(1)
        tracks(2)                                           # waits for its cloud
        await self.switch({"privacy": {"paused": True}})
        await self.switch({"privacy": {"paused": False}})
        self.assertEqual(self.told[-1], f"S2I is not watching {self.room} yet")
        tracks(3)                                           # lets frame 2 go, and waits for its own cloud
        await self.settle()
        self.assertNotIn(f"S2I is watching {self.room} for falls again", self.told, "frame 2 came before")
        cloud(3)                                            # frame 3 itself
        await self.settle()
        self.assertEqual(self.told[-1], f"S2I is watching {self.room} for falls again")

    async def test_a_tracks_packet_sent_again_is_no_new_frame(self):
        """Codex's review 24A: frame 2's tracks held before the pause, the same sent again after it: the frame let go
        was taken for one that came after, by its frame number, and the one sent again was a repeat."""
        from s2i_hub import protocol
        self.hub.update_settings({"tracking": {"own_summaries": True}})
        await self.settle()

        def tracks(k, seq):
            self.hub.on_packet("gw-1", {"kind": protocol.TARGETS, "gateway_boot_id": 1, "gateway_seq": seq,
                                        "gateway_uptime_ms": 1000 + 10 * seq, "source": "live_radar", "seq": 0,
                                        "frame": k, "targets": [{"id": 1, "x_mm": 100, "y_mm": 2000}]},
                               t_ms=self.wall_ms())

        def cloud(k, seq):
            body = [[dx, 2000, -300, 800, 88] for dx in (-60, -20, 20, 60)]
            for part in (0, 1):
                self.hub.on_packet("gw-1", {"kind": protocol.POINTS, "gateway_boot_id": 1, "gateway_seq": seq + part,
                                            "gateway_uptime_ms": 1000 + 10 * (seq + part), "frame": k,
                                            "part": part, "parts": 2, "points": body[2 * part:2 * part + 2]},
                                   t_ms=self.wall_ms())
        tracks(1, 1)
        cloud(1, 2)
        tracks(2, 4)                                        # waits for its cloud
        await self.switch({"privacy": {"paused": True}})
        await self.switch({"privacy": {"paused": False}})
        tracks(2, 4)                                        # the same packet again: frame 2 let go, from before
        await self.settle()
        self.assertNotIn(f"S2I is watching {self.room} for falls again", self.told)
        cloud(2, 5)                                         # its cloud: a repeat, taken for nothing
        await self.settle()
        self.assertNotIn(f"S2I is watching {self.room} for falls again", self.told)
        tracks(2, 7)                                        # the radar's frame number again, a new packet
        await self.settle()
        self.assertNotIn(f"S2I is watching {self.room} for falls again", self.told, "still waiting for its cloud")
        cloud(2, 8)
        await self.settle()
        self.assertEqual(self.told[-1], f"S2I is watching {self.room} for falls again")

    async def test_s2i_switched_on_waits_for_a_frame_too(self):
        self.frame()
        await self.switch({"system": {"on": False}})
        await self.switch({"system": {"on": True}})
        self.assertEqual(self.told[-1], f"S2I is on, but not watching {self.room} yet")
        self.frame()
        await self.settle()
        self.assertEqual(self.told[-1], f"S2I is watching {self.room} for falls again")

    async def test_s2i_switched_on_with_watching_for_falls_off_says_so(self):
        await self.switch({"care": {"enabled": False}})
        await self.switch({"system": {"on": False}})
        await self.switch({"system": {"on": True}})
        self.assertEqual(self.told[-1], f"S2I is on, but not watching {self.room}")



class HeldFramesAreFromBefore(unittest.IsolatedAsyncioTestCase):
    """Codex's review 22A, B-053: a frame held while the gateway had not yet said which board it is, let go after sensing
    came back on, was taken for this round's, and staff heard it was watching again with no frame since."""

    async def asyncSetUp(self):
        from types import SimpleNamespace
        from s2i_hub.rooms import DEFAULT_RADAR
        from s2i_hub.state import GatewayState
        from s2i_hub.store import Timeline
        from tests.test_notes_isolated import hub_in
        self.folder = tempfile.TemporaryDirectory()
        self.hub = hub_in(self.folder.name)
        self.hub.timeline = Timeline(Path(self.folder.name) / "hub.db")
        self.state = GatewayState("gw-1", "gateway", "x", [], self.hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
        self.hub.states["gw-1"] = self.state
        self.hub.sources["gw-1"] = SimpleNamespace(send=lambda kind, payload=b"": True, refuse=lambda *a: None,
                                                   searching=False, host="192.168.1.20")
        self.hub._send_radar_power = lambda *args, **kwargs: None
        self.told = []

        async def tell(title, body):
            self.told.append(title)
        self.hub._tell_staff = tell
        self.hub.on_connection("gw-1", True)
        board, _ = self.hub.boards.gateway_report("GW-A", {}, 0)
        self.hub.boards.claim("gw-1", board["id"])   # its own board: nothing taken before it says it is it
        self.room = self.hub.settings["room_name"]

    async def asyncTearDown(self):
        for task in list(self.hub.tasks):
            task.cancel()
        self.hub.timeline.db.close()
        self.hub.recorder.close()
        self.folder.cleanup()

    def frame(self, n):
        from tests.test_review12 import packet
        self.hub.on_packet("gw-1", {**packet(protocol_targets(), n), "source": "live_radar", "seq": n, "frame": n,
                                    "gateway_uptime_ms": 1000 + 100 * n, "targets": [{"id": 1, "x_mm": 100, "y_mm": 2000}]})

    async def settle(self):
        for _ in range(10):
            await asyncio.sleep(0)

    async def test_a_frame_held_from_before_is_not_watching_again(self):
        from tests.test_review12 import identity
        self.frame(1)                                        # held: the board has not said which it is
        self.assertIsNone(self.state.frame)
        for paused in (True, False):
            self.hub.update_settings({"privacy": {"paused": paused}})
            await self.settle()
        self.assertEqual(self.told, [f"S2I stopped watching {self.room} for falls", f"S2I is not watching {self.room} yet"])
        self.hub.on_packet("gw-1", identity(2, "GW-A"))      # it says: what was held goes
        await self.settle()
        self.assertIsNotNone(self.state.frame, "the held frame was taken up")
        self.assertNotIn(f"S2I is watching {self.room} for falls again", self.told)
        self.frame(3)                                        # one that came since
        await self.settle()
        self.assertEqual(self.told[-1], f"S2I is watching {self.room} for falls again")


def protocol_targets():
    from s2i_hub import protocol
    return protocol.TARGETS


class UpOutOfBedByWhereTheyAre(unittest.TestCase):
    """Codex's review 19B, B-095: the first frame after a link came back, its bed still unknown, read someone lying in
    it as up, and nothing took that back once the bed said occupied."""
    BED = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -1, "y0": 1.5, "x1": 1, "y1": 2.5}

    def state(self, zones):
        from s2i_hub.settings import DEFAULTS
        from s2i_hub.state import GatewayState
        state = GatewayState("gw-1", "gateway", "x", zones, DEFAULTS)
        state.connection(True, 0)
        return state

    def frame(self, state, n, x_mm, y_mm, t_ms):
        from tests.test_state import targets
        packet = {**targets(seq=n, frame=n), "gateway_uptime_ms": 1000 + t_ms}
        packet["targets"] = [{"id": 1, "x_mm": x_mm, "y_mm": y_mm}]
        state.packet(packet, t_ms)

    def placed(self, state):
        target = state.frame["targets"][0]
        return target["x_mm"] / 1000, target["y_mm"] / 1000

    def test_the_first_frame_in_a_bed_not_yet_known_is_not_up(self):
        from s2i_hub.zones import contains
        state = self.state([self.BED])
        self.frame(state, 1, 100, 2000, 1000)
        self.assertTrue(contains(self.BED, *self.placed(state)), "where the bed is drawn")
        self.assertEqual(state.zones.state["bed"], "unknown")
        self.assertFalse(state._up_out_of_bed(1000))
        for n in range(2, 12):
            self.frame(state, n, 100, 2000, 1000 + n * 100)
        self.assertEqual(state.zones.state["bed"], "occupied")
        self.assertFalse(state._up_out_of_bed(2100))

    def test_outside_a_bed_known_empty_is_up(self):
        state = self.state([self.BED])
        t_ms = 1000
        for n in range(1, 140):   # somewhere else in the room, long enough for the bed to be known empty
            t_ms = 1000 + n * 100
            self.frame(state, n, 2500, 4000, t_ms)
        self.assertEqual(state.zones.state["bed"], "empty")
        self.assertTrue(state._up_out_of_bed(t_ms))

    def test_in_one_of_two_beds_drawn_over_each_other_is_in_bed(self):
        outer = {**self.BED, "id": "outer", "x0": -1.5, "x1": 1.5, "y0": 1.0, "y1": 3.0}
        state = self.state([self.BED, outer])
        for n in range(1, 140):   # in the larger, off the smaller
            self.frame(state, n, 1300, 2700, 1000 + n * 100)
        self.assertEqual((state.zones.state["bed"], state.zones.state["outer"]), ("empty", "occupied"))
        self.assertTrue(state._in_bed())
        self.assertFalse(state._up_out_of_bed(1000 + 139 * 100))

    def test_out_of_the_only_bed_and_then_out_of_sight_is_up(self):
        """Codex's review 24A: out of the bed at 09:59:52 and gone from sight; the bed read occupied 10 s longer, the
        leaving was let go, and at 10:00 they were told not to be up."""
        from datetime import datetime
        from s2i_hub.settings import DEFAULTS, merged
        from s2i_hub.state import GatewayState
        from tests.test_state import targets
        settings = merged(DEFAULTS, {"routines": {"morning_on": True, "morning_by": "10:00"}})
        state = GatewayState("gw-1", "gateway", "x", [self.BED], settings)
        state.connection(True, 0)
        t0 = int(datetime(2026, 11, 24, 9, 59, 0).timestamp() * 1000)

        def frame(n, people):
            packet = {**targets(seq=n, frame=n), "gateway_uptime_ms": 1000 + n * 100, "targets": people}
            state.packet(packet, t0 + n * 100)
            if n % 10 == 0:
                state.tick(t0 + n * 100)
        for n in range(1, 521):          # in bed to 09:59:52
            frame(n, [{"id": 1, "x_mm": 100, "y_mm": 2000}])
        for n in range(521, 551):        # out of it, 1.5 m off, to 09:59:55
            frame(n, [{"id": 1, "x_mm": 1600, "y_mm": 3500}])
        for n in range(551, 1000):       # then out of sight, past 10:00
            frame(n, [])
        self.assertTrue(state.routines.seen_up)
        self.assertNotIn("morning", state.routines.open)

    def test_a_moment_unseen_in_the_larger_of_two_beds_is_not_being_up(self):
        """Codex's review 25A: out of the smaller of two beds, still in the larger, unseen for a moment as the morning
        looked: up, and no reminder at 10:00."""
        from datetime import datetime
        from s2i_hub.settings import DEFAULTS, merged
        from s2i_hub.state import GatewayState
        from tests.test_state import targets
        outer = {**self.BED, "id": "outer", "x0": -1.5, "x1": 1.5, "y0": 1.0, "y1": 3.0}
        settings = merged(DEFAULTS, {"routines": {"morning_on": True, "morning_by": "10:00"}})
        state = GatewayState("gw-1", "gateway", "x", [self.BED, outer], settings)
        state.connection(True, 0)
        t0 = int(datetime(2026, 11, 24, 9, 59, 0).timestamp() * 1000)

        def frame(n, people):
            packet = {**targets(seq=n, frame=n), "gateway_uptime_ms": 1000 + n * 100, "targets": people}
            state.packet(packet, t0 + n * 100)
            if n % 10 == 0:
                state.tick(t0 + n * 100)
        for n in range(1, 401):          # in both, to 09:59:40
            frame(n, [{"id": 1, "x_mm": 0, "y_mm": 2000}])
        left = None
        for n in range(401, 1000):       # in the larger alone; unseen for 0.5 s round the look after leaving the smaller
            look = None if left is None else (left // 10 + 1) * 10
            unseen = look is not None and look - 2 <= n <= look + 2
            frame(n, [] if unseen else [{"id": 1, "x_mm": 1300, "y_mm": 2700}])
            if left is None and "bed" not in {key[0] for key in state.zones.present}:
                left = n                 # the smaller one's leaving has come
        self.assertIsNotNone(left)
        self.assertFalse(state.routines.seen_up)
        self.assertIn("morning", state.routines.open)

    def two_beds(self, routines, at):
        from datetime import datetime
        from s2i_hub.settings import DEFAULTS, merged
        from s2i_hub.state import GatewayState
        from tests.test_state import targets
        outer = {**self.BED, "id": "outer", "x0": -1.5, "x1": 1.5, "y0": 1.0, "y1": 3.0}
        state = GatewayState("gw-1", "gateway", "x", [self.BED, outer], merged(DEFAULTS, {"routines": routines}))
        state.connection(True, 0)
        t0 = int(at.timestamp() * 1000)

        def frame(n, people):
            packet = {**targets(seq=n, frame=n), "gateway_uptime_ms": 1000 + n * 100, "targets": people}
            state.packet(packet, t0 + n * 100)
            if n % 10 == 0:
                state.tick(t0 + n * 100)
        return state, frame

    def test_out_of_one_of_two_beds_at_night_is_still_in_bed(self):
        """Codex's review 26A: in both at 22:00, then in the larger alone: the night's time in bed ended, 0 min, up
        at 22:00."""
        from datetime import datetime
        state, frame = self.two_beds({"night_on": True}, datetime(2026, 11, 24, 22, 0, 0))
        for n in range(1, 21):
            frame(n, [{"id": 1, "x_mm": 0, "y_mm": 2000}])
        for n in range(21, 600):
            frame(n, [{"id": 1, "x_mm": 1300, "y_mm": 2700}])
        self.assertNotIn("bed", {key[0] for key in state.zones.present}, "out of the smaller")
        self.assertIsNotNone(state.routines.in_bed_ms, "still in bed, in the larger")
        self.assertIsNone(state.routines.night["up_at"])

    def test_a_new_track_in_the_larger_bed_is_not_being_up(self):
        """Codex's review 26A: out of the smaller, the track handed over in the larger to a new one, not yet held by
        it when the morning looked: up, and no reminder."""
        from datetime import datetime
        state, frame = self.two_beds({"morning_on": True, "morning_by": "10:00"}, datetime(2026, 11, 24, 9, 59, 0))
        for n in range(1, 401):          # in both, to 09:59:40
            frame(n, [{"id": 1, "x_mm": 0, "y_mm": 2000}])
        for n in range(401, 409):        # in the larger alone, out of the smaller
            frame(n, [{"id": 1, "x_mm": 1300, "y_mm": 2700}])
        for n in range(409, 419):        # unseen: the larger one's hold on it runs out at 09:59:41.9
            frame(n, [])
        for n in range(419, 1000):       # the same place, another track, not yet held by it at the 09:59:42 look
            frame(n, [{"id": 2, "x_mm": 1300, "y_mm": 2700}])
        self.assertFalse(state.routines.seen_up)
        self.assertIn("morning", state.routines.open)

    def test_out_of_both_of_two_beds_is_up(self):
        from datetime import datetime
        state, frame = self.two_beds({"morning_on": True, "morning_by": "10:00"}, datetime(2026, 11, 24, 9, 59, 0))
        for n in range(1, 401):
            frame(n, [{"id": 1, "x_mm": 0, "y_mm": 2000}])
        for n in range(401, 1000):       # out of both, about the room
            frame(n, [{"id": 1, "x_mm": 2500, "y_mm": 4000}])
        self.assertTrue(state.routines.seen_up)
        self.assertNotIn("morning", state.routines.open)

    def zoned(self, zones, routines, at):
        from s2i_hub.settings import DEFAULTS, merged
        from s2i_hub.state import GatewayState
        from tests.test_state import targets
        state = GatewayState("gw-1", "gateway", "x", zones, merged(DEFAULTS, {"routines": routines}))
        state.connection(True, 0)
        t0 = int(at.timestamp() * 1000)

        def frame(n, people):
            packet = {**targets(seq=n, frame=n), "gateway_uptime_ms": 1000 + n * 100, "targets": people}
            notes = state.packet(packet, t0 + n * 100)
            if n % 10 == 0:
                notes = notes + state.tick(t0 + n * 100)
            return notes
        return state, frame

    def night_of_two(self, lost_at, other_out_at, found=None):
        """The resident in the first bed from 22:00, someone else walking into the other at 22:05; the resident lost in
        theirs at frame lost_at (seen no more), the other walking out of theirs from other_out_at (out of its edge 7
        frames on) and out of sight 3 s later. found: (from, to), someone walking into the first bed from frame from,
        and out of it from to. Returns the state, the bed areas' leaving notes by frame, and the frames the night path
        was lit in."""
        from datetime import datetime
        other = {**self.BED, "id": "other", "x0": 2.0, "x1": 3.5, "y0": 3.0, "y1": 4.0}
        state, frame = self.zoned([self.BED, other], {"night_on": True}, datetime(2026, 11, 24, 22, 0, 0))
        left, lit = {}, []
        for n in range(1, 8000):
            people = []
            if n < lost_at:
                people.append({"id": 1, "x_mm": 0, "y_mm": 2000})
            if 3000 <= n < other_out_at:   # walks in: one appearing where they lie is taken for a ghost
                people.append({"id": 2, "x_mm": 2700, "y_mm": 6000 - min(n - 3000, 25) * 100})
            elif other_out_at <= n < other_out_at + 30:
                people.append({"id": 2, "x_mm": 2700, "y_mm": 3500 + min(n - other_out_at, 25) * 100})
            if found and found[0] <= n < found[1] + 30:
                y = 4500 - min(n - found[0], 25) * 100 if n < found[1] else 2000 + min(n - found[1], 25) * 100
                people.append({"id": 3, "x_mm": 0, "y_mm": y})
            notes = frame(n, people)
            outs = [(d["track"], d["lost"]) for k, d in notes if k == "zone.left" and d.get("kind") == "bed"]
            if outs:
                left[n] = outs
            if any(k == "service.light" and d.get("on") for k, d in notes):
                lit.append(n)
        return state, left, lit

    def test_someone_else_out_of_another_bed_leaves_the_resident_in_theirs(self):
        """Codex's review 27A: the resident in one bed all night, someone else into another at 22:05 and out at 22:10:
        the room's night in bed ended then, 10 min."""
        from datetime import datetime
        other = {**self.BED, "id": "other", "x0": 2.0, "x1": 3.5, "y0": 3.0, "y1": 4.0}
        state, frame = self.zoned([self.BED, other], {"night_on": True}, datetime(2026, 11, 24, 22, 0, 0))
        resident = {"id": 1, "x_mm": 0, "y_mm": 2000}
        for n in range(1, 3000):        # to 22:05
            frame(n, [resident])
        for k, n in enumerate(range(3000, 6000)):   # someone walks into the other bed at 22:05, stays to 22:10
            frame(n, [resident, {"id": 2, "x_mm": 2700, "y_mm": 6000 - min(k, 25) * 100}])
        for k, n in enumerate(range(6000, 6400)):   # and walks out of it, about the room
            frame(n, [resident, {"id": 2, "x_mm": 2700, "y_mm": 3500 + min(k, 25) * 100}])
        self.assertNotIn(("other", 2), state.zones.present, "out of the other bed")
        self.assertIsNotNone(state.routines.in_bed_ms, "the resident is still in bed")
        self.assertIsNone(state.routines.night["up_at"])

    def test_by_the_bed_held_by_a_walkway_first_is_not_being_up(self):
        """Codex's review 27A: a walkway drawn over the bed's edge held someone at 09:59:59.6, the bed only at
        10:00:00.2: at 10:00 they were up, though in the bed's area, and no reminder."""
        from datetime import datetime
        path = {"id": "path", "name": "Walkway", "kind": "path", "x0": 0.8, "x1": 3.0, "y0": 1.5, "y1": 2.5}
        state, frame = self.zoned([self.BED, path], {"morning_on": True, "morning_by": "10:00"},
                                  datetime(2026, 11, 24, 9, 59, 59))
        for n in range(1, 400):
            at_x = 1100 if n < 9 else 950   # 10 cm off the bed's edge, then in it, the walkway first to hold them
            frame(n, [{"id": 1, "x_mm": at_x, "y_mm": 2000}] if n >= 3 else [])
        self.assertFalse(state.routines.seen_up)
        self.assertIn("morning", state.routines.open)

    def test_out_of_another_bed_in_the_frame_the_resident_is_lost_in_theirs_is_not_up(self):
        """Codex's review 28A: at 22:10:06, in one frame, the resident lost in their bed and someone else out of the
        other: the rules heard the second as the last one out, and the night in bed was 10 minutes, up at 22:10."""
        state, left, _ = self.night_of_two(lost_at=6007, other_out_at=6000)
        self.assertEqual(sorted(left.get(6017, [])), [(1, True), (2, False)], f"both out in one frame: {left}")
        self.assertIsNotNone(state.routines.in_bed_ms, "the resident is still taken to be in bed")
        self.assertIsNone(state.routines.night["up_at"])

    def test_out_of_another_bed_after_the_resident_was_lost_in_theirs_is_not_up(self):
        """The same a little apart: the resident lost in their bed at 22:10, the other out of theirs at 22:10:30."""
        state, left, _ = self.night_of_two(lost_at=6000, other_out_at=6300)
        self.assertEqual((left.get(6010), left.get(6317)), ([(1, True)], [(2, False)]), left)
        self.assertIsNotNone(state.routines.in_bed_ms)
        self.assertIsNone(state.routines.night["up_at"])

    def test_someone_in_the_bed_the_resident_was_lost_in_and_out_of_it_is_up(self):
        """Lost in bed, then someone into that bed and, the other bed empty by then, out of it: up then."""
        state, left, _ = self.night_of_two(lost_at=6000, other_out_at=6200, found=(6100, 6400))
        self.assertIn((3, False), left.get(6416, []) + left.get(6417, []), left)
        self.assertIsNone(state.routines.in_bed_ms)
        self.assertIsNotNone(state.routines.night["up_at"])

    def test_someone_else_out_of_bed_at_night_has_the_path_lit(self):
        """Review of 11/23: with the beds as one for the room, someone out of the other bed at 22:10, the resident still
        in theirs, got up in the dark: the night path is each one's way out of bed."""
        state, left, lit = self.night_of_two(lost_at=8000, other_out_at=6000)
        self.assertEqual(left.get(6017), [(2, False)])
        self.assertEqual(lit, [6017])
        self.assertIsNotNone(state.routines.in_bed_ms, "and the resident's night in bed goes on")

    def test_into_the_far_end_of_a_bed_drawn_over_the_residents_is_not_the_resident_found(self):
        """Codex's review 29A: the resident lost in their bed at x=-0.8 m; the visitor, in a third bed, into the far end
        of one drawn 20 cm over the resident's, at x=2.45 m, and out of both: the night in bed ended at 22:10."""
        from datetime import datetime
        far = {**self.BED, "id": "far", "name": "Far bed", "x0": 0.8, "x1": 2.6}   # 20 cm over the resident's
        third = {**self.BED, "id": "third", "name": "Third bed", "x0": 2.0, "x1": 3.5, "y0": 3.0, "y1": 4.0}
        state, frame = self.zoned([self.BED, far, third], {"night_on": True}, datetime(2026, 11, 24, 22, 0, 0))
        held, left = set(), {}
        for n in range(1, 7000):
            people = [{"id": 1, "x_mm": -800, "y_mm": 2000}] if n < 6000 else []   # lost in bed at 22:10
            if 3000 <= n < 6100:                                                     # walks into the third bed
                people.append({"id": 2, "x_mm": 2700, "y_mm": 6000 - min(n - 3000, 25) * 100})
            elif 6100 <= n < 6400:                                                   # and into the far end of the other
                k = min(n - 6100, 12)
                people.append({"id": 2, "x_mm": 2700 - k * 250 // 12, "y_mm": 3500 - k * 100})
            elif 6400 <= n < 6440:                                                   # and out of it, east, out of sight
                people.append({"id": 2, "x_mm": 2450 + (n - 6400) * 100, "y_mm": 2300})
            for kind, detail in frame(n, people):
                if kind in ("zone.entered", "zone.left") and detail.get("kind") == "bed":
                    (held.add if kind == "zone.entered" else left.setdefault(n, []).append)((detail["zone"], detail["track"]))
        self.assertIn(("far", 2), held, "the visitor in the far end of the bed over the resident's")
        self.assertTrue(any(("far", 2) in outs for outs in left.values()), left)
        self.assertIsNotNone(state.routines.in_bed_ms, "the resident is still taken to be in bed")
        self.assertIsNone(state.routines.night["up_at"])

    def test_by_the_bed_held_by_a_walkway_first_and_then_unseen_is_not_up(self):
        """Codex's review 29A: the walkway over the bed's edge held them first, the bed was still to; then 1.5 s of
        frames with nobody in them, and back where they were: up, and no reminder at 10:00."""
        from datetime import datetime
        path = {"id": "path", "name": "Walkway", "kind": "path", "x0": 0.8, "x1": 3.0, "y0": 1.5, "y1": 2.5}
        state, frame = self.zoned([self.BED, path], {"morning_on": True, "morning_by": "10:00"},
                                  datetime(2026, 11, 24, 9, 59, 59))
        for n in range(1, 400):
            if n < 3 or 11 <= n < 26:
                people = []                                       # not yet, then unseen 1.5 s
            else:
                people = [{"id": 1, "x_mm": 1100 if n < 9 else 950, "y_mm": 2000}]
            frame(n, people)
        self.assertFalse(state.routines.seen_up)
        self.assertIn("morning", state.routines.open)

    def test_someone_else_into_bed_leaves_the_night_path_on_for_the_one_up(self):
        """Codex's review 29A: the resident out of bed at 22:10, the path lit; someone else into another bed 4 s later
        put it out on them. Their own way back to bed puts it out."""
        from datetime import datetime
        other = {**self.BED, "id": "other", "x0": 2.0, "x1": 3.5, "y0": 3.0, "y1": 4.0}
        state, frame = self.zoned([self.BED, other], {}, datetime(2026, 11, 24, 22, 0, 0))
        switched, on_then = [], None
        for n in range(1, 6300):
            people = []
            if n < 6000:
                people.append({"id": 1, "x_mm": 0, "y_mm": 2000})
            elif n < 6100:
                people.append({"id": 1, "x_mm": 0, "y_mm": 2000 + min(n - 6000, 13) * 100})   # up, to 3.3 m
            else:
                people.append({"id": 1, "x_mm": 0, "y_mm": 3300 - min(n - 6100, 13) * 100})   # and back to bed
            if 6020 <= n:
                people.append({"id": 2, "x_mm": 2700, "y_mm": 6000 - min(n - 6020, 25) * 100})   # into the other bed
            for kind, detail in frame(n, people):
                if kind == "service.light":
                    switched.append((n, detail["on"]))
            if n == 6090:
                on_then = state.services.light["on"]
        self.assertTrue(switched and switched[0][1], switched)
        self.assertTrue(on_then, f"still lit for the one up, after the other was in bed: {switched}")
        self.assertEqual([on for _, on in switched], [True, False], "out once they are back in bed")
        self.assertGreater(switched[1][0], 6100)

    def test_a_new_track_held_in_bed_in_the_frame_the_old_one_is_lost_is_them_found(self):
        """Codex's review 30A: in the only bed, track 1 lost and track 2, in the same place, held by the bed in the same
        frame; then track 2 out of bed for real at 22:10:12: taken for lost in bed, and no getting up."""
        from datetime import datetime
        state, frame = self.zoned([self.BED], {"night_on": True}, datetime(2026, 11, 24, 22, 0, 0))
        at = {}
        for n in range(1, 6400):
            if n < 6000:
                people = [{"id": 1, "x_mm": 0, "y_mm": 2000}]
            elif n < 6007:
                people = []                                       # unseen 0.7 s
            elif n < 6105:
                people = [{"id": 2, "x_mm": 0, "y_mm": 2000}]     # a new number where they were
            else:
                people = [{"id": 2, "x_mm": 0, "y_mm": 2000 + min(n - 6105, 20) * 100}]   # and out of bed, to 4 m
            for kind, detail in frame(n, people):
                if kind in ("zone.entered", "zone.left") and detail.get("kind") == "bed":
                    at.setdefault(n, []).append((kind, detail["track"], detail.get("lost")))
        self.assertEqual(sorted(at.get(6010, [])), [("zone.entered", 2, None), ("zone.left", 1, True)], at)
        self.assertIn(("zone.left", 2, False), at.get(6122, []), at)
        self.assertIsNone(state.routines.in_bed_ms)
        self.assertIsNotNone(state.routines.night["up_at"], "out of bed for real, at 22:10")
        self.assertFalse(state.routines.night["left_unseen"])

    def test_a_new_track_held_in_bed_a_frame_before_the_old_one_is_lost_is_them_found(self):
        """Codex's review 32A: track 1 unseen from frame 6000, track 2 where they were from 6006, held by the bed at 6009,
        a frame before track 1's loss was said: taken for someone beside them, and its getting up for real was not."""
        from datetime import datetime
        state, frame = self.zoned([self.BED], {"night_on": True}, datetime(2026, 11, 24, 22, 0, 0))
        at = {}
        for n in range(1, 6400):
            if n < 6000:
                people = [{"id": 1, "x_mm": 0, "y_mm": 2000}]
            elif n < 6006:
                people = []
            elif n < 6105:
                people = [{"id": 2, "x_mm": 0, "y_mm": 2000}]
            else:
                people = [{"id": 2, "x_mm": 0, "y_mm": 2000 + min(n - 6105, 20) * 100}]
            for kind, detail in frame(n, people):
                if kind in ("zone.entered", "zone.left") and detail.get("kind") == "bed":
                    at.setdefault(n, []).append((kind, detail["track"], detail.get("lost")))
        self.assertEqual((at.get(6009), at.get(6010)), ([("zone.entered", 2, None)], [("zone.left", 1, True)]), at)
        self.assertIsNone(state.routines.in_bed_ms)
        self.assertIsNotNone(state.routines.night["up_at"], "out of bed for real")
        self.assertFalse(state.routines.night["left_unseen"])

    def test_a_visitor_seen_by_the_bed_with_the_resident_and_then_in_it_is_not_them_found(self):
        """Codex's review 33A: the resident in bed at x=-0.20 m, a visitor by it at x=0.24 m, y=2.80 m, seen with them
        until the resident went unseen at 6000; the visitor into the bed at 6009, 0.44 m from where the resident was,
        and later up: taken for the resident found, and the night in bed ended at 22:10."""
        from datetime import datetime
        state, frame = self.zoned([self.BED], {"night_on": True}, datetime(2026, 11, 24, 22, 0, 0))
        for n in range(1, 6500):
            people = [{"id": 1, "x_mm": -200, "y_mm": 2200}] if n < 6000 else []
            if 100 <= n < 6006:
                people.append({"id": 2, "x_mm": 240, "y_mm": max(2800, 5000 - (n - 100) * 100)})   # walks to the bed's side
            elif 6006 <= n < 6300:
                people.append({"id": 2, "x_mm": 240, "y_mm": 2200})                               # and into it
            elif 6300 <= n < 6330:
                people.append({"id": 2, "x_mm": 240, "y_mm": 2200 + min(n - 6300, 25) * 100})    # and up, out of sight
            frame(n, people)
        self.assertIsNotNone(state.routines.in_bed_ms, "the resident is still taken to be in bed")
        self.assertIsNone(state.routines.night["up_at"])

    def test_a_visitor_missed_in_the_residents_last_frame_is_still_someone_else(self):
        """Codex's review 34A: as above, but the visitor missed in frame 5999 alone, the resident's last: the two seen
        together until then were forgotten, and the visitor into the bed was taken for the resident found."""
        from datetime import datetime
        state, frame = self.zoned([self.BED], {"night_on": True}, datetime(2026, 11, 24, 22, 0, 0))
        for n in range(1, 6500):
            people = [{"id": 1, "x_mm": -200, "y_mm": 2200}] if n < 6000 else []
            if 100 <= n < 6006 and n != 5999:
                people.append({"id": 2, "x_mm": 240, "y_mm": max(2800, 5000 - (n - 100) * 100)})
            elif 6006 <= n < 6300:
                people.append({"id": 2, "x_mm": 240, "y_mm": 2200})
            elif 6300 <= n < 6330:
                people.append({"id": 2, "x_mm": 240, "y_mm": 2200 + min(n - 6300, 25) * 100})
            frame(n, people)
        self.assertIsNotNone(state.routines.in_bed_ms, "the resident is still taken to be in bed")
        self.assertIsNone(state.routines.night["up_at"])

    def test_two_in_one_bed_a_metre_apart_are_two(self):
        """The resident lost in the bed at x=-0.5 m, the other one in it at x=0.5 m held all along and then up: the
        other is not the resident found again, and the resident's night in bed goes on."""
        from datetime import datetime
        state, frame = self.zoned([self.BED], {"night_on": True}, datetime(2026, 11, 24, 22, 0, 0))
        for n in range(1, 6500):
            people = [{"id": 1, "x_mm": -500, "y_mm": 2000}] if n < 6000 else []
            if 100 <= n < 6300:
                people.append({"id": 2, "x_mm": 500, "y_mm": 4500 - min(n - 100, 25) * 100})   # walks in, lies there
            elif 6300 <= n < 6330:
                people.append({"id": 2, "x_mm": 500, "y_mm": 2000 + min(n - 6300, 25) * 100})  # and up, out of sight
            frame(n, people)
        self.assertIsNotNone(state.routines.in_bed_ms, "the resident is still taken to be in bed")
        self.assertIsNone(state.routines.night["up_at"])

    def test_two_in_one_bed_close_together_are_two(self):
        """Codex's review 31A: the resident lost in the bed at x=-0.20 m, the other one in it at x=0.24 m, held all along:
        0.44 m away, they were taken for the resident found, and their getting up ended the night in bed at 22:10."""
        from datetime import datetime
        state, frame = self.zoned([self.BED], {"night_on": True}, datetime(2026, 11, 24, 22, 0, 0))
        for n in range(1, 6500):
            people = [{"id": 1, "x_mm": -200, "y_mm": 2000}] if n < 6000 else []
            if 100 <= n < 6300:
                people.append({"id": 2, "x_mm": 240, "y_mm": 4500 - min(n - 100, 25) * 100})   # walks in, lies there
            elif 6300 <= n < 6330:
                people.append({"id": 2, "x_mm": 240, "y_mm": 2000 + min(n - 6300, 25) * 100})  # and up, out of sight
            frame(n, people)
        self.assertIsNotNone(state.routines.in_bed_ms, "the resident is still taken to be in bed")
        self.assertIsNone(state.routines.night["up_at"])

    def radar_again(self, zones, routines, at, people_at, again_at, number_at=None, diagnostics=None, version=None):
        """A GatewayState whose radar starts again at frame again_at, its frames numbered from 1 (or by number_at), the
        gateway and its node not (both boot ids as they were): subscribed again, the radar's board reset. diagnostics:
        frame -> the radar link the gateway says then. Returns the state and every note."""
        from s2i_hub.settings import DEFAULTS, merged
        from s2i_hub.state import GatewayState
        from tests.test_state import diag, targets
        state = GatewayState("gw-1", "gateway", "x", zones, merged(DEFAULTS, {"routines": routines}))
        state.connection(True, 0)
        state.version = version   # the gateway software it says it runs, where that matters
        t0 = int(at.timestamp() * 1000)
        notes = []
        number_at = number_at or (lambda n: n if n < again_at else n - again_at + 1)
        for n in range(1, 400 if again_at < 400 else 6300):
            if diagnostics and n in diagnostics:
                link = diagnostics[n]
                notes += [(n, kind, detail) for kind, detail in state.packet(
                    {**diag(link, seq=2 * n - 1), "gateway_uptime_ms": 1000 + n * 100, "link_epoch": 1 if n < again_at else 2},
                    t0 + n * 100)]
            people = people_at(n)
            if people is None:   # no frame at all
                continue
            packet = {**targets(seq=2 * n, frame=number_at(n)), "gateway_uptime_ms": 1000 + n * 100, "targets": people}
            got = state.packet(packet, t0 + n * 100)
            if n % 10 == 0:
                got = got + state.tick(t0 + n * 100)
            notes += [(n, kind, detail) for kind, detail in got]
        return state, notes

    def test_the_radar_started_again_its_track_far_off_is_not_the_one_by_the_bed_up(self):
        """Codex's review 31A: track 1 by the bed, held by the walkway over its edge; the radar subscribed again, its
        board reset, both boot ids as they were; the new run's track 1 far across the room was taken for them up."""
        from datetime import datetime
        path = {"id": "path", "name": "Walkway", "kind": "path", "x0": 0.8, "x1": 3.0, "y0": 1.5, "y1": 2.5}

        def people_at(n):
            if n < 40:   # walks to the bed's edge, into the walkway
                return [{"id": 1, "x_mm": 1100, "y_mm": 2000 + max(0, 40 - n) * 100}] if n >= 20 else []
            if n < 45:
                return []   # the radar starting again, at 09:59:58
            return [{"id": 1, "x_mm": 3800, "y_mm": 6000 - min(n - 45, 30) * 100}]   # someone else, far off
        state, notes = self.radar_again([self.BED, path], {"morning_on": True, "morning_by": "10:00"},
                                        datetime(2026, 11, 24, 9, 59, 54), people_at, again_at=40)
        self.assertTrue(any(kind == "zone.entered" and detail.get("zone") == "path" for _, kind, detail in notes))
        # asked at 10:00; later, every bed known empty and someone up outside them, it is cleared (B-095), as before
        raised = [n for n, kind, detail in notes if kind == "routine.raised" and detail.get("what") == "morning"]
        cleared = [n for n, kind, detail in notes if kind == "routine.cleared" and detail.get("what") == "morning"]
        self.assertEqual(raised, [60], notes[:0] or raised)
        self.assertTrue(all(n > 60 for n in cleared), cleared)

    def test_the_radar_started_again_the_same_number_into_bed_is_someone_else(self):
        """Codex's review 31A: the resident out of bed, the path lit for track 1; the radar subscribed again, both boot
        ids as they were, and someone else into another bed as the new run's track 1 put it out."""
        from datetime import datetime
        other = {**self.BED, "id": "other", "x0": 2.0, "x1": 3.5, "y0": 3.0, "y1": 4.0}

        def people_at(n):
            if n < 6000:
                return [{"id": 1, "x_mm": 0, "y_mm": 2000}]
            if n < 6030:
                return [{"id": 1, "x_mm": 0, "y_mm": 2000 + min(n - 6000, 13) * 100}]   # up, the path lit
            if n < 6050:
                return []
            return [{"id": 1, "x_mm": 2700, "y_mm": 6000 - min(n - 6050, 25) * 100}]   # the new run's 1, into the other bed
        state, notes = self.radar_again([self.BED, other], {}, datetime(2026, 11, 24, 22, 0, 0), people_at, again_at=6030)
        switched = [(n, detail["on"]) for n, kind, detail in notes if kind == "service.light"]
        entered = [n for n, kind, detail in notes if kind == "zone.entered" and detail.get("zone") == "other"]
        self.assertEqual(switched[0], (6017, True), switched)
        self.assertTrue(entered and entered[0] < 6110, entered)
        self.assertEqual(switched, [(6017, True)], "still lit, to its time")

    def test_the_radar_started_again_its_first_frames_lost_is_still_a_new_run(self):
        """Codex's review 32A: the old run's last frame 49, the new run's first 44 frames never came, its first one 45:
        not taken for a new run, and the new run's track 1 into another bed put the path out."""
        from datetime import datetime
        other = {**self.BED, "id": "other", "x0": 2.0, "x1": 3.5, "y0": 3.0, "y1": 4.0}

        def people_at(n):
            if n < 6000:
                return [{"id": 1, "x_mm": 0, "y_mm": 2000}]
            if n < 6030:
                return [{"id": 1, "x_mm": 0, "y_mm": 2000 + min(n - 6000, 13) * 100}]   # up, the path lit
            if n < 6050:
                return None
            return [{"id": 1, "x_mm": 2700, "y_mm": 6000 - min(n - 6050, 25) * 100}]   # the new run's 1, into the other bed

        def number_at(n):   # the old run started at frame 5981, so 49 by 6029; the new one's first come is 45
            return n if n < 5981 else n - 5980 if n < 6030 else 45 + (n - 6050)
        state, notes = self.radar_again([self.BED, other], {}, datetime(2026, 11, 24, 22, 0, 0), people_at, again_at=6030,
                                        number_at=number_at)
        switched = [(n, detail["on"]) for n, kind, detail in notes if kind == "service.light"]
        entered = [n for n, kind, detail in notes if kind == "zone.entered" and detail.get("zone") == "other"]
        self.assertTrue(entered and entered[0] < 6110, entered)
        self.assertEqual(switched, [(6017, True)], "still lit, to its time")

    def test_the_radar_subscribed_again_after_a_gap_numbered_on_is_a_new_run(self):
        """The gateway says the radar's link went and came back, no frames meanwhile, and the next frame numbered on from
        the last: a new run all the same, by the link."""
        from datetime import datetime
        other = {**self.BED, "id": "other", "x0": 2.0, "x1": 3.5, "y0": 3.0, "y1": 4.0}

        def people_at(n):
            if n < 6000:
                return [{"id": 1, "x_mm": 0, "y_mm": 2000}]
            if n < 6030:
                return [{"id": 1, "x_mm": 0, "y_mm": 2000 + min(n - 6000, 13) * 100}]
            if n < 6090:
                return None   # no frames: the link went, and came back at 6080
            return [{"id": 1, "x_mm": 2700, "y_mm": 6000 - min(n - 6090, 25) * 100}]
        state, notes = self.radar_again([self.BED, other], {}, datetime(2026, 11, 24, 22, 0, 0), people_at, again_at=6030,
                                        number_at=lambda n: n, diagnostics={10: "subscribed", 6040: "disconnected",
                                                                            6080: "subscribed"})
        switched = [(n, detail["on"]) for n, kind, detail in notes if kind == "service.light"]
        entered = [n for n, kind, detail in notes if kind == "zone.entered" and detail.get("zone") == "other"]
        self.assertTrue(entered and entered[0] < 6150, entered)
        self.assertEqual(switched, [(6017, True)], "still lit, to its time")

    def lit_through_a_new_link(self, diagnostics, again_at, number_at=lambda n: n if n < 6030 else 6030 + (n - 6050)):
        """The resident up at 22:10:01.7, the path lit; the radar's last old frame at 6029, none from 6030 to 6049, then
        frames numbered on from 6050, the new run's track 1 walking into another bed. diagnostics as radar_again."""
        from datetime import datetime
        other = {**self.BED, "id": "other", "x0": 2.0, "x1": 3.5, "y0": 3.0, "y1": 4.0}

        def people_at(n):
            if n < 6000:
                return [{"id": 1, "x_mm": 0, "y_mm": 2000}]
            if n < 6030:
                return [{"id": 1, "x_mm": 0, "y_mm": 2000 + min(n - 6000, 13) * 100}]
            if n < 6050:
                return None
            return [{"id": 1, "x_mm": 2700, "y_mm": 6000 - min(n - 6050, 25) * 100}]
        state, notes = self.radar_again([self.BED, other], {}, datetime(2026, 11, 24, 22, 0, 0), people_at,
                                        again_at=again_at, number_at=number_at, diagnostics=diagnostics)
        switched = [(n, detail["on"]) for n, kind, detail in notes if kind == "service.light"]
        entered = [n for n, kind, detail in notes if kind == "zone.entered" and detail.get("zone") == "other"]
        self.assertTrue(entered and entered[0] < 6110, entered)
        return switched

    def test_a_new_link_said_while_the_last_frame_is_fresh_is_a_new_run(self):
        """Codex's review 33A: the new link said 1.1 s after the last old frame, still fresh, subscribed both times."""
        self.assertEqual(self.lit_through_a_new_link({10: "subscribed", 6040: "subscribed"}, again_at=6040), [(6017, True)])

    def test_a_new_link_said_after_its_first_frame_is_a_new_run(self):
        """Codex's review 33A: the new link said 100 ms after the new run's first frame."""
        self.assertEqual(self.lit_through_a_new_link({10: "subscribed", 6051: "subscribed"}, again_at=6051), [(6017, True)])

    def test_the_link_gone_and_back_with_frames_fresh_is_a_new_run(self):
        """The radar's link said gone 0.5 s after the last frame, and back: its next frame is of a new run."""
        self.assertEqual(self.lit_through_a_new_link({10: "subscribed", 6034: "disconnected", 6048: "subscribed"},
                                                     again_at=10_000), [(6017, True)])

    def test_a_new_link_said_after_someone_got_into_bed_is_a_new_run_all_the_same(self):
        """Codex's review 34A: the new link said after the new run's track 1 was held by another bed: the path was out
        by then. 2 s with no frame before the new run's first is a new run already."""
        self.assertEqual(self.lit_through_a_new_link({10: "subscribed", 6080: "subscribed"}, again_at=6080), [(6017, True)])

    @unittest.expectedFailure
    def test_a_new_run_first_seen_at_the_mornings_look_is_not_the_one_by_the_bed_up(self):
        """Codex's review 34A: track 1 by the bed, held by the walkway over its edge; 2.2 s with no frame, then the new
        run's track 1 far off at the very look at 10:00, the new link said after it: taken for them up.

        Known to fail, and kept to say so: a new run whose first frames never came, numbered on from the last, and whose
        new link is said after its first frame, cannot be told from the frames the Hub has. Neither a gap nor the pace of
        the numbers tells it (the gateway stamps a frame when it sends it: Codex's reviews 35A and 36A). Gateway 0.3.21 says
        the new link ahead of its first frame, and then it is told (the test after this)."""
        from datetime import datetime
        path = {"id": "path", "name": "Walkway", "kind": "path", "x0": 0.8, "x1": 3.0, "y0": 1.5, "y1": 2.5}

        def people_at(n):
            if n < 39:   # walks to the bed's edge, into the walkway
                return [{"id": 1, "x_mm": 1100, "y_mm": 2000 + max(0, 40 - n) * 100}] if n >= 20 else []
            if n < 60:
                return None   # no frames: the radar subscribed again
            return [{"id": 1, "x_mm": 3800, "y_mm": 2000}]   # the new run's track 1, far off, at 10:00:00
        state, notes = self.radar_again([self.BED, path], {"morning_on": True, "morning_by": "10:00"},
                                        datetime(2026, 11, 24, 9, 59, 54), people_at, again_at=61,
                                        number_at=lambda n: n if n < 39 else 39 + (n - 60),   # its first frames lost
                                        diagnostics={10: "subscribed", 61: "subscribed"})
        self.assertTrue(any(kind == "zone.entered" and detail.get("zone") == "path" for _, kind, detail in notes))
        raised = [n for n, kind, detail in notes if kind == "routine.raised" and detail.get("what") == "morning"]
        self.assertEqual(raised, [60])

    def test_a_new_run_said_ahead_of_its_first_frame_as_gateway_0_3_21_does_is_not_the_one_by_the_bed_up(self):
        """The case above with gateway 0.3.21: it sends a link's numbers when the link comes up, in order ahead of the
        link's first frame (firmware/gateway/src/transport.c, B-158). The new run is known before its first frame, and
        nobody is taken for up: asked at 10:00."""
        from datetime import datetime
        path = {"id": "path", "name": "Walkway", "kind": "path", "x0": 0.8, "x1": 3.0, "y0": 1.5, "y1": 2.5}

        def people_at(n):
            if n < 39:
                return [{"id": 1, "x_mm": 1100, "y_mm": 2000 + max(0, 40 - n) * 100}] if n >= 20 else []
            if n < 60:
                return None
            return [{"id": 1, "x_mm": 3800, "y_mm": 2000}]
        state, notes = self.radar_again([self.BED, path], {"morning_on": True, "morning_by": "10:00"},
                                        datetime(2026, 11, 24, 9, 59, 54), people_at, again_at=60,
                                        number_at=lambda n: n if n < 39 else 39 + (n - 60),
                                        diagnostics={10: "subscribed", 60: "subscribed"})
        self.assertTrue(any(kind == "zone.entered" and detail.get("zone") == "path" for _, kind, detail in notes))
        raised = [n for n, kind, detail in notes if kind == "routine.raised" and detail.get("what") == "morning"]
        self.assertEqual(raised, [60])

    def test_a_pair_of_the_last_run_does_not_hide_the_resident_up_under_a_new_number(self):
        """Codex's review 37A, B-159: the last run's numbers 1 and 2 seen together; in the new run, said ahead of its
        frames, the resident in bed went from number 1 to 2 where they lay, in plain sight, and walked out of bed: kept,
        the old pair made number 2 someone else, and their getting up went unseen (in bed 18.6 s, not 8.6). Said by
        gateway 0.3.21, which says a new link ahead of its frames, the old pairs go with the old run; from older
        software, which can say it late, after pairs of the new run, they stay (Codex's review 35A)."""
        from datetime import datetime
        other = {**self.BED, "id": "other", "name": "Bed B", "x0": 2.1, "x1": 3.5}

        def people_at(n):
            if n <= 35:   # the last run: the resident in bed, someone coming up to its side
                return [{"id": 1, "x_mm": -400, "y_mm": 3300}, {"id": 2, "x_mm": 1600, "y_mm": max(3100, 4100 - n * 45)}]
            if n < 91:
                return None   # the radar starting again
            resident = {"id": 1 if n < 105 else 2, "x_mm": -200, "y_mm": min(4050, 2200 + max(0, n - 165) * 100)}
            return [resident, {"id": 3, "x_mm": 2900, "y_mm": min(4050, 2200 + max(0, n - 130) * 100)}]

        def night(version):
            state, notes = self.radar_again([self.BED, other], {"night_on": True}, datetime(2026, 11, 24, 22, 0, 0),
                                            people_at, again_at=88, number_at=lambda n: 100 + n if n <= 35 else n - 90,
                                            diagnostics={10: "subscribed", 88: "subscribed"}, version=version)
            return state.routines.night
        said_ahead = night("0.3.21")
        self.assertIsNotNone(said_ahead["up_at"], "their getting up seen")
        self.assertFalse(said_ahead["left_unseen"])
        for older in (None, "0.3.20"):
            kept = night(older)
            self.assertIsNone(kept["up_at"], older)
            self.assertTrue(kept["left_unseen"], older)

    def test_a_pair_seen_before_the_gateway_started_again_does_not_hide_the_resident_up(self):
        """Codex's review P2T, B-159: the same as above with the gateway itself started again, its first numbers ahead
        of its first frame: the new boot had no radar link to compare with, and the last boot's pair kept the
        resident's getting up unseen (in bed 18.6 s, not 8.6)."""
        from datetime import datetime
        from s2i_hub import protocol
        from s2i_hub.settings import DEFAULTS, merged
        from s2i_hub.state import GatewayState
        from tests.test_state import diag, packet, targets
        other = {**self.BED, "id": "other", "name": "Bed B", "x0": 2.1, "x1": 3.5}

        def night(pair_before):
            state = GatewayState("gw-1", "gateway", "x", [self.BED, other], merged(DEFAULTS, {"routines": {"night_on": True}}))
            t0 = int(datetime(2026, 11, 24, 22).timestamp() * 1000)
            state.connection(True, t0)
            seq = 0

            def put(n, payload):
                nonlocal seq
                seq += 1
                boot, up = (1, 50_000) if n < 88 else (2, 1000 - 8800)   # started again at frame 88
                return state.packet({**payload, "gateway_boot_id": boot, "gateway_seq": seq, "gateway_uptime_ms": up + n * 100},
                                    t0 + n * 100)
            for n in range(0, 611):
                if n in (0, 88):
                    props = dict.fromkeys(protocol.STATUS_FIELDS, 0)
                    props.update(node_boot_id=81, node_uptime_ms=1000 + n * 100, frame_ms=100)
                    put(n, {**diag("subscribed"), "link_epoch": 1})
                    put(n, packet(protocol.NODE_STATUS, source="live_radar", **props))
                if n <= 35:
                    people = [{"id": 1, "x_mm": -400, "y_mm": 3300}]
                    if pair_before:
                        people.append({"id": 2, "x_mm": 1600, "y_mm": max(3100, 4100 - n * 45)})
                    put(n, {**targets(seq=seq + 1, frame=100 + n), "targets": people})
                if n >= 91:
                    people = [{"id": 1 if n < 105 else 2, "x_mm": -200, "y_mm": min(4050, 2200 + max(0, n - 165) * 100)},
                              {"id": 3, "x_mm": 2900, "y_mm": min(4050, 2200 + max(0, n - 130) * 100)}]
                    put(n, {**targets(seq=seq + 1, frame=n - 90), "targets": people})
                if n % 10 == 0:
                    state.tick(t0 + n * 100 + 10)
            return state.routines.night
        for pair_before in (False, True):
            seen = night(pair_before)
            self.assertIsNotNone(seen["up_at"], pair_before)
            self.assertFalse(seen["left_unseen"], pair_before)

    def test_frames_missed_a_while_and_kept_pace_with_are_the_same_run(self):
        """Codex's review 35A: by the bed's edge, held by the walkway at 09:59:57.8; 2.2 s with no frames, the link
        subscribed all along; at 10:00 the same track 1, its frames numbered on as the time went by, further into the
        walkway: taken for a new run, and up was forgotten, and asked at 10:00."""
        from datetime import datetime
        path = {"id": "path", "name": "Walkway", "kind": "path", "x0": 0.8, "x1": 3.0, "y0": 1.5, "y1": 2.5}

        def people_at(n):
            if n < 78:   # walks to the bed's edge, into the walkway
                return [{"id": 1, "x_mm": 1100, "y_mm": 2000 + max(0, 60 - n) * 100}] if n >= 40 else None
            if n < 100:
                return None   # no frames for 2.2 s
            return [{"id": 1, "x_mm": 2200, "y_mm": 2000}]   # further into the walkway, outside the bed
        state, notes = self.radar_again([self.BED, path], {"morning_on": True, "morning_by": "10:00"},
                                        datetime(2026, 11, 24, 9, 59, 50), people_at, again_at=10_000, number_at=lambda n: n,
                                        diagnostics={10: "subscribed", 85: "subscribed", 95: "subscribed"})
        self.assertTrue(any(kind == "zone.entered" and detail.get("zone") == "path" for _, kind, detail in notes))
        self.assertTrue(state.routines.seen_up)
        self.assertEqual([n for n, kind, detail in notes if kind == "routine.raised" and detail.get("what") == "morning"], [])

    def test_a_new_link_said_after_its_frames_showed_the_run_keeps_what_was_seen_in_it(self):
        """Codex's review 35A: the new run shown by its frames; the resident and a visitor by the bed seen together in
        it; then its new link said, late, forgot that; the visitor missed in the resident's last frame, into the bed
        where the resident was, and up: the night in bed ended."""
        from datetime import datetime

        def people_at(n):
            if n < 1000:
                return [{"id": 1, "x_mm": -200, "y_mm": 2200}]
            if n < 1050:
                return None   # the link gone for 5 s, and back
            people = [{"id": 1, "x_mm": -200, "y_mm": 2200}] if n < 1091 else []
            if 1060 <= n < 1097 and n != 1090:
                people.append({"id": 2, "x_mm": 240, "y_mm": max(2800, 5000 - (n - 1060) * 100)})   # to the bed's side
            elif 1097 <= n < 1300:
                people.append({"id": 2, "x_mm": 240, "y_mm": 2200})                                  # into the bed
            elif 1300 <= n < 1330:
                people.append({"id": 2, "x_mm": 240, "y_mm": 2200 + min(n - 1300, 25) * 100})       # and up, away
            return people
        state, notes = self.radar_again([self.BED], {"night_on": True}, datetime(2026, 11, 24, 22, 0, 0), people_at,
                                        again_at=1090, number_at=lambda n: n if n < 1000 else 1000 + (n - 1050),
                                        diagnostics={10: "subscribed", 1090: "subscribed"})
        self.assertIsNotNone(state.routines.in_bed_ms, "the resident is still taken to be in bed")
        self.assertIsNone(state.routines.night["up_at"])

    def test_frames_sent_late_one_after_the_other_are_the_same_run(self):
        """Codex's review 36A: frames 48 and 49, the second sent 1.2 s later (the gateway stamps a frame as it sends it,
        and its sending waited): taken for a new run by their pace, and the one by the bed, up, was asked at 10:00."""
        from datetime import datetime
        path = {"id": "path", "name": "Walkway", "kind": "path", "x0": 0.8, "x1": 3.0, "y0": 1.5, "y1": 2.5}

        def people_at(n):
            if n < 88:
                return [{"id": 1, "x_mm": 1100, "y_mm": 2000 + max(0, 70 - n) * 100}] if n >= 50 else None
            if n < 100:
                return None   # sent 1.2 s late
            return [{"id": 1, "x_mm": 2200, "y_mm": 2000}]   # the same one, further into the walkway
        state, notes = self.radar_again([self.BED, path], {"morning_on": True, "morning_by": "10:00"},
                                        datetime(2026, 11, 24, 9, 59, 50), people_at, again_at=10_000,
                                        number_at=lambda n: n if n < 88 else n - 12, diagnostics={45: "subscribed"})
        self.assertTrue(state.routines.seen_up)
        self.assertEqual([n for n, kind, detail in notes if kind == "routine.raised" and detail.get("what") == "morning"], [])

    def test_a_second_new_link_soon_after_a_run_the_frames_showed_is_a_new_run_too(self):
        """Codex's review 36A: the radar's board set going again in one link (its frames back to 1) at 09:59:42; by the
        bed's edge in that run; 1.5 s later a new link, said before any of its frames came; at 10:00 its track 1 far
        off: the new link was taken for the run the frames had shown, and the one by the bed for up."""
        from datetime import datetime
        path = {"id": "path", "name": "Walkway", "kind": "path", "x0": 0.8, "x1": 3.0, "y0": 1.5, "y1": 2.5}

        def people_at(n):
            if n < 20:
                return []
            if n < 35:   # the new run (frames from 1): to the bed's edge, into the walkway
                return [{"id": 1, "x_mm": 1100, "y_mm": 2000 + max(0, 33 - n) * 100}]
            if n < 180:
                return None   # the second link: none of its first frames come
            return [{"id": 1, "x_mm": 3800, "y_mm": 2000}]   # its track 1, far off, at 10:00
        state, notes = self.radar_again([self.BED, path], {"morning_on": True, "morning_by": "10:00"},
                                        datetime(2026, 11, 24, 9, 59, 42), people_at, again_at=50,
                                        number_at=lambda n: 210 + n if n < 20 else n - 19 if n < 35 else 111 + (n - 180),
                                        diagnostics={10: "subscribed", 50: "subscribed"})
        self.assertTrue(any(kind == "zone.entered" and detail.get("zone") == "path" for _, kind, detail in notes))
        self.assertEqual([n for n, kind, detail in notes if kind == "routine.raised" and detail.get("what") == "morning"], [180])

    def test_frames_stopped_the_same_number_into_the_same_bed_leaves_the_path_lit(self):
        """Codex's review 37A: the resident out of bed A at 22:10:01.7, the path lit; no frames for 11.6 s; the new
        run's track 1, its first frames lost, numbered on, into bed A; its new link said after that: the path went out
        13 s after it was lit."""
        from datetime import datetime

        def people_at(n):
            if n < 6000:
                return [{"id": 1, "x_mm": 0, "y_mm": 2000}]
            if n < 6030:
                return [{"id": 1, "x_mm": 0, "y_mm": 2000 + min(n - 6000, 13) * 100}]   # up, the path lit
            if n < 6146:
                return None
            return [{"id": 1, "x_mm": 0, "y_mm": 4000 - min(n - 6146, 20) * 100}]   # someone into bed A
        state, notes = self.radar_again([self.BED], {}, datetime(2026, 11, 24, 22, 0, 0), people_at, again_at=6175,
                                        number_at=lambda n: n if n < 6030 else 6030 + (n - 6146),
                                        diagnostics={10: "subscribed", 6175: "subscribed"})
        switched = [(n, detail["on"]) for n, kind, detail in notes if kind == "service.light"]
        entered = [n for n, kind, detail in notes if kind == "zone.entered" and detail.get("zone") == "bed" and n > 6146]
        self.assertTrue(entered and entered[0] < 6175, entered)
        self.assertEqual(switched, [(6017, True)], "lit to its time")

    def test_a_frame_or_two_out_of_order_is_not_a_new_run(self):
        """Codex's review 32A: frame 20 and then 19, the link as it was: taken for the radar started again, and the one
        who lit the path back in bed did not put it out."""
        from datetime import datetime
        state, frame = self.zoned([self.BED], {}, datetime(2026, 11, 24, 22, 0, 0))
        forgot = []
        state.services.forget_tracks = lambda: forgot.append(True)
        from tests.test_state import targets
        t0 = int(datetime(2026, 11, 24, 22, 0, 0).timestamp() * 1000)
        for n, number in enumerate([18, 19, 20, 19, 21, 22], start=1):
            state.packet({**targets(seq=n, frame=number), "gateway_uptime_ms": 1000 + n * 100,
                          "targets": [{"id": 1, "x_mm": 0, "y_mm": 2000}]}, t0 + n * 100)
        self.assertEqual(forgot, [])
        state.packet({**targets(seq=7, frame=18), "gateway_uptime_ms": 1700, "targets": []}, t0 + 700)
        self.assertEqual(forgot, [True], "back by 4: a new run")

    def test_the_time_of_one_no_longer_known_holds_though_the_next_asks_for_less(self):
        """Codex's review 32A: held 60 s for track 1, the numbers started again; the hold set to 5 s, track 2 up at 2 s
        and back at 4 s: at 7 s the path went out, the first one's 61 s cut short."""
        from s2i_hub.services import RoomServices
        from s2i_hub.settings import DEFAULTS, merged
        settings = merged(DEFAULTS, {})
        services = RoomServices(settings)
        night = 23 * 60
        bed = {"kind": "bed", "zone": "bed", "lost": False}
        self.assertTrue(services.note("zone.left", {**bed, "track": 1}, 1000, night))
        services.forget_tracks()
        settings["night_path"]["hold_s"] = 5
        self.assertTrue(services.note("zone.left", {**bed, "track": 2}, 2000, night))
        self.assertEqual(services.note("zone.entered", {**bed, "track": 2}, 4000, night), [])
        self.assertEqual(services.tick(7000), [], "the first one's time is not up")
        self.assertTrue(services.light["on"])
        self.assertEqual([detail["on"] for _, detail in services.tick(61_000)], [False])

    def test_lit_for_someone_no_longer_known_stays_lit_to_its_time(self):
        """Codex's review 31A: lit at 1 s for track 1, the numbers started again; track 2 of the new run up at 2 s and
        back in bed at 4 s put it out, the first one's 60 s cut short."""
        from s2i_hub.services import RoomServices
        from s2i_hub.settings import DEFAULTS, merged
        services = RoomServices(merged(DEFAULTS, {}))
        night = 23 * 60
        bed = {"kind": "bed", "zone": "bed", "lost": False}
        self.assertTrue(services.note("zone.left", {**bed, "track": 1}, 1000, night))
        services.forget_tracks()
        self.assertTrue(services.note("zone.left", {**bed, "track": 2}, 2000, night))
        self.assertEqual(services.note("zone.entered", {**bed, "track": 2}, 4000, night), [], "the first one's time is not up")
        self.assertTrue(services.light["on"])
        self.assertEqual(services.tick(61_000), [], "lit by track 2 at 2 s, held to 62 s")
        self.assertEqual([detail["on"] for _, detail in services.tick(62_000)], [False])
        # and in one run, the one who lit it back in bed puts it out
        self.assertTrue(services.note("zone.left", {**bed, "track": 3}, 70_000, night))
        self.assertEqual([detail["on"] for _, detail in services.note("zone.entered", {**bed, "track": 3}, 72_000, night)], [False])

    def test_a_visitor_across_the_room_is_not_the_one_by_the_bed_up(self):
        """Codex's review 30A: the walkway over the bed's edge held the one by the bed first, the bed was still to; a
        visitor across the room, outside every bed, was taken for them up, and no reminder at 10:00."""
        from datetime import datetime
        path = {"id": "path", "name": "Walkway", "kind": "path", "x0": 0.8, "x1": 3.0, "y0": 1.5, "y1": 2.5}
        state, frame = self.zoned([self.BED, path], {"morning_on": True, "morning_by": "10:00"},
                                  datetime(2026, 11, 24, 9, 59, 55))
        for n in range(1, 400):
            people = [{"id": 2, "x_mm": 3800, "y_mm": 6000 - min(n, 40) * 100}]   # the visitor walks in, to 3.8 m, 2 m
            if n >= 23:   # walks to the bed's edge (a track appearing where it stands is taken for a ghost), then in
                people.append({"id": 1, "x_mm": 1100 if n < 49 else 950, "y_mm": 2000 + max(0, 43 - n) * 100})
            frame(n, people)
        self.assertFalse(state.routines.seen_up)
        self.assertIn("morning", state.routines.open)

    def test_after_the_gateway_starts_again_the_same_number_into_bed_is_someone_else(self):
        """Codex's review 30A: the resident out of bed, the path lit for track 1; the gateway started again, and someone
        else into another bed as the new stream's track 1 put it out."""
        from datetime import datetime
        from s2i_hub.settings import DEFAULTS, merged
        from s2i_hub.state import GatewayState
        from tests.test_state import targets
        other = {**self.BED, "id": "other", "x0": 2.0, "x1": 3.5, "y0": 3.0, "y1": 4.0}
        state = GatewayState("gw-1", "gateway", "x", [self.BED, other], merged(DEFAULTS, {}))
        state.connection(True, 0)
        t0 = int(datetime(2026, 11, 24, 22, 0, 0).timestamp() * 1000)
        switched, entered, on_after = [], [], None
        for n in range(1, 6300):
            boot, seq = (1, n) if n < 6030 else (2, n - 6029)   # the gateway starts again at 22:10:03
            if n < 6000:
                people = [{"id": 1, "x_mm": 0, "y_mm": 2000}]
            elif n < 6030:
                people = [{"id": 1, "x_mm": 0, "y_mm": 2000 + min(n - 6000, 13) * 100}]   # up, the path lit
            elif n >= 6050:   # someone else, the new stream's track 1, walks into the other bed
                people = [{"id": 1, "x_mm": 2700, "y_mm": 6000 - min(n - 6050, 25) * 100}]
            else:
                people = []
            packet = {**targets(boot=boot, seq=seq, frame=n), "gateway_uptime_ms": 1000 + seq * 100, "targets": people}
            notes = state.packet(packet, t0 + n * 100)
            if n % 10 == 0:
                notes = notes + state.tick(t0 + n * 100)
            switched += [(n, detail["on"]) for kind, detail in notes if kind == "service.light"]
            entered += [n for kind, detail in notes if kind == "zone.entered" and detail.get("zone") == "other"]
            if n == 6110:
                on_after = state.services.light["on"]
        self.assertEqual(switched[0], (6017, True), switched)
        self.assertTrue(entered and entered[0] < 6110, entered)
        self.assertTrue(on_after, f"still lit, someone else into bed under the old number: {switched}")

    def test_one_frame_back_in_the_bed_after_getting_out_is_still_up(self):
        """Codex's review 28A: out of the only bed at 09:59:51.9, its note at 09:59:52.9, and at the next look, 09:59:53.0,
        one frame of them in the bed's area: up was let go, and at 10:00 they were said not to be up."""
        from datetime import datetime
        state, frame = self.zoned([self.BED], {"morning_on": True, "morning_by": "10:00"}, datetime(2026, 11, 24, 9, 59, 40))
        left_at = None
        for n in range(1, 400):
            in_bed = {"id": 1, "x_mm": 0, "y_mm": 2000}
            people = [in_bed] if n < 119 or n == 130 else [{"id": 1, "x_mm": 0, "y_mm": 3000}] if n < 150 else []
            notes = frame(n, people)
            if any(k == "zone.left" and d.get("kind") == "bed" and not d["lost"] for k, d in notes):
                left_at = n
        self.assertEqual(left_at, 129)
        self.assertTrue(state.routines.seen_up)
        self.assertNotIn("morning", state.routines.open)

    def test_where_no_area_is_drawn_is_up(self):
        state = self.state([])
        self.frame(state, 1, 100, 2000, 1000)
        self.assertTrue(state._up_out_of_bed(1000))


class LateCallKeptToItsSetting(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.hub = Hub(Config(Path(self.folder.name)))
        self.concerns = {"gw-1": {}, "gw-2": {}}   # each room's open concerns in the Hub
        self.hub.states = {g: mock.Mock(kind="gateway", connected=True, connected_ms=1,
                                        open_concerns=lambda g=g: self.concerns[g]) for g in ("gw-1", "gw-2")}
        self.told, self.notes = [], []
        self.hub.spoken = lambda gateway, answer: self.told.append((gateway, answer)) or []
        self.hub.voice_note = lambda room, detail, text: self.notes.append((room, detail["meaning"]))
        self.service = VoiceService(self.hub, Path(self.folder.name) / "models", link=None, worker=mock.Mock())
        self.service.say, self.service.stop = mock.Mock(), mock.Mock()   # no speaker node here

    def test_with_help_at_any_time_off_a_late_call_is_told_only_if_it_was_listening(self):
        """Codex's review 18A: with "Help!" at any time off, the same call heard late went straight to staff."""
        self.hub.settings["voice"]["help_anytime"] = False
        self.assertEqual(self.service.gateway(), "gw-1")
        old = self.service.stream
        self.service.new_stream()
        self.service._heard_before(old, {"text": "救命"}, 0)
        self.assertEqual((self.told, self.notes), ([], [("gw-1", "unconfirmed_help")]))
        self.service.assistant.awake_until = 10 ** 15   # in a conversation when the stream ended
        listened = self.service.new_stream() - 1
        self.service._heard_before(listened, {"text": "救命"}, 0)
        self.assertEqual(self.told, [("gw-1", "help")])

    def test_a_late_call_goes_by_the_setting_its_stream_had(self):
        """Codex's review 19A: "Help!" at any time switched on after the stream ended let its late call through."""
        self.hub.settings["voice"]["help_anytime"] = False
        self.assertEqual(self.service.gateway(), "gw-1")
        old = self.service.stream
        self.service.new_stream()
        self.hub.settings["voice"]["help_anytime"] = True
        self.service._heard_before(old, {"text": "救命"}, 0)
        self.assertEqual(self.told, [], "as it would have been then")

    def test_another_room_does_not_take_the_conversation_with_it(self):
        """Codex's review 19A: woken in gw-1, moved to gw-2 by hand, and gw-2's "Help!" told staff unwoken."""
        self.hub.settings["voice"]["help_anytime"] = False
        self.assertEqual(self.service.gateway(), "gw-1")
        self.service.assistant.awake_until = 30_000   # woken in gw-1 (as wake() leaves it)
        self.service.assistant.confirming_ms = 0
        self.hub.settings["voice"]["gateway"] = "gw-2"
        self.assertEqual(self.service.gateway(), "gw-2")
        assistant = self.service.assistant
        self.assertEqual((assistant.awake_until, assistant.confirming_ms), (None, None))
        self.assertEqual(assistant.state(1000), "idle")

    def test_another_room_does_not_take_the_check_in_with_it(self):
        """Codex's review 20B: gw-1 asking after someone, Voice moved to gw-2, and until the next sync gw-2's "Help!"
        was gw-1's answer, told to staff with "Help!" at any time off."""
        from s2i_hub.clock import wall_ms
        self.hub.settings["voice"]["help_anytime"] = False
        self.hub.settings["voice"]["ask_on_check"] = True
        self.concerns["gw-1"] = {("still", 1, None): "check"}
        self.assertEqual(self.service.gateway(), "gw-1")
        now = wall_ms()
        self.service._follow_the_hub(now)
        assistant = self.service.assistant
        self.assertEqual(assistant.state(now), "asking")
        self.hub.settings["voice"]["gateway"] = "gw-2"
        self.assertEqual(self.service.gateway(), "gw-2")
        assistant = self.service.assistant
        self.assertEqual((assistant.state(now), assistant.concerns), ("idle", {}), "before any sync")
        asyncio.run(self.service._hear(self.service.stream, "救命", "zh", now + 1000))
        self.assertEqual(self.told, [], "not the last room's answer")

    def test_the_new_rooms_own_check_in_is_taken_up_at_once(self):
        """The same track number in both rooms: gw-2's check-in is its own, asked there, not one already asked."""
        from s2i_hub.clock import wall_ms
        self.hub.settings["voice"]["ask_on_check"] = True
        key = ("still", 1, None)
        self.concerns["gw-1"] = {key: "check"}
        self.assertEqual(self.service.gateway(), "gw-1")
        now = wall_ms()
        self.service._follow_the_hub(now)
        assistant = self.service.assistant
        assistant.asked_about.add(key)
        assistant.answered = True   # answered in gw-1
        self.concerns["gw-2"] = {key: "check"}
        self.hub.settings["voice"]["gateway"] = "gw-2"
        self.assertEqual(self.service.gateway(), "gw-2")
        assistant = self.service.assistant
        self.assertEqual(assistant.concerns, {key: "check"})
        self.assertEqual((assistant.asked_about, assistant.answered), (set(), False))
        self.assertEqual(assistant.state(now), "asking")

    def test_a_sentence_queued_before_a_change_of_room_is_heard_in_its_own(self):
        """Codex's review 21A: "Help!" heard in gw-1, idle with "Help!" at any time off, queued; Voice moved to gw-2,
        asking after someone, before it was taken up: staff told for gw-1, and gw-2's question taken as answered."""
        from s2i_hub.clock import wall_ms
        self.hub.settings["voice"]["help_anytime"] = False
        self.hub.settings["voice"]["ask_on_check"] = True
        self.concerns["gw-2"] = {("still", 1, None): "check"}

        async def go():
            self.service.loop = asyncio.get_running_loop()
            self.assertEqual(self.service.gateway(), "gw-1")
            self.service._handle(("sentence", {"text": "救命", "lang": "zh", "stream": self.service.stream}))
            self.hub.settings["voice"]["gateway"] = "gw-2"   # before the sentence is taken up
            self.assertEqual(self.service.gateway(), "gw-1", "the sentence first")
            for _ in range(20):
                await asyncio.sleep(0)
            return self.service.gateway()
        self.assertEqual(asyncio.run(go()), "gw-2", "then the change")
        self.assertEqual(self.told, [], "neither by gw-2's question nor by \"Help!\" at any time, which is off")
        assistant = self.service.assistant
        self.assertEqual((assistant.concerns, assistant.answered, assistant.state(wall_ms())),
                         ({("still", 1, None): "check"}, False, "asking"))

    def test_a_sentence_waiting_on_the_model_is_answered_in_its_own_room(self):
        """Codex's review 21A: both rooms asking; gw-1's answer waited on the model while Voice moved to gw-2, and
        gw-2's question was taken as answered too."""
        from s2i_hub.clock import wall_ms
        from s2i_hub.voice import understand as U
        self.hub.settings["voice"]["ask_on_check"] = True
        self.hub.settings["voice"]["understand_with_llm"] = True
        key = ("still", 1, None)
        self.concerns["gw-1"] = {key: "check"}
        self.concerns["gw-2"] = {key: "check"}

        async def go():
            release = asyncio.Event()

            async def llm(said, asking):
                await release.wait()
                return U.Meaning(U.HELP)
            self.service.llm = llm
            self.service.loop = asyncio.get_running_loop()
            self.assertEqual(self.service.gateway(), "gw-1")
            self.service._follow_the_hub(wall_ms())
            with mock.patch.object(U, "by_rules", return_value=U.Meaning(U.UNCLEAR)):   # for the model to place
                self.service._handle(("sentence", {"text": "我有点不对", "lang": "zh", "stream": self.service.stream}))
                for _ in range(10):
                    await asyncio.sleep(0)
                self.hub.settings["voice"]["gateway"] = "gw-2"
                self.assertEqual(self.service.gateway(), "gw-1", "while the model thinks")
                release.set()
                for _ in range(20):
                    await asyncio.sleep(0)
            return self.service.gateway()
        self.assertEqual(asyncio.run(go()), "gw-2")
        self.assertEqual(self.told, [("gw-1", "help")], "the answer for the room it was said in")
        assistant = self.service.assistant
        self.assertEqual((assistant.concerns, assistant.answered, assistant.state(wall_ms())),
                         ({key: "check"}, False, "asking"), "gw-2's question its own")

    def test_an_answer_back_after_the_room_could_wait_no_longer_is_its_own_rooms_alone(self):
        """Codex's review 22A: the model took longer than the change of room waits (20 s); its answer, back after the
        change, told staff for gw-1 and took gw-2's question as answered."""
        from s2i_hub.clock import wall_ms
        from s2i_hub.voice import service as S
        from s2i_hub.voice import understand as U
        self.hub.settings["voice"]["ask_on_check"] = True
        self.hub.settings["voice"]["understand_with_llm"] = True
        key = ("still", 1, None)
        self.concerns["gw-1"] = {key: "check"}
        self.concerns["gw-2"] = {key: "check"}

        async def go():
            release = asyncio.Event()

            async def llm(said, asking):
                await release.wait()
                return U.Meaning(U.HELP)
            self.service.llm = llm
            self.service.loop = asyncio.get_running_loop()
            self.assertEqual(self.service.gateway(), "gw-1")
            self.service._follow_the_hub(wall_ms())
            with mock.patch.object(U, "by_rules", return_value=U.Meaning(U.UNCLEAR)):
                self.service._handle(("sentence", {"text": "我有点不对", "lang": "zh", "stream": self.service.stream}))
                for _ in range(10):
                    await asyncio.sleep(0)
                self.hub.settings["voice"]["gateway"] = "gw-2"
                later = wall_ms() + S.HEARING_MOST_MS + 1
                with mock.patch.object(S, "wall_ms", lambda: later):
                    self.assertEqual(self.service.gateway(), "gw-2", "waited as long as it does")
                fresh = self.service.assistant
                self.assertEqual((fresh.concerns, fresh.answered), ({key: "check"}, False))
                self.service.say.reset_mock()
                release.set()
                for _ in range(20):
                    await asyncio.sleep(0)
            return fresh
        fresh = asyncio.run(go())
        self.assertEqual(self.told, [("gw-1", "help")], "the call for the room it was said in")
        self.assertIs(self.service.assistant, fresh)
        self.assertEqual((fresh.concerns, fresh.answered, fresh.state(wall_ms())), ({key: "check"}, False, "asking"),
                         "gw-2's question untouched")
        self.service.say.assert_not_called()   # nothing of the last room's said over the new one's speaker

    def test_the_last_rooms_assistant_says_nothing_after_the_change(self):
        from s2i_hub.clock import wall_ms
        self.assertEqual(self.service.gateway(), "gw-1")
        old = self.service.assistant
        self.hub.settings["voice"]["gateway"] = "gw-2"
        self.assertEqual(self.service.gateway(), "gw-2")
        self.service.say.reset_mock()
        old.act.say("help", "zh")
        old.act.later(1, lambda: None)
        self.service.say.assert_not_called()
        self.assertEqual(old.act.spoken("fine"), [], "idle when its stream ended: no answer for that room")
        self.assertIsNot(self.service.assistant, old)
        self.assertEqual(self.service.assistant.state(wall_ms()), "idle")

    def test_a_late_answer_tells_staff_only_by_its_streams_rules(self):
        from s2i_hub.voice import service as S
        self.hub.settings["voice"]["help_anytime"] = False
        self.assertEqual(self.service.gateway(), "gw-1")
        old = self.service.stream
        self.service.new_stream()   # ended idle, "Help!" at any time off
        token = S.HEARD_IN.set(old)
        try:
            self.assertEqual(self.service.spoken("help"), [])
        finally:
            S.HEARD_IN.reset(token)
        self.assertEqual(self.told, [])

    def test_the_last_rooms_alarm_stops_and_stays_open_in_the_hub(self):
        from s2i_hub.clock import wall_ms
        self.concerns["gw-1"] = {("still", 1, None): "alert"}
        self.assertEqual(self.service.gateway(), "gw-1")
        now = wall_ms()
        self.service._follow_the_hub(now)
        assistant = self.service.assistant
        self.assertTrue(assistant.alarm or assistant.state(now) == "alarm")
        self.service.stop.reset_mock()
        self.hub.settings["voice"]["gateway"] = "gw-2"
        self.assertEqual(self.service.gateway(), "gw-2")
        self.service.stop.assert_called()
        self.assertEqual((assistant.alarm, assistant.state(now)), (False, "idle"))
        self.assertEqual(self.concerns["gw-1"], {("still", 1, None): "alert"}, "the Hub's own is left as it is")


class LightNodeBackUnseen(unittest.TestCase):
    def test_a_light_node_connected_again_between_two_diagnostics_is_told_as_back(self):
        """B-098: restarted dark and connected again within a second, no change of link was seen, and the alarm
        light was not sent again."""
        from s2i_hub import protocol
        from s2i_hub.rooms import DEFAULT_RADAR
        from s2i_hub.settings import DEFAULTS
        from s2i_hub.state import GatewayState
        from tests.test_state import diag
        state = GatewayState("gw-1", "gateway", "x", [], DEFAULTS, {**DEFAULT_RADAR, "height": 1.63})
        state.connection(True, 0)

        def light(epoch, seq):
            return {**diag("subscribed", seq=seq, role="light"), "link_epoch": epoch}
        notes = state.packet(light(3, 1), 1000)
        self.assertIn(("light.link", {"link": "subscribed", "mtu": 247}), notes)
        self.assertNotIn("light.link", [kind for kind, _ in state.packet(light(3, 2), 2000)], "the same connection")
        again = [detail for kind, detail in state.packet(light(4, 3), 3000) if kind == "light.link"]
        self.assertEqual(again, [{"link": "subscribed", "mtu": 247, "again": True}])

    def test_the_strip_is_sent_again_when_told_so(self):
        from s2i_hub.lights import LightDirector
        from s2i_hub.settings import DEFAULTS
        sent = []
        director = LightDirector(DEFAULTS, lambda: {"lights": []}, sent.append)
        director.note("light.link", {"link": "subscribed"}, 0)
        director.shown = ("alarm", None)
        director.note("light.link", {"link": "subscribed", "again": True}, 1000)
        self.assertIsNone(director.shown, "taken as dark, to be sent again")


class LessOnTheLoop(unittest.TestCase):
    def test_an_image_unchanged_is_not_hashed_again(self):
        """B-107: every look at the images hashed all of them."""
        import os
        from s2i_hub import ota
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "zephyr.signed.bin"
            path.write_bytes(b"not an image")
            with mock.patch.object(ota, "read_image", wraps=ota.read_image) as read:
                first = ota.read_image_kept(path)
                again = ota.read_image_kept(path)
                self.assertEqual(read.call_count, 1)
                self.assertEqual(first, again)
                path.write_bytes(b"another, longer file")
                os.utime(path, ns=(path.stat().st_mtime_ns + 10**9,) * 2)
                ota.read_image_kept(path)
                self.assertEqual(read.call_count, 2, "read again once it changed")

    def test_history_writes_through_at_checkpoints(self):
        from s2i_hub.store import Timeline
        with tempfile.TemporaryDirectory() as folder:
            timeline = Timeline(Path(folder) / "hub.db")
            try:
                self.assertEqual(timeline.db.execute("PRAGMA synchronous").fetchone()[0], 1)   # NORMAL
            finally:
                timeline.db.close()


class IncidentsOffTheLoop(unittest.TestCase):
    """B-107: the incident list read and went over up to 20 000 of a room's events on the Hub's loop."""

    def setUp(self):
        from s2i_hub import api, clock
        from s2i_hub.rooms import DEFAULT_RADAR
        from s2i_hub.state import GatewayState
        from s2i_hub.store import Timeline
        from tests.test_notes_isolated import hub_in
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.hub = hub_in(self.folder.name)
        self.hub.timeline = Timeline(Path(self.folder.name) / "hub.db")
        self.addCleanup(self.hub.timeline.db.close)
        for name, kind in (("gw-1", "gateway"), ("practice", "simulator")):
            self.hub.states[name] = GatewayState(name, kind, "x", [], self.hub.settings.values,
                                                 {**DEFAULT_RADAR, "height": 1.63})
        self.now = clock.wall_ms()
        app = api.create_app(self.hub)
        self.listing = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/api/incidents")

    def test_a_room_kept_in_sqlite_is_read_in_another_thread(self):
        from s2i_hub.incidents import KINDS
        timeline = self.hub.timeline
        timeline.add("hub", "hub.started", {}, self.now - 3_600_000, persist=True)
        timeline.add("gw-1", "care.alert", {"track": 1, "still_s": 120}, self.now - 60_000, persist=True)
        loop_thread, read_in = threading.current_thread(), []
        apart = timeline.read_apart

        def watched(*args):
            read_in.append(threading.current_thread())
            return apart(*args)
        with mock.patch.object(timeline, "read_apart", watched), \
                mock.patch.object(timeline, "history", side_effect=AssertionError("read on the loop")):
            listed = asyncio.run(self.listing(gateway="gw-1", days=7))
        self.assertEqual(len(listed), 1)
        self.assertEqual(len(read_in), 2, "the room's events and the Hub's starts")
        self.assertTrue(all(thread is not loop_thread for thread in read_in))
        self.assertEqual([e["kind"] for e in timeline.read_apart("gw-1", KINDS, 10)], ["care.alert"])

    def test_only_the_days_asked_for_are_read(self):
        timeline = self.hub.timeline
        for i in range(50):
            timeline.add("gw-1", "care.check", {"track": i}, self.now - 30 * 86_400_000 - i, persist=True)
        timeline.add("gw-1", "care.alert", {"track": 99, "still_s": 120}, self.now - 60_000, persist=True)
        from s2i_hub.incidents import KINDS
        self.assertEqual(len(timeline.read_apart("gw-1", KINDS, 20_000, self.now - 7 * 86_400_000)), 1)
        with mock.patch.object(timeline, "history", side_effect=AssertionError("read on the loop")):
            self.assertEqual(len(asyncio.run(self.listing(gateway="gw-1", days=7))), 1)

    def test_nothing_in_the_days_reads_nothing_old_on_the_loop(self):
        timeline = self.hub.timeline
        timeline.add("gw-1", "care.alert", {"track": 1, "still_s": 120}, self.now - 30 * 86_400_000, persist=True)
        with mock.patch.object(timeline, "history", side_effect=AssertionError("read on the loop")):
            self.assertEqual(asyncio.run(self.listing(gateway="gw-1", days=7)), [])

    def test_practice_is_read_from_memory(self):
        self.hub.timeline.add("practice", "care.alert", {"track": 1, "still_s": 120}, self.now - 60_000, persist=False)
        self.assertEqual(len(asyncio.run(self.listing(gateway="practice", days=7))), 1)

    def test_an_end_still_waiting_to_be_written_ends_the_alarm(self):
        """Codex's review 19B: the alarm on the disk, its end waiting to be written, and the list had it still open."""
        timeline = self.hub.timeline
        timeline.add("gw-1", "care.alert", {"track": 1, "still_s": 120}, self.now - 120_000, persist=True)
        with mock.patch.object(timeline, "_write"):   # the end does not reach the database yet
            timeline.add("gw-1", "care.cleared", {"track": 1, "reason": "up", "by": "seen"}, self.now - 60_000, persist=True)
        self.assertEqual(len(timeline.unsaved), 1)
        listed = asyncio.run(self.listing(gateway="gw-1", days=7))
        self.assertEqual(len(listed), 1)
        self.assertEqual((listed[0]["end_ms"], listed[0]["reason"]), (self.now - 60_000, "up"))

    def test_an_end_written_while_the_disk_is_read_is_not_lost_between_the_two(self):
        """Codex's review 22A: the end waiting to be written and gone from the recent entries; written after the disk
        was read and before memory was, it was in neither, and the alarm read as open."""
        import threading as T
        timeline = self.hub.timeline
        timeline.add("gw-1", "care.alert", {"track": 1, "still_s": 120}, self.now - 120_000, persist=True)
        with mock.patch.object(timeline, "_write"):   # the end does not reach the database yet
            timeline.add("gw-1", "care.cleared", {"track": 1, "reason": "up", "by": "seen"}, self.now - 60_000, persist=True)
        for i in range(600):   # practice pushes it out of the recent entries; it still waits to be written
            timeline.add("practice", "zone.entered", {"track": 1}, self.now - 30_000, persist=False)
        self.assertEqual(len(timeline.unsaved), 1)
        read, go_on = T.Event(), T.Event()
        apart = timeline.read_apart

        def slow(*args):
            rows = apart(*args)
            read.set()
            go_on.wait(5)
            return rows

        async def run():
            with mock.patch.object(timeline, "read_apart", slow):
                listing = asyncio.create_task(self.listing(gateway="gw-1", days=7))
                await asyncio.to_thread(read.wait, 5)
                timeline._write()   # the next write goes in, the end with it
                self.assertEqual(len(timeline.unsaved), 0)
                go_on.set()
                return await listing
        listed = asyncio.run(run())
        self.assertEqual(len(listed), 1)
        self.assertEqual((listed[0]["end_ms"], listed[0]["reason"]), (self.now - 60_000, "up"))

    def test_each_event_once_from_the_disk_and_memory(self):
        timeline = self.hub.timeline
        timeline.add("gw-1", "care.alert", {"track": 1, "still_s": 120}, self.now - 120_000, persist=True)
        timeline.add("gw-1", "care.cleared", {"track": 1, "reason": "up"}, self.now - 60_000, persist=True)
        listed = asyncio.run(self.listing(gateway="gw-1", days=7))   # both on the disk and in memory
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["reason"], "up")

    def test_a_write_that_failed_still_counts(self):
        timeline = self.hub.timeline
        timeline.add("gw-1", "care.check", {"track": 0}, self.now - 30 * 86_400_000, persist=True)
        with mock.patch.object(timeline, "_write"):   # this one never reaches the database
            timeline.add("gw-1", "care.alert", {"track": 1, "still_s": 120}, self.now - 60_000, persist=True)
        self.assertEqual(len(asyncio.run(self.listing(gateway="gw-1", days=7))), 1)


if __name__ == "__main__":
    unittest.main()


class PageBuild(unittest.TestCase):
    def test_the_hub_says_which_build_of_the_page_it_serves(self):
        """Review C5-22, B-132: a page kept open through an update ran its old code on the new Hub; the state says
        which build is served, and another file there is another build."""
        from fastapi.testclient import TestClient
        from s2i_hub import api
        from tests.test_notes_isolated import hub_in
        import os
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / "app.js"
            page.write_text("one", encoding="utf-8")
            first = api.web_build(folder)
            when = page.stat().st_mtime_ns
            page.write_text("two", encoding="utf-8")   # the same length, put back to the same time (Codex's review P2A)
            os.utime(page, ns=(when, when))
            self.assertNotEqual(api.web_build(folder), first)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        hub = hub_in(folder.name)
        try:
            from fastapi.testclient import TestClient
            client = TestClient(api.create_app(hub))
            self.assertEqual(hub.snapshot()["web"], api.web_build())
            # and the page itself says which build it is (Codex's review P2A)
            for path in ("/", "/index.html"):
                served = client.get(path)
                self.assertEqual(served.status_code, 200)
                self.assertIn(f'<meta name="s2i-build" content="{api.web_build()}">', served.text)
                self.assertIn("<title>", served.text)
        finally:
            hub.recorder.close()


WEB_JS = Path(__file__).resolve().parents[1] / "web"
JS = Path(__file__).resolve().parent / "js"


def run_js(harness, page):
    import json
    import subprocess
    from tests.test_care_words import runtime
    command, env = runtime()
    done = subprocess.run([*command, str(JS / harness), str(WEB_JS / page)], env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=60)
    assert done.returncode == 0, done.stderr[-600:]
    return json.loads(done.stdout)


class PagesKeptRight(unittest.TestCase):
    def setUp(self):
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")

    def test_the_voice_page_leaves_no_poll_running(self):
        """Review C5-18, B-128: Voice left before its answers came went on asking every second; opened twice, twice."""
        self.assertEqual(run_js("voice_poll.js", "voice-page.js"), {"left_early": 0, "opened_twice": 1, "closed": 0,
                         "unread": {"read_it": False, "live": 0, "said": "S²I Hub is not responding. Try again in a moment."}})

    def test_the_boards_list_puts_last_seen_in_place(self):
        """Review C5-19, B-129: every IDENTITY, 10 s apart, made the boards list again, the focus and a click lost."""
        self.assertEqual(run_js("boards_list.js", "boards-card.js"),
                         {"last_seen_only": {"rebuilt": 1, "words": "Last seen at 11000"}, "renamed": 2})

    def test_alerts_csv_cells_are_words_and_named_for_the_day_here(self):
        """Review C5-21, B-131: a name starting with = was a formula to Excel; an evening's file was named for tomorrow."""
        said = run_js("csv_cells.js", "app.js")
        self.assertEqual(said["cells"], ['"\'=1+1"', '"\'+SUM(A1)"', '"\'-2"', '"\'@x"', '"Fall, 2 ""min"""', '"Room 1"'])
        self.assertEqual(said["day"], "2026-11-23")


class PageFilesFresh(unittest.TestCase):
    def test_the_room_page_keeps_its_room_and_takes_the_last_read(self):
        """Codex's review P2B: a 503 with its error was taken for no room and the sample stood in; of two reads of the
        room answered the other way round, the older put the old room back."""
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        said = run_js("room_open.js", "room-page.js")
        self.assertEqual(said["refused"], {"read_it": False, "shown": "saved", "kept": "saved",
                                           "note": "The room could not be read from S²I Hub. Try again in a moment."})
        self.assertEqual(said["crossed"], {"shown": "new", "kept": "new"})
        self.assertEqual(said["stale_failure"], {"later": True, "earlier": None}, "stale, it says nothing (Codex's P2C)")
        self.assertEqual(said["left"], {"read_it": None, "shown": 0, "staged": 0},
                         "left, its read come after shows nothing on Home (Codex's review P2C, B-132)")
        self.assertEqual(said["left_clean"], {"told": [["B", 1]], "here": "B", "stage": "kept"},
                         "the room read is told to the app, numbered; the stage is the app's (Codex's P2D to P2F)")
        self.assertEqual(said["left_unread"], {"read_it": None, "told": [], "stage": "A"},
                         "left before its read came: nothing told (Codex's review P2E, B-132)")
        self.assertEqual(said["saved"], [["mine", 3]], "what the Hub says it saved is told, numbered (Codex's P2G)")
        self.assertEqual(said["heights"], {"told": [["tall", 2.35], [None, None], ["back", 2]], "entered": 2.35, "now": 2},
                         "a drawn room saved tells its radar; the sample room keeps the height (Codex's P2H, B-132)")
        self.assertEqual(said["read_before_save"], {"read_it": True, "editor": "B", "kept": "B", "dirty": False,
                                                    "note": "Saved."},
                         "a read asked before a save, come after it, changes nothing (Codex's review P2H, B-132)")
        self.assertEqual(said["failed_after_save"], {"read_it": True, "editor": "C", "note": "Saved."},
                         "and failing after it, 'Saved.' stays (Codex's review P2I)")
        self.assertEqual(said["app_first"], {"read_it": True, "editor": "B", "kept": "B", "height": 2.2, "previous": True},
                         "Room opened first thing, the app's read answered first: its room taken (Codex's P2I, B-132)")
        self.assertEqual(said["under_editor"], {
            "room_first": {"editor": "B", "under": "B", "height": 2.35},
            "app_first": {"editor": "B", "under": "B", "height": 2.35},
            "sample": {"editor": "sample", "under": "sample", "height": 2.1},
            "saved": {"under": "C", "height": 2.35},
        }, "under the editor, the room in it, at the height read (Codex's review P2J, B-132)")
        self.assertEqual(said["late_save"], {"rereads": 1, "under": "sample",
                                             "then": {"rereads": 1, "under": "sample", "confirmed": 3}},
                         "a save answered late sets nothing and the room is read again (Codex's review P2K, B-132)")
        self.assertEqual(said["kept_edits"], {
            "refused": {"items": ["bed"], "undo": 2, "dirty": True, "kept": "A", "rereads": 1},
            "taken": {"items": ["chair"], "undo": 4, "dirty": True, "kept": "C", "under": "C", "clean_again": True},
            "sample_refused": {"kept": "C", "items": [], "rereads": 2},
        }, "a late answer leaves the draft made since and its undo (Codex's review P2L, B-132)")
        # and opened at Room, the app's first read is asked before the page's own
        source = (WEB_JS / "app.js").read_text(encoding="utf-8")
        self.assertLess(source.index("\nloadShape();"), source.index("\nsetPage(location.hash.slice(1));"))

    def test_a_room_saved_while_changed_keeps_the_history_made_meanwhile(self):
        """Codex's review P2M, B-132: changed while the save was out and undone, the room the Hub sent back, its keys in
        another order, was still taken for changed; changed and undone while it was out, the redo was lost."""
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        self.assertEqual(run_js("room_saved.js", "room-page.js"), {
            "order": {"with_chair": {"dirty": True, "undo": 2}, "undone_clean": True},
            "redo": {"redo": 1, "after_read": 1, "dirty": False,
                     "elsewhere": {"items": 1, "redo": 0, "dirty": False}},
            "plain": {"undo": 0, "dirty": False, "height": 2.1},
        })

    def test_the_room_confirmed_is_of_the_read_asked_last(self):
        """Codex's review P2F, B-132: Room entered again and left before its read came put the room of an earlier visit
        over the newer one Home had read."""
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        self.assertEqual(run_js("shape_confirmed.js", "app.js"),
                         {"none_read": "A", "left_again": {"stage": "B", "saved": "B"}, "crossed": "C",
                          "saved_then_left": {"at_once": "D", "saved": "D", "radar": 2},
                          "new_height": {"higher": 2.35, "sample": ["sample", 2.35]},
                          "latest": {"shape": {"name": "F"}, "radar": {"height": 2.2}, "previous": True},
                          "from_room_page": {"late": False, "kept": "C", "fresh": True, "shown": "G", "height": 2.2,
                                             "on_room": "G"}})

    def test_the_areas_drafted_are_kept_and_asked_about_when_saved_over(self):
        """Review C5-11, B-080: the walls traced asked only about the Room page's draft, and an Areas draft saved after
        put the old areas back; saved again elsewhere, the Areas editor heard nothing of it."""
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        said = run_js("areas_layout.js", "app.js")
        self.assertEqual(said["trace_declined"], {"asked": ["This is saved straight away, and your unsaved changes on the "
                                                           "Areas page would hide it."], "posted": 0})
        self.assertEqual(said["trace_used"], {"asked": 1, "posted": 1, "areas_dirty": False, "room_dirty": False})
        self.assertEqual(said["draft_kept"], {"zones": ["a", "mine"], "note": True})
        self.assertEqual(said["save_asked"], {"asked": 1, "saved": 0})
        self.assertEqual(said["clean_taken"], {"zones": ["theirs"], "from": 4})
        self.assertEqual(said["crossed_reads"], {"older": None, "latest": 4, "note": True},
                         "an older read come after a newer one changes nothing (Codex's review P2E)")
        self.assertEqual(said["stated"], {"latest": 5, "asked": 1, "posted": 0},
                         "the version the Hub states is heard, and a save asks (Codex's review P2E)")
        self.assertEqual(said["refused"], {"sent_base": 5, "asked": 1, "posted": 1, "note": True},
                         "the Hub refuses a save over a newer layout; asked, declined (Codex's review P2E)")
        self.assertEqual(said["replaced"], {"asked": 1, "bases": [6]}, "saved over the version asked about, not over none")
        self.assertEqual(said["while_asked"], {"asked": 2, "bases": [6, 7]},
                         "saved again while asked: asked again (Codex's review P2F, B-080)")
        self.assertEqual(said["capped"], {"asked": 3, "posted": 3, "note": True}, "three questions in all (Codex's P2G)")
        self.assertEqual(said["unread_save"], {"posted": 0, "note": True}, "nothing read yet: not saved (Codex's P2G)")
        self.assertEqual(said["begun_unread"], {"from": True, "zones": ["one"], "note": True, "asked": 1, "posted": 0},
                         "a draft begun before the first read asks before it is saved (Codex's review P2G, B-080)")

    def test_a_layout_saved_over_a_newer_one_is_refused(self):
        """Codex's review P2E, B-080: with no version to go by, a draft from v3 was saved over v4 unasked."""
        from fastapi.testclient import TestClient
        from s2i_hub import api
        from tests.test_notes_isolated import hub_in
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        hub = hub_in(folder.name)
        try:
            client = TestClient(api.create_app(hub))
            zone = {"id": "z1", "name": "Bed", "kind": "bed", "x0": -1, "y0": 1, "x1": 1, "y1": 2}
            now = client.get("/api/rooms/default/layout").json()["version"]
            self.assertEqual(client.put("/api/rooms/default/layout", json={"zones": [zone], "base_version": now}).status_code, 200)
            stale = client.put("/api/rooms/default/layout", json={"zones": [], "base_version": now})
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(stale.json()["detail"]["version"], now + 1, "with the version saved now (Codex's P2F)")
            self.assertEqual(len(client.get("/api/rooms/default/layout").json()["zones"]), 1, "nothing saved over it")
            self.assertEqual(client.put("/api/rooms/default/layout", json={"zones": []}).status_code, 200, "left out: saved")
        finally:
            hub.recorder.close()

    def test_what_the_scene_holds_is_let_go_but_shared_pictures(self):
        """Review C5-20, B-130: the areas, the radar's view (at every move of the radar), the LED strips and the room let
        go of their shapes alone, or of nothing."""
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        import json
        import subprocess
        command, env = runtime()
        done = subprocess.run([*command, str(JS / "dispose_tree.mjs"), str(WEB_JS)], env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        self.assertEqual(json.loads(done.stdout), {"geometry": 3, "material": 4, "instanced": 1, "texture": 0})

    def test_only_the_last_opening_says_whether_the_page_was_read(self):
        """Codex's review P2C, B-082: the room read again was not registered for trying again; an older failure, come
        after the page was read, had it opened again."""
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        self.assertEqual(run_js("remember.js", "app.js"),
                         {"older_failure": None, "last_failure": "room", "stale": None, "room_read_again": "room"})

    def test_a_file_changed_in_the_same_length_at_the_same_time_is_sent_anew(self):
        """Codex's review P2B, B-132: a script changed in the same length at the same time was answered 304 to a page
        that had the old one, by its ETag."""
        import os
        from unittest import mock
        from fastapi.testclient import TestClient
        from s2i_hub import api
        from tests.test_notes_isolated import hub_in
        with tempfile.TemporaryDirectory() as web, tempfile.TemporaryDirectory() as data:
            (Path(web) / "index.html").write_text("<html><head><title>S</title></head></html>", encoding="utf-8")
            script = Path(web) / "app.js"
            script.write_text("let a = 1;", encoding="utf-8")
            hub = hub_in(data)
            try:
                with mock.patch.object(api, "WEB", Path(web)):
                    client = TestClient(api.create_app(hub))
                    first = client.get("/app.js")
                    self.assertEqual(first.headers["Cache-Control"], "no-store")
                    when = script.stat().st_mtime_ns
                    script.write_text("let b = 2;", encoding="utf-8")
                    os.utime(script, ns=(when, when))
                    again = client.get("/app.js", headers={"If-None-Match": first.headers.get("etag", "x"),
                                                           "If-Modified-Since": first.headers.get("last-modified", "x")})
                    self.assertEqual((again.status_code, again.text), (200, "let b = 2;"))
            finally:
                hub.recorder.close()


class CommandLine(unittest.TestCase):
    def test_one_live_hub_to_a_computer(self):
        """Codex's review P2T, B-045: two Hubs with other data folders and ports both took the one gateway."""
        import os
        import subprocess
        from s2i_hub.single import AlreadyRunning, hold_live
        name = f"Local\\S2I-Hub-live-test-{os.getpid()}"
        held = hold_live(name)
        self.assertTrue(held)
        code = "from s2i_hub.single import hold_live, AlreadyRunning\ntry:\n    hold_live(%r)\nexcept AlreadyRunning:\n    print('refused')" % name
        done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.stdout.strip(), "refused", done.stderr)
        with self.assertRaises(AlreadyRunning):
            hold_live(name)   # nor a second time in the same process

    def test_a_live_hub_running_starts_nothing_of_a_second(self):
        """The second is refused after its own folder and port, before anything of it starts."""
        import os
        import subprocess
        import tempfile
        from s2i_hub.single import hold_live
        name = f"Local\\S2I-Hub-live-test-{os.getpid()}-2"
        held = hold_live(name)   # noqa: F841 - the live Hub, here
        with tempfile.TemporaryDirectory() as data:
            done = subprocess.run([sys.executable, "-X", "utf8", "-m", "s2i_hub", "--port", "0", "--data-dir", data,
                                   "--gateway", "127.0.0.1:9", "--no-voice"], cwd=Path(__file__).resolve().parents[1],
                                  capture_output=True, text=True, encoding="utf-8", timeout=60,
                                  env={**os.environ, "S2I_LIVE_LOCK": name})
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        self.assertIn("connected to the room's gateway", done.stdout)
        self.assertNotIn("http://127.0.0.1", done.stdout, "nothing of the Hub was begun")

    def test_a_port_taken_starts_nothing(self):
        """Review C1-11, B-045: the Hub took its port only once it had started, a second Hub taking the gateway's one
        receiver and the speaker first."""
        import socket
        import subprocess
        import tempfile
        import time
        taken = socket.socket()
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        with tempfile.TemporaryDirectory() as data:
            began = time.monotonic()
            done = subprocess.run([sys.executable, "-X", "utf8", "-m", "s2i_hub", "--port", str(port), "--data-dir", data,
                                   "--gateway", "127.0.0.1:9", "--no-voice"], cwd=Path(__file__).resolve().parents[1],
                                  capture_output=True, text=True, encoding="utf-8", timeout=60)
            took = time.monotonic() - began
        taken.close()
        self.assertEqual(done.returncode, 4, done.stdout + done.stderr)
        self.assertIn("did not start: port", done.stdout)
        self.assertNotIn("http://127.0.0.1", done.stdout, "the Hub was not begun")
        self.assertLess(took, 30)


    def test_images_given_leave_the_default_out(self):
        """Review C1-19, B-110: --images was appended to the default, which could not be left out."""
        from s2i_hub.__main__ import PRIVATE, arguments
        self.assertEqual(arguments([]).images, [PRIVATE / "releases"])
        self.assertEqual(arguments(["--images", "a", "--images", "b"]).images, [Path("a"), Path("b")])
