"""Care, room services, settings and messages out of the room."""
import asyncio
from datetime import datetime
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import contextlib
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import notify
from s2i_hub.api import create_app
from s2i_hub.care import ALERT, CHECK, CareWatch, Watch
from s2i_hub.postures import FLOOR
from s2i_hub.hub import Config, Hub
from s2i_hub.insights import Insights
from s2i_hub.services import RoomServices, in_hours
from s2i_hub.settings import DEFAULTS, Settings
from s2i_hub.state import GatewayState
from s2i_hub.store import Timeline

FRAME_MS = 100
NIGHT = 23 * 60
DAY = 12 * 60


def target(x, y, vx=0, vy=0, track=1):
    return {"id": track, "x_mm": int(x * 1000), "y_mm": int(y * 1000), "vx_mm_s": int(vx * 1000), "vy_mm_s": int(vy * 1000)}


def still(watch, seconds, start_ms, x=1, y=2, resting=lambda track: False, motion=None):
    notes = []
    for i in range(int(seconds * 1000 / FRAME_MS)):
        notes += watch.frame([target(x, y)], motion, resting, start_ms + i * FRAME_MS)
    return notes


def kinds(notes):
    return [kind for kind, _ in notes]


class PostureCareTests(unittest.TestCase):
    def watch(self):
        return CareWatch(check_s=10, alert_s=30, abrupt_check_s=2, abrupt_alert_s=5)

    @staticmethod
    def still(watch, posture, seconds, start_ms=0, resting=lambda track: False, dropped=True, heard=True, x=1, track=1):
        notes = []
        for i in range(int(seconds * 1000 / FRAME_MS)):
            notes += watch.frame([target(x, 2, track=track)], None, resting, start_ms + i * FRAME_MS, posture=lambda _: posture,
                                 dropped=lambda _: dropped, heard=lambda _: heard)
        return notes

    def test_sitting_still_for_any_length_of_time_asks_nobody(self):
        self.assertEqual(self.still(self.watch(), "sit", 60), [])

    def test_standing_still_asks_nobody(self):
        self.assertEqual(self.still(self.watch(), "stand", 60), [])

    def test_on_the_floor_it_asks_soon_and_then_tells_staff(self):
        notes = self.still(self.watch(), "floor", 6)
        self.assertEqual(kinds(notes), ["care.check", "care.alert"])
        self.assertTrue(notes[0][1]["floor"])
        self.assertLess(notes[0][1]["still_s"], 3)

    def test_the_wait_starts_when_they_reach_the_floor(self):
        watch = self.watch()
        self.still(watch, "sit", 20)
        self.assertEqual(self.still(watch, "floor", 1.5, start_ms=20000), [])
        self.assertEqual(kinds(self.still(watch, "floor", 1, start_ms=21500)), ["care.check"])

    def test_on_the_floor_in_a_bed_area_it_asks_all_the_same(self):
        """The floor comes first, wherever it is (user, 11/10). It was quiet there until then."""
        notes = self.still(self.watch(), "floor", 6, resting=lambda track: True)
        self.assertEqual(kinds(notes), ["care.check", "care.alert"])

    def test_keeping_still_in_a_bed_area_is_left_to_the_bed_rules(self):
        """rest.py asks about that, on the bed's own waits."""
        self.assertEqual(self.still(self.watch(), None, 60, resting=lambda track: True), [])
        self.assertEqual(kinds(self.still(self.watch(), None, 60)), ["care.check", "care.alert"])

    def test_getting_up_ends_the_concern(self):
        watch = self.watch()
        self.still(watch, "floor", 3)
        notes = self.still(watch, "sit", 3.5, start_ms=3000)
        self.assertEqual([(kind, detail["reason"]) for kind, detail in notes], [("care.cleared", "upright")])
        self.assertIsNone(watch.snapshot(6500))

    def test_a_moment_upright_does_not_end_the_concern(self):
        watch = self.watch()
        self.still(watch, "floor", 3)
        notes = self.still(watch, "sit", 2, start_ms=3000) + self.still(watch, "floor", .5, start_ms=5000) + self.still(watch, "sit", 2, start_ms=5500)
        self.assertNotIn("care.cleared", kinds(notes))
        self.assertIsNotNone(watch.snapshot(7500))

    def test_on_the_floor_with_no_fall_seen_it_asks_and_tells_later(self):
        """11/4: going down slowly where nobody lies down is still asked about, and told if nobody answers."""
        watch = self.watch()
        self.assertEqual(self.still(watch, "floor", 3, dropped=False), [])
        self.assertEqual(kinds(self.still(watch, "floor", 2, start_ms=3000, dropped=False)), ["care.check"])
        self.assertEqual(kinds(self.still(watch, "floor", 6, start_ms=5000, dropped=False)), ["care.alert"])

    def test_an_answer_to_the_question_ends_it_before_staff_are_told(self):
        watch = self.watch()
        self.still(watch, "floor", 5, dropped=False)
        self.assertEqual([detail["reason"] for _, detail in watch.acknowledge()], ["acknowledged"])
        self.assertNotIn("care.alert", kinds(self.still(watch, "floor", 6, start_ms=5000, dropped=False)))

    def test_going_down_seen_late_still_shortens_the_wait(self):
        watch = self.watch()
        self.still(watch, "floor", 1, dropped=False)
        self.assertEqual(kinds(self.still(watch, "floor", 1.5, start_ms=1000, dropped=True)), ["care.check"])

    def test_getting_into_bed_from_the_floor_ends_the_concern(self):
        watch = self.watch()
        self.still(watch, "floor", 3)
        notes = self.still(watch, "lie", 3.5, start_ms=3000, resting=lambda track: True)
        self.assertEqual([(kind, detail["reason"]) for kind, detail in notes], [("care.cleared", "upright")])

    def test_lying_in_bed_is_no_concern_however_long(self):
        self.assertEqual(self.still(self.watch(), "lie", 60, resting=lambda track: True), [])

    def test_a_track_lost_on_the_floor_by_a_door_has_not_left(self):
        watch = self.watch()
        self.still(watch, "floor", 6)
        notes = watch.frame([], None, lambda _: False, 6000, leaving=lambda x, y: True)
        self.assertNotIn("care.cleared", kinds(notes))
        self.assertIsNotNone(watch.snapshot(6000))

    def test_walking_out_by_a_door_still_ends_a_concern_that_was_not_the_floor(self):
        watch = self.watch()
        self.assertEqual(kinds(self.still(watch, None, 11)), ["care.check"])
        self.assertEqual(kinds(watch.frame([], None, lambda _: False, 11000, leaving=lambda x, y: True)), ["care.cleared"])

    def test_a_new_track_standing_there_does_not_end_an_alert(self):
        """Review of 11/23 (B-007): staff told, the track lost, a new one up 0.3 m away for 4 s cleared the alert with the
        person still on the floor. Once staff have been told, only someone who has looked ends it."""
        watch = self.watch()
        self.still(watch, "floor", 6)
        self.assertEqual(watch.snapshot(6000)["stage"], ALERT)
        watch.frame([], None, lambda _: False, 6000)
        notes = self.still(watch, "stand", 10, start_ms=6100, x=1.3, track=2)
        self.assertNotIn("care.cleared", kinds(notes))
        self.assertEqual(watch.snapshot(16_100)["stage"], ALERT)

    def test_a_new_track_standing_there_does_not_end_a_question_either(self):
        """Review of b724da2: someone up beside a lost floor concern took it away before the alert was due."""
        watch = CareWatch(check_s=10, alert_s=30, abrupt_check_s=2, abrupt_alert_s=20)
        self.still(watch, "floor", 3)
        self.assertEqual(watch.snapshot(3000)["stage"], CHECK)
        watch.frame([], None, lambda _: False, 3000)
        notes = self.still(watch, "stand", 20, start_ms=3100, x=1.3, track=2)
        self.assertNotIn("care.cleared", kinds(notes))
        self.assertIn("care.alert", kinds(notes))

    def test_a_new_track_walking_off_does_not_end_a_concern_about_the_floor(self):
        watch = self.watch()
        self.still(watch, "floor", 6)
        watch.frame([], None, lambda _: False, 6000)
        notes = []
        for i in range(30):
            notes += watch.frame([target(1.3 + i * .1, 2, track=2)], None, lambda _: False, 6100 + i * FRAME_MS, posture=lambda _: None)
        self.assertNotIn("care.cleared", kinds(notes))

    def test_crawling_is_not_getting_up(self):
        watch = self.watch()
        self.still(watch, "floor", 3)
        notes = []
        for i in range(60):
            notes += watch.frame([target(1 + i * .05, 2)], None, lambda _: False, 3000 + i * FRAME_MS, posture=lambda _: "floor", dropped=lambda _: True)
        self.assertEqual(kinds(notes), ["care.alert"])
        self.assertEqual(watch.snapshot(9000)["x"], 3.95)

    def test_moving_off_with_no_height_does_not_end_a_concern_about_the_floor(self):
        """Review of 11/23 (B-052): with no height, moving cannot say they got up; it ended the concern."""
        watch = self.watch()
        self.still(watch, "floor", 3)
        notes = []
        for i in range(30):
            notes += watch.frame([target(1 + i * .1, 2)], None, lambda _: False, 3000 + i * FRAME_MS, posture=lambda _: None)
        self.assertNotIn("care.cleared", kinds(notes))

    def test_walking_away_ends_a_concern_that_was_not_the_floor(self):
        watch = self.watch()
        self.assertEqual(kinds(self.still(watch, None, 11)), ["care.check"])
        notes = []
        for i in range(30):
            notes += watch.frame([target(1 + i * .1, 2)], None, lambda _: False, 11000 + i * FRAME_MS, posture=lambda _: None)
        self.assertEqual(kinds(notes)[-1], "care.cleared")

    def test_a_height_nobody_has_heard_about_ends_nothing(self):
        watch = self.watch()
        self.still(watch, "floor", 3)
        self.assertEqual(kinds(self.still(watch, "stand", 30, start_ms=3000, heard=False)), ["care.alert"])

    def test_a_height_nobody_has_heard_about_does_not_say_they_are_fine(self):
        self.assertEqual(kinds(self.still(self.watch(), "stand", 11, heard=False)), ["care.check"])

    def test_someone_up_beside_a_lost_floor_track_does_not_end_the_concern(self):
        """Review of 11/23 (B-007): someone up beside them is not them; the concern goes on to its alert."""
        watch = self.watch()
        postures = {1: "floor", 2: "sit"}
        for i in range(30):
            watch.frame([target(1, 2), target(1.7, 2, track=2)], None, lambda _: False, i * FRAME_MS, posture=postures.get, dropped=lambda _: True)
        notes = []
        for i in range(70):
            notes += watch.frame([target(1.7, 2, track=2)], None, lambda _: False, 3000 + i * FRAME_MS, posture=postures.get)
        self.assertNotIn("care.cleared", kinds(notes))
        self.assertEqual(watch.snapshot(10_000)["stage"], ALERT)

    def test_someone_up_across_the_room_does_not(self):
        watch = self.watch()
        self.still(watch, "floor", 3)
        watch.frame([], None, lambda _: False, 3000)
        self.assertEqual(kinds(self.still(watch, "sit", 4, start_ms=3100, x=4, track=2)), ["care.alert"])
        self.assertIsNotNone(watch.snapshot(7100))

    def test_an_abrupt_stop_is_no_concern_for_someone_upright(self):
        watch = self.watch()
        for i, speed in enumerate((1.5, 1.5, 1.5, 0, 0, 0)):
            watch.frame([target(1, 2, vx=speed)], None, lambda track: False, i * FRAME_MS, posture=lambda track: "sit")
        self.assertEqual(self.still(watch, "sit", 60, start_ms=600), [])

    def test_the_floor_is_reported_on_the_card(self):
        watch = self.watch()
        self.still(watch, "floor", 3)
        self.assertTrue(watch.snapshot(3000)["floor"])

    def test_someone_on_the_floor_who_loses_their_track_still_reaches_staff(self):
        watch = self.watch()
        self.still(watch, "floor", 3)
        self.assertEqual(kinds(watch.frame([], None, lambda track: False, 6000)), ["care.alert"])

    def test_without_a_posture_the_long_waits_still_apply(self):
        watch = self.watch()
        self.assertEqual(kinds(self.still(watch, None, 11)), ["care.check"])
        self.assertFalse(watch.snapshot(11000)["floor"])


class CareTests(unittest.TestCase):
    def watch(self):
        return CareWatch(check_s=10, alert_s=30, abrupt_check_s=2, abrupt_alert_s=5)

    def fall(self, watch, hand=2.0, speed=1.5):
        notes = []
        for i in range(10):
            notes += watch.frame([target(i * .1, 2, speed, 0)], None, lambda t: False, i * FRAME_MS)
        return notes + still(watch, 8, 1000, x=.9, motion={"track": 1, "mean_m_s": hand})

    def test_someone_still_for_a_long_time_is_asked_about_then_reported(self):
        notes = still(CareWatch(check_s=10, alert_s=30), 31, 0)
        self.assertEqual(kinds(notes), ["care.check", "care.alert"])
        self.assertFalse(notes[0][1]["abrupt"])

    def test_the_defaults_come_from_the_recordings(self):
        self.assertEqual((DEFAULTS["care"]["check_s"], DEFAULTS["care"]["alert_s"]), (900, 1800))

    def test_an_abrupt_stop_is_treated_sooner(self):
        watch = self.watch()
        self.assertEqual(kinds(self.fall(watch)), ["care.check", "care.alert"])
        self.assertTrue(watch.snapshot(9000)["abrupt"])
        self.assertEqual(watch.snapshot(9000)["stage"], ALERT)

    def test_an_abrupt_stop_keeps_its_peak_while_the_speed_fades(self):
        watch = self.watch()
        for i, speed in enumerate((1.6, 1.3, 1, .8)):
            watch.frame([target(1, 2, speed, 0)], None, lambda t: False, i * FRAME_MS)
        self.assertEqual(kinds(still(watch, 3, 400, x=1)), ["care.check"])
        self.assertTrue(watch.snapshot(3400)["abrupt"])

    def test_a_gentle_stop_is_not_abrupt(self):
        watch = self.watch()
        notes = []
        for i in range(10):
            notes += watch.frame([target(i * .05, 2, .4, 0)], None, lambda t: False, i * FRAME_MS)
        self.assertEqual(kinds(notes + still(watch, 8, 1000, x=.45)), [])

    def test_walking_to_a_stop_with_arms_swinging_is_not_abrupt(self):
        watch = self.watch()
        arms = {"track": 1, "mean_m_s": 1.5}
        for i in range(10):
            watch.frame([target(i * .08, 2, .9, 0)], arms, lambda t: False, i * FRAME_MS)
        self.assertEqual(kinds(still(watch, 8, 1000, x=.72, motion=arms)), [])

    def test_a_person_resting_in_bed_is_left_alone(self):
        self.assertEqual(still(CareWatch(check_s=10, alert_s=30), 40, 0, resting=lambda track: True), [])

    def test_moving_again_ends_the_concern(self):
        watch = self.watch()
        still(watch, 31, 0)
        self.assertEqual(watch.snapshot(31000)["stage"], ALERT)
        notes = []
        for i in range(30):
            notes += watch.frame([target(2 + i * .05, 3, .5, 0)], None, lambda t: False, 31000 + i * FRAME_MS)
        self.assertEqual(kinds(notes), ["care.cleared"])
        self.assertEqual(notes[0][1]["reason"], "moving")
        self.assertIsNone(watch.snapshot(35000))

    def test_one_jump_of_the_estimate_does_not_end_the_concern(self):
        watch = self.watch()
        still(watch, 12, 0)
        watch.frame([target(3, 3)], None, lambda t: False, 12000)
        self.assertEqual(kinds(still(watch, 1, 12100)), [])
        self.assertEqual(watch.snapshot(13000)["stage"], CHECK)

    def test_no_frames_ends_the_concern_without_a_verdict(self):
        watch = self.watch()
        still(watch, 12, 0)
        self.assertEqual(kinds(watch.no_data()), ["care.unknown"])
        self.assertIsNone(watch.snapshot(13000))

    def on_the_floor(self, stage_s):
        watch = CareWatch(check_s=900, alert_s=1800)
        floor = lambda track: FLOOR
        for i in range(int(stage_s * 1000 / FRAME_MS)):
            notes = watch.frame([target(1, 2)], None, lambda track: False, i * FRAME_MS, posture=floor, dropped=lambda track: True)
        return watch

    def test_a_wave_from_the_floor_cancels_nothing_and_is_passed_on(self):
        watch = self.on_the_floor(30)
        self.assertEqual(kinds(watch.waved(1)), ["care.waved"])
        self.assertEqual(watch.watches[1].stage, CHECK)

    def test_it_is_passed_on_once(self):
        watch = self.on_the_floor(30)
        watch.waved(1)
        self.assertEqual(watch.waved(1), [])

    def test_a_wave_cannot_undo_telling_staff(self):
        watch = CareWatch(check_s=1, alert_s=2)
        for i in range(40):
            watch.frame([target(1, 2)], None, lambda track: False, i * FRAME_MS)
        self.assertEqual(watch.watches[1].stage, ALERT)
        self.assertEqual(kinds(watch.waved(1)), ["care.waved"])
        self.assertEqual(watch.watches[1].stage, ALERT)

    def test_a_wave_from_someone_upright_says_they_are_fine(self):
        watch = CareWatch(check_s=1, alert_s=30)
        for i in range(20):
            watch.frame([target(1, 2)], None, lambda track: False, i * FRAME_MS)
        self.assertEqual(kinds(watch.waved(1)), ["care.cleared"])

    def test_one_persons_wave_does_not_speak_for_another(self):
        watch = CareWatch(check_s=1, alert_s=30)
        for i in range(20):
            watch.frame([target(1, 2), target(3, 2, track=2)], None, lambda track: False, i * FRAME_MS)
        watch.waved(1)
        self.assertEqual(watch.watches[2].stage, CHECK)

    def test_an_acknowledged_concern_stays_quiet_until_they_move(self):
        watch = self.watch()
        still(watch, 12, 0)
        self.assertEqual(kinds(watch.acknowledge()), ["care.cleared"])
        self.assertEqual(still(watch, 40, 12100), [])

    def test_a_track_that_vanishes_in_the_room_keeps_its_timer(self):
        watch = self.watch()
        still(watch, 12, 0)
        self.assertEqual(watch.frame([], None, lambda t: False, 12100), [])
        self.assertTrue(watch.snapshot(12200)["lost"])
        self.assertEqual(watch.snapshot(12200)["stage"], CHECK)

    def test_a_vanished_track_earns_a_question_but_no_alert_on_its_own(self):
        """And the question ends without a verdict when an alert would have come (B-051)."""
        watch = CareWatch(check_s=10, alert_s=30)
        still(watch, 5, 0)
        self.assertEqual(kinds(watch.frame([], None, lambda t: False, 5100)), [])
        self.assertEqual(kinds(watch.frame([], None, lambda t: False, 10100)), ["care.check"])
        self.assertEqual(kinds(watch.frame([], None, lambda t: False, 40000)), ["care.unknown"])
        self.assertIsNone(watch.snapshot(40100))

    def test_after_an_abrupt_stop_a_vanished_track_is_reported(self):
        watch = self.watch()
        for i in range(10):
            watch.frame([target(i * .1, 2, 1.5, 0)], None, lambda t: False, i * FRAME_MS)
        still(watch, 1, 1000, x=.9)
        self.assertEqual(kinds(watch.frame([], None, lambda t: False, 2100)), [])
        self.assertEqual(kinds(watch.frame([], None, lambda t: False, 4000)), ["care.check"])
        self.assertEqual(kinds(watch.frame([], None, lambda t: False, 7000)), ["care.alert"])

    def test_a_track_that_ends_at_the_door_has_left(self):
        watch = self.watch()
        still(watch, 12, 0)
        by_door = lambda x, y: True
        self.assertEqual(kinds(watch.frame([], None, lambda t: False, 12100, by_door)), ["care.cleared"])
        self.assertIsNone(watch.snapshot(12200))

    def test_a_new_track_in_the_same_place_is_the_same_person(self):
        watch = self.watch()
        still(watch, 12, 0)
        watch.frame([], None, lambda t: False, 12100)
        watch.frame([target(1.1, 2.1, track=7)], None, lambda t: False, 12200)
        self.assertEqual(watch.snapshot(12300)["track"], 7)
        self.assertFalse(watch.snapshot(12300)["lost"])

    def test_someone_walking_through_never_raises_a_concern(self):
        watch = self.watch()
        for i in range(10):
            watch.frame([target(i * .2, 2, 1, 0)], None, lambda t: False, i * FRAME_MS)
        self.assertEqual(watch.frame([], None, lambda t: False, 1100), [])
        self.assertEqual(watch.watches, {})


class SpokenAnswerTests(unittest.TestCase):
    """What the speaker node heard said. Since 11/27 "fine" is an answer wherever they are, and ends what was asked or
    told of (11/18 rules: a voice ended a question only about someone off the floor)."""

    @staticmethod
    def asked(stage_s, posture=None, check_s=1, alert_s=30):
        watch = CareWatch(check_s=check_s, alert_s=alert_s, abrupt_check_s=2, abrupt_alert_s=5)
        for i in range(int(stage_s * 1000 / FRAME_MS)):
            watch.frame([target(1, 2)], None, lambda track: False, i * FRAME_MS, posture=lambda track: posture,
                        dropped=lambda track: True)
        return watch

    def test_fine_from_someone_off_the_floor_ends_the_question(self):
        watch = self.asked(2)
        self.assertEqual([(k, d["reason"]) for k, d in watch.said("fine", 2000)], [("care.cleared", "said_fine")])
        self.assertIsNone(watch.snapshot(2000))

    def test_fine_from_the_floor_ends_the_question_and_they_are_asked_again_later(self):
        """11/27: "我说了我没事，他还一直再报警". An answer ends the question on the floor too, as "They are OK" does; still
        down FINE_HOLD_MS later they are asked again, and staff are told only if they do not answer then."""
        from s2i_hub.care import FINE_HOLD_MS
        watch = self.asked(3, "floor")
        self.assertEqual(watch.watches[1].stage, CHECK)
        notes = watch.said("fine", 3000)
        self.assertEqual([(k, d["reason"], d["floor"]) for k, d in notes], [("care.cleared", "said_fine", True)])
        self.assertIsNone(watch.snapshot(3000))
        later = []
        end = 3000 + FINE_HOLD_MS + 10_000
        for i in range(30, end // FRAME_MS):
            later += [(i * FRAME_MS, k) for k, d in watch.frame([target(1, 2)], None, lambda track: False, i * FRAME_MS,
                                                                  posture=lambda track: "floor", dropped=lambda track: True)]
        self.assertEqual([k for _, k in later], ["care.check", "care.alert"])
        asked_ms, told_ms = later[0][0], later[1][0]
        self.assertGreaterEqual(asked_ms, 3000 + FINE_HOLD_MS)
        self.assertEqual(told_ms - asked_ms, 3000, "the alert's wait after the question, as for any fall (5 s - 2 s)")

    def test_fine_again_ends_nothing_more(self):
        watch = self.asked(3, "floor")
        watch.said("fine", 3000)
        self.assertEqual(watch.said("fine", 3500), [])

    def test_fine_after_staff_were_told_ends_the_alarm(self):
        """11/27: the alarm went on after "我没事". Staff are told it ended (Hub._send_fine)."""
        watch = self.asked(4, alert_s=3)
        self.assertEqual(watch.watches[1].stage, ALERT)
        self.assertEqual([(k, d["reason"]) for k, d in watch.said("fine", 4000)], [("care.cleared", "said_fine")])
        self.assertIsNone(watch.snapshot(4000))

    def test_fine_ends_a_call_for_help_with_nobody_on_the_radar(self):
        watch = CareWatch()
        watch.said("help", 1000)
        self.assertEqual([(k, d["track"], d["reason"]) for k, d in watch.said("fine", 2000)],
                         [("care.cleared", None, "said_fine")])
        self.assertIsNone(watch.snapshot(2000))

    def test_fine_with_nobody_asked_about_does_nothing(self):
        self.assertEqual(CareWatch().said("fine", 0), [])

    def test_help_tells_staff_at_once(self):
        watch = self.asked(3, "floor")
        self.assertEqual(watch.watches[1].stage, CHECK)
        notes = watch.said("help", 3000)
        self.assertEqual(kinds(notes), ["care.alert"])
        self.assertEqual(notes[0][1]["voice"], "help")
        self.assertEqual(watch.watches[1].stage, ALERT)

    def test_help_with_nobody_of_concern_raises_its_own_alert(self):
        """The radar may not see them at all."""
        watch = CareWatch()
        notes = watch.said("help", 1000)
        self.assertEqual(kinds(notes), ["care.alert"])
        self.assertIsNone(notes[0][1]["track"])
        self.assertEqual(watch.snapshot(4000)["stage"], ALERT)
        self.assertEqual(watch.snapshot(4000)["still_s"], 3)

    def test_help_again_is_passed_on_without_a_second_alert(self):
        watch = CareWatch()
        watch.said("help", 1000)
        self.assertEqual(kinds(watch.said("help", 2000)), ["care.called_again"])

    def test_a_voice_alert_lasts_until_someone_looks(self):
        watch = CareWatch()
        watch.said("help", 1000)
        self.assertEqual(watch.no_data(), [])
        self.assertEqual(watch.snapshot(9000)["stage"], ALERT)
        self.assertEqual([(k, d["track"], d["reason"]) for k, d in watch.acknowledge()], [("care.cleared", None, "acknowledged")])
        self.assertIsNone(watch.snapshot(9000))

    def test_getting_up_after_fine_on_the_floor_ends_the_wait(self):
        watch = self.asked(3, "floor")
        watch.said("fine", 3000)
        for i in range(30, 70):
            watch.frame([target(1, 2)], None, lambda track: False, i * FRAME_MS, posture=lambda track: "stand")
        self.assertIsNone(watch.snapshot(7000))
        self.assertFalse(watch.watches[1].floor)


class SpokenAnswerHubTests(unittest.TestCase):
    """The Hub's side: what reaches the timeline and staff."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.dir.name)))
        asyncio.run(self._start())

    async def _start(self):
        from s2i_hub.store import Timeline
        self.hub.timeline = Timeline(Path(self.dir.name) / "hub.db")
        state = GatewayState("gw-1", "simulator", "", [], self.hub.settings)
        self.hub.states["gw-1"] = state

    def tearDown(self):
        self.hub.timeline.close()
        self.dir.cleanup()

    def test_help_with_nobody_on_the_radar_is_an_alert_on_the_timeline(self):
        sent = []
        with mock.patch.object(self.hub, "_deliver", lambda state, title, message, urgent, **kwargs: sent.append(message)):
            notes = self.hub.spoken("gw-1", "help")
        self.assertEqual([kind for kind, _ in notes], ["care.alert"])
        self.assertIn("asked for help out loud", sent[0])
        self.assertEqual([entry["kind"] for entry in self.hub.timeline.list("gw-1")], ["care.alert"])

    def test_fine_with_nothing_asked_changes_nothing(self):
        self.assertEqual(self.hub.spoken("gw-1", "fine"), [])

    def test_fine_after_the_alarm_ends_it_and_staff_hear_so_once(self):
        """11/27: "我说了我没事，他还一直再报警". "I'm fine" ends the alarm as "They are OK" does, and staff, told of the
        alarm, are told it ended that way; said again, nothing more is sent."""
        sent = []
        state = self.hub.states["gw-1"]
        with mock.patch.object(state, "kind", "gateway"), \
                mock.patch.object(self.hub, "_deliver", lambda state, title, message, urgent, **kwargs: sent.append(message)):
            self.hub.spoken("gw-1", "help")
            self.assertIn("gw-1", self.hub.help_open)
            notes = self.hub.spoken("gw-1", "fine")
            self.assertEqual([(kind, detail["reason"]) for kind, detail in notes], [("care.cleared", "said_fine")])
            self.assertEqual(len(sent), 2, sent)
            self.assertIn("said out loud", sent[1])
            self.assertIn("alarm there has stopped", sent[1])
            self.assertNotIn("gw-1", self.hub.help_open)
            self.assertIsNone(state.concern(self.hub._clock(state, 0) + 10 ** 12))
            self.assertEqual(self.hub.spoken("gw-1", "fine"), [])
            self.assertEqual(len(sent), 2)
        self.assertEqual(sorted(entry["kind"] for entry in self.hub.timeline.list("gw-1")), ["care.alert", "care.cleared"])

    def test_fine_ends_a_call_for_help_left_open_after_its_concern(self):
        """Review of P3CO: a call during a question, the concern then ended by getting up, the call still open; "I'm
        fine" ended it, and its own end note opened it again, the page left in the alarm."""
        state = self.hub.states["gw-1"]
        state.care.watches[1] = Watch(1.0, 2.0, 0)
        state.care.watches[1].stage = CHECK
        with mock.patch.object(state, "kind", "gateway"), \
                mock.patch.object(self.hub, "_deliver", lambda *args, **kwargs: None):
            self.hub.spoken("gw-1", "help")
            ended = [("care.cleared", {**state.care._detail(1, state.care.watches[1]), "reason": "upright"})]
            del state.care.watches[1]
            now = self.hub._clock(state, 0)
            self.hub._notes(state, ended, now)
            self.assertIn("gw-1", self.hub.help_open, "a call is not taken back by getting up")
            for _ in range(2):
                self.hub.spoken("gw-1", "fine")
                self.assertNotIn("gw-1", self.hub.help_open)
                self.assertIsNone(self.hub._room_snapshot(state, now)["care"])

    def test_a_real_alarm_ended_beside_a_rehearsals_is_told_of_as_real(self):
        """Review of P3CO: the first alarm's kind decided the one update; a real one beside a rehearsal's went as the
        rehearsal's."""
        state = self.hub.states["gw-1"]
        for order in ((True, False), (False, True), (True, True)):
            with self.subTest(order):
                sent = []
                notes = [("care.cleared", {"track": n, "floor": True, "reason": "said_fine", "alert": 10 + n}) for n in (1, 2)]
                with mock.patch.object(self.hub, "_judge_rehearsal", side_effect=list(order)), \
                        mock.patch.object(self.hub, "_send_fine", lambda state, rehearsal: sent.append(rehearsal)):
                    self.hub._notes(state, notes, self.hub._clock(state, 0))
                self.assertEqual(sent, [all(order)])

    def test_fine_before_staff_were_told_sends_them_nothing(self):
        """A question ended by "I'm fine": nothing was sent, so nothing is sent of its end."""
        sent = []
        state = self.hub.states["gw-1"]
        state.care.watches[1] = Watch(1.0, 2.0, 0)
        state.care.watches[1].stage = CHECK
        with mock.patch.object(state, "kind", "gateway"), \
                mock.patch.object(self.hub, "_deliver", lambda state, title, message, urgent, **kwargs: sent.append(message)):
            notes = self.hub.spoken("gw-1", "fine")
        self.assertEqual([(kind, detail["reason"]) for kind, detail in notes], [("care.cleared", "said_fine")])
        self.assertEqual(sent, [])


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.services = RoomServices({key: DEFAULTS[key] for key in ("night_path", "curtain_wave")})

    def bed(self, kind, minute=NIGHT, t_ms=0):
        return self.services.note(kind, {"kind": "bed", "track": 1}, t_ms, minute)

    def test_leaving_bed_at_night_lights_the_path_then_it_goes_off(self):
        notes = self.bed("zone.left")
        self.assertEqual(kinds(notes), ["service.light"])
        self.assertTrue(self.services.light["on"])
        self.assertEqual(self.services.light["brightness"], 20)
        self.assertEqual(self.services.tick(59_000), [])
        self.assertEqual(notes[0][1]["on"], True)
        self.assertEqual(kinds(self.services.tick(60_000)), ["service.light"])
        self.assertFalse(self.services.light["on"])

    def test_leaving_bed_by_day_does_nothing(self):
        self.assertEqual(self.bed("zone.left", DAY), [])

    def test_walking_on_keeps_the_light_on_and_returning_to_bed_turns_it_off(self):
        self.bed("zone.left")
        self.services.note("zone.entered", {"kind": "path", "track": 1}, 50_000, NIGHT)
        self.assertEqual(self.services.tick(70_000), [])
        self.assertEqual(kinds(self.bed("zone.entered", t_ms=71_000)), ["service.light"])
        self.assertFalse(self.services.light["on"])

    def test_the_service_can_be_turned_off(self):
        self.services.settings = {**self.services.settings, "night_path": {**DEFAULTS["night_path"], "enabled": False}}
        self.assertEqual(self.bed("zone.left"), [])

    def test_hours_can_wrap_past_midnight(self):
        self.assertTrue(in_hours(23 * 60, 22 * 60, 7 * 60))
        self.assertTrue(in_hours(6 * 60, 22 * 60, 7 * 60))
        self.assertFalse(in_hours(12 * 60, 22 * 60, 7 * 60))

    def wave(self, t_ms, kind="curtain"):
        return self.services.note("gesture.wave", {"kind": kind, "track": 1}, t_ms, DAY)

    def test_a_wave_by_the_window_opens_the_curtain_and_another_closes_it(self):
        self.assertEqual(self.wave(0)[0][1]["action"], "open")
        self.assertEqual(self.services.snapshot(4000)["curtain"], {"position": .5, "moving": True})
        self.assertEqual(self.services.tick(8000)[0][1]["action"], "arrived")
        self.assertEqual(self.services.snapshot(9000)["curtain"], {"position": 1.0, "moving": False})
        self.assertEqual(self.wave(9000)[0][1]["action"], "close")

    def test_a_wave_while_moving_stops_the_curtain(self):
        self.wave(0)
        self.assertEqual(self.wave(2000)[0][1]["action"], "stop")
        self.assertEqual(self.services.snapshot(9000)["curtain"], {"position": .25, "moving": False})

    def test_a_wave_elsewhere_is_ignored(self):
        self.assertEqual(self.wave(0, "bed"), [])


class SettingsTests(unittest.TestCase):
    def test_a_change_survives_and_defaults_fill_the_rest(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "settings.json")
            Settings(path).update({"care": {"alert_s": 90}})
            again = Settings(path)
            self.assertEqual(again["care"]["alert_s"], 90)
            self.assertEqual(again["care"]["check_s"], DEFAULTS["care"]["check_s"])

    def test_a_file_cut_short_falls_back_to_the_copy_kept_before_the_last_save(self):
        """Backend review, 11/21: a power cut during a save read as all defaults and lost the staff message address."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "settings.json")
            Settings(path).update({"notify": {"ntfy_url": "https://ntfy.sh/s2i-a"}})
            Settings(path).update({"room_name": "Room 9"})
            path.write_text('{"notify": {"ntfy_u', encoding="utf-8")
            again = Settings(path)
            self.assertEqual(again["notify"]["ntfy_url"], "https://ntfy.sh/s2i-a")
            self.assertFalse(path.with_name("settings.json.tmp").exists())

    def test_values_the_models_refuse_go_back_to_their_defaults_and_the_rest_is_kept(self):
        """Backend review, 11/21: a colour of fractions or a brightness of 500 in the file broke the strip at every start."""
        from s2i_hub.api import checked_settings
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "settings.json")
            stored = {"room_name": "Room 9", "lights": {"scene": {"color": [255.0, 0, 0], "brightness": 500, "segments": [1.0, 2.0]}},
                      "voice": {"wake_words": [], "volume": 55}, "care": {"check_s": 1, "alert_s": 600}}
            path.write_text(json.dumps(stored), encoding="utf-8")
            settings = Settings(path, check=checked_settings)
            scene = settings["lights"]["scene"]
            self.assertEqual((scene["color"], scene["segments"]), ([255, 0, 0], [1, 2]))
            self.assertTrue(all(type(v) is int for v in scene["color"] + scene["segments"]))
            self.assertEqual(scene["brightness"], DEFAULTS["lights"]["scene"]["brightness"])
            self.assertEqual(settings["voice"]["wake_words"], DEFAULTS["voice"]["wake_words"])
            self.assertEqual((settings["voice"]["volume"], settings["room_name"]), (55, "Room 9"))
            self.assertEqual(settings["care"]["check_s"], DEFAULTS["care"]["check_s"])
            checked_settings(settings.values)

    def test_unknown_keys_are_ignored_and_a_damaged_file_gives_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "settings.json")
            path.write_text("{ not json", encoding="utf-8")
            settings = Settings(path)
            self.assertEqual(settings["room_name"], DEFAULTS["room_name"])
            self.assertNotIn("nope", settings.update({"nope": 1}))


class OccupancyTests(unittest.TestCase):
    def setUp(self):
        self.state = GatewayState("gw-1", "gateway")

    def frame(self, targets, t_ms):
        self.state._observe({"frame": 1, "seq": 1, "targets": targets}, t_ms)

    def test_nothing_is_claimed_before_frames_arrive(self):
        self.assertEqual(self.state.occupancy(1000)["state"], "unknown")

    def test_a_person_makes_the_room_occupied_and_it_stays_so_for_a_while(self):
        self.frame([target(1, 2)], 1000)
        self.assertEqual(self.state.occupancy(1100)["state"], "occupied")
        for t_ms in range(1100, 300_000, 1000):
            self.frame([], t_ms)
        self.assertEqual(self.state.occupancy(300_000)["state"], "occupied")

    def test_ten_quiet_minutes_make_it_vacant(self):
        self.frame([target(1, 2)], 1000)
        for t_ms in range(1100, 602_000, 1000):
            self.frame([], t_ms)
        self.assertEqual(self.state.occupancy(602_000)["state"], "vacant")

    def test_a_short_look_at_an_empty_room_is_not_vacant(self):
        self.frame([], 1000)
        self.assertEqual(self.state.occupancy(1100)["state"], "unknown")

    def test_losing_the_radar_makes_it_unknown_never_vacant(self):
        for t_ms in range(0, 700_000, 1000):
            self.frame([], t_ms)
        self.assertEqual(self.state.occupancy(700_000)["state"], "vacant")
        self.assertEqual(self.state.occupancy(705_000)["state"], "unknown")


class OddDates(unittest.TestCase):
    def test_no_such_day_gives_no_week(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(Insights(Path(folder)).week("2026-02-31"), [])

    def test_nor_does_a_day_too_early_to_count_back_from(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(Insights(Path(folder)).week("0001-01-03"), [])


class EmptyRoomHours(unittest.TestCase):
    NOON = 1_700_000_000_000

    def test_both_waits_are_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            insights.empty(1, 11 * 60_000, self.NOON)
            insights.empty(1, 31 * 60_000, self.NOON)
            report = insights.report(datetime.fromtimestamp(self.NOON / 1000).strftime("%Y-%m-%d"))
        self.assertEqual((report["empty_s"], report["empty_long_s"]), (2, 1))

    def test_barely_moving_is_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            insights.barely_moving(3, self.NOON)
            report = insights.report(datetime.fromtimestamp(self.NOON / 1000).strftime("%Y-%m-%d"))
        self.assertEqual(report["still_s"], 3)


class WeekTests(unittest.TestCase):
    NOON = 1_700_000_000_000

    def test_a_week_is_seven_days_ending_on_the_day_asked_for(self):
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            day = datetime.fromtimestamp(self.NOON / 1000).strftime("%Y-%m-%d")
            insights.frame([{"id": 1, "x_mm": 0, "y_mm": 1000}], self.NOON)
            week = insights.week(day)
        self.assertEqual((len(week), week[-1]["day"], week[-1]["watched"], week[0]["watched"]), (7, day, True, False))

    def test_a_month_end_is_crossed(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(Insights(Path(folder)).week("2026-11-02")[0]["day"], "2026-10-27")

    def test_it_reads_a_day_cut_short_as_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "2026-11-02.json").write_text("{", encoding="utf-8")
            self.assertFalse(Insights(Path(folder)).week("2026-11-02")[-1]["watched"])


class InsightsTests(unittest.TestCase):
    NOON = 1_793_448_000_000   # some moment; the hour comes from local time

    def test_an_hour_of_frames_every_80_ms_is_an_hour(self):
        """Fourth review, 11/21: a fixed 0.1 s a frame counted 4498 s in an hour of a radar sending 12.5 a second."""
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            for i in range(45_000):   # 3600 s at 80 ms
                insights.frame([{"x_mm": 1100, "y_mm": 2100}], self.NOON + i * 80, 12.5)
            insights.flush()
            report = Insights(Path(folder)).report(datetime.fromtimestamp(self.NOON / 1000).strftime("%Y-%m-%d"))
            self.assertAlmostEqual(report["occupied_s"], 3600, delta=2)
            self.assertEqual(report["expected_fps"], 12.5, "kept across a restart")

    def test_totals_add_up_and_survive_a_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            person = [{"x_mm": 1100, "y_mm": 2100}]
            for i in range(50):
                insights.frame(person, self.NOON + i * 100)
            insights.frame([], self.NOON + 5000)
            insights.area("Bedside", 3, self.NOON)
            insights.event("gateway.rebooted", self.NOON)
            insights.flush()
            day = datetime.fromtimestamp(self.NOON / 1000).strftime("%Y-%m-%d")
            report = Insights(Path(folder)).report(day)
            self.assertEqual(report["frames"], 51)
            self.assertEqual(report["cells"], {"4,8": 5.0})
            self.assertEqual(report["occupied_s"], 5)
            self.assertEqual(report["areas"], {"Bedside": 3})
            self.assertEqual(report["restarts"], 1)

    def test_watched_time_comes_from_the_clock_so_lost_frames_show(self):
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            for i in range(0, 1000, 2):      # every second frame arrives
                insights.frame([], self.NOON + i * 100)
            insights.flush()
            day = datetime.fromtimestamp(self.NOON / 1000).strftime("%Y-%m-%d")
            report = insights.report(day)
            self.assertLess(report["frames"], report["watched_s"] * report["expected_fps"] * .55)

    def test_the_day_in_short_adds_up_what_happened(self):
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            for kind, detail in (("routine.night_trip", {}), ("routine.night_trip", {}), ("routine.bathroom_visit", {}), ("zone.entered", {"kind": "bathroom"}),
                                 ("posture.changed", {"posture": "floor"}), ("posture.changed", {"posture": "sit"}), ("routine.raised", {"what": "night"}),
                                 ("care.check", {}), ("gesture.wave", {})):
                insights.event(kind, self.NOON, detail)
            day = datetime.fromtimestamp(self.NOON / 1000).strftime("%Y-%m-%d")
            report = insights.report(day)
            self.assertEqual((report["night_trips"], report["bathroom_visits"], report["floor"], report["concerns"], report["waves"]), (2, 1, 1, 2, 1))

    def test_a_day_from_before_these_counts_still_opens(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "2020-01-01.json").write_text('{"day": "2020-01-01", "frames": 5}')
            self.assertEqual(Insights(Path(folder)).report("2020-01-01")["night_trips"], 0)

    def test_a_day_with_nothing_is_empty_not_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(Insights(Path(folder)).report("2020-01-01")["frames"], 0)

    def test_a_damaged_day_is_treated_as_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "2020-01-01.json").write_text("{ cut", encoding="utf-8")
            self.assertEqual(Insights(Path(folder)).report("2020-01-01")["frames"], 0)


class RecordKeeping(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        # recordings an earlier Hub made here, there when this one starts: found from before (store.REGISTRY)
        self.records = Path(self.folder.name) / "records"
        self.records.mkdir(parents=True)
        self.old = self.records / "gw-1-20261101T000000Z.jsonl"
        self.old.write_text("{}", encoding="utf-8")
        self.new = self.records / "gw-1-20261123T000000Z.jsonl"
        self.new.write_text("{}", encoding="utf-8")
        os.utime(self.old, (time.time() - 10 * 86400, time.time() - 10 * 86400))
        self.hub = Hub(Config(Path(self.folder.name)))
        self.assertEqual(self.hub.recorder.directory, self.records)
        self.hub.adopt_earlier_recordings()   # found from before: let tidy, as the user would (review P2X)

    def test_recordings_past_the_limit_are_deleted(self):
        self.hub.settings.update({"privacy": {"keep_days": 7, "ask_before_delete": False}})
        # in use elsewhere (open for writing, as Windows keeps it): kept, and it goes next time
        busy = open(self.old, "ab") if os.name == "nt" else None
        with mock.patch("s2i_hub.hub.delete_if_same", return_value="busy") if busy is None else contextlib.nullcontext():
            self.assertEqual(self.hub.tidy_records(), [])
        if busy is not None:
            busy.close()
        self.assertEqual(self.hub.tidy_records(), ["gw-1-20261101T000000Z.jsonl"])
        self.assertFalse(self.old.exists())
        self.assertTrue(self.new.exists())

    def test_old_recordings_are_asked_about_and_kept_until_the_user_says(self):
        """The user, 11/25: "删除前询问hub是否要删除". Past the days, nothing goes; the page is asked."""
        self.hub.settings.update({"privacy": {"keep_days": 7}})
        self.assertEqual(self.hub.tidy_records(), [])
        self.assertTrue(self.old.exists())
        due = self.hub.snapshot()["recordings_due"]
        self.assertEqual((due["files"], due["days"], due["bytes"]), (1, 7, 2))
        with self.assertRaises(ValueError):
            self.hub.delete_due_recordings("not-what-was-shown")
        self.assertTrue(self.old.exists(), "a yes to other recordings deletes nothing")

    def test_the_page_can_delete_them_keep_them_all_or_stop_asking(self):
        from fastapi.testclient import TestClient
        from s2i_hub.api import create_app
        client = TestClient(create_app(self.hub))
        self.hub.settings.update({"privacy": {"keep_days": 7}})
        self.hub.tidy_records()
        token = self.hub.recordings_due["token"]
        self.assertEqual(client.post("/api/recordings/due", json={"action": "delete", "token": "x"}).status_code, 409)
        reply = client.post("/api/recordings/due", json={"action": "delete", "token": token, "stop_asking": True})
        self.assertEqual(reply.json(), {"deleted": 1})
        self.assertFalse(self.old.exists())
        self.assertFalse(self.hub.settings["privacy"]["ask_before_delete"], "later ones go without asking")
        self.hub.settings.update({"privacy": {"ask_before_delete": True}})
        os.utime(self.new, (time.time() - 10 * 86400, time.time() - 10 * 86400))
        self.hub.tidy_records()
        self.assertEqual(client.post("/api/recordings/due", json={"action": "keep"}).json(), {"deleted": 0})
        self.assertEqual(self.hub.settings["privacy"]["keep_days"], 0, "every recording kept from now on")
        self.assertIsNone(self.hub.recordings_due)
        self.assertEqual(self.hub.tidy_records(), [])
        self.assertTrue(self.new.exists())

    def test_a_refused_answer_changes_nothing_and_deletes_nothing(self):
        """Review of P3AR (P0): Do not ask again was written before the token was checked; the 409 left asking off, and
        the next tidy deleted both recordings, one never shown."""
        from fastapi.testclient import TestClient
        from s2i_hub.api import create_app
        client = TestClient(create_app(self.hub))
        self.hub.settings.update({"privacy": {"keep_days": 7}})
        self.hub.tidy_records()
        reply = client.post("/api/recordings/due", json={"action": "delete", "token": "stale", "stop_asking": True})
        self.assertEqual(reply.status_code, 409)
        self.assertTrue(self.hub.settings["privacy"]["ask_before_delete"], "nothing changed")
        self.assertEqual(self.hub.tidy_records(), [])
        self.assertTrue(self.old.exists())

    def test_keeping_and_not_asking_again_is_one_change(self):
        """Review of P3AR (P0): a tidy between asking turned off and keep_days set to 0 deleted the old recordings."""
        from fastapi.testclient import TestClient
        from s2i_hub.api import create_app
        client = TestClient(create_app(self.hub))
        self.hub.settings.update({"privacy": {"keep_days": 7}})
        self.hub.tidy_records()
        changes = []
        real = self.hub.update_settings

        def update(change):
            changes.append(change)
            self.hub.tidy_records()   # a tidy right after each change, as the recorder's may run
            return real(change)
        with mock.patch.object(self.hub, "update_settings", update):
            reply = client.post("/api/recordings/due", json={"action": "keep", "stop_asking": True})
        self.assertEqual(reply.json(), {"deleted": 0})
        self.assertEqual(changes, [{"privacy": {"keep_days": 0, "ask_before_delete": False}}])
        self.assertEqual(self.hub.tidy_records(), [])
        self.assertTrue(self.old.exists())

    def test_a_size_set_by_hand_never_takes_them_past_90_percent(self):
        """Review of P3AR: max_gb by hand went round the 90% and the tenth kept free when kept for good."""
        import collections
        disk = collections.namedtuple("usage", "total used free")
        gb = 1024 ** 3
        self.hub.settings.update({"privacy": {"keep_days": 0, "max_gb": 1000}})
        with mock.patch("s2i_hub.hub.shutil.disk_usage", return_value=disk(100 * gb, 60 * gb, 40 * gb)):
            self.assertEqual(self.hub.recordings_room(), int(4 + 30 * gb))
        self.hub.settings.update({"privacy": {"max_gb": 5}})
        with mock.patch("s2i_hub.hub.shutil.disk_usage", return_value=disk(100 * gb, 60 * gb, 40 * gb)):
            self.assertEqual(self.hub.recordings_room(), 5 * gb, "a smaller size by hand holds")

    def test_what_is_asked_about_is_what_the_room_left(self):
        """Review of P3AR: the room's tidy deleted an old recording, and the banner kept asking about it."""
        self.hub.settings.update({"privacy": {"keep_days": 7, "max_gb": 0}})
        with mock.patch.object(self.hub, "recordings_room", return_value=2):   # room for one of the two
            self.hub.tidy_records()
        self.assertFalse(self.old.exists(), "the oldest gave way to the room")
        self.assertIsNone(self.hub.recordings_due, "nothing left to ask about")

    def test_a_yes_deletes_only_the_files_shown_not_one_put_in_their_place(self):
        """Review of P3AS (P0): a shown recording was put back with other contents under its name and entered again;
        the old token deleted it."""
        from s2i_hub import store
        self.hub.settings.update({"privacy": {"keep_days": 7}})
        self.hub.tidy_records()
        token = self.hub.recordings_due["token"]
        # another recording in its place, under the same name, entered as the Hub's own and as old
        self.old.write_text('{"another": true}', encoding="utf-8")
        os.utime(self.old, (time.time() - 10 * 86400, time.time() - 10 * 86400))
        self.hub.adopt_earlier_recordings()
        listed = store.recordings_in(self.hub.recorder.directory)
        if self.old in listed["earlier"] or self.old not in listed["own"]:
            store.adopt_earlier(self.hub.recorder.directory, None)
        with self.assertRaises(ValueError):
            self.hub.delete_due_recordings(token)
        self.assertTrue(self.old.exists(), "not the one agreed to")
        self.assertEqual(self.old.read_text(encoding="utf-8"), '{"another": true}')

    def test_a_copy_with_the_same_bytes_in_a_shown_ones_place_is_not_deleted(self):
        """Review of P3AT: same bytes, another file, not entered again: its size and SHA-256 matched what was agreed to."""
        self.hub.settings.update({"privacy": {"keep_days": 7}})
        self.hub.tidy_records()
        token = self.hub.recordings_due["token"]
        data = self.old.read_bytes()
        stamp = self.old.stat().st_mtime
        self.old.unlink()
        self.old.write_bytes(data)   # the same bytes, a file of its own
        os.utime(self.old, (stamp, stamp))
        try:
            self.hub.delete_due_recordings(token)
        except ValueError:
            pass   # or refused outright: either way it stays
        self.assertTrue(self.old.exists(), "not the file agreed to")

    def test_checking_a_yes_deletes_nothing_else_with_asking_turned_off_meanwhile(self):
        """Review of P3AT: the check before deleting went through the tidy's own way, which, with asking turned off
        meanwhile, deleted every recording past the days, shown or not."""
        self.hub.settings.update({"privacy": {"keep_days": 7}})
        self.hub.tidy_records()
        token = self.hub.recordings_due["token"]
        os.utime(self.new, (time.time() - 10 * 86400, time.time() - 10 * 86400))   # past the days since, not shown
        self.hub.settings.update({"privacy": {"ask_before_delete": False}})
        with self.assertRaises(ValueError):
            self.hub.delete_due_recordings(token)
        self.assertTrue(self.old.exists() and self.new.exists(), "nothing deleted by checking")

    def test_asking_turned_off_takes_the_question_away(self):
        self.hub.settings.update({"privacy": {"keep_days": 7}})
        self.hub.tidy_records()
        self.assertIsNotNone(self.hub.recordings_due)
        self.hub.settings.update({"privacy": {"ask_before_delete": False}})
        self.hub.tidy_records()
        self.assertIsNone(self.hub.recordings_due, "nothing is asked when not asking")

    def test_kept_for_good_they_may_take_90_percent_of_the_disk_and_leave_10_free(self):
        """The user, 11/25: "录像最多占硬盘的 90%", the oldest replaced past it; the disk keeps a tenth free."""
        import collections
        disk = collections.namedtuple("usage", "total used free")
        self.hub.settings.update({"privacy": {"keep_days": 0, "max_gb": 0}})
        gb = 1024 ** 3
        with mock.patch("s2i_hub.hub.shutil.disk_usage", return_value=disk(1000 * gb, 0, 1000 * gb)):
            self.assertEqual(self.hub.recordings_room(), int(900 * gb), "an empty disk: 90% of it")
        with mock.patch("s2i_hub.hub.shutil.disk_usage", return_value=disk(1000 * gb, 100 * gb, 900 * gb)):
            self.assertEqual(self.hub.recordings_room(), int(4 + 800 * gb), "100 GB of other files: the disk keeps 10% free")
        with mock.patch("s2i_hub.hub.shutil.disk_usage", return_value=disk(1000 * gb, 600 * gb, 400 * gb)):
            # other files take most of it: the recordings (4 bytes here) and what is free, less the tenth kept free
            self.assertEqual(self.hub.recordings_room(), int(4 + 300 * gb))
        self.hub.settings.update({"privacy": {"keep_days": 90}})
        with mock.patch("s2i_hub.hub.shutil.disk_usage", return_value=disk(1000 * gb, 100 * gb, 900 * gb)):
            self.assertEqual(self.hub.recordings_room(), 100 * gb, "with days kept: as before, 15% up to 100 GB")

    def test_zero_keeps_everything(self):
        self.hub.settings.update({"privacy": {"keep_days": 0}})
        self.assertEqual(self.hub.tidy_records(), [])
        self.assertTrue(self.old.exists())

    def test_ninety_days_by_default(self):
        """The user, 11/21: "记录期限改成90天"."""
        self.assertEqual(self.hub.settings["privacy"]["keep_days"], 90)
        self.assertEqual(self.hub.tidy_records(), [])
        os.utime(self.old, (time.time() - 91 * 86400, time.time() - 91 * 86400))
        # asked first (the user, 11/25: "删除前询问hub是否要删除"), and deleted only once the user says so
        self.assertEqual(self.hub.tidy_records(), [])
        self.assertTrue(self.old.exists())
        due = self.hub.recordings_due
        self.assertEqual((due["files"], due["days"]), (1, 90))
        self.assertEqual(self.hub.delete_due_recordings(due["token"]), ["gw-1-20261101T000000Z.jsonl"])
        self.assertFalse(self.old.exists())
        self.assertIsNone(self.hub.recordings_due, "nothing left to ask about")

    def test_history_past_the_limit_is_deleted_too(self):
        self.hub.timeline = Timeline(Path(self.folder.name, "hub.db"))
        self.addCleanup(self.hub.timeline.close)
        now_ms = int(time.time() * 1000)
        self.hub.timeline.add("gw-1", "care.alert", {"track": 1}, now_ms - 91 * 86_400_000, persist=True)
        self.hub.timeline.add("gw-1", "care.alert", {"track": 2}, now_ms - 89 * 86_400_000, persist=True)
        self.hub.timeline.add("replay", "care.alert", {"track": 3}, now_ms - 200 * 86_400_000, persist=False)
        self.hub.tidy_records()
        self.assertEqual([e["detail"]["track"] for e in self.hub.timeline.list("gw-1")], [2])
        self.assertEqual([e["detail"]["track"] for e in self.hub.timeline.list("replay")], [3])


class Receiver(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        Receiver.seen.append((self.headers.get("Title"), self.headers.get("Priority"), body))
        self.send_response(200 if "ok" in self.path else 500)
        self.end_headers()

    def log_message(self, *args):
        pass


class NotifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Receiver)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()   # shutdown stops serving; only this closes the listening socket (B-112)

    def setUp(self):
        Receiver.seen.clear()

    def test_nothing_leaves_without_an_address(self):
        self.assertEqual(asyncio.run(notify.send(DEFAULTS["notify"], "t", "m")), [])

    def test_a_message_goes_to_each_address(self):
        target = {**DEFAULTS["notify"], "ntfy_url": self.base + "/ok", "webhook_url": self.base + "/ok"}
        results = asyncio.run(notify.send(target, "Check on the room", "Hello", urgent=True))
        self.assertEqual(results, [("ntfy", None), ("webhook", None)])
        self.assertEqual(Receiver.seen[0], ("Check on the room", "urgent", b"Hello"))
        self.assertEqual(json.loads(Receiver.seen[1][2])["title"], "Check on the room")

    def test_a_room_name_in_any_language_can_be_sent(self):
        target = {**DEFAULTS["notify"], "ntfy_url": self.base + "/ok"}
        results = asyncio.run(notify.send(target, "请查看 412 房间", "Hello"))
        self.assertEqual(results, [("ntfy", None)])
        self.assertTrue(Receiver.seen[0][0].startswith("=?UTF-8?B?"))

    def test_a_failure_is_reported_not_raised(self):
        results = asyncio.run(notify.send({**DEFAULTS["notify"], "ntfy_url": self.base + "/fail"}, "t", "m"))
        self.assertIsNotNone(results[0][1])


class HubServices(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.folder.name), simulate=True))
        self.client = TestClient(create_app(self.hub), base_url="http://127.0.0.1")
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.folder.cleanup()

    def test_settings_round_trip_through_the_api(self):
        self.assertEqual(self.client.get("/api/settings").json()["room_name"], DEFAULTS["room_name"])
        changed = self.client.put("/api/settings", json={"room_name": "Room 412", "care": {"check_s": 30}}).json()
        self.assertEqual(changed["room_name"], "Room 412")
        self.assertEqual(self.hub.settings["care"]["check_s"], 30)

    def test_the_waits_after_a_fall_cannot_be_set_far_out(self):
        """B-053: settable to 24 h, a slip left someone on the floor unreported for a day."""
        self.assertEqual(self.client.put("/api/settings", json={"care": {"abrupt_alert_s": 86_400}}).status_code, 422)
        self.assertEqual(self.client.put("/api/settings", json={"care": {"abrupt_check_s": 600}}).status_code, 422)
        self.assertEqual(self.client.put("/api/settings", json={"care": {"abrupt_check_s": 60, "abrupt_alert_s": 300}}).status_code, 200)

    def test_heard_down_is_on_and_can_be_turned_off_through_the_api(self):
        self.assertTrue(self.client.get("/api/settings").json()["tracking"]["heard_down"], "on from the start (B-008)")
        self.assertEqual(self.client.put("/api/settings", json={"tracking": {"heard_down": False}}).status_code, 200)
        self.assertFalse(self.hub.settings["tracking"]["heard_down"])
        self.assertFalse(self.hub.settings["tracking"]["learned"])
        self.assertEqual(self.client.put("/api/settings", json={"tracking": {"heard_down": "yes please"}}).status_code, 422)

    def test_a_value_of_the_wrong_type_is_kept_as_the_models_read_it(self):
        """Backend review, 11/21: "900" was saved as a string and every timed check failed on it; 60.0 for a brightness
        was saved and then failed; "false" was saved as a string that reads as true."""
        changed = self.client.put("/api/settings", json={"care": {"check_s": "900", "enabled": "false"},
                                                         "lights": {"scene": {"brightness": 60.0}}})
        self.assertEqual(changed.status_code, 200)
        self.assertEqual((self.hub.settings["care"]["check_s"], type(self.hub.settings["care"]["check_s"])), (900, int))
        self.assertIs(self.hub.settings["care"]["enabled"], False)
        self.assertIs(type(self.hub.settings["lights"]["scene"]["brightness"]), int)
        self.assertEqual(Settings(self.hub.settings.path)["care"]["check_s"], 900)

    def test_bad_settings_are_refused(self):
        for change in ({"care": {"check_s": 0}}, {"care": {"check_s": 90, "alert_s": 30}}, {"night_path": {"from": "25:00"}},
                       {"night_path": {"brightness": 400}}, {"notify": {"ntfy_url": "ftp://x"}}):
            self.assertEqual(self.client.put("/api/settings", json=change).status_code, 422, change)

    def test_turning_care_off_ends_a_concern(self):
        care = self.hub.states["sim"].care
        care.watches[1] = Watch(0, 0, 0)
        care.watches[1].stage = "check"
        self.client.put("/api/settings", json={"care": {"enabled": False}})
        self.assertIsNone(care.snapshot(1000))

    def test_a_snapshot_reports_care_and_services(self):
        gateway = self.client.get("/api/state").json()["gateways"][0]
        self.assertIsNone(gateway["care"])
        self.assertFalse(gateway["services"]["light"]["on"])

    def test_practice_actions_only_work_on_the_built_in_gateway(self):
        self.assertEqual(self.client.post("/api/sim/act", json={"action": "wave"}).status_code, 202)
        self.assertEqual(self.client.post("/api/sim/act", json={"action": "dance"}).status_code, 422)

    def test_practice_offers_the_next_version_and_starts(self):
        images = self.client.get("/api/updates/sim/images").json()
        self.assertEqual(images[0]["name"], "practice")
        self.assertEqual(self.client.post("/api/updates/start", json={"gateway": "nope", "image": "practice"}).status_code, 404)

    def test_an_update_needs_a_connected_gateway(self):
        response = self.client.post("/api/updates/start", json={"gateway": "sim", "image": "practice"})
        self.assertIn(response.status_code, (202, 409))

    def test_the_self_check_names_what_to_fix(self):
        checks = self.client.get("/api/check").json()
        gateway = next(c for c in checks if c["name"] == "A real gateway is set up")
        self.assertFalse(gateway["good"])
        self.assertTrue(gateway["fix"])

    def test_insights_are_served_and_a_bad_day_is_refused(self):
        self.assertIn("hours", self.client.get("/api/insights").json())
        self.assertEqual(self.client.get("/api/insights?day=nonsense").status_code, 422)

    def test_pausing_sensing_says_so_and_stops_records(self):
        self.client.put("/api/settings", json={"privacy": {"paused": True}})
        self.assertTrue(self.client.get("/api/state").json()["paused"])


if __name__ == "__main__":
    unittest.main()
