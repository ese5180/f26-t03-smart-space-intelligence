import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.hands import HOLD_MS, SHARE_MS, STILL_KEEP_MS, TAKE_OVER_MS, Hands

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
        self.assertEqual([{key: h[key] for key in ("track", "x_mm", "y_mm", "z_mm")} for h in shown[2]],
                         [{"track": 3, "x_mm": -250, "y_mm": 2000, "z_mm": 600}])

    def test_a_hand_in_front_is_nearer_the_radar_than_the_body(self):
        """11/3: waving at the radar 2 m off, the hand was 0.26 m nearer it than the body in the middle."""
        ahead = self.frames([BODY + [hand(x=0, y=1800)]] * 3)[-1][0]["nearer_mm"]
        self.assertGreater(ahead, 150)
        behind = Hands()
        shown = [behind.frame([PERSON], BODY + [hand(x=0, y=2250)], i * 100) for i in range(3)]
        self.assertLess(shown[-1][0]["nearer_mm"], -150)

    def test_it_is_measured_from_where_the_radar_is(self):
        """Seen from the other side of the room, the same hand is behind the body."""
        shown = [self.hands.frame([PERSON], BODY + [hand(x=0, y=1800)], i * 100, radar=(0, 4000)) for i in range(3)]
        self.assertLess(shown[-1][0]["nearer_mm"], -150)

    def test_one_frame_alone_shows_nothing(self):
        shown = self.frames([BODY + [hand()]] + [BODY] * 20)
        self.assertEqual([s for s in shown if s], [])

    def test_at_12_5_frames_a_second_it_takes_three(self):
        """11/3 on the max profile: two moving raised frames in 1.5 s came in 9% of the time at a desk, three in 3%."""
        def shown(raised):
            hands = Hands()
            hands.rate = 1.25
            return [bool(hands.frame([PERSON], BODY + [hand()] if i in raised else BODY, i * 80)) for i in range(15)]
        self.assertFalse(any(shown({0, 5})))
        self.assertTrue(shown({0, 5, 10})[10])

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
        shown = self.frames([BODY + [hand()]] * 3 + [BODY] * 60)
        last_up = max(i for i, s in enumerate(shown) if s)
        self.assertGreater(last_up * 100, 200 + HOLD_MS)
        self.assertLessEqual(last_up * 100, 200 + SHARE_MS)

    def test_a_hand_held_up_stays_up_on_a_point_now_and_then(self):
        """11/3: a hand held still showed a raised point now and then, and came and went."""
        sparse = ([BODY + [hand()]] + [BODY] * 7) * 8
        shown = self.frames([BODY + [hand()]] * 2 + sparse)
        self.assertTrue(all(shown[1:]))

    def test_but_a_point_every_two_seconds_does_not_keep_it_up(self):
        """11/3 on the max profile, standing 1.9 m off with the hand down between the steps of the wave trial: raised
        points, mostly the head, came in 5% to 10% of frames, and each one kept a hand drawn for 3 s more."""
        sparse = ([BODY + [hand()]] + [BODY] * 19) * 6
        shown = self.frames([BODY + [hand()]] * 3 + sparse)
        last_up = max(i for i, s in enumerate(shown) if s)
        self.assertLess(last_up * 100, 200 + SHARE_MS + 2000)

    def test_once_up_a_hand_is_kept_up_by_points_at_zero_speed(self):
        """The radar's minor-motion pass reports a hand held still at zero speed."""
        shown = self.frames([BODY + [hand()]] * 2 + [BODY + [hand(speed=0)]] * 60)
        self.assertTrue(all(shown[1:]))

    def test_but_not_for_ever(self):
        shown = self.frames([BODY + [hand()]] * 2 + [BODY + [hand(speed=0)]] * 150)
        last_up = max(i for i, s in enumerate(shown) if s)
        self.assertGreater(last_up * 100, 100 + STILL_KEEP_MS)
        self.assertLessEqual(last_up * 100, 100 + STILL_KEEP_MS + SHARE_MS)

    def test_but_a_point_now_and_then_puts_no_hand_up(self):
        shown = self.frames(([BODY + [hand()]] + [BODY] * 19) * 6)
        self.assertEqual([s for s in shown if s], [])

    def test_a_track_that_goes_is_forgotten(self):
        self.frames([BODY + [hand()]] * 3)
        self.assertEqual(self.hands.frame([], BODY, 400), [])
        self.assertEqual(self.hands.frame([PERSON], BODY, 400 + TAKE_OVER_MS + 100), [])

    def test_one_turning_up_where_it_went_takes_its_hand_on(self):
        """11/3: raising a hand, one person was held as two tracks, and which one was shown changed."""
        self.frames([BODY + [hand()]] * 3)
        self.hands.frame([], BODY, 300)
        self.assertEqual([h["track"] for h in self.hands.frame([{**PERSON, "id": 9}], BODY, 400)], [9])

    def test_no_points_round_a_track_say_nothing(self):
        self.assertEqual(self.frames([[]] * 5), [[]] * 5)


class SeatedHeadTests(unittest.TestCase):
    """With the head known, what rises over a seated head is a hand only out to the side of the body. On 11/5 at a desk
    1 m from the radar, a hand held up sitting was 0.36 m from the middle of the body, waving 0.40 m; standing up, the
    highest points were 0.13 m from it, read as a hand over the seated head, and that hand kept them sitting."""

    def shown(self, x, seated, y=2000, target=PERSON, body=BODY, z=200):
        hands = Hands()
        cloud = body + [hand(x=x, y=y, z=z, speed=0)]
        return [hands.frame([target], cloud, i * 100, head=lambda track: -100, seated=lambda track: seated)
                for i in range(10)][-1]

    def test_sitting_what_rises_right_over_the_body_is_not_a_hand(self):
        self.assertEqual(self.shown(0, seated=True), [])

    def test_sitting_a_hand_out_to_the_side_is_up(self):
        self.assertTrue(self.shown(-360, seated=True))

    def test_sitting_a_hand_held_straight_up_just_over_the_line_is_up(self):
        """11/5: held straight up sitting, the points were 0.11 m from the middle of the body, at 1.55 m, just over the line."""
        self.assertTrue(self.shown(0, seated=True, z=30))

    def test_a_hand_right_over_a_sitter_is_marked_close_in(self):
        """11/9: standing up 0.55 m from the radar, the head over the seated line was drawn as a hand 0.06 to 0.17 m from
        the body. Postures does not take such a hand as an arm."""
        hands = Hands()
        for i in range(10):
            hands.frame([PERSON], BODY + [hand(x=0, y=2000, z=30, speed=0)], i * 100, head=lambda track: -100, seated=lambda track: True)
        self.assertIn(PERSON["id"], hands.up)
        self.assertIn(PERSON["id"], hands.close_in)

    def test_one_out_to_the_side_is_not(self):
        hands = Hands()
        for i in range(10):
            hands.frame([PERSON], BODY + [hand(x=-360, y=2000, z=200, speed=0)], i * 100, head=lambda track: -100, seated=lambda track: True)
        self.assertIn(PERSON["id"], hands.up)
        self.assertNotIn(PERSON["id"], hands.close_in)

    def test_standing_whatever_is_over_the_head_is_a_hand(self):
        self.assertTrue(self.shown(0, seated=False))

    def test_points_right_at_the_radar_are_its_own_clutter(self):
        """11/5: at a desk 0.7 m off, points 0.1 m in front of the radar at its height drew a hand half the time."""
        close = {"id": 3, "x_mm": 0, "y_mm": 700, "z_mm": -300}
        body = [[x, y + 700 - 2000, z, v, n] for x, y, z, v, n in BODY]
        self.assertEqual(self.shown(-100, seated=False, y=100, target=close, body=body), [])
        self.assertTrue(self.shown(-100, seated=False, y=500, target=close, body=body))



class CoarseGridTests(unittest.TestCase):
    """11/5, 2.5 m off on the tall profile: heights land on lines 0.16 m apart, and a hand held up read on the one just
    under the head's line, 1.93 m against 1.95 m for someone 1.85 m tall."""

    FAR = {"id": 3, "x_mm": 0, "y_mm": 2500, "z_mm": -300}

    def shown(self, grid, y=2500):
        hands = Hands()
        hands.grid = grid
        target = {**self.FAR, "y_mm": y}
        body = [[x, yy + y - 2000, z, v, n] for x, yy, z, v, n in BODY]
        cloud = body + [hand(x=-300, y=y, z=300, speed=0)]
        return [hands.frame([target], cloud, i * 100, head=lambda track: 220, seated=lambda track: False) for i in range(10)][-1]

    def test_far_off_on_the_fine_grid_the_line_under_the_head_counts(self):
        self.assertTrue(self.shown(16))

    def test_not_nearer_in(self):
        self.assertEqual(self.shown(16, y=1500), [])

    def test_nor_on_the_old_grid(self):
        self.assertEqual(self.shown(8), [])

if __name__ == "__main__":
    unittest.main()


class FarToTheSide(unittest.TestCase):
    """Sitting, points over the head far out to the side of the body are something else (SEATED_FAR_M)."""

    def raised(self, side_mm):
        from s2i_hub.hands import Hands
        body = [[0, 1000, -600 + 50 * i, 0, 40] for i in range(6)]
        hand = [[side_mm, 1000, 200, 0, 40], [side_mm, 1000, 220, 0, 40]]
        return Hands._raised({"id": 1, "x_mm": 0, "y_mm": 1000}, body + hand, (0, 0), still=True, head_mm=0, by_head=True,
                             side_mm=220)

    def test_a_hand_out_to_the_side_counts(self):
        self.assertIsNotNone(self.raised(400))

    def test_a_thing_far_to_the_side_does_not(self):
        from s2i_hub.hands import SEATED_FAR_M
        self.assertIsNone(self.raised(SEATED_FAR_M * 1000 + 100))
