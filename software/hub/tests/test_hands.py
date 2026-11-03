import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.hands import HOLD_MS, WINDOW_MS, Hands

PERSON = {"id": 3, "x_mm": 0, "y_mm": 2000, "z_mm": -300}
# A standing body as the radar sees it from 1.46 m up: points from the legs to the chest round the track
BODY = [[50, 2000, -900, 0, 40], [-60, 2100, -500, 50, 40], [0, 1950, -300, -50, 40], [80, 2050, -200, 0, 40]]


def hand(x=-300, y=2000, z=550, speed=-200):
    return [x, y, z, speed, 50]


class HandTests(unittest.TestCase):
    def setUp(self):
        self.hands = Hands()

    def frames(self, clouds, start_ms=0, targets=(PERSON,)):
        out = []
        for i, cloud in enumerate(clouds):
            out.append(self.hands.frame(list(targets), cloud, start_ms + i * 100))
        return out

    def test_two_frames_with_a_hand_up_show_where_it_is(self):
        shown = self.frames([BODY + [hand()], BODY, BODY + [hand(x=-200, z=650)]])
        self.assertEqual(shown[0], [])
        self.assertEqual(shown[2], [{"track": 3, "x_mm": -250, "y_mm": 2000, "z_mm": 600}])

    def test_one_frame_alone_shows_nothing(self):
        shown = self.frames([BODY + [hand()]] + [BODY] * 20)
        self.assertEqual([s for s in shown if s], [])

    def test_a_point_up_there_with_no_doppler_is_not_a_hand(self):
        shown = self.frames([BODY + [hand(speed=0)]] * 5)
        self.assertEqual([s for s in shown if s], [])

    def test_a_point_past_the_ceiling_is_a_reflection(self):
        shown = self.frames([BODY + [hand(z=1100)]] * 5)
        self.assertEqual([s for s in shown if s], [])

    def test_a_point_by_someone_else_is_not_their_hand(self):
        shown = self.frames([BODY + [hand(x=-1000)]] * 5)
        self.assertEqual([s for s in shown if s], [])

    def test_a_head_just_above_the_body_is_not_a_hand(self):
        shown = self.frames([BODY + [hand(x=0, z=200)]] * 5)
        self.assertEqual([s for s in shown if s], [])

    def test_the_hand_comes_down_a_while_after_the_points_stop(self):
        shown = self.frames([BODY + [hand()]] * 3 + [BODY] * 40)
        last_up = max(i for i, s in enumerate(shown) if s)
        # the last raised frame is the third; the window lets go of the second, then the hand holds
        self.assertEqual(last_up * 100, 100 + WINDOW_MS + HOLD_MS)

    def test_a_track_that_goes_is_forgotten(self):
        self.frames([BODY + [hand()]] * 3)
        self.assertEqual(self.hands.frame([], BODY, 400), [])
        self.assertEqual(self.hands.frame([PERSON], BODY, 500), [])

    def test_no_points_round_a_track_say_nothing(self):
        self.assertEqual(self.frames([[]] * 5), [[]] * 5)


if __name__ == "__main__":
    unittest.main()
