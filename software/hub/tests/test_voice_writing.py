"""Sentences written down in a thread of their own (review of 11/23, B-121): while one is, the listening loop still
hears the wake word and "stop", answers pings, and the Hub is told someone is being heard until it has been sent.
The last test runs the listening loop itself and needs numpy, scipy and torch (the voice environment)."""
import queue
import tempfile
import threading
import time
import unittest

from s2i_hub.voice import worker as W

try:
    import numpy as np
    import scipy  # noqa: F401
    import torch
except ImportError:
    np = torch = None


class Conn:
    def __init__(self):
        self.sent, self.inbox, self.lock = [], queue.Queue(), threading.Lock()

    def send(self, message):
        with self.lock:
            self.sent.append(message)

    def recv(self):
        return self.inbox.get(timeout=10)

    def kinds(self):
        with self.lock:
            return [m[0] if m[0] != "hearing" else ("hearing", m[1]) for m in self.sent]

    def first(self, kind, timeout=5):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self.lock:
                for m in self.sent:
                    if m[0] == kind:
                        return m
            time.sleep(.01)
        raise AssertionError(f"no {kind!r} in {self.kinds()}")


class Held:
    """A recogniser that writes down only when let go."""

    def __init__(self, text="帮我一下", lang="zh"):
        self.going, self.let_go, self.text, self.lang = threading.Event(), threading.Event(), text, lang
        self.calls = 0

    def __call__(self, samples):
        self.calls += 1
        self.going.set()
        if not self.let_go.wait(10):
            raise AssertionError("never let go")
        return self.text, self.lang


class WritingTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.conn = Conn()
        self.w = W.Worker(self.conn, self.folder.name, "light")
        self.w.recognise = self.held = Held()

    def start_writing(self):
        thread = threading.Thread(target=self.w.writing, daemon=True)
        thread.start()
        return thread

    def test_the_sentence_says_the_stream_it_ended_in(self):
        self.start_writing()
        self.w.stream = 3
        self.w.tell_hearing(speaking=True)
        self.w.hand_on([0.0] * 8000, None, True, False)
        self.assertTrue(self.held.going.wait(5))
        self.w.stream = 4   # the Hub began another stream while it was written down
        self.held.let_go.set()
        sentence = self.conn.first("sentence")
        self.assertEqual(sentence[1]["stream"], 3)
        self.assertEqual(sentence[1]["text"], "帮我一下")

    def test_heard_until_the_sentence_is_sent(self):
        self.start_writing()
        self.w.tell_hearing(speaking=True)
        self.w.hand_on([0.0] * 8000, None, True, False)
        self.assertTrue(self.held.going.wait(5))
        self.assertEqual(self.conn.kinds(), [("hearing", True)], "still heard while it is written down")
        self.held.let_go.set()
        self.conn.first("sentence")
        end = time.monotonic() + 5
        while ("hearing", False) not in self.conn.kinds() and time.monotonic() < end:
            time.sleep(.01)
        self.assertEqual(self.conn.kinds(), [("hearing", True), "sentence", ("hearing", False)])

    def test_speech_begun_again_while_one_is_written_keeps_it_heard(self):
        self.start_writing()
        self.w.tell_hearing(speaking=True)
        self.w.hand_on([0.0] * 8000, None, True, False)
        self.assertTrue(self.held.going.wait(5))
        self.w.tell_hearing(speaking=True)        # the next sentence starts before the first is written down
        self.held.let_go.set()
        self.conn.first("sentence")
        time.sleep(.1)
        self.assertNotIn(("hearing", False), self.conn.kinds(), "the second is still being heard")
        self.w.hand_on([0.0] * 8000, None, True, False)
        end = time.monotonic() + 5
        while ("hearing", False) not in self.conn.kinds() and time.monotonic() < end:
            time.sleep(.01)
        self.assertEqual(self.conn.kinds(), [("hearing", True), "sentence", "sentence", ("hearing", False)])

    def test_a_wake_word_alone_after_a_sentence_comes_after_it(self):
        self.start_writing()
        self.w.hand_on([0.0] * 8000, None, True, False)
        self.w.hand_on([0.0] * 4000, "小助手", True, True)
        self.assertTrue(self.held.going.wait(5))
        time.sleep(.05)
        self.assertNotIn("wake", self.conn.kinds())
        self.held.let_go.set()
        wake = self.conn.first("wake")
        kinds = self.conn.kinds()
        self.assertLess(kinds.index("sentence"), kinds.index("wake"))
        self.assertTrue(wake[1]["alone"])
        self.assertEqual(self.held.calls, 1, "a wake word alone is not written down")

    def test_no_pong_while_one_sentence_has_been_written_too_long(self):
        self.assertTrue(self.w.answers_pings())
        self.w.writing_since = time.monotonic() - 1
        self.assertTrue(self.w.answers_pings())
        self.w.writing_since = time.monotonic() - W.WRITING_STUCK_S - 1
        self.assertFalse(self.w.answers_pings())

    def test_a_gpu_error_stops_the_thread_for_the_loop_to_raise(self):
        def broken(samples):
            raise RuntimeError("CUDA error: an illegal memory access was encountered")
        self.w.recognise = broken
        thread = self.start_writing()
        self.w.hand_on([0.0] * 8000, None, True, False)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertIn("CUDA", repr(self.w.broken))

    def test_other_errors_lose_one_sentence(self):
        calls = []

        def flaky(samples):
            calls.append(1)
            if len(calls) == 1:
                raise ValueError("bad input")
            return "还在", "zh"
        self.w.recognise = flaky
        thread = self.start_writing()
        self.w.hand_on([0.0] * 8000, None, True, False)
        self.w.hand_on([0.0] * 8000, None, True, False)
        self.assertEqual(self.conn.first("sentence")[1]["text"], "还在")
        self.assertTrue(thread.is_alive())
        self.assertIsNone(self.w.broken)

    def test_too_many_waiting_lets_one_go_and_says_so(self):
        for _ in range(W.HEARD_KEPT + 1):
            self.w.hand_on([0.0] * 8000, None, True, False)
        self.assertEqual(len(self.w.heard), W.HEARD_KEPT)
        self.assertEqual(self.w.to_write, {0: W.HEARD_KEPT})
        self.assertIn("one let go", self.conn.first("error")[1])

    def test_earlier_streams_waiting_are_kept_to_a_limit_and_the_new_one_gets_its_turn(self):
        """Codex's review 22A: sixteen earlier streams of eight each left 128 sentences ahead of the new one's first."""
        from unittest import mock
        for stream in range(16):
            self.w.stream = stream
            for _ in range(W.HEARD_KEPT):
                self.w.hand_on([0.0] * 8000, None, True, False)
        self.assertEqual(len(self.w.heard), W.HEARD_ALL)
        self.w.stream = 99
        self.w.hand_on([0.0] * 8000, None, True, False)
        self.assertEqual(len(self.w.heard), W.HEARD_ALL)
        self.assertEqual(self.w.heard[-1][1][4], 99, "the new stream's is in")
        self.assertEqual(sum(self.w.to_write.values()), W.HEARD_ALL)
        self.assertIn("let go", self.conn.first("error")[1])
        with mock.patch.object(W, "HEARD_STALE_S", -1):   # all of them waited too long
            self.start_writing()
            end = time.monotonic() + 5
            while self.w.heard and time.monotonic() < end:
                time.sleep(.01)
        self.assertEqual(self.held.calls, 0, "none written down so late")
        self.assertEqual(self.w.to_write, {})

    def test_the_last_streams_sentences_leave_room_for_the_next_and_do_not_hold_it_heard(self):
        """Codex's review 19B: stream 3's eight waiting took every place, and stream 4's first sentence was let go,
        with the room still told someone was speaking."""
        self.w.stream = 3
        self.w.tell_hearing(speaking=True)
        for _ in range(W.HEARD_KEPT):
            self.w.hand_on([0.0] * 8000, None, True, False)
        self.assertEqual(self.conn.kinds(), [("hearing", True)])
        self.w.stream = 4                          # a new stream, as the reset with its number does
        self.w.tell_hearing(speaking=False)
        self.assertEqual(self.conn.kinds(), [("hearing", True), ("hearing", False)], "the last room's are not heard here")
        self.w.tell_hearing(speaking=True)
        self.w.hand_on([0.0] * 8000, None, True, False)
        self.assertNotIn("error", self.conn.kinds(), "room for the new stream's first sentence")
        self.assertEqual(self.w.to_write, {3: W.HEARD_KEPT, 4: 1})
        self.start_writing()
        self.held.let_go.set()
        end = time.monotonic() + 5
        while sum(k == "sentence" for k in self.conn.kinds()) < W.HEARD_KEPT + 1 and time.monotonic() < end:
            time.sleep(.01)
        streams = [m[1]["stream"] for m in self.conn.sent if m[0] == "sentence"]
        self.assertEqual(streams, [3] * W.HEARD_KEPT + [4], "the last stream's still written down, for its own room")
        while self.conn.kinds()[-1] != ("hearing", False) and time.monotonic() < end:
            time.sleep(.01)
        self.assertEqual(self.conn.kinds()[-1], ("hearing", False))
        self.assertEqual(self.w.to_write, {})


@unittest.skipIf(np is None, "needs numpy, scipy and torch (the voice environment)")
class ListeningWhileWritingTests(unittest.TestCase):
    """The listening loop itself, with stand-ins for the VAD and the keyword spotters."""

    class Spotter:
        def __init__(self, word):
            self.word = word

        def create_stream(self):
            return {"new": False}

        def reset_stream(self, stream):
            stream["new"] = False

        def is_ready(self, stream):
            return stream["new"]

        def decode_stream(self, stream):
            stream["new"] = False

        def get_result(self, stream):
            return self.word

    class Stream(dict):
        def accept_waveform(self, rate, samples):
            self["new"] = True

    class Vad:
        """Speech from the first window to the sixteenth."""

        def __init__(self):
            self.n, self.current_sample = 0, 0

        def __call__(self, chunk):
            self.n += 1
            self.current_sample = self.n * W.WINDOW
            if self.n == 1:
                return {"start": 0}
            if self.n == 16:
                return {"end": self.current_sample}
            return None

        def reset_states(self):
            pass

    def test_stop_is_heard_and_pings_answered_while_a_sentence_is_written_down(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        conn = Conn()
        w = W.Worker(conn, folder.name, "light")
        w.np, w.torch, w.vad = np, torch, self.Vad()
        w.kws, w.stop_kws = self.Spotter(""), self.Spotter("别说了")
        w.kws_stream, w.stop_stream = self.Stream(new=False), self.Stream(new=False)
        w.recognise = held = Held()
        threading.Thread(target=w.writing, daemon=True).start()
        listening = threading.Thread(target=w.listen, daemon=True)
        listening.start()
        conn.inbox.put(("reset", 3))
        for _ in range(16):
            conn.inbox.put(("audio", bytes(2 * W.WINDOW)))
        self.assertTrue(held.going.wait(5), "the sentence went to be written down")
        conn.inbox.put(("reset", 4))
        conn.inbox.put(("echo", bytes(2 * W.WINDOW)))   # "stop" said while the node talks
        conn.inbox.put(("ping", 1))
        self.assertTrue(conn.first("wake")[1]["stop"])
        self.assertEqual(conn.first("pong")[1], 1)
        self.assertNotIn("sentence", conn.kinds(), "all that while it was being written down")
        held.let_go.set()
        self.assertEqual(conn.first("sentence")[1]["stream"], 3)
        conn.inbox.put(("quit",))
        listening.join(5)
        self.assertFalse(listening.is_alive())


if __name__ == "__main__":
    unittest.main()
