"""Codex's review 14: what a link held is written down by what was agreed when it came and when it goes (B-106)."""
from multiprocessing.connection import Client
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol
from s2i_hub.rooms import DEFAULT_RADAR
from s2i_hub.state import GatewayState
from s2i_hub.voice import understand as U
from s2i_hub.voice.assistant import Assistant
from s2i_hub.voice import gateway_link as GL
from s2i_hub.voice import worker_client as W
from tests.test_worker_client import FakeProc, wait_for
from tests.test_gateway_audio import mic_frame, tone
from tests.test_review12 import Room, identity, packet
from tests.test_voice import CHECK, Act, hear, settings


class Clock:
    def __init__(self, at):
        self.at = at

    def __call__(self):
        return self.at


class HeldRecorded(Room):
    def setUp(self):
        self.clock = Clock(1_000)
        patcher = mock.patch("s2i_hub.hub.wall_ms", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()
        bath = {"id": "bath", "name": "Bath", "kind": "bathroom", "x0": -1, "y0": 2, "x1": 1, "y1": 4}
        self.state = GatewayState("gw-1", "gateway", "x", [bath], self.hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
        self.hub.states["gw-1"] = self.state
        self.hub.on_connection("gw-1", True)
        self.own("GW-A")   # a room with a board of its own: everything waits for its IDENTITY
        self.written = []
        self.hub.recorder.write = lambda gateway, record: self.written.append(record)
        self.settings = self.hub.settings.values
        self.settings["privacy"]["record"] = True

    def frame(self, seq):
        """As a gateway sends it: encoded and read back, with one target in the bathroom and its summary."""
        summary = {"track": 1, "near": 40, "toward": 7, "away": 2, "mean_m_s": -1.25, "height_m": .5, "top_m": 1.1}
        target = {"id": 1, "x_mm": 0, "y_mm": 3000, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0}
        body = protocol.decode_targets(protocol.encode_targets({"frame": seq, "targets": [target], "motions": [summary]}, seq=seq))
        return {**body, **packet(protocol.TARGETS, seq)}

    def held_then_taken(self, before, after):
        before()
        self.clock.at = 1_000
        self.hub.on_packet("gw-1", self.frame(1))
        self.assertEqual(self.written, [], "nothing is written while it waits")
        after()
        self.clock.at = 7_000
        self.hub.on_packet("gw-1", identity(2, "GW-A"))
        return [r for r in self.written if r.get("kind") == protocol.TARGETS]

    def agree(self, on):
        return lambda: self.settings["routines"].update(bathroom_on=on)

    def test_not_agreed_when_it_came_is_not_written_once_agreed(self):
        """Codex's review 14: held with visits not agreed, it was written in full once they were, at 7000."""
        records = self.held_then_taken(self.agree(False), self.agree(True))
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["targets"], [])
        self.assertEqual(records[0]["motions"], [])
        self.assertEqual(records[0]["received_unix_ms"], 1_000, "when it came, not when it went")

    def test_not_recording_when_it_came_is_not_written(self):
        def off():
            self.settings["routines"]["bathroom_on"] = True
            self.settings["privacy"]["record"] = False

        def on():
            self.settings["privacy"]["record"] = True
        self.assertEqual(self.held_then_taken(off, on), [])

    def test_a_refusal_while_it_waited_still_holds(self):
        records = self.held_then_taken(self.agree(True), self.agree(False))
        self.assertEqual(records[0]["targets"], [])

    def test_recording_turned_off_while_it_waited_still_holds(self):
        def off():
            self.settings["privacy"]["record"] = False
        self.assertEqual(self.held_then_taken(self.agree(True), off), [])

    def test_agreed_both_times_is_written_as_it_came(self):
        records = self.held_then_taken(self.agree(True), self.agree(True))
        self.assertEqual([t["id"] for t in records[0]["targets"]], [1])
        self.assertEqual(records[0]["received_unix_ms"], 1_000)

    def test_an_area_moved_while_it_waited_keeps_both_out(self):
        zone = self.state.zones.zones[0]

        def away():
            zone.update(x0=2, x1=3)
        records = self.held_then_taken(self.agree(False), away)
        self.assertEqual(records[0]["targets"], [], "in the area when it came")
        self.written.clear()
        zone.update(x0=2, x1=3)
        self.hub.on_connection("gw-1", True)
        self.own("GW-A")

        def into():
            zone.update(x0=-1, x1=1)
        records = self.held_then_taken(lambda: None, into)
        self.assertEqual(records[0]["targets"], [], "in the area when it went")


class RefusedCall(unittest.TestCase):
    def after_fine(self, said, lang="en"):
        """As Codex's review 14 ran it: a check-in, "我没事" at 5 s ending it, then what is said at 10 s."""
        act = Act()
        a = Assistant(settings(), act)
        a.care("care.check", CHECK, 0)
        hear(a, "我没事", 5000)
        a.care("care.cleared", CHECK, 5000)
        hear(a, said, 10_000, lang)
        return act.done.count(("spoken", "help"))

    def test_a_call_refused_is_no_call(self):
        """Codex's review 14: "I don't need you to call anyone" just after "I'm fine" told staff."""
        for said in ("I don't need you to call anyone", "Please don't call anyone", "No need to call anyone",
                     "Don't call the staff"):
            self.assertEqual(self.after_fine(said), 0, said)
        self.assertEqual(self.after_fine("别叫人了", "zh"), 0)

    def test_a_call_beside_it_a_denial_denied_and_fine_taken_back_still_call(self):
        for said, lang in (("Don't call my son, call the nurse", "en"), ("I don't need you to call anyone, I can't get up", "en"),
                           ("I didn't say don't call anyone", "en"), ("我说没事是骗你的", "zh"), ("He is unresponsive", "en")):
            self.assertEqual(self.after_fine(said, lang), 1, said)
        self.assertEqual(self.after_fine("He isn't unresponsive, he's talking"), 0)

    def test_the_rules_alone(self):
        self.assertEqual(U.by_rules("Please don't call anyone", asking=True).kind, U.FINE)
        self.assertEqual(U.by_rules("不是不疼").kind, U.HELP, "a denial denied is not taken out")
        self.assertIsNone(U.call_level("I don't need you to call anyone"))


class ResumedAgain(unittest.TestCase):
    def feed(self, link, frames):
        state = (0, 0)
        for seq, flags in frames:
            frame, state = mic_frame(seq, tone(GL.MIC_SAMPLES, seq * GL.MIC_SAMPLES), state, flags)
            link.feed(frame)

    def test_a_frame_after_a_quiet_spell_come_again_is_dropped(self):
        """Codex's review 14: 0, 1 (resumed), 2, 1 (resumed, again), 3 took 5 frames, a gap, and put the number back."""
        link = GL.GatewayLink(mock.Mock(), lambda: "gw-1")
        R = GL.MIC_RESUMED
        self.feed(link, [(0, 0), (1, R), (2, 0)])
        waiting = list(link.parts)
        self.feed(link, [(1, R)])
        self.assertEqual(link.parts, waiting, "what was waiting is not let go by it")
        self.feed(link, [(3, 0)])
        self.assertEqual((link.heard_frames, link.heard_gaps, link.mic_seq), (4, 0, 3))

    def test_one_after_a_long_quiet_spell_may_be_any_number(self):
        link = GL.GatewayLink(mock.Mock(), lambda: "gw-1")
        self.feed(link, [(0, 0), (1, 0), (2, 0)])
        later = GL.time.monotonic() + GL.WRAP_S + 1
        with mock.patch.object(GL.time, "monotonic", return_value=later):
            self.feed(link, [(1, GL.MIC_RESUMED)])   # the number came round while it was quiet
        self.assertEqual((link.heard_frames, link.mic_seq), (4, 1))

    def test_one_ahead_after_a_quiet_spell_is_taken_with_no_gap(self):
        link = GL.GatewayLink(mock.Mock(), lambda: "gw-1")
        self.feed(link, [(0, 0), (1, 0), (500, GL.MIC_RESUMED), (501, 0)])
        self.assertEqual((link.heard_frames, link.heard_gaps), (4, 0))


class Alive(FakeProc):
    def __init__(self):
        super().__init__()
        self.killed = 0

    def kill(self):
        self.killed += 1


@unittest.skipUnless(os.name == "nt", "taskkill is Windows'")
class EndingOnWindows(unittest.TestCase):
    def test_a_taskkill_that_fails_or_hangs_is_no_end_and_the_launcher_is_left(self):
        """Codex's review 14: a failed taskkill was taken for an end, and a hung one killed the launcher alone."""
        for result in (subprocess.CompletedProcess([], 1), subprocess.TimeoutExpired("taskkill", 15), OSError("no taskkill")):
            with self.subTest(result=type(result).__name__):
                proc = Alive()
                run = mock.Mock(side_effect=result) if isinstance(result, Exception) else mock.Mock(return_value=result)
                with mock.patch.object(W.subprocess, "run", run), mock.patch.object(W, "QUIT_S", .1):
                    self.assertFalse(W.end_tree(proc))
                self.assertEqual(proc.killed, 0, "with the launcher gone, nothing would end its child")

    def test_a_taskkill_that_ends_it_is_an_end(self):
        proc = Alive()

        def taskkill(*_, **__):
            proc.ended.set()
            return subprocess.CompletedProcess([], 0)
        with mock.patch.object(W.subprocess, "run", taskkill):
            self.assertTrue(W.end_tree(proc))

    def test_with_the_launcher_gone_its_child_is_still_looked_for(self):
        """Codex's review 15: with the launcher gone, "ended" was said while its child was still there."""
        proc = Alive()
        proc.ended.set()   # the launcher has gone
        left = [[4321], [4321]]   # its child, found by the port on its command line, still there after taskkill
        killed = []
        with mock.patch.object(W, "worker_processes", lambda port: left.pop(0) if left else []), \
                mock.patch.object(W.subprocess, "run", lambda args, **_: killed.append(args) or subprocess.CompletedProcess(args, 1)):
            self.assertFalse(W.end_tree(proc, 5000))
            self.assertIn("4321", killed[0])
            self.assertTrue(W.end_tree(proc, 5000), "gone once it is not found")

    def test_a_second_look_that_fails_is_no_end(self):
        """Codex's review 16: the child seen, taskkill failing, and the look after it failing, was taken for an end."""
        proc = Alive()
        proc.ended.set()
        looks = [[4321], None]
        with mock.patch.object(W, "worker_processes", lambda port: looks.pop(0)), \
                mock.patch.object(W.subprocess, "run", lambda args, **_: subprocess.CompletedProcess(args, 1)):
            self.assertFalse(W.end_tree(proc, 5000))

    def test_what_was_seen_is_remembered_from_one_try_to_the_next(self):
        """Codex's review 17: seen at the first try, the looks failing at the second, the launcher gone was taken for
        an end."""
        proc = Alive()
        proc.ended.set()
        looks = [[4321], None, None, None, [], []]   # each try looks twice: before taskkill and after
        seen = set()
        with mock.patch.object(W, "worker_processes", lambda port: looks.pop(0)), \
                mock.patch.object(W.subprocess, "run", lambda args, **_: subprocess.CompletedProcess(args, 1)):
            self.assertFalse(W.end_tree(proc, 5000, seen))
            self.assertFalse(W.end_tree(proc, 5000, seen), "the second try's looks failing")
            self.assertEqual(seen, {4321})
            self.assertTrue(W.end_tree(proc, 5000, seen), "found to be gone")
        self.assertEqual(seen, set())

    def test_where_they_cannot_be_looked_for_the_launchers_end_is_taken(self):
        proc = Alive()
        proc.ended.set()
        with mock.patch.object(W, "worker_processes", lambda port: None):
            self.assertTrue(W.end_tree(proc, 5000))


class TriedAgain(unittest.TestCase):
    def test_one_that_will_not_end_is_held_and_tried_again_until_it_has(self):
        """Codex's review 15: after three tries the launcher was killed and another started, its ready taking the
        warning off."""
        voice = W.WorkerClient("python", ".", "full", lambda message: None, popen=None)
        voice.running = True
        proc = Alive()
        tries, seen = [], []

        def end(p, port=None, found=None):
            tries.append(port)
            seen.append((voice.held, voice.error))
            return len(tries) >= 6
        voice.port = 5000
        with mock.patch.object(W, "end_tree", end), mock.patch.object(W, "RESTART_S", 0), mock.patch.object(W, "HELD_RETRY_S", 0):
            self.assertTrue(voice._end(proc))
        self.assertEqual(tries, [5000] * 6)
        self.assertEqual(proc.killed, 0, "the launcher is not killed alone")
        self.assertTrue(all(held and "still running" in error for held, error in seen[3:]), seen)
        self.assertFalse(voice.held)

    def test_held_while_the_hub_stops_it_gives_up(self):
        voice = W.WorkerClient("python", ".", "full", lambda message: None, popen=None)
        voice.running = True

        def end(p, port=None, found=None):
            if voice.held:
                voice.running = False
            return False
        with mock.patch.object(W, "end_tree", end), mock.patch.object(W, "RESTART_S", 0), mock.patch.object(W, "HELD_RETRY_S", 0):
            self.assertFalse(voice._end(Alive()))

    def test_a_stuck_worker_is_let_go_by_its_reader_and_none_starts_until_it_has_ended(self):
        """Codex's review 14: the watchdog returned, and the reader stayed in recv() with the worker still there."""
        procs = []

        def popen(args, env, **_):
            port, key = int(args[args.index("--port") + 1]), bytes.fromhex(env["S2I_VOICE_KEY"])
            proc = FakeProc()
            procs.append(proc)

            def run():
                conn = Client(("127.0.0.1", port), authkey=key)
                conn.send(("ready", {"mode": "full"}))
                proc.ended.wait(20)   # answers no ping and reads nothing
                conn.close()
            threading.Thread(target=run, daemon=True).start()
            return proc
        tries = []

        def end(proc, port=None, seen=None):
            tries.append((proc, len(procs)))
            if sum(p is proc for p, _ in tries) < 3:
                return False   # taskkill failed twice
            proc.ended.set()
            return True
        voice = W.WorkerClient("python", ".", "full", lambda message: None, popen=popen)
        with mock.patch.object(W, "end_tree", end), mock.patch.object(W, "PING_S", .1), mock.patch.object(W, "STUCK_S", .5),                 mock.patch.object(W, "RESTART_S", .05):
            voice.start()
            try:
                self.assertTrue(wait_for(lambda: len(procs) >= 2, 10), "another was started")
                self.assertEqual([n for p, n in tries if p is procs[0]], [1, 1, 1], "three tries, none started meanwhile")
            finally:
                voice.running = False
                for proc in procs:
                    proc.ended.set()
                voice.stop()
                voice.thread.join(5)   # gone before the patches are, or another test's end_tree is called by it
                self.assertFalse(voice.thread.is_alive())


if __name__ == "__main__":
    unittest.main()
