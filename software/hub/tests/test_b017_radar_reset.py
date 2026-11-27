"""The radar started again under someone on the floor (Bug表 B-017).

The radar node resets its radar whenever its link to the gateway goes and again when it is subscribed once more, and
whenever its frames stall for 3 s: every track the radar had is cleared, the Hub sees nothing for 9 s or more, and the
new run numbers its tracks and frames from the start. A concern about someone down goes on over that, asked and told
of on time under any track found where they were, or none (B-002..B-004, P3N, P3O). Someone who went down just before,
still read upright, was dropped with their track: found again, a new track on the floor asked about from then and with
a slow fall's waits, the drop seen before forgotten; never found again, never asked about. That is put right here: a
fall seen as the radar went blind is a concern from then, its event's own, which nothing a track found after does and
nobody's voice ends, only someone looking (CareWatch._fell_unseen); and someone found on the floor where a person was as
it went blind is counted from then, and told of no later than a fall seen there (CareWatch._found_down_there). Each is
asked about first, and staff told the waits between a question and an alert after, however late the Hub comes to it,
unless its own clock and waits, as before B-017, say they are told at that moment (AskedFirst). Nothing may come later
or less often than with the radar running on, nor than before B-017, but in a drawn bed or sofa area, where someone read
low is lying there by the user's choice (LyingInADrawnArea)."""
from datetime import datetime
import inspect
import unittest

from s2i_hub import protocol as p
from s2i_hub import care
from s2i_hub.care import ALERT, CHECK, CareWatch
from s2i_hub.postures import FLOOR
from s2i_hub.rooms import DEFAULT_RADAR
from s2i_hub.settings import DEFAULTS, merged
from s2i_hub.state import GatewayState

from tests.test_care_gaps import Room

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


def stop_short(t_ms, again=False):
    """Stands at (0.1, 5.0) until 8 s, walks in at 1.5 m/s, stops short at (0.1, 2.0) at 10 s and goes down in 0.5 s:
    still read standing for a few seconds after, with the stop seen, as a fall is (B-024)."""
    if t_ms < 8_000:
        return [{"id": 1, "x_mm": 100, "y_mm": 5000, "z_mm": -170}]
    if t_ms < 10_000:
        return [{"id": 1, "x_mm": 100, "y_mm": 2000 + (10_000 - t_ms) * 3 // 2, "z_mm": -170, "vy_mm_s": -1500}]
    return fall(t_ms, again)


def stalled(people, last_ms, late_ms, until_ms, check_s=20, alert_s=60, drop_ms=None):
    """A GatewayState fed as run() feeds it until last_ms, with the waits after a fall check_s and alert_s. Then the Hub
    stalls (the computer asleep, the process held up): nothing at all comes, not even its tick, until late_ms, and from
    then a tick each second, with no frames, until until_ms. With drop_ms the posture rules say track 1's points fell
    fast then, as they do from the points, which these frames do not carry. Returns the care notes as (t_ms, kind,
    detail)."""
    settings = {**DEFAULTS, "care": {**DEFAULTS["care"], "abrupt_check_s": check_s, "abrupt_alert_s": alert_s}}
    state = GatewayState("gw-1", "gateway", "x", [], settings, {**DEFAULT_RADAR, "height": 1.63})
    if drop_ms is not None:
        rules = state.postures
        rules.dropped = lambda track: track == 1 and rules.t_ms >= drop_ms
        rules.dropped_at = lambda track: drop_ms if track == 1 and rules.t_ms >= drop_ms else None
    state.connection(True, 0)
    notes, count = [], {"gateway": 0}

    def send(packet, t_ms):
        count["gateway"] += 1
        notes.extend((t_ms, kind, detail) for kind, detail in state.packet(
            {**packet, "gateway_boot_id": 1, "gateway_seq": count["gateway"], "gateway_uptime_ms": 1000 + t_ms}, t_ms))

    for t_ms in range(0, last_ms + 1, 100):
        if t_ms % 1000 == 0:
            send({"kind": p.BLE_DIAGNOSTICS, "role": "radar", "link": "subscribed", "source": "live_radar", "mtu": 247,
                  **dict.fromkeys(p.DIAG_FIELDS, 0), "link_epoch": 1}, t_ms)
        frame = t_ms // 100 + 1
        send({"kind": p.TARGETS, "source": "live_radar", "seq": frame & 0xFFFF, "frame": frame,
              "targets": people(t_ms)}, t_ms)
        if t_ms % 1000 == 0:
            notes.extend((t_ms, kind, detail) for kind, detail in state.tick(t_ms))
    for t_ms in range(late_ms, until_ms, 1000):
        notes.extend((t_ms, kind, detail) for kind, detail in state.tick(t_ms))
    return [(t_ms, kind, detail) for t_ms, kind, detail in notes if kind.startswith("care.")]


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


class AskedFirstHoweverLate(unittest.TestCase):
    """A fall seen as the radar went blind, new to the Hub, is asked about before staff are told, however late the Hub
    comes to it: through GatewayState, its tick seeing the frames gone (review of P3BG). It had no clock of its own
    before B-017, so nothing tells staff sooner (AskedFirst has the rule)."""

    def asked_then_told(self, notes):
        """The first question and the first alert, (t_ms, detail) each, after checking they are of one event."""
        asks = [(t_ms, detail) for t_ms, kind, detail in notes if kind == "care.check"]
        alerts = [(t_ms, detail) for t_ms, kind, detail in notes if kind == "care.alert"]
        self.assertEqual((len(asks), len(alerts)), (1, 1), notes)
        question, alert = asks[0][1], alerts[0][1]
        self.assertEqual((question["lineage"], question["watch_id"]), (alert["lineage"], alert["watch_id"]))
        self.assertNotIn("unasked", alert)
        return asks[0], alerts[0]

    def test_short_waits_and_a_late_tick_ask_first_and_tell_after(self):
        """Went down fast at 10 s, still read standing, then nothing came until a tick at 40 s, with waits of 20 s and
        21 s after a fall. The drop made it a concern about someone down from when they were last seen, and both waits
        had passed by that tick: asked and told in that one pass, staff told unasked. Asked then, told 1 s after."""
        (asked, question), (told, alert) = self.asked_then_told(
            stalled(stop_short, 11_000, 40_000, 50_000, 20, 21, drop_ms=10_000))
        self.assertEqual((asked, told), (40_000, 41_000))
        self.assertTrue(question.get("blind_fall") and alert.get("blind_fall"))
        with self.subTest("down before the stall keeps its own timing"):
            # read on the floor before nothing came: its own question was due long before the tick, and B-004 tells
            # staff then, saying nobody was asked first
            notes = stalled(lambda t_ms: lying(t_ms, False), 11_000, 60_000, 62_000, 20, 21)
            self.assertEqual([(t_ms, kind) for t_ms, kind, _ in notes if kind in ("care.check", "care.alert")],
                             [(60_000, "care.check"), (60_000, "care.alert")])
            self.assertTrue(next(detail for _, kind, detail in notes if kind == "care.alert")["unasked"])

    def test_default_waits_and_a_30_s_stall_leave_the_whole_time_to_answer(self):
        """The default 20 s and 60 s, nothing for 30 s after the last frame: asked at the tick that came (41 s) and told
        40 s after that, not 30 s after it, at 60 s from when they were last seen."""
        (asked, _), (told, _) = self.asked_then_told(stalled(stop_short, 11_000, 41_000, 100_000, drop_ms=10_000))
        self.assertEqual((asked, told), (41_000, 81_000))


def standing(track=1, x=.1, y=2.0, vx=0.0):
    return {"id": track, "x_mm": int(x * 1000), "y_mm": int(y * 1000), "vx_mm_s": int(vx * 1000), "vy_mm_s": 0}


def bed(x, y):
    """A drawn bed from 0.2 m to 1.2 m across, 1.8 m to 2.8 m out: (0.1, 2.0) is beside it, (0.3, 2.2) in it."""
    return "bed" if .2 <= x <= 1.2 and 1.8 <= y <= 2.8 else None


def sofa(x, y):
    """A drawn sofa where bed() has its bed."""
    return "sofa" if bed(x, y) else None


def door(x, y):
    """A way out of the room beside (0.1, 2.0)."""
    return abs(x - .1) <= .3 and abs(y - 2.0) <= .3


class Care(unittest.TestCase):
    """CareWatch on its own: the posture and the drop as the posture rules would say them."""

    def setUp(self):
        self.care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        self.notes = []

    def frames(self, t_ms, until_ms, targets, posture, dropped=False, area=None, leaving=None, at=None, resting=False):
        """A frame every 100 ms from t_ms until until_ms. posture and dropped are every track's, or each track's by a
        dict; area(x, y) is the drawn bed or sofa area a point is in, leaving(x, y) whether it is by a way out, and at
        when the posture rules say the points last fell (dropped_at), given only where CareWatch.frame takes it, and
        resting whether every track is somewhere people rest. Returns where it stopped."""
        def by(value):
            return (lambda track: value.get(track)) if isinstance(value, dict) else (lambda track: value)
        extra = {"dropped_at": by(at)} if at is not None and "dropped_at" in inspect.signature(self.care.frame).parameters else {}
        while t_ms < until_ms:
            self.notes += [(t_ms, kind, detail) for kind, detail in self.care.frame(
                targets(t_ms) if callable(targets) else targets, None, lambda track: resting, t_ms,
                leaving=leaving or (lambda x, y: False), posture=by(posture), dropped=by(dropped),
                lying_area=area or (lambda x, y: None), **extra)]
            t_ms += 100
        return t_ms

    def ticks(self, t_ms, until_ms):
        """No frames: a tick each second, as GatewayState gives while frames do not come."""
        while t_ms < until_ms:
            self.notes += [(t_ms, kind, detail) for kind, detail in self.care.tick(t_ms)]
            t_ms += 1000
        return t_ms

    def blind(self, t_ms, renumber=True):
        """The frames stop, and with renumber the radar's numbers start again."""
        notes = self.care.no_data() + (self.care.renumbered() if renumber else [])
        self.notes += [(t_ms, kind, detail) for kind, detail in notes]

    def times(self, kind, track="any"):
        return [t_ms for t_ms, k, detail in self.notes if k == kind and track in ("any", detail.get("track"))]

    def detail(self, kind):
        return next(detail for _, k, detail in self.notes if k == kind)

    def look_elsewhere(self, t_ms):
        """Someone looks, for the room, at a concern this watch does not keep (a bed's): others, given only where
        CareWatch.acknowledge takes it, so that on code from before it these fail on what they check."""
        if "others" in inspect.signature(self.care.acknowledge).parameters:
            return self.care.acknowledge(t_ms=t_ms, others=True)
        return self.care.acknowledge(t_ms=t_ms)

    def stand_then_blind(self, dropped=False, until_ms=10_000, renumber=True):
        """Up at (0.1, 2.0), the points falling fast in the last 1.5 s if dropped, then the frames stop and, with
        renumber, the radar's numbers start again. Returns when they were last seen."""
        t_ms = self.frames(0, until_ms - 1500, [standing()], "stand")
        t_ms = self.frames(t_ms, until_ms, [standing()], "stand", dropped)
        self.blind(t_ms, renumber)
        return t_ms - 100

    def the_fall(self, kind):
        """When the concern about a fall seen as the radar went blind (blind_fall) had notes of this kind."""
        return [t_ms for t_ms, k, detail in self.notes if k == kind and detail.get("blind_fall")]

    def found_there(self, kind, track):
        """When the concern of the track found after had notes of this kind: its own, not the fall's."""
        return [t_ms for t_ms, k, detail in self.notes
                if k == kind and detail.get("track") == track and not detail.get("blind_fall")]

    def assert_the_fall(self, check_ms, alert_ms):
        """The fall's concern asked about at check_ms and told of at alert_ms, both of one event (its lineage, as when it
        began), staff told after it was asked, and nothing of it cleared."""
        self.assertEqual((self.the_fall("care.check"), self.the_fall("care.alert")), ([check_ms], [alert_ms]))
        events = {detail["lineage"] for _, k, detail in self.notes if detail.get("blind_fall")}
        self.assertEqual(len(events), 1, events)
        self.assertNotIn("unasked", next(d for _, k, d in self.notes if k == "care.alert" and d.get("blind_fall")))
        self.assertEqual([k for _, k, d in self.notes if k == "care.cleared" and d.get("lineage") in events], [])


class FoundDownThere(Care):
    """Someone found on the floor where a person was as the radar went blind, with no fall seen."""

    def test_a_drop_seen_just_before_the_frames_stopped_keeps_the_short_waits_and_the_clock(self):
        """Without it, asked 40 s after they were found (22 s) and told 120 s after: 62 s and 142 s, not 30 s and 70 s.
        The fall is a concern of its own (FellAsTheRadarWentBlind); the track found on the floor where it was seen is
        asked about and told of with it, on a fall's waits from when they were last seen."""
        seen = self.stand_then_blind(dropped=True)
        self.frames(22_000, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assert_the_fall(seen + 20_000, seen + 60_000)
        self.assertEqual((self.found_there("care.check", 0), self.found_there("care.alert", 0)),
                         ([seen + 20_000], [seen + 60_000]))

    def test_an_abrupt_stop_seen_just_before_keeps_the_short_waits(self):
        """Stopped short 2 s before the frames stopped, with no drop: no fall seen, so no concern of its own (two people
        who walked and sat down were taken for one on the replays, review of P3BH), but a place where a fall may have
        been: the track found on the floor there has the fall's waits from when they were last seen."""
        def walk(t_ms):   # 1.5 m/s along x to (0.1, 2.0), stopped there from 8 s
            return [standing(x=.1 - 1.5 * (8_000 - t_ms) / 1000, vx=1.5)] if t_ms < 8_000 else [standing()]
        with self.subTest("never found"):
            t_ms = self.frames(0, 10_000, walk, "stand")
            self.care.no_data()
            self.ticks(t_ms, 100_000)
            self.assertEqual((self.times("care.check"), self.times("care.alert")), ([], []))
        with self.subTest("found on the floor there"):
            self.setUp()
            t_ms = self.frames(0, 10_000, walk, "stand")
            self.care.no_data()
            seen = t_ms - 100
            self.frames(22_000, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
            self.assertEqual(self.the_fall("care.check"), [])
            self.assertEqual((self.found_there("care.check", 0), self.found_there("care.alert", 0)),
                             ([seen + 20_000], [seen + 60_000]))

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
        self.assert_the_fall(t_ms - 100 + 20_000, t_ms - 100 + 60_000)
        self.assertEqual(self.found_there("care.check", 0), [t_ms - 100 + 20_000])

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

    def test_after_someone_looks_the_wait_they_keep_is_the_one_looked_at(self):
        """Asked about from the place, then "They are OK": the wait someone looking keeps is that watch's (B-050).
        Another track down there may be anyone, them or not: it still counts from the place (review of P3BG), asked
        about at once and told 80 s after; cleared with the look, it was asked 40 s after it was found. The one looked
        at was the only concern being asked about, so the look was at it: held 5 minutes (B-050), not asked again
        here. Put back to its own clock, someone alone in the room and looked at was asked again at once (the
        property tests' CareMachine)."""
        seen = self.stand_then_blind()
        t_ms = self.frames(22_000, 50_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check"), [seen + 40_000])
        self.care.acknowledge("acknowledged", t_ms)
        self.frames(t_ms, 200_000, [standing(track=0, x=.3, y=2.2), standing(track=5, x=.2, y=2.1)], "floor")
        self.assertEqual((self.times("care.check", 5), self.times("care.alert", 5)), ([t_ms], [t_ms + 80_000]))
        self.assertEqual(self.times("care.check", 0), [seen + 40_000])

    def test_looking_at_one_leaves_the_place_of_someone_else_0_8_m_away(self):
        """Two people in view as the radar went blind, 0.8 m apart. The first is found on the floor where they were,
        asked about and looked at; the second, found on the floor 0.6 m from where they were 5 s later, 1.4 m from the
        first, counts from when they were last seen. Clearing every place within 1 m of what was looked at took the
        second's with it, and they were asked about 40 s after they were found (review of P3BG)."""
        two = [standing(track=1), standing(track=2, x=.9)]
        t_ms = self.frames(0, 10_000, two, "stand")
        self.blind(t_ms)
        t_ms = self.frames(22_000, 50_000, [standing(track=0)], "floor")
        self.assertEqual(self.times("care.check", 0), [9_900 + 40_000])
        self.care.acknowledge("acknowledged", t_ms)
        t_ms = self.frames(t_ms, 55_000, [standing(track=0)], "floor")
        self.frames(t_ms, 200_000, [standing(track=0), standing(track=5, x=1.5)], "floor")
        self.assertEqual((self.times("care.check", 5), self.times("care.alert", 5)), ([55_000], [55_000 + 80_000]))
        # the one looked at was the only concern being asked about: the look was at it, held 5 minutes (B-050)
        self.assertEqual(self.times("care.check", 0), [9_900 + 40_000])

    def test_two_places_at_one_spot_both_outlast_someone_looking(self):
        """Seen there as the radar went blind twice, 20 s apart, and someone found on the floor there looked at: a track
        found down there after counts from the earlier while it is kept, then from the later."""
        self.stand_then_blind()
        t_ms = self.frames(22_000, 30_000, [standing(track=0)], "stand")
        self.blind(t_ms)   # places from 9.9 s and 29.9 s
        t_ms = self.frames(35_000, 50_000, [standing(track=0)], "floor")
        self.assertEqual(self.times("care.check", 0), [9_900 + 40_000])
        self.care.acknowledge("acknowledged", t_ms)
        t_ms = self.frames(t_ms, 60_000, [standing(track=0)], "floor")
        t_ms = self.frames(t_ms, 75_000, [standing(track=0), standing(track=5, x=.2, y=2.1)], "floor")
        self.frames(t_ms, 200_000, [standing(track=0), standing(track=5, x=.2, y=2.1), standing(track=6, x=0)], "floor")
        self.assertEqual(self.times("care.check", 5), [60_000])   # 50.1 s since 9.9 s, past its 40 s
        self.assertEqual(self.times("care.check", 6), [75_000])   # 9.9 s gone at 69.9 s: 45.1 s since 29.9 s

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

    def test_a_drop_well_before_the_radar_went_blind_and_no_floor_is_no_fall(self):
        """Sat down fast at 3 s, the posture rules saying so for their whole minute, read sitting, then the frames stop
        at 10 s: seven seconds on and no floor reading, it was no fall (BLIND_FRESH_MS). With the whole minute counted,
        nine people who had sat down fast were asked about and staff told on the replays (review of P3BH)."""
        t_ms = self.frames(0, 3_000, [standing()], "stand")
        t_ms = self.frames(t_ms, 10_000, [standing()], "sit", dropped=True)
        self.blind(t_ms)
        self.ticks(t_ms, 100_000)
        self.assertEqual((self.times("care.check"), self.times("care.alert")), ([], []))

    def test_the_5_s_are_counted_to_the_room_s_last_frame_not_the_track_s(self):
        """Down fast at 4.1 s, the track gone at 8 s, frames with nobody in them to 9.8 s, then they stop: lost 1.9 s
        before, the watch still counts as in view (LOST_IN_VIEW_MS), but its drop was 5.7 s before the last frame the
        room had, so no fall. Counted to the track's own last frame it was 3.8 s, and a fall: one on the replays
        (review of P3BH)."""
        t_ms = self.frames(0, 4_100, [standing()], "stand")
        t_ms = self.frames(t_ms, 8_000, [standing()], "sit", dropped=True)
        t_ms = self.frames(t_ms, 9_900, [], None)
        self.blind(t_ms)
        self.ticks(t_ms, 100_000)
        self.assertEqual((self.times("care.check"), self.times("care.alert")), ([], []))

    def test_a_drop_within_5_s_of_the_radar_going_blind_is_a_fall(self):
        """The same drop 4 s before the frames stop: a fall not yet read on the floor."""
        t_ms = self.frames(0, 6_000, [standing()], "stand")
        t_ms = self.frames(t_ms, 10_000, [standing()], "stand", dropped=True)
        self.blind(t_ms)
        self.ticks(t_ms, 100_000)
        self.assertEqual(len(self.the_fall("care.check")), 1)
        self.assertEqual(len(self.the_fall("care.alert")), 1)

    def test_a_second_drop_within_the_minute_counts_from_its_own_time(self):
        """Down fast at 1 s, up, and down fast again at 8.5 s, the posture rules saying so all along: dropped_at says
        the second is new, so the frames stopping at 10 s take it for a fall. Frames given dropped_at only where
        CareWatch.frame takes it."""
        import inspect
        takes = "dropped_at" in inspect.signature(self.care.frame).parameters
        t_ms = 0
        while t_ms < 10_000:
            extra = {"dropped_at": (lambda track, at=(1_000 if t_ms < 8_500 else 8_500): at)} if takes else {}
            self.notes += [(t_ms, kind, detail) for kind, detail in self.care.frame(
                [standing()], None, lambda track: False, t_ms, posture=lambda track: "stand",
                dropped=lambda track: t_ms >= 1_000, **extra)]
            t_ms += 100
        self.blind(t_ms)
        self.ticks(t_ms, 100_000)
        self.assertEqual(len(self.the_fall("care.check")), 1)

    def test_an_abrupt_stop_well_before_the_radar_went_blind_is_no_fall(self):
        """Stopped short from a walk at 3 s, still standing there at 10 s when the frames stop: no fall."""
        def walk(t_ms):   # 1.5 m/s along x to (0.1, 2.0), stopped there from 3 s
            return [standing(x=.1 - 1.5 * (3_000 - t_ms) / 1000, vx=1.5)] if t_ms < 3_000 else [standing()]
        t_ms = self.frames(0, 10_000, walk, "stand")
        self.blind(t_ms)
        self.ticks(t_ms, 100_000)
        self.assertEqual((self.times("care.check"), self.times("care.alert")), ([], []))

    def test_found_again_on_the_floor_the_clock_goes_on(self):
        """Asked at the tick at 30 s with the radar still away, found on the floor at 36 s: told at 70 s, the 40 s
        between a question and an alert after it was asked, and not asked again. The track found there is a concern of
        its own, and may be them: asked about when found, and told of with the fall. Told 40 s after it was found, at
        76 s, it was later than the fall it may be (review of P3BH)."""
        self.stand_then_blind(dropped=True)
        t_ms = self.ticks(10_000, 36_000)
        self.frames(t_ms, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assert_the_fall(30_000, 70_000)
        self.assertEqual((self.found_there("care.check", 0), self.found_there("care.alert", 0)), ([36_000], [70_000]))

    def test_found_down_after_the_fall_was_asked_about_is_told_with_it(self):
        """The fall asked about at 30 s with the radar away, and a track read on the floor where it was at 50 s, at 80 s
        or at 90 s: it may be them. On its own question's clock it was told 40 s after it was found, 20 s or more after
        the fall, and found a minute after they were last seen it was not counted from then at all (review of P3BH).
        Told with the fall, or at once once the fall has been, its notes naming it, and a concern of its own."""
        for found, told in ((50_000, 70_000), (80_000, 80_000), (90_000, 90_000)):
            with self.subTest(found_s=found / 1000):
                self.setUp()
                self.stand_then_blind(dropped=True)
                t_ms = self.ticks(10_000, found)
                self.frames(t_ms, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
                self.assert_the_fall(30_000, 70_000)
                self.assertEqual((self.found_there("care.check", 0), self.found_there("care.alert", 0)), ([found], [told]))
                fall = next(d for _, k, d in self.notes if k == "care.check" and d.get("blind_fall"))
                for kind in ("care.check", "care.alert"):
                    detail = next(d for _, k, d in self.notes if k == kind and d.get("track") == 0)
                    self.assertEqual(detail.get("related"), [{"watch_id": fall["watch_id"], "lineage": fall["lineage"]}], kind)
                    self.assertNotEqual(detail["lineage"], fall["lineage"], "a concern of its own")
                alert = next(d for _, k, d in self.notes if k == "care.alert" and d.get("track") == 0)
                if found < told:
                    self.assertNotIn("unasked", alert)   # asked about at 50 s, itself
                else:
                    # told in the pass it was first asked about: nobody asked it first, whoever was asked about the fall
                    # it may be (review of P3BI: "asked A" read as "asked B")
                    self.assertEqual((alert.get("unasked"), alert.get("related_asked")), (True, True))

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
            # still for 5 minutes: asked when the Hub comes to it (301 s), and told the 40 s between after, never unasked
            self.assert_told_of_a_fall(301_000, 341_000)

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

    def test_a_wave_after_the_drop_says_they_are_fine_and_nothing_starts(self):
        """Someone who waved (fine, while not on the floor) after a drop is not made a concern by it: a wave answers
        what came before it, and the radar going blind does not override that. A drop after the wave is news it never
        answered (test_a_wave_fine_or_a_look_before_an_independent_drop_answers_nothing_of_it)."""
        t_ms = self.frames(0, 8_500, [standing()], None)
        t_ms = self.frames(t_ms, 9_500, [standing()], None, dropped=True)
        self.care.waved(1)
        t_ms = self.frames(t_ms, 10_000, [standing()], None, dropped=True)
        self.blind(t_ms)
        self.ticks(t_ms, 100_000)
        self.assertEqual([k for _, k, _ in self.notes], [])

    def test_a_wave_fine_or_a_look_before_an_independent_drop_answers_nothing_of_it(self):
        """A wave at 5 s, then a fast drop from 8.5 s and the frames stopping at 10 s: the wave, from before, kept this
        fall from ever being asked about (review of P3BH). So did "fine", or someone looking, at a question about
        keeping still 8 s before the drop. Asked about 20 s after they were last seen, and told 40 s after that."""
        t_ms = self.frames(0, 5_000, [standing()], None)
        self.care.waved(1)
        t_ms = self.frames(t_ms, 8_500, [standing()], None)
        t_ms = self.frames(t_ms, 10_000, [standing()], None, dropped=True)
        self.blind(t_ms)
        self.ticks(t_ms, 100_000)
        self.assert_told_of_a_fall(30_000, 70_000)
        for answer in ("fine", "looked at"):
            with self.subTest(answer):
                self.setUp()
                self.care = CareWatch(check_s=60, alert_s=600, abrupt_check_s=20, abrupt_alert_s=60)
                t_ms = self.frames(0, 62_000, [standing()], None)   # still, with no height: asked about at a minute
                said = self.care.said("fine", t_ms) if answer == "fine" else self.care.acknowledge("acknowledged", t_ms)
                self.notes += [(t_ms, k, d) for k, d in said]
                t_ms = self.frames(t_ms, 68_500, [standing()], None)
                t_ms = self.frames(t_ms, 70_000, [standing()], None, dropped=True)
                self.blind(t_ms)
                self.ticks(t_ms, 200_000)
                self.assertEqual((self.the_fall("care.check"), self.the_fall("care.alert")), ([90_000], [130_000]))

    def test_a_drop_or_a_stop_seen_100_ms_into_a_sofa_area_is_lying_down_there(self):
        """Into a drawn sofa area at 9.8 s, new numbers at 10 s: not yet the 300 ms in it after which lying there is
        the area's, and the drop or the stop seen there counted as a fall, asked about and told of (review of P3BG). The
        frame it was first seen in says: in the area, nothing; beside it, a fall, the track in the area by then or not."""
        def walk(stop_ms, x, y):   # 1.5 m/s along x for 2 s, stopping at (x, y) at stop_ms
            def at(t_ms):
                if t_ms >= stop_ms:
                    return [standing(x=x, y=y)]
                return [standing(x=x - 1.5 * min(stop_ms - t_ms, 2_000) / 1000, y=y, vx=1.5)]
            return at
        in_sofa = standing(x=.3, y=2.2)
        for what in ("a drop", "a stop"):
            # a stop with no drop is a place, not a concern, beside the area too (BLIND_FRESH_MS)
            for beside, checks in ((False, []), (True, [30_000] if what == "a drop" else [])):
                with self.subTest(what, first_seen_beside_it=beside):
                    self.setUp()
                    if what == "a drop":   # first said at 9.8 s in the sofa, or at 9.6 s beside it
                        t_ms = self.frames(0, 9_600, [standing()], "stand", area=sofa)
                        t_ms = self.frames(t_ms, 9_800, [standing()], "stand", dropped=beside, area=sofa)
                        t_ms = self.frames(t_ms, 10_000, [in_sofa], "stand", dropped=True, area=sofa)
                    elif beside:           # stopped short at 9.6 s beside it, then in it
                        t_ms = self.frames(0, 9_800, walk(9_600, .1, 2.0), "stand", area=sofa)
                        t_ms = self.frames(t_ms, 10_000, [in_sofa], "stand", area=sofa)
                    else:                  # stopped short at 9.8 s in it
                        t_ms = self.frames(0, 10_000, walk(9_800, .3, 2.2), "stand", area=sofa)
                    self.notes += [(t_ms, k, d) for k, d in self.care.renumbered()]
                    self.ticks(t_ms, 100_000)
                    self.assertEqual(self.times("care.check"), checks)

    def test_walked_out_by_a_door_just_before_the_gap_is_not_a_fall(self):
        """Gone by a way out in the frame before the frames stopped: they walked out, whatever the posture rules said of
        their points (review of P3BG). The same away from any way out is a fall seen as the radar went blind."""
        for leaving, checks in ((door, []), (None, [30_000])):
            with self.subTest(by_a_door=leaving is not None):
                self.setUp()
                t_ms = self.frames(0, 8_500, [standing()], "stand", leaving=leaving)
                t_ms = self.frames(t_ms, 10_000, [standing()], "stand", dropped=True, leaving=leaving)
                t_ms = self.frames(t_ms, 10_100, [], None, leaving=leaving)
                self.blind(t_ms)
                self.ticks(11_000, 100_000)
                self.assertEqual(self.times("care.check"), checks)

    def test_frames_with_nobody_in_them_count_for_3_s_before_the_gap_and_no_longer(self):
        """Frame after frame with nobody in it, from just after they were last seen to the last frame before the gap:
        in view as the radar went blind if that last frame came no more than LOST_IN_VIEW_MS after they were last seen,
        and not if it came 100 ms later. Let go as passing (read upright) and kept as lost (still a long while, no
        posture) alike (review of P3BG)."""
        for kept, posture, until_ms, asked_ms in (("let go as passing", "stand", 10_000, 30_000),
                                                  ("kept as lost", None, 300_000, 304_000)):
            seen = until_ms - 100
            for last_ms, checks in ((seen + LOST_IN_VIEW_MS, [asked_ms]), (seen + LOST_IN_VIEW_MS + 100, [])):
                with self.subTest(kept, after_ms=last_ms - seen):
                    self.setUp()
                    t_ms = self.frames(0, until_ms - 1500, [standing()], posture)
                    t_ms = self.frames(t_ms, until_ms, [standing()], posture, dropped=True)
                    t_ms = self.frames(t_ms, last_ms + 100, [], None)
                    self.blind(t_ms)
                    self.ticks((t_ms // 1000 + 1) * 1000, until_ms + 100_000)
                    self.assertEqual(self.times("care.check"), checks)


class ABlindFallIsItsOwn(Care):
    """A fall seen as the radar went blind belongs to its event: no track found after takes it over, so nothing a track
    does ends it, nor its wave, nor anyone's voice; only someone looking does. After a short gap the radar may give the
    old number to anyone, and after new numbers any number may be anyone (review of P3BG)."""

    GAPS = (("a short gap", False), ("new numbers", True))

    def fallen(self, renumber):
        """Down fast at (0.1, 2.0) just before the frames stopped (9.9 s), still read standing, and with renumber the
        radar's numbers started again. Returns the number the radar gives first after: 1 again after a short gap, 0
        after new numbers."""
        self.stand_then_blind(dropped=True, renumber=renumber)
        return 0 if renumber else 1

    def test_only_a_bystander_back_where_they_fell(self):
        """Someone else standing where they fell, under the number the person had or another after a short gap, or a new
        one after new numbers, and the person never found again: the bystander up there ended it at once, under either
        number after a short gap (review of P3BG)."""
        for gap, renumber, other in (*((gap, renumber, None) for gap, renumber in self.GAPS),
                                     ("a short gap, another number", False, 5)):
            with self.subTest(gap):
                self.setUp()
                number = self.fallen(renumber)
                self.frames(22_000, 200_000, [standing(track=other if other is not None else number, x=.3, y=2.2)], "stand")
                self.assert_the_fall(29_900, 69_900)

    def test_the_one_down_and_a_bystander_in_one_frame_either_way_round(self):
        """The person on the floor where they fell and someone standing beside them, in one frame, listed either way
        round, the bystander with the number the person had. Whichever came first took the fall over: the bystander
        ended it, or kept it under a track that never shows the person, and the person's own track counted from when it
        was found (review of P3BG). The fall is asked about and told of on its own clock, and the track down there is
        asked about and told of with it; the bystander is nobody's concern."""
        for gap, renumber in self.GAPS:
            for first in ("bystander", "down"):
                with self.subTest(gap, first=first):
                    self.setUp()
                    number = self.fallen(renumber)
                    people = {"bystander": standing(track=number, x=.2, y=1.6), "down": standing(track=7, x=.3, y=2.2)}
                    order = [people[first], people["down" if first == "bystander" else "bystander"]]
                    self.frames(22_000, 200_000, order, {number: "stand", 7: "floor"})
                    self.assert_the_fall(29_900, 69_900)
                    self.assertEqual((self.found_there("care.check", 7), self.found_there("care.alert", 7)),
                                     ([29_900], [69_900]))
                    self.assertEqual(self.times("care.check", number), [])

    def test_up_there_for_longer_than_getting_up_takes_ends_nothing(self):
        """The track where they fell read on the floor, then standing there, RISE_MS and UP_MS over, once they had been
        asked about: under the old number, that ended the fall as getting up (review of P3BG). It may be them up, or
        someone else there: the fall goes on to staff. The track's own concern, from its own readings, ends."""
        for gap, renumber in self.GAPS:
            with self.subTest(gap):
                self.setUp()
                number = self.fallen(renumber)
                t_ms = self.frames(22_000, 32_000, [standing(track=number, x=.3, y=2.2)], "floor")
                self.frames(t_ms, 200_000, [standing(track=number, x=.3, y=2.2)], "stand")
                self.assert_the_fall(29_900, 69_900)
                self.assertEqual(self.found_there("care.cleared", number), [32_000 + care.UP_MS])

    def test_a_wave_from_a_track_back_there_is_its_own(self):
        """A track where they fell, with no height to go by, waves once they have been asked about: under the old
        number the wave ended the question, and under new numbers it was asked again at the next frame (review of
        P3BG)."""
        for gap, renumber in self.GAPS:
            with self.subTest(gap):
                self.setUp()
                number = self.fallen(renumber)
                t_ms = self.frames(22_000, 35_000, [standing(track=number, x=.3, y=2.2)], None)
                self.notes += [(t_ms, k, d) for k, d in self.care.waved(number)]
                self.frames(t_ms, 200_000, [standing(track=number, x=.3, y=2.2)], None)
                self.assert_the_fall(29_900, 69_900)

    def test_someone_in_the_room_saying_fine_ends_it(self):
        """The speaker node cannot tell who spoke. Until 11/27 "fine" was passed on and staff told all the same (review of
        P3BG); since, it is an answer, and ends the fall seen as the radar went blind as "They are OK" does
        (test_only_someone_looking_ends_it): "我说了我没事，他还一直再报警"."""
        for gap, renumber in self.GAPS:
            with self.subTest(gap):
                self.setUp()
                self.fallen(renumber)
                t_ms = self.frames(22_000, 35_000, [], None)
                self.notes += [(t_ms, k, d) for k, d in self.care.said("fine", t_ms)]
                self.frames(t_ms, 200_000, [], None)
                self.assertEqual((self.the_fall("care.check"), self.the_fall("care.cleared")), ([29_900], [35_000]))
                self.assertEqual(self.detail("care.cleared")["reason"], "said_fine")
                self.assertEqual(self.the_fall("care.alert"), [])
                self.assertIsNone(self.care.snapshot(200_000))

    def test_only_someone_looking_ends_it(self):
        """"They are OK" before it is asked about leaves it to be asked (B-050: that look was at nothing of this); once
        it has been asked about, it ends it, and nothing more is said of it."""
        for gap, renumber in self.GAPS:
            with self.subTest(gap):
                self.setUp()
                self.fallen(renumber)
                t_ms = self.ticks(10_000, 15_000)
                self.notes += [(t_ms, k, d) for k, d in self.care.acknowledge("acknowledged", t_ms)]
                t_ms = self.ticks(t_ms, 40_000)
                self.notes += [(t_ms, k, d) for k, d in self.care.acknowledge("acknowledged", t_ms)]
                self.ticks(t_ms, 200_000)
                self.assertEqual((self.the_fall("care.check"), self.the_fall("care.cleared")), ([30_000], [40_000]))
                self.assertEqual(self.the_fall("care.alert"), [])
                self.assertIsNone(self.care.snapshot(200_000))


class StoppedShortAndFell(Care):
    """Stopped abruptly from a walk, nothing read of their height yet, and the points falling fast just before the
    frames stopped: kept as lost, as before B-017, it was taken over by whoever the radar gave the number to after a
    short gap, or by a track found near, and ended by them standing there (review of P3BH). It is a fall seen as the
    radar went blind, its event's own, on its own clock: staff are told no later than before B-017."""

    @staticmethod
    def walk(t_ms):   # 1.5 m/s along x to (0.1, 2.0), stopped there from 8 s
        return [standing(x=.1 - 1.5 * (8_000 - t_ms) / 1000, vx=1.5)] if t_ms < 8_000 else [standing()]

    def stopped_and_fell(self, until_ms=10_000, beside=None):
        """Walks in and stops short at 8 s, still from 7.8 s, nothing read of their height, the points falling fast in
        the last 1.5 s before the frames stop at until_ms, with someone standing at beside if given (track 2). A short
        gap: the radar's numbers go on."""
        others = [standing(track=2, x=beside[0], y=beside[1])] if beside else []
        t_ms = self.frames(0, until_ms - 1500, lambda t: self.walk(t) + others, None)
        t_ms = self.frames(t_ms, until_ms, lambda t: self.walk(t) + others, None, dropped={1: True})
        self.blind(t_ms, renumber=False)

    def test_whoever_comes_back_after_a_short_gap_ends_nothing(self):
        """Back under their number, or under another, or the one who stood beside them back where they stood: each,
        standing there, took the concern over and ended it at once, never asked about (review of P3BH). Asked about
        20 s after they stopped and told 40 s after that, as with no gap (the reference), and nobody else is asked
        after."""
        t_ms = self.frames(0, 8_500, self.walk, None)   # the reference: the frames never stop
        t_ms = self.frames(t_ms, 10_000, self.walk, None, dropped=True)
        self.frames(t_ms, 200_000, self.walk, None)
        self.assertEqual((self.times("care.check"), self.times("care.alert")), ([27_800], [67_800]))
        for who, back, beside in (("their number", standing(track=1, x=.3, y=2.2), None),
                                  ("another number", standing(track=5, x=.3, y=2.2), None),
                                  ("the one beside them", standing(track=2, x=.6, y=2.4), (.6, 2.4))):
            with self.subTest(who):
                self.setUp()
                self.stopped_and_fell(beside=beside)
                self.frames(22_000, 200_000, [back], "stand")
                self.assert_the_fall(27_800, 67_800)
                self.assertEqual(self.times("care.check", back["id"]), [])

    def test_asked_about_before_the_gap_it_stays_asked_and_is_told_on_its_own_clock(self):
        """Stopped short at 8 s and asked about at 27.8 s, the points falling fast just before the frames stopped at
        30 s: not asked again, and staff told at 67.8 s, as with no gap. Back under their number and standing, it was
        ended as moving (review of P3BH)."""
        self.stopped_and_fell(until_ms=30_000)
        self.frames(35_000, 200_000, [standing(track=1, x=.3, y=2.2)], "stand")
        self.assertEqual(self.times("care.check"), [27_800])
        self.assertEqual(self.the_fall("care.alert"), [67_800])
        self.assertEqual([k for _, k, _ in self.notes if k == "care.cleared"], [])

    def test_a_hub_that_comes_to_it_late_tells_staff_when_it_did_before_b017(self):
        """Nothing at all after the last frame (9.9 s) until a tick at 100 s. Before B-017 it was kept over the gap on
        its own clock, and that tick asked and told staff, saying nobody was asked first (B-004). As a fall seen as the
        radar went blind it is asked about first, but staff are never told later than that: the same tick, the same
        words. (So before B-017 too: this one holds the line, it does not show a fault.)"""
        self.stopped_and_fell()
        self.ticks(100_000, 110_000)
        self.assertEqual((self.times("care.check"), self.times("care.alert")), ([100_000], [100_000]))
        self.assertTrue(self.detail("care.alert")["unasked"])


class LookedAtForTheRoom(Care):
    """"They are OK" on the Hub's screen is for the room (Hub.acknowledge_care), not for one concern (B-168). A track
    asked about only on a clock brought back to a place, or to a fall seen as the radar went blind, may be someone
    other than whoever was looked at whenever another concern is being asked about or told of, however near: it goes
    back to its own clock, as before B-017, and is asked about and told of no later than then. The only concern in the
    room, or one asked about on its own clock, is held as ever (B-050; reviews of P3BI, P3BJ)."""

    def look_through_the_hub(self, t_ms, sofa_open=False, help_open=False):
        """They are OK, pressed on the Hub's screen at t_ms: Hub.acknowledge_care as the page calls it, this CareWatch
        the room's. The notes it gives go with the others. sofa_open: the bed and sofa rules have a concern open too.
        help_open: a call for help the Hub still holds, its concern ended, nobody having looked (as test_review12's
        P3AD case sets it up)."""
        import tempfile
        from unittest import mock
        from tests.test_notes_isolated import hub_in
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = GatewayState("gw-1", "gateway", "x", [], DEFAULTS, {**DEFAULT_RADAR, "height": 1.63})
            state.care = self.care
            if sofa_open:
                state.rest.snapshot = lambda now: {"rule": "sofa", "stage": CHECK}
            hub.states[state.id] = state
            if help_open:
                hub.help_open.add(state.id)
            hub._notes = lambda st, notes, now: self.notes.extend((now, kind, detail) for kind, detail in notes)
            with mock.patch("s2i_hub.hub.wall_ms", return_value=t_ms):
                hub.acknowledge_care(state.id, by="Night staff")

    def test_looking_at_another_concern_leaves_one_found_down_where_a_fall_was_to_its_own_clock(self):
        """A down fast just before the radar went blind, a fall seen as it did (asked about at 30 s); C on the floor
        2.8 m away since 0 s (asked about at 40 s); B read on the floor 0.28 m from A at 50 s, no drop of their own.
        Before B-017 B was asked about at 90 s and told of at 170 s. Now B is asked about at once, on A's clock, and
        staff looking at C at 60 s, for the room, held B 5 minutes as looked at: not told of at 170 s (review of P3BI).
        Back to its own clock: asked about at 90 s and told of at 170 s, as before."""
        people, posture = [standing(track=1), standing(track=2, x=2.5, y=3.5)], {1: "stand", 2: "floor"}
        t_ms = self.frames(0, 8_500, people, posture)
        t_ms = self.frames(t_ms, 10_000, people, posture, dropped={1: True})
        self.blind(t_ms)
        self.ticks(10_000, 50_000)
        self.frames(50_000, 60_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.look_through_the_hub(60_000)
        self.frames(60_000, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check", 0)[-1:], [90_000])
        self.assertEqual(self.times("care.alert", 0), [170_000])
        cleared = [(t, d.get("by")) for t, k, d in self.notes if k == "care.cleared" and d.get("x") == 2.5]
        self.assertEqual(cleared, [(60_000, "Night staff")], "C, looked at")

    def test_alone_and_looked_at_a_borrowed_question_is_held_too(self):
        """The property tests' case: one track, the frames stop, the same place read on the floor, asked about from the
        place, and someone looks, through the Hub, while it is the only concern. The look can only have been at it:
        held 5 minutes (B-050), not asked again at its own clock straight after."""
        seen = self.stand_then_blind()
        t_ms = self.frames(22_000, 50_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check", 0), [seen + 40_000])
        self.look_through_the_hub(t_ms)
        self.frames(t_ms, 300_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check", 0), [seen + 40_000])

    def test_a_sofa_concern_open_too_leaves_the_borrowed_one_to_its_own_clock(self):
        """The only care concern a question borrowed from a place, but a sofa concern open as well when staff look: the
        look may have been at the sofa, so the borrowed question goes back to its own clock and is asked about at 62 s,
        40 s after it was found, as before B-017. The Hub says so (others); held, it was asked again at 390 s."""
        seen = self.stand_then_blind()
        t_ms = self.frames(22_000, 50_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check", 0), [seen + 40_000])
        self.look_through_the_hub(t_ms, sofa_open=True)
        self.frames(t_ms, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check", 0), [seen + 40_000, 62_000])

    def test_a_call_for_help_still_open_leaves_the_borrowed_one_to_its_own_clock(self):
        """Review of P3BK: C called for help while asked about, then got up and out of their concern; the Hub still
        holds the call, nobody having looked, and the care watch has no call (called_ms) and B as its only concern,
        asked about from a place. Staff look at C's call at 50 s: B goes back to its own clock, asked about at 62 s and
        told of at 142 s, as before B-017. Taken as the only concern, it was held 5 minutes."""
        seen = self.stand_then_blind()
        t_ms = self.frames(22_000, 50_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check", 0), [seen + 40_000])
        self.assertIsNone(self.care.called_ms)
        self.look_through_the_hub(t_ms, help_open=True)
        self.frames(t_ms, 200_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check", 0), [seen + 40_000, 62_000])
        self.assertEqual(self.times("care.alert", 0), [142_000])

    def test_a_concern_0_8_m_off_looked_at_leaves_the_borrowed_one_to_its_own_clock(self):
        """Review of P3BJ: as above, but C on the floor 0.8 m from B and just over 1 m from A, back in view on its own
        at 49 s and beside B from 50 s on, both in view as staff look. Taken as at the same place, B was held 5 minutes
        and not told of at 170 s. Another concern being asked about, however near, and the look may have been at it: B
        goes back to its own clock, asked about at 90 s and told of at 170 s, as before B-017."""
        people, posture = [standing(track=1), standing(track=2, x=1.1, y=2.2)], {1: "stand", 2: "floor"}
        t_ms = self.frames(0, 8_500, people, posture)
        t_ms = self.frames(t_ms, 10_000, people, posture, dropped={1: True})
        self.blind(t_ms)
        self.ticks(10_000, 49_000)
        t_ms = self.frames(49_000, 50_000, [standing(track=3, x=1.1, y=2.2)], "floor")
        both = [standing(track=3, x=1.1, y=2.2), standing(track=0, x=.3, y=2.2)]
        self.frames(t_ms, 60_000, both, "floor")
        self.assertEqual([t for t, k, d in self.notes if k == "care.check" and d.get("x") == 1.1], [40_000], "C asked")
        self.look_through_the_hub(60_000)
        self.frames(60_000, 200_000, both, "floor")
        self.assertEqual(self.times("care.check", 0)[-1:], [90_000])
        self.assertEqual(self.times("care.alert", 0), [170_000])

    def test_asked_about_on_its_own_clock_it_is_held_as_ever(self):
        """A track found on the floor at 22 s where someone was last seen at 9.9 s: asked about at 49.9 s from the
        place, and its own clock came to its question at 62 s. Looked at at 70 s, after that: held 5 minutes, as before
        B-017 (B-050), and asked again at 410 s."""
        self.stand_then_blind()
        self.frames(22_000, 70_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.look_through_the_hub(70_000)
        self.frames(70_000, 420_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.assertEqual(self.times("care.check", 0)[-1:], [410_000])


class KeptOverNewNumbers(Care):
    """A question kept over new numbers (renumbered), under the track that took it over: nothing says that track, or
    the voice, is the person it is about. Its wave, or "fine" from anyone, ended the question, and its next frame asked
    it again (review of P3BG; a fault from before B-017). Each is passed on, as one from the floor is."""

    def kept_then(self, answer):
        self.care = CareWatch(check_s=60, alert_s=600, abrupt_check_s=20, abrupt_alert_s=60)
        t_ms = self.frames(0, 70_000, [standing()], None)   # still, with no height: asked about at a minute
        self.notes += [(t_ms, k, d) for k, d in self.care.renumbered()]
        t_ms = self.frames(t_ms, 80_000, [standing(track=0)], None)
        self.notes += [(t_ms, k, d) for k, d in answer(t_ms)]
        self.frames(t_ms, 610_000, [standing(track=0)], None)

    def test_a_wave_ends_nothing_and_it_is_asked_once(self):
        self.kept_then(lambda t_ms: self.care.waved(0))
        self.assertEqual(self.times("care.check"), [60_000])
        self.assertEqual([k for _, k, _ in self.notes if k == "care.cleared"], [])
        self.assertEqual(self.times("care.alert"), [600_000])
        self.assertEqual(self.times("care.waved"), [80_000])

    def test_fine_ends_it_and_whoever_is_there_is_their_own_concern_after(self):
        """Until 11/27 "fine" was passed on as a wave is; since, it is an answer (care.py said): the concern ends, and the
        track there, still keeping still, is asked about on its own clock from then, a minute later."""
        self.kept_then(lambda t_ms: self.care.said("fine", t_ms))
        self.assertEqual(self.times("care.check"), [60_000, 140_000])
        self.assertEqual([(t_ms, d["reason"]) for t_ms, k, d in self.notes if k == "care.cleared"], [(80_000, "said_fine")])
        self.assertEqual(self.times("care.alert"), [])


class AskedFirst(Care):
    """A concern made or put back with no question of its own before is asked about first, when the Hub comes to it, and
    staff are told the waits between a question and an alert after (review of P3BG). Unless its own clock and its own
    waits, as before B-017, say staff are told by then: then they are, never later than before, and in the pass that
    asks, the alert says nobody was asked first, as after a stall (B-004; review of P3BH). CareWatch on its own;
    AskedFirstHoweverLate goes through GatewayState."""

    def test_still_a_while_then_a_fall_as_the_frames_stopped_and_a_late_tick(self):
        """Still from 70 s with no height, a fast drop over the last 1.5 s before the frames stopped at 100 s, waits of
        20 s and 21 s after a fall, and the Hub came to it at 102.5 s. Put on to 20 s before it was last seen (79.9 s),
        both waits had passed: asked and told in that one tick, unasked. Asked then, told 1 s after (review of P3BG)."""
        self.care = CareWatch(900, 1800, 20, 21)
        t_ms = self.frames(70_000, 98_500, [standing()], None)
        t_ms = self.frames(t_ms, 100_000, [standing()], None, dropped=True)
        self.blind(t_ms, renumber=False)
        for tick_ms in (102_500, 103_500, 104_500):
            self.notes += [(tick_ms, k, d) for k, d in self.care.tick(tick_ms)]
        self.assertEqual((self.times("care.check"), self.times("care.alert")), ([102_500], [103_500]))
        self.assertNotIn("unasked", self.detail("care.alert"))
        self.assertEqual(self.detail("care.check")["lineage"], self.detail("care.alert")["lineage"])

    def test_put_back_then_its_waits_come_down_and_it_is_told_no_later_than_with_no_place(self):
        """Last seen at 119.9 s as the radar went blind, a track found on the floor there at 130 s with no fall seen:
        put back, it is asked about at 159.9 s rather than 170 s. A drop read at 175 s brings its waits down to 20 s and
        60 s: told at 190 s, 60 s from when it was found, as with no place (held to 40 s after its question, 199.9 s, it
        was later than before B-017); not by the place's clock alone, 20 s after the question."""
        t_ms = self.frames(110_000, 120_000, [standing()], "stand")
        self.blind(t_ms)
        t_ms = self.frames(130_000, 175_000, [standing(track=0, x=.3, y=2.2)], "floor")
        self.frames(t_ms, 300_000, [standing(track=0, x=.3, y=2.2)], "floor", dropped=True)
        self.assertEqual((self.times("care.check"), self.times("care.alert")), ([159_900], [190_000]))
        self.assertNotIn("unasked", self.detail("care.alert"))

    def found_and_fell(self, found_ms):
        """Last seen at 100 s as the radar went blind; a track found 0.28 m off at found_ms, its height not yet known;
        first read on the floor at 145 s, with a fast drop in that frame; waits of 20 s and 30 s after a fall."""
        self.care = CareWatch(900, 1800, 20, 30)
        t_ms = self.frames(90_000, 100_100, [standing()], "stand")
        self.blind(t_ms)
        t_ms = self.frames(found_ms, 145_000, [standing(track=0, x=.3, y=2.2)], None)
        self.frames(t_ms, 400_000, [standing(track=0, x=.3, y=2.2)], "floor", dropped=True)

    def test_its_own_clock_past_both_waits_asks_and_tells_in_one_pass_as_before_b017(self):
        """Review of P3BH, its example: the track found at 110 s, so on its own clock, as before B-017, still 35 s at
        145 s, past both waits once the drop brings them down. Asked then, and staff told in that same pass, the alert
        saying nobody was asked first, as before B-017: held the 10 s between, staff were told later than that. This is
        the rule (CareWatch._escalate), and before B-017 the same frame asked and told: it holds the line, it does not
        show a fault."""
        self.found_and_fell(110_000)
        self.assertEqual([k for t, k, _ in self.notes if t == 145_000 and k in ("care.check", "care.alert")],
                         ["care.check", "care.alert"])
        self.assertEqual((self.times("care.check"), self.times("care.alert")), ([145_000], [145_000]))
        self.assertTrue(self.detail("care.alert")["unasked"])
        self.assertEqual(self.detail("care.check")["lineage"], self.detail("care.alert")["lineage"])

    def test_otherwise_its_first_pass_only_asks(self):
        """The same with the track found at 130 s: on its own clock 15 s at 145 s, short of the alert's 30 s. Put back
        to 100 s both waits have passed, but that pass only asks; staff are told 10 s after, at 155 s, sooner than at
        160 s from 130 s as before B-017, and the alert does not say nobody was asked."""
        self.found_and_fell(130_000)
        self.assertEqual([k for t, k, _ in self.notes if t == 145_000], ["care.check"])
        self.assertEqual((self.times("care.check"), self.times("care.alert")), ([145_000], [155_000]))
        self.assertNotIn("unasked", self.detail("care.alert"))


def sofa_or_bed(kind):
    return {"sofa": sofa, "bed": bed}[kind]


class LyingInADrawnArea(Care):
    """Someone read low in a drawn bed or sofa area is lying there, and only the bed and sofa rules apply, with those
    rules off none (the user, 11/21 and 11/24), however short a while their track has been in it (review of P3BH).
    Someone read on the floor outside, whose track then drifts in, is the floor rules' as ever (B-006)."""

    def test_read_on_the_floor_in_the_area_from_its_first_frame_is_lying_there(self):
        """A new number read on the floor from its first frame in a drawn sofa or bed area, with a fast drop the posture
        rules still say 20 s before, or in that frame: read so in the 300 ms before lying there is the area's, it was a
        floor concern, kept to the floor rules once that time was up, asked about at 40 s and told of at 80 s (review of
        P3BH). Nothing of the floor's now: rarer than before B-017, in the drawn areas only, as the user chose. Beside
        the area, read on the floor with the drop and crawling in, it is asked about and told of as ever."""
        for kind in ("sofa", "bed"):
            for at in (0, 20_000):
                with self.subTest(kind, drop_at_s=at / 1000):
                    self.setUp()
                    self.frames(20_000, 200_000, [standing(track=7, x=.3, y=2.2)], "floor", dropped=True,
                                area=sofa_or_bed(kind), at=at)
                    self.assertEqual((self.times("care.check"), self.times("care.alert")), ([], []))
            with self.subTest(kind, beside_it_then_in="crawling"):
                self.setUp()
                def crawl(t_ms):   # at (0.1, 2.2), outside the area, until 22 s, then 0.1 m/s into it, in from 23 s
                    return [standing(track=7, x=min(.1 + max(t_ms - 22_000, 0) / 10_000, .5), y=2.2)]
                self.frames(20_000, 200_000, crawl, "floor", dropped=True, area=sofa_or_bed(kind), at=20_000)
                self.assertEqual((self.times("care.check", 7), self.times("care.alert", 7)), ([40_000], [80_000]))
                self.assertEqual(self.times("care.cleared"), [])


    def test_low_in_the_area_then_on_the_floor_beside_it_goes_on_from_the_area(self):
        """Review of P3BI: read low just inside a drawn sofa's line from 0 s, a drop seen, and on the floor just outside
        it from 2 s. Before B-017, asked about at 20 s and told of at 60 s; made afresh at every frame in the area from
        300 ms on, 2 s later than that. The watch is kept while they lie there, its clock and its drop with it, and
        nothing is said in the area: 20 s and 60 s. With no drop, 40 s and 120 s; over the line within 200 ms, as ever.
        In the area 8 s with no fall seen, it is made afresh, as it was before; 30 s with a drop, the time there counts,
        and it is asked about as they are read beside it, at 30 s, and told of at 60 s, as before B-017 (which asked at
        20 s, in the area)."""
        def crossing(out_ms):   # at (0.25, 2.2), in the sofa by 5 cm, until out_ms, then (0.15, 2.2), 5 cm outside
            return lambda t_ms: [standing(track=7, x=.25 if t_ms < out_ms else .15, y=2.2)]
        for what, out_ms, drop, asked, told in (("low 2 s in it, a drop", 2_000, True, 20_000, 60_000),
                                                ("low 2 s in it, no drop", 2_000, False, 40_000, 120_000),
                                                ("over the line in 200 ms", 200, True, 20_000, 60_000),
                                                ("low 8 s in it, no drop", 8_000, False, 47_900, 127_900),
                                                ("low 30 s in it, a drop", 30_000, True, 30_000, 60_000)):
            with self.subTest(what):
                self.setUp()
                self.frames(0, 200_000, crossing(out_ms), "floor", dropped=drop, area=sofa, at=0 if drop else None)
                self.assertEqual((self.times("care.check", 7), self.times("care.alert", 7)), ([asked], [told]))


    def test_low_across_the_line_twice_keeps_the_clock(self):
        """Review of P3BJ: low all along, no drop, 0 to 2 s just inside a drawn sofa's line, 2 to 5.5 s just outside,
        5.5 to 11 s inside again, outside from 11 s on. Before B-017 asked about at 40 s and told of at 120 s, both
        after the last time out. Counted from the first reading outside, the second spell in the area made it afresh,
        and it was asked about at 50.9 s and told of at 130.9 s. From 0 s, as before, with nothing said before the last
        time out."""
        def across(t_ms):
            inside = t_ms < 2_000 or 5_500 <= t_ms < 11_000
            return [standing(track=7, x=.25 if inside else .15, y=2.2)]
        self.frames(0, 200_000, across, "floor", area=sofa)
        self.assertEqual((self.times("care.check", 7), self.times("care.alert", 7)), ([40_000], [120_000]))
        self.assertEqual([t for t, k, _ in self.notes if t < 11_000 and k in ("care.check", "care.alert")], [])

    def test_lying_there_across_new_numbers_keeps_its_clock_for_the_floor_beside_it(self):
        """Review of P3BJ: low just inside a drawn sofa's line from 0 s with a drop, the radar's numbers starting again
        at 10 s, and from 12 s the only track low, just outside, with no drop of its own. Before B-017 the floor watch
        kept over the new numbers was taken over by it: asked about at 20 s and told of at 60 s. Kept as a place from
        when they were last seen, it was asked about at 49.9 s and told of at 129.9 s. Where they lay keeps its clock
        and its drop: 20 s and 60 s. So with a gap first, and with only a gap, their number back."""
        for how in ("new numbers", "a gap and new numbers", "a gap"):
            with self.subTest(how):
                self.setUp()
                t_ms = self.frames(0, 10_000, [standing(track=7, x=.25, y=2.2)], "floor", dropped=True, area=sofa, at=0)
                if how == "new numbers":
                    self.notes += [(t_ms, k, d) for k, d in self.care.renumbered()]
                else:
                    self.blind(t_ms, renumber=how != "a gap")
                number = 7 if how == "a gap" else 0
                self.frames(12_000, 200_000, [standing(track=number, x=.15, y=2.2)], "floor", area=sofa)
                self.assertEqual((self.times("care.check"), self.times("care.alert")), ([20_000], [60_000]))

    def test_lost_while_lying_there_long_before_new_numbers_keeps_its_clock(self):
        """Low just inside the line from 0 s with a drop, the track lost at 10 s with frames going on, the radar's
        numbers starting again at 80 s, and from 82 s a track low just outside, no drop of its own. Kept as a place from
        when they were last seen, it was gone a minute after, and the one found beside the area was asked about from 82
        s, at 122 s. Kept as lying there until the new numbers, the place has its clock and its drop: both waits passed,
        asked and told at 82 s, saying nobody was asked first. (Before B-017 the floor watch had asked and told at 20 s
        and 60 s, lost in the area: in a drawn area, as the user chose not to.)"""
        t_ms = self.frames(0, 10_000, [standing(track=7, x=.25, y=2.2)], "floor", dropped=True, area=sofa, at=0)
        t_ms = self.frames(t_ms, 80_000, [], None, area=sofa)
        self.notes += [(t_ms, k, d) for k, d in self.care.renumbered()]
        self.frames(82_000, 200_000, [standing(track=0, x=.15, y=2.2)], "floor", area=sofa)
        self.assertEqual((self.times("care.check"), self.times("care.alert")), ([82_000], [82_000]))
        self.assertTrue(self.detail("care.alert")["unasked"])

    def test_someone_else_taking_over_where_they_lay_leaves_the_clock_there(self):
        """Review of P3BJ: low just inside the line from 0 s with a drop, the track lost at 10 s with frames going on;
        at 12 s someone stands 0.4 m off, in the area, and takes the lost watch over; from 15 s a track low just outside
        it, no drop of its own. Before B-017 the floor watch was kept apart from the one standing, asked about at 20 s
        and told of at 60 s. Made afresh by their standing, the one found on the floor beside the area was asked about
        at 55 s. Where they lay stays a place, with its clock and its drop: asked about at 20 s, told of at 60 s."""
        t_ms = self.frames(0, 10_000, [standing(track=7, x=.25, y=2.2)], "floor", dropped=True, area=sofa, at=0)
        t_ms = self.frames(t_ms, 12_000, [], None, area=sofa)
        t_ms = self.frames(t_ms, 15_000, [standing(track=5, x=.6, y=2.4)], {5: "stand"}, area=sofa)
        self.frames(t_ms, 200_000, [standing(track=5, x=.6, y=2.4), standing(track=9, x=.15, y=2.2)],
                    {5: "stand", 9: "floor"}, area=sofa)
        self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([20_000], [60_000]))

    def test_someone_standing_there_and_the_floor_beside_in_one_frame_keep_the_clock(self):
        """Review of P3BK: as above, but the one standing in the area and the track low just outside both come at
        12 s, in one frame, either way round. Standing first, the place it left was written in that frame and the
        track begun in it did not count from it: asked about at 52 s. Either way: asked about at 20 s, told at 60 s."""
        for first in ("standing", "low"):
            with self.subTest(first=first):
                self.setUp()
                t_ms = self.frames(0, 10_000, [standing(track=7, x=.25, y=2.2)], "floor", dropped=True, area=sofa, at=0)
                t_ms = self.frames(t_ms, 12_000, [], None, area=sofa)
                both = [standing(track=5, x=.6, y=2.4), standing(track=9, x=.15, y=2.2)]
                self.frames(t_ms, 200_000, both if first == "standing" else both[::-1], {5: "stand", 9: "floor"}, area=sofa)
                self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([20_000], [60_000]))

    def test_lying_there_only_after_coming_in_lends_its_clock_and_a_look_elsewhere_takes_it_back(self):
        """Review of P3BL: in the sofa area from 0 s, first read low there at 1 s with a drop, lost at 10 s; at 12 s,
        in one frame, someone standing in the area takes it over and a track is low just outside; at 25 s staff look at
        another concern, a bed's. Before B-017 the area had them from the start, no floor watch was kept, and the track
        beside it was its own from 12 s: asked about at 52 s, told of at 132 s. Its clock is only lent: asked about
        sooner, and back to its own when the look may have been at someone else, so told of at 132 s, not held."""
        t_ms = self.frames(0, 1_000, [standing(track=7, x=.25, y=2.2)], "stand", area=sofa)
        t_ms = self.frames(t_ms, 10_000, [standing(track=7, x=.25, y=2.2)], "floor", dropped=True, area=sofa, at=1_000)
        t_ms = self.frames(t_ms, 12_000, [], None, area=sofa)
        both = [standing(track=5, x=.6, y=2.4), standing(track=9, x=.15, y=2.2)]
        t_ms = self.frames(t_ms, 25_000, both, {5: "stand", 9: "floor"}, area=sofa)
        self.assertTrue(self.times("care.check", 9), "asked about sooner, on the lent clock")
        self.notes += [(25_000, k, d) for k, d in self.look_elsewhere(25_000)]
        self.frames(25_000, 200_000, both, {5: "stand", 9: "floor"}, area=sofa)
        self.assertEqual(self.times("care.check", 9)[-1:], [52_000])
        self.assertEqual(self.times("care.alert", 9), [132_000])

    def test_first_low_in_the_area_in_the_frame_they_stopped_short_keeps_the_stop(self):
        """Review of P3BM: walking at 1.5 m/s outside the sofa at 0 s, read on the floor just inside it from 0.1 s,
        still, with no drop from the posture rules; from 10 s on the floor just outside. Before B-017 the stop at 0.1 s
        made it a floor concern within AREA_ENTER_MS, kept on a fall's waits from then: asked about at 20 s, told of at
        60 s, both outside. The frame tested the stop only after the area had them lying there, and it was lost: 49.9 s
        and 129.9 s. Nothing of the floor's is said while they are inside."""
        t_ms = self.frames(0, 100, [standing(x=.15, y=2.2, vx=1.5)], "stand", area=sofa)
        t_ms = self.frames(t_ms, 10_000, [standing(x=.25, y=2.2)], "floor", area=sofa)
        self.assertEqual((self.times("care.check"), self.times("care.alert")), ([], []), "nothing said inside")
        self.frames(t_ms, 200_000, [standing(x=.15, y=2.2)], "floor", area=sofa)
        self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([20_000], [60_000]))

    def test_lying_there_and_out_with_a_step_past_the_wander_keeps_the_clock(self):
        """Review of P3BN: walking in at 1.5 m/s at 0 s, read on the floor just inside the sofa's near edge from 0.1 s,
        stopped short there; low at 0.55 and 0.61 m across at 9.9 and 10 s; from 10.1 s low just outside, 0.46 m on,
        about 1.17 m/s. Before B-017 a floor watch took that step with its clock and its stop: asked about at 20 s, told
        of at 60 s. Taken as moving (past STILL_M), it was made afresh: 50.1 s and 130.1 s. A jump past JUMP_M_S is
        still someone else, as ever."""
        for jump, expected in ((False, ([20_000], [60_000])), (True, None)):
            with self.subTest(jump=jump):
                self.setUp()
                t_ms = self.frames(0, 100, [standing(x=.5, y=1.75, vx=1.5)], "stand", area=sofa)
                t_ms = self.frames(t_ms, 9_900, [standing(x=.5, y=1.85)], "floor", area=sofa)
                t_ms = self.frames(t_ms, 10_000, [standing(x=.55, y=1.85)], "floor", area=sofa)
                t_ms = self.frames(t_ms, 10_100, [standing(x=.61, y=1.85)], "floor", area=sofa)
                if jump:   # the number given to someone 2 m off
                    self.frames(t_ms, 200_000, [standing(x=2.6, y=1.85)], "floor", area=sofa)
                    self.assertNotEqual(self.times("care.check")[:1], [20_000])
                else:
                    self.frames(t_ms, 200_000, [standing(x=.15, y=1.85)], "floor", area=sofa)
                    self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), expected)

    def test_lying_there_read_sitting_a_moment_as_they_slide_out_keeps_the_clock(self):
        """Low with a drop just inside the sofa from 0 s (a floor watch before B-017); at 10 s one frame read sitting,
        inside or just outside, then on the floor just outside. Before B-017 that floor watch ended only when read up for
        RISE_MS: asked about at 20 s, told of at 60 s. One frame up made the watch afresh, its clock lost."""
        for where in ("inside", "outside"):
            with self.subTest(where=where):
                self.setUp()
                t_ms = self.frames(0, 10_000, [standing(x=.25, y=2.2)], "floor", dropped=True, area=sofa, at=0)
                spot = standing(x=.25, y=2.2) if where == "inside" else standing(x=.15, y=2.2)
                t_ms = self.frames(t_ms, 10_100, [spot], "sit", area=sofa)
                self.frames(t_ms, 200_000, [standing(x=.15, y=2.2)], "floor", area=sofa)
                self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([20_000], [60_000]))

    def test_lying_there_and_getting_up_there_ends_it_as_before(self):
        """Low with a drop just inside the sofa from 0 s, then sitting up there from 10 s for 3 s (past RISE_MS), then on
        the floor just outside from 13 s: up there for good, so the floor outside is a new concern from the last frame
        in the area (12.9 s), as it was before B-017 (that floor watch ended when they rose): asked about at 52.9 s,
        told of at 132.9 s."""
        t_ms = self.frames(0, 10_000, [standing(x=.25, y=2.2)], "floor", dropped=True, area=sofa, at=0)
        t_ms = self.frames(t_ms, 13_000, [standing(x=.25, y=2.2)], "sit", area=sofa)
        self.frames(t_ms, 200_000, [standing(x=.15, y=2.2)], "floor", area=sofa)
        self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([52_900], [132_900]))

    def test_lying_there_and_the_number_jumping_off_leaves_the_place(self):
        """Low with a drop just inside the sofa from 0 s (a floor watch before B-017); at 10 s their number jumps to
        someone low 2.35 m off; from 12 s a new track low just outside where they lay. Before B-017 that floor watch
        was kept apart where they went down and the new track took it: asked about at 20 s, told of at 60 s. Made
        afresh as moving, nothing was left there and the new track began on its own clock."""
        t_ms = self.frames(0, 10_000, [standing(track=7, x=.25, y=1.85)], "floor", dropped=True, area=sofa, at=0)
        t_ms = self.frames(t_ms, 12_000, [standing(track=7, x=2.6, y=1.85)], "floor", area=sofa)
        both = [standing(track=7, x=2.6, y=1.85), standing(track=9, x=.15, y=1.85)]
        self.frames(t_ms, 200_000, both, "floor", area=sofa)
        self.assertEqual((self.times("care.check", 9)[:1], self.times("care.alert", 9)[:1]), ([20_000], [60_000]))

    def test_lying_down_slowly_at_the_edge_and_out_within_the_grace_keeps_the_clock(self):
        """Read low just inside the sofa's near edge from its first frame there, slowly (no drop, no stop); at 3 s out on
        the floor, either with a step of 0.46 m (under JUMP_M_S) or after one frame read sitting. Before B-017 that was a
        floor watch, kept SOFA_GRACE_MS in the area and out on the floor as one: asked about at 40 s, told of at 120 s,
        on a slow fall's waits from 0 s. Made afresh by the step or the frame, it began again at 3 s."""
        for how in ("a step", "a frame sitting"):
            with self.subTest(how=how):
                self.setUp()
                t_ms = self.frames(0, 2_900, [standing(x=.5, y=1.85)], "floor", area=sofa)
                t_ms = self.frames(t_ms, 3_000, [standing(x=.61, y=1.85)], "floor", area=sofa)
                if how == "a frame sitting":
                    t_ms = self.frames(t_ms, 3_100, [standing(x=.61, y=1.85)], "sit", area=sofa)
                    out = standing(x=.61, y=1.75)
                else:
                    out = standing(x=.15, y=1.85)
                self.frames(t_ms, 200_000, [out], "floor", area=sofa)
                self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([40_000], [120_000]))

    def test_lying_there_and_the_number_away_for_two_frames_keeps_the_clock(self):
        """Review of P3BO: low with a drop just inside the sofa from 0 s; at 10 and 10.1 s the same number reads low 2.35 m
        off; from 10.2 s low just outside where they lay. Before B-017 the floor watch waited the jump out (HOLD_MS) and
        went on: asked about at 20 s, told of at 60 s. Made afresh at 10 s, it was 50 s and 130 s."""
        t_ms = self.frames(0, 10_000, [standing(track=7, x=.25, y=1.85)], "floor", dropped=True, area=sofa, at=0)
        t_ms = self.frames(t_ms, 10_200, [standing(track=7, x=2.6, y=1.85)], "floor", area=sofa)
        self.frames(t_ms, 200_000, [standing(track=7, x=.15, y=1.85)], "floor", area=sofa)
        self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([20_000], [60_000]))

    def test_lying_there_lost_and_seen_again_out_with_no_height_is_not_yet_shown_down(self):
        """Review of P3BR: low with a drop just inside the sofa from 0 s; the track not in the frames 10 to 11.9 s; at
        12 s back just outside, 0.41 m off, with no posture; standing there from 12.1 s (someone else, maybe); from 14 s a
        track low just outside where they lay. Before B-017 the floor watch, lost, had to show them down again: the
        standing kept it apart where they were, and the track low there took it, 20 s and 60 s. Taken as shown, the
        standing ended it, and the track low there began on its own clock: 54 s and 134 s."""
        t_ms = self.frames(0, 10_000, [standing(track=7, x=.25, y=1.85)], "floor", dropped=True, area=sofa, at=0)
        t_ms = self.frames(t_ms, 12_000, [], None, area=sofa)
        t_ms = self.frames(t_ms, 12_100, [standing(track=7, x=.15, y=2.25)], None, area=sofa)
        t_ms = self.frames(t_ms, 14_000, [standing(track=7, x=.15, y=2.25)], "stand", area=sofa)
        both = [standing(track=7, x=.15, y=2.25), standing(track=9, x=.15, y=1.85)]
        self.frames(t_ms, 200_000, both, {7: "stand", 9: "floor"}, area=sofa)
        self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([20_000], [60_000]))

    def test_lying_there_and_out_still_held_by_the_area_with_no_height_is_on_the_floor(self):
        """Low with a drop just inside the sofa from 0 s; from 10 s just outside, where the sofa still holds the
        track (resting: ZoneEngine.holding keeps it 0.15 m past the line), with no posture read. Before B-017 the
        floor watch went on with its clock: 20 s and 60 s. Kept lying there, resting started their clock again at
        every frame, and they were never asked about."""
        t_ms = self.frames(0, 10_000, [standing(track=7, x=.25, y=1.85)], "floor", dropped=True, area=sofa, at=0,
                           resting=True)
        self.frames(t_ms, 200_000, [standing(track=7, x=.15, y=1.85)], None, area=sofa, resting=True)
        self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([20_000], [60_000]))

    def test_a_wave_while_up_then_lying_there_and_out_with_no_height_is_on_the_floor(self):
        """Standing just outside the sofa 0 to 3 s and a wave at 3 s, fine while up; from 3 s low with a drop just
        inside it; from 10 s just outside with no posture read. Before B-017 the floor reading there ended what the
        wave said (B-021), and the floor watch went on with its clock. Kept lying there, the wave still said they
        were fine, and they were never asked about."""
        t_ms = self.frames(0, 3_000, [standing(track=7, x=.15, y=1.85)], "stand", area=sofa)
        self.notes += [(t_ms, k, d) for k, d in self.care.waved(7)]
        t_ms = self.frames(t_ms, 10_000, [standing(track=7, x=.25, y=1.85)], "floor", dropped=True, area=sofa,
                           at=3_000)
        self.frames(t_ms, 200_000, [standing(track=7, x=.15, y=1.85)], None, area=sofa)
        self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([22_900], [62_900]))

    def test_lying_there_a_wave_is_from_the_floor(self):
        """Low with a drop just inside the sofa from 0 s, a wave at 5 s, out just outside with no posture read from
        10 s. Before B-017 the wave came from a floor watch and was passed on, and the watch went on with its clock:
        20 s and 60 s. Taken as fine, the clock started again at every frame and they were never asked about."""
        t_ms = self.frames(0, 5_000, [standing(track=7, x=.25, y=1.85)], "floor", dropped=True, area=sofa, at=0)
        self.notes += [(t_ms, k, d) for k, d in self.care.waved(7)]
        t_ms = self.frames(t_ms, 10_000, [standing(track=7, x=.25, y=1.85)], "floor", area=sofa)
        self.frames(t_ms, 200_000, [standing(track=7, x=.15, y=1.85)], None, area=sofa)
        self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([20_000], [60_000]))

    def test_lying_there_and_out_with_no_height_read_is_on_the_floor(self):
        """Low with a drop just inside the sofa from 0 s; from 10 s just outside with no posture read (no height),
        and either so from then on or low again from 30 s. Before B-017 the floor watch went on with its clock: asked
        about at 20 s, told of at 60 s, either way. Waiting for a reading of the floor outside, it was never asked about
        at all, or from 30 s on."""
        for low_again in (None, 30_000):
            with self.subTest(low_again=low_again):
                self.setUp()
                t_ms = self.frames(0, 10_000, [standing(track=7, x=.25, y=1.85)], "floor", dropped=True, area=sofa, at=0)
                t_ms = self.frames(t_ms, low_again or 200_000, [standing(track=7, x=.15, y=1.85)], None, area=sofa)
                if low_again:
                    self.frames(t_ms, 200_000, [standing(track=7, x=.15, y=1.85)], "floor", area=sofa)
                self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([20_000], [60_000]))

    def test_out_sitting_a_moment_as_the_alert_falls_due_is_told_at_the_next_low_frame(self):
        """Review of P3BT: low with a drop just inside the sofa from 0 s; just outside from 59.8 s, read sitting for
        under RISE_MS; then low there again from 60.8 s, or, with two frames sitting, a frame gone from 60.0 s to
        80 s, and low there after. Before B-017 the floor watch went on while it waited getting up out, and staff
        were told at 60 s either way. Here the wait says nothing, and they are asked about and told of together at
        the first frame read low again: 60.8 s, or 80 s. The trade the user's areas make: made a floor watch while
        read up a moment outside, someone up from the sofa and walking off was told of at once (next test)."""
        for sat_until, back in ((60_800, None), (60_000, 80_000)):
            with self.subTest(back=back):
                self.setUp()
                t_ms = self.frames(0, 59_800, [standing(track=7, x=.25, y=1.85)], "floor", dropped=True, area=sofa, at=0)
                t_ms = self.frames(t_ms, sat_until, [standing(track=7, x=.15, y=1.85)], "sit", area=sofa)
                if back:
                    t_ms = self.frames(t_ms, back, [], None, area=sofa)
                self.frames(t_ms, 200_000, [standing(track=7, x=.15, y=1.85)], "floor", area=sofa)
                told = [60_800] if back is None else [80_000]
                self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), (told, told))

    def test_up_from_the_sofa_and_out_is_nobodys_alert(self):
        """Low with a drop in the sofa from 0 s, long past both waits; up there from 100 s, and just outside from
        100.4 s, standing, either from then on or 0.6 s before their track goes (11/21 00:29:31, S4). Up and out of
        the area, they are nobody's floor concern: made a floor watch while read up a moment outside (review of
        P3BT), they were asked about and told of at once, and with the track gone the alert never ended."""
        for gone in (None, 101_000):
            with self.subTest(gone=gone):
                self.setUp()
                t_ms = self.frames(0, 100_000, [standing(track=7, x=.5, y=2.3)], "floor", dropped=True, area=sofa, at=0)
                t_ms = self.frames(t_ms, 100_400, [standing(track=7, x=.5, y=2.3)], "stand", area=sofa)
                t_ms = self.frames(t_ms, gone or 200_000, [standing(track=7, x=.15, y=2.3)], "stand", area=sofa)
                if gone:
                    self.frames(t_ms, 200_000, [], None, area=sofa)
                self.assertEqual((self.times("care.check"), self.times("care.alert")), ([], []))

    def test_up_a_while_then_a_frame_gone_and_back_sitting_is_no_getting_up(self):
        """Review of P3BS: low with a drop just inside the sofa from 0 s; read sitting there 8.5 to 10 s (1.4 s, under
        RISE_MS); at 10.0 s a frame without the track; at 10.1 s back where they lay, low; at 10.2 s just outside,
        read sitting a frame; then low there. Before B-017 the floor watch let go of the time read up as it was lost,
        and the frame sitting began it again: 20 s and 60 s. Kept, the frame made them up: 50.2 s and 130.2 s."""
        t_ms = self.frames(0, 8_500, [standing(track=7, x=.25, y=1.85)], "floor", dropped=True, area=sofa, at=0)
        t_ms = self.frames(t_ms, 10_000, [standing(track=7, x=.25, y=1.85)], "sit", area=sofa)
        t_ms = self.frames(t_ms, 10_100, [], None, area=sofa)
        t_ms = self.frames(t_ms, 10_200, [standing(track=7, x=.25, y=1.85)], "floor", area=sofa)
        t_ms = self.frames(t_ms, 10_300, [standing(track=7, x=.15, y=1.85)], "sit", area=sofa)
        self.frames(t_ms, 200_000, [standing(track=7, x=.15, y=1.85)], "floor", area=sofa)
        self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([20_000], [60_000]))

    def test_up_a_while_then_the_number_away_and_back_sitting_is_no_getting_up(self):
        """Review of P3BQ: low with a drop just inside the sofa from 0 s; read sitting there 8.6 to 10 s (1.4 s, under
        RISE_MS); 10.0 and 10.1 s the same number low 2.35 m off; at 10.2 s back just outside, read sitting a frame; then
        low there. Before B-017 the floor watch let go of the time read up while the number was away, and the frame
        sitting began it again: 20 s and 60 s. Kept, the frame made them up: 50.2 s and 130.2 s."""
        t_ms = self.frames(0, 8_600, [standing(track=7, x=.25, y=1.85)], "floor", dropped=True, area=sofa, at=0)
        t_ms = self.frames(t_ms, 10_000, [standing(track=7, x=.25, y=1.85)], "sit", area=sofa)
        t_ms = self.frames(t_ms, 10_200, [standing(track=7, x=2.6, y=1.85)], "floor", area=sofa)
        t_ms = self.frames(t_ms, 10_300, [standing(track=7, x=.15, y=1.85)], "sit", area=sofa)
        self.frames(t_ms, 200_000, [standing(track=7, x=.15, y=1.85)], "floor", area=sofa)
        self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([20_000], [60_000]))

    def test_lying_there_the_number_away_and_back_read_sitting_a_frame_keeps_the_clock(self):
        """Review of P3BP: low with a drop just inside the sofa from 0 s; 10.0 to 10.2 s the same number low 2.35 m off;
        at 10.3 s back near where they lay, just outside, read sitting for a frame; then low there. Before B-017 the
        floor watch waited the jump out and a frame up was no getting up (RISE_MS): 20 s and 60 s. The speed against the
        far point took them for moving, and the frame sitting made it afresh: 50.3 s and 130.3 s."""
        t_ms = self.frames(0, 10_000, [standing(track=7, x=.25, y=1.85)], "floor", dropped=True, area=sofa, at=0)
        t_ms = self.frames(t_ms, 10_300, [standing(track=7, x=2.6, y=1.85)], "floor", area=sofa)
        t_ms = self.frames(t_ms, 10_400, [standing(track=7, x=.15, y=1.85)], "sit", area=sofa)
        self.frames(t_ms, 200_000, [standing(track=7, x=.15, y=1.85)], "floor", area=sofa)
        self.assertEqual((self.times("care.check")[:1], self.times("care.alert")[:1]), ([20_000], [60_000]))

    def test_lying_there_and_the_number_walking_off_with_no_height_leaves_the_place(self):
        """Review of P3BP: low with a drop just inside the sofa from 0 s; from 10 s their number walks off at 1 m/s with no
        height read, to 2 m away; from 12 s a new track low just outside where they lay. Before B-017 the floor watch,
        more than SAME_PLACE_M off for HOLD_MS, was kept apart where they went down and the new track took it: asked
        about at 20 s, told of at 60 s. Kept with the number, nothing was left there: 52 s and 132 s. Read standing as it
        walks off, it was right already, after RISE_MS."""
        for posture in (None, "stand"):
            with self.subTest(posture=posture):
                self.setUp()
                t_ms = self.frames(0, 10_000, [standing(track=7, x=.25, y=1.85)], "floor", dropped=True, area=sofa, at=0)

                def walk(t_ms):   # 1 m/s off along x, from 10 s, to 2.25 m, then still
                    return [standing(track=7, x=min(.25 + (t_ms - 10_000) / 1000, 2.25), y=1.85)]
                t_ms = self.frames(t_ms, 12_000, walk, {7: posture}, area=sofa)
                both = [standing(track=7, x=2.25, y=1.85), standing(track=9, x=.15, y=1.85)]
                self.frames(t_ms, 200_000, both, {7: posture, 9: "floor"}, area=sofa)
                self.assertEqual((self.times("care.check", 9)[:1], self.times("care.alert", 9)[:1]), ([20_000], [60_000]))

    def test_a_drop_first_said_at_the_end_of_the_entering_time_only_lends_its_clock(self):
        """Review of P3BM: low in the sofa area from 0 s with no stop, the posture rules first saying their points fell
        fast at exactly 300 ms (AREA_ENTER_MS), lost at 10 s; at 12 s, in one frame, someone standing there takes it over
        and a track is low just outside; at 25 s staff look at another concern. Before B-017 the frame at 300 ms judged
        the watch on the drop it had before that frame's, none, so the area had them and the track beside it was its own
        from 12 s: 52 s and 132 s. Taken for a floor watch kept from 0 s, the look held it and 132 s was never told."""
        t_ms = self.frames(0, 300, [standing(track=7, x=.25, y=2.2)], "floor", area=sofa)
        t_ms = self.frames(t_ms, 10_000, [standing(track=7, x=.25, y=2.2)], "floor", dropped=True, area=sofa, at=300)
        t_ms = self.frames(t_ms, 12_000, [], None, area=sofa)
        both = [standing(track=5, x=.6, y=2.4), standing(track=9, x=.15, y=2.2)]
        t_ms = self.frames(t_ms, 25_000, both, {5: "stand", 9: "floor"}, area=sofa)
        self.notes += [(25_000, k, d) for k, d in self.look_elsewhere(25_000)]
        self.frames(25_000, 200_000, both, {5: "stand", 9: "floor"}, area=sofa)
        self.assertEqual(self.times("care.check", 9)[-1:], [52_000])
        self.assertEqual(self.times("care.alert", 9), [132_000])


class LyingInADrawnAreaInTheHub(unittest.TestCase):
    """Through GatewayState and its bed and sofa rules (rest.py), by day, with a sofa drawn: the posture rules read a
    new number on the floor from its first frame, as when they hand it a hidden track's reading (review of P3BH; on
    11/21 at 23:57 a track the people filter had hidden 2.4 s)."""
    SOFA = {"id": "sofa", "name": "Sofa", "kind": "sofa", "x0": -1.0, "y0": 2.3, "x1": 1.0, "y1": 3.3}
    NOON = int(datetime(2026, 11, 22, 12, 0).timestamp() * 1000)

    def run_room(self, drop_s, places):
        """places: (until_s, y) of track 7 at x 0.1 m, low, from noon, its points having fallen fast at noon + drop_s.
        Returns the care notes as (t_s from noon, kind, detail)."""
        self.room = Room([self.SOFA], merged(DEFAULTS, {}), start_ms=self.NOON)
        rules = self.room.state.postures
        of, dropped, dropped_at = rules.of, rules.dropped, rules.dropped_at
        rules.of = lambda track: FLOOR if track == 7 else of(track)
        rules.dropped = lambda track: track == 7 or dropped(track)
        rules.dropped_at = lambda track: self.NOON + drop_s * 1000 if track == 7 else dropped_at(track)
        t_ms = self.NOON
        for until_s, y in places:
            t_ms = self.room.run(self.NOON + until_s * 1000, [{"id": 7, "x_mm": 100, "y_mm": int(y * 1000), "z_mm": -1040}], t_ms)
        return [((t - self.NOON) / 1000, kind, detail) for t, kind, detail in self.room.notes if kind.startswith("care.")]

    @staticmethod
    def floor(notes):
        return [(t_s, kind) for t_s, kind, detail in notes if kind in ("care.check", "care.alert") and not detail.get("rule")]

    def test_read_on_the_floor_from_its_first_frame_in_a_sofa_area_is_the_sofa_s(self):
        """Its drop 30 s before it came, or as it came: the floor rules asked at 20 s and told staff at 60 s (review of
        P3BH). Now only the sofa's: a sudden drop by day is asked about once they have not moved for 20 s; an old one is
        nothing to it. On the floor beside the sofa and crawling in, the floor rules go on, as they always did."""
        with self.subTest("an old drop"):
            notes = self.run_room(-30, [(150, 2.8)])
            self.assertEqual(self.floor(notes), [])
            self.assertIn("sofa", self.room.state.rest.stays)
        with self.subTest("a new drop"):
            notes = self.run_room(0, [(150, 2.8)])
            self.assertEqual(self.floor(notes), [])
            self.assertEqual([(d.get("rule"), d.get("place")) for _, kind, d in notes if kind == "care.check"],
                             [("sudden", "sofa")])
        with self.subTest("beside it, crawling in"):
            notes = self.run_room(0, [(2, 2.0)] + [(2 + i, 2.0 + .1 * i) for i in range(1, 9)] + [(150, 2.8)])
            self.assertEqual(self.floor(notes), [(20.0, "care.check"), (60.0, "care.alert")])
        with self.subTest("low in it, then on the floor beside it"):
            # 10 cm inside its line with the drop for 2 s, then 10 cm outside: from 0 s, as before B-017 (P3BI)
            notes = self.run_room(0, [(2, 2.4), (150, 2.2)])
            self.assertEqual(self.floor(notes), [(20.0, "care.check"), (60.0, "care.alert")])


if __name__ == "__main__":
    unittest.main()
