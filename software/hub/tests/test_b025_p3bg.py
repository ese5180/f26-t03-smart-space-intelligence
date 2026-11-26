"""B-025 after the review of P3BG: the body's height as the Hub keeps it from the last whole cloud (Bodies.seen), a helper
People hides beside someone held down (Postures._crowded), every filter of People (people._held), and new tracks begun
beside two at once (Postures._handovers).

Through the Hub's own path (GatewayState) as test_b025_state, the radar 1.63 m up on the 32-step grid, or the posture
rules alone as test_b025_postures. Heights are above the floor as the rules take them, positions in metres from the
radar. On code before the review these load and fail on what they check."""
import math
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from s2i_hub import protocol as p
from s2i_hub.postures import FLOOR, UPRIGHT
import test_b025_postures as alone
import test_b025_state as hub
import test_postures_b025 as rules
from test_b025_state import ME, down, posture_of, standing, walking_in

STILL_MS = 2000            # people.STILL_MS, CROWD_KEPT_MS postures', written out so that these load on older code
CROWD_KEPT_MS = 30_000
LYING = {**ME, "level": .35, "top": .45, "near": 4, "body": .3}
QUIET = {**ME, "near": 0, "level": 0, "top": 0, "body": None}   # lying still with no points of their own


class Room(hub.Room):
    def play(self, seconds, *people, cloud=True):
        """As test_b025_state's, and a person may be still (the radar stops their track dead, as People._still sees it) or
        absent (their number not in the frames that come). With cloud False only the first of each cloud's two parts
        comes, so no cloud is ever whole."""
        frames = int(seconds * 1000 / hub.FRAME_MS)
        shown = []
        for i in range(frames):
            f = i / max(frames - 1, 1)
            self.frame += 1
            now = [{k: hub.value(v, f) for k, v in person.items()} for person in people if not person.get("absent")]
            targets = [{"id": o["track"], "x_mm": round(o["x"] * 1000) + (0 if o.get("still") else 3 * (self.frame % 2)),
                        "y_mm": round(o["y"] * 1000), "z_mm": round((o["z"] - hub.RADAR_M) * 1000)} for o in now]
            motions = [{"track": o["track"], "near": o.get("near", 0), "toward": o.get("fast", 0), "away": 0, "mean_m_s": 0,
                        "height_m": o["level"] - hub.RADAR_M if o.get("near") else 0,
                        "top_m": o["top"] - hub.RADAR_M if o.get("near") else 0} for o in now]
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


def first_up(shown, track=1):
    return next((t for t, frame in shown if frame.get(track, (None,))[0] in UPRIGHT), None)


def told(room, since_ms):
    notes = room.care(since_ms)
    return (next((t for t, kind, _ in notes if kind == "care.check"), None),
            next((t for t, kind, _ in notes if kind == "care.alert"), None), [kind for _, kind, _ in notes])


class BodyFromTheLastWholeCloud(unittest.TestCase):
    """Review of P3BG, P0: the Hub reads the body from the clouds that came whole. With parts of every cloud lost since,
    the targets and the node's summaries still came, and each frame took the last body read as new: someone held down
    by their points was got up by their points and a body read up seconds or minutes before."""

    def test_a_body_read_up_before_the_clouds_stopped_coming_whole_does_not_get_them_up(self):
        room = Room()
        landed_ms = down(room)
        room.play(3, {**LYING, "body": .6})              # whole clouds: the body reads up, their points down
        room.play(8, {**LYING, "body": .6}, cloud=False)  # then part of every cloud goes missing
        risen = {**ME, "level": .95, "top": 1.4, "near": 6, "fast": 1, "body": .9}
        shown = room.play(30, risen, cloud=False)
        self.assertTrue(all(seen == FLOOR for seen in posture_of(shown, 1)), "no body seen up for 8 s and more")
        self.assertNotIn("care.cleared", told(room, landed_ms)[2])
        shown = room.play(5, risen)                      # whole clouds again, the body up in them
        up = first_up(shown)
        self.assertIsNotNone(up, "up on their own points and a body seen up now")
        self.assertLessEqual(up - shown[0][0], 3000)

    def test_their_own_body_read_up_in_whole_clouds_gets_them_up_as_before(self):
        """The same with every cloud whole: they get up on their points and their body, as the review left it."""
        room = Room()
        down(room)
        shown = room.play(3, {**LYING, "body": .6})
        self.assertTrue(all(seen == FLOOR for seen in posture_of(shown, 1)), "down first")
        shown = room.play(10, {**ME, "level": .95, "top": 1.4, "near": 6, "fast": 1, "body": .9})
        up = first_up(shown)
        self.assertIsNotNone(up)
        self.assertLessEqual(up - shown[0][0], 4000)


class HelperPeopleHide(unittest.TestCase):
    """Review of P3BG, P0: the guard against a helper's points (CROWD_M) saw only the tracks People showed. A helper's
    track begun beside the person down is hidden as part of them (people._one_body) until it gets clear, and the person
    was got up on the helper's points and still points, which are in theirs, as if alone."""

    @staticmethod
    def helper_hidden_beside_them():
        room = Room()
        landed_ms = down(room)
        # a track begins on a helper 0.7 m off, who the radar moves and who has points of their own; what the node sums
        # up round the person down, and the still points round them, are the helper's
        mine = {**ME, "level": .95, "top": 1.6, "near": 6, "fast": 1, "body": .95}
        return room, landed_ms, standing(2, .7, 2.0), mine

    def test_a_helper_whose_track_people_hide_keeps_them_down(self):
        room, landed_ms, helper, mine = self.helper_hidden_beside_them()
        shown = room.play(130, mine, helper)
        self.assertTrue(all(2 not in frame for _, frame in shown[10:]), "People hides the helper as part of them")
        self.assertTrue(all(seen == FLOOR for seen in posture_of(shown, 1)))
        check, alert, kinds = told(room, landed_ms - 20_000)
        self.assertNotIn("care.cleared", kinds)
        self.assertIsNotNone(check, "asked")
        self.assertIsNotNone(alert, "told")
        self.assertLessEqual(alert - landed_ms, 126_000)

    def test_a_helper_kneeling_beside_them_getting_up_does_not_get_them_up(self):
        """A helper kneels 0.7 m off and is read on the floor too; then stands, their points going up at once and their
        track's height three seconds later, as the tracker leaves it: a track read on the floor beside them was no
        guard, and the helper's points, still points included, got the person up before the helper's track read up."""
        room = Room()
        down(room)
        room.play(3, LYING, walking_in(2, .7, 2.0, from_x=2.5, from_y=2.0))
        kneeling = dict(track=2, x=.7, y=2.0, z=.45, level=.35, top=.45, near=4, fast=0, body=.3)
        shown = room.play(10, LYING, kneeling)
        self.assertEqual(shown[-1][1][2][0], FLOOR, "the helper kneeling is read on the floor")
        mine = {**ME, "level": .95, "top": 1.6, "near": 6, "fast": 1, "body": .95}
        up = {**kneeling, "level": 1.0, "top": 1.6, "near": 6, "fast": 3, "body": .95}
        shown = room.play(3, mine, up)
        shown += room.play(10, mine, {**up, "z": 1.3})
        self.assertTrue(all(seen == FLOOR for seen in posture_of(shown, 1)))

    def test_the_hidden_helpers_track_ending_beside_them_holds_them_down_a_while_after(self):
        """The radar then drops the helper's track, and their points stay in the person's summaries: someone was beside
        them a moment ago, shown or not, and may be still. CROWD_KEPT_MS on, where they went down, they are up."""
        room, _, helper, mine = self.helper_hidden_beside_them()
        shown = room.play(10, mine, helper)
        self.assertTrue(all(2 not in frame for _, frame in shown[10:]), "People hides the helper as part of them")
        ended_ms = room.t_ms
        shown = room.play(25, mine, {**helper, "absent": True})
        self.assertTrue(all(seen == FLOOR for seen in posture_of(shown, 1)))
        shown = room.play(15, mine, {**helper, "absent": True})
        up = first_up(shown)
        self.assertIsNotNone(up, "up on their own points once nobody has been there a while")
        self.assertGreaterEqual(up - ended_ms, CROWD_KEPT_MS - 1000)

    def test_a_track_left_behind_beside_them_does_not_hold_them_down(self):
        """A track the radar keeps where nobody is, still and with no points, beside where they went down: People hides
        it as nobody, and it does not keep them on the floor once they are up on their own points (on 11/4 two such held
        someone on the floor 30 s as they got up and walked off)."""
        room = Room()
        down(room)
        room.play(3, LYING, walking_in(2, .7, 2.0, from_x=2.5, from_y=2.0))
        room.play(5, LYING, standing(2, .7, 2.0))
        left = {**standing(2, .7, 2.0), "near": 0, "level": 0, "top": 0, "body": None, "still": True}
        before = room.play(40, LYING, left)              # the helper goes off; their track is left there
        self.assertEqual(posture_of(before, 1)[-1], FLOOR, "down first")
        shown = room.play(8, {**ME, "level": .95, "top": 1.4, "near": 6, "fast": 1, "body": .9}, left)
        self.assertTrue(all(2 not in frame for _, frame in shown), "the track left behind is hidden as nobody")
        up = first_up(shown)
        self.assertIsNotNone(up, "up on their own points and body")
        self.assertLessEqual(up - shown[0][0], 4000)


class EveryFilter(unittest.TestCase):
    """Review of P3BG, P1: People kept someone held down from being hidden as hollow, and no more. Its other filters went
    on: ten minutes with nobody seen moving at once, _still hid them as the radar stopped their track dead beside a
    helper whose track it moved. And the hold went by the number and where the posture rules last had it, so a number
    back after a break was held as them."""

    def test_ten_minutes_on_with_their_track_stopped_dead_beside_a_helper_both_stay_shown(self):
        room = Room()
        landed_ms = down(room)
        room.play(3, {**LYING, "still": True}, walking_in(2, .7, 2.0, from_x=2.5, from_y=2.0))
        # what the node sums up round them, and the still points round them, are the helper's
        mine = {**ME, "level": .9, "top": 1.6, "near": 6, "body": None, "still": True}
        shown = room.play(680, mine, standing(2, .7, 2.0))
        people = room.s.people
        t_ms = room.t_ms - hub.FRAME_MS
        self.assertTrue(people._alone(t_ms), "_still is in force: watched ten minutes, nobody seen moving at once")
        self.assertGreaterEqual(people._still_ms(people.tracks[1], t_ms), STILL_MS, "their track stopped dead")
        late = [frame for t, frame in shown if t >= 610_000]
        self.assertTrue(late)
        self.assertTrue(all(1 in frame and 2 in frame for frame in late), "both shown")
        self.assertTrue(all(frame[1][0] == FLOOR for frame in late), "on the floor")
        check, alert, kinds = told(room, landed_ms - 20_000)
        self.assertNotIn("care.cleared", kinds)
        self.assertIsNotNone(check, "asked")
        self.assertIsNotNone(alert, "told")
        self.assertLessEqual(check - landed_ms, 46_000)
        self.assertLessEqual(alert - landed_ms, 126_000)
        self.assertTrue(room.s.open_concerns(), "the concern about them is still open")

    def test_their_number_back_after_frames_came_without_it_is_a_track_begun_where_it_is(self):
        """Their number goes from the frames for 4 s and comes back half a metre off with no points, someone with
        points standing 1.8 m away. The radar never gave a number back within 3 s in 37 recordings (people._held): it
        may be anyone, and is a track begun where it is (review of P3BH, Postures._lapse). With nobody else near where
        they were, it takes over from theirs as a track begun on the spot does, the hold from when it came back. Until
        that review it was hidden as hollow, the posture rules having taken it up under the same number as it was."""
        room = Room()
        down(room)
        room.play(3, LYING, walking_in(2, 1.8, 2.0))
        shown = room.play(10, QUIET, standing(2, 1.8, 2.0))
        self.assertTrue(all(seen == FLOOR for seen in posture_of(shown, 1)), "kept shown and down while it is theirs")
        room.play(4, {**QUIET, "absent": True}, standing(2, 1.8, 2.0))
        back_ms = room.t_ms
        shown = room.play(10, {**QUIET, "x": .5}, standing(2, 1.8, 2.0))
        self.assertTrue(all(frame.get(1, (None,))[0] == FLOOR for _, frame in shown), "shown on the floor where it is")
        self.assertIn(1, getattr(room.s.people, "kept", set()))
        self.assertGreaterEqual(getattr(room.s.postures.tracks[1], "held_ms", None) or 0, back_ms, "held from then on")

    def test_their_track_begun_again_on_the_spot_alone_is_kept_shown_and_down(self):
        """With nobody else near, a new track begun where theirs ended is them: it takes the hold (_handovers), and
        People keeps it from then on."""
        room = Room()
        down(room)
        room.play(3, LYING, walking_in(2, 1.8, 2.0))
        room.play(5, QUIET, standing(2, 1.8, 2.0))
        shown = room.play(60, {**QUIET, "track": 5, "x": .05}, standing(2, 1.8, 2.0))
        self.assertTrue(all(frame.get(5, (None,))[0] == FLOOR for _, frame in shown))


class BegunBesideTwo(unittest.TestCase):
    """Review of P3BG: whether a new track alone can be the one that ended was decided one new track at a time, after the
    one before had taken its pick; and the track it took over from was thrown away even where the history stayed."""

    def test_two_side_by_side_both_begun_again_in_one_frame_take_no_floor_history(self):
        postures, t_ms = alone.down()
        t_ms, _ = rules.play(postures, t_ms, 10, **alone.LYING, others=[alone.helper(x=.6)])
        # both end, and two begin in the one frame: where the person is, and where the helper stands
        _, read = rules.play(postures, t_ms, 3, **alone.LYING, x=.05, track=3, others=[alone.helper(x=.6, track=4)])
        self.assertEqual(read[0][1], FLOOR, "the posture of the latest gone near it, as before")
        self.assertFalse(getattr(postures.tracks[3], "sunk", False), "nothing of the floor from either")
        self.assertFalse(getattr(postures.tracks[4], "sunk", False))
        self.assertIn(postures.of(4), UPRIGHT)
        handed = getattr(postures, "handed", {})
        self.assertTrue(1 in handed and 2 in handed, "both kept as tracks that ended there")

    def test_a_walker_ended_beside_them_as_their_track_began_again_gives_the_new_one_no_history(self):
        """Someone walks up 0.9 m from the person down; both tracks end in one frame and two begin, 0.6 m on from the
        walker and 0.3 m from the person. One at a time, the walker's took its own, and the person's new track was then
        taken as alone and given their history, though the walker's had ended within a metre of where they were."""
        postures, t_ms = alone.down()
        walker = dict(track=2, x=rules.lerp(2.5, .9), y=2.0, z=1.3, level=1.0, top=1.6, body=None, fast=5)
        t_ms, _ = rules.play(postures, t_ms, 2, **alone.LYING, others=[walker])
        on = {**alone.LYING, "track": 4, "x": -.3}
        _, read = rules.play(postures, t_ms, 3, z=1.3, level=1.0, top=1.6, body=None, near=6, fast=5, x=1.5, track=3, others=[on])
        self.assertFalse(getattr(postures.tracks[4], "sunk", False), "nothing of the floor from the person's")
        self.assertFalse(getattr(postures.tracks[3], "sunk", False))
        self.assertTrue(all(seen in UPRIGHT for _, seen in read[10:]), "the walker read as it shows itself")
        handed = getattr(postures, "handed", {})
        self.assertTrue(1 in handed and 2 in handed, "both kept as tracks that ended there")

    def test_both_gone_and_one_begun_between_them_takes_no_floor_history(self):
        postures, t_ms = alone.down()
        walker = dict(track=2, x=rules.lerp(2.5, .7), y=2.0, z=1.3, level=1.0, top=1.6, body=None, fast=5)
        t_ms, _ = rules.play(postures, t_ms, 2, **alone.LYING, others=[walker])
        _, read = rules.play(postures, t_ms, 3, z=1.3, level=1.0, top=1.6, body=None, near=6, fast=5, x=rules.lerp(.6, 2.0),
                             track=3)
        self.assertFalse(getattr(postures.tracks[3], "sunk", False))
        up = next((t for t, seen in read if seen in UPRIGHT), None)
        self.assertIsNotNone(up)
        self.assertLessEqual(up - read[0][0], 1500)
        self.assertIn(1, getattr(postures, "handed", {}), "the one it took the posture of is kept")
        self.assertIn(2, postures.tracks, "and the other stays as it was")

    def test_one_track_gone_and_one_begun_on_the_spot_carries_the_history(self):
        """Alone, lying still with no points, the tracker ends their track and begins another on the spot."""
        postures, t_ms = alone.down()
        t_ms, _ = rules.play(postures, t_ms, 5, z=.95, level=0, top=0, body=None, near=0)
        _, read = rules.play(postures, t_ms, 60, z=.95, level=0, top=0, body=None, near=0, x=.05, track=2)
        self.assertTrue(all(seen == FLOOR for _, seen in read))
        self.assertTrue(postures.tracks[2].sunk)
        self.assertEqual(getattr(postures.tracks[2], "held_ms", None), t_ms, "held under the new number from when it began")


if __name__ == "__main__":
    unittest.main()
