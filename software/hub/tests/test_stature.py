from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import gestures
from s2i_hub.gestures import HAND_UP_M, HEAD_CLEAR_M, WaveDetector
from s2i_hub.stature import LEAST, SAT_MS, Statures


def walker(track, x=0, y=2000, vx=600):
    return {"id": track, "x_mm": x, "y_mm": y, "vx_mm_s": vx, "vy_mm_s": 0}


def motion(track, top, body=-.6, near=8):
    return {"track": track, "top_m": top, "height_m": body, "near": near}


class Learning(unittest.TestCase):
    def feed(self, statures, frames, posture, top, speed_mm_s=600, track=1, start=0):
        for i in range(frames):
            statures.frame([walker(track, vx=speed_mm_s)], {track: motion(track, top)}, lambda t: posture, lambda t: False,
                           start + i * 80)

    def test_a_walker_s_head_is_learnt_once_there_are_enough_frames(self):
        s = Statures()
        self.feed(s, LEAST - 1, "stand", .1)
        self.assertIsNone(s.head(1, "stand"))
        self.feed(s, 2, "stand", .1, start=LEAST * 80)
        self.assertAlmostEqual(s.head(1, "stand"), .1)

    def test_standing_still_teaches_nothing_but_walking_does(self):
        s = Statures()
        self.feed(s, LEAST + 5, "stand", .1, speed_mm_s=0)
        self.assertIsNone(s.head(1, "stand"))

    def test_sitting_counts_only_once_settled(self):
        s = Statures()
        frames = int(SAT_MS / 80) + LEAST + 5
        self.feed(s, frames, "sit", -.4, speed_mm_s=0)
        self.assertAlmostEqual(s.head(1, "sit"), -.4)
        self.assertIsNone(s.head(1, "stand"))

    def test_a_raised_hand_is_not_a_head(self):
        s = Statures()
        for i in range(LEAST + 5):
            s.frame([walker(1)], {1: motion(1, .5)}, lambda t: "stand", lambda t: True, i * 80)
        self.assertIsNone(s.head(1, "stand"))

    def test_a_new_track_where_one_ended_keeps_the_person_s_heights(self):
        s = Statures()
        self.feed(s, LEAST + 5, "stand", .1)
        s.frame([], {}, lambda t: "stand", lambda t: False, 5000)
        s.frame([walker(7, x=300)], {}, lambda t: "stand", lambda t: False, 6000)
        self.assertAlmostEqual(s.head(7, "stand"), .1)

    def test_one_far_off_is_someone_else(self):
        s = Statures()
        self.feed(s, LEAST + 5, "stand", .1)
        s.frame([], {}, lambda t: "stand", lambda t: False, 5000)
        s.frame([walker(7, x=3000)], {}, lambda t: "stand", lambda t: False, 6000)
        self.assertIsNone(s.head(7, "stand"))


class HandLine(unittest.TestCase):
    def up_frames(self, head_m, top_m, radar_m=1.46):
        detector = WaveDetector()
        detector.frame({"track": 1, "top_m": top_m, "height_m": -.5, "near": 8, "toward": 0, "away": 0, "mean_m_s": 0},
                       0, 0, -.4, (0, 2), radar_m, False, head_m)
        return len(detector.hand_up)

    def test_a_tall_person_s_head_is_not_a_raised_hand(self):
        head = 1.86
        top = HAND_UP_M + .05 - 1.46   # over the fixed line, but below their own head and a clearance
        self.assertEqual(self.up_frames(None, top), 1)
        self.assertEqual(self.up_frames(head, top), 0)
        self.assertEqual(self.up_frames(head, head + HEAD_CLEAR_M + .01 - 1.46), 1)

    def test_a_short_person_s_head_never_lowers_the_line(self):
        top = HAND_UP_M - .05 - 1.46
        self.assertEqual(self.up_frames(1.4, top), 0)


if __name__ == "__main__":
    unittest.main()
