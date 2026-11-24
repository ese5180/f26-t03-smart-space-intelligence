"""The voice worker's sound processing: speaking speed (WSOLA), cutting long pauses, and both for speech that comes in
pieces. These need numpy, which only the voice environment has, so the Hub's own test run skips them; run them with
  %USERPROFILE%\\.s2i\\venvs\\voice\\Scripts\\python.exe -m unittest tests.test_voice_audio"""
import threading
import time
import unittest

try:
    import numpy as np
except ImportError:   # the Hub's environment
    np = None

from s2i_hub.voice import worker as W

RATE = W.RATE


def tone(seconds, hz=220.0, level=.5):
    t = np.arange(int(seconds * RATE)) / RATE
    return (level * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def pitch(a):
    spectrum = np.abs(np.fft.rfft(a * np.hanning(len(a))))
    return np.argmax(spectrum) * RATE / len(a)


def pcm(a):
    return (np.clip(a, -1, 1) * 32767).astype("<i2").tobytes()


@unittest.skipIf(np is None, "needs numpy (the voice environment)")
class StretchTests(unittest.TestCase):
    def test_faster_and_slower_keep_the_pitch(self):
        a = tone(2.0)
        for speed in (.7, 1.3):
            y = W.Stretch(np, speed).finish(a)
            self.assertAlmostEqual(len(y) / len(a), 1 / speed, delta=.03, msg=speed)
            self.assertAlmostEqual(pitch(y[2000:-2000]), 220, delta=4, msg=speed)
            self.assertLess(np.abs(y).max(), .6, "no build-up where frames overlap")

    def test_in_pieces_the_same_as_whole(self):
        a = tone(1.5, 300) * np.linspace(.2, 1, int(1.5 * RATE)).astype(np.float32)
        whole = W.Stretch(np, 1.25).finish(a)
        s = W.Stretch(np, 1.25)
        pieces = [s.push(a[i:i + 1700]) for i in range(0, len(a), 1700)] + [s.finish()]
        joined = np.concatenate(pieces)
        self.assertEqual(len(joined), len(whole))
        self.assertLess(np.abs(joined - whole).max(), 1e-4)

    def test_normal_speed_leaves_speech_alone(self):
        speech = pcm(tone(.5))
        self.assertIs(W.stretch_pcm(np, speech, 1.0), speech)


@unittest.skipIf(np is None, "needs numpy (the voice environment)")
class PauseTests(unittest.TestCase):
    def worker(self):
        w = W.Worker.__new__(W.Worker)
        w.np = np
        return w

    def sentence(self, pause_s):
        quiet = np.zeros(int(.5 * RATE), np.float32)
        gap = np.zeros(int(pause_s * RATE), np.float32)
        return np.concatenate([quiet, tone(.8), gap, tone(.6), quiet])

    def test_long_pauses_and_the_ends_are_cut(self):
        out = np.frombuffer(self.worker().tighten(pcm(self.sentence(1.4))), "<i2")
        expected = .8 + .6 + W.PAUSE_KEEP_S + 2 * W.EDGE_KEEP_S
        self.assertAlmostEqual(len(out) / RATE, expected, delta=.05)

    def test_short_pauses_stay(self):
        out = np.frombuffer(self.worker().tighten(pcm(self.sentence(.3))), "<i2")
        self.assertAlmostEqual(len(out) / RATE, .8 + .6 + .3 + 2 * W.EDGE_KEEP_S, delta=.05)

    def test_cutting_twice_changes_nothing(self):
        w = self.worker()
        once = w.tighten(pcm(self.sentence(1.0)))
        self.assertEqual(w.tighten(once), once)

    def test_pieces_are_cut_as_a_whole_sentence_is(self):
        a = self.sentence(1.4)
        whole = self.worker().tighten(pcm(a))
        cut = W.Tightener(np)
        pieces = b"".join(cut.push(a[i:i + 9600]) for i in range(0, len(a), 9600)) + cut.finish(np.zeros(0))
        self.assertAlmostEqual(len(pieces) / 2 / RATE, len(whole) / 2 / RATE, delta=.03)


try:
    import torch
except ImportError:
    torch = None


@unittest.skipIf(np is None, "needs numpy (the voice environment)")
class StreamTests(unittest.TestCase):
    """Streamed speech against a stand-in voice whose speed changes on the way, on a stand-in clock."""

    def stream(self, rates, rehold):
        import contextlib
        import tempfile
        import types
        from unittest import mock
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        clock = [0.0]
        sent = []

        class Conn:
            def send(self, message):
                sent.append((clock[0], message))

        class Voice:
            def generate_custom_voice_streaming(self, **kw):
                for rate in rates:   # half a second of speech per piece, made at this speed
                    clock[0] += .5 / rate
                    yield np.concatenate([tone(.4), np.zeros(int(.1 * RATE), np.float32)]), RATE, None   # with a breath

        w = W.Worker(Conn(), folder.name, "full")
        w.np, w.torch = np, types.SimpleNamespace(inference_mode=contextlib.nullcontext)
        w.tts, w.stream_rate = Voice(), 2.0
        w.load_tts = lambda: None
        with mock.patch.object(W, "REHOLD_S", rehold), mock.patch.object(W.time, "perf_counter", lambda: clock[0]), \
                mock.patch.object(W.Worker, "expected_s", staticmethod(lambda text, lang: .5 * len(rates))):
            w.stream_speech(1, "x", "zh")
        playing, breaks = 0.0, 0
        for at, message in sent:
            if message[0] == "speech_part":
                breaks += bool(playing) and at > playing + .05
                playing = max(playing, at) + len(message[2]) / 2 / RATE
        return breaks

    def test_a_gpu_that_slows_on_the_way_pauses_once_rather_than_at_every_piece(self):
        """11/20: the laptop dropped to 35 W mid-sentence."""
        rates = [3] * 4 + [.4] * 12
        self.assertGreater(self.stream(rates, float("-inf")), 3, "without holding again it breaks again and again")
        self.assertLessEqual(self.stream(rates, W.REHOLD_S), 1)

    def test_a_quick_gpu_never_holds(self):
        self.assertEqual(self.stream([3] * 12, W.REHOLD_S), 0)


@unittest.skipIf(torch is None, "needs torch (the voice environment)")
class KeepWarmTests(unittest.TestCase):
    def model(self):
        layer = torch.nn.Linear(300, 200).to(torch.bfloat16)
        model = torch.nn.Sequential(layer, torch.nn.LayerNorm(200))
        model.register_buffer("table", torch.arange(5000, dtype=torch.float32))
        return model

    def test_every_weight_is_gone_over_once_and_left_as_it_was(self):
        model = self.model()
        before = [t.clone() for t in model.state_dict().values()]
        size = sum(t.numel() * t.element_size() for t in model.state_dict().values())
        self.assertEqual(W.touch_pages([model, model]), size, "shared modules once")
        for old, new in zip(before, model.state_dict().values()):
            self.assertTrue(torch.equal(old, new))

    def test_what_is_on_the_gpu_is_left_alone(self):
        model = self.model()
        model.to("meta")   # stands in for anywhere but the PC's memory
        self.assertEqual(W.touch_pages([model]), 0)

    def test_the_parked_voice_is_read_through_and_the_time_noted(self):
        class Base:
            pass
        base = Base()
        base.model = self.model()
        import tempfile
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        w = W.Worker(None, folder.name, "full")
        w.keep_warm()   # nothing parked: nothing to do
        self.assertEqual(w.warm_at, 0.0)
        w.tts_parked = base
        w.keep_warm()
        self.assertGreater(w.warm_at, 0.0)


@unittest.skipIf(np is None, "needs numpy (the voice environment)")
class VoiceprintTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.folder = tempfile.TemporaryDirectory()   # the worker makes a phrases folder where it is pointed
        self.addCleanup(self.folder.cleanup)

    def test_no_speaker_model_no_voiceprint(self):
        w = W.Worker(None, self.folder.name, "full")
        w.np = np
        self.assertIsNone(w.voiceprint(tone(1.0)))

    @unittest.skipUnless((W.Path.home() / ".s2i" / "voice-models" / W.SPEAKER_MODEL).is_file(), "speaker model not here")
    def test_a_voiceprint_is_a_unit_vector(self):
        import sherpa_onnx
        w = W.Worker(None, self.folder.name, "full")
        w.np = np
        w.speaker = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(W.Path.home() / ".s2i" / "voice-models" / W.SPEAKER_MODEL), num_threads=1))
        v = np.array(w.voiceprint(tone(1.5) + .05 * tone(1.5, 1300)))
        self.assertEqual(v.shape, (192,))
        self.assertAlmostEqual(float(np.linalg.norm(v)), 1, delta=1e-3)


@unittest.skipIf(np is None, "needs numpy (the voice environment)")
class ListenTests(unittest.TestCase):
    """What the worker tells the Hub while someone speaks, against a stand-in VAD, keyword spotter and recogniser."""

    def listen(self, events, text="", keyword=None, then=()):
        import tempfile
        import types
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        sent = []
        incoming = [("audio", pcm(tone(len(events) * W.WINDOW / RATE, level=.1))), *then, ("quit",)]

        class Conn:
            def send(self, message):
                sent.append(message)

            def recv(self):
                return incoming.pop(0)

        class Vad:   # one event, or None, for each window
            at = 0

            def __call__(self, chunk):
                self.at += 1
                return events[self.at - 1] if self.at <= len(events) else None

            def reset_states(self):
                pass

        class Spotter:
            def __init__(self, hits):
                self.hits = list(hits)

            def is_ready(self, stream):
                return bool(self.hits)

            def decode_stream(self, stream):
                pass

            def get_result(self, stream):
                return self.hits.pop(0)

            def reset_stream(self, stream):
                pass

        stream = types.SimpleNamespace(accept_waveform=lambda rate, y: None)
        w = W.Worker(Conn(), folder.name, "full")
        w.np, w.torch = np, types.SimpleNamespace(from_numpy=lambda a: a)
        w.vad, w.kws, w.stop_kws = Vad(), Spotter([keyword] if keyword else []), Spotter([])
        w.kws_stream = w.stop_stream = stream
        w.recognise = lambda speech: (text, "zh" if text else "")
        w.voiceprint = lambda speech: None
        writing = threading.Thread(target=w.writing, daemon=True)   # as main() starts it (B-121)
        writing.start()
        w.listen()
        end = time.monotonic() + 5
        while (w.to_write or w.heard) and time.monotonic() < end:
            time.sleep(.01)
        return sent

    @staticmethod
    def sentence(windows):
        return [{"start": 0}] + [None] * (windows - 2) + [{"end": windows * W.WINDOW}]   # the VAD's own sample count (B-032)

    def test_someone_speaking_is_told_at_the_start_and_at_the_end(self):
        sent = self.listen(self.sentence(30), text="今天天气怎么样")
        kinds = [m[0] for m in sent]
        self.assertEqual(kinds, ["hearing", "sentence", "hearing"])
        self.assertEqual((sent[0][1], sent[2][1]), (True, False))

    def test_its_name_with_nothing_written_down_after_it_is_the_name_alone(self):
        """Sixth review: its name, then a sentence the recogniser could make nothing of, left the Hub waiting 3 s
        before "我在呢"."""
        sent = self.listen(self.sentence(40), text="", keyword="小i")
        wakes = [m[1] for m in sent if m[0] == "wake"]
        self.assertEqual(wakes[0], {"by": "keyword", "word": "小i", "stream": 0})
        self.assertTrue(wakes[-1].get("alone"))
        self.assertEqual(sent[-1], ("hearing", False))

    def test_noise_too_short_to_write_down_still_ends(self):
        sent = self.listen(self.sentence(4))
        self.assertEqual(sent, [("hearing", True), ("hearing", False)])

    def test_speech_let_go_by_a_reset_has_ended(self):
        """The node starting to talk resets the worker: what it was hearing is over, or the Hub waits 20 s on it."""
        sent = self.listen([{"start": 0}] + [None] * 10, then=[("reset",)])
        self.assertEqual(sent, [("hearing", True), ("hearing", False)])

    def test_a_reset_with_nobody_speaking_says_nothing(self):
        self.assertEqual(self.listen([None] * 5, then=[("reset",)]), [])


@unittest.skipIf(np is None, "numpy is in the voice environment only")
class SpeakingOnTheProcessor(unittest.TestCase):
    """With no voice on the graphics card (light, or no CUDA), a sentence not made before had no voice at all; Kokoro
    now speaks it on the processor (packaging plan, section 5)."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.models = Path(folder.name)
        self.sent = []
        sent = self.sent

        class Conn:
            def send(self, message):
                sent.append(message)
        self.worker = W.Worker(Conn(), folder.name, "light")
        self.worker.np = np
        self.worker.cache.mkdir(parents=True, exist_ok=True)

    def test_with_no_kokoro_there_is_no_voice_as_before(self):
        self.assertFalse(self.worker.can_speak("zh"))
        self.worker.stream_speech(7, "您好", "zh")
        self.assertEqual(self.sent, [("speech_end", 7, {"error": "no voice in this mode"})])

    def test_with_kokoro_a_sentence_is_made_whole_sent_and_kept(self):
        from unittest import mock
        (self.models / W.KOKORO_DIR).mkdir()
        (self.models / W.KOKORO_DIR / "model.onnx").write_bytes(b"onnx")
        self.assertTrue(self.worker.can_speak("zh") and self.worker.can_speak("en"))
        self.assertFalse(self.worker.can_speak("ja"), "Kokoro speaks Chinese and English")
        made = []
        with mock.patch.object(W.Worker, "cpu_speech", lambda w, text, lang: made.append(text) or pcm(tone(1.0))):
            self.worker.stream_speech(7, "您好，需要帮助吗？", "zh")
            self.assertEqual([m[0] for m in self.sent], ["speech_part", "speech_end"])
            self.assertEqual(self.sent[-1][2].get("voice"), "kokoro")
            self.worker.stream_speech(8, "您好，需要帮助吗？", "zh")
        self.assertEqual(made, ["您好，需要帮助吗？"], "kept on the disk, not made again")
        self.assertTrue(self.worker.cpu_phrase_path("您好，需要帮助吗？", "zh").exists())

    def test_a_phrase_made_before_by_the_gpu_voice_is_taken_first(self):
        from unittest import mock
        (self.models / W.KOKORO_DIR).mkdir()
        (self.models / W.KOKORO_DIR / "model.onnx").write_bytes(b"onnx")
        self.worker.phrase_path("好的。", "zh").write_bytes(pcm(tone(.5)))
        with mock.patch.object(W.Worker, "cpu_speech", side_effect=AssertionError("made again")):
            self.assertIsNotNone(self.worker.make_speech("好的。", "zh"))

    def test_the_real_kokoro_speaks_where_it_is_on_this_computer(self):
        import os
        from pathlib import Path
        here = Path(os.environ.get("USERPROFILE", "")) / ".s2i" / "downloads" / "kokoro-v1_1" / "unpacked"
        if not (here / W.KOKORO_DIR / "model.onnx").exists():
            self.skipTest("Kokoro is not on this computer")
        worker = W.Worker(None, str(here), "light")
        worker.np = np
        speech = worker.cpu_speech("您好，我在这里。", "zh")
        self.assertGreater(len(speech) / 2 / RATE, .8)


if __name__ == "__main__":
    unittest.main()
