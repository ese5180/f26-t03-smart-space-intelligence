"""B-025: on the floor by a track's own points, where its own height or the highest point near it says otherwise.

Heights are above the floor as the rules take them, with the radar 1.46 m up, on the 16-bin grid where the body's still
points tell (Bodies), 2 m from the radar unless said."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.postures import FLOOR, SIT, UPRIGHT, Postures

FRAME_MS = 100
CROWD_KEPT_MS = 30_000   # postures.CROWD_KEPT_MS, written out so that these load and fail on what they check on older code
RADAR_M = 1.46


def target(height_m, x=0.0, y=2.0, track=1):
    return {"id": track, "x_mm": int(x * 1000), "y_mm": int(y * 1000), "z_mm": round((height_m - RADAR_M) * 1000)}


def told(level_m, top_m, near=5, fast=0, track=1):
    """The node's summary of the points near a track: their mean height and the highest of them."""
    if not near:
        return {"track": track, "near": 0, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": 0, "top_m": 0}
    return {"track": track, "near": near, "toward": fast, "away": 0, "mean_m_s": 0, "height_m": level_m - RADAR_M,
            "top_m": top_m - RADAR_M}


def value(v, f, i):
    return v(f, i) if callable(v) else v


def lerp(a, b):
    return lambda f, i: a + (b - a) * f


def cycle(*values):
    return lambda f, i: values[i % len(values)]


def play(postures, start_ms, seconds, z, level, top, body, near=5, fast=0, x=0.0, y=2.0, track=1, others=()):
    """Frames for this long from start_ms. x and y are where the track is, z its own height, level and top the node's mean and highest point
    near it, body the median of its still points or None, near the points the node counted; each a value or a function of
    how far through (0 to 1) and the frame's number. others are more tracks, each a dict of the same. Returns the time
    after and (t_ms, posture of this track) for each frame."""
    frames = int(seconds * 1000 / FRAME_MS)
    mine = dict(z=z, level=level, top=top, body=body, near=near, fast=fast, x=x, y=y, track=track)
    read = []
    for i in range(frames):
        f = i / max(frames - 1, 1)
        t_ms = start_ms + i * FRAME_MS
        everyone = [mine, *others]
        targets = [target(value(o["z"], f, i), value(o.get("x", 0.0), f, i), value(o.get("y", 2.0), f, i), o["track"])
                   for o in everyone]
        motions = [told(value(o["level"], f, i), value(o["top"], f, i), value(o.get("near", 5), f, i), o.get("fast", 0), o["track"])
                   for o in everyone]
        bodies = {o["track"]: value(o.get("body"), f, i) for o in everyone}
        postures.frame(targets, RADAR_M, t_ms, motions, body=bodies.get)
        read.append((t_ms, postures.of(track)))
    return start_ms + frames * FRAME_MS, read


def postures_on(grid=16):
    postures = Postures()
    postures.grid = grid
    return postures


def first(read, posture):
    return next((t_ms for t_ms, seen in read if seen == posture), None)


class SlidingOffAChair(unittest.TestCase):
    """Sitting on a chair 2 m off, then sliding slowly down to the floor with no fast points, the track left at its seated
    height all the while: the old rules read them sitting throughout."""

    def seated(self, postures, z=.95):
        t_ms, _ = play(postures, 0, 40, z=z, level=.8, top=1.05, body=.75)
        self.assertEqual(postures.of(1), SIT)
        return t_ms

    @staticmethod
    def slide(postures, t_ms, seconds=8, z=.95):
        return play(postures, t_ms, seconds, z=z, level=lerp(.8, .35), top=lerp(1.05, .45), body=lerp(.75, .3))

    @staticmethod
    def lying(postures, t_ms, seconds, z=.95, near=4, track=1):
        return play(postures, t_ms, seconds, z=z, level=.35, top=.45, body=.3, near=near, track=track)

    def down(self, postures=None):
        postures = postures or postures_on()
        t_ms = self.seated(postures)
        t_ms, _ = self.slide(postures, t_ms)
        landed_ms = t_ms
        t_ms, read = self.lying(postures, t_ms, 8)
        return postures, t_ms, landed_ms, read

    def test_their_own_points_put_them_on_the_floor(self):
        postures, _, landed_ms, read = self.down()
        at = first(read, FLOOR)
        self.assertIsNotNone(at, "read sitting on the floor")
        self.assertLessEqual(at - landed_ms, 6000)
        self.assertEqual(postures.of(1), FLOOR)

    def test_lying_still_with_no_points_they_stay_there(self):
        postures, t_ms, _, _ = self.down()
        t_ms, read = play(postures, t_ms, 300, z=.95, level=0, top=0, body=None, near=0)
        self.assertTrue(all(seen == FLOOR for _, seen in read))

    def test_getting_up_again_reads_up_soon(self):
        postures, t_ms, _, _ = self.down()
        self.assertEqual(postures.of(1), FLOOR)
        t_ms, read = play(postures, t_ms, 8, z=lerp(.95, 1.3), level=.95, top=1.4, body=.9, fast=4)
        self.assertIn(postures.of(1), UPRIGHT)
        up = next(t for t, seen in read if seen in UPRIGHT)
        self.assertLessEqual(up - read[0][0], 4000)

    def test_an_arm_raised_on_the_floor_does_not_get_them_up(self):
        postures, t_ms, _, _ = self.down()
        _, read = play(postures, t_ms, 10, z=.95, level=.7, top=1.2, body=.3, fast=2)
        self.assertTrue(all(seen == FLOOR for _, seen in read))

    def test_someone_come_to_stand_over_them_does_not_get_them_up(self):
        postures, t_ms, _, _ = self.down()
        carer = dict(track=2, x=2.5, y=2.0, z=1.3, level=1.0, top=1.6, body=1.0, fast=3)
        t_ms, _ = play(postures, t_ms, 3, z=.95, level=.35, top=.45, body=.3, near=4, others=[carer])   # walking over
        self.assertEqual(postures.of(2), "stand")
        beside = {**carer, "x": .7}
        # their points and still points round the one down now take in the carer's
        t_ms, read = play(postures, t_ms, 20, z=.95, level=.9, top=1.6, body=.6, others=[beside])
        self.assertTrue(all(seen == FLOOR for _, seen in read))
        # the same points with nobody beside them are someone up, CROWD_KEPT_MS after the carer's track ended beside
        # them (review of P3BF: not at once, as a helper whose own track ended may be there still)
        _, read = play(postures, t_ms, CROWD_KEPT_MS / 1000 + 6, z=.95, level=.9, top=1.6, body=.6)
        self.assertIn(postures.of(1), UPRIGHT)
        self.assertGreaterEqual(next(t for t, seen in read if seen in UPRIGHT) - t_ms, CROWD_KEPT_MS - 1000)

    def test_standing_together_they_stay_down_until_the_other_steps_away(self):
        """Got up with someone beside them, who stays. This test asserted that they were let up after 120 s on what may
        be the other person's points; the review of P3BF took that release out: they stay down, care asking and telling,
        until the other has been away CROWD_KEPT_MS."""
        postures, t_ms, _, _ = self.down()
        beside = dict(track=2, x=.7, y=2.0, z=1.3, level=1.0, top=1.6, body=1.0, fast=3)
        t_ms, _ = play(postures, t_ms, 3, z=.95, level=.35, top=.45, body=.3, near=4, others=[beside])
        t_ms, read = play(postures, t_ms, 150, z=.95, level=.9, top=1.6, body=.9, others=[beside])
        self.assertTrue(all(seen == FLOOR for _, seen in read))
        away = {**beside, "x": 2.5}
        _, read = play(postures, t_ms, CROWD_KEPT_MS / 1000 + 6, z=.95, level=.9, top=1.6, body=.9, others=[away])
        self.assertIn(postures.of(1), UPRIGHT)
        self.assertLessEqual(next(t for t, seen in read if seen in UPRIGHT) - t_ms, CROWD_KEPT_MS + 4000)

    def test_a_track_handed_on_as_they_slide_still_sees_them_come_down(self):
        postures = postures_on()
        t_ms = self.seated(postures)
        t_ms, _ = play(postures, t_ms, 4, z=.95, level=lerp(.8, .58), top=lerp(1.05, .75), body=lerp(.75, .53))
        t_ms, _ = play(postures, t_ms, 4, z=.95, level=lerp(.58, .35), top=lerp(.75, .45), body=lerp(.53, .3), track=2)
        self.lying(postures, t_ms, 8, track=2)
        self.assertEqual(postures.of(2), FLOOR)

    def test_where_the_body_does_not_tell_nothing_changes(self):
        """On the old 8-bin grid the body's still points are not used, so neither is this."""
        postures, _, _, read = self.down(postures_on(grid=8))
        self.assertNotIn(FLOOR, [seen for _, seen in read])


class BesideSomethingHigh(unittest.TestCase):
    """Going down slowly where a reflection shows 1.6 m up within 0.8 m in three frames of five, all along: the track
    reads low, but the highest point near it says no."""

    @staticmethod
    def stray(own_level, own_top):
        """Eight points of theirs, and in three frames of five the reflection with them."""
        def level(f, i):
            own = own_level(f, i) if callable(own_level) else own_level
            return (8 * own + 1.6) / 9 if i % 5 < 3 else own
        def top(f, i):
            return 1.6 if i % 5 < 3 else (own_top(f, i) if callable(own_top) else own_top)
        return level, top

    def test_their_own_points_say_floor(self):
        postures = postures_on()
        level, top = self.stray(1.0, 1.6)
        t_ms, _ = play(postures, 0, 40, z=1.3, level=level, top=top, body=1.0, near=9)
        level, top = self.stray(lerp(1.0, .3), lerp(1.6, .45))
        t_ms, read = play(postures, t_ms, 6, z=lerp(1.3, .4), level=level, top=top, body=lerp(1.0, .3), near=9)
        level, top = self.stray(.3, .45)   # a mean of 0.44 m in the frames with the reflection
        t_ms, more = play(postures, t_ms, 15, z=.4, level=level, top=top, body=.3, near=9)
        self.assertEqual(postures.of(1), FLOOR)
        self.assertLessEqual(first(read + more, FLOOR) - (t_ms - 15_000), 6000)


class KeptDownByTheirPoints(unittest.TestCase):
    def test_the_track_rising_alone_does_not_get_them_up(self):
        """Read on the floor by the track, which then reads high while their points stay down."""
        postures = postures_on()
        t_ms, _ = play(postures, 0, 40, z=1.3, level=1.0, top=1.6, body=1.0)
        t_ms, _ = play(postures, t_ms, 3, z=lerp(1.3, .35), level=lerp(1.0, .3), top=lerp(1.6, .45), body=lerp(1.0, .25))
        t_ms, _ = play(postures, t_ms, 10, z=.35, level=.3, top=.45, body=.25)
        self.assertEqual(postures.of(1), FLOOR)
        _, read = play(postures, t_ms, 20, z=.9, level=.3, top=.45, body=.25)
        self.assertTrue(all(seen == FLOOR for _, seen in read))


class SittingStaysOff(unittest.TestCase):
    """What seated people have read, with the track left at sitting height so only the new rule could say floor."""

    def stays_up(self, level, top, body, minutes=5, before=(.8, 1.05, .75)):
        postures = postures_on()
        t_ms, _ = play(postures, 0, 40, z=.95, level=before[0], top=before[1], body=before[2])
        _, read = play(postures, t_ms, minutes * 60, z=.95, level=level, top=top, body=body)
        self.assertNotIn(FLOOR, [seen for _, seen in read])

    def test_behind_a_desk_as_on_11_21(self):
        """2.4 m off, the legs hidden: the points' median 0.60 m, 0.17 m lower than before, the highest 0.42 to 0.77 m
        and the body 0.43 to 0.78 m."""
        self.stays_up(level=cycle(.55, .6, .65), top=cycle(.42, .59, .77), body=cycle(.43, .6, .78), before=(.77, 1.0, .7))

    def test_low_points_with_the_body_up_on_a_seat(self):
        self.stays_up(level=.45, top=.6, body=.45)

    def test_a_low_body_with_the_points_up_on_a_seat(self):
        self.stays_up(level=.55, top=.6, body=.3)

    def test_low_all_along_is_not_coming_down(self):
        self.stays_up(level=.45, top=.6, body=.35, before=(.45, .6, .35))

    def test_a_low_track_beside_an_upright_one_is_one_person(self):
        postures = postures_on()
        sitter = dict(track=2, x=.17, z=.95, level=.8, top=1.05, body=.75)
        t_ms, _ = play(postures, 0, 40, z=.95, level=.8, top=1.05, body=.75, others=[sitter])
        _, read = play(postures, t_ms, 30, z=.95, level=lerp(.8, .35), top=lerp(1.05, .45), body=lerp(.75, .3), others=[sitter])
        self.assertIn(postures.of(2), UPRIGHT)
        self.assertNotIn(FLOOR, [seen for _, seen in read])


class LeftBehind(unittest.TestCase):
    def test_walking_out_low_then_no_points_is_not_the_floor(self):
        """11/18: walked out, the points low for the last half second, then none, and the track left where it was."""
        postures = postures_on()
        t_ms, _ = play(postures, 0, 40, z=1.3, level=1.0, top=1.6, body=1.0)
        t_ms, _ = play(postures, t_ms, .5, z=.9, level=.4, top=.55, body=.3)
        _, read = play(postures, t_ms, 60, z=.9, level=0, top=0, body=None, near=0)
        self.assertNotIn(FLOOR, [seen for _, seen in read])


if __name__ == "__main__":
    unittest.main()
