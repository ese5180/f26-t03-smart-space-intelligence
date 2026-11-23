"""The Hub is started again when it ends without being closed, and its last stop is told if it was not clean
(review of 11/23, B-010, B-018)."""
from pathlib import Path
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.__main__ import ALREADY_RUNNING
from s2i_hub.running import Running
from s2i_hub.supervise import data_dir, supervise


def exits_with(code):
    return [sys.executable, "-c", f"import sys; sys.exit({code})"]


class Supervise(unittest.TestCase):
    def run_it(self, code, runs=3):
        waits = []
        with tempfile.TemporaryDirectory() as folder:
            last = supervise(exits_with(code), Path(folder), sleep=waits.append, runs=runs)
            log = (Path(folder) / "hub.log").read_text(encoding="utf-8")
        return last, waits, log

    def test_a_hub_ended_from_outside_is_started_again_and_waits_longer_when_it_keeps_failing(self):
        last, waits, log = self.run_it(1)
        self.assertEqual(last, 1)
        self.assertEqual(waits, [15, 30])   # three starts, two waits; each ended at once, so the wait grows
        self.assertEqual(log.count("starting the Hub"), 3)

    def test_closing_it_on_purpose_is_not_undone(self):
        last, waits, _ = self.run_it(0)
        self.assertEqual((last, waits), (0, []))

    def test_another_hub_already_running_is_left_alone(self):
        last, waits, _ = self.run_it(ALREADY_RUNNING)
        self.assertEqual((last, waits), (ALREADY_RUNNING, []))

    def test_a_closing_is_kept_when_the_log_cannot_say_so(self):
        """Codex's review of 3db1049: the Hub ended with 0, writing that to the log failed, and it was started again."""
        from s2i_hub import supervise as S
        real = S.say

        def say(log, text):
            if "ended with" in text:
                raise OSError("disk full")
            real(log, text)

        for code in (0, ALREADY_RUNNING):
            waits = []
            with tempfile.TemporaryDirectory() as folder, unittest.mock.patch.object(S, "say", say):
                last = supervise(exits_with(code), Path(folder), sleep=waits.append, runs=3)
                started = (Path(folder) / "hub.log").read_text(encoding="utf-8").count("starting the Hub")
            self.assertEqual((last, waits, started), (code, [], 1), code)

    def test_it_finds_the_hubs_data_folder_in_its_arguments(self):
        self.assertEqual(data_dir(["--gateway", "auto", "--data-dir", "D:/x"]), Path("D:/x"))
        self.assertEqual(data_dir(["--data-dir=D:/y"]), Path("D:/y"))


class RealStart(unittest.TestCase):
    def test_a_hub_that_cannot_take_its_port_ends_with_did_not_start_and_keeps_the_last_marker(self):
        """Codex's review of aea101d: a failed start ended with 0, so supervise never tried again, and it used up the
        last Hub's marker as if it had started."""
        import json
        import socket
        import subprocess
        from s2i_hub.__main__ import DID_NOT_START
        with tempfile.TemporaryDirectory() as folder, socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            port = taken.getsockname()[1]
            marker = Path(folder) / "running.json"
            marker.write_text(json.dumps({"pid": 1, "started_ms": 1, "beat_ms": 2}), encoding="utf-8")
            done = subprocess.run([sys.executable, "-X", "utf8", "-m", "s2i_hub", "--simulate", "--no-voice", "--data-dir", folder,
                                   "--port", str(port), "--images", folder, "--private", folder],
                                  cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=60)
            # uvicorn ends a port it cannot bind with 1; a startup that fails in the lifespan returns, and gets 4
            self.assertIn(done.returncode, (1, DID_NOT_START), done.stdout + done.stderr)
            self.assertIn("did not start", done.stdout)
            self.assertEqual(json.loads(marker.read_text(encoding="utf-8"))["beat_ms"], 2)

    def test_supervise_keeps_trying_a_hub_that_did_not_start(self):
        from s2i_hub.__main__ import DID_NOT_START
        waits = []
        with tempfile.TemporaryDirectory() as folder:
            last = supervise(exits_with(DID_NOT_START), Path(folder), sleep=waits.append, runs=2)
        self.assertEqual((last, len(waits)), (DID_NOT_START, 1))

    def test_supervise_keeps_trying_when_it_cannot_start_the_hub_at_all(self):
        waits = []
        with tempfile.TemporaryDirectory() as folder:
            last = supervise([str(Path(folder) / "no-such-program.exe")], Path(folder), sleep=waits.append, runs=2)
        self.assertEqual((last, len(waits)), (None, 1))


class LastStop(unittest.TestCase):
    def test_a_hub_that_did_not_close_leaves_its_last_heartbeat(self):
        with tempfile.TemporaryDirectory() as folder:
            first = Running(Path(folder))
            self.assertIsNone(first.before)
            first.start(1_000)
            first.beat(40_000)
            second = Running(Path(folder))            # the first was ended without stopped()
            self.assertEqual(second.before["beat_ms"], 40_000)
            second.start(50_000)
            second.stopped()
            self.assertIsNone(Running(Path(folder)).before)


if __name__ == "__main__":
    unittest.main()
