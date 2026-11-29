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


@unittest.skipIf(np is None, "needs numpy (the voice environment)")
class TakeTests(unittest.TestCase):
    """A shriek is not said (11/29 at home: "还会尖叫"): a kept phrase made again, a streamed piece left quiet."""

    def worker(self, takes=(), pieces=(), speaker="vivian"):
        import contextlib
        import tempfile
        import types
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        sent = []

        class Conn:
            def send(self, message):
                sent.append(message)

        made = iter(takes)

        class Voice:
            def generate_custom_voice(self, **kw):
                return [next(made)], RATE

            def generate_custom_voice_streaming(self, **kw):
                for piece in pieces:
                    yield piece, RATE, None

        w = W.Worker(Conn(), folder.name, "full", speaker=speaker)
        w.np, w.tts = np, Voice()
        w.torch = types.SimpleNamespace(inference_mode=contextlib.nullcontext)
        w.load_tts = lambda: None
        return w, sent

    def voice(self, seconds, hz):
        """Something like a voice: a fundamental and two overtones."""
        t = np.arange(int(seconds * RATE)) / RATE
        return (.3 * np.sin(2 * np.pi * hz * t) + .15 * np.sin(4 * np.pi * hz * t)
                + .05 * np.sin(6 * np.pi * hz * t)).astype(np.float32)

    def median_and_p95(self, w, pcm):
        f0 = w.pyin_of(pcm)
        return float(np.median(f0)), float(np.percentile(f0, 95))

    def test_a_shrieking_take_is_made_again(self):
        shriek = np.concatenate([self.voice(1.0, 270), self.voice(.5, 850)])
        w, _ = self.worker([shriek, self.voice(1.5, 270)])
        median, p95 = self.median_and_p95(w, w.best_take("你还好吗", "zh"))
        self.assertLess(abs(median - 270), 20)
        self.assertLess(p95, 400, "the shriek is not kept")

    def test_a_take_in_another_voice_is_made_again(self):
        w, _ = self.worker([self.voice(1.5, 460), self.voice(1.5, 265)])
        median, _ = self.median_and_p95(w, w.best_take("灯带已经关啦", "zh"))
        self.assertLess(abs(median - 265), 20)

    def test_of_takes_all_off_the_least_off_is_kept(self):
        takes = [np.concatenate([self.voice(1.0, 270), self.voice(.5, 880)]),
                 np.concatenate([self.voice(1.2, 270), self.voice(.3, 600)]),
                 np.concatenate([self.voice(1.0, 270), self.voice(.5, 880)])]
        w, _ = self.worker(takes)
        _, p95 = self.median_and_p95(w, w.best_take("好，没问题", "zh"))
        self.assertLess(p95, 700, "the least off of three")

    def test_a_good_take_is_kept_at_once(self):
        w, _ = self.worker([self.voice(1.5, 270)])   # a second take would raise StopIteration
        self.assertTrue(w.best_take("好", "zh"))

    def test_a_streamed_shriek_is_not_said_and_the_clause_is_said_again_whole(self):
        """Review P3EG: a piece left quiet could drop a word ("not" among them); the clause is made again whole."""
        pieces = [self.voice(.6, 270) / 2.9, self.voice(.6, 860) / 2.9, self.voice(.6, 270) / 2.9]
        w, sent = self.worker([self.voice(1.0, 270)] * 3, pieces=pieces)
        w.stream_speech(1, "你还好吗？", "zh")
        said = b"".join(m[2] for m in sent if m[0] == "speech_part")
        self.assertFalse([m for m in sent if m[0] == "error"], sent)
        _, p95 = self.median_and_p95(w, said)
        self.assertLess(p95, 400, "the shriek is not said")
        self.assertGreater(len(said) / 2 / RATE, .9, "the clause is said whole")
        self.assertEqual(sent[-1][0], "speech_end")
        self.assertEqual(sent[-1][2]["shrieked"], 1)

    def test_a_streamed_clause_with_no_fit_take_gives_no_silence(self):
        """Review P3EL: all three takes again silent were sent as 1.5 s of silence."""
        pieces = [self.voice(.6, 270) / 2.9, self.voice(.6, 860) / 2.9]
        quiet = np.zeros(int(1.5 * RATE), np.float32)
        w, sent = self.worker([quiet] * 3, pieces=pieces)
        w.stream_speech(1, "你还好吗？", "zh")
        said = np.frombuffer(b"".join(m[2] for m in sent if m[0] == "speech_part"), "<i2")
        self.assertLess(len(said) / RATE, 1.0, "the silent takes are not sent")
        self.assertEqual(sent[-1][0], "speech_end")

    def test_kokoro_in_a_stream_takes_no_lock_it_holds(self):
        """Review P3EM: Kokoro inside a stream took tts_lock again, and the voice stopped for good."""
        import threading
        import types
        pieces = [self.voice(.6, 270) / 2.9, self.voice(.6, 860) / 2.9]
        quiet = np.zeros(int(1.5 * RATE), np.float32)
        w, sent = self.worker([quiet] * 3, pieces=pieces)
        (w.models / W.KOKORO_DIR).mkdir(parents=True, exist_ok=True)
        (w.models / W.KOKORO_DIR / "model.onnx").write_bytes(b"")
        voice = self.voice(1.0, 270)
        w.cpu_tts = types.SimpleNamespace(generate=lambda text, sid, speed: types.SimpleNamespace(samples=voice,
                                                                                                  sample_rate=RATE))
        run = threading.Thread(target=w.stream_speech, args=(1, "你还好吗？", "zh"), daemon=True)
        run.start()
        run.join(20)
        self.assertFalse(run.is_alive(), "the stream ended")
        self.assertEqual(sent[-1][0], "speech_end")
        said = b"".join(m[2] for m in sent if m[0] == "speech_part")
        self.assertGreater(len(said) / 2 / RATE, .9, "Kokoro said it whole")
        self.assertTrue(w.tts_lock.acquire(timeout=1), "the lock is free after")
        w.tts_lock.release()

    def test_noise_or_clicks_are_no_voice(self):
        """Review P3EN: loud enough was all that was asked, and white noise and scattered clicks passed."""
        w, _ = self.worker()
        noise = (np.random.default_rng(0).normal(0, .3, RATE).clip(-1, 1) * 32767).astype("<i2").tobytes()
        clicks = np.zeros(RATE, "<i2")
        clicks[np.random.default_rng(1).choice(RATE, 900, replace=False)] = 20000
        buzz = (np.sign(np.sin(2 * np.pi * 889 * np.arange(RATE) / RATE)) * 20000).astype("<i2")
        self.assertFalse(w.has_voice(noise))
        self.assertFalse(w.has_voice(clicks.tobytes()))
        self.assertFalse(w.has_voice(buzz.tobytes()))
        self.assertTrue(w.has_voice((self.voice(1.0, 270) * 32767).astype("<i2").tobytes()))

    def test_a_kept_phrase_with_no_voice_is_made_again(self):
        """Review P3EM: silence kept by an earlier version was read back and said."""
        w, _ = self.worker([self.voice(1.5, 270)])
        w.gpu_voice = True
        path = w.phrase_path("好的，我马上叫工作人员过来。", "zh")
        path.write_bytes(np.zeros(RATE, "<i2").tobytes())
        pcm = w.make_speech("好的，我马上叫工作人员过来。", "zh")
        self.assertTrue(w.has_voice(pcm))
        self.assertTrue(w.has_voice(path.read_bytes()), "the voiced take kept in its place")

    def test_a_take_with_no_voice_is_never_chosen_over_one_with_a_voice(self):
        """Review P3EG: a silent take scored 0 and was kept, and said as silence from then on."""
        shriek = np.concatenate([self.voice(1.0, 270), self.voice(.5, 850)])
        quiet = np.zeros(int(1.5 * RATE), np.float32)
        w, _ = self.worker([shriek, quiet, self.voice(1.5, 270)])
        median, p95 = self.median_and_p95(w, w.best_take("好的，我马上叫工作人员过来。", "zh"))
        self.assertLess(abs(median - 270), 20)
        self.assertTrue(w.take_voiced)

    def test_a_phrase_with_no_voice_in_any_take_is_not_kept(self):
        quiet = np.zeros(int(1.5 * RATE), np.float32)
        w, _ = self.worker([quiet, quiet, quiet])
        w.gpu_voice = True
        self.assertIsNone(w.make_speech("好的，我马上叫工作人员过来。", "zh"), "no silence given as said (P3EL)")
        self.assertFalse(w.take_voiced)
        self.assertFalse(w.phrase_path("好的，我马上叫工作人员过来。", "zh").exists(), "not kept to be said again")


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
class KeptPhraseTests(unittest.TestCase):
    """B-175: a kept phrase that came out as if in another voice ("好，没问题" lower and slower than the rest, 11/28) is
    made again, while nothing waits to be said, and the take nearest the voice's usual way is kept."""

    OFF = "好，没问题。"

    def setUp(self):
        import tempfile
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.sent = []
        sent = self.sent

        class Conn:
            def send(self, message):
                sent.append(message)
        self.worker = self.new_worker(Conn())
        self.texts = [f"第{i}句话，说给你听。" for i in range(9)]
        self.heard = []   # what the recogniser writes down of each take checked by its words: the words, unless set

    def new_worker(self, conn=None):
        w = W.Worker(conn, self.folder, "full", tts="1.7B", speaker="vivian")
        w.np = np
        w.recognise = lambda samples, note=True: (self.heard.pop(0) if self.heard else self.OFF, "zh")             if not note else self.fail("tidy's words were taken for the writer's sentence")
        return w

    def keep(self, text, hz, seconds=1.0, lang="zh"):
        self.worker.phrase_path(text, lang).write_bytes(pcm(tone(seconds, hz)))

    def kept_pitch(self, text, lang="zh"):
        return self.worker.pitch_of(self.worker.phrase_path(text, lang).read_bytes())

    def test_the_pitch_of_a_voice_is_found(self):
        for hz in (180.0, 250.0, 320.0):
            self.assertAlmostEqual(self.worker.pitch_of(pcm(tone(1.0, hz))) / hz, 1, delta=.03)
        self.assertIsNone(self.worker.pitch_of(pcm(np.zeros(RATE, np.float32))), "silence has no pitch")
        self.assertIsNone(self.worker.pitch_of(pcm(tone(.05))), "too short to tell")

    def test_a_phrase_is_off_when_slow_or_far_from_the_usual_pitch(self):
        w = self.worker
        self.assertAlmostEqual(w.slow_limit(self.OFF, "zh"), W.SLOW_S_PER_CHAR * 4 + 2 * W.EDGE_KEEP_S)
        self.assertEqual(w.off_voice(pcm(tone(1.0, 250)), self.OFF, "zh", 250), 0)
        self.assertEqual(w.off_voice(pcm(tone(1.0, 280)), self.OFF, "zh", 250), 0, "within the band")
        self.assertGreater(w.off_voice(pcm(tone(1.0, 330)), self.OFF, "zh", 250), 0)
        self.assertGreater(w.off_voice(pcm(tone(1.0, 200)), self.OFF, "zh", 250), 0)
        self.assertGreater(w.off_voice(pcm(tone(2.5, 250)), self.OFF, "zh", 250), 0, "slow")
        self.assertGreater(w.off_voice(pcm(tone(1.0, 330)), self.OFF, "zh", 250),
                           w.off_voice(pcm(tone(1.0, 300)), self.OFF, "zh", 250), "further is more off")

    def test_the_usual_pitch_is_the_median_and_unchecked_phrases_are_queued(self):
        for i, text in enumerate(self.texts):
            self.keep(text, 240 + 2.5 * i)
        self.keep(self.OFF, 330)
        for text in self.texts[:5]:
            self.keep(text + "!", 250, lang="en")   # fewer than PRINT_MIN: not judged
        self.worker.mark_checked(self.worker.phrase_path(self.texts[0], "zh").name)
        phrases = [(t, "zh") for t in self.texts + [self.OFF]] + [(t + "!", "en") for t in self.texts[:5]] + \
            [("never made", "zh")]
        care = (self.texts[2], "zh")   # the question after someone, say: judged by, never made again (review P3CV)
        retakable = [p for p in phrases if p != care]
        self.worker.learn_voices(phrases, retakable)
        self.assertAlmostEqual(self.worker.usual["zh"] / 252.5, 1, delta=.03, msg="from all kept phrases, care too")
        self.assertNotIn("en", self.worker.usual)
        self.assertEqual(list(self.worker.untidy), [(t, "zh") for t in self.texts[1:] + [self.OFF]
                                                    if (t, "zh") != care])
        self.worker.learn_voices(phrases, retakable)
        self.assertEqual(len(self.worker.untidy), 8, "not queued twice")

    def test_with_no_phrase_that_may_be_made_again_nothing_is_read(self):
        for i, text in enumerate(self.texts):
            self.keep(text, 245 + i)
        self.keep(self.OFF, 330)
        self.worker.learn_voices([(t, "zh") for t in self.texts + [self.OFF]], [])
        self.assertFalse(self.worker.untidy)
        self.assertNotIn("zh", self.worker.usual)

    def prepared(self, off_hz=330):
        for i, text in enumerate(self.texts):
            self.keep(text, 245 + i)
        self.keep(self.OFF, off_hz)
        phrases = [(t, "zh") for t in self.texts + [self.OFF]]
        self.worker.learn_voices(phrases, phrases)

    def takes(self, *hz):
        made = []
        takes = iter(hz)

        def synthesise(text, lang):
            made.append(text)
            return pcm(tone(1.0, next(takes)))
        self.worker.synthesise = synthesise
        return made

    def test_an_off_phrase_is_made_again_a_take_a_step_and_the_good_take_kept(self):
        self.prepared()
        made = self.takes(320, 255)
        self.worker.tidy()
        self.assertEqual(made, [self.OFF], "the phrases found fine passed at once; one take for the off one")
        self.assertEqual(self.sent, [])
        self.worker.tidy()
        self.assertEqual(made, [self.OFF, self.OFF], "the second take was near the usual pitch: no third")
        self.assertAlmostEqual(self.kept_pitch(self.OFF) / 255, 1, delta=.03)
        self.assertEqual(self.sent, [("retaken", self.OFF, "zh")])
        self.assertFalse(self.worker.untidy)
        self.assertIsNone(self.worker.retake)
        checked = self.new_worker().checked_names()
        self.assertEqual(checked, {self.worker.phrase_path(t, "zh").name for t in self.texts + [self.OFF]},
                         "kept on the disk")

    def test_with_no_better_take_the_phrase_is_kept_as_it_was(self):
        self.prepared(off_hz=320)
        before = self.worker.phrase_path(self.OFF, "zh").read_bytes()
        made = self.takes(400, 410, 420, 430)
        for _ in range(5):
            if self.worker.untidy:
                self.worker.tidy()
        self.assertEqual(len(made), W.RETAKES)
        self.assertEqual(self.worker.phrase_path(self.OFF, "zh").read_bytes(), before)
        self.assertEqual(self.sent, [])
        self.assertIn(self.worker.phrase_path(self.OFF, "zh").name, self.worker.checked_names())

    def test_a_better_take_still_off_is_kept_after_the_last_take(self):
        self.prepared(off_hz=360)
        self.takes(330, 400, 340)
        for _ in range(4):
            if self.worker.untidy:
                self.worker.tidy()
        self.assertAlmostEqual(self.kept_pitch(self.OFF) / 330, 1, delta=.03, msg="the nearest of the three")
        self.assertEqual(self.sent, [("retaken", self.OFF, "zh")])

    def test_checked_phrases_are_not_checked_again_after_a_restart(self):
        self.prepared()
        self.takes(250)
        while self.worker.untidy:
            self.worker.tidy()
        again = self.new_worker()
        phrases = [(t, "zh") for t in self.texts + [self.OFF]]
        again.learn_voices(phrases, phrases)
        self.assertFalse(again.untidy)
        self.assertNotIn("zh", again.usual, "a language all checked is not read again")

    def test_a_take_says_its_words_only_when_they_are_written_down_exactly(self):
        """Review P3CV: at 0.9 alike, "联系不上工作人员" said as "联系上工作人员" (0.99) was taken."""
        w = self.worker
        words = "好，我已经发出求助警报，但现在联系不上工作人员。"
        for heard, says in (("好我已经发出求助警报但现在联系不上工作人员", True),
                            ("好，我已经发出求助警报，但现在联系上工作人员。", False), ("好，没问题", False), ("", False)):
            self.heard = [heard]
            self.assertEqual(w.says_it(pcm(tone(1.0)), words), says, heard)
        self.heard = ["Okay, I HAVEN'T reached the staff."]
        self.assertTrue(w.says_it(pcm(tone(1.0)), "Okay, I haven't reached the staff"), "case and punctuation aside")
        self.heard = ["Okay, I have reached the staff."]
        self.assertFalse(w.says_it(pcm(tone(1.0)), "Okay, I haven't reached the staff"))

    def test_a_take_that_does_not_say_its_words_is_not_kept(self):
        """A take can drop a word: "好，没问" near the usual pitch is no better than the phrase as it was."""
        self.prepared()
        made = self.takes(250, 252, 400)
        self.heard = ["好，没问", "好没问题"]
        for _ in range(4):
            if self.worker.untidy:
                self.worker.tidy()
        self.assertEqual(len(made), 2, "the first take was not taken, so a second was made; that one said it")
        self.assertAlmostEqual(self.kept_pitch(self.OFF) / 252, 1, delta=.03)
        self.assertEqual(self.sent, [("retaken", self.OFF, "zh")])

    def test_with_every_take_garbled_the_phrase_is_kept_as_it_was(self):
        self.prepared()
        before = self.worker.phrase_path(self.OFF, "zh").read_bytes()
        self.takes(250, 251, 252)
        self.heard = ["好", "没问", "问题"]
        for _ in range(5):
            if self.worker.untidy:
                self.worker.tidy()
        self.assertEqual(self.worker.phrase_path(self.OFF, "zh").read_bytes(), before)
        self.assertEqual(self.sent, [])
        self.assertFalse(self.worker.untidy)

    def test_a_phrase_gone_meanwhile_is_passed(self):
        self.prepared()
        self.worker.phrase_path(self.OFF, "zh").unlink()
        self.takes()
        self.worker.tidy()
        self.assertFalse(self.worker.untidy)
        self.assertEqual(self.sent, [])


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
