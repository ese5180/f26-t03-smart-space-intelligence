"""The Hub's clock is steady: the computer's clock set back or forward moves no timer (review of 11/23, B-054)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import clock


class Steady(unittest.TestCase):
    def test_the_computers_clock_going_back_or_forward_does_not_move_it(self):
        start = clock.wall_ms()
        real = clock.time.time
        with mock.patch.object(clock.time, "time", lambda: real() - 3600):   # set back an hour
            back = clock.wall_ms()
            self.assertGreater(clock.drift_ms(), -3_700_000)
            self.assertLess(clock.drift_ms(), -3_500_000)
        with mock.patch.object(clock.time, "time", lambda: real() + 3600):   # forward an hour
            forward = clock.wall_ms()
        self.assertLessEqual(start, back)
        self.assertLessEqual(back, forward)
        self.assertLess(forward - start, 5_000)

    def test_the_hub_and_its_voice_keep_to_it(self):
        """Each read the computer's clock: set back, the voice's times and the care's would have disagreed."""
        from s2i_hub import hub
        from s2i_hub.voice import service
        self.assertIs(hub.wall_ms, clock.wall_ms)
        self.assertIs(service.wall_ms, clock.wall_ms)

if __name__ == "__main__":
    unittest.main()
