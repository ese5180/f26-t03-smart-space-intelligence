"""The patterns below are the shapes seen in the 10/26 labelled recordings: + away from the radar, - toward it."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.gestures import COOLDOWN_MS, OVERHEAD, SETTLE_MS, WaveDetector

FRAME_MS = 100
SPEEDS = {"+": 1.5, "-": -1.5, ".": 0, "f": .8}


def motion(symbol, track=1):
    speed = SPEEDS[symbol]
    return {"track": track, "near": 6, "toward": int(speed < 0) * 2, "away": int(speed > 0) * 2, "mean_m_s": speed,
            "height_m": 0, "top_m": 0}


def run(detector, pattern, start_ms=0, speed=0):
    return [start_ms + i * FRAME_MS for i, symbol in enumerate(pattern) if detector.frame(motion(symbol), speed, start_ms + i * FRAME_MS)]


def overhead(detector, tops, start_ms=0, track_z_m=-.28, speed=0):
    """tops are heights from the radar, one for each frame, or None for a frame with no point near the track."""
    frames = [{"track": 1, "near": 0 if top is None else 3, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": 0, "top_m": top or 0} for top in tops]
    return [start_ms + i * FRAME_MS for i, frame in enumerate(frames) if detector.frame(frame, speed, start_ms + i * FRAME_MS, track_z_m)]


def spaced(*gaps):
    """Raised frames this many frames apart."""
    tops = [.6]
    for gap in gaps:
        tops += [0] * (gap - 1) + [.6]
    return tops


class OverheadTests(unittest.TestCase):
    """2.4 m from the radar, where a wave makes almost no fast points. Track at 1.18 m, radar at 1.46 m."""

    def test_a_hand_moving_over_the_head_is_a_wave(self):
        self.assertEqual(len(overhead(WaveDetector(), [.6, 0, .3, 1.9, 0, .3, .6, 1.9, 0, .3, .6, .3, .6, 0, 0])), 1)

    def test_a_raised_hand_held_still_is_not(self):
        self.assertEqual(overhead(WaveDetector(), [0, -.3] * 30), [])

    def test_a_few_stray_points_are_not(self):
        self.assertEqual(overhead(WaveDetector(), [1.9] * (OVERHEAD[0][0] - 1) + [0] * 40), [])

    def test_they_have_to_come_close_together(self):
        frames, within = OVERHEAD[-1]
        gap = int(within / FRAME_MS / (frames - 2))
        self.assertEqual(overhead(WaveDetector(), ([.6] + [0] * gap) * 12), [])

    def test_a_dense_burst_is_answered_in_half_a_second(self):
        self.assertEqual(overhead(WaveDetector(), [.6] * 4 + [0] * 20), [300])

    def test_a_steadier_wave_takes_longer(self):
        self.assertEqual(overhead(WaveDetector(), spaced(3, 3, 3, 3, 3) + [0] * 20), [1500])

    def test_a_slow_wave_still_gets_there(self):
        self.assertEqual(overhead(WaveDetector(), spaced(4, 4, 5, 4, 4, 5, 4) + [0] * 20), [3000])

    def test_the_page_hears_a_wave_begin_at_once(self):
        detector = WaveDetector()
        overhead(detector, [.6, .6])
        self.assertEqual(detector.building, 1)

    def test_the_page_ignores_one_stray_point(self):
        detector = WaveDetector()
        overhead(detector, [.6])
        self.assertEqual(detector.building, 0)

    def test_the_page_lets_go_when_the_hand_stops(self):
        detector = WaveDetector()
        overhead(detector, [.6, .6] + [0] * 12)
        self.assertEqual(detector.building, 0)

    def test_the_page_starts_again_after_a_wave(self):
        detector = WaveDetector()
        self.assertEqual(len(overhead(detector, [.6] * 4)), 1)
        self.assertEqual(detector.building, 0)

    def test_the_top_of_a_head_close_to_the_radar_is_not(self):
        self.assertEqual(overhead(WaveDetector(), [.1] * 40, track_z_m=-.17), [])

    def test_software_without_elevation_never_sees_it(self):
        self.assertEqual(overhead(WaveDetector(), [0] * 60, track_z_m=0), [])

    def test_frames_with_no_point_near_the_track_say_nothing(self):
        self.assertEqual(overhead(WaveDetector(), [None] * 60, track_z_m=-1), [])

    def test_walking_does_not_count(self):
        self.assertEqual(overhead(WaveDetector(), [.6] * 40, speed=1.2), [])

    def test_one_long_wave_is_one_wave(self):
        self.assertEqual(len(overhead(WaveDetector(), [.6, 0] * 60)), 1)

    def test_another_wave_needs_a_rest_first(self):
        detector = WaveDetector()
        first = overhead(detector, [.6] * 20 + [0] * 60)
        self.assertEqual(len(first), 1)
        self.assertEqual(len(overhead(detector, [.6] * 20, start_ms=first[0] + COOLDOWN_MS + 5000)), 1)


class WaveTests(unittest.TestCase):
    def test_a_wave_is_one_event(self):
        self.assertEqual(len(run(WaveDetector(), "...++...--...++...--...++..")), 1)

    def test_three_bursts_are_enough(self):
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
