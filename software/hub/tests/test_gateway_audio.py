"""The speaker node's sound through its gateway (11/21: "线路也要改成喇叭的声音走网关，电脑不再直接连喇叭")."""
import array
import asyncio
import math
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.hub import Config, Hub
from s2i_hub.sources.fake_gateway import FakeGateway
from s2i_hub.voice import adpcm
from s2i_hub.voice.gateway_link import MIC_ALWAYS, MIC_HEADER, MIC_OFF, MIC_RESUMED, MIC_SAMPLES, MIC_SPEECH, GatewayLink
from s2i_hub.voice.link import decode_status
from s2i_hub.voice.link import END, MIC_GAP, PCM, SOUND, SOUNDS, VOLUME

S1 = ("F0:0D:00:00:00:01", 1)


async def wait_for(condition, timeout=8):
    for _ in range(int(timeout / .05)):
        if condition():
            return
        await asyncio.sleep(.05)
    raise AssertionError("Condition not reached in time")


def tone(samples, start=0):
    return array.array("h", (int(8000 * math.sin((start + i) / 5)) for i in range(samples))).tobytes()


def mic_frame(seq, pcm, state=(0, 0), flags=0):
    data, predictor, index = adpcm.encode(pcm, *state)
    return MIC_HEADER.pack(1, seq, flags, state[0], state[1]) + data, (predictor, index)


class Coder(unittest.TestCase):
    def test_round_trip_is_close_and_frames_stand_alone(self):
        pcm = tone(MIC_SAMPLES * 2)
        data, predictor, index = adpcm.encode(pcm)
        back, _, _ = adpcm.decode(data)
        a, b = array.array("h"), array.array("h")
        a.frombytes(pcm)
        b.frombytes(back)
        error = math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)) / len(a))
        signal = math.sqrt(sum(x * x for x in a) / len(a))
        self.assertGreater(20 * math.log10(signal / error), 15, "from a standing start, speech still well over the coder's noise")
        second, _, _ = adpcm.encode(pcm[2 * MIC_SAMPLES:], *adpcm.encode(pcm[:2 * MIC_SAMPLES])[1:])
        self.assertEqual(second, data[MIC_SAMPLES // 2:], "the state carried on is the state in the next frame's header")


class ThroughTheGateway(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.fake = FakeGateway(version=(0, 3, 17), hz=20, serial="GW-A", speaker=S1)
        await self.fake.start()
        self.hub = Hub(Config(Path(self.folder.name), [f"127.0.0.1:{self.fake.port}"]))
        await self.hub.start()
        self.heard = []
        self.link = GatewayLink(self.hub, lambda: "gw-1", on_mic=lambda seq, flags, pcm, stream=None: self.heard.append((seq, flags, pcm)))
        self.hub.voice = type("Voice", (), {"link": self.link, "gateway": lambda self: "gw-1"})()
        self.link.start()
        await wait_for(lambda: self.hub.gateway_nodes.get("gw-1"))

    async def asyncTearDown(self):
        self.link.stop()
        self.hub.voice = None
        await self.hub.stop()
        await self.fake.stop()
        self.folder.cleanup()

    async def test_an_uncertified_speaker_node_is_neither_heard_nor_spoken_to(self):
        await asyncio.sleep(1.3)
        self.assertFalse(self.link.connected)
        self.assertIn("not certified", self.link.snapshot()["error"])
        self.fake.speaker_frame(mic_frame(0, tone(MIC_SAMPLES))[0])
        await asyncio.sleep(.3)
        self.assertEqual(self.heard, [])

    async def test_the_microphone_comes_up_in_100_ms_blocks_and_speech_goes_down(self):
        self.hub.certify_board("speaker:" + S1[0])
        await wait_for(lambda: self.link.connected)
        self.assertEqual(self.fake.binds.get("speaker"), (p.BIND_ONLY, [S1]))
        state, sent = (0, 0), []
        for seq in range(10):
            pcm = tone(MIC_SAMPLES, seq * MIC_SAMPLES)
            frame, state = mic_frame(seq if seq != 7 else 8, pcm, state)   # one frame lost before the 8th
            sent.append(pcm)
            self.fake.speaker_frame(frame)
        await wait_for(lambda: len(self.heard) == 2)
        self.assertEqual([(seq, flags & MIC_GAP) for seq, flags, _ in self.heard], [(0, 0), (1, MIC_GAP)])
        self.assertEqual(len(self.heard[0][2]), 2 * 5 * MIC_SAMPLES, "100 ms of 16 kHz, as over USB")
        # B-074: silence where frame 7 was lost, not the words either side run together
        self.assertEqual(self.heard[1][2][2 * 2 * MIC_SAMPLES:3 * 2 * MIC_SAMPLES], bytes(2 * MIC_SAMPLES))
        self.assertTrue(self.hub.recorder.drain())   # written by the recording thread (review P3B)
        for stream in self.hub.recorder.files.values():
            stream.flush()
        kept = "".join(path.read_text(encoding="utf-8") for path in Path(self.folder.name, "records").glob("*.jsonl"))
        self.assertIn('"kind":8', kept, "the gateway's other packets are kept")
        self.assertNotIn('"kind":9', kept, "nothing the microphone heard is recorded")
        self.assertTrue(self.link.send(VOLUME, bytes([40])))
        self.assertTrue(self.link.send(SOUND, bytes([SOUNDS["chime"], 0])))
        self.assertTrue(self.link.send(PCM, tone(2 * MIC_SAMPLES + 10)))
        self.assertTrue(self.link.send(END))
        await wait_for(lambda: len(self.fake.audio) >= 7)
        kinds = [frame[0] for frame in self.fake.audio]
        self.assertEqual(kinds, [5, 4, 3, PCM, PCM, PCM, END], "the microphone turned on at start, then in order")
        self.assertEqual(self.fake.audio[0][3], MIC_SPEECH, "sent up only while someone speaks, unless asked for all")
        self.assertTrue(all(len(frame) <= p.AUDIO_FRAME_MAX for frame in self.fake.audio))
        _, seq, predictor, index = struct.unpack_from("<BHhB", self.fake.audio[4])
        first = adpcm.encode(tone(MIC_SAMPLES))[1:]
        self.assertEqual((predictor, index), first, "each speech frame says where its coder starts")

    async def test_all_the_microphone_only_while_the_assistant_listens(self):
        self.hub.certify_board("speaker:" + S1[0])
        await wait_for(lambda: self.link.connected)
        await wait_for(lambda: len(self.fake.audio) >= 1)
        self.link.listen(True)
        self.link.listen(True)
        self.link.listen(False)
        await wait_for(lambda: len(self.fake.audio) >= 3)
        await asyncio.sleep(.2)
        modes = [frame[3] for frame in self.fake.audio if frame[0] == 5]
        self.assertEqual(modes, [MIC_SPEECH, MIC_ALWAYS, MIC_SPEECH], "sent once for each change, not every tick")
        self.link.stop()
        await wait_for(lambda: self.fake.audio[-1][0] == 5 and self.fake.audio[-1][3] == MIC_OFF)

    async def test_speech_after_a_quiet_spell_is_not_a_gap(self):
        self.hub.certify_board("speaker:" + S1[0])
        await wait_for(lambda: self.link.connected)
        state = (0, 0)
        for seq in (0, 1, 2):   # a sentence's tail, then 1.5 s the node kept to itself
            frame, state = mic_frame(seq, tone(MIC_SAMPLES), state)
            self.fake.speaker_frame(frame)
        state = (0, 0)
        for i, seq in enumerate(range(400, 405)):
            frame, state = mic_frame(seq, tone(MIC_SAMPLES), state, flags=MIC_RESUMED if i == 0 else 0)
            self.fake.speaker_frame(frame)
        await wait_for(lambda: len(self.heard) == 2)
        self.assertEqual([len(pcm) // (2 * MIC_SAMPLES) for _, _, pcm in self.heard], [3, 5],
                         "what came before goes on its own")
        self.assertEqual([flags & MIC_GAP for _, flags, _ in self.heard], [0, 0], "nothing was lost, so no gap")
        self.assertEqual(self.link.heard_gaps, 0)

    async def test_another_rooms_speaker_frames_are_not_heard(self):
        self.hub.certify_board("speaker:" + S1[0])
        await wait_for(lambda: self.link.connected)
        self.link.room = lambda: "gw-2"
        self.fake.speaker_frame(mic_frame(0, tone(MIC_SAMPLES))[0])
        await asyncio.sleep(.3)
        self.assertEqual(self.heard, [])


class Status(unittest.TestCase):
    def test_version_2_counts_what_the_node_kept_to_itself(self):
        v1 = struct.pack("<BBBBHIIIIII", 1, 0x40, 0, 50, 0, 0, 0, 0, 0, 0, 9)
        self.assertNotIn("mic_heard", decode_status(v1))
        status = decode_status(struct.pack("<BBBBHIIIIIIII", 2, 0xC0, 0, 50, 0, 0, 0, 0, 0, 0, 9, 1000, 120))
        self.assertEqual((status["mic_heard"], status["mic_sent"], status["mic_ok"]), (1000, 120, True))
        v3 = struct.pack("<BBBBHIIIIIIII", 3, 0xC0, 0, 50, 0, 0, 0, 0, 0, 0, 9, 1000, 120) + struct.pack(
            "<IBBHII8s", 0x10, 1, 2, 0, 0x2F3A1, 0x2F001, b"BT RX")
        status = decode_status(v3)
        self.assertEqual((status["reset_cause"], status["faults"]), (0x10, 1))
        self.assertEqual(status["last_fault"], {"reason": 2, "pc": "0x0002f3a1", "lr": "0x0002f001", "thread": "BT RX"})
        clean = decode_status(v3[:-24] + struct.pack("<IBBHII8s", 1, 0, 0, 0, 0, 0, b""))
        self.assertNotIn("last_fault", clean, "a start after power-on says no fault")


if __name__ == "__main__":
    unittest.main()
