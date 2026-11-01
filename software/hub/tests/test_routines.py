"""The day-to-day services of a room, on made-up mornings and nights."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.routines import Routines
from s2i_hub.settings import DEFAULTS, merged

MIN_MS = 60_000
NIGHT = 2 * 60     # 02:00
DAY = 12 * 60
MORNING = 8 * 60


def settings(**routines):
    return merged(DEFAULTS, {"routines": routines})


def entered(kind, name="Area"):
    return "zone.entered", {"zone": name.lower(), "name": name, "kind": kind, "track": 1}


def left(kind, name="Area"):
    return "zone.left", {"zone": name.lower(), "name": name, "kind": kind, "track": 1}


def SEEN(t_ms):
    return {"state": "occupied", "since_ms": t_ms}


UNSURE = {"state": "unknown", "since_ms": None}


def empty(since_ms):
    return {"state": "vacant", "since_ms": since_ms}


def run(routines, minutes, start_min=0, minute=DAY, occupancy=SEEN, step_min=1):
    notes = []
    for at in range(0, minutes + 1, step_min):
        t_ms = (start_min + at) * MIN_MS
        room = occupancy(t_ms) if callable(occupancy) else occupancy
        notes += routines.tick(t_ms, minute, room)
    return notes


def kinds(notes):
    return [kind for kind, _ in notes]


class Bathroom(unittest.TestCase):
    def setUp(self):
        self.routines = Routines(settings(bathroom_on=True, bathroom_s=1800))

    def go_in(self, at_min=0):
        return self.routines.note(*entered("bathroom", "Bathroom"), at_min * MIN_MS, DAY)

    def test_a_short_visit_says_nothing(self):
        self.go_in()
        self.routines.note(*left("bathroom"), 5 * MIN_MS, DAY)
        self.assertEqual(run(self.routines, 90, start_min=6), [])

    def test_a_long_stay_is_raised_once(self):
        self.go_in()
        notes = run(self.routines, 60, occupancy=lambda t: empty(0))
        self.assertEqual(kinds(notes), ["routine.raised"])
        self.assertEqual(notes[0][1]["what"], "bathroom")

    def test_being_out_of_the_radars_sight_is_still_being_in_there(self):
        """The radar does not see through the door: the track ends there and nobody reappears."""
        self.go_in()
        self.routines.note(*left("bathroom"), 1 * MIN_MS, DAY)
        notes = run(self.routines, 40, start_min=2, occupancy=lambda t: empty(MIN_MS))
        self.assertEqual(kinds(notes), ["routine.raised"])

    def test_reappearing_ends_it_and_clears_the_concern(self):
        self.go_in()
        self.routines.note(*left("bathroom"), 1 * MIN_MS, DAY)
        run(self.routines, 40, start_min=2, occupancy=lambda t: empty(MIN_MS))
        notes = run(self.routines, 2, start_min=45)
        self.assertEqual(kinds(notes), ["routine.cleared"])
        self.assertEqual(self.routines.snapshot()["open"], [])

    def test_while_the_radar_is_down_nothing_is_claimed(self):
        self.go_in()
        self.routines.note("zone.state", {"zone": "bathroom", "state": "unknown"}, MIN_MS, DAY)
        self.assertEqual(run(self.routines, 60, start_min=2, occupancy=UNSURE), [])

    def test_it_can_be_turned_off(self):
        routines = Routines(settings(bathroom_on=False))
        routines.note(*entered("bathroom"), 0, DAY)
        self.assertEqual(run(routines, 240), [])


class UpAtNight(unittest.TestCase):
    def setUp(self):
        self.routines = Routines(settings(night_on=True, night_s=1200))

    def test_getting_up_and_going_back_says_nothing(self):
        self.routines.note(*left("bed"), 0, NIGHT)
        self.routines.note(*entered("bed"), 5 * MIN_MS, NIGHT)
        self.assertEqual(run(self.routines, 60, start_min=6, minute=NIGHT), [])

    def test_staying_up_is_raised(self):
        self.routines.note(*left("bed"), 0, NIGHT)
        notes = run(self.routines, 30, minute=NIGHT)
        self.assertEqual([detail["what"] for _, detail in notes], ["night"])

    def test_going_back_to_bed_clears_it(self):
        self.routines.note(*left("bed"), 0, NIGHT)
        run(self.routines, 30, minute=NIGHT)
        notes = self.routines.note(*entered("bed"), 31 * MIN_MS, NIGHT)
        self.assertEqual(kinds(notes), ["routine.cleared"])

    def test_getting_up_in_the_day_is_nobodys_business(self):
        self.routines.note(*left("bed"), 0, DAY)
        self.assertEqual(run(self.routines, 60, minute=DAY), [])

    def test_morning_ends_the_watch(self):
        self.routines.note(*left("bed"), 0, NIGHT)
        self.assertEqual(run(self.routines, 60, minute=MORNING), [])

    def test_each_trip_goes_on_the_record(self):
        self.assertEqual(kinds(self.routines.note(*left("bed"), 0, NIGHT)), ["routine.night_trip"])

    def test_the_nights_trips_are_counted(self):
        for at in (0, 60):
            self.routines.note(*left("bed"), at * MIN_MS, NIGHT)
            self.routines.note(*entered("bed"), (at + 5) * MIN_MS, NIGHT)
        self.assertEqual(self.routines.snapshot()["night_trips"], 2)


class NotUpYet(unittest.TestCase):
    def setUp(self):
        self.routines = Routines(settings(morning_on=True, morning_by="09:00"))
        self.routines.note(*entered("bed"), 0, NIGHT)

    def test_still_in_bed_after_the_hour_is_raised_once(self):
        self.assertEqual(run(self.routines, 5, minute=8 * 60 + 59), [])
        notes = run(self.routines, 5, start_min=10, minute=9 * 60)
        self.assertEqual([detail["what"] for _, detail in notes], ["morning"])

    def test_someone_who_is_up_is_not_asked_about(self):
        self.routines.note(*left("bed"), MIN_MS, 8 * 60)
        self.assertEqual(run(self.routines, 5, start_min=2, minute=9 * 60), [])

    def test_getting_up_clears_it(self):
        run(self.routines, 1, minute=9 * 60)
        notes = self.routines.note(*left("bed"), 5 * MIN_MS, 9 * 60 + 5)
        self.assertEqual(kinds(notes), ["routine.cleared"])

    def test_off_by_default_because_a_hotel_guest_may_sleep_in(self):
        routines = Routines(DEFAULTS)
        routines.note(*entered("bed"), 0, NIGHT)
        self.assertEqual(run(routines, 5, minute=10 * 60), [])


class Away(unittest.TestCase):
    def setUp(self):
        self.routines = Routines(settings(away_on=True, away_s=900))

    def test_an_empty_room_goes_to_saving_after_the_wait(self):
        notes = run(self.routines, 20, occupancy=lambda t: empty(0))
        self.assertEqual(kinds(notes), ["routine.away"])

    def test_someone_coming_back_ends_it_and_says_for_how_long(self):
        run(self.routines, 60, occupancy=lambda t: empty(0))
        notes = run(self.routines, 1, start_min=61, occupancy=SEEN)
        self.assertEqual(kinds(notes), ["routine.back"])
        self.assertGreaterEqual(notes[0][1]["away_s"], 3600)

    def test_not_knowing_is_not_empty(self):
        self.assertEqual(run(self.routines, 60, occupancy=UNSURE), [])

    def test_someone_out_of_sight_in_the_bathroom_is_not_away(self):
        self.routines.note(*entered("bathroom"), 0, DAY)
        self.routines.note(*left("bathroom"), MIN_MS, DAY)
        notes = run(self.routines, 25, start_min=2, occupancy=lambda t: empty(MIN_MS))
        self.assertNotIn("routine.away", kinds(notes))

    def test_a_days_saving_is_added_up(self):
        run(self.routines, 60, occupancy=lambda t: empty(0))
        run(self.routines, 1, start_min=61, occupancy=SEEN)
        self.assertGreaterEqual(self.routines.snapshot()["away_s"], 3600)


class Housekeeping(unittest.TestCase):
    def ready(self, **guest):
        return Routines(merged(DEFAULTS, {"guest": guest, "routines": {"housekeeping_on": True, "housekeeping_s": 120}}))

    def test_a_guest_who_asked_and_went_out_means_ready(self):
        notes = run(self.ready(make_up_room=True), 5, occupancy=lambda t: empty(0))
        self.assertEqual(kinds(notes).count("routine.housekeeping"), 1)

    def test_nobody_is_sent_while_someone_is_in(self):
        self.assertNotIn("routine.housekeeping", kinds(run(self.ready(make_up_room=True), 30)))

    def test_nobody_is_sent_who_was_not_asked_for(self):
        self.assertNotIn("routine.housekeeping", kinds(run(self.ready(), 30, occupancy=lambda t: empty(0))))

    def test_do_not_disturb_always_wins(self):
        notes = run(self.ready(make_up_room=True, do_not_disturb=True), 30, occupancy=lambda t: empty(0))
        self.assertNotIn("routine.housekeeping", kinds(notes))

    def test_a_short_step_out_is_not_enough(self):
        notes = run(self.ready(make_up_room=True), 1, occupancy=lambda t: empty(0))
        self.assertNotIn("routine.housekeeping", kinds(notes))

    def test_it_asks_again_after_the_guest_comes_back(self):
        routines = self.ready(make_up_room=True)
        run(routines, 5, occupancy=lambda t: empty(0))
        run(routines, 1, start_min=6)
        notes = run(routines, 5, start_min=8, occupancy=lambda t: empty(8 * MIN_MS))
        self.assertEqual(kinds(notes).count("routine.housekeeping"), 1)


class Practice(unittest.TestCase):
    def test_practice_does_not_keep_anyone_waiting(self):
        routines = Routines(settings(bathroom_on=True, bathroom_s=1800), shorten=60)
        routines.note(*entered("bathroom"), 0, DAY)
        notes = routines.tick(31_000, DAY, empty(0))
        self.assertEqual(kinds(notes), ["routine.raised"])


if __name__ == "__main__":
    unittest.main()
