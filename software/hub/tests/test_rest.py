"""Beds and sofas (rest.py): the user's rules of 11/10, on made-up days and nights. Time here is minutes since a midnight,
so the clock and the minute of the day agree."""
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.rest import RestProfile, RestWatch
from s2i_hub.settings import DEFAULTS, merged
from s2i_hub.state import GatewayState
from s2i_hub import protocol

MIN_MS = 60_000
DAY0 = 1440 * MIN_MS       # a midnight
BED = {"zone": "bed", "name": "Bed", "kind": "bed"}
SOFA = {"zone": "sofa", "name": "Sofa", "kind": "sofa"}


def at(hour, minute=0, day=0):
    return DAY0 + (day * 1440 + hour * 60 + minute) * MIN_MS


def minute_of(t_ms):
    return (t_ms // MIN_MS) % 1440


def settings(night_on=True, **rest):
    return merged(DEFAULTS, {"rest": rest, "routines": {"night_on": night_on}})


def entered(place, track=1):
    return "zone.entered", {**place, "track": track}


def left(place, track=1, lost=False):
    return "zone.left", {**place, "track": track, "lost": lost, "stayed_ms": 0}


def person(track=1, x=0.0, y=2.0):
    return {"id": track, "x_mm": round(x * 1000), "y_mm": round(y * 1000)}


def kinds(notes):
    return [kind for kind, _ in notes]


def rules(notes):
    return [(kind, detail.get("rule")) for kind, detail in notes if kind.startswith("care.")]


class Day:
    """Frames every step_s, the person still unless told otherwise."""

    def __init__(self, watch, dropped_at=lambda track: None, points_in=lambda zone: None):
        self.watch = watch
        self.dropped_at = dropped_at
        self.points_in = points_in

    def run(self, start_ms, end_ms, step_s=10, targets=(person(),), moving_every_s=None, notes_first=()):
        out = []
        first = list(notes_first)
        t = start_ms
        while t < end_ms:
            moving = moving_every_s is not None and (t - start_ms) % (moving_every_s * 1000) < step_s * 1000
            motions = {target["id"]: {"track": target["id"], "toward": 3 if moving else 0, "away": 0} for target in targets}
            out += self.watch.frame(list(targets), motions, first, t, minute_of(t), self.dropped_at, self.points_in)
            first = []
            t += step_s * 1000
        return out


class StaleStays(unittest.TestCase):
    """Fourth review, 11/21: stays outlived the areas they were in, and the time the rules were off."""

    def test_a_sofa_redrawn_as_a_chair_ends_the_stay_and_its_question(self):
        watch = RestWatch(settings())
        day = Day(watch)
        notes = day.run(at(13), at(13, 31), notes_first=[entered(SOFA)])
        self.assertEqual(rules(notes)[-1], ("care.check", "still"))
        cleared = watch.layout([{"id": "sofa", "name": "Sofa", "kind": "seat"}], at(13, 31))
        self.assertEqual([(kind, detail["reason"]) for kind, detail in cleared], [("care.cleared", "area_gone")])
        self.assertEqual(watch.stays, {})
        self.assertEqual(watch.layout([{"id": "bed", "name": "Bed", "kind": "bed"}], at(13, 32)), [])

    def test_a_stay_from_before_the_rules_were_turned_off_is_gone_when_they_come_back_on(self):
        rules_on = settings()
        watch = RestWatch(rules_on)
        Day(watch).run(at(13), at(13, 5), notes_first=[entered(SOFA)])
        self.assertTrue(watch.stays)
        rules_on["rest"]["enabled"] = False
        Day(watch).run(at(13, 5), at(13, 6), targets=())
        rules_on["rest"]["enabled"] = True
        self.assertEqual(rules(Day(watch).run(at(14, 5), at(14, 40), targets=())), [])


class Sleep(unittest.TestCase):
    def test_a_night_in_bed_is_asked_about_after_eight_and_a_half_hours(self):
        day = Day(RestWatch(settings()))
        self.assertEqual(rules(day.run(at(23), at(7, 29, 1), notes_first=[entered(BED)])), [])
        notes = day.run(at(7, 29, 1), at(7, 45, 1))
        self.assertEqual(rules(notes), [("care.check", "sleep"), ("care.alert", "sleep")])
        asked, told = (detail for kind, detail in notes if kind in ("care.check", "care.alert"))
        self.assertEqual((asked["still_s"] // 60, told["still_s"] // 60), (8 * 60 + 30, 8 * 60 + 40))

    def test_going_to_bed_before_the_night_begins_counts_from_then(self):
        day = Day(RestWatch(settings()))
        day.run(at(20, 30), at(21, 5), notes_first=[entered(BED)], moving_every_s=300)
        self.assertEqual(rules(day.run(at(21, 5), at(4, 59, 1), moving_every_s=300)), [])
        self.assertEqual(rules(day.run(at(4, 59, 1), at(5, 1, 1), moving_every_s=300)), [("care.check", "sleep")])

    def test_without_their_agreement_nights_are_not_asked_about(self):
        day = Day(RestWatch(settings(night_on=False)))
        self.assertEqual(rules(day.run(at(23), at(8, 59, 1), notes_first=[entered(BED)])), [])

    def test_a_track_lost_in_bed_is_them_still_there(self):
        """Asleep under a blanket the radar may see nobody at all."""
        day = Day(RestWatch(settings()))
        day.run(at(23), at(23, 1), notes_first=[entered(BED)])
        day.run(at(23, 1), at(23, 2), notes_first=[left(BED, lost=True)], targets=())
        self.assertEqual(rules(day.run(at(23, 2), at(7, 31, 1), targets=())), [("care.check", "sleep")])

    def test_a_track_lost_in_bed_with_points_still_there_is_them_still_there(self):
        """A body there, however still, gives the radar a point now and then: that keeps the stay."""
        day = Day(RestWatch(settings()), points_in=lambda zone: 1)
        day.run(at(23), at(23, 1), notes_first=[entered(BED)])
        day.run(at(23, 1), at(23, 2), notes_first=[left(BED, lost=True)], targets=())
        self.assertEqual(rules(day.run(at(23, 2), at(7, 31, 1), targets=())), [("care.check", "sleep")])

    def test_lost_on_the_sofa_with_no_point_there_is_someone_gone(self):
        """The user, 11/21: out at 16:53, the radar's last sight of them inside the sofa area, no point there from 16:53:20,
        and they were asked about at 17:23 and staff told at 17:28."""
        points = {"now": 0}
        watch = RestWatch(settings())
        day = Day(watch, points_in=lambda zone: points["now"])
        day.run(at(16, 40), at(16, 53), notes_first=[entered(SOFA)], moving_every_s=60)
        points["now"] = 0
        notes = day.run(at(16, 53), at(17, 40), notes_first=[left(SOFA, lost=True)], targets=())
        self.assertEqual(rules(notes), [], "never asked")
        self.assertEqual(watch.stays, {})

    def test_no_point_for_a_moment_is_not_empty(self):
        """A still sitter's points come and go: a minute without, then one, keeps the stay."""
        seen = iter([0] * 6 + [2] + [0] * 6 + [1] + [0] * 10_000)
        watch = RestWatch(settings())
        day = Day(watch, points_in=lambda zone: next(seen))
        day.run(at(13), at(13, 1), notes_first=[entered(SOFA)])
        day.run(at(13, 1), at(13, 3) + 30_000, notes_first=[left(SOFA, lost=True)], targets=())
        self.assertIn("sofa", watch.stays, "two and a half minutes, never two of them without a point")

    def test_an_asked_question_is_not_ended_by_an_area_that_looks_empty(self):
        """Review of 11/23 (B-026): someone still under a duvet gives no point for minutes, and the question, or the alert
        staff had been sent, ended by itself as "left_unseen"."""
        points = {"now": 1}
        watch = RestWatch(settings())
        day = Day(watch, points_in=lambda zone: points["now"])
        day.run(at(13), at(13, 1), notes_first=[entered(SOFA)])
        notes = day.run(at(13, 1), at(13, 32), notes_first=[left(SOFA, lost=True)], targets=())
        self.assertEqual(rules(notes), [("care.check", "still")])
        points["now"] = 0
        notes = day.run(at(13, 32), at(13, 50), targets=())
        self.assertNotIn("care.cleared", kinds(notes))
        self.assertIn(("care.alert", "still"), rules(notes))

    def test_an_area_that_looks_empty_still_ends_a_stay_nobody_was_asked_about(self):
        points = {"now": 0}
        watch = RestWatch(settings())
        day = Day(watch, points_in=lambda zone: points["now"])
        day.run(at(13), at(13, 1), notes_first=[entered(SOFA)])
        day.run(at(13, 1), at(13, 5), notes_first=[left(SOFA, lost=True)], targets=())
        self.assertEqual(watch.stays, {})

    def test_without_a_point_cloud_a_lost_track_is_still_kept(self):
        day = Day(RestWatch(settings()), points_in=lambda zone: None)
        day.run(at(13), at(13, 1), notes_first=[entered(SOFA)])
        notes = day.run(at(13, 1), at(13, 32), notes_first=[left(SOFA, lost=True)], targets=())
        self.assertEqual(rules(notes), [("care.check", "still")])

    def test_sliding_off_the_edge_and_back_is_the_same_night(self):
        day = Day(RestWatch(settings()))
        day.run(at(23), at(2, 0, 1), notes_first=[entered(BED)])
        day.run(at(2, 0, 1), at(2, 1, 1), notes_first=[left(BED)], targets=())
        day.run(at(2, 1, 1), at(2, 2, 1), notes_first=[entered(BED, track=2)], targets=(person(2),))
        self.assertEqual(rules(day.run(at(2, 2, 1), at(7, 31, 1), targets=(person(2),))), [("care.check", "sleep")])

    def test_getting_up_ends_the_night(self):
        day = Day(RestWatch(settings()))
        day.run(at(23), at(3, 0, 1), notes_first=[entered(BED)])
        notes = day.run(at(3, 0, 1), at(8, 0, 1), notes_first=[left(BED)], targets=())
        self.assertEqual(rules(notes), [])
        self.assertEqual(day.watch.stays, {})

    def test_moving_answers_it_and_it_is_not_asked_again_that_night(self):
        day = Day(RestWatch(settings()))
        day.run(at(23), at(7, 31, 1), notes_first=[entered(BED)])
        notes = day.run(at(7, 31, 1), at(7, 32, 1), moving_every_s=60)
        self.assertEqual([(kind, detail["reason"]) for kind, detail in notes], [("care.cleared", "moving")])
        self.assertEqual(rules(day.run(at(7, 32, 1), at(8, 59, 1))), [])

    def test_sitting_up_in_bed_is_no_answer(self):
        """In bed, sitting reads the same as lying; only the place and moving count."""
        day = Day(RestWatch(settings()))
        notes = day.run(at(23), at(7, 41, 1), notes_first=[entered(BED)])
        self.assertEqual(rules(notes)[-1], ("care.alert", "sleep"))


class Sofa(unittest.TestCase):
    def test_ninety_minutes_is_a_reminder_and_another_every_thirty(self):
        day = Day(RestWatch(settings()))
        notes = day.run(at(13), at(15, 5), notes_first=[entered(SOFA)], moving_every_s=600)
        reminded = [detail["still_s"] // 60 for kind, detail in notes if kind == "care.remind"]
        self.assertEqual(reminded, [90, 120])
        self.assertNotIn("care.alert", kinds(notes))

    def test_moving_on_the_sofa_is_not_getting_up(self):
        day = Day(RestWatch(settings()))
        day.run(at(13), at(14, 31), notes_first=[entered(SOFA)], moving_every_s=60)
        self.assertEqual(day.watch.snapshot(at(14, 31))["rule"], "sofa")

    def test_getting_up_ends_the_reminder(self):
        day = Day(RestWatch(settings()))
        day.run(at(13), at(14, 31), notes_first=[entered(SOFA)], moving_every_s=600)
        notes = day.run(at(14, 31), at(14, 35), notes_first=[left(SOFA)], targets=())
        self.assertEqual([(kind, detail["reason"]) for kind, detail in notes], [("care.cleared", "got_up")])
        self.assertIsNone(day.watch.snapshot(at(14, 35)))

    def test_an_answer_puts_the_next_reminder_thirty_minutes_off(self):
        watch = RestWatch(settings())
        day = Day(watch)
        day.run(at(13), at(14, 31), notes_first=[entered(SOFA)], moving_every_s=600)
        self.assertEqual(rules(watch.acknowledge(at(14, 31))), [("care.cleared", "sofa")])
        notes = day.run(at(14, 31), at(15, 2), moving_every_s=600)
        self.assertEqual([detail["still_s"] // 60 for kind, detail in notes if kind == "care.remind"], [121])   # 30 min after the answer


class Sudden(unittest.TestCase):
    def dropped(self, when):
        return lambda track: when

    def test_going_down_suddenly_and_not_moving_is_asked_in_20_s_and_told_5_min_after(self):
        day = Day(RestWatch(settings()), self.dropped(at(14)))
        notes = day.run(at(14), at(14, 6), step_s=1, notes_first=[entered(BED)])
        self.assertEqual(rules(notes), [("care.check", "sudden"), ("care.alert", "sudden")])
        asked = next(detail for kind, detail in notes if kind == "care.check")
        self.assertEqual(asked["still_s"], 20)

    def test_a_gap_in_the_frames_does_not_put_the_alert_off(self):
        """Review of 11/23 (B-022): asked at 20 s, a 3 s Wi-Fi gap deleted the question; the stay came back as a fresh
        30 min of stillness, and staff were told at 35 min instead of 5."""
        watch = RestWatch(settings())
        day = Day(watch, self.dropped(at(14)))
        notes = day.run(at(14), at(14) + 30_000, step_s=1, notes_first=[entered(BED)])
        self.assertEqual(rules(notes), [("care.check", "sudden")])
        self.assertEqual(rules(watch.no_data()), [])
        told = []
        for second in range(30, 400):
            told += watch.tick(at(14) + second * 1000, minute_of(at(14) + second * 1000), None, reporting=False)
        self.assertEqual(rules(told), [("care.alert", "sudden")])

    def test_moving_after_the_drop_is_lying_down_as_usual(self):
        day = Day(RestWatch(settings()), self.dropped(at(14)))
        day.run(at(14), at(14, 0) + 10_000, step_s=1, notes_first=[entered(BED)])
        day.run(at(14) + 10_000, at(14) + 11_000, step_s=1, moving_every_s=1)
        self.assertEqual(rules(day.run(at(14) + 11_000, at(14, 20), step_s=1)), [])

    def test_a_drop_at_night_is_not_asked_about_at_once(self):
        day = Day(RestWatch(settings()), self.dropped(at(23)))
        self.assertEqual(rules(day.run(at(23), at(23, 10), step_s=1, notes_first=[entered(BED)])), [])

    def test_a_drop_that_came_well_before_arriving_says_nothing(self):
        day = Day(RestWatch(settings()), self.dropped(at(13, 50)))
        self.assertEqual(rules(day.run(at(14), at(14, 5), step_s=1, notes_first=[entered(SOFA)])), [])


class StillByDay(unittest.TestCase):
    def test_thirty_still_minutes_are_asked_about_and_staff_told_five_after(self):
        day = Day(RestWatch(settings()))
        self.assertEqual(rules(day.run(at(14), at(14, 29), notes_first=[entered(BED)])), [])
        notes = day.run(at(14, 29), at(14, 40))
        self.assertEqual(rules(notes), [("care.check", "still"), ("care.alert", "still")])

    def test_a_nap_on_the_sofa_too(self):
        day = Day(RestWatch(settings()))
        self.assertEqual(rules(day.run(at(14), at(14, 31), notes_first=[entered(SOFA)])), [("care.check", "still")])

    def test_two_fast_points_are_moving_and_one_is_not(self):
        watch = RestWatch(settings())
        watch.frame([person()], {}, [entered(BED)], at(14), minute_of(at(14)))
        for t in range(at(14), at(14, 29), 10_000):
            watch.frame([person()], {1: {"toward": 1, "away": 0}}, [], t, minute_of(t))
        self.assertEqual(rules(watch.frame([person()], {}, [], at(14, 31), minute_of(at(14, 31)))), [("care.check", "still")])
        watch = RestWatch(settings())
        watch.frame([person()], {}, [entered(BED)], at(14), minute_of(at(14)))
        for t in range(at(14), at(14, 29), 10_000):
            watch.frame([person()], {1: {"toward": 1, "away": 1}}, [], t, minute_of(t))
        self.assertEqual(rules(watch.frame([person()], {}, [], at(14, 31), minute_of(at(14, 31)))), [])

    def test_turning_over_across_the_bed_is_moving(self):
        watch = RestWatch(settings())
        watch.frame([person(x=0)], {}, [entered(BED)], at(14), minute_of(at(14)))
        watch.frame([person(x=0)], {}, [], at(14, 1), minute_of(at(14, 1)))
        watch.frame([person(x=.6)], {}, [], at(14, 20), minute_of(at(14, 20)))
        self.assertEqual(rules(watch.frame([person(x=.6)], {}, [], at(14, 45), minute_of(at(14, 45)))), [])

    def test_a_night_in_bed_is_watched_this_way_from_when_the_day_begins(self):
        day = Day(RestWatch(settings()))
        self.assertEqual(rules(day.run(at(2), at(9, 29), notes_first=[entered(BED)])), [])   # 8.5 h from 2:00 is 10:30
        notes = day.run(at(9, 29), at(9, 31))
        self.assertEqual(rules(notes), [("care.check", "still")])
        self.assertEqual(next(detail for kind, detail in notes if kind == "care.check")["still_s"] // 60, 7 * 60 + 30)   # true since 2:00

    def test_still_at_night_is_sleep(self):
        day = Day(RestWatch(settings(night_on=False)))
        self.assertEqual(rules(day.run(at(22), at(8, 59), notes_first=[entered(BED)])), [])


class Answers(unittest.TestCase):
    def asked(self):
        watch = RestWatch(settings())
        Day(watch).run(at(14), at(14, 31), notes_first=[entered(BED)])
        return watch

    def test_a_wave_answers(self):
        watch = self.asked()
        self.assertEqual([(kind, detail["reason"]) for kind, detail in watch.waved(1, at(14, 31))], [("care.cleared", "waved")])

    def test_a_wave_from_someone_else_does_not(self):
        self.assertEqual(self.asked().waved(7, at(14, 31)), [])

    def test_once_staff_are_told_a_wave_is_passed_on_and_the_concern_stays(self):
        watch = self.asked()
        Day(watch).run(at(14, 31), at(14, 37))
        self.assertEqual(kinds(watch.waved(1, at(14, 37))), ["care.waved"])
        self.assertEqual(watch.snapshot(at(14, 37))["stage"], "alert")

    def test_they_are_ok_answers_and_the_wait_starts_again(self):
        watch = self.asked()
        self.assertEqual(kinds(watch.acknowledge(at(14, 32))), ["care.cleared"])
        self.assertEqual(rules(Day(watch).run(at(14, 32), at(15, 1))), [])
        self.assertEqual(rules(Day(watch).run(at(15, 1), at(15, 3))), [("care.check", "still")])

    def test_turning_it_off_ends_every_concern(self):
        values = settings()
        watch = RestWatch(values)
        Day(watch).run(at(14), at(14, 31), notes_first=[entered(BED)])
        values["rest"]["enabled"] = False
        self.assertEqual(watch.frame([person()], {}, [], at(14, 32), minute_of(at(14, 32))), [])

    def test_an_alert_outlasts_a_gap_in_frames(self):
        """Seventh review: a Wi-Fi blip ended the siren and the red light with someone still in bed."""
        watch = self.asked()
        Day(watch).run(at(14, 31), at(14, 37))
        self.assertEqual(watch.snapshot(at(14, 37))["stage"], "alert")
        self.assertEqual(watch.no_data(), [])
        self.assertEqual(watch.snapshot(at(14, 38))["stage"], "alert")
        day = Day(watch)   # frames again: them on a new track, and then walking out
        self.assertEqual(rules(day.run(at(14, 38), at(14, 39), notes_first=[entered(BED, track=5)], targets=(person(5),))), [])
        notes = day.run(at(14, 39), at(14, 43), notes_first=[left(BED, track=5)], targets=())
        self.assertEqual(rules(notes), [("care.cleared", "still")])

    def test_an_alert_through_a_gap_ends_when_someone_says_they_are_ok(self):
        watch = self.asked()
        Day(watch).run(at(14, 31), at(14, 37))
        watch.no_data()
        self.assertEqual(kinds(watch.acknowledge(at(14, 38))), ["care.cleared"])

    def test_frames_stopping_ends_it_unresolved(self):
        watch = self.asked()
        self.assertEqual(kinds(watch.no_data()), ["care.unknown"])
        self.assertIsNone(watch.snapshot(at(14, 32)))


class UpAtNight(unittest.TestCase):
    def tick(self, watch, start_ms, end_ms, up_ms, back=None):
        return [note for t in range(start_ms, end_ms, MIN_MS) for note in watch.tick(t, minute_of(t), up_ms, back=back)]

    def test_a_getting_up_is_known_by_its_number_not_its_moment(self):
        """Review of P3K: a replay's clock went back, and someone else got up at the very moment the first one had: back
        for certain, they ended the question about the first."""
        watch = RestWatch(settings())
        notes = [n for t in range(at(2), at(2, 31), MIN_MS) for n in watch.tick(t, minute_of(t), at(2), up_id=1)]
        self.assertEqual(rules(notes), [("care.check", "night")])
        notes = watch.tick(at(2, 31), minute_of(at(2, 31)), at(2), back=(2, at(2, 31)), up_id=2)
        self.assertNotIn("care.cleared", kinds(notes), "the second, at the same moment, back")
        notes = watch.tick(at(2, 32), minute_of(at(2, 32)), None, back=(1, at(2, 32)), up_id=None)
        self.assertEqual([(kind, detail["reason"]) for kind, detail in notes], [("care.cleared", "back_in_bed")])

    def test_routines_number_each_getting_up_even_at_the_same_moment(self):
        from s2i_hub.routines import Routines
        routines = Routines(settings())
        ids = []
        for _ in range(2):   # the clock gone back between them
            routines.note(*entered(BED), at(1), minute_of(at(1)))
            routines.note(*left(BED), at(2), minute_of(at(2)))
            ids.append(routines.up_id)
        self.assertEqual(len(set(ids)), 2, ids)
        self.assertNotIn(None, ids)

    def test_up_and_not_back_is_asked_and_staff_told_ten_minutes_later(self):
        watch = RestWatch(settings())
        notes = self.tick(watch, at(2), at(2, 45), at(2))
        self.assertEqual(rules(notes), [("care.check", "night"), ("care.alert", "night")])
        self.assertEqual([detail["still_s"] // 60 for _, detail in notes], [30, 40])

    def test_back_in_bed_ends_it(self):
        watch = RestWatch(settings())
        self.tick(watch, at(2), at(2, 35), at(2))
        notes = watch.tick(at(2, 35), minute_of(at(2, 35)), None, back=(at(2), at(2, 35)))   # Routines: back for certain
        self.assertEqual([(kind, detail["reason"]) for kind, detail in notes], [("care.cleared", "back_in_bed")])

    def test_back_for_certain_from_another_getting_up_does_not_end_it(self):
        """Review P3J: someone else up after the first, back in bed for certain, ended the question about the first."""
        watch = RestWatch(settings())
        self.assertEqual(rules(self.tick(watch, at(2), at(2, 31), at(2))), [("care.check", "night")])
        notes = self.tick(watch, at(2, 31), at(2, 45), None, back=(at(2, 20), at(2, 31)))
        self.assertEqual(rules(notes), [("care.alert", "night")])
        notes = watch.tick(at(2, 45), minute_of(at(2, 45)), None, back=(at(2), at(2, 45)))
        self.assertEqual([(kind, detail["reason"]) for kind, detail in notes], [("care.cleared", "back_in_bed")])

    def test_not_counted_up_any_more_is_not_back_in_bed(self):
        """Review P3I: Routines taking them back in bed when it was not certain ended the timing before the question was
        asked, and it never was. Only back for certain ends it."""
        watch = RestWatch(settings())
        self.tick(watch, at(2), at(2, 20), at(2))
        notes = self.tick(watch, at(2, 20), at(2, 45), None)
        self.assertEqual(rules(notes), [("care.check", "night"), ("care.alert", "night")])

    def test_another_getting_up_does_not_take_the_place_of_a_question_not_done(self):
        """Review P3I: a later getting up, with the question about the first still waiting for its alert, began the
        timing again, and staff were never told."""
        watch = RestWatch(settings())
        self.assertEqual(rules(self.tick(watch, at(2), at(2, 31), at(2))), [("care.check", "night")])
        notes = self.tick(watch, at(2, 31), at(2, 45), at(2, 31))   # someone else up from the bed, after
        self.assertIn(("care.alert", "night"), rules(notes), "the first question to its alert on time")
        self.assertEqual(watch.up["since_ms"], at(2))

    def test_a_wave_answers(self):
        watch = RestWatch(settings())
        self.tick(watch, at(2), at(2, 35), at(2))
        self.assertEqual([detail["reason"] for _, detail in watch.waved(3, at(2, 35))], ["waved"])
        self.assertEqual(self.tick(watch, at(2, 35), at(3, 30), at(2)), [])

    def test_an_alert_outlasts_a_gap_in_frames(self):
        """Eighth review: 2 s of Wi-Fi trouble told staff it had ended ("back_in_bed") with them still up."""
        watch = RestWatch(settings())
        self.assertIn(("care.alert", "night"), rules(self.tick(watch, at(2), at(2, 41), at(2))))
        self.assertEqual(watch.tick(at(2, 41), minute_of(at(2, 41)), None, reporting=False), [])
        self.assertEqual(watch.no_data(), [])
        self.assertEqual(watch.tick(at(2, 42), minute_of(at(2, 42)), None), [], "frames back, Routines has forgotten")
        self.assertEqual(watch.snapshot(at(2, 42))["stage"], "alert")
        self.assertEqual(watch.frame([person()], {}, [entered(BED)], at(2, 45), minute_of(at(2, 45))), [],
                         "anyone into the bed is not them back: Routines says when it is (review P3H)")
        notes = watch.tick(at(2, 50), minute_of(at(2, 50)), None, back=(at(2), at(2, 50)))   # Routines: back under their own track
        self.assertEqual([(kind, detail["reason"]) for kind, detail in notes], [("care.cleared", "back_in_bed")])

    def test_the_question_outlasts_a_gap_and_staff_are_told_on_time(self):
        """Ninth review: a 3 s gap turned the question into care.unknown, and nothing ever asked again."""
        watch = RestWatch(settings())
        self.assertEqual(rules(self.tick(watch, at(2), at(2, 31), at(2))), [("care.check", "night")])
        self.assertEqual(watch.tick(at(2, 31), minute_of(at(2, 31)), None, reporting=False), [])
        self.assertEqual(watch.no_data(), [])
        self.assertEqual(rules(self.tick(watch, at(2, 32), at(2, 41), None)), [("care.alert", "night")])

    def test_an_alert_kept_through_a_gap_ends_in_the_morning_or_when_someone_says_ok(self):
        watch = RestWatch(settings())
        self.tick(watch, at(2), at(2, 41), at(2))
        watch.tick(at(2, 41), minute_of(at(2, 41)), None, reporting=False)
        self.assertEqual(kinds(watch.acknowledge(at(2, 45))), ["care.cleared"])
        watch = RestWatch(settings())
        self.tick(watch, at(2), at(2, 41), at(2))
        watch.tick(at(2, 41), minute_of(at(2, 41)), None, reporting=False)
        notes = watch.tick(at(9), minute_of(at(9)), None)
        self.assertEqual([detail["reason"] for _, detail in notes], ["morning"])

    def test_getting_up_after_the_wake_up_time_is_the_morning(self):
        """The user, 11/24 (B-039): the night lasts till 09:00 for the beds, and getting up at 07:30 was asked about as
        up at night. From the wake-up time, 07:00 unless set otherwise, it is the morning."""
        from s2i_hub.routines import Routines
        for wake_at, counted in (("07:00", False), ("08:00", True)):
            values = merged(settings(), {"routines": {"wake_at": wake_at}})
            routines = Routines(values)
            routines.note(*entered(BED), at(6), minute_of(at(6)))
            routines.note(*left(BED), at(7, 30), minute_of(at(7, 30)))
            self.assertEqual(routines.up_ms is not None, counted, wake_at)

    def test_a_question_about_someone_up_ends_at_the_wake_up_time(self):
        watch = RestWatch(settings())
        self.assertEqual(rules(self.tick(watch, at(6), at(6, 31), at(6))), [("care.check", "night")])
        notes = self.tick(watch, at(6, 31), at(7, 1), at(6))
        self.assertEqual([(kind, detail.get("reason")) for kind, detail in notes if kind == "care.cleared"],
                         [("care.cleared", "morning")])

    def test_without_their_agreement_nothing(self):
        self.assertEqual(self.tick(RestWatch(settings(night_on=False)), at(2), at(3), at(2)), [])

    BED_A = {"zone": "bed-a", "name": "Bed A", "kind": "bed"}
    BED_B = {"zone": "bed-b", "name": "Bed B", "kind": "bed"}

    def up_from_bed_a(self):
        """Someone settled in Bed A gets up at 02:00 and is asked at 02:30, as Routines and RestWatch go in the Hub."""
        from s2i_hub.routines import Routines
        values = settings()
        routines, watch = Routines(values), RestWatch(values)
        routines.note(*entered(self.BED_A), at(1), minute_of(at(1)))
        routines.note(*left(self.BED_A), at(2), minute_of(at(2)))
        self.assertEqual(routines.up_ms, at(2))
        notes = self.both(routines, watch, at(2), at(2, 31))
        self.assertEqual(rules(notes), [("care.check", "night")])
        return routines, watch

    def both(self, routines, watch, start_ms, end_ms, step_ms=10_000):
        notes = []
        for t in range(start_ms, end_ms, step_ms):
            notes += routines.tick(t, minute_of(t), {"state": "occupied", "since_ms": t})
            back = {"back": routines.back, "up_id": routines.up_id} if hasattr(routines, "up_id") else {}
            notes += watch.tick(t, minute_of(t), routines.up_ms, True, **back)
        return notes

    def test_another_bed_out_of_sight_does_not_end_the_question(self):
        """Review P3E: Bed B unknown for a minute, frames coming, forgot who was up from Bed A: the question was ended
        as "back_in_bed", and staff were never told."""
        routines, watch = self.up_from_bed_a()
        routines.note("zone.state", {**self.BED_B, "state": "unknown"}, at(2, 31), minute_of(at(2, 31)))
        notes = self.both(routines, watch, at(2, 31), at(2, 45))
        self.assertNotIn("care.cleared", kinds(notes))
        self.assertIn(("care.alert", "night"), rules(notes), "staff told on time")
        self.assertEqual(routines.up_ms, at(2), "Bed B said nothing of who was up from Bed A")

    def test_their_own_bed_out_of_sight_is_not_them_back_in_it(self):
        """Bed A itself unknown for a minute, frames coming: who was up is forgotten, and that is not back in bed. The
        question goes on to its alert; someone into the bed after is not known to be them (review P3H), and it ends
        when someone says they are OK."""
        routines, watch = self.up_from_bed_a()
        routines.note("zone.state", {**self.BED_A, "state": "unknown"}, at(2, 31), minute_of(at(2, 31)))
        notes = self.both(routines, watch, at(2, 31), at(2, 45))
        self.assertIsNone(routines.up_ms, "forgotten after the minute")
        self.assertNotIn("care.cleared", kinds(notes))
        self.assertIn(("care.alert", "night"), rules(notes))
        routines.note(*entered(self.BED_A), at(2, 50), minute_of(at(2, 50)))
        self.assertTrue(routines.up_lost, "lost before: whoever went into the bed is not known to be them")
        self.assertNotIn("care.cleared", kinds(self.both(routines, watch, at(2, 50), at(2, 55))))
        self.assertEqual([detail["reason"] for _, detail in watch.acknowledge(at(2, 55))], ["acknowledged"])


class Learning(unittest.TestCase):
    def test_after_seven_of_them_the_wait_is_their_own(self):
        watch = RestWatch(settings())
        for _ in range(6):
            watch.profile.add("sleep", (7 * 60 + 50) * MIN_MS)
        self.assertEqual(watch.limit_s("sleep"), (30_600, False))
        watch.profile.add("sleep", (7 * 60 + 50) * MIN_MS)
        self.assertEqual(watch.limit_s("sleep"), ((7 * 60 + 50) * 60 + 1800, True))

    def test_it_stays_between_the_shortest_and_longest_allowed(self):
        watch = RestWatch(settings())
        for _ in range(7):
            watch.profile.add("sleep", 11 * 60 * MIN_MS)
            watch.profile.add("still", 2 * MIN_MS)
        self.assertEqual(watch.limit_s("sleep"), (32_400, True))
        self.assertEqual(watch.limit_s("still"), (1800, True))

    def test_learning_off_keeps_the_settings(self):
        watch = RestWatch(settings(learn=False))
        for _ in range(9):
            watch.profile.add("sleep", 8 * 60 * MIN_MS)
        self.assertEqual(watch.limit_s("sleep"), (30_600, False))

    def test_nights_in_bed_are_learned_from_and_the_change_is_noted(self):
        watch = RestWatch(settings())
        day = Day(watch)
        learned = []
        for night in range(7):
            day.run(at(23, 0, night), at(6, 29, night + 1), step_s=60, notes_first=[entered(BED)], moving_every_s=1200)
            learned += [detail for kind, detail in day.run(at(6, 29, night + 1), at(6, 32, night + 1), step_s=60, notes_first=[left(BED)], targets=())
                        if kind == "rest.learned"]
        self.assertEqual(len(watch.profile.samples["sleep"]), 7)
        self.assertEqual([(d["what"], d["was_s"], d["value_s"]) for d in learned], [("sleep", 30_600, 28_800)])

    def test_a_still_spell_they_were_fine_after_counts(self):
        watch = RestWatch(settings())
        Day(watch).run(at(14), at(14, 31), notes_first=[entered(SOFA)])
        watch.acknowledge(at(14, 33))
        self.assertEqual(watch.profile.samples["still"], [33 * 60])

    def test_practice_teaches_nothing(self):
        watch = RestWatch(settings(), shorten=60)
        Day(watch).run(at(14), at(14, 1), step_s=1, notes_first=[entered(SOFA)])
        watch.acknowledge(at(14, 1))
        self.assertEqual(watch.profile.samples["still"], [])

    def test_the_demo_timer_leaves_these_waits_alone(self):
        watch = RestWatch(merged(settings(), {"demo_timer": True}))
        self.assertEqual(rules(Day(watch).run(at(14), at(14, 29), notes_first=[entered(BED)])), [])

    def test_it_is_kept_across_restarts(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rest-learned.json"
            RestProfile(path).add("sofa", 100 * MIN_MS)
            self.assertEqual(RestProfile(path).samples["sofa"], [6000])

    def test_a_file_that_cannot_be_written_keeps_what_was_learned_and_raises_nothing(self):
        """B-113: an acknowledgement learned first and wrote the file, and a full disk stopped it before the concern
        was cleared."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            profile = RestProfile(Path(folder) / "rest-learned.json")
            with mock.patch("s2i_hub.rest.os.replace", side_effect=OSError(28, "No space left on device")), \
                    mock.patch("sys.stderr"):
                profile.add("still", 30 * MIN_MS)
                profile.add("still", 31 * MIN_MS)
            self.assertEqual(profile.samples["still"], [1800, 1860])
            profile.add("still", 32 * MIN_MS)   # written with the next one
            self.assertEqual(RestProfile(Path(folder) / "rest-learned.json").samples["still"], [1800, 1860, 1920])

    def test_a_damaged_file_starts_again(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rest-learned.json"
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(RestProfile(path).samples, {"sleep": [], "still": [], "sofa": []})
            for stored in ('{"sofa": 5}', '{"sofa": [Infinity]}', '[1, 2]'):   # backend review, 11/21: the Hub did not start
                path.write_text(stored, encoding="utf-8")
                self.assertEqual(RestProfile(path).samples, {"sleep": [], "still": [], "sofa": []}, stored)


class InTheHub(unittest.TestCase):
    """Through GatewayState, with a bed drawn: the concern shows as the care card does, and the floor still comes first."""
    BED_AREA = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -1, "y0": 1.5, "x1": 1, "y1": 3.5}
    NOON = datetime(2026, 11, 10, 12, 0).timestamp() * 1000

    def test_lying_still_in_bed_by_day_shows_on_the_card(self):
        state = GatewayState("gw-1", "gateway", zones=[self.BED_AREA], settings=merged(DEFAULTS, {}))
        for t in range(int(self.NOON), int(self.NOON) + 31 * MIN_MS, 1000):
            state._observe({"frame": 1, "seq": 1, "targets": [{"id": 1, "x_mm": 0, "y_mm": 2500, "z_mm": -800}]}, t)
        concern = state.concern(self.NOON + 31 * MIN_MS)
        self.assertEqual((concern["rule"], concern["stage"], concern["place"]), ("still", "check", "bed"))
        self.assertEqual(state.snapshot(self.NOON + 31 * MIN_MS)["care"]["rule"], "still")

    def test_off_the_bed_nothing_of_this_kind(self):
        state = GatewayState("gw-1", "gateway", zones=[self.BED_AREA], settings=merged(DEFAULTS, {}))
        for t in range(int(self.NOON), int(self.NOON) + 31 * MIN_MS, 1000):
            state._observe({"frame": 1, "seq": 1, "targets": [{"id": 1, "x_mm": 2500, "y_mm": 2500, "z_mm": -300}]}, t)
        self.assertIsNone(state.rest.snapshot(self.NOON + 31 * MIN_MS))



class TwoBedsInTheHub(unittest.TestCase):
    """Review P3F, through the frames as the gateway gives them: someone up from Bed A at night is asked at 30 minutes;
    whose going to bed ends that, and whose does not."""
    BED_A = {"id": "bed-a", "name": "Bed A", "kind": "bed", "x0": -2, "y0": 1.5, "x1": -0.2, "y1": 3.5}
    BED_B = {"id": "bed-b", "name": "Bed B", "kind": "bed", "x0": 0.2, "y0": 1.5, "x1": 2, "y1": 3.5}
    NIGHT = datetime(2026, 11, 10, 1, 0).timestamp() * 1000
    IN_A = {"x_mm": -1100, "y_mm": 2500, "z_mm": -800}
    IN_B = {"x_mm": 1100, "y_mm": 2500, "z_mm": -800}
    OUT = {"x_mm": 0, "y_mm": 5000, "z_mm": -300}

    def setUp(self, **rest):
        self.state = GatewayState("gw-1", "gateway", zones=[self.BED_A, self.BED_B],
                                  settings=merged(DEFAULTS, {"routines": {"night_on": True}, "rest": rest}))
        self.frame = 0
        self.boot = 1
        self.notes = []

    def run_for(self, start_min, end_min, people, gap=()):
        """Frames every second from start_min to end_min (minutes after 01:00), people(t) the tracks then; none in gap."""
        for t in range(int(self.NIGHT + start_min * MIN_MS), int(self.NIGHT + end_min * MIN_MS), 1000):
            if not any(self.NIGHT + a * MIN_MS <= t < self.NIGHT + b * MIN_MS for a, b in gap):
                self.frame += 1
                targets = [{"id": track, **where} for track, where in people(t)]
                # as the gateway hands a frame over (GatewayState.packet), the rules served from it
                self.notes += self.state.packet({"kind": protocol.TARGETS, "gateway_boot_id": self.boot, "gateway_seq": self.frame,
                                                 "gateway_uptime_ms": self.frame, "source": "live_radar", "seq": 0,
                                                 "frame": self.frame, "targets": targets}, t)
            self.notes += self.state.tick(t)

    def night(self):
        return [(kind, detail.get("reason")) for kind, detail in self.notes
                if kind.startswith("care.") and detail.get("rule") == "night"]

    def asked(self):
        self.run_for(0, 15, lambda t: [(1, self.IN_A)])         # settled in Bed A
        self.run_for(15, 46, lambda t: [(1, self.OUT)])         # up at 01:15, and not back
        self.assertEqual(self.night(), [("care.check", None)])

    def test_someone_else_into_the_other_bed_does_not_end_the_question(self):
        self.asked()
        self.run_for(46, 57, lambda t: [(1, self.OUT), (2, self.IN_B)])
        self.assertEqual(self.night(), [("care.check", None), ("care.alert", None)], "staff told at 10 minutes")

    def test_kept_through_a_gap_someone_else_into_the_other_bed_does_not_end_it(self):
        self.asked()
        self.run_for(46, 57, lambda t: [(1, self.OUT), (2, self.IN_B)], gap=((46, 46.1),))
        self.assertEqual(self.night(), [("care.check", None), ("care.alert", None)])

    def test_into_their_bed_under_a_new_track_is_not_known_to_be_them(self):
        """Review P3H: their track gone and a new one into their bed may be them or anyone: the question goes on to
        staff, who look (it ended it before)."""
        self.asked()
        self.run_for(46, 57, lambda t: [(3, self.IN_A)])         # the radar starts a new track, on them or someone else
        self.assertEqual(self.night(), [("care.check", None), ("care.alert", None)])

    def test_back_into_their_bed_under_their_own_track_ends_it(self):
        self.asked()
        self.run_for(46, 50, lambda t: [(1, self.IN_A)])
        self.assertEqual(self.night(), [("care.check", None), ("care.cleared", "back_in_bed")])

    def test_unseen_for_two_frames_after_a_gap_they_are_not_told_from_someone_else(self):
        """Review P3H: after a gap, their track missing for the first two frames and then outside again, someone else
        into Bed A ended the question."""
        self.asked()
        self.run_for(46, 57, lambda t: [(2, self.IN_A)] if t < self.NIGHT + 46.15 * MIN_MS else [(1, self.OUT), (2, self.IN_A)],
                     gap=((46, 46.1),))
        self.assertEqual(self.night(), [("care.check", None), ("care.alert", None)])

    def test_their_number_back_after_two_minutes_unseen_may_be_anyone(self):
        """Review P3H: frames coming, their track unseen for 120 s, and then the same number in Bed B, with no restart
        known: the number may be someone else's now."""
        self.asked()
        self.run_for(46, 48, lambda t: [(4, self.OUT)])          # someone else about; theirs not seen
        self.run_for(48, 48.2, lambda t: [(1, self.OUT), (4, self.OUT)])   # the number seen again, outside the beds
        self.run_for(48.2, 57, lambda t: [(1, self.IN_B), (4, self.OUT)])  # and into Bed B
        self.assertIn(("zone.entered", "Bed B", 1), [(kind, detail.get("name"), detail.get("track")) for kind, detail in self.notes])
        self.assertEqual(self.night(), [("care.check", None), ("care.alert", None)])

    def test_someone_else_into_their_bed_with_them_still_seen_does_not_end_it(self):
        """Review P3G: after a short gap, track 1 still outside and track 2 into Bed A ended the question."""
        self.asked()
        self.run_for(46, 57, lambda t: [(1, self.OUT), (2, self.IN_A)], gap=((46, 46.1),))
        self.assertEqual(self.night(), [("care.check", None), ("care.alert", None)])

    def test_once_the_numbers_start_again_the_same_number_into_a_bed_does_not_end_it(self):
        """Review P3G: the gateway started again (a new boot id), and a new track 1 into Bed B was taken for the one up."""
        self.asked()
        self.boot = 2
        self.run_for(46, 57, lambda t: [(1, self.IN_B)], gap=((46, 46.1),))
        self.assertEqual(self.night(), [("care.check", None), ("care.alert", None)], "staff told on time")

    def test_once_the_numbers_start_again_nobody_into_their_bed_is_told_for_them(self):
        """With the numbers started again, someone into Bed A may be anyone: the question goes on to staff, who look."""
        self.asked()
        self.boot = 2
        self.run_for(46, 57, lambda t: [(5, self.IN_A)], gap=((46, 46.1),))
        self.assertEqual(self.night(), [("care.check", None), ("care.alert", None)])

    def test_not_certainly_back_before_the_question_is_asked_still_asks_it(self):
        """Review P3I: up at 01:15, a short gap at 01:44, and then another track into Bed A: taken back in bed when it
        was not certain, it ended the timing before the question at 01:45, and neither the question nor the alert came."""
        self.run_for(0, 15, lambda t: [(1, self.IN_A)])
        self.run_for(15, 44, lambda t: [(1, self.OUT)])
        self.assertEqual(self.night(), [])
        self.run_for(44, 57, lambda t: [(2, self.IN_A)], gap=((44, 44.1),))
        self.assertEqual(self.night(), [("care.check", None), ("care.alert", None)])

    def test_another_getting_up_before_the_alert_does_not_take_the_first_ones_place(self):
        """Review P3I, staff told 20 minutes after asking: someone else in and out of Bed A meanwhile was a new getting
        up, which took the first one's place, and its alert never came."""
        self.setUp(night_tell_s=1200)
        self.asked()                                              # asked at 01:45
        self.run_for(46, 57, lambda t: [(2, self.IN_A)])          # someone else into Bed A, the first not seen
        self.run_for(57, 67, lambda t: [(2, self.OUT)])           # and up from it at 01:57
        self.assertEqual(self.night(), [("care.check", None), ("care.alert", None)], "told at 02:05, as first asked")

    def test_someone_else_up_after_and_back_for_certain_does_not_end_the_first_question(self):
        """Review P3J, staff told 20 minutes after asking: someone else in and out of Bed A after the question, and back
        into it under their own track, was taken for the first one back, and the alert never came."""
        self.setUp(night_tell_s=1200)
        self.asked()                                              # asked at 01:45
        self.run_for(46, 57, lambda t: [(2, self.IN_A)])          # someone else into Bed A, the first not seen
        self.run_for(57, 58, lambda t: [(2, self.OUT)])           # up from it at 01:57
        self.run_for(58, 67, lambda t: [(2, self.IN_A)])          # and back for certain at 01:58
        self.assertEqual(self.night(), [("care.check", None), ("care.alert", None)], "told at 02:05, as first asked")
        back, up = self.state.routines.back, self.state.rest.up
        self.assertIsNotNone(back, "Routines saw them back for certain")
        self.assertGreater(back[0], up["id"], "from their own getting up, numbered after the first")

    def test_the_one_up_into_the_other_bed_ends_it(self):
        self.asked()
        self.run_for(46, 50, lambda t: [(1, self.IN_B)])
        self.assertEqual(self.night(), [("care.check", None), ("care.cleared", "back_in_bed")])

if __name__ == "__main__":
    unittest.main()
