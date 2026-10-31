"""The patterns below are the shapes seen in the 10/26 labelled recordings: + away from the radar, - toward it."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.gestures import COOLDOWN_MS, SETTLE_MS, WaveDetector

FRAME_MS = 100
SPEEDS = {"+": 1.5, "-": -1.5, ".": 0, "f": .4}


def motion(symbol, track=1):
    speed = SPEEDS[symbol]
    return {"track": track, "near": 6, "toward": int(speed < 0) * 2, "away": int(speed > 0) * 2, "mean_m_s": speed,
            "height_m": 0, "top_m": 0}


def run(detector, pattern, start_ms=0, speed=0):
    return [start_ms + i * FRAME_MS for i, symbol in enumerate(pattern) if detector.frame(motion(symbol), speed, start_ms + i * FRAME_MS)]


class WaveTests(unittest.TestCase):
    def test_a_wave_is_one_event(self):
        self.assertEqual(len(run(WaveDetector(), "...++...--...++...--...++..")), 1)

    def test_three_alternating_bursts_are_enough(self):
        self.assertEqual(len(run(WaveDetector(), "..++....--....++...")), 1)

    def test_catching_the_hand_going_the_same_way_still_counts(self):
        self.assertEqual(len(run(WaveDetector(), "..+...+...+...+....")), 1)

    def test_a_push_and_lowering_the_arm_are_not_a_wave(self):
        self.assertEqual(run(WaveDetector(), "......-.--............+.++..."), [])

    def test_slow_motion_does_not_count(self):
        self.assertEqual(run(WaveDetector(), "..f...f...f...f...f..."), [])

    def test_walking_is_ignored_and_the_settling_time_is_respected(self):
        detector = WaveDetector()
        self.assertEqual(run(detector, "..++..--..++..--..", speed=1.2), [])
        self.assertEqual(run(detector, "+..-..+..-", start_ms=1750), [])
        self.assertLess(1750 + 9 * FRAME_MS, 1700 + SETTLE_MS)

    def test_a_second_wave_waits_for_the_cooldown(self):
        detector = WaveDetector()
        first = run(detector, "..++..--..++..--.....")
        self.assertEqual(len(first), 1)
        run(detector, "." * 12, start_ms=first[0] + 100)
        self.assertEqual(run(detector, "++..--..++..--", start_ms=first[0] + 1400), [])
        self.assertEqual(len(run(detector, "." * 10 + "++..--..++..--", start_ms=first[0] + COOLDOWN_MS + 100)), 1)

    def test_one_long_wave_is_one_event(self):
        self.assertEqual(len(run(WaveDetector(), "..++..--..++..--" * 6)), 1)

    def test_changing_track_starts_over(self):
        detector = WaveDetector()
        for i, symbol in enumerate("..++..--.."):
            detector.frame(motion(symbol, 1), 0, i * FRAME_MS)
        self.assertFalse(any(detector.frame(motion(symbol, 2), 0, 1000 + i * FRAME_MS) for i, symbol in enumerate("++.")))

    def test_losing_the_track_starts_over(self):
        detector = WaveDetector()
        run(detector, "..++..--..++..")
        detector.frame(None, 0, 1500)
        self.assertEqual(run(detector, "--", start_ms=1600), [])


class MotionEntryTests(unittest.TestCase):
    def test_the_summary_leaves_the_target_list(self):
        summary = {"track": 3, "near": 40, "toward": 7, "away": 2, "mean_m_s": -1.25, "height_m": .5, "top_m": 1.1}
        target = {"id": 3, "x_mm": 100, "y_mm": 2000, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0}
        raw = p.encode_targets({"frame": 9, "targets": [target], "motion": summary}, seq=1)
        decoded = p.decode_targets(raw)
        self.assertEqual([t["id"] for t in decoded["targets"]], [3])
        self.assertEqual(decoded["motion"], summary)

    def test_a_frame_without_a_summary_has_none(self):
        self.assertNotIn("motion", p.decode_targets(p.encode_targets({"frame": 1, "targets": []}, seq=0)))


if __name__ == "__main__":
    unittest.main()
