"""The Hub's end of the voice worker after the review of 11/23: sending never waits on a worker that is not reading
(B-031), and a worker that stops answering is ended and started again (B-067)."""
from multiprocessing.connection import Client
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.voice import worker_client as W


class FakeProc:
    pid = 0

    def __init__(self):
        self.ended = threading.Event()

    def poll(self):
        return 0 if self.ended.is_set() else None

    def wait(self, timeout=None):
        if not self.ended.wait(timeout):
            raise W.subprocess.TimeoutExpired("worker", timeout)


class Worker:
    """Connects as the real worker does, then does what the test says: read nothing for a while, then answer or not."""

    def __init__(self, read_after_s=0.0, answer_pings=True):
        self.read_after_s, self.answer_pings = read_after_s, answer_pings
        self.got = []
        self.proc = FakeProc()

    def popen(self, args, env, **_):
        port = int(args[args.index("--port") + 1])
        key = bytes.fromhex(env["S2I_VOICE_KEY"])
        threading.Thread(target=self.run, args=(port, key), daemon=True).start()
        return self.proc

    def run(self, port, key):
        conn = Client(("127.0.0.1", port), authkey=key)
        time.sleep(self.read_after_s)   # loading its models: reading nothing
        conn.send(("ready", {"mode": "full"}))
        try:
            while not self.proc.ended.is_set():
                if not conn.poll(.05):
                    continue
                message = conn.recv()
                self.got.append(message[0])
                if message[0] == "ping" and self.answer_pings:
                    conn.send(("pong", message[1]))
                if message[0] == "quit":
                    break
        except (EOFError, OSError):
            pass
        conn.close()
        self.proc.ended.set()


def client(worker):
    return W.WorkerClient("python", ".", "full", lambda message: None, popen=worker.popen)


def wait_for(condition, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(.02)
    return False


class Sending(unittest.TestCase):
    def test_sound_never_waits_on_a_worker_that_is_not_reading(self):
        """B-031: a worker loading its models read nothing, the pipe filled, and the Hub's loop waited on it."""
        worker = Worker(read_after_s=3)
        voice = client(worker)
        with mock.patch.object(W, "end_tree", lambda proc, port=None, seen=None: proc.ended.set() or True):
            voice.start()
            self.assertTrue(wait_for(lambda: voice.conn is not None))
            frame = bytes(640)
            began = time.monotonic()
            for _ in range(2000):   # 40 s of sound, 1.3 MB: more than a pipe holds
                voice.send(("audio", frame))
            voice.send(("speak", 1, "hello", "en", False))
            took = time.monotonic() - began
            self.assertLess(took, .5, "sending returned at once")
            self.assertGreater(voice.dropped, 0, "the oldest sound went")
            self.assertTrue(wait_for(lambda: "speak" in worker.got, 10), "what is not sound is never let go")
            voice.stop()

    def test_a_worker_that_stops_answering_is_ended(self):
        """B-067: a stuck worker held the graphics card and the Hub went on thinking it was there."""
        worker = Worker(answer_pings=False)
        voice = client(worker)
        ended = []

        def end(proc, port=None, seen=None):
            ended.append(proc)
            proc.ended.set()
            return True
        with mock.patch.object(W, "end_tree", end), mock.patch.object(W, "PING_S", .1), mock.patch.object(W, "STUCK_S", .5), \
                mock.patch.object(W, "RESTART_S", 60):
            voice.start()
            self.assertTrue(wait_for(lambda: voice.ready))
            self.assertTrue(wait_for(lambda: ended, 5))
            self.assertIn("stopped answering", voice.error)
            self.assertIn("ping", worker.got)
            voice.running = False

    def test_a_worker_that_answers_is_left_alone(self):
        worker = Worker()
        voice = client(worker)
        ended = []
        with mock.patch.object(W, "end_tree", lambda proc, port=None, seen=None: ended.append(proc) or proc.ended.set() or True), \
                mock.patch.object(W, "PING_S", .1), mock.patch.object(W, "STUCK_S", .5):
            voice.start()
            self.assertTrue(wait_for(lambda: voice.ready))
            time.sleep(1.2)
            self.assertEqual(ended, [])
            self.assertGreater(voice.ponged, 3)
            voice.stop()


if __name__ == "__main__":
    unittest.main()
