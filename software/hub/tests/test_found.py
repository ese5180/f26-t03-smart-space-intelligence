"""Plain cases of what the properties in test_properties.py found. These run without hypothesis."""
import asyncio
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.care import CareWatch
from s2i_hub.health import LinkHealth
from s2i_hub.hub import Config, Hub
from s2i_hub.insights import Insights
from s2i_hub.people import People
from s2i_hub.postures import Postures
from s2i_hub.rooms import DEFAULT_RADAR, Rooms, in_room
from s2i_hub.routines import Routines
from s2i_hub.services import RoomServices
from s2i_hub.settings import DEFAULTS, Settings, merged
from s2i_hub.sources.replay import ReplaySource
from s2i_hub.state import GatewayState
from s2i_hub.store import Timeline

NOON = int(datetime(2026, 11, 2, 12, 0).timestamp() * 1000)
MINUTE = 60_000
BATH = {"id": "bath", "name": "Bathroom", "kind": "bathroom", "x0": -1, "y0": 0, "x1": 1, "y1": 3}
SOFA = {"id": "sofa", "name": "Sofa", "kind": "sofa", "x0": -1, "y0": 0, "x1": 1, "y1": 3}
BED = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -1, "y0": 0, "x1": 1, "y1": 3}


def kinds(notes):
    return [kind for kind, _ in notes]


def frame(seq, *targets, boot=1):
    return {"kind": p.TARGETS, "gateway_boot_id": boot, "gateway_seq": seq, "gateway_uptime_ms": 1000, "source": "live_radar", "seq": seq,
            "frame": seq, "targets": list(targets)}


def person(track=1, x_mm=0, y_mm=2000, **fields):
    return {"id": track, "x_mm": x_mm, "y_mm": y_mm, **fields}


class State(unittest.TestCase):
    def state(self, zones=(), **change):
        state = GatewayState("gw", "gateway", zones=zones, settings=merged(DEFAULTS, change))
        state.connection(True, NOON)
        return state

    def test_the_routines_hear_when_the_gateway_goes(self):
        """A short gap keeps who is in the bathroom (fourth review, 11/21: a 3 s gap lost them, and nothing asked after
        them); a gap longer than a minute forgets them."""
        state = self.state([BATH], routines={"bathroom_on": True, "bathroom_s": 120})
        for i in range(10):
            state.packet(frame(i + 1, person()), NOON + i * 100)
        self.assertIsNotNone(state.routines.visit)
        state.connection(False, NOON + 1000, "No data for 4 s")
        self.assertIsNotNone(state.routines.visit)
        notes = [note for i in range(120) for note in state.tick(NOON + 1000 + i * 1000)]
        self.assertIsNone(state.routines.visit)
        self.assertNotIn("routine.raised", kinds(notes))

    def test_a_frame_after_a_long_silence_is_not_a_long_look(self):
        state = self.state([BATH])
        state.packet(frame(1), NOON)
        state.packet(frame(2), NOON + 15_000)
        self.assertEqual(state.zones.snapshot()[0]["state"], "unknown")

    def test_a_page_asking_between_ticks_is_not_told_a_zone_is_empty(self):
        state = self.state([BATH])
        for i in range(120):
            state.packet(frame(i + 1), NOON + i * 100)
        self.assertEqual(state.snapshot(NOON + 11_900)["zones"][0]["state"], "empty")
        self.assertEqual(state.snapshot(NOON + 15_000)["zones"][0]["state"], "unknown")

    def test_a_computer_waking_up_tells_nobody_that_someone_has_not_moved(self):
        state = self.state(care={"check_s": 5, "alert_s": 10})
        for i in range(30):
            state.packet(frame(i + 1, person()), NOON + i * 100)
        notes = state.packet(frame(40, person()), NOON + 3_600_000)
        self.assertEqual([kind for kind in kinds(notes) if kind in ("care.check", "care.alert")], [])

    def test_frames_stopping_right_after_a_new_layout_still_end_a_concern(self):
        state = self.state([BATH], care={"check_s": 1, "alert_s": 3})
        for i in range(20):
            state.packet(frame(i + 1, person()), NOON + i * 100)
        self.assertIsNotNone(state.snapshot(NOON + 2000)["care"])
        state.zones.set_zones([])
        state.tick(NOON + 6000)
        self.assertIsNone(state.snapshot(NOON + 6000)["care"])

    def test_a_drawn_bed_or_sofa_tells_the_floor_rule_who_is_lying_there(self):
        """11/21: lying on a sofa read 0.59 m, under the floor line, and only the sofa rules apply there; on 11/24 the user
        decided the same for beds. No area keeps the floor rule."""
        for zones, area in (([SOFA], "sofa"), ([BED], "bed"), ([], None)):
            state = self.state(zones)
            for i in range(10):
                state.packet(frame(i + 1, person()), NOON + i * 100)
            where = person()
            self.assertEqual(state._lying_area(where["x_mm"] / 1000, where["y_mm"] / 1000), area, zones)

    def test_a_restart_with_no_version_heard_yet_is_not_an_update(self):
        state = self.state()
        state.packet({"kind": p.GATEWAY_INFO, "gateway_boot_id": 1, "gateway_seq": 1, "gateway_uptime_ms": 1, "version": "0.2.1", "confirmed": True, "build_id": "00"}, NOON)
        notes = state.packet(frame(0, boot=2), NOON + 5000)
        self.assertIn("gateway.restart_done", kinds(notes))
        self.assertNotIn("gateway.updated", kinds(notes))


class Care(unittest.TestCase):
    def setUp(self):
        self.care = CareWatch(check_s=10, alert_s=30, abrupt_check_s=2, abrupt_alert_s=5)

    def still(self, seconds, start_ms, posture=None, x_mm=1000):
        notes = []
        for i in range(seconds * 10):
            notes += self.care.frame([person(x_mm=x_mm)], None, lambda track: False, start_ms + i * 100, posture=lambda track: posture)
        return notes

    def blink(self, t_ms):
        return self.care.frame([], None, lambda track: False, t_ms)

    def test_on_a_drawn_sofa_lying_is_not_asked_about_as_a_fall(self):
        """11/21, the user's choice ("沙发区一律不按地上算"): lying on a sofa read under the floor line and was asked about
        as a fall. In a sofa area the floor rule does not apply, however low it reads; the sofa rules (rest.py) do."""
        notes = []
        for i in range(400):
            notes += self.care.frame([person()], None, lambda track: True, NOON + i * 100, posture=lambda track: "floor",
                                     lying_area=lambda x, y: True)
        self.assertEqual(kinds(notes), [])

    def test_a_floor_concern_from_outside_the_sofa_is_not_ended_by_drifting_onto_it(self):
        """Review of 11/23 (B-006): down beside a sofa area, asked about and staff told, the track drifted 0.3 m into
        the area and the alert was cleared as "on_sofa". The user's sofa rule is for someone first read low on it."""
        self.still(12, NOON, "floor")
        self.assertIn(self.care.snapshot(NOON + 12_000)["stage"], ("check", "alert"))
        notes = []
        for i in range(100):
            notes += self.care.frame([person()], None, lambda track: True, NOON + 12_100 + i * 100, posture=lambda track: "floor",
                                     lying_area=lambda x, y: True)
        self.assertNotIn("care.cleared", kinds(notes))
        self.assertEqual(self.care.snapshot(NOON + 22_000)["stage"], "alert")

    def test_a_moment_low_at_the_sofas_edge_is_still_the_sofas(self):
        """Read low just outside for under SOFA_GRACE_MS, then in the area: the sofa rules, as on 11/21."""
        self.still(2, NOON, "floor")
        notes = []
        for i in range(600):
            notes += self.care.frame([person()], None, lambda track: True, NOON + 2000 + i * 100, posture=lambda track: "floor",
                                     lying_area=lambda x, y: True)
        self.assertEqual(kinds(notes), [])

    def test_off_the_sofa_the_floor_rule_still_applies(self):
        self.assertEqual(kinds(self.still(30, NOON, "floor")), ["care.check", "care.alert"])

    def test_a_track_that_blinks_is_not_lost_and_still_reaches_staff(self):
        self.still(5, NOON)
        self.blink(NOON + 5000)
        self.assertEqual(kinds(self.still(30, NOON + 5100)), ["care.check", "care.alert"])
        self.assertFalse(self.care.watches[1].lost)

    def test_a_track_back_in_view_keeps_its_concern_from_a_new_one_beside_it(self):
        self.still(12, NOON)
        self.blink(NOON + 12_000)
        self.care.frame([person(track=0, x_mm=1200), person()], None, lambda track: False, NOON + 12_100)
        self.assertEqual(self.care.snapshot(NOON + 12_100)["track"], 1)

    def test_a_concern_carried_to_a_new_track_is_told(self):
        """11/20: the voice and the strip kept the concern under the old track, and stayed in the alarm once it ended."""
        self.still(12, NOON, "floor")
        self.blink(NOON + 12_000)
        notes = self.care.frame([person(track=7)], None, lambda track: False, NOON + 12_100, posture=lambda track: "floor")
        self.assertEqual([(kind, d["track"], d.get("was")) for kind, d in notes], [("care.adopted", 7, 1)])

    def test_a_track_taken_over_with_no_concern_says_nothing(self):
        self.still(1, NOON)
        self.blink(NOON + 1000)
        self.blink(NOON + 30_000)
        self.assertEqual(self.care.frame([person(track=7)], None, lambda track: False, NOON + 30_100), [])

    def test_an_alert_outlasts_a_gap_in_frames(self):
        """Sixth review: a Wi-Fi blip ended the siren and the red light with someone still on the floor."""
        self.still(12, NOON, "floor")   # on the floor: asked at 4 s, staff told at 10 s
        self.assertEqual(self.care.snapshot(NOON + 12_000)["stage"], "alert")
        self.assertEqual(self.care.no_data(), [], "staff were told: nothing ends")
        self.assertEqual(self.care.snapshot(NOON + 13_000)["stage"], "alert")
        self.assertTrue(self.care.watches[1].lost)
        notes = self.care.frame([person(z_mm=-1500)], None, lambda track: False, NOON + 30_000, posture=lambda track: "stand")
        notes += self.care.frame([person(z_mm=-1500)], None, lambda track: False, NOON + 40_000, posture=lambda track: "stand")
        # Up when frames came back is not them getting up: the number may be someone else's now (review of
        # 3e7d73b). The alert stays until someone looks.
        self.assertNotIn("care.cleared", kinds(notes), "seen up once frames came back")
        self.assertIn(("care.cleared", "acknowledged"), [(k, d["reason"]) for k, d in self.care.acknowledge()])

    def test_a_question_ends_with_the_frames_unless_they_are_on_the_floor(self):
        """Fourth review, 11/21: a question about someone on the floor ended by a 3 s gap was never asked again, and
        staff were never told. It stays, lost, with its timer; any other question still ends without a verdict."""
        self.still(6, NOON, "floor")
        self.assertEqual(self.care.snapshot(NOON + 6000)["stage"], "check")
        self.assertEqual(kinds(self.care.no_data()), [])
        self.assertEqual(self.care.snapshot(NOON + 6000)["stage"], "check")
        self.care = CareWatch(check_s=10, alert_s=30, abrupt_check_s=2, abrupt_alert_s=5)
        self.still(12, NOON)
        self.assertEqual(self.care.snapshot(NOON + 12_000)["stage"], "check")
        self.assertEqual(kinds(self.care.no_data()), ["care.unknown"])

    def test_a_blink_after_someone_has_looked_asks_nobody(self):
        self.still(12, NOON)
        self.care.acknowledge()
        self.blink(NOON + 12_000)
        self.assertEqual(self.still(40, NOON + 12_100), [])

    def test_a_blink_long_after_they_stopped_asks_nobody_either(self):
        self.still(40, NOON)
        self.care.acknowledge()
        self.blink(NOON + 40_000)
        self.assertEqual(self.still(40, NOON + 40_100), [])

    def test_a_person_kept_quiet_about_does_not_stay_kept_quiet_about_for_ever(self):
        self.still(12, NOON)
        self.care.acknowledge()
        self.blink(NOON + 12_000)
        self.blink(NOON + 60_000)
        self.assertEqual(self.care.watches, {})

    def test_a_wave_for_help_is_passed_on_in_each_new_concern(self):
        self.still(6, NOON, "floor")
        self.assertEqual(kinds(self.care.waved(1)), ["care.waved"])
        self.care.acknowledge()
        self.still(1, NOON + 6000, x_mm=3000)
        self.still(1, NOON + 7000)
        self.still(6, NOON + 8000, "floor")
        # still on the floor after someone looked (B-050): a wave ends the wait, they are asked again, and the next
        # wave is passed on in that new concern
        self.assertEqual(kinds(self.care.waved(1)), [])
        self.assertIn("care.check", kinds(self.still(1, NOON + 14_000, "floor")))
        self.assertEqual(kinds(self.care.waved(1)), ["care.waved"])


class Heights(unittest.TestCase):
    def test_a_new_track_takes_nothing_from_one_still_in_the_frame(self):
        postures = Postures()
        for i in range(40):
            postures.frame([person(z_mm=-1040)], 1.46, NOON + i * 100)
        postures.frame([person(track=0, x_mm=200, z_mm=-1040), person(z_mm=-1040)], 1.46, NOON + 4000)
        self.assertEqual((postures.of(0), postures.of(1)), (None, "floor"))

    def test_the_clock_going_back_does_not_hold_up_someone_reaching_the_floor(self):
        postures = Postures()
        for i in range(40):
            postures.frame([person(z_mm=-170)], 1.46, NOON + i * 100)
        for i in range(40):
            postures.frame([person(z_mm=-1040)], 1.46, NOON - 60_000 + i * 100)
        self.assertEqual(postures.of(1), "floor")

    def test_a_walk_first_seen_as_the_clock_is_put_back_is_on_the_new_clock(self):
        """Review 22A: People found the walk in the very frame the clock went back, on the new clock already;
        put back again, it sat them down 6 s early."""
        def first_sitting(put_back, walk_from):
            postures, t, walked_at = Postures(), NOON, None
            for i in range(400):
                if i == 125 and put_back:
                    t -= 6001
                if i == walk_from:
                    walked_at = t   # the caller says when it found the walk, on the clock of that frame
                postures.frame([person(z_mm=150 if i < 150 else -400, y_mm=1500)], 1.46, t,
                               walked=lambda track, at=walked_at: at)
                if i >= 150 and postures.of(1) == "sit":
                    return i
                t += 100
        for walk_from in (100, 125):   # found before the clock went back, and in that very frame
            with self.subTest(walk_from=walk_from):
                self.assertLessEqual(abs(first_sitting(True, walk_from) - first_sitting(False, walk_from)), 2)

    def test_the_clock_put_back_in_a_replay_holds_up_no_move(self):
        """Review 21A: the walk People said it saw kept its time from before the clock went back, and the track
        read standing 6 s longer before it sat down. Through GatewayState, People's own walk included."""
        from tests.test_state import targets

        def first(jump, then_z, want):
            state = GatewayState("gw-1", "replay", "x", [], DEFAULTS)
            state.connection(True, 0)
            t = NOON
            for i in range(420):
                if i == 125 and jump:
                    t -= 6001
                packet = {**targets(seq=i, frame=i + 1), "gateway_uptime_ms": 1000 + i * 100}
                packet["targets"] = [{"id": 1, "x_mm": 0, "y_mm": 3000 - min(i, 60) * 25, "z_mm": 150 if i < 150 else then_z}]
                state.packet(packet, t)
                shown = state.frame and state.frame["targets"]
                if i >= 150 and shown and shown[0].get("posture") == want:
                    return i
                t += 100
            return None
        sat, sat_put_back = first(False, -400, "sit"), first(True, -400, "sit")
        self.assertIsNotNone(sat)
        self.assertLessEqual(sat_put_back - sat, 2, (sat, sat_put_back))
        self.assertEqual(first(True, -1040, "floor"), first(False, -1040, "floor"))

    def test_the_clock_put_back_a_few_seconds_does_not_hold_up_someone_reaching_the_floor(self):
        """B-156: put back 6 s, the sitting readings stayed in the window with the new ones, and read them sitting."""
        postures = Postures()
        for i in range(40):
            postures.frame([person(z_mm=-170)], 1.46, NOON + i * 100)
        for i in range(60):
            postures.frame([person(z_mm=-1040)], 1.46, NOON + 4000 - 6001 + i * 100)
        self.assertEqual(postures.of(1), "floor")


class HubCases(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.hub = Hub(Config(Path(self.folder.name)))
        self.hub.timeline = Timeline(Path(self.folder.name, "hub.db"))
        self.addCleanup(self.hub.timeline.close)
        self.addCleanup(self.hub.recorder.close)
        self.hub.settings.update({"routines": {"bathroom_on": True}})
        self.hub.rooms.save([BATH], NOON)
        self.state = self.hub.states["gw"] = GatewayState("gw", "gateway", zones=[BATH], settings=self.hub.settings)
        self.hub.on_connection("gw", True, t_ms=NOON)

    def test_a_duplicate_or_a_bad_packet_is_not_a_frame_in_the_days_totals(self):
        self.hub.on_packet("gw", frame(1, person()), t_ms=NOON)
        self.hub.on_packet("gw", frame(1, person()), t_ms=NOON + 100)
        self.hub.on_packet("gw", {"kind": p.TARGETS, "gateway_boot_id": 1, "gateway_seq": 2, "gateway_uptime_ms": 1, "invalid": "Short targets header"}, t_ms=NOON + 200)
        self.assertEqual(self.hub.insights.today["frames"], 1)

    def test_a_visit_ends_with_the_area_it_was_in(self):
        for i in range(10):
            self.hub.on_packet("gw", frame(i + 1, person()), t_ms=NOON + i * 100)
        self.assertIsNotNone(self.state.routines.visit)
        self.hub.save_layout([])
        self.assertIsNone(self.state.routines.visit)


class Days(unittest.TestCase):
    SEEN = {"state": "occupied", "since_ms": NOON}
    UNSURE = {"state": "unknown", "since_ms": None}

    def routines(self, **routines):
        return Routines(merged(DEFAULTS, {"routines": routines}))

    def test_nobody_is_said_not_to_be_up_with_the_radar_down(self):
        self.assertEqual(self.routines(morning_on=True).tick(NOON, 10 * 60, self.UNSURE), [])

    def test_someone_up_after_the_hour_ends_the_morning_concern(self):
        routines = self.routines(morning_on=True)
        routines.tick(NOON, 10 * 60, self.SEEN)
        # up at the next look, nobody being in bed: a walkway's note alone can be someone lying in a bed under it (B-095);
        # seen there, outside every bed (a frame with nobody in it says nothing, review 29A)
        notes = routines.note("zone.entered", {"kind": "path"}, NOON + 300_000, 10 * 60 + 5)
        notes += routines.tick(NOON + 301_000, 10 * 60 + 5, {**self.SEEN, "outside_beds": True})
        self.assertEqual(kinds(notes), ["routine.cleared"])

    def test_yesterdays_morning_concern_is_closed_before_todays_is_raised(self):
        routines = self.routines(morning_on=True)
        routines.tick(NOON, 10 * 60, self.SEEN)
        self.assertEqual(kinds(routines.tick(NOON + 16 * MINUTE, 2 * 60, self.SEEN)), ["routine.cleared"])
        self.assertEqual(kinds(routines.tick(NOON + 24 * MINUTE, 10 * 60, self.SEEN)), ["routine.raised"])

    def test_one_long_do_not_disturb_is_mentioned_once_though_the_radar_goes_down(self):
        routines = Routines(merged(DEFAULTS, {"guest": {"do_not_disturb": True}, "routines": {"dnd_on": True, "dnd_s": 3600}}))
        routines.tick(NOON, 12 * 60, self.SEEN)
        self.assertEqual(kinds(routines.tick(NOON + 61 * MINUTE, 13 * 60, self.SEEN)), ["routine.raised"])
        self.assertEqual(routines.note("zone.state", {"state": "unknown"}, NOON + 62 * MINUTE, 13 * 60), [])
        self.assertEqual(routines.tick(NOON + 63 * MINUTE, 13 * 60, self.SEEN), [])

    def test_switching_night_watching_off_stops_the_count_there_and_then(self):
        routines = self.routines(night_on=True, night_s=600)
        routines.note("zone.entered", {"kind": "bed"}, NOON, 60)
        routines.note("zone.left", {"kind": "bed"}, NOON + 20 * MINUTE, 80)
        routines.settings["routines"]["night_on"] = False
        notes = routines.tick(NOON + 40 * MINUTE, 100, self.SEEN)
        self.assertEqual(notes, [])
        self.assertEqual(routines.snapshot()["night"]["up"], 0)

    def test_the_clock_going_back_does_not_make_time_away_negative(self):
        routines = self.routines(away_on=True, away_s=600)
        routines.tick(NOON + 20 * MINUTE, 12 * 60, {"state": "vacant", "since_ms": NOON})
        notes = routines.tick(NOON - 60 * MINUTE, 12 * 60, self.SEEN)
        self.assertEqual(notes, [("routine.back", {"away_s": 0})])

    def test_a_night_that_ends_near_midnight_is_still_summed_up(self):
        routines = Routines(merged(DEFAULTS, {"routines": {"night_on": True}, "rest": {"night_from": "22:00", "night_to": "23:50"}}))
        routines.tick(NOON, 23 * 60, self.SEEN)
        self.assertEqual(routines.tick(NOON + 60 * MINUTE, 15, self.SEEN), [])
        self.assertEqual(kinds(routines.tick(NOON + 61 * MINUTE, 21, self.SEEN)), ["routine.night_summary"])

    def test_a_night_nobody_watched_is_not_summed_up_as_a_quiet_one(self):
        routines = self.routines(night_on=True)
        routines.tick(NOON, 2 * 60, self.UNSURE)
        self.assertEqual(routines.tick(NOON + 6 * 60 * MINUTE, 8 * 60, self.SEEN), [])

    def test_the_morning_is_asked_about_after_a_computer_slept_through_the_night(self):
        routines = self.routines(morning_on=True)
        day = 1440 * MINUTE
        routines.tick(NOON, 10 * 60, self.SEEN)
        routines.tick(NOON + 11 * 60 * MINUTE, 21 * 60, self.SEEN)
        self.assertEqual(kinds(routines.tick(NOON + day, 10 * 60, self.SEEN)), ["routine.cleared", "routine.raised"])


class Rest(unittest.TestCase):
    def test_a_track_that_begins_within_a_metre_of_someone_has_to_walk_too(self):
        """People's own docstring says it must. It counts at first, as last_seen holds people still being tracked too, and
        leaving them out of that check left rooms empty more often; from 11/4 it is the same body (OneBody in test_people)
        until it gets more than a metre from them, so it is not shown."""
        people = People()
        people.among([person()], NOON)
        self.assertEqual(len(people.among([person(), person(track=2, x_mm=500)], NOON + 100)), 1)

    def test_frames_stopping_just_as_the_clock_is_put_back_still_count_as_stopped(self):
        state = GatewayState("gw", "gateway", zones=[BATH], settings=merged(DEFAULTS, {}))
        state.connection(True, NOON)
        for i in range(120):
            state.packet(frame(i + 1), NOON + i * 100)
        self.assertEqual(state.zones.snapshot()[0]["state"], "empty")
        state.tick(NOON - 60 * MINUTE)
        self.assertEqual(state.zones.snapshot()[0]["state"], "unknown")

    def test_link_alerts_are_still_reviewed_after_the_clock_is_put_back(self):
        health = LinkHealth()
        health.review(NOON, connected=True, link="subscribed", stale=False, last_packet_ms=NOON)
        notes = health.review(NOON - 60 * MINUTE, connected=True, link="subscribed", stale=True, last_packet_ms=NOON)
        self.assertEqual(kinds(notes), ["alert.raised"])

    def test_the_curtain_stays_on_its_rail_when_the_clock_is_put_back(self):
        services = RoomServices(DEFAULTS)
        services.note("gesture.wave", {"kind": "curtain"}, NOON, 12 * 60)
        self.assertEqual(services.snapshot(NOON - 4000)["curtain"]["position"], 0)

    def test_a_wall_too_far_away_to_be_real_is_still_only_a_number(self):
        self.assertFalse(in_room([(0, 1e200), (1, 1e200), (1, 2e200)], 0, 0))


class StoredFiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def replay(self, *lines):
        state = GatewayState("replay", "replay", settings=merged(DEFAULTS, {}))

        class Listener:
            on_connection = lambda _, gateway, connected, detail="", t_ms=None: state.connection(connected, t_ms or NOON, detail)
            on_packet = lambda _, gateway, packet, t_ms=None: state.packet(packet, t_ms)

        path = self.folder / "take.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        asyncio.run(ReplaySource(path, 1e12, Listener()).run())
        return state

    def test_a_recording_cut_short_plays_up_to_the_cut(self):
        good = json.dumps({**frame(1, person()), "received_unix_ms": NOON})
        state = self.replay(good, good[:20], json.dumps({**frame(2, person()), "received_unix_ms": NOON + 100}))
        self.assertEqual((state.frame["frame"], state.invalid), (2, 1))

    def test_a_line_that_is_no_packet_is_counted_and_passed_over(self):
        for bad in ("3", "[1, 2]", '{"kind": 1}', '{"kind": 1, "gateway_boot_id": null, "gateway_seq": 1, "gateway_uptime_ms": 1}',
                    json.dumps({**frame(1), "targets": [{"x_mm": 1}]}), json.dumps({**frame(1), "received_unix_ms": "soon"})):
            state = self.replay(bad, json.dumps({**frame(2, person()), "received_unix_ms": NOON}))
            self.assertEqual((state.frame["frame"], state.invalid, state.seq), (2, 1, 2), bad)

    def test_a_bad_day_file_costs_that_day_and_not_the_hub(self):
        day = datetime.fromtimestamp(NOON / 1000).strftime("%Y-%m-%d")
        for stored in ("[]", "3", '{"frames": "many"}', '{"hours": [1]}', '{"cells": 3}', '{"areas": {"Bed": null}}', '{"frames": -5}', '{"frames": NaN}'):
            (self.folder / f"{day}.json").write_text(stored, encoding="utf-8")
            insights = Insights(self.folder)
            insights.frame([{"x_mm": 1, "y_mm": 1}], NOON)
            insights.area("Bed", 1, NOON)
            self.assertEqual(insights.report(day)["frames"], 1, stored)

    def test_a_day_file_cannot_say_it_is_some_other_day(self):
        day = datetime.fromtimestamp(NOON / 1000).strftime("%Y-%m-%d")
        (self.folder / f"{day}.json").write_text('{"day": "never", "frames": 5}', encoding="utf-8")
        insights = Insights(self.folder)
        insights.frame([], NOON)
        insights.flush()
        self.assertEqual(insights.report(day)["frames"], 6)
        self.assertEqual(insights.days(), [day])

    def test_a_settings_file_of_the_wrong_shape_gives_the_defaults(self):
        path = self.folder / "settings.json"
        for stored, section, key in (("[]", "care", "check_s"), ('{"care": 3}', "care", "check_s"), ('{"care": {"check_s": "soon"}}', "care", "check_s"),
                                     ('{"night_path": {"from": "late"}}', "night_path", "from")):
            path.write_text(stored, encoding="utf-8")
            self.assertEqual(Settings(path)[section][key], DEFAULTS[section][key], stored)

    def test_a_damaged_layout_is_passed_over(self):
        rooms = Rooms(self.folder)
        rooms.save([BATH], NOON)
        rooms.save([], NOON)
        for stored in (b'{"room": "defa', b"\x80", b"[]", b'{"version": 2, "zones": [{"id": 1}]}'):
            (self.folder / "default" / "v0002.json").write_bytes(stored)
            again = Rooms(self.folder)
            self.assertEqual(again.current()["zones"], [BATH], stored)
            self.assertEqual(len(again.versions()), 1)

    def test_a_damaged_room_shape_is_the_sample_room_again(self):
        rooms = Rooms(self.folder)
        rooms.save_shape({"outline": [[0, 0], [4, 0], [4, 4]], "radar": DEFAULT_RADAR})
        for stored in (b'{"outl', b"\x80", b"{}", b'{"outline": 3, "radar": {}}'):
            (self.folder / "default" / "shape.json").write_bytes(stored)
            again = Rooms(self.folder)
            self.assertEqual((again.walls(), again.radar()), (None, DEFAULT_RADAR), stored)

    def test_a_pointer_to_nowhere_is_passed_over(self):
        rooms = Rooms(self.folder)
        rooms.save([BATH], NOON)
        for stored in (b"\x80", "²".encode(), b"7"):
            (self.folder / "default" / "current.txt").write_bytes(stored)
            self.assertEqual(Rooms(self.folder).current()["zones"], [BATH], stored)


if __name__ == "__main__":
    unittest.main()
