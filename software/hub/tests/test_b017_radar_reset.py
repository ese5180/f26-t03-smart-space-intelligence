"""The radar started again under someone on the floor (Bug表 B-017).

The radar node resets its radar whenever its link to the gateway goes and again when it is subscribed once more, and
whenever its frames stall for 3 s: every track the radar had is cleared, the Hub sees nothing for 9 s or more, and the
new run numbers its tracks and frames from the start. A concern about someone down goes on over that, asked and told
of on time under any track found where they were, or none (B-002..B-004, P3N, P3O). Someone who went down just before,
still read upright, was dropped with their track: found again, a new track on the floor asked about from then and with
a slow fall's waits, the drop seen before forgotten; never found again, never asked about. That is put right here: a
fall seen as the radar went blind is a concern from then (CareWatch._fell_unseen), and someone found on the floor where a
person was as it went blind is counted from then (CareWatch._found_down_there). Nothing may come later or less often
than with the radar running on, nor than before B-017."""
import unittest

from s2i_hub import protocol as p
from s2i_hub import care
from s2i_hub.care import ALERT, CHECK, CareWatch
from s2i_hub.rooms import DEFAULT_RADAR
from s2i_hub.settings import DEFAULTS
from s2i_hub.state import GatewayState

# read by name, so that on code from before B-017 these fail on what they check, not on the import
BLIND_FOUND_MS = getattr(care, "BLIND_FOUND_MS", 60_000)
LOST_IN_VIEW_MS = getattr(care, "LOST_IN_VIEW_MS", 3000)

ON_FLOOR = {"x_mm": 100, "y_mm": 2000, "z_mm": -1040}      # 0.59 m up, the radar at 1.63 m
FOUND = {"x_mm": 300, "y_mm": 2200, "z_mm": -1040}         # the new run's track on them, 0.28 m off
UP_HERE = {"x_mm": 300, "y_mm": 2200, "z_mm": -170}


def lying(t_ms, again):
    return [{"id": 0, **FOUND}] if again else [{"id": 1, **ON_FLOOR}]


def fall(t_ms, again):
    """Walks in until 10 s, goes down in 0.5 s, and lies still. The posture rules want 2 s of floor readings before they
    read the floor, so a radar starting again at 11 s finds them still read upright."""
    if again:
        return [{"id": 0, **FOUND}]
    if t_ms < 10_000:
        return [{"id": 1, "x_mm": 100 + (10_000 - t_ms) // 10, "y_mm": 2000, "z_mm": -170, "vx_mm_s": -1000}]
    if t_ms < 10_500:
        return [{"id": 1, "x_mm": 100, "y_mm": 2000, "z_mm": int(-170 - 870 * (t_ms - 10_000) / 500), "vz_mm_s": -1700}]
    return [{"id": 1, **ON_FLOOR}]


def run(people, until_s, reset_s=None, blind_s=12, link_lost=True):
    """A GatewayState fed as the gateway feeds it: a frame every 100 ms, the radar link's diagnostics and a tick each
    second. From reset_s the radar is started again: no frames for blind_s, then frames numbered from 1 with
    people(t_ms, True). With link_lost the gateway says the link went and, 2 s before the first frame, that it is
    subscribed on a new link (the node stopping and starting its radar); without, the link stays up and only the frame
    numbers start again (a stall). Returns the care notes as (t_s, kind, detail)."""
    state = GatewayState("gw-1", "gateway", "x", [], DEFAULTS, {**DEFAULT_RADAR, "height": 1.63})
    state.connection(True, 0)
    notes, count = [], {"gateway": 0, "seq": 0, "frame": 0}
    link, epoch = "subscribed", 1

    def send(packet, t_ms):
        count["gateway"] += 1
        notes.extend((t_ms, kind, detail) for kind, detail in state.packet(
            {**packet, "gateway_boot_id": 1, "gateway_seq": count["gateway"], "gateway_uptime_ms": 1000 + t_ms}, t_ms))

    for t_ms in range(0, until_s * 1000, 100):
        start, back = (reset_s or 0) * 1000, ((reset_s or 0) + blind_s) * 1000
        blind = reset_s is not None and start <= t_ms < back
        again = reset_s is not None and t_ms >= back
        if t_ms == start and reset_s is not None:
            count["frame"] = 0   # the new run's frames are numbered from 1
        if blind and link_lost:
            link = "disconnected" if t_ms < back - 2000 else "subscribed"
            epoch = 2 if link == "subscribed" else epoch
        if t_ms % 1000 == 0:
            send({"kind": p.BLE_DIAGNOSTICS, "role": "radar", "link": link, "source": "live_radar", "mtu": 247,
                  **dict.fromkeys(p.DIAG_FIELDS, 0), "link_epoch": epoch}, t_ms)
        if not blind:
            count["seq"] += 1
            count["frame"] += 1
            send({"kind": p.TARGETS, "source": "live_radar", "seq": count["seq"] & 0xFFFF, "frame": count["frame"],
                  "targets": people(t_ms, again)}, t_ms)
        if t_ms % 1000 == 0:
            notes.extend((t_ms, kind, detail) for kind, detail in state.tick(t_ms))
    return state, [(t_ms / 1000, kind, detail) for t_ms, kind, detail in notes if kind.startswith("care.")]


def first(notes, kind):
    return next((t_s for t_s, k, _ in notes if k == kind), None)


class RadarStartedAgain(unittest.TestCase):
    """Through GatewayState, as the gateway tells it."""

    def assert_on_time(self, notes, reference):
        self.assertEqual([k for _, k, _ in notes if k in ("care.check", "care.alert")], ["care.check", "care.alert"])
        for kind in ("care.check", "care.alert"):
            self.assertLessEqual(first(notes, kind), first(reference, kind), kind)

    def test_down_before_the_radar_started_again_is_asked_and_told_on_time_under_its_new_track(self):
        _, reference = run(lying, 130)
        state, notes = run(lying, 130, reset_s=15)
        self.assert_on_time(notes, reference)
        self.assertEqual(state.care.snapshot(130_000)["track"], 0, "the new run's track carries it")
        self.assertNotIn("care.cleared", [k for _, k, _ in notes])

    def test_down_and_never_tracked_again_is_still_asked_and_told_on_time(self):
        _, reference = run(lying, 130)
        state, notes = run(lambda t_ms, again: [] if again else lying(t_ms, again), 130, reset_s=15)
        self.assert_on_time(notes, reference)
        self.assertTrue(state.care.snapshot(130_000)["lost"])

    def test_the_question_and_the_alert_still_come_while_the_radar_is_away(self):
        _, reference = run(lying, 130)
        for reset_s in (35, 115):   # the question, then the alert, due while there are no frames
            _, notes = run(lying, 140, reset_s=reset_s)
            self.assert_on_time(notes, reference)

    def test_a_radar_reset_for_a_stall_with_its_link_up_changes_no_time(self):
        _, reference = run(lying, 130)
        _, notes = run(lying, 130, reset_s=15, link_lost=False)
        self.assert_on_time(notes, reference)

    def test_back_on_their_feet_after_the_radar_started_again_only_someone_looking_ends_it(self):
        """Nothing after new numbers says which track is whose (P3N, P3O): the concern goes on to staff until someone
        looks, even when the track where they were reads up."""
        _, notes = run(lambda t_ms, again: [{"id": 0, **(UP_HERE if t_ms >= 60_000 else FOUND)}] if again
                       else lying(t_ms, again), 130, reset_s=15)
        self.assertNotIn("care.cleared", [k for _, k, _ in notes])
        self.assertIn("care.alert", [k for _, k, _ in notes])

    def test_a_fall_just_before_the_radar_started_again_is_asked_and_told_no_later_than_without_it(self):
        """Down at 10.5 s, the radar started again at 11 s, still read standing: the new run's track on the floor was a
        new concern from 23 s, asked about at 63 s instead of 54 s and told of at 143 s instead of 134 s."""
        _, reference = run(fall, 150)
        self.assertEqual([k for _, k, _ in reference if k in ("care.check", "care.alert")], ["care.check", "care.alert"])
        for reset_s in (11, 12, 13):
            _, notes = run(fall, 150, reset_s=reset_s)
            self.assert_on_time(notes, reference)
            alert = next(detail for _, k, detail in notes if k == "care.alert")
            self.assertNotIn("unasked", alert)


def standing(track=1, x=.1, y=2.0, vx=0.0):
    return {"id": track, "x_mm": int(x * 1000), "y_mm": int(y * 1000), "vx_mm_s": int(vx * 1000), "vy_mm_s": 0}


def bed(x, y):
    """A drawn bed from 0.2 m to 1.2 m across, 1.8 m to 2.8 m out: (0.1, 2.0) is beside it, (0.3, 2.2) in it."""
    return "bed" if .2 <= x <= 1.2 and 1.8 <= y <= 2.8 else None


class Care(unittest.TestCase):
    """CareWatch on its own: the posture and the drop as the posture rules would say them."""

    def setUp(self):
        self.care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        self.notes = []

    def frames(self, t_ms, until_ms, targets, posture, dropped=False, area=None):
        """A frame every 100 ms from t_ms until until_ms. posture and dropped are every track's, or each track's by a
        dict; area(x, y) is the drawn bed or sofa area a point is in. Returns where it stopped."""
        def by(value):
            return (lambda track: value.get(track)) if isinstance(value, dict) else (lambda track: value)
        while t_ms < until_ms:
            self.notes += [(t_ms, kind, detail) for kind, detail in self.care.frame(
                targets(t_ms) if callable(targets) else targets, None, lambda track: False, t_ms,
                posture=by(posture), dropped=by(dropped), lying_area=area or (lambda x, y: None))]
            t_ms += 100
        return t_ms

    def ticks(self, t_ms, until_ms):
        """No frames: a tick each second, as GatewayState gives while frames do not come."""
        while t_ms < until_ms:
            self.notes += [(t_ms, kind, detail) for kind, detail in self.care.tick(t_ms)]
            t_ms += 1000
        return t_ms

    def blind(self, t_ms):
        """The frames stop and the radar's numbers start again."""
        self.notes += [(t_ms, kind, detail) for kind, detail in self.care.no_data() + self.care.renumbered()]

    def times(self, kind, track="any"):
        return [t_ms for t_ms, k, detail in self.notes if k == kind and track in ("any", detail.get("track"))]

    def detail(self, kind):
        return next(detail for _, k, detail in self.notes if k == kind)

    def stand_then_blind(self, dropped=False, until_ms=10_000):
        """Up at (0.1, 2.0), the points falling fast in the last 1.5 s if dropped, then the frames stop and the radar's
        numbers start again. Returns when they were last seen."""
        t_ms = self.frames(0, until_ms - 1500, [standing()], "stand")
        t_ms = self.frames(t_ms, until_ms, [standing()], "stand", dropped)
        self.blind(t_ms)
        return t_ms - 100


class FoundDownThere(Care):
    """Someone found on the floor where a person was as the radar went blind, with no fall seen."""

    def test_a_drop_seen_just_before_the_frames_stopped_keeps_the_short_waits_and_the_clock(self):
        """Without it, asked 40 s after they were found (22 s) and told 120 s after: 62 s and 142 s, not 30 s and 70 s."""
        seen = self.stand_then_blind(dropped=True)
        self.frames(22_000, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [seen + 20_000])
        self.assertEqual(self.times("care.alert"), [seen + 60_000])

    def test_an_abrupt_stop_seen_just_before_keeps_the_short_waits(self):
        def walk(t_ms):   # 1.5 m/s along x to (0.1, 2.0), stopped there from 8 s
            return [standing(x=.1 - 1.5 * (8_000 - t_ms) / 1000, vx=1.5)] if t_ms < 8_000 else [standing()]
        t_ms = self.frames(0, 10_000, walk, "stand")
        self.care.no_data()
        seen = t_ms - 100
        self.frames(22_000, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [seen + 20_000])
        self.assertTrue(self.detail("care.check")["abrupt"])

    def test_the_wait_counts_from_when_they_were_last_seen(self):
        """No fall seen: a slow fall's waits, from 10 s rather than from when the radar found them (22 s)."""
        seen = self.stand_then_blind()
        self.frames(22_000, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [seen + 40_000])
        self.assertEqual(self.times("care.alert"), [seen + 120_000])

    def test_new_numbers_alone_keep_where_they_were_too(self):
        """The numbers started again with no gap seen (said late): the watch that went keeps its place."""
        t_ms = self.frames(0, 8_500, [standing()], "stand")
        t_ms = self.frames(t_ms, 10_000, [standing()], "stand", dropped=True)
        self.care.renumbered()
        self.frames(t_ms, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [t_ms - 100 + 20_000])

    def test_found_long_after_they_are_still_asked_before_staff_are_told(self):
        """Found 45 s after: asked at once, and told the question's wait after, never told unasked."""
        self.stand_then_blind()
        self.frames(55_000, 300_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [55_000])
        self.assertEqual(self.times("care.alert"), [55_000 + 80_000])
        self.assertNotIn("unasked", self.detail("care.alert"))

    def test_read_up_there_once_the_radar_is_back_the_place_still_counts(self):
        """Nothing says the track read up there is them, nor that they were up since. A reading up there took the
        place away, and someone found on the floor there was asked about from then (review of P3BF)."""
        seen = self.stand_then_blind()
        t_ms = self.frames(22_000, 25_000, [standing(track=0, x=.3, y=2.2)], "stand")
        self.frames(t_ms, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [seen + 40_000])
        self.assertEqual(self.times("care.alert"), [seen + 120_000])

    def test_read_sitting_first_when_found_again_the_place_still_counts(self):
        """No posture, then sitting, then the floor: a new track on someone lying there can read so (review of P3BF)."""
        seen = self.stand_then_blind()
        t_ms = self.frames(22_000, 23_000, [standing(track=0, x=.3, y=2.2)], None)
        t_ms = self.frames(t_ms, 25_000, [standing(track=0, x=.3, y=2.2)], "sit")
        self.frames(t_ms, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [seen + 40_000])

    def test_someone_standing_there_does_not_take_the_place_away(self):
        """Someone else read standing where the person was, before they are found on the floor there and with them: the
        place was theirs to take away (review of P3BF)."""
        seen = self.stand_then_blind()
        posture = {0: "floor", 7: "stand"}
        t_ms = self.frames(22_000, 24_000, [standing(track=7)], posture)
        self.frames(t_ms, 200_000, [standing(track=7), standing(track=0, x=.3, y=2.2)], posture)
        self.assertEqual(self.times("care.check"), [seen + 40_000])
        self.assertEqual(self.times("care.alert"), [seen + 120_000])

    def test_down_far_from_where_anyone_was_starts_when_found(self):
        self.stand_then_blind()
        self.frames(22_000, 200_000, [standing(track=0, x=2.0, y=3.5)], "floor")
        self.assertEqual(self.times("care.check"), [22_000 + 40_000])

    def test_a_place_last_seen_too_long_ago_says_nothing(self):
        seen = self.stand_then_blind()
        found = seen + BLIND_FOUND_MS + 100
        self.frames(found, 300_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [found + 40_000])

    def test_two_found_down_near_one_place_both_count_from_it(self):
        """Which of them was there is not known. Taken by whichever came first, the place left the other to start from
        when found, and gave the first another's time (review of P3BF): both count from it, in either order."""
        for order in ((0, 5), (5, 0)):
            with self.subTest(order=order):
                self.setUp()
                seen = self.stand_then_blind()
                where = {0: standing(track=0, x=.3, y=2.2), 5: standing(track=5, x=.2, y=1.4)}
                self.frames(22_000, 200_000, [where[track] for track in order], "floor")
                for track in order:
                    self.assertEqual(self.times("care.check", track), [seen + 40_000], track)
                    self.assertEqual(self.times("care.alert", track), [seen + 120_000], track)

    def test_two_gaps_at_one_place_count_from_the_earliest_still_kept(self):
        """Seen there, the radar blind, seen there again, blind again: one place, from the earliest time it still keeps,
        and so once (review of P3BF: two places kept for one, each taken once)."""
        for found, check_ms, alert_ms in ((40_000, 9_900 + 40_000, 9_900 + 120_000),
                                          (71_000, 71_000, 71_000 + 80_000)):   # the first gone, the second capped
            with self.subTest(found=found):
                self.setUp()
                self.assertEqual(self.stand_then_blind(), 9_900)
                t_ms = self.frames(22_000, 30_000, [standing(track=0)], "stand")
                self.blind(t_ms)
                self.frames(found, 300_000, [standing(track=0, x=.3, y=2.2)], "floor")
                self.assertEqual(self.times("care.check"), [check_ms])
                self.assertEqual(self.times("care.alert"), [alert_ms])

    def test_found_down_with_a_drop_in_that_frame_is_asked_before_it_is_told(self):
        """Review of P3BF: last seen at 100 s, found at 130 s, first read on the floor at 131 s with a drop seen in that
        frame. Put back by a slow fall's 40 s before that drop was counted, its 20 s question and 30 s alert were both
        due: told in that frame, unasked. Its own waits put it back 20 s: asked at once, told the alert's wait after,
        both sooner than with no place (from 130 s, as before B-017)."""
        for check_s, alert_s in ((20, 30), (20, 60)):
            with self.subTest(waits=(check_s, alert_s)):
                self.care, self.notes = CareWatch(900, 1800, check_s, alert_s), []
                t_ms = self.frames(90_000, 100_000, [standing()], "stand")
                self.blind(t_ms)
                t_ms = self.frames(130_000, 131_000, [standing(track=0, x=.3, y=2.2)], None)
                self.frames(t_ms, 400_000, [standing(track=0, x=.3, y=2.2)], "floor", dropped=True)
                self.assertEqual(self.times("care.check"), [131_000])
                self.assertEqual(self.times("care.alert"), [131_000 + (alert_s - check_s) * 1000])
                self.assertNotIn("unasked", self.detail("care.alert"))
                self.assertLessEqual(self.times("care.alert")[0], 130_000 + alert_s * 1000)

    def test_put_back_and_then_seen_falling_it_is_still_asked_before_it_is_told(self):
        """Put back with a slow fall's waits, 31 s of 40, then a drop read 2 s later brings them down to 20 s and 30 s:
        both due at once, it was told unasked. It is asked then and told 10 s after, still sooner than with no place."""
        self.care = CareWatch(900, 1800, 20, 30)
        t_ms = self.frames(90_000, 100_000, [standing()], "stand")
        self.blind(t_ms)
        t_ms = self.frames(130_000, 131_000, [standing(track=0, x=.3, y=2.2)], None)
        t_ms = self.frames(t_ms, 133_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.frames(t_ms, 400_000, [standing(track=0, x=.3, y=2.2)], "floor", dropped=True)
        self.assertEqual(self.times("care.check"), [133_000])
        self.assertEqual(self.times("care.alert"), [143_000])
        self.assertNotIn("unasked", self.detail("care.alert"))

    def test_a_concern_begun_before_the_gap_keeps_its_own_clock_beside_a_place(self):
        """Someone down before the gap, and someone standing beside them: the place where the one standing was moves
        nothing of the concern found again there, only a watch begun since may be put back."""
        def times(beside):
            self.setUp()
            people = [standing(track=2, x=.5)] + ([standing()] if beside else [])
            t_ms = self.frames(0, 10_000, people, {2: "floor", 1: "stand"}, dropped={2: True})
            self.blind(t_ms)
            t_ms = self.ticks(t_ms, 22_000)
            self.frames(t_ms, 200_000, [standing(track=0, x=.4, y=2.1)], "floor")
            return self.times("care.check"), self.times("care.alert")
        self.assertEqual(times(beside=True), ([20_000], [60_000]))
        self.assertEqual(times(beside=False), ([20_000], [60_000]))

    def test_after_someone_looks_the_place_does_not_count_again(self):
        """Asked about from the place, then "They are OK": another track on them down there was asked about at once,
        inside the 5 minutes someone looking keeps the floor quiet for (B-050, review of P3BF)."""
        seen = self.stand_then_blind()
        t_ms = self.frames(22_000, 50_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [seen + 40_000])
        self.care.acknowledge("acknowledged", t_ms)
        self.frames(t_ms, 120_000, [standing(track=0, x=.3, y=2.2), standing(track=5, x=.2, y=2.1)], "floor")
        self.assertEqual(self.times("care.check", 5), [t_ms + 40_000])
        self.assertEqual(self.times("care.check", 0), [seen + 40_000])

    def test_a_place_alone_starts_and_ends_nothing(self):
        """Nobody found there: nothing is said of the place (a fall seen there is another thing, FellAsTheRadarWentBlind)."""
        self.stand_then_blind()
        self.frames(22_000, 300_000, [], None)
        self.assertEqual([k for _, k, _ in self.notes], [])
        self.assertEqual(self.care.snapshot(300_000), None)

    def test_a_concern_kept_over_the_gap_is_left_as_it_was(self):
        """Down before the frames stopped: its own clock and waits go on under the track found there."""
        t_ms = self.frames(0, 10_000, [standing()], None)   # still, no posture yet
        self.frames(t_ms, 12_000, [standing()], "floor")
        self.care.no_data()
        self.care.renumbered()
        self.assertEqual(getattr(self.care, "blind_spots", []), [])
        self.frames(22_000, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [40_000])
        self.assertEqual(self.times("care.alert"), [120_000])
        self.assertTrue(all(w.renumbered for w in self.care.watches.values()))

    def test_in_a_drawn_bed_nothing_changes_and_beside_it_the_place_counts(self):
        """Lying down in a drawn bed is not the floor (the user's rule of 11/24): a new track read low in it, 45 s after
        someone was last seen beside it, says nothing, as before B-017. Put back, it was asked about in its first frame,
        before lying there is the bed's, and so kept to the floor rules in the bed. Outside any drawn area it counts
        from the place."""
        self.stand_then_blind()
        self.frames(55_000, 300_000, [standing(track=0, x=.3, y=2.2)], "floor", area=bed)
        self.assertEqual(self.notes, [])
        self.setUp()
        self.stand_then_blind()
        self.frames(55_000, 300_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [55_000])
        self.assertEqual(self.times("care.alert"), [55_000 + 80_000])


class FellAsTheRadarWentBlind(Care):
    """A fall seen just before the radar went blind, not yet read on the floor: a concern about someone down from then,
    found again or not (CareWatch._fell_unseen; review of P3BF)."""

    def assert_told_of_a_fall(self, check_ms, alert_ms):
        self.assertEqual(self.times("care.check"), [check_ms])
        self.assertEqual(self.times("care.alert"), [alert_ms])
        for kind in ("care.check", "care.alert"):
            self.assertTrue(self.detail(kind).get("blind_fall"), kind)
            self.assertTrue(self.detail(kind)["abrupt"], kind)
        self.assertNotIn("unasked", self.detail("care.alert"))

    def test_never_found_again_they_are_asked_and_staff_are_told_on_a_fall_s_waits(self):
        """Dropped with its track, and never found: nobody was asked. From when last seen (9.9 s): asked at 20 s and told
        at 60 s, at the ticks that follow, with no frames."""
        self.stand_then_blind(dropped=True)
        self.ticks(10_000, 100_000)
        self.assert_told_of_a_fall(30_000, 70_000)
        self.assertTrue(self.detail("care.check")["radar_silent"])
        snapshot = self.care.snapshot(100_000)
        self.assertEqual((snapshot["stage"], snapshot["lost"], snapshot.get("blind_fall")), (ALERT, True, True))

    def test_found_again_on_the_floor_the_clock_goes_on(self):
        """Asked at 30 s with the radar still away, found on the floor at 36 s: told at 69.9 s, 60 s from when last
        seen, under the new track, and not asked again."""
        seen = self.stand_then_blind(dropped=True)
        t_ms = self.ticks(10_000, 36_000)
        self.frames(t_ms, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assert_told_of_a_fall(30_000, seen + 60_000)
        self.assertEqual(self.care.snapshot(200_000)["track"], 0)

    def test_found_again_up_after_new_numbers_only_someone_looking_ends_it(self):
        """Read standing where they were once the radar is back: nothing says that track is them (P3N, P3O)."""
        seen = self.stand_then_blind(dropped=True)
        self.frames(22_000, 200_000, [standing(track=0, x=.3, y=2.2)], "stand")
        self.assert_told_of_a_fall(seen + 20_000, seen + 60_000)
        self.assertNotIn("care.cleared", [k for _, k, _ in self.notes])
        self.care.acknowledge("acknowledged", 200_000)
        self.assertEqual(self.care.snapshot(200_000), None)

    def test_lost_by_a_frame_with_nobody_in_it_just_before_it_still_counts(self):
        """A frame with nobody in it, 1 s before the frames stop: the watch let go as passing (read upright), or kept as
        lost (still a long while, no posture), was not in view as the radar went blind, and the fall was forgotten."""
        with self.subTest("let go as passing"):
            t_ms = self.frames(0, 8_500, [standing()], "stand")
            t_ms = self.frames(t_ms, 10_000, [standing()], "stand", dropped=True)
            t_ms = self.frames(t_ms, 11_000, [], None)
            self.blind(t_ms)
            self.ticks(t_ms, 100_000)
            self.assert_told_of_a_fall(30_000, 70_000)
        with self.subTest("kept as lost"):
            self.setUp()
            t_ms = self.frames(0, 298_500, [standing()], None)
            t_ms = self.frames(t_ms, 300_000, [standing()], None, dropped=True)
            t_ms = self.frames(t_ms, 301_000, [], None)
            self.blind(t_ms)
            self.ticks(t_ms, 400_000)
            # still for 5 minutes: asked at once from the last frame seen (299.9 s), never told unasked
            self.assert_told_of_a_fall(301_000, 340_000)

    def test_lost_sight_of_well_before_the_gap_is_left_as_before(self):
        """Lost more than LOST_IN_VIEW_MS before the frames stopped: not lost to what stopped them, as before B-017."""
        t_ms = self.frames(0, 298_500, [standing()], None)
        t_ms = self.frames(t_ms, 300_000, [standing()], None, dropped=True)
        t_ms = self.frames(t_ms, 300_000 + LOST_IN_VIEW_MS + 500, [], None)
        self.blind(t_ms)
        self.ticks(t_ms, 400_000)
        self.assertEqual(self.notes, [])

    def test_asked_about_keeping_still_then_a_fall_seen_as_the_radar_went_blind_tells_staff(self):
        """Asked about at a minute standing still, then down fast as the frames stopped: ended there without a verdict,
        it was never told. Told at the next tick, as it would have been once read on the floor."""
        self.care = CareWatch(check_s=60, alert_s=600, abrupt_check_s=20, abrupt_alert_s=60)
        t_ms = self.frames(0, 68_500, [standing()], None)
        t_ms = self.frames(t_ms, 70_000, [standing()], None, dropped=True)
        self.assertEqual(self.times("care.check"), [60_000])
        self.blind(t_ms)
        self.ticks(t_ms, 100_000)
        self.assertEqual(self.times("care.alert"), [70_000])
        self.assertNotIn("care.unknown", [k for _, k, _ in self.notes])
        self.assertTrue(self.detail("care.alert").get("blind_fall"))

    def test_a_drop_into_a_drawn_bed_as_the_radar_went_blind_says_nothing(self):
        """Lying down fast on a drawn bed is not a fall (the user's rule of 11/24): nothing, as before B-017. The same
        drop beside it is asked about."""
        t_ms = self.frames(0, 8_500, [standing(x=.5, y=2.2)], "stand", area=bed)
        t_ms = self.frames(t_ms, 10_000, [standing(x=.5, y=2.2)], "stand", dropped=True, area=bed)
        self.blind(t_ms)
        t_ms = self.ticks(t_ms, 30_000)
        self.frames(t_ms, 200_000, [standing(track=0, x=.6, y=2.3)], "floor", area=bed)
        self.assertEqual(self.notes, [])
        self.setUp()
        self.stand_then_blind(dropped=True)   # at (0.1, 2.0), beside the bed
        self.ticks(10_000, 100_000)
        self.assertEqual(self.times("care.check"), [30_000])

    def test_a_wave_says_they_are_fine_and_nothing_starts(self):
        """Someone who waved (fine, while not on the floor) is not made a concern by a drop: a wave or someone looking
        is not overridden by the radar going blind."""
        t_ms = self.frames(0, 8_500, [standing()], None)
        self.care.waved(1)
        t_ms = self.frames(t_ms, 10_000, [standing()], None, dropped=True)
        self.blind(t_ms)
        self.ticks(t_ms, 100_000)
        self.assertEqual([k for _, k, _ in self.notes], [])


if __name__ == "__main__":
    unittest.main()
