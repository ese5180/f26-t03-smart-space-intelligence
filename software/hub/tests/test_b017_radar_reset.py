"""The radar started again under someone on the floor (Bug表 B-017).

The radar node resets its radar whenever its link to the gateway goes and again when it is subscribed once more, and
whenever its frames stall for 3 s: every track the radar had is cleared, the Hub sees nothing for 9 s or more, and the
new run numbers its tracks and frames from the start. A concern about someone down goes on over that, asked and told
of on time under any track found where they were, or none (B-002..B-004, P3N, P3O). Someone who went down just before,
still read upright, was a new track on the floor once the radar was back, asked about from then and with a slow fall's
waits, the drop seen before forgotten: that is put right here (CareWatch._found_down_there). Nothing may come later or
less often than with the radar running on."""
import unittest

from s2i_hub import protocol as p
from s2i_hub import care
from s2i_hub.care import ALERT, CHECK, CareWatch
from s2i_hub.rooms import DEFAULT_RADAR
from s2i_hub.settings import DEFAULTS
from s2i_hub.state import GatewayState

# read by name, so that on code from before B-017 these fail on what they check, not on the import
BLIND_FOUND_MS = getattr(care, "BLIND_FOUND_MS", 60_000)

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


class FoundDownThere(unittest.TestCase):
    """CareWatch on its own: the posture and the drop as the posture rules would say them."""

    def setUp(self):
        self.care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        self.notes = []

    def frames(self, t_ms, until_ms, targets, posture, dropped=False):
        while t_ms < until_ms:
            self.notes += [(t_ms, kind, detail) for kind, detail in self.care.frame(
                targets(t_ms) if callable(targets) else targets, None, lambda track: False, t_ms,
                posture=lambda track: posture, dropped=lambda track: dropped)]
            t_ms += 100
        return t_ms

    def times(self, kind):
        return [t_ms for t_ms, k, _ in self.notes if k == kind]

    def stand_then_blind(self, dropped=False, until_ms=10_000):
        """Up at (0.1, 2.0), the points falling fast in the last 1.5 s if dropped, then the frames stop and the radar's
        numbers start again. Returns when they were last seen."""
        t_ms = self.frames(0, until_ms - 1500, [standing()], "stand")
        t_ms = self.frames(t_ms, until_ms, [standing()], "stand", dropped)
        self.notes += [(t_ms, kind, detail) for kind, detail in self.care.no_data() + self.care.renumbered()]
        return t_ms - 100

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
        self.assertTrue(next(detail for _, k, detail in self.notes if k == "care.check")["abrupt"])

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
        self.assertNotIn("unasked", next(detail for _, k, detail in self.notes if k == "care.alert"))

    def test_seen_up_there_once_the_radar_is_back_a_later_floor_is_its_own(self):
        self.stand_then_blind(dropped=True)
        t_ms = self.frames(22_000, 25_000, [standing(track=0, x=.3, y=2.2)], "stand")
        self.frames(t_ms, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [t_ms - 100 + 40_000], "from when last read up, a slow fall's wait")

    def test_down_far_from_where_anyone_was_starts_when_found(self):
        self.stand_then_blind(dropped=True)
        self.frames(22_000, 200_000, [standing(track=0, x=2.0, y=3.5)], "floor")
        self.assertEqual(self.times("care.check"), [22_000 + 40_000])

    def test_a_place_last_seen_too_long_ago_says_nothing(self):
        seen = self.stand_then_blind(dropped=True)
        found = seen + BLIND_FOUND_MS + 100
        self.frames(found, 300_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [found + 40_000])

    def test_each_place_is_taken_once(self):
        seen = self.stand_then_blind()
        self.frames(22_000, 200_000, [standing(track=0, x=.3, y=2.2), standing(track=5, x=.2, y=1.4)], "floor")
        checks = sorted(t_ms for t_ms, k, detail in self.notes if k == "care.check")
        self.assertEqual(checks, [seen + 40_000, 22_000 + 40_000])

    def test_it_starts_and_ends_nothing(self):
        self.stand_then_blind(dropped=True)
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

if __name__ == "__main__":
    unittest.main()
