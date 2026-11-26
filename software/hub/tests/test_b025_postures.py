"""B-025 after the review of P3BF, in the posture rules alone: getting up by their own points (_points_up), the track
handed on (_new_track), and people low but not on the floor (_sank).

Heights are above the floor as the rules take them, the radar 1.46 m up, on the 32-step grid where the body's still
points tell, 2 m from the radar unless said. The helpers are test_postures_b025's."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from s2i_hub.postures import FLOOR, UPRIGHT
from test_postures_b025 import cycle, first, lerp, play, postures_on

LYING = dict(z=.95, level=.35, top=.45, body=.3, near=4)   # their track left at seated height


def down(postures=None, x=0.0, y=2.0, others=()):
    """Seated 40 s, sliding slowly to the floor over 8 s with no fast points, then 8 s lying there: read on the floor
    by their own points, the track left at seated height. Returns the time after."""
    postures = postures or postures_on()
    t_ms, _ = play(postures, 0, 40, z=.95, level=.8, top=1.05, body=.75, x=x, y=y, others=others)
    t_ms, _ = play(postures, t_ms, 8, z=.95, level=lerp(.8, .35), top=lerp(1.05, .45), body=lerp(.75, .3), x=x, y=y,
                   others=others)
    t_ms, _ = play(postures, t_ms, 8, **LYING, x=x, y=y, others=others)
    assert postures.of(1) == FLOOR
    return postures, t_ms


def helper(x=.7, y=2.0, track=2, **more):
    return dict(track=track, x=x, y=y, z=1.3, level=1.0, top=1.6, body=1.0, fast=1, **more)


class NotUpOnSomeoneElsesPoints(unittest.TestCase):
    """Review of P3BF, P0: after 120 s with someone upright within 1.2 m, the floor went on that person's points."""

    def test_someone_beside_them_for_ten_minutes_never_gets_them_up(self):
        postures, t_ms = down()
        t_ms, _ = play(postures, t_ms, 3, **LYING, others=[helper()])
        # what the node sums up round them, and the still points round them, are the helper's
        _, read = play(postures, t_ms, 600, z=.95, level=.95, top=1.6, body=.95, near=6, others=[helper()])
        self.assertTrue(all(seen == FLOOR for _, seen in read))

    def test_no_body_read_is_no_sign_of_being_up(self):
        """Alone, their points high in every frame, but the body's still points read nothing: body=None counted as no
        low body, and let them up."""
        postures, t_ms = down()
        _, read = play(postures, t_ms, 60, z=.95, level=.95, top=1.4, body=None, near=6)
        self.assertTrue(all(seen == FLOOR for _, seen in read))

    def test_a_few_high_frames_then_silence_are_not_someone_up(self):
        """Five high samples, then nothing: the window asked for points neither throughout nor now."""
        postures, t_ms = down()
        t_ms, _ = play(postures, t_ms, 3, z=.95, level=0, top=0, body=.9, near=0)
        t_ms, read = play(postures, t_ms, .5, z=.95, level=.95, top=1.4, body=.9, near=6)
        _, more = play(postures, t_ms, 1.5, z=.95, level=0, top=0, body=.9, near=0)
        self.assertTrue(all(seen == FLOOR for _, seen in read + more))

    def test_the_helpers_own_track_ending_beside_them_does_not_get_them_up(self):
        """The radar drops the helper's track and their points stay in the person's summaries: someone was beside them
        a moment ago, and may be still. Only CROWD_KEPT_MS on, with the track where they went down, are they up."""
        postures, t_ms = down()
        t_ms, _ = play(postures, t_ms, 10, z=.95, level=.95, top=1.6, body=.95, near=6, others=[helper()])
        ended_ms = t_ms
        t_ms, read = play(postures, t_ms, 25, z=.95, level=.95, top=1.6, body=.95, near=6)
        self.assertTrue(all(seen == FLOOR for _, seen in read))
        _, read = play(postures, t_ms, 10, z=.95, level=.95, top=1.6, body=.95, near=6)
        up = first(read, "sit") or first(read, "stand")
        self.assertIsNotNone(up)
        self.assertGreaterEqual(up - ended_ms, 29_000)

    def test_with_the_helper_walked_off_their_own_points_get_them_up(self):
        """A helper whose track is seen going off is not there any more: once they are further than CROWD_M, the
        person's own points say."""
        postures, t_ms = down()
        t_ms, _ = play(postures, t_ms, 10, z=.95, level=.95, top=1.6, body=.95, near=6, others=[helper()])
        t_ms, read = play(postures, t_ms, 3, z=.95, level=.95, top=1.4, body=.95, near=6, others=[helper(x=lerp(.7, 2.5))])
        self.assertEqual(read[5][1], FLOOR, "not while the helper is still within CROWD_M (0.7 m on to 1.0 m)")
        _, read = play(postures, t_ms, 10, z=.95, level=.95, top=1.4, body=.95, near=6, fast=2, others=[helper(x=2.5)])
        self.assertIn(postures.of(1), UPRIGHT)
        self.assertLessEqual(next(t for t, seen in read if seen in UPRIGHT) - t_ms, 4000)

    def test_walking_off_from_where_they_were_lets_the_track_go_to_its_height(self):
        """Up with someone beside them and walking away: once the track is a walk from where they went down, its height
        says, as before. Held down while walking, care followed the track as someone crawling, and took the concern
        about them along."""
        postures, t_ms = down()
        t_ms, _ = play(postures, t_ms, 5, z=lerp(.95, 1.3), level=.95, top=1.5, body=.95, near=6, fast=3, others=[helper()])
        _, read = play(postures, t_ms, 3, z=1.3, level=1.0, top=1.5, body=None, near=6, fast=5, x=lerp(0, 1.5),
                       others=[helper()])
        self.assertIn(postures.of(1), UPRIGHT)
        up = next(t for t, seen in read if seen in UPRIGHT)
        self.assertLessEqual(up - t_ms, 2500, "at 0.8 m from where they were, not later")


class HandedOn(unittest.TestCase):
    """Review of P3BF, P1: a new track took what the points had said of the floor from the latest track gone within a
    metre, whoever's it was."""

    def test_two_crossing_the_walker_does_not_take_the_floor_from_the_one_down(self):
        """Someone walks past the person down; the tracker drops both and begins one on the walker. It took the history
        of the one down, the latest to go, and was held on the floor."""
        postures, t_ms = down()
        walker = dict(track=2, x=lerp(2.0, .5), y=2.0, z=1.3, level=1.0, top=1.6, body=None, fast=5)
        t_ms, _ = play(postures, t_ms, 3, **LYING, others=[walker])
        t_ms, _ = play(postures, t_ms, .1, **LYING)   # the walker's track ends a frame before theirs
        _, read = play(postures, t_ms, 3, z=1.3, level=1.0, top=1.6, body=1.0, near=6, fast=5, x=lerp(.4, .0), track=3)
        self.assertIn(postures.of(3), UPRIGHT)
        self.assertLessEqual(next(t for t, seen in read if seen in UPRIGHT) - t_ms, 1500)
        self.assertFalse(postures.tracks[3].sunk)

    def test_a_track_begun_beside_someone_standing_takes_nothing_of_the_floor(self):
        """The track of the person down ends with a helper standing 0.6 m off, and one begins between them on the
        helper's points: it was held on the floor by the history it took, the helper beside it."""
        postures, t_ms = down()
        t_ms, _ = play(postures, t_ms, 10, **LYING, others=[helper(x=.6)])
        _, read = play(postures, t_ms, 30, z=1.3, level=1.0, top=1.6, body=1.0, near=6, x=.4, track=3, others=[helper(x=.6)])
        up = next((t for t, seen in read if seen in UPRIGHT), None)
        self.assertIsNotNone(up, "read up as its height says")
        self.assertLessEqual(up - t_ms, 1500)
        self.assertTrue(all(seen in UPRIGHT for t, seen in read if t > up))
        self.assertFalse(postures.tracks[3].sunk)

    def test_their_own_track_begun_again_on_the_spot_keeps_them_down(self):
        """Alone, lying still with no points, the tracker ends their track and begins another where it was."""
        postures, t_ms = down()
        t_ms, _ = play(postures, t_ms, 5, z=.95, level=0, top=0, body=None, near=0)
        _, read = play(postures, t_ms, 60, z=.95, level=0, top=0, body=None, near=0, x=.05, track=2)
        self.assertTrue(all(seen == FLOOR for _, seen in read))


class LowButNotOnTheFloor(unittest.TestCase):
    """People low down who are not on the floor, with the track left at their seated or standing height so that only
    the points could put them there. Synthetic: no recording has them labelled close enough for the new rule. The
    labelled ones replayed (11/18 kneeling 2.0 m off, three people; seated reaching, nine seat trials and four at a
    desk; lowering a hand, ten) gained no floor reading (replays of 11/25, b025v2). Each also checks that the same
    seconds sliding to the floor are read there, so that the rule is in force."""

    def stays_up(self, before, low, minutes=3):
        postures = postures_on()
        t_ms, _ = play(postures, 0, 40, **before)
        _, read = play(postures, t_ms, minutes * 60, **low)
        self.assertNotIn(FLOOR, [seen for _, seen in read])
        postures, _ = down()   # and the rule in force
        self.assertEqual(postures.of(1), FLOOR)

    def test_a_low_stool(self):
        """Seat 0.3 m up: the hips and thighs that low, the body's middle at 0.45 to 0.55 m, the head 1.0 m."""
        self.stays_up(dict(z=1.3, level=1.0, top=1.6, body=1.0),
                      dict(z=.95, level=cycle(.45, .5, .55), top=cycle(.95, 1.0, 1.05), body=cycle(.45, .5, .55)))

    def test_crouching(self):
        """Down on the heels, the head 0.9 to 1.0 m up, the body's points 0.4 to 0.5 m."""
        self.stays_up(dict(z=1.3, level=1.0, top=1.6, body=1.0),
                      dict(z=1.1, level=cycle(.42, .48), top=cycle(.88, .95, 1.0), body=cycle(.41, .45, .5)))

    def test_kneeling(self):
        """Upright on the knees: the head 1.2 m, the body 0.5 to 0.6 m."""
        self.stays_up(dict(z=1.3, level=1.0, top=1.6, body=1.0),
                      dict(z=1.1, level=cycle(.5, .55, .6), top=cycle(1.15, 1.2, 1.25), body=cycle(.5, .55, .6)))

    def test_reaching_down_to_the_floor_from_a_chair(self):
        """Seated, a hand down to the floor now and then: the points' mean and the highest point dip as the back bends,
        the body stays on the seat."""
        self.stays_up(dict(z=.95, level=.8, top=1.05, body=.75),
                      dict(z=.95, level=cycle(.8, .5, .35, .45, .7), top=cycle(1.05, .85, .7, .75, .95),
                           body=cycle(.7, .6, .55, .6, .7)))

    def test_further_off_than_the_grid_is_fine_it_does_not_put_anyone_down(self):
        """3 m off, where heights land on lines 0.19 m apart: the slide that is read at 2 m is not (b025check S1 to S5)."""
        postures = postures_on()
        _, read = play(postures, 0, 40, z=.95, level=.8, top=1.05, body=.75, y=3.0)
        _, read = play(postures, 40_000, 8, z=.95, level=lerp(.8, .35), top=lerp(1.05, .45), body=lerp(.75, .3), y=3.0)
        _, more = play(postures, 48_000, 20, **LYING, y=3.0)
        self.assertNotIn(FLOOR, [seen for _, seen in read + more])
        postures, _ = down()
        self.assertEqual(postures.of(1), FLOOR)


if __name__ == "__main__":
    unittest.main()
