"""B-025 after the review of P3BH: the walls of a drawn room, which choose before People (state._in_the_room); a number
People has had a break in, which starts again in the posture rules and the body's still points (Postures.since,
Bodies.forget); and the body's still points as they are dated (Bodies.seen, Bodies.since).

Through the Hub's own path (GatewayState) as test_b025_state, the radar 1.63 m up on the 32-step grid, or Bodies alone.
Heights are above the floor as the rules take them, positions in metres from the radar, which stands at the room's
origin. On code before the review these load and fail on what they check, but for the controls said to pass there."""
import math
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from s2i_hub import protocol as p
from s2i_hub.postures import FLOOR, UPRIGHT, Bodies
import test_b025_state as hub
from test_b025_state import ME, down, lerp, posture_of, standing, walking_in

CROWD_KEPT_MS = 30_000   # postures.CROWD_KEPT_MS, written out so that these load on older code
LYING = {**ME, "level": .35, "top": .45, "near": 4, "body": .3}
QUIET = {**ME, "near": 0, "level": 0, "top": 0, "body": None}   # lying still with no points of their own
# a wall 0.1 m past where they lie, at x = 0.1: the margin the walls allow a track ends at x = 0.4
WALLS = [(-3.0, .3), (.1, .3), (.1, 4.5), (-3.0, 4.5)]


class Room(hub.Room):
    def play(self, seconds, *people, cloud=True):
        """As test_b025_state's, and a person may be still (the radar stops their track dead), absent (their number not
        in the frames that come) or untracked (their still points in the cloud, and no track: a helper the radar has
        none for). With cloud False no cloud is ever whole."""
        frames = int(seconds * 1000 / hub.FRAME_MS)
        shown = []
        for i in range(frames):
            f = i / max(frames - 1, 1)
            self.frame += 1
            now = [{k: hub.value(v, f) for k, v in person.items()} for person in people if not person.get("absent")]
            tracked = [o for o in now if not o.get("untracked")]
            targets = [{"id": o["track"], "x_mm": round(o["x"] * 1000) + (0 if o.get("still") else 3 * (self.frame % 2)),
                        "y_mm": round(o["y"] * 1000), "z_mm": round((o["z"] - hub.RADAR_M) * 1000)} for o in tracked]
            motions = [{"track": o["track"], "near": o.get("near", 0), "toward": o.get("fast", 0), "away": 0, "mean_m_s": 0,
                        "height_m": o["level"] - hub.RADAR_M if o.get("near") else 0,
                        "top_m": o["top"] - hub.RADAR_M if o.get("near") else 0} for o in tracked]
            self.send(p.TARGETS, source="live_radar", seq=0, frame=self.frame, targets=targets, motions=motions, motion=None)
            points = []
            for o in now:
                if o.get("body") is not None:
                    points += [[round((o["x"] + dx) * 1000), round(o["y"] * 1000), round((o["body"] - hub.RADAR_M) * 1000), 0, 20]
                               for dx in (-.05, 0, .05)]
            self.send(p.POINTS, frame=self.frame, part=0, parts=1 if cloud else 2, points=points)
            here = self.s.frame["targets"] if self.s.frame and self.s.frame["t_ms"] == self.t_ms else []
            shown.append((self.t_ms, {t["id"]: (t["posture"], t["x_mm"] / 1000, t["y_mm"] / 1000) for t in here}))
            self.t_ms += hub.FRAME_MS
        return shown

    def stall(self, seconds):
        """No frame comes for this long, the link stalled; the radar's own frames go on being numbered."""
        self.t_ms += int(seconds * 1000)
        self.frame += int(seconds * 1000 / hub.FRAME_MS)


def told(room, since_ms):
    notes = room.care(since_ms)
    return (next((t for t, kind, _ in notes if kind == "care.check"), None),
            next((t for t, kind, _ in notes if kind == "care.alert"), None), [kind for _, kind, _ in notes])


def first_up(shown, track=1):
    return next((t for t, frame in shown if frame.get(track, (None,))[0] in UPRIGHT), None)


def fallen(room, *others):
    """Standing 2 m off, then down to the floor in a second with the points falling fast, the track going down with
    them, and lying there 10 s with a few points: on the floor as before the B-025 rules, by the track's height. Returns
    when they were down."""
    stand = dict(track=1, x=0.0, y=2.0, z=1.3, level=1.0, top=1.6, near=6, fast=1, body=1.0)
    room.play(20, stand, *others)
    room.play(1, {**stand, "z": lerp(1.3, .3), "level": lerp(1.0, .3), "top": lerp(1.6, .45), "fast": 8, "body": lerp(1.0, .25)},
              *others)
    landed_ms = room.t_ms
    room.play(10, {**stand, "z": .3, "level": .3, "top": .4, "near": 3, "fast": 0, "body": .25}, *others)
    return landed_ms


class AgainstAWall(unittest.TestCase):
    """Review of P3BH, P1: the walls of a drawn room chose before People. With anyone inside, a track past the walls'
    margin went, though it had been inside, and the person held down whose track slipped a little past the wall went
    with it: from the posture rules, the page and care."""

    def test_down_against_a_wall_their_track_past_its_margin_stays_shown_and_down_with_someone_inside(self):
        room = Room()
        room.s.outline = WALLS
        landed_ms = down(room)
        self.assertEqual(room.s.frame["targets"][0]["posture"], FLOOR, "read on the floor by their own points")
        room.play(3, LYING, walking_in(2, -1.5, 2.5, from_x=-2.5, from_y=4.0))
        room.play(2, {**LYING, "x": lerp(0, .45)}, standing(2, -1.5, 2.5))
        # their track 0.35 m past the wall; and a reflection beside it, past the wall too, held by nothing
        reflection = dict(track=3, x=.9, y=2.6, z=1.3, level=1.0, top=1.6, near=3, fast=1, body=None)
        shown = room.play(120, {**LYING, "x": .45}, standing(2, -1.5, 2.5), reflection)
        self.assertTrue(all(frame.get(1, (None,))[0] == FLOOR for _, frame in shown), "shown on the floor throughout")
        self.assertTrue(all(2 in frame for _, frame in shown), "and the person inside")
        self.assertTrue(all(3 not in frame for _, frame in shown), "a track past the walls that nothing holds goes as before")
        self.assertIn(1, room.s.people.kept)
        self.assertEqual(room.s.postures.tracks[1].last[0], shown[-1][0], "the posture rules had them in the last frame")
        check, alert, kinds = told(room, landed_ms - 20_000)
        self.assertNotIn("care.cleared", kinds)
        self.assertIsNotNone(check, "asked")
        self.assertIsNotNone(alert, "told")
        self.assertLessEqual(check - landed_ms, 46_000)
        self.assertLessEqual(alert - landed_ms, 126_000)


class BackAfterABreak(unittest.TestCase):
    """Review of P3BH, P1: People started a number again once a frame came without it, or none came for longer than it
    keeps a track, but the posture rules took it up under the same number for 30 s, and the body's still points kept
    under it too: whoever had it next took up the floor, the hold and the body of the one before, where they were or
    anywhere else."""

    def test_someone_else_taking_their_number_elsewhere_takes_nothing_of_theirs(self):
        """The radar leaves their number out of the frames that come for 4 s, then gives it to someone walking in and
        standing 2.9 m off, with points of their own: shown as anyone is, read as they show themselves, and nothing of
        the floor, the hold or the body under it. What was known of the person down stays where they were, for a track
        begun there."""
        room = Room()
        down(room)
        self.assertEqual(room.s.frame["targets"][0]["posture"], FLOOR, "read on the floor by their own points")
        room.play(3, LYING, walking_in(2, 1.8, 2.0))
        room.play(5, LYING, standing(2, 1.8, 2.0))
        room.play(4, {**LYING, "absent": True}, standing(2, 1.8, 2.0))
        back_ms = room.t_ms
        other = dict(track=1, x=lerp(3.6, 2.4), y=lerp(4.0, 3.6), z=1.3, level=1.0, top=1.6, near=6, fast=4, body=None)
        shown = room.play(2, other, standing(2, 1.8, 2.0))
        shown += room.play(10, {**other, "x": 2.4, "y": 3.6, "fast": 1, "body": .95}, standing(2, 1.8, 2.0))
        self.assertTrue(all(1 in frame for _, frame in shown[15:]), "shown, as anyone with points of their own is")
        self.assertNotIn(FLOOR, posture_of(shown, 1), "never read on the floor of the one before")
        self.assertIn(posture_of(shown, 1)[-1], UPRIGHT)
        entry = room.s.postures.tracks[1]
        self.assertFalse(getattr(entry, "sunk", False))
        self.assertIsNone(getattr(entry, "held_ms", None))
        self.assertNotIn(1, getattr(room.s.people, "kept", set()))
        self.assertTrue(all(t >= back_ms for t, _ in room.s.bodies.still.get(1, ())), "no still point kept from before")
        lapsed = list(getattr(room.s.postures, "lapsed", {}).values())
        self.assertTrue(any(old.posture == FLOOR and math.hypot(old.last[1], old.last[2] - 2.0) < .1 for old in lapsed),
                        "the one before kept where they were")

    def test_their_number_back_where_they_were_after_one_frame_without_it_alone_keeps_them_shown_and_down(self):
        """One frame comes without their number, lying still with no points beside someone with points: back where it
        was with nobody else near, it is a track begun there, which takes over from theirs as one begun on the spot
        does, the hold too, from then on (People hid it as hollow, kept no more as it had been left out)."""
        room = Room()
        down(room)
        self.assertEqual(room.s.frame["targets"][0]["posture"], FLOOR, "read on the floor by their own points")
        room.play(3, LYING, walking_in(2, 1.8, 2.0))
        room.play(10, QUIET, standing(2, 1.8, 2.0))
        room.play(.1, {**QUIET, "absent": True}, standing(2, 1.8, 2.0))
        shown = room.play(20, QUIET, standing(2, 1.8, 2.0))
        self.assertTrue(all(frame.get(1, (None,))[0] == FLOOR for _, frame in shown), "shown on the floor throughout")
        self.assertIn(1, room.s.people.kept)
        self.assertGreater(room.s.postures.tracks[1].held_ms, shown[0][0] - hub.FRAME_MS, "held from when it came back")

    def test_after_the_link_stalled_alone_they_stay_shown_and_down(self):
        """No frame comes for 2 s, longer than People keeps a track: every number starts again, and theirs, back where
        it was with nobody else near, takes up what was known of them."""
        room = Room()
        down(room)
        self.assertEqual(room.s.frame["targets"][0]["posture"], FLOOR, "read on the floor by their own points")
        room.play(3, LYING, walking_in(2, 1.8, 2.0))
        room.play(10, QUIET, standing(2, 1.8, 2.0))
        room.stall(2)
        shown = room.play(20, QUIET, standing(2, 1.8, 2.0))
        self.assertTrue(all(frame.get(1, (None,))[0] == FLOOR for _, frame in shown), "shown on the floor throughout")
        self.assertTrue(room.s.postures.tracks[1].sunk)
        self.assertIn(1, room.s.people.kept)

    def test_after_the_link_stalled_beside_someone_the_one_beside_them_takes_nothing_of_theirs(self):
        """The same with someone standing 0.7 m off: either number back may be either person. Each is a track begun
        where it is, and what the points said of the floor goes to neither (_handovers, alone): the one beside them is
        never read on the floor. What it costs: their own number, its track at seated height, reads as that height says
        from then on, as before the B-025 rules; their old record stays where they were (lapsed)."""
        room = Room()
        down(room)
        self.assertEqual(room.s.frame["targets"][0]["posture"], FLOOR, "read on the floor by their own points")
        room.play(3, LYING, walking_in(2, .7, 2.0, from_x=2.5, from_y=2.0))
        room.play(10, {**LYING, "level": .9, "top": 1.6, "near": 6, "body": None}, standing(2, .7, 2.0))
        self.assertTrue(room.s.postures.tracks[1].sunk, "held down by their points before")
        room.stall(2)
        shown = room.play(10, {**LYING, "level": .9, "top": 1.6, "near": 6, "body": None}, standing(2, .7, 2.0))
        self.assertFalse(room.s.postures.tracks[1].sunk, "nothing of what the points said, as it may be the other")
        self.assertNotIn(FLOOR, posture_of(shown, 2))
        self.assertFalse(room.s.postures.tracks[2].sunk)

    def test_after_a_break_the_one_beside_them_nearer_the_radar_they_stay_shown_and_down(self):
        """On the floor by the track's height, someone standing 0.6 m nearer the radar; the link stalls 2 s, or the
        frames come without their number for 3 s. People starts their number again after the one nearer the radar, and
        took it, begun beside that one, for part of that body and hid it from then on. Kept as down in the last frame
        that came with it, it is shown in the first frame back (People._back), and the posture rules take it for a
        track begun there, which takes up their record where they were."""
        for gap in ("stall", "frames without it"):
            with self.subTest(gap=gap):
                room = Room()
                helper = standing(2, 0.0, 1.4)
                landed_ms = fallen(room, walking_in(2, 0.0, 1.4, from_x=1.5, from_y=.8))
                still = dict(track=1, x=0.0, y=2.0, z=.3, level=.3, top=.4, near=2, fast=0, body=None)
                room.play(5, still, helper)
                self.assertEqual(room.s.postures.of(1), FLOOR, "on the floor by the track's height")
                if gap == "stall":
                    room.stall(2)
                else:
                    room.play(3, {**still, "absent": True}, helper)
                shown = room.play(30, {**still, "x": .05}, helper)
                self.assertTrue(all(frame.get(1, (None,))[0] == FLOOR for _, frame in shown), "shown on the floor throughout")
                check, alert, kinds = told(room, landed_ms - 20_000)
                self.assertNotIn("care.cleared", kinds)
                self.assertIsNotNone(check)

    def test_after_the_radar_numbers_again_no_still_point_from_before_is_kept(self):
        """The radar starts again and its numbers with it: number 1 is someone standing 2.2 m off now, and the still
        points of the person down that were kept under it are not theirs."""
        room = Room()
        down(room)
        room.play(3, LYING)
        room.frame = 1   # the radar started again: its numbers too (state._targets)
        new_ms = room.t_ms
        room.play(.5, dict(track=1, x=2.0, y=3.0, z=1.3, level=1.0, top=1.6, near=6, fast=1, body=.95))
        self.assertTrue(room.s.bodies.still.get(1), "their still points are kept from now")
        self.assertTrue(all(t >= new_ms for t, _ in room.s.bodies.still[1]), "and none from before")


class RedLine(unittest.TestCase):
    """Starting a number again after a break must not read anyone on the floor later than e671cb4, which took the number
    up as it was. Someone down as the old rules read it, by the track's own height, keeps FLOOR through a break back
    where they were, alone or beside someone (the number takes up its own record, but for what the points said of the
    floor). This passes on e671cb4 too: it is the same as there."""

    def test_on_the_floor_by_the_track_lying_still_back_where_they_were_after_a_stall_read_floor_at_once(self):
        for others in ((), (standing(2, .7, 2.0),)):
            with self.subTest(beside=bool(others)):
                room = Room()
                landed_ms = fallen(room, *others)
                still = dict(track=1, x=0.0, y=2.0, z=.3, level=.3, top=.4, near=2, fast=0, body=None)
                room.play(5, still, *others)
                self.assertEqual(room.s.postures.of(1), FLOOR, "on the floor by the track's height")
                room.stall(2)
                shown = room.play(30, {**still, "x": .05}, *others)
                self.assertEqual(posture_of(shown, 1), [FLOOR] * len(shown), "on the floor from the first frame back")
                check, alert, kinds = told(room, landed_ms - 20_000)
                self.assertNotIn("care.cleared", kinds)
                self.assertIsNotNone(check)

    def test_on_the_floor_by_their_points_alone_back_where_they_were_after_a_frame_without_them(self):
        """Down by their own points, the track at seated height, alone: back after a frame without it, where it was."""
        room = Room()
        down(room)
        self.assertEqual(room.s.frame["targets"][0]["posture"], FLOOR, "read on the floor by their own points")
        room.play(.1, {**LYING, "absent": True})
        shown = room.play(30, LYING)
        self.assertEqual(posture_of(shown, 1), [FLOOR] * len(shown))


class BodyAsSeen(unittest.TestCase):
    """Review of P3BH, P1: the body's height is the median of the still points round them over BODY_MS. A whole cloud
    with none near them was dated as a new sight of the body all the same, and kept a helper's still points from up to
    BODY_MS before as theirs now: what got them up could be that old, and not theirs."""

    def test_a_cloud_with_no_still_point_near_them_is_no_new_sight_of_their_body(self):
        bodies = Bodies()
        here = [{"id": 1, "x_mm": 0, "y_mm": 2000}]
        high = [[dx, 2000, -500, 0, 20] for dx in (-50, 0, 50)]
        elsewhere = [[2500, 3500, -500, 0, 20]]
        for t_ms in range(0, 1000, 100):
            bodies.frame(here, high, t_ms)
        self.assertEqual(getattr(bodies, "seen", {}).get(1), 900)
        for t_ms in range(1000, 1800, 100):
            bodies.frame(here, elsewhere, t_ms)
        self.assertEqual(getattr(bodies, "seen", {}).get(1), 900, "nothing still near them since")
        self.assertEqual(getattr(bodies, "since", {}).get(1), 0, "and the reading sums up still points from 0 on")
        bodies.frame(here, high, 2500)
        self.assertEqual(getattr(bodies, "seen", {}).get(1), 2500)
        self.assertEqual(getattr(bodies, "since", {}).get(1), 500, "the oldest still point that reading sums up")

    def test_a_helpers_still_points_do_not_get_them_up_later_for_clouds_with_none_near_them(self):
        """A helper stands 0.6 m from the person down, their still points round the person, and walks off; whole
        clouds come with no still point near the person, who is lying quiet. Then the points round the person rise for
        3 s, with nothing still among them: no body of theirs has been seen up, only the helper's, 2.5 s and more
        before. Dated by the clouds that came since, the helper's body stood for theirs, and got them up."""
        room = Room()
        down(room)
        self.assertEqual(room.s.frame["targets"][0]["posture"], FLOOR, "read on the floor by their own points")
        quiet = {**LYING, "body": None}
        room.play(3, quiet, walking_in(2, .6, 2.0, from_x=2.5, from_y=2.0))
        room.play(3, quiet, standing(2, .6, 2.0))
        away = dict(track=2, x=lerp(.6, 3.0), y=lerp(2.0, 3.5), z=1.3, level=1.0, top=1.6, near=6, fast=5, body=None)
        room.play(1.5, quiet, away)
        room.play(1, quiet, {**away, "x": 3.0, "y": 3.5, "fast": 1, "body": .95})
        shown = room.play(4, {**quiet, "level": .95, "top": 1.4, "near": 6, "fast": 1},
                          {**away, "x": 3.0, "y": 3.5, "fast": 1, "body": .95})
        self.assertTrue(all(seen == FLOOR for seen in posture_of(shown, 1)))

    def test_up_on_their_own_whole_clouds_up_as_before(self):
        """Alone, they get up: their points and their still points up, in whole clouds."""
        room = Room()
        landed_ms = down(room)
        shown = room.play(5, LYING)
        self.assertTrue(all(seen == FLOOR for seen in posture_of(shown, 1)), "down first")
        shown = room.play(10, {**ME, "level": .95, "top": 1.4, "near": 6, "fast": 1, "body": .9})
        up = first_up(shown)
        self.assertIsNotNone(up)
        self.assertLessEqual(up - shown[0][0], 4000)
        self.assertGreater(up, landed_ms)

    def test_a_helper_who_goes_still_and_is_hidden_keeps_them_down_a_while(self):
        """Control: a helper's track begins beside them (People takes it for part of them and hides it, seeing it
        moved as a body), and then the radar stops it dead: People sees it moving no more, and its still points and
        the points round the person are the helper's. They stay down CROWD_KEPT_MS from the last frame it was seen
        moving (Postures._ended_beside). After that, the still points of a helper nobody counts can get them up where
        they went down: the trade-off of a helper with no track of their own."""
        room = Room()
        down(room)
        self.assertEqual(room.s.frame["targets"][0]["posture"], FLOOR, "read on the floor by their own points")
        mine = {**ME, "level": .95, "top": 1.6, "near": 6, "fast": 1, "body": .95}
        shown = room.play(10, mine, standing(2, .7, 2.0))
        self.assertTrue(all(2 not in frame for _, frame in shown[10:]), "People hides the helper as part of them")
        moved_ms = room.t_ms
        shown = room.play(CROWD_KEPT_MS / 1000 - 1, mine, {**standing(2, .7, 2.0), "still": True})
        self.assertNotIn(2, getattr(room.s.people, "bodies", {2}), "no longer seen moving as a body")
        self.assertTrue(all(seen == FLOOR for t, seen in zip((t for t, _ in shown), posture_of(shown, 1))
                            if t < moved_ms + CROWD_KEPT_MS - 2000))

    @unittest.expectedFailure
    def test_a_helper_kneeling_whose_track_ends_and_who_then_stands_does_not_get_them_up(self):
        """A known gap, kept: a helper kneels 0.7 m off and is read on the floor; the radar ends their track as they
        kneel, and they stand with none, their points and still points round the person. A track read on the floor
        when it ended is not taken for someone else there (Postures._ended_beside: on 11/4 the second track of a body
        lying down, so taken, held someone getting up on the floor 30 s), so the helper's points get them up."""
        room = Room()
        down(room)
        self.assertEqual(room.s.frame["targets"][0]["posture"], FLOOR, "read on the floor by their own points")
        room.play(3, LYING, walking_in(2, .7, 2.0, from_x=2.5, from_y=2.0))
        kneeling = dict(track=2, x=.7, y=2.0, z=.45, level=.35, top=.45, near=4, fast=0, body=.3)
        room.play(10, LYING, kneeling)
        room.play(.5, LYING, {**kneeling, "absent": True})
        mine = {**ME, "level": .95, "top": 1.6, "near": 6, "fast": 1, "body": .95}
        shown = room.play(20, mine, {**kneeling, "untracked": True, "body": .95})
        self.assertTrue(all(seen == FLOOR for seen in posture_of(shown, 1)))


if __name__ == "__main__":
    unittest.main()
