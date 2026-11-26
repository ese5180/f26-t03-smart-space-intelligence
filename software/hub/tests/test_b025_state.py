"""B-025 through the Hub's own path (GatewayState): the frames go through People, then the posture rules, then care,
as they do live (review of P3BF: a person the posture rules held on the floor by their own points was hidden by People
first, and the floor let go on the points of someone standing beside them).

The radar is 1.63 m up, which the rules take as 1.46 m (RULES_LOW_M), on the 32-step grid ("fine-tall") where the body's
still points tell. Heights here are above the floor as the rules take them, positions in metres from the radar."""
import math
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.postures import FLOOR, UPRIGHT, Track
from s2i_hub.rooms import DEFAULT_RADAR
from s2i_hub.state import GatewayState

RADAR_M = 1.46
FRAME_MS = 100


def value(v, f):
    return v(f) if callable(v) else v


def lerp(a, b):
    return lambda f: a + (b - a) * f


class Room:
    """A GatewayState fed tracks packets and, after each, the frame's point cloud."""

    def __init__(self):
        self.s = GatewayState("gw-1", "gateway", "10.0.0.2:7402", radar={**DEFAULT_RADAR, "height": 1.63})
        self.s.connection(True, 0)
        self.seq = self.frame = self.t_ms = 0
        self.notes = []
        self.send(p.NODE_STATUS, **dict(zip(p.STATUS_FIELDS, range(9))), source="live_radar", profile="fine-tall")

    def send(self, kind, **fields):
        self.seq += 1
        packet = {"kind": kind, "gateway_boot_id": 1, "gateway_seq": self.seq, "gateway_uptime_ms": 1000 + self.t_ms, **fields}
        self.notes += [(self.t_ms, kind, detail) for kind, detail in self.s.packet(packet, self.t_ms)]

    def play(self, seconds, *people):
        """people are dicts of track, x and y, z (the track's own height), level and top (the node's mean and highest point
        near it), near (how many points it counted), fast and body (the height of their still points, or None for none);
        each a value or a function of how far through (0 to 1). Returns [(t_ms, {track: (posture, x, y)} shown)]."""
        frames = int(seconds * 1000 / FRAME_MS)
        shown = []
        for i in range(frames):
            f = i / max(frames - 1, 1)
            self.frame += 1
            now = [{k: value(v, f) for k, v in person.items()} for person in people]
            # the radar moves every track a few millimetres from frame to frame: one it stops dead is nobody beside one
            # it moves (People._still), which is not what these are about
            targets = [{"id": o["track"], "x_mm": round(o["x"] * 1000) + 3 * (self.frame % 2), "y_mm": round(o["y"] * 1000),
                        "z_mm": round((o["z"] - RADAR_M) * 1000)} for o in now]
            motions = [{"track": o["track"], "near": o.get("near", 0), "toward": o.get("fast", 0), "away": 0, "mean_m_s": 0,
                        "height_m": o["level"] - RADAR_M if o.get("near") else 0,
                        "top_m": o["top"] - RADAR_M if o.get("near") else 0} for o in now]
            self.send(p.TARGETS, source="live_radar", seq=0, frame=self.frame, targets=targets, motions=motions, motion=None)
            points = []
            for o in now:
                if o.get("body") is not None:   # their still points, a hand's width apart
                    points += [[round((o["x"] + dx) * 1000), round(o["y"] * 1000), round((o["body"] - RADAR_M) * 1000), 0, 20]
                               for dx in (-.05, 0, .05)]
            self.send(p.POINTS, frame=self.frame, part=0, parts=1, points=points)
            here = self.s.frame["targets"] if self.s.frame and self.s.frame["t_ms"] == self.t_ms else []
            shown.append((self.t_ms, {t["id"]: (t["posture"], t["x_mm"] / 1000, t["y_mm"] / 1000) for t in here}))
            self.t_ms += FRAME_MS
        return shown

    def care(self, since_ms=0):
        return [(t_ms, kind, detail) for t_ms, kind, detail in self.notes if kind.startswith("care.") and t_ms >= since_ms]


ME = dict(track=1, x=0.0, y=2.0, z=.95)   # their track stays at seated height throughout, as the tracker can leave it


def down(room, *others):
    """Seated 40 s on a chair 2 m off, sliding slowly to the floor over 8 s with no fast points, then 8 s lying there
    with points of their own. Returns when they were down."""
    room.play(40, {**ME, "level": .8, "top": 1.05, "near": 5, "body": .75}, *others)
    room.play(8, {**ME, "level": lerp(.8, .35), "top": lerp(1.05, .45), "near": 5, "body": lerp(.75, .3)}, *others)
    landed_ms = room.t_ms
    room.play(8, {**ME, "level": .35, "top": .45, "near": 4, "body": .3}, *others)
    return landed_ms


def walking_in(track, to_x, to_y, from_x=2.6, from_y=3.6, seconds=3):
    """Someone walking in upright from further off than a body's length, as anyone counts by doing."""
    return dict(track=track, x=lerp(from_x, to_x), y=lerp(from_y, to_y), z=1.3, level=1.0, top=1.6, near=6, fast=4, body=None)


def standing(track, x, y):
    return dict(track=track, x=x, y=y, z=1.3, level=1.0, top=1.6, near=6, fast=1, body=.95)


def posture_of(shown, track):
    return [frame.get(track, (None,))[0] for _, frame in shown]


class KeptShown(unittest.TestCase):
    """People filters the tracks before the posture rules see them, and hid a track with no points while someone else
    had points: the person held on the floor by their own points under a track at seated height went with it."""

    def room_with_them_down(self):
        room = Room()
        down(room)
        self.assertEqual(room.s.frame["targets"][0]["posture"], FLOOR, "read on the floor by their own points")
        room.play(3, {**ME, "level": .35, "top": .45, "near": 4, "body": .3}, walking_in(2, 1.8, 2.0))
        return room

    def test_down_with_no_points_beside_someone_with_points_they_stay_shown_and_on_the_floor(self):
        room = self.room_with_them_down()
        shown = room.play(60, {**ME, "near": 0, "level": 0, "top": 0, "body": None}, standing(2, 1.8, 2.0))
        self.assertTrue(all(1 in frame for _, frame in shown), "the person down is shown throughout")
        self.assertTrue(all(seen == FLOOR for seen in posture_of(shown, 1)))
        self.assertTrue(all(2 in frame for _, frame in shown), "and the person with points beside them too")

    def test_a_track_begun_beside_them_walking_off_leaves_them_shown_where_they_went_down(self):
        """A new track begins beside them and walks off, while theirs stays where they were with no points. People took
        theirs for left behind (_one_body) and hid it, as it was when they got up and walked off themselves. But a helper
        standing beside them with no track of their own gets one as they move, and walks off just so, while the person
        down gives no points at all (review of P3BG: no filter hides someone held down while it is plainly their track).
        So theirs stays shown on the floor where they went down, and care goes on asking until staff look; the walker
        is read by what it shows itself. That costs a track left on the floor for as long as the radar keeps it, when
        it was them who walked off."""
        room = self.room_with_them_down()
        shown = room.play(20, {**ME, "near": 0, "level": 0, "top": 0, "body": None}, standing(2, 1.8, 2.0))
        self.assertTrue(all(posture_of(shown, 1)[i] == FLOOR for i in range(len(shown))))
        left = {**ME, "near": 0, "level": 0, "top": 0, "body": None}
        up = dict(track=3, x=lerp(.3, 1.0), y=lerp(2.0, 3.4), z=1.3, level=1.0, top=1.6, near=6, fast=4, body=None)
        room.play(4, left, standing(2, 1.8, 2.0), up)
        shown = room.play(15, left, standing(2, 1.8, 2.0), {**up, "x": 1.0, "y": 3.4, "fast": 1, "body": .95})
        self.assertTrue(all(frame.get(1, (None,))[0] == FLOOR for _, frame in shown), "shown on the floor throughout")
        self.assertTrue(all(math.hypot(frame[1][1], frame[1][2] - 2.0) <= .1 for _, frame in shown),
                        "where they went down")
        self.assertTrue(all(2 in frame and 3 in frame for _, frame in shown[-50:]))
        self.assertTrue(all(frame[3][0] in UPRIGHT for _, frame in shown[-50:]), "the walker read as it shows itself")

    def test_after_the_radar_numbers_again_no_one_else_is_kept_under_their_old_number(self):
        room = self.room_with_them_down()
        shown = room.play(10, {**ME, "near": 0, "level": 0, "top": 0, "body": None}, standing(2, 1.8, 2.0))
        self.assertTrue(all(posture_of(shown, 1)[i] == FLOOR for i in range(len(shown))))
        room.frame = 1   # the radar started again: its numbers too (state._targets)
        # number 1 now on nothing with no points, half a metre from where they were; someone with points under 2
        ghost = dict(track=1, x=.5, y=2.0, z=.95, near=0, level=0, top=0, body=None)
        shown = room.play(10, ghost, standing(2, 1.8, 2.0))
        self.assertEqual(room.s.people.sunk, {}, "nothing held over from before the new numbers")
        self.assertTrue(all(1 not in frame for _, frame in shown[30:]), "hidden as hollow, as anything with no points")
        self.assertTrue(all(posture_of(shown, 1)[i] != FLOOR for i in range(len(shown))))


class ByOwnFill(unittest.TestCase):
    def test_our_own_tracker_holds_down_someone_their_points_put_there(self):
        """tracking.own_fill: someone held on the floor by their own points is held down by our own tracker too, as
        someone heard going down is (state._fill)."""
        room = Room()
        s = room.s
        kept = {}

        class Fill:
            tracks = []

            def frame(self, now_ms, points, down):
                kept["down"] = set(down)
                return [], []
        s.fill, s.fill_ids = Fill(), {7: 1}
        entry = s.postures.tracks[1] = Track()
        entry.posture, entry.sunk = FLOOR, True
        s._fill({"targets": [{"id": 1}]}, [], 0)
        self.assertEqual(kept["down"], {7})


class Helped(unittest.TestCase):
    """Someone stays beside the person down, as a helper does: their points and still points are in the person's own
    summaries. Until review of P3BF those let the floor go 120 s on, and care took that for getting up."""

    def test_someone_staying_beside_them_does_not_end_the_concern_and_staff_are_told_on_time(self):
        room = Room()
        landed_ms = down(room)
        room.play(3, {**ME, "level": .35, "top": .45, "near": 4, "body": .3}, walking_in(2, .7, 2.0, from_x=2.5, from_y=2.0))
        # the helper 0.7 m off: what the node sums up round the person down is theirs now, and so are the still points
        shown = room.play(600, {**ME, "level": .9, "top": 1.6, "near": 6, "body": None}, standing(2, .7, 2.0))
        self.assertTrue(all(seen == FLOOR for seen in posture_of(shown, 1)))
        notes = room.care(landed_ms - 20_000)
        kinds = [kind for _, kind, _ in notes]
        self.assertNotIn("care.cleared", kinds)
        check = next((t for t, kind, _ in notes if kind == "care.check"), None)
        alert = next((t for t, kind, _ in notes if kind == "care.alert"), None)
        self.assertIsNotNone(check, "asked")
        self.assertIsNotNone(alert, "told")
        self.assertLessEqual(check - landed_ms, 46_000)
        self.assertLessEqual(alert - landed_ms, 126_000)

    def test_their_number_given_to_the_helper_who_walks_off_leaves_the_concern_where_they_are(self):
        """The radar moves the number of the person down onto the helper beside them, whose own track ends, and the
        helper walks off with it and stops a few metres away. The concern stays where the person is: it is not ended
        as moving, nor as upright where the helper stands."""
        room = Room()
        landed_ms = down(room)
        room.play(3, {**ME, "level": .35, "top": .45, "near": 4, "body": .3}, walking_in(2, .7, 2.0, from_x=2.5, from_y=2.0))
        room.play(30, {**ME, "level": .9, "top": 1.6, "near": 6, "body": None}, standing(2, .7, 2.0))
        helper = dict(track=1, z=1.3, level=1.0, top=1.6, near=6, fast=1, body=.95)
        room.play(1, {**helper, "x": lerp(0, .7), "y": 2.0, "z": lerp(.95, 1.3)})      # onto the helper; theirs ends
        room.play(1.5, {**helper, "x": .7, "y": 2.0})
        room.play(3, {**helper, "x": lerp(.7, 2.8), "y": lerp(2.0, 3.0), "fast": 4, "body": None})   # walking off
        room.play(150, {**helper, "x": 2.8, "y": 3.0})
        notes = room.care(landed_ms - 20_000)
        self.assertNotIn("care.cleared", [kind for _, kind, _ in notes])
        alert = next(((t, d) for t, kind, d in notes if kind == "care.alert"), None)
        self.assertIsNotNone(alert, "staff are told")
        self.assertLessEqual(alert[0] - landed_ms, 126_000)
        self.assertLessEqual(math.hypot(alert[1]["x"] - 0, alert[1]["y"] - 2.0), 1.0, "told about where they are")

    def test_their_number_given_to_the_helper_who_stays_beside_them_keeps_them_on_the_floor(self):
        """The same, the helper staying where they stood, 0.7 m from the person, with that number: it is not read up
        there, where the person went down, and the concern goes on to staff."""
        room = Room()
        landed_ms = down(room)
        room.play(3, {**ME, "level": .35, "top": .45, "near": 4, "body": .3}, walking_in(2, .7, 2.0, from_x=2.5, from_y=2.0))
        room.play(30, {**ME, "level": .9, "top": 1.6, "near": 6, "body": None}, standing(2, .7, 2.0))
        helper = dict(track=1, z=1.3, level=1.0, top=1.6, near=6, fast=1, body=.95)
        room.play(1, {**helper, "x": lerp(0, .7), "y": 2.0, "z": lerp(.95, 1.3)})
        shown = room.play(150, {**helper, "x": .7, "y": 2.0})
        self.assertTrue(all(seen == FLOOR for seen in posture_of(shown, 1)))
        notes = room.care(landed_ms - 20_000)
        self.assertNotIn("care.cleared", [kind for _, kind, _ in notes])
        alert = next((t for t, kind, _ in notes if kind == "care.alert"), None)
        self.assertIsNotNone(alert, "told")
        self.assertLessEqual(alert - landed_ms, 126_000)


if __name__ == "__main__":
    unittest.main()
