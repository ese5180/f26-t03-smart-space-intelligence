"""The floor rules against what the review of 11/23 found could end or stall a concern about someone down (Bug表
B-002..B-007, B-021, B-023, B-024): none of these may make a real floor event be missed, only delayed."""
from datetime import datetime
import unittest

from s2i_hub import protocol as p
from s2i_hub.care import ALERT, CHECK, CareWatch
from s2i_hub.settings import DEFAULTS, merged

from tests.test_care_gaps import ON_FLOOR, Room

STANDING = {"x_mm": 100, "y_mm": 2000, "z_mm": -170}
SOFA = {"id": "sofa", "name": "Sofa", "kind": "sofa", "x0": -1.0, "y0": 2.3, "x1": 1.0, "y1": 3.3}
BED = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -1.0, "y0": 2.3, "x1": 1.0, "y1": 3.3}


def kinds(room):
    return [kind for _, kind, _ in room.notes if kind.startswith("care.")]


class LostOnTheFloor(unittest.TestCase):
    def test_a_track_lost_seconds_after_going_down_is_still_asked_about(self):
        """B-002: read on the floor at 8.5 s, the track lost at 13 s: dropped as a passing track, never asked."""
        room = Room()
        t = room.run(5_000, [{"id": 1, **STANDING, "vx_mm_s": 400}], 0)
        t = room.run(13_000, [{"id": 1, **ON_FLOOR}], t)
        room.run(300_000, [], t)
        self.assertEqual(kinds(room)[:2], ["care.check", "care.alert"])

    def test_a_gap_before_the_first_question_does_not_end_it(self):
        """B-003: 30 s on the floor, a 3 s gap, the radar no longer tracking them after: nothing was ever said."""
        room = Room()
        t = room.run(30_000, [{"id": 1, **ON_FLOOR}], 0)
        t = room.gap(t + 3000, t)
        room.run(400_000, [], t)
        self.assertEqual(kinds(room)[:2], ["care.check", "care.alert"])

    def test_a_flaky_link_cannot_keep_putting_the_question_off(self):
        """B-003: a 2.5 s gap every 30 s restarted the wait each time, so they were never asked."""
        room = Room()
        t = 0
        while t < 600_000:
            t = room.run(t + 30_000, [{"id": 1, **ON_FLOOR}], t)
            t = room.gap(t + 2500, t)
        self.assertIn("care.alert", kinds(room))

    def test_staff_are_told_on_time_while_the_radar_is_silent(self):
        """B-004: asked at 40 s, frames stopped at 50 s for 10 min: no alert until frames came back."""
        room = Room()
        t = room.run(50_000, [{"id": 1, **ON_FLOOR}], 0)
        room.gap(t + 600_000, t)
        alerts = [(when, detail) for when, kind, detail in room.notes if kind == "care.alert"]
        self.assertTrue(alerts)
        self.assertLessEqual(alerts[0][0], 130_000)
        self.assertTrue(alerts[0][1]["radar_silent"])

    def test_the_number_moving_to_someone_else_does_not_end_the_alarm(self):
        """B-005: staff told, the same track number jumped 2.4 m onto someone standing and the alarm was cleared."""
        room = Room()
        t = room.run(130_000, [{"id": 1, **ON_FLOOR}], 0)
        self.assertIn("care.alert", kinds(room))
        room.run(t + 10_000, [{"id": 1, "x_mm": 2500, "y_mm": 2000, "z_mm": -170}], t)
        self.assertNotIn("care.cleared", kinds(room))
        self.assertEqual(room.state.care.snapshot(t + 10_000)["stage"], ALERT)

    def test_getting_up_where_they_were_still_ends_it(self):
        room = Room()
        t = room.run(130_000, [{"id": 1, **ON_FLOOR}], 0)
        room.run(t + 10_000, [{"id": 1, "x_mm": 150, "y_mm": 2050, "z_mm": -170}], t)
        self.assertIn("care.cleared", kinds(room))


class LyingInABedOrSofaArea(unittest.TestCase):
    """The user's decision of 11/24 (B-023, B-151): someone low in a drawn bed or sofa area is lying there, not on the
    floor, with the bed and sofa rules on or off; out of the areas, the floor rule as ever."""
    NOON = int(datetime(2026, 11, 22, 12, 0).timestamp() * 1000)
    INSIDE = {"id": 1, "x_mm": 100, "y_mm": 2800, "z_mm": -1040}

    def floor_notes(self, zones, rest_on):
        room = Room(zones, merged(DEFAULTS, {"rest": {"enabled": rest_on}}), start_ms=self.NOON)
        room.run(self.NOON + 300_000, [self.INSIDE], self.NOON, step=500)
        return [kind for _, kind, detail in room.notes if kind.startswith("care.") and detail.get("rule") != "still"
                and detail.get("place") not in ("bed", "sofa")]

    def test_low_in_a_bed_area_is_not_asked_about_as_a_fall(self):
        for rest_on in (True, False):
            self.assertEqual(self.floor_notes([BED], rest_on), [], rest_on)

    def test_low_in_a_sofa_area_is_not_asked_about_as_a_fall_with_the_sofa_rules_off_either(self):
        """B-023 had the floor rule kept here with the rules off; the user chose otherwise on 11/24."""
        for rest_on in (True, False):
            self.assertEqual(self.floor_notes([SOFA], rest_on), [], rest_on)

    def test_low_with_no_area_is_asked_about(self):
        self.assertEqual(self.floor_notes([], True)[:2], ["care.check", "care.alert"])

    def edge(self, zone, rest_on, low_y_mm):
        """Standing in the area 4 s, then low at low_y_mm (its line is at y 3.3 m) for 305 s: the floor rule's notes."""
        room = Room([zone], merged(DEFAULTS, {"rest": {"enabled": rest_on}}), start_ms=self.NOON)
        t = room.run(self.NOON + 4000, [{"id": 1, "x_mm": 100, "y_mm": 2900, "z_mm": STANDING["z_mm"]}], self.NOON)
        room.run(t + 305_000, [{"id": 1, "x_mm": 100, "y_mm": low_y_mm, "z_mm": ON_FLOOR["z_mm"]}], t, step=500)
        return [kind for _, kind, detail in room.notes if kind.startswith("care.") and detail.get("rule") != "still"
                and detail.get("place") not in ("bed", "sofa")]

    def test_down_just_outside_the_line_after_being_in_the_area_is_asked_about(self):
        """Review of P3K: in the area, then down 0.1 m outside its line: the area someone was confirmed in keeps them
        0.15 m past it, and they were never asked about. The floor rule goes by the point and the line, no margin."""
        for zone in (BED, SOFA):
            for rest_on in (True, False):
                self.assertEqual(self.edge(zone, rest_on, 3400)[:2], ["care.check", "care.alert"], (zone["kind"], rest_on))

    def wobble(self, zone, out_s, in_s, room=None, t=None, seconds=305):
        """Low on the line: out_s just outside it (y 3.4 m), then in_s just inside (y 3.2 m), over and over."""
        if room is None:
            room = Room([zone], merged(DEFAULTS, {"rest": {"enabled": False}}), start_ms=self.NOON)
            t = room.run(self.NOON + 4000, [{"id": 1, "x_mm": 100, "y_mm": 2900, "z_mm": STANDING["z_mm"]}], self.NOON)
        end = t + seconds * 1000
        while t < end:
            t = room.run(t + int(out_s * 1000), [{"id": 1, "x_mm": 100, "y_mm": 3400, "z_mm": ON_FLOOR["z_mm"]}], t, step=200)
            t = room.run(t + int(in_s * 1000), [{"id": 1, "x_mm": 100, "y_mm": 3200, "z_mm": ON_FLOOR["z_mm"]}], t, step=200)
        return room, t

    def floor(self, room):
        return [kind for _, kind, detail in room.notes if kind.startswith("care.") and detail.get("rule") != "still"
                and detail.get("place") not in ("bed", "sofa")]

    def test_low_on_the_line_in_and_out_is_asked_about(self):
        """Review of P3L: 1.2 s out, 0.6 s in, over and over: each spell in the area started the floor's timer again, and
        nobody was asked in 305 s. What was read outside stays until they have been in the area SOFA_GRACE_MS."""
        for zone in (BED, SOFA):
            for out_s, in_s in ((1.2, 0.6), (1.6, 0.2), (0.4, 1.4)):
                room, _ = self.wobble(zone, out_s, in_s)
                self.assertEqual(self.floor(room)[:2], ["care.check", "care.alert"], (zone["kind"], out_s, in_s))

    def test_an_alert_on_the_floor_stays_when_they_wobble_onto_the_line(self):
        for zone in (BED, SOFA):
            room = Room([zone], merged(DEFAULTS, {"rest": {"enabled": False}}), start_ms=self.NOON)
            t = room.run(self.NOON + 130_000, [{"id": 1, "x_mm": 100, "y_mm": 3400, "z_mm": ON_FLOOR["z_mm"]}], self.NOON, step=200)
            self.assertIn("care.alert", self.floor(room))
            room, _ = self.wobble(zone, 1.2, 0.6, room, t, seconds=60)
            self.assertNotIn("care.cleared", self.floor(room))

    def test_lying_in_the_area_with_a_moment_outside_now_and_then_is_lying_there(self):
        """The other side: lying in the bed, read outside its line for a frame or two once a minute, is not asked about."""
        for zone in (BED, SOFA):
            room, _ = self.wobble(zone, 0.4, 60)
            self.assertEqual(self.floor(room), [], zone["kind"])

    def test_numbers_starting_again_forget_time_in_the_area(self):
        """Review of P3L: a new track 1 after the numbers started again took the old track 1's time in the area."""
        room = Room([BED], merged(DEFAULTS, {"rest": {"enabled": False}}), start_ms=self.NOON)
        room.run(self.NOON + 2000, [{"id": 1, "x_mm": 100, "y_mm": 2900, "z_mm": ON_FLOOR["z_mm"]}], self.NOON)
        self.assertIn(1, room.state.care.in_area)
        room.state._new_tracks()
        self.assertEqual(room.state.care.in_area, {})

    def test_down_just_inside_the_line_is_lying_there(self):
        for zone in (BED, SOFA):
            self.assertEqual(self.edge(zone, False, 3200), [], zone["kind"])


class NumbersStartAgain(unittest.TestCase):
    """Review of P3M: the radar's numbers started again (its frame numbers back to 1, the gateway's packets going on),
    and the new track 1 was someone standing beside the one down: their concern was ended as "upright"."""
    HELPER = {"x_mm": 500, "y_mm": 2000, "z_mm": -170}   # 0.4 m from them, standing

    def renumbered_after(self, down_s, helper=lambda frame: NumbersStartAgain.HELPER):
        """down_s on the floor as track 1, then 200 s of new numbers from 1 with only the helper (helper(frame) where)."""
        room = Room()
        t = room.run(down_s * 1000, [{"id": 1, **ON_FLOOR}], 0, step=200)
        seq = room.seq
        notes = []
        for frame in range(1, 1 + 200 * 5):   # 200 s more, the new numbers from 1, the helper only
            seq += 1
            packet = {"kind": p.TARGETS, "gateway_boot_id": 1, "gateway_seq": seq, "gateway_uptime_ms": 1000, "source": "live_radar",
                      "seq": frame & 0xFFFF, "frame": frame, "targets": [{"id": 1, **helper(frame)}]}
            notes += [(t, kind, detail) for kind, detail in room.state.packet(packet, t)]
            notes += [(t, kind, detail) for kind, detail in room.state.tick(t)]
            t += 200
        return room, [(t_ms, kind) for t_ms, kind, _ in room.notes + notes if kind.startswith("care.")]

    def test_asked_about_before_the_numbers_start_again_it_still_reaches_staff(self):
        room, notes = self.renumbered_after(55)
        kinds = [kind for _, kind in notes if kind != "care.adopted"]   # the helper's track may carry it: told so
        self.assertEqual(kinds, ["care.check", "care.alert"])
        self.assertLessEqual(next(t for t, kind in notes if kind == "care.alert"), 125_000, "on time")

    def test_someone_else_low_beside_them_and_up_after_new_numbers_does_not_end_it(self):
        """Review of P3N: after new numbers, someone else 0.4 m from them low for 8 s and then up took the concern over
        and ended it as "upright", asked about (55 s) or told of (130 s)."""
        low_then_up = lambda frame: {**self.HELPER, "z_mm": ON_FLOOR["z_mm"]} if frame <= 40 else self.HELPER
        for down_s in (55, 130):
            room, notes = self.renumbered_after(down_s, low_then_up)
            kinds = [kind for _, kind in notes if kind != "care.adopted"]
            self.assertEqual(kinds, ["care.check", "care.alert"], down_s)
            self.assertLessEqual(next(t for t, kind in notes if kind == "care.alert"), 125_000)

    def test_looked_at_a_concern_from_before_new_numbers_ends(self):
        """Nothing after new numbers can end it, so someone looking does, for good: kept, it was asked about again."""
        room, notes = self.renumbered_after(130)
        cleared = room.state.care.acknowledge("acknowledged", t_ms=400_000)
        self.assertEqual([kind for kind, _ in cleared], ["care.cleared"])
        self.assertEqual([w for w in room.state.care.watches.values() if w.renumbered], [])

    def test_looking_at_another_alarm_leaves_one_not_yet_asked_about(self):
        """Review of P3O: down 15 s, new numbers, then staff looked at another alarm: the concern from before the new
        numbers, not yet asked about, went with it, and was never asked about or told of (B-050)."""
        room = Room()
        t = room.run(15_000, [{"id": 1, **ON_FLOOR}], 0, step=200)
        room.state._new_tracks()
        room.notes += [(t, kind, d) for kind, d in room.state.tick(t)]
        self.assertEqual(room.state.care.acknowledge("acknowledged", t_ms=t), [])
        t = room.run(t + 120_000, [], t, step=1000)
        self.assertEqual([kind for _, kind, _ in room.notes if kind in ("care.check", "care.alert")], ["care.check", "care.alert"])

    def test_told_of_before_the_numbers_start_again_it_stays(self):
        room, notes = self.renumbered_after(130)
        self.assertEqual([kind for _, kind in notes if kind != "care.adopted"], ["care.check", "care.alert"])
        self.assertEqual(room.state.care.snapshot(10**9)["stage"], ALERT)


def target(x, y, vx=0.0, track=1):
    return {"id": track, "x_mm": int(x * 1000), "y_mm": int(y * 1000), "vx_mm_s": int(vx * 1000), "vy_mm_s": 0}


class Watch(unittest.TestCase):
    def setUp(self):
        self.care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        self.notes = []

    def frames(self, start_ms, seconds, posture, x=1.0, vx=0.0):
        for i in range(int(seconds * 10)):
            self.notes += self.care.frame([target(x, 2, vx)], None, lambda _: False, start_ms + i * 100,
                                          posture=lambda _: posture, dropped=lambda _: False)
        return start_ms + int(seconds * 1000)

    def test_a_wave_before_falling_does_not_silence_the_floor(self):
        """B-021: a wave read while up set the watch quiet, and the floor timer never started."""
        t = self.frames(0, 3, "stand")
        self.care.waved(1)
        self.frames(t, 300, "floor")
        self.assertIn("care.check", [kind for kind, _ in self.notes])

    def test_an_acknowledged_person_is_not_asked_again_at_once(self):
        t = self.frames(0, 50, "floor")
        self.care.acknowledge()
        self.notes = []
        self.frames(t, 30, "floor")
        self.assertEqual(self.notes, [])

    def test_an_abrupt_stop_read_while_still_upright_counts_when_the_floor_follows(self):
        """B-024: the stop came while the posture still read standing; each upright reading made a new watch and lost
        it, so the fall waited 40 s instead of 20 s to be asked about."""
        t = self.frames(0, 2, "stand", vx=1.8)
        t = self.frames(t, 2, "stand")
        start = t
        self.frames(t, 30, "floor")
        asked = [i for i, (kind, _) in enumerate(self.notes) if kind == "care.check"]
        self.assertTrue(asked)
        self.assertTrue(self.notes[asked[0]][1]["abrupt"])
        self.assertLess(self.care.snapshot(start + 30_000)["still_s"], 40)


class LostQuestion(unittest.TestCase):
    def test_a_question_about_someone_off_the_floor_out_of_sight_ends_when_an_alert_would_come(self):
        """B-051: still 15 min with no posture, asked, then the track lost: the question and the amber light stayed for
        hours. It ends without a verdict at the alert's time, never raised for this."""
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        notes = []
        t = 0
        while t < 901_000:
            notes += care.frame([target(1.0, 2.0)], None, lambda _: False, t, posture=lambda _: None)
            t += 1000
        self.assertIn("care.check", [kind for kind, _ in notes])
        while t < 3 * 3600_000:
            notes += care.frame([], None, lambda _: False, t)
            t += 1000
        kinds_now = [kind for kind, _ in notes]
        self.assertNotIn("care.alert", kinds_now)
        self.assertEqual(kinds_now.count("care.unknown"), 1)
        self.assertIsNone(care.snapshot(t), "nothing left open")

    def test_someone_on_the_floor_out_of_sight_is_still_told_about(self):
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        notes = []
        for t in range(0, 30_000, 100):
            notes += care.frame([target(1.0, 2.0)], None, lambda _: False, t, posture=lambda _: "floor")
        for t in range(30_000, 4000_000, 1000):
            notes += care.frame([], None, lambda _: False, t)
        self.assertIn("care.alert", [kind for kind, _ in notes])
        self.assertNotIn("care.unknown", [kind for kind, _ in notes])


class Run:
    """CareWatch fed frame by frame, every 100 ms: each step is (until_s, {track: (x, y, posture)}). No frames for a step
    with None, which calls no_data once and then ticks."""

    def __init__(self, care=None):
        self.care = care or CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        self.notes = []
        self.t = 0

    def until(self, seconds, tracks, dropped=False):
        if tracks is None:
            self.notes += [(self.t, *n) for n in self.care.no_data()]
        while self.t < seconds * 1000:
            if tracks is None:
                self.notes += [(self.t, *n) for n in self.care.tick(self.t)]
            else:
                targets = [{"id": k, "x_mm": int(x * 1000), "y_mm": int(y * 1000)} for k, (x, y, _) in tracks.items()]
                postures = {k: p for k, (_, _, p) in tracks.items()}
                self.notes += [(self.t, *n) for n in self.care.frame(targets, None, lambda _: False, self.t,
                                                                         posture=postures.get, dropped=lambda _: dropped)]
            self.t += 100
        return self

    def kinds(self):
        return [kind for _, kind, _ in self.notes]

    def when(self, kind):
        return next((t / 1000 for t, k, _ in self.notes if k == kind), None)


class Beside(unittest.TestCase):
    """Review of b724da2: whoever is beside someone down is never them."""

    def test_someone_standing_where_a_lost_track_was_does_not_take_the_concern_after_a_gap(self):
        run = Run().until(12, {1: (1.0, 2.0, "floor")}).until(15, None).until(160, {2: (1.3, 2.0, "stand")})
        self.assertEqual(run.kinds()[:2], ["care.check", "care.alert"])
        self.assertNotIn("care.cleared", run.kinds())

    def test_someone_standing_where_a_track_was_lost_does_not_take_the_concern(self):
        run = Run().until(12, {1: (1.0, 2.0, "floor")}).until(160, {2: (1.3, 2.0, "stand")})
        self.assertEqual(run.kinds()[:2], ["care.check", "care.alert"])

    def test_someone_standing_beside_after_the_question_does_not_hold_the_alert_back(self):
        for second in ({1: (1.0, 2.0, "floor"), 2: (1.6, 2.0, "stand")}, {3: (1.3, 2.0, "stand")}):
            run = Run().until(118, {1: (1.0, 2.0, "floor")}).until(130, second)
            self.assertEqual(run.kinds(), ["care.check", "care.alert"], second)
            self.assertLessEqual(run.when("care.alert"), 121.5)

    def test_the_same_person_shown_down_by_a_new_track_and_then_up_ends_it(self):
        run = Run().until(130, {1: (1.0, 2.0, "floor")}).until(131, {}).until(135, {2: (1.1, 2.0, "floor")})
        run.until(142, {2: (1.1, 2.0, "stand")})
        self.assertEqual(run.kinds()[-1], "care.cleared")


class NumberMovesOn(unittest.TestCase):
    def test_one_frame_up_does_not_let_the_number_take_the_alarm_away(self):
        run = Run().until(132, {1: (1.0, 2.0, "floor")}).until(132.1, {1: (1.0, 2.0, "stand")})
        run.until(132.2, {1: (1.75, 2.0, "stand")}).until(140, {1: (2.4, 2.0, "stand")})
        self.assertNotIn("care.cleared", run.kinds())
        self.assertEqual(run.care.snapshot(run.t)["stage"], ALERT)

    def test_getting_up_and_staying_there_ends_it(self):
        run = Run().until(132, {1: (1.0, 2.0, "floor")}).until(140, {1: (1.05, 2.0, "stand")})
        self.assertEqual(run.kinds()[-1], "care.cleared")

    def test_getting_up_smoothly_and_walking_off_ends_it(self):
        run = Run().until(132, {1: (1.0, 2.0, "floor")}).until(134, {1: (1.05, 2.0, "stand")})
        for i in range(40):
            run.until(134 + (i + 1) / 10, {1: (1.05 + 0.08 * (i + 1), 2.0, "stand")})
        self.assertIn("care.cleared", run.kinds())

    def test_a_one_frame_spike_does_not_split_the_alarm_off(self):
        run = Run().until(132, {1: (1.0, 2.0, "floor")}).until(132.1, {1: (1.55, 2.0, "floor")})
        run.until(133, {1: (1.0, 2.0, "floor")}).until(140, {1: (1.0, 2.0, "stand")})
        self.assertEqual(run.kinds()[-1], "care.cleared")
        self.assertIsNone(run.care.snapshot(run.t))

    def test_getting_up_is_read_without_a_break(self):
        """Review of 3e7d73b: one frame up, then 1.7 s with no posture, then up again, ended an alert after 1.2 s."""
        run = Run().until(130, {1: (1.0, 2.0, "floor")}).until(130.1, {1: (1.0, 2.0, "stand")})
        run.until(131.8, {1: (1.0, 2.0, None)}).until(133.0, {1: (1.0, 2.0, "stand")})
        self.assertNotIn("care.cleared", run.kinds())
        run.until(136, {1: (1.0, 2.0, "stand")})
        self.assertEqual(run.kinds()[-1], "care.cleared")

    def test_the_same_number_back_after_a_gap_must_show_them_down_first(self):
        for gap in (None, {}):   # frames stop, or this track alone is lost
            run = Run().until(130, {1: (1.0, 2.0, "floor")}).until(130.1, {1: (1.0, 2.0, "stand")})
            run.until(134, gap).until(140, {1: (1.35, 2.0, "stand")})
            self.assertNotIn("care.cleared", run.kinds(), gap)
            self.assertEqual(run.care.snapshot(run.t)["stage"], ALERT)

    def test_the_same_number_back_and_down_first_may_then_get_up(self):
        run = Run().until(130, {1: (1.0, 2.0, "floor")}).until(134, {}).until(135, {1: (1.1, 2.0, "floor")})
        run.until(140, {1: (1.1, 2.0, "stand")})
        self.assertEqual(run.kinds()[-1], "care.cleared")

    def test_walking_off_while_getting_up_is_not_getting_up(self):
        """Review: up from the spot, then 0.8 m/s sideways: 1.2 m away at 1.5 s, yet read as up and ended as "moving"."""
        run = Run().until(130, {1: (1.0, 2.0, "floor")})
        for i in range(30):
            run.until(130 + (i + 1) / 10, {1: (1.0 + 0.08 * (i + 1), 2.0, "stand")})
        self.assertNotIn("care.cleared", run.kinds())

    def test_up_long_enough_then_no_height_starts_getting_up_again(self):
        """Review of 3db1049: up 130.0-131.5 s, no posture to 133.0 s, then the first frame up ended the alert."""
        run = Run().until(130, {1: (1.0, 2.0, "floor")}).until(131.6, {1: (1.0, 2.0, "stand")})
        run.until(133.1, {1: (1.0, 2.0, None)}).until(133.2, {1: (1.0, 2.0, "stand")})
        self.assertNotIn("care.cleared", run.kinds())
        run.until(140, {1: (1.0, 2.0, "stand")})
        self.assertEqual(run.kinds()[-1], "care.cleared")
        self.assertGreaterEqual(run.when("care.cleared"), 134.6)   # 1.5 s up again, from 133.1 s

    def test_up_long_enough_then_moving_off_with_no_height_does_not_end_it(self):
        """Review of 3db1049: up 1.5 s, then no height and 1 m sideways: ended as "moving" at 133.1 s."""
        run = Run().until(130, {1: (1.0, 2.0, "floor")}).until(131.6, {1: (1.0, 2.0, "stand")})
        for i in range(15):
            run.until(131.6 + (i + 1) / 10, {1: (1.0 + 0.07 * (i + 1), 2.0, None)})
        run.until(145, {1: (2.05, 2.0, None)})
        self.assertNotIn("care.cleared", run.kinds())
        self.assertEqual(run.care.snapshot(run.t)["stage"], ALERT)

    def test_up_long_enough_then_a_jump_does_not_end_it(self):
        run = Run().until(130, {1: (1.0, 2.0, "floor")}).until(131.6, {1: (1.0, 2.0, "stand")})
        run.until(145, {1: (3.0, 2.0, "stand")})
        self.assertNotIn("care.cleared", run.kinds())
        self.assertEqual(run.care.snapshot(run.t)["stage"], ALERT)

    @staticmethod
    def frames_at(run, times_ms, where):
        for t in times_ms:
            run.t = t
            run.until(t / 1000 + .001, where)
        return run

    def test_up_in_sparse_frames_does_not_end_it(self):
        """Review of 09ac4cd: up at 130.0, 131.7 and 133.4 s with nothing between was cleared as upright."""
        run = Run().until(130, {1: (1.0, 2.0, "floor")})
        self.frames_at(run, [130_000, 131_700, 133_400, 135_100, 136_800, 138_500], {1: (1.0, 2.0, "stand")})
        self.assertNotIn("care.cleared", run.kinds())
        self.assertEqual(run.care.snapshot(run.t)["stage"], ALERT)

    def test_up_with_heavy_frame_loss_does_not_end_it(self):
        run = Run().until(130, {1: (1.0, 2.0, "floor")})
        self.frames_at(run, range(130_000, 145_000, 600), {1: (1.0, 2.0, "stand")})
        self.assertNotIn("care.cleared", run.kinds())

    def test_up_in_frames_that_come_unevenly_still_ends_it(self):
        """The radar's frames are not evenly spaced: 80 to 300 ms apart, now and then, is still frame after frame."""
        run = Run().until(130, {1: (1.0, 2.0, "floor")})
        steps, times, t = [80, 120, 150, 300, 90, 110, 400], [], 130_000
        while t < 140_000:
            times.append(t)
            t += steps[len(times) % len(steps)]
        self.frames_at(run, times, {1: (1.0, 2.0, "stand")})
        self.assertIn("care.cleared", run.kinds())

    def test_up_without_a_break_still_ends_it_as_before(self):
        run = Run().until(130, {1: (1.0, 2.0, "floor")}).until(140, {1: (1.0, 2.0, "stand")})
        self.assertEqual(run.kinds()[-1], "care.cleared")
        self.assertLess(run.when("care.cleared"), 134)

    def test_a_slow_drift_with_no_height_keeps_them_down(self):
        """B-052: with no posture, a 0.5 m drift cleared the floor."""
        run = Run().until(5, {1: (1.0, 2.0, "floor")})
        for i in range(10):
            run.until(5 + (i + 1) / 10, {1: (1.0 + 0.05 * (i + 1), 2.0, None)})
        run.until(60, {1: (1.5, 2.0, None)})
        self.assertIn("care.check", run.kinds())


class AfterSomeoneLooked(unittest.TestCase):
    """B-050: "They are OK" with them still on the floor kept the floor quiet for as long as they lay there, and
    silenced someone else on the floor who had not been asked about yet."""

    def test_still_on_the_floor_they_are_asked_about_again(self):
        from s2i_hub.care import ACK_HOLD_MS
        run = Run().until(130, {1: (1.0, 2.0, "floor")})
        run.notes += [(run.t, *n) for n in run.care.acknowledge(t_ms=run.t)]
        run.until(130 + ACK_HOLD_MS / 1000 - 1, {1: (1.0, 2.0, "floor")})
        self.assertEqual(run.kinds().count("care.check"), 1, "quiet while someone is with them")
        run.until(130 + ACK_HOLD_MS / 1000 + 200, {1: (1.0, 2.0, "floor")})
        self.assertEqual(run.kinds().count("care.check"), 2)
        self.assertEqual(run.kinds().count("care.alert"), 2)

    def test_someone_else_on_the_floor_is_not_silenced(self):
        run = Run().until(130, {1: (1.0, 2.0, "floor"), 2: (3.0, 2.0, "stand")})
        run.until(140, {1: (1.0, 2.0, "floor"), 2: (3.0, 2.0, "floor")})     # 2 goes down at 130 s
        run.care.acknowledge(t_ms=run.t)                                       # for 1, being told of
        run.until(300, {1: (1.0, 2.0, "floor"), 2: (3.0, 2.0, "floor")})
        asked = [detail["track"] for _, kind, detail in run.notes if kind == "care.check"]
        self.assertIn(2, asked)

    def test_helped_up_after_someone_looked_ends_it(self):
        run = Run().until(130, {1: (1.0, 2.0, "floor")})
        run.care.acknowledge(t_ms=run.t)
        run.until(140, {1: (1.0, 2.0, "stand")})
        run.until(700, {1: (1.0, 2.0, "stand")})
        self.assertEqual(run.kinds().count("care.check"), 1)

    def test_one_frame_up_and_then_lost_after_someone_looked_is_asked_about_again(self):
        """Review of 6a5bf7f: alert at 120 s, They are OK at 131 s, one frame read standing, then no track: by
        490 s the concern was gone and nobody was asked again."""
        from s2i_hub.care import ACK_HOLD_MS
        run = Run().until(131, {1: (1.0, 2.0, "floor")})
        run.care.acknowledge(t_ms=run.t)
        run.until(131.1, {1: (1.0, 2.0, "stand")})
        run.until(131 + ACK_HOLD_MS / 1000 + 200, {})
        self.assertEqual(run.kinds().count("care.check"), 2)

    def test_they_are_all_ok_answers_every_concern_shown(self):
        run = Run().until(140, {1: (1.0, 2.0, "floor"), 2: (3.0, 2.0, "floor")})
        cleared = [detail["track"] for kind, detail in run.care.acknowledge(t_ms=run.t) if kind == "care.cleared"]
        self.assertEqual(sorted(cleared), [1, 2])

    def test_switched_off_keeps_everyone_quiet_until_they_move(self):
        run = Run().until(130, {1: (1.0, 2.0, "floor")})
        run.care.acknowledge("off", t_ms=run.t)
        run.until(800, {1: (1.0, 2.0, "floor")})
        self.assertEqual(run.kinds().count("care.check"), 1)


class LateTick(unittest.TestCase):
    def test_an_alert_whose_question_never_came_says_so(self):
        """B-004: the computer asleep through both times: the alert goes, saying nobody was asked."""
        run = Run().until(10, {1: (1.0, 2.0, "floor")})
        run.notes += [(130_000, *n) for n in run.care.no_data()]
        notes = run.care.tick(130_000)
        self.assertEqual([kind for kind, _ in notes], ["care.check", "care.alert"])
        self.assertTrue(notes[1][1]["unasked"])


class SofaEdge(unittest.TestCase):
    def test_a_fall_seen_outside_keeps_the_floor_rules_once_it_drifts_onto_the_sofa(self):
        """B-006: down outside with a drop seen at 1-3 s, drifted 0.1 m into the area: nothing by 126 s."""
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        notes = []
        for i in range(10, 1270):
            t, inside = i * 100, i >= 30
            notes += care.frame([{"id": 1, "x_mm": 1000, "y_mm": 2100 if inside else 2000}], None, lambda _: False, t,
                                posture=lambda _: "floor", dropped=lambda _: i < 30, lying_area=lambda x, y: inside)
        self.assertEqual([kind for kind, _ in notes][:2], ["care.check", "care.alert"])


if __name__ == "__main__":
    unittest.main()

class StoppedByTheDoor(unittest.TestCase):
    """Review P2Q: an alert about someone who stopped abruptly by a way out ended as 'left' once their track was
    lost, with nothing to say they had gone. Not yet asked about, a stop there and the track lost is someone gone out."""

    def stop_there(self, still_s):
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        notes, t = [], 0
        for targets, frames in (([target(3.5, 2, 1.8)], 20), ([target(3.5, 2)], int(still_s * 10)), ([], 30)):
            for _ in range(frames):
                notes += care.frame(targets, None, lambda _: False, t, leaving=lambda x, y: x > 3,
                                    posture=lambda _: None, dropped=lambda _: False)
                t += 100
        return care, [kind for kind, _ in notes], t

    def test_asked_about_and_told_of_it_stays_when_the_track_is_lost(self):
        care, kinds, t = self.stop_there(70)
        self.assertEqual(kinds[:2], ["care.check", "care.alert"])
        self.assertNotIn("care.cleared", kinds)
        self.assertEqual(care.snapshot(t)["stage"], ALERT)

    def test_asked_about_it_stays_too(self):
        care, kinds, t = self.stop_there(30)
        self.assertEqual(kinds, ["care.check"])
        self.assertIsNotNone(care.snapshot(t))

    def test_not_yet_asked_about_it_is_someone_gone_out(self):
        care, kinds, t = self.stop_there(5)
        self.assertEqual(kinds, [])
        self.assertEqual(care.watches, {})
