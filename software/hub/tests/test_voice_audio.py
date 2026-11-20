"""The voice worker's sound processing: speaking speed (WSOLA), cutting long pauses, and both for speech that comes in
pieces. These need numpy, which only the voice environment has, so the Hub's own test run skips them; run them with
  %USERPROFILE%\\.s2i\\venvs\\voice\\Scripts\\python.exe -m unittest tests.test_voice_audio"""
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


if __name__ == "__main__":
    unittest.main()
