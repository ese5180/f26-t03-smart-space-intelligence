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


def left(kind, name="Area", lost=False):
    return "zone.left", {"zone": name.lower(), "name": name, "kind": kind, "track": 1, "lost": lost}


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


class Privacy(unittest.TestCase):
    """A hotel must not learn how often a guest uses the bathroom."""

    def test_nothing_about_a_persons_body_or_sleep_is_on_until_asked_for(self):
        for key in ("bathroom_on", "night_on", "morning_on"):
            self.assertFalse(DEFAULTS["routines"][key], key)

    def test_off_means_not_even_counted(self):
        routines = Routines(DEFAULTS)
        routines.note(*entered("bed"), 0, NIGHT)
        routines.note(*left("bed"), 20 * MIN_MS, NIGHT)
        routines.note(*entered("bathroom"), 21 * MIN_MS, NIGHT)
        notes = run(routines, 60, start_min=22, minute=NIGHT)
        self.assertEqual([kind for kind in kinds(notes) if kind.startswith("routine.") and kind != "routine.away"], [])
        self.assertEqual(routines.snapshot()["night"], {"up": 0, "bathroom": 0, "longest_ms": 0, "bed_at": None, "up_at": None, "in_bed_ms": 0,
                                                     "left_unseen": False})


class Bathroom(unittest.TestCase):
    def setUp(self):
        self.routines = Routines(settings(bathroom_on=True, bathroom_s=1800))

    def go_in(self, at_min=0):
        return self.routines.note(*entered("bathroom", "Bathroom"), at_min * MIN_MS, DAY)

    def test_a_reminder_of_a_bathroom_no_longer_drawn_ends_with_it(self):
        """B-096: renamed or taken out in Areas, its reminder stayed on Home for good."""
        self.go_in()
        run(self.routines, 60, occupancy=lambda t: empty(0))
        self.assertIn("bathroom", self.routines.open)
        notes = self.routines.layout([{"id": "b2", "name": "Washroom", "kind": "bathroom", "x0": 0, "y0": 0, "x1": 1, "y1": 1}])
        self.assertEqual(notes, [("routine.cleared", {"what": "bathroom", "reason": "layout"})])
        self.assertNotIn("bathroom", self.routines.open)

    def test_a_short_visit_raises_nothing(self):
        self.go_in()
        self.routines.note(*left("bathroom"), 5 * MIN_MS, DAY)
        self.assertNotIn("routine.raised", kinds(run(self.routines, 90, start_min=6)))

    def test_a_long_stay_is_raised_once(self):
        self.go_in()
        notes = run(self.routines, 60, occupancy=lambda t: empty(0))
        self.assertEqual(kinds(notes).count("routine.raised"), 1)

    def test_being_out_of_the_radars_sight_is_still_being_in_there(self):
        """The radar does not see through the door: the track ends there and nobody reappears."""
        self.go_in()
        self.routines.note(*left("bathroom", lost=True), 1 * MIN_MS, DAY)
        notes = run(self.routines, 40, start_min=2, occupancy=lambda t: empty(MIN_MS))
        self.assertIn("routine.raised", kinds(notes))

    def test_someone_last_seen_just_before_the_track_ended_is_still_in_there(self):
        self.go_in()
        self.routines.note(*left("bathroom", lost=True), 2 * MIN_MS, DAY)
        notes = run(self.routines, 40, start_min=2, occupancy=lambda t: {"state": "occupied", "since_ms": 2 * MIN_MS - 1000})
        self.assertIn("routine.raised", kinds(notes))

    def test_reappearing_ends_it_and_clears_the_concern(self):
        self.go_in()
        self.routines.note(*left("bathroom"), 1 * MIN_MS, DAY)
        run(self.routines, 40, start_min=2, occupancy=lambda t: empty(MIN_MS))
        notes = run(self.routines, 2, start_min=45)
        self.assertEqual(kinds(notes), ["routine.cleared"])
        self.assertEqual(self.routines.snapshot()["open"], [])

    def test_walking_past_the_door_is_not_a_visit(self):
        self.go_in()
        self.routines.note(*left("bathroom"), 10_000, DAY)
        notes = self.routines.tick(11_000, DAY, SEEN(11_000))
        self.assertNotIn("routine.bathroom_visit", kinds(notes))

    def test_a_real_visit_is_counted_once(self):
        self.go_in()
        notes = run(self.routines, 3, occupancy=lambda t: empty(0))
        self.assertEqual(kinds(notes).count("routine.bathroom_visit"), 1)

    def test_while_the_radar_is_down_nothing_is_claimed(self):
        self.go_in()
        self.routines.note("zone.state", {"zone": "bathroom", "state": "unknown"}, MIN_MS, DAY)
        self.assertEqual(run(self.routines, 60, start_min=2, occupancy=UNSURE), [])

    def test_a_clock_put_back_while_the_radar_is_down_claims_nothing(self):
        """Found by the property tests, 11/24: in the bathroom, the clock two hours on, the radar down, the clock put an
        hour back. Unknown "since" an hour ahead, who was where was not forgotten, and a long visit was raised of a room
        nobody could see."""
        self.go_in()
        down = 120 * MIN_MS
        self.routines.note("zone.state", {"state": "unknown"}, down, DAY)
        notes = self.routines.tick(down - 60 * MIN_MS + MIN_MS, DAY, UNSURE)   # an hour back, a minute on
        notes += self.routines.tick(down - 60 * MIN_MS + 2 * MIN_MS, DAY, UNSURE)
        self.assertNotIn("routine.raised", kinds(notes))
        self.assertIsNone(self.routines.visit, "forgotten once unknown for a minute, counted from the clock put back")

    def test_with_the_areas_unknown_for_a_moment_the_visit_is_said_once_they_are_known_again(self):
        """Nothing new is said while the areas are unknown; kept, the visit is raised once they are known again, within
        the minute."""
        self.go_in()
        run(self.routines, 29, occupancy=lambda t: empty(0))
        self.routines.note("zone.state", {"state": "unknown"}, int(29.8 * MIN_MS), DAY)
        notes = self.routines.tick(30 * MIN_MS, DAY, UNSURE)
        self.assertNotIn("routine.raised", kinds(notes))
        self.routines.note("zone.state", {"state": "occupied"}, int(30.3 * MIN_MS), DAY)
        notes = self.routines.tick(int(30.5 * MIN_MS), DAY, empty(0))
        self.assertIn("routine.raised", kinds(notes))

    def test_another_area_known_again_first_is_not_the_bathroom_known_again(self):
        """Review P3C: the hall was seen again first, the bathroom still unknown, and the old visit's half hour was
        raised of a bathroom nobody could see."""
        self.go_in()
        run(self.routines, 29, occupancy=lambda t: empty(0))
        for name in ("Bathroom", "Hall"):
            self.routines.note("zone.state", {"name": name, "kind": name.lower(), "state": "unknown"}, int(29.8 * MIN_MS), DAY)
        self.routines.note("zone.state", {"name": "Hall", "kind": "hall", "state": "occupied"}, int(30.2 * MIN_MS), DAY)
        notes = []
        for at in (30.5, 30.7, 31, 32):
            notes += self.routines.tick(int(at * MIN_MS), DAY, {"state": "occupied", "since_ms": int(30.2 * MIN_MS)})
        self.assertNotIn("routine.raised", kinds(notes))
        self.assertIsNone(self.routines.visit, "the bathroom unknown for a minute: who was there forgotten")

    def test_the_bathroom_known_again_picks_its_visit_up(self):
        """Seen again as it was (the radar does not see through its door), the bathroom has its visit go on."""
        self.go_in()
        run(self.routines, 29, occupancy=lambda t: empty(0))
        self.routines.note("zone.state", {"name": "Bathroom", "kind": "bathroom", "state": "unknown"}, int(29.8 * MIN_MS), DAY)
        self.routines.note("zone.state", {"name": "Bathroom", "kind": "bathroom", "state": "empty"}, int(30.2 * MIN_MS), DAY)
        notes = self.routines.tick(int(30.5 * MIN_MS), DAY, empty(0))
        self.assertIn("routine.raised", kinds(notes))

    def test_another_area_out_of_sight_for_a_minute_keeps_a_visit_seen_since(self):
        """Review P3D, with the real areas: the frames stop; as they come back someone is seen into the bathroom, the
        hall still unknown; the hall's minute out of sight forgot that new visit, and its half hour never came."""
        from s2i_hub.zones import ZoneEngine
        zones = [{"id": "bath", "name": "Bathroom", "kind": "bathroom", "x0": 0, "y0": 0, "x1": 1, "y1": 1},
                 {"id": "hall", "name": "Hall", "kind": "path", "x0": 2, "y0": 0, "x1": 3, "y1": 1}]
        engine = ZoneEngine(zones)
        notes = []

        def take(new, t_ms):
            for kind, detail in new:
                notes.extend(self.routines.note(kind, detail, t_ms, DAY))

        for t_ms in range(0, 15_000, 500):   # known first: nobody in either
            take(engine.frame([], t_ms), t_ms)
        self.assertEqual(engine.state, {"bath": "empty", "hall": "empty"})
        down = 15_000
        take(engine.no_data(down), down)
        back = down + 59_000                 # frames again 59 s on: someone in the bathroom
        t_ms = back
        while t_ms <= back + 31 * MIN_MS:
            take(engine.frame([{"id": 7, "x_mm": 500, "y_mm": 500}], t_ms), t_ms)
            notes.extend(self.routines.tick(t_ms, DAY, {"state": "occupied", "since_ms": t_ms}))
            t_ms += 100 if t_ms < back + 2_000 else 1_000
        self.assertEqual(engine.state, {"bath": "occupied", "hall": "empty"})
        self.assertIn("routine.raised", kinds(notes), "the visit seen since the gap goes on to its half hour")

    def test_an_area_forgotten_leaves_what_is_known_elsewhere(self):
        """Review P3D: one area unknown for a minute had everyone forgotten, and held back the bathroom's reminder
        meanwhile; only what was in it from before goes, and the bathroom is said by its own areas."""
        self.go_in()
        run(self.routines, 29, occupancy=lambda t: empty(0))
        self.routines.note("zone.state", {"zone": "bed", "name": "Bed", "kind": "bed", "state": "unknown"},
                           int(29.5 * MIN_MS), DAY)
        notes = []
        for at in (29.7, 30, 30.6, 31, 32):
            notes += self.routines.tick(int(at * MIN_MS), DAY, empty(0))
        self.assertIn("routine.raised", kinds(notes), "the bathroom's half hour, the bed unknown")
        self.assertNotIn("routine.cleared", kinds(notes), "and not taken back when the bed is forgotten")
        self.assertIsNotNone(self.routines.visit)
        self.assertEqual(self.routines.unknown, {}, "the bed forgotten after its minute")

    def test_an_area_forgotten_takes_what_was_in_it_from_before(self):
        """The bathroom itself unknown for a minute, frames coming: its visit from before goes, and nothing is said."""
        self.go_in()
        run(self.routines, 20, occupancy=lambda t: empty(0))
        self.routines.note("zone.state", {"zone": "bathroom", "name": "Bathroom", "kind": "bathroom", "state": "unknown"},
                           21 * MIN_MS, DAY)
        notes = []
        for at in range(21, 40):
            notes += self.routines.tick(at * MIN_MS, DAY, empty(0))
        self.assertIsNone(self.routines.visit)
        self.assertNotIn("routine.raised", kinds(notes))

    def test_two_areas_of_one_name_are_known_again_each_on_its_own(self):
        """Areas are told apart by id: a second area named Bathroom seen again is not the first one seen again."""
        self.routines.note("zone.entered", {"zone": "z1", "name": "Bathroom", "kind": "bathroom", "track": 1}, 0, DAY)
        run(self.routines, 29, occupancy=lambda t: empty(0))
        for zone in ("z1", "z2"):
            self.routines.note("zone.state", {"zone": zone, "name": "Bathroom", "kind": "bathroom", "state": "unknown"},
                               int(29.8 * MIN_MS), DAY)
        self.routines.note("zone.state", {"zone": "z2", "name": "Bathroom", "kind": "bathroom", "state": "empty"},
                           int(30.2 * MIN_MS), DAY)
        notes = []
        for at in (30.5, 30.7, 31, 32):
            notes += self.routines.tick(int(at * MIN_MS), DAY, empty(0))
        self.assertNotIn("routine.raised", kinds(notes))

    def test_a_gap_in_frames_raises_nothing_and_the_visit_picks_up_after(self):
        """B-155: with the link down for a moment as the half hour came, "a long time in the bathroom" was raised of a
        room nobody could see, and stayed open."""
        self.go_in()
        notes = run(self.routines, 29, occupancy=lambda t: empty(0))
        for at in (29.5, 30, 30.5):   # frames stop just before the half hour, for under a minute
            notes += self.routines.tick(int(at * MIN_MS), DAY, UNSURE, reporting=False)
        self.assertNotIn("routine.raised", kinds(notes))
        back = self.routines.tick(31 * MIN_MS, DAY, empty(0))
        self.assertEqual([(kind, detail.get("resumed")) for kind, detail in back if kind == "routine.raised"], [("routine.raised", None)])

    def test_nothing_is_counted_while_blind(self):
        """Review 10: 32 s into a gap, the visit was counted and the night's bathroom count went up."""
        self.go_in()
        notes = [n for at in range(1, 40) for n in self.routines.tick(at * 1000, NIGHT, UNSURE, reporting=False)]
        self.assertNotIn("routine.bathroom_visit", kinds(notes))
        self.assertEqual(self.routines.snapshot()["night"]["bathroom"], 0)

    def test_another_visit_after_a_gap_is_told(self):
        """Review 10: a visit to Bathroom B after one told of in A came back marked resumed, and staff were not told."""
        self.go_in()
        run(self.routines, 31, occupancy=lambda t: empty(0))
        self.routines.blind()
        self.routines.note(*left("bathroom", "Bathroom"), 32 * MIN_MS, DAY)
        self.routines.tick(32 * MIN_MS + 1000, DAY, SEEN(32 * MIN_MS + 500))
        self.routines.note(*entered("bathroom", "Bathroom B"), 33 * MIN_MS, DAY)
        back = run(self.routines, 31, start_min=33, occupancy=lambda t: empty(0))
        raised = [detail for kind, detail in back if kind == "routine.raised"]
        self.assertEqual([(d["name"], d.get("resumed")) for d in raised], [("Bathroom B", None)])

    def test_the_link_going_down_sets_it_aside_at_once(self):
        self.go_in()
        run(self.routines, 31, occupancy=lambda t: empty(0))
        self.assertEqual(self.routines.blind(), [("routine.cleared", {"what": "bathroom", "reason": "unknown"})])
        self.assertEqual(self.routines.snapshot()["open"], [])

    def test_one_told_before_a_gap_is_set_aside_and_not_told_again(self):
        self.go_in()
        run(self.routines, 31, occupancy=lambda t: empty(0))
        self.assertEqual([item["what"] for item in self.routines.snapshot()["open"]], ["bathroom"])
        gap = self.routines.tick(32 * MIN_MS, DAY, UNSURE, reporting=False)
        self.assertEqual(gap, [("routine.cleared", {"what": "bathroom", "reason": "unknown"})])
        self.assertEqual(self.routines.snapshot()["open"], [])
        back = self.routines.tick(33 * MIN_MS, DAY, empty(0))
        self.assertEqual([detail.get("resumed") for kind, detail in back if kind == "routine.raised"], [True])


class UpAtNight(unittest.TestCase):
    """With beds and sofas off. With them on, rest.py asks instead (test_rest.UpAtNight)."""

    def setUp(self):
        self.routines = Routines(merged(DEFAULTS, {"routines": {"night_on": True, "night_s": 1800}, "rest": {"enabled": False}}))
        self.routines.note(*entered("bed"), 0, NIGHT)

    def get_up(self, at_min=20, lost=False):
        return self.routines.note(*left("bed", lost=lost), at_min * MIN_MS, NIGHT)

    def test_getting_up_for_a_moment_is_not_a_trip(self):
        self.get_up()
        notes = self.routines.tick(20 * MIN_MS + 30_000, NIGHT, SEEN(0))
        self.routines.note(*entered("bed"), 20 * MIN_MS + 40_000, NIGHT)
        self.assertEqual(notes + run(self.routines, 60, start_min=21, minute=NIGHT), [])

    def test_a_real_trip_is_counted_but_says_nothing_to_anyone(self):
        self.get_up()
        notes = run(self.routines, 5, start_min=20, minute=NIGHT)
        self.assertEqual(kinds(notes), ["routine.night_trip"])

    def test_staying_up_is_raised(self):
        self.get_up()
        notes = run(self.routines, 40, start_min=20, minute=NIGHT)
        self.assertEqual([detail["what"] for kind, detail in notes if kind == "routine.raised"], ["night"])

    def test_going_back_to_bed_clears_it(self):
        self.get_up()
        run(self.routines, 40, start_min=20, minute=NIGHT)
        notes = self.routines.note(*entered("bed"), 61 * MIN_MS, NIGHT)
        self.assertEqual(kinds(notes), ["routine.cleared"])

    def test_a_track_ending_in_bed_is_not_getting_up(self):
        """Someone asleep can lose their track."""
        self.get_up(lost=True)
        self.assertEqual(run(self.routines, 60, start_min=20, minute=NIGHT), [])

    def test_a_moment_in_bed_then_up_again_is_not_a_trip(self):
        self.routines.note(*left("bed"), MIN_MS, NIGHT)
        self.assertEqual(run(self.routines, 5, start_min=2, minute=NIGHT), [])

    def test_getting_up_in_the_day_is_nobodys_business(self):
        self.routines.note(*left("bed"), 20 * MIN_MS, DAY)
        self.assertEqual(run(self.routines, 60, start_min=20, minute=DAY), [])

    def test_with_beds_and_sofas_on_it_is_left_to_them(self):
        routines = Routines(settings(night_on=True, night_s=1800))
        routines.note(*entered("bed"), 0, NIGHT)
        routines.note(*left("bed"), 20 * MIN_MS, NIGHT)
        self.assertNotIn("routine.raised", kinds(run(routines, 40, start_min=20, minute=NIGHT)))
        self.assertEqual(routines.up_ms, 20 * MIN_MS)   # which rest.py reads

    def test_morning_ends_the_watch(self):
        self.get_up()
        self.assertEqual([k for k in kinds(run(self.routines, 60, start_min=20, minute=10 * 60)) if k == "routine.raised"], [])   # night ends at 09:00


class NightSummary(unittest.TestCase):
    def setUp(self):
        self.routines = Routines(settings(night_on=True, bathroom_on=True))

    def night_out(self, start_min):
        self.routines.note(*entered("bed"), start_min * MIN_MS, NIGHT)
        self.routines.note(*left("bed"), (start_min + 20) * MIN_MS, NIGHT)
        self.routines.note(*entered("bathroom"), (start_min + 21) * MIN_MS, NIGHT)
        run(self.routines, 3, start_min=start_min + 21, minute=NIGHT)
        self.routines.note(*left("bathroom"), (start_min + 25) * MIN_MS, NIGHT)
        run(self.routines, 2, start_min=start_min + 26, minute=NIGHT)
        self.routines.note(*entered("bed"), (start_min + 28) * MIN_MS, NIGHT)

    def test_the_morning_summary_adds_up_the_night(self):
        self.night_out(0)
        self.night_out(60)
        notes = run(self.routines, 1, start_min=200, minute=9 * 60 + 30)
        summary = next(detail for kind, detail in notes if kind == "routine.night_summary")
        self.assertEqual((summary["up"], summary["bathroom"]), (2, 2))
        self.assertGreaterEqual(summary["longest_min"], 7)

    def test_it_says_when_they_went_to_bed_and_got_up(self):
        run(self.routines, 1, minute=NIGHT)   # a night that was watched
        self.routines.note(*entered("bed"), 0, 22 * 60 + 40)
        self.routines.note(*left("bed", lost=True), 60 * MIN_MS, 23 * 60 + 40)   # asleep, the track lost
        self.routines.note(*entered("bed"), 400 * MIN_MS, 5 * 60 + 20)          # them again, on a new track
        self.routines.note(*left("bed"), 500 * MIN_MS, 7 * 60)
        summary = next(detail for kind, detail in run(self.routines, 1, start_min=650, minute=9 * 60 + 30) if kind == "routine.night_summary")
        self.assertEqual((summary["bed_at"], summary["up_at"], summary["in_bed_min"]), ("22:40", "07:00", 500))

    def test_in_bed_before_the_night_began_is_in_bed_for_it(self):
        """B-094: in bed at 20:50, the night from 21:00: no going to bed came at night, and the summary said 0 min."""
        self.routines.note(*entered("bed"), 0, 20 * 60 + 50)
        run(self.routines, 1, start_min=10, minute=21 * 60)   # the night begins with them in bed
        self.routines.note(*left("bed"), 600 * MIN_MS, 6 * 60 + 50)
        summary = next(detail for kind, detail in run(self.routines, 1, start_min=640, minute=9 * 60 + 30) if kind == "routine.night_summary")
        self.assertEqual((summary["bed_at"], summary["up_at"], summary["in_bed_min"]), ("20:50", "06:50", 600))

    def test_up_in_the_day_is_not_in_bed_when_the_night_begins(self):
        """Review 19B: in bed at 11:00, seen up at 12:00, and at 21:00 an empty room was in bed from 11:00."""
        self.routines.note(*entered("bed"), 0, 11 * 60)
        up = lambda t: {"state": "occupied", "since_ms": t, "up_out_of_bed": True}
        run(self.routines, 1, start_min=60, minute=12 * 60, occupancy=up)
        self.assertIsNone(self.routines.bed_since)
        run(self.routines, 1, start_min=600, minute=21 * 60)
        self.assertEqual((self.routines.in_bed_ms, self.routines.night["bed_at"]), (None, None))

    def test_a_room_known_empty_when_the_night_begins_has_nobody_in_bed(self):
        self.routines.note(*entered("bed"), 0, 20 * 60)
        self.routines.note(*left("bed", lost=True), 10 * MIN_MS, 20 * 60 + 10)   # the track lost in bed
        run(self.routines, 1, start_min=60, minute=21 * 60, occupancy=lambda t: empty(30 * MIN_MS))
        self.assertEqual((self.routines.in_bed_ms, self.routines.night["bed_at"]), (None, None))

    def test_a_room_known_empty_then_not_sure_has_nobody_in_bed(self):
        """Review 22A: empty at 21:00 was not counted, but at 21:01, not sure, 20:00 in bed came back."""
        self.routines.note(*entered("bed"), 0, 20 * 60)
        self.routines.note(*left("bed", lost=True), 10 * MIN_MS, 20 * 60 + 10)
        run(self.routines, 1, start_min=60, minute=21 * 60, occupancy=lambda t: empty(30 * MIN_MS))
        run(self.routines, 1, start_min=61, minute=21 * 60 + 1, occupancy=UNSURE)
        self.assertEqual((self.routines.in_bed_ms, self.routines.night["bed_at"]), (None, None))

    def test_in_bed_is_counted_only_to_when_the_room_went_quiet_once_known_empty(self):
        """Review 23A: in bed at 20:00, the room known empty at 21:15, and the summary said 630 min in bed."""
        run(self.routines, 1, minute=NIGHT)
        self.routines.note(*entered("bed"), 0, 22 * 60)
        self.routines.note(*left("bed", lost=True), 10 * MIN_MS, 22 * 60 + 10)
        run(self.routines, 1, start_min=75, minute=23 * 60 + 15, occupancy=lambda t: empty(15 * MIN_MS))
        summary = next(detail for kind, detail in run(self.routines, 1, start_min=630, minute=9 * 60 + 30)
                       if kind == "routine.night_summary")
        self.assertEqual((summary["in_bed_min"], summary["up_at"]), (15, None), "to when it went quiet; up unknown")

    def test_a_room_found_empty_leaves_when_they_got_up_unknown(self):
        """Review 24A: found empty, the night said "still there", or the time they got up the first time."""
        def summary(steps):
            routines = Routines(settings(night_on=True))
            run(routines, 1, minute=NIGHT)
            for note, at in steps:
                routines.note(*note, at * MIN_MS, 22 * 60 + at)
            run(routines, 1, start_min=45, minute=22 * 60 + 45, occupancy=lambda t: empty(35 * MIN_MS))
            return next(detail for kind, detail in run(routines, 1, start_min=630, minute=9 * 60 + 30)
                        if kind == "routine.night_summary")
        once = summary([(entered("bed"), 0), (left("bed", lost=True), 30)])
        self.assertEqual((once["in_bed_min"], once["up_at"], once["left_unseen"]), (35, None, True))
        twice = summary([(entered("bed"), 0), (left("bed"), 10), (entered("bed"), 20), (left("bed", lost=True), 30)])
        self.assertEqual((twice["in_bed_min"], twice["up_at"], twice["left_unseen"]), (25, None, True),
                         "not 22:10, the first time up")

    def test_lost_in_bed_and_then_seen_out_of_every_bed_is_out_by_then(self):
        """Review 25A: lost in bed at 22:00, seen out of it 12 s later and about the room all night: in bed
        510 min, "still there"."""
        run(self.routines, 1, minute=NIGHT)
        self.routines.note(*entered("bed"), 0, 22 * 60)
        self.routines.note(*left("bed", lost=True), 0, 22 * 60)
        up = lambda t: {"state": "occupied", "since_ms": t, "up_out_of_bed": True}
        run(self.routines, 1, start_min=1, minute=22 * 60 + 1, occupancy=up)
        night = self.routines.night
        self.assertIsNone(self.routines.in_bed_ms)
        self.assertEqual((round(night["in_bed_ms"] / 60_000), night["up_at"], night["left_unseen"]), (1, None, True))

    def test_still_in_bed_at_the_summary_is_counted_to_then(self):
        run(self.routines, 1, minute=NIGHT)
        self.routines.note(*entered("bed"), 0, 23 * 60)
        summary = next(detail for kind, detail in run(self.routines, 1, start_min=630, minute=9 * 60 + 30) if kind == "routine.night_summary")
        self.assertEqual((summary["bed_at"], summary["up_at"], summary["in_bed_min"]), ("23:00", None, 630))
        self.routines.note(*left("bed"), 700 * MIN_MS, 10 * 60 + 40)
        self.assertEqual(self.routines.night["in_bed_ms"], 0)   # not the next night's

    def test_bed_times_are_not_kept_without_agreement(self):
        routines = Routines(settings(bathroom_on=True))
        routines.note(*entered("bed"), 0, 23 * 60)
        routines.note(*left("bed"), 400 * MIN_MS, 6 * 60)
        self.assertEqual((routines.night["bed_at"], routines.night["in_bed_ms"]), (None, 0))

    def test_it_comes_once(self):
        self.night_out(0)
        run(self.routines, 1, start_min=200, minute=9 * 60 + 30)
        self.assertEqual(kinds(run(self.routines, 5, start_min=205, minute=10 * 60)), [])

    def test_a_night_with_nothing_is_said_too(self):
        run(self.routines, 1, minute=NIGHT)
        notes = run(self.routines, 1, start_min=200, minute=9 * 60 + 30)
        self.assertEqual([detail["up"] for kind, detail in notes if kind == "routine.night_summary"], [0])

    def test_nobody_gets_one_who_did_not_ask(self):
        routines = Routines(DEFAULTS)
        run(routines, 1, minute=NIGHT)
        self.assertNotIn("routine.night_summary", kinds(run(routines, 1, start_min=200, minute=9 * 60 + 30)))


class Morning(unittest.TestCase):
    def setUp(self):
        self.routines = Routines(settings(morning_on=True, morning_by="10:00"))

    def test_nobody_seen_up_by_the_hour_is_raised_once(self):
        self.assertEqual(run(self.routines, 5, minute=9 * 60 + 59), [])
        notes = run(self.routines, 5, start_min=10, minute=10 * 60)
        self.assertEqual([detail["what"] for _, detail in notes], ["morning"])

    def test_someone_seen_out_of_bed_is_up(self):
        self.routines.note(*left("bed"), MIN_MS, MORNING)
        self.assertEqual(run(self.routines, 5, start_min=2, minute=10 * 60), [])

    def test_someone_seen_elsewhere_is_up(self):
        self.routines.note(*entered("path"), MIN_MS, MORNING)
        outside = lambda t: {**SEEN(t), "outside_beds": True}   # and seen there, outside every bed
        self.assertEqual(run(self.routines, 5, start_min=2, minute=10 * 60, occupancy=outside), [])

    def test_into_another_area_and_then_nobody_seen_is_not_yet_up(self):
        """Review 29A: a walkway drawn over the bed's edge, then a frame with nobody in it: taken for up."""
        self.routines.note(*entered("path"), MIN_MS, MORNING)
        self.assertEqual(kinds(run(self.routines, 5, start_min=2, minute=10 * 60)), ["routine.raised"])
        self.assertIsNotNone(self.routines.elsewhere_ms, "still waiting for someone seen outside every bed")
        outside = lambda t: {**SEEN(t), "outside_beds": True}
        self.assertEqual(kinds(run(self.routines, 1, start_min=8, minute=10 * 60, occupancy=outside)), ["routine.cleared"],
                         "seen up after all")

    def test_someone_seen_out_of_bed_with_nobody_in_it_is_up_whatever_the_areas_said(self):
        """B-095: their track lost in bed, they got up where no area is drawn: at 10:00, "has not been up yet"."""
        self.routines.note(*left("bed", lost=True), MIN_MS, MORNING)
        up = lambda t: {"state": "occupied", "since_ms": t, "up_out_of_bed": True}
        run(self.routines, 5, start_min=2, minute=7 * 60, occupancy=up)
        self.assertEqual(kinds(run(self.routines, 5, start_min=10, minute=10 * 60)), [])

    def test_a_walkway_drawn_over_the_bed_is_not_being_up(self):
        """Review 22A, B-095: lying in bed under a walkway drawn over it, the walkway's note made them up."""
        for first in ("bed", "path"):
            with self.subTest(first=first):
                routines = Routines(settings(morning_on=True, morning_by="10:00"))
                for kind in (first, "path" if first == "bed" else "bed"):
                    routines.note(*entered(kind, name=kind.title()), MIN_MS, MORNING)
                self.assertEqual(kinds(run(routines, 5, start_min=2, minute=10 * 60)), ["routine.raised"])

    def test_out_of_one_of_two_beds_drawn_over_each_other_is_not_being_up(self):
        """Review 23A: two bed areas over each other; out of the smaller, still in the larger, and up."""
        routines = Routines(settings(morning_on=True, morning_by="10:00"))
        routines.note(*entered("bed", name="Bed"), MIN_MS, 6 * 60)
        routines.note(*entered("bed", name="Inner"), MIN_MS, 6 * 60)
        routines.note(*left("bed", name="Inner"), 60 * MIN_MS, 7 * 60)
        in_bed = lambda t: {"state": "occupied", "since_ms": t, "in_bed": True}
        self.assertEqual(kinds(run(routines, 5, start_min=61, minute=10 * 60, occupancy=in_bed)), ["routine.raised"])
        routines = Routines(settings(morning_on=True, morning_by="10:00"))
        routines.note(*entered("bed", name="Bed"), MIN_MS, 6 * 60)
        routines.note(*left("bed", name="Bed"), 60 * MIN_MS, 7 * 60)
        self.assertEqual(run(routines, 5, start_min=61, minute=10 * 60), [], "out of every bed: up")

    def test_a_track_ending_in_bed_is_not_being_up(self):
        self.routines.note(*left("bed", lost=True), MIN_MS, MORNING)
        self.assertEqual(kinds(run(self.routines, 5, start_min=2, minute=10 * 60)), ["routine.raised"])

    def test_getting_up_at_night_is_not_this_morning(self):
        self.routines.note(*left("bed"), MIN_MS, NIGHT)
        self.assertEqual(kinds(run(self.routines, 5, start_min=2, minute=10 * 60)), ["routine.raised"])

    def test_getting_up_late_clears_it(self):
        routines = Routines(merged(DEFAULTS, {"routines": {"morning_on": True, "morning_by": "10:00"}, "night_path": {"to": "04:00"}}))
        run(routines, 1, minute=10 * 60)
        routines.settings["routines"]["morning_by"] = "23:00"
        notes = routines.note(*left("bed"), 5 * MIN_MS, 11 * 60)
        notes += routines.tick(5 * MIN_MS + 1000, 11 * 60, SEEN(0))   # up at the next look, nobody in bed (B-095)
        self.assertEqual(kinds(notes), ["routine.cleared"])

    def test_an_empty_room_is_someone_who_has_gone_out(self):
        self.assertEqual(run(self.routines, 5, minute=10 * 60, occupancy=lambda t: empty(0)), [])

    def test_it_is_asked_again_the_next_day(self):
        run(self.routines, 1, minute=10 * 60)
        self.routines.open.clear()
        run(self.routines, 1, start_min=10, minute=2 * 60)
        self.assertEqual(kinds(run(self.routines, 1, start_min=20, minute=10 * 60)), ["routine.raised"])


class Away(unittest.TestCase):
    def setUp(self):
        self.routines = Routines(settings(away_on=True, away_s=1800))

    def test_an_empty_room_goes_to_saving_after_the_wait(self):
        notes = run(self.routines, 40, occupancy=lambda t: empty(0))
        self.assertEqual(kinds(notes), ["routine.away"])

    def test_someone_coming_back_ends_it_and_says_for_how_long(self):
        run(self.routines, 60, occupancy=lambda t: empty(0))
        notes = run(self.routines, 1, start_min=61)
        self.assertEqual(kinds(notes), ["routine.back"])
        self.assertGreaterEqual(notes[0][1]["away_s"], 3600)

    def test_not_knowing_is_not_empty(self):
        self.assertEqual(run(self.routines, 60, occupancy=UNSURE), [])

    def test_someone_out_of_sight_in_the_bathroom_is_not_away(self):
        self.routines.note(*entered("bathroom"), 0, DAY)
        self.routines.note(*left("bathroom", lost=True), MIN_MS, DAY)
        notes = run(self.routines, 45, start_min=2, occupancy=lambda t: empty(MIN_MS))
        self.assertNotIn("routine.away", kinds(notes))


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


class LongDoNotDisturb(unittest.TestCase):
    def setUp(self):
        self.values = merged(DEFAULTS, {"guest": {"do_not_disturb": True}, "routines": {"dnd_on": True, "dnd_s": 3600}})
        self.routines = Routines(self.values)

    def test_a_long_do_not_disturb_is_mentioned_once(self):
        notes = run(self.routines, 90, step_min=10)
        self.assertEqual([detail["what"] for kind, detail in notes if kind == "routine.raised"], ["dnd"])

    def test_taking_it_off_clears_it(self):
        run(self.routines, 90, step_min=10)
        self.values["guest"]["do_not_disturb"] = False
        self.assertEqual(kinds(run(self.routines, 1, start_min=100)), ["routine.cleared"])

    def test_off_by_default_because_each_hotel_has_its_own_policy(self):
        routines = Routines(merged(DEFAULTS, {"guest": {"do_not_disturb": True}}))
        self.assertEqual(run(routines, 3000, step_min=100), [])


class Practice(unittest.TestCase):
    def test_practice_does_not_keep_anyone_waiting(self):
        routines = Routines(settings(bathroom_s=1800), shorten=60, practice=True)
        routines.note(*entered("bathroom"), 0, DAY)
        notes = routines.tick(31_000, DAY, empty(0))
        self.assertIn("routine.raised", kinds(notes))


class Guest(unittest.TestCase):
    def values(self, **guest):
        return merged(DEFAULTS, {"guest": {"make_up_room": True, **guest}, "routines": {"housekeeping_on": True, "housekeeping_s": 300}})

    def test_housekeeping_in_the_room_is_not_the_guest_coming_back(self):
        values = self.values()
        routines = Routines(values)
        run(routines, 40, occupancy=empty(0))
        values["guest"]["in_service"] = True
        self.assertEqual(kinds(run(routines, 30, start_min=41, occupancy=SEEN))[:1], ["routine.service"])
        self.assertNotIn("routine.back", kinds(run(routines, 30, start_min=72, occupancy=SEEN)))

    def test_someone_already_cleaning_does_not_get_told_it_is_ready(self):
        routines = Routines(self.values(in_service=True))
        self.assertNotIn("routine.housekeeping", kinds(run(routines, 30, occupancy=empty(0))))

    def test_finishing_says_so_once(self):
        values = self.values(in_service=True)
        routines = Routines(values)
        run(routines, 1)
        values["guest"]["in_service"] = False
        notes = run(routines, 2, start_min=2)
        self.assertEqual([detail for kind, detail in notes if kind == "routine.service"], [{"started": False}])

    def test_someone_in_a_room_marked_not_rented_is_mentioned(self):
        routines = Routines(self.values(rented=False))
        notes = run(routines, 12)
        self.assertEqual([detail["what"] for kind, detail in notes if kind == "routine.raised"], ["mismatch"])

    def test_not_while_housekeeping_is_in(self):
        routines = Routines(self.values(rented=False, in_service=True))
        self.assertNotIn("routine.raised", kinds(run(routines, 30)))

    def test_a_rented_room_empty_for_a_day_is_mentioned(self):
        routines = Routines(self.values())
        notes = run(routines, 1500, occupancy=empty(0), step_min=10)
        raised = [detail for kind, detail in notes if kind == "routine.raised"]
        self.assertEqual([(d["what"], d["empty"]) for d in raised], [("mismatch", True)])

    def test_a_hub_restarted_with_housekeeping_in_says_nothing_new(self):
        self.assertNotIn("routine.service", kinds(run(Routines(self.values(in_service=True)), 5)))

    def test_housekeeping_left_on_for_hours_is_mentioned(self):
        routines = Routines(self.values(in_service=True))
        notes = run(routines, 130, step_min=5)
        self.assertEqual([detail["what"] for kind, detail in notes if kind == "routine.raised"], ["service"])

    def test_someone_passing_through_a_room_marked_not_rented_is_not(self):
        routines = Routines(self.values(rented=False))
        notes = run(routines, 12, occupancy=lambda t_ms: {"state": "occupied", "since_ms": 0})
        self.assertNotIn("routine.raised", kinds(notes))

    def test_someone_asleep_in_a_room_marked_not_rented_is_mentioned(self):
        routines = Routines(self.values(rented=False))
        notes = run(routines, 30, occupancy=lambda t_ms: {"state": "occupied", "since_ms": 0, "resting": True})
        self.assertEqual([detail["what"] for kind, detail in notes if kind == "routine.raised"], ["mismatch"])

    def test_a_passer_by_is_not_mentioned_on_the_demo_timer_either(self):
        routines = Routines(merged(self.values(rented=False), {"demo_timer": True}))
        ticks = [routines.tick(i * 1000, DAY, {"state": "occupied", "since_ms": 0}) for i in range(600)]
        self.assertNotIn("routine.raised", [kind for notes in ticks for kind, _ in notes])

    def test_blips_do_not_repeat_the_mention_of_housekeeping_left_on(self):
        routines = Routines(self.values(in_service=True))
        run(routines, 130, step_min=5)
        notes = []
        for blip in range(4):
            notes += routines.note("zone.state", {"state": "unknown"}, (140 + blip) * MIN_MS, DAY)
            notes += routines.tick((140 + blip) * MIN_MS, DAY, SEEN((140 + blip) * MIN_MS))
        self.assertNotIn("routine.raised", kinds(notes))

    def test_it_clears_when_they_match_again(self):
        values = self.values(rented=False)
        routines = Routines(values)
        run(routines, 12)
        values["guest"]["rented"] = True
        self.assertIn(("routine.cleared", {"what": "mismatch", "reason": "ok"}), run(routines, 1, start_min=13))

    def test_nothing_is_said_of_a_room_that_is_marked_right(self):
        self.assertNotIn("routine.raised", kinds(run(Routines(self.values()), 60)))


class DemoTimer(unittest.TestCase):
    def test_a_wait_is_twenty_times_shorter(self):
        routines = Routines(merged(DEFAULTS, {"demo_timer": True, "guest": {"make_up_room": True}, "routines": {"housekeeping_on": True, "housekeeping_s": 300}}))
        self.assertEqual(kinds(routines.tick(15_000, DAY, empty(0))), ["routine.housekeeping"])

    def test_without_it_the_wait_is_the_wait(self):
        routines = Routines(merged(DEFAULTS, {"guest": {"make_up_room": True}, "routines": {"housekeeping_on": True, "housekeeping_s": 300}}))
        self.assertEqual(routines.tick(15_000, DAY, empty(0)), [])


class Silent(unittest.TestCase):
    def go(self, routines, minutes, reporting=False, start_min=0):
        notes = []
        for at in range(minutes + 1):
            notes += routines.tick((start_min + at) * MIN_MS, DAY, UNSURE, reporting)
        return notes

    def test_a_room_that_stops_reporting_is_mentioned_once(self):
        notes = self.go(Routines(settings()), 20)
        self.assertEqual([detail["what"] for kind, detail in notes if kind == "routine.raised"], ["silent"])

    def test_a_room_still_being_watched_is_not_silent(self):
        self.assertEqual(self.go(Routines(settings()), 20, reporting=True), [])

    def test_it_clears_when_reports_come_back(self):
        routines = Routines(settings())
        self.go(routines, 10)
        self.assertEqual(kinds(self.go(routines, 1, reporting=True, start_min=11)), ["routine.cleared"])

    def test_a_guest_who_paused_the_room_is_nobodys_business(self):
        routines = Routines(merged(DEFAULTS, {"privacy": {"paused": True}}))
        self.assertEqual(self.go(routines, 20), [])


class LeftAtNight(unittest.TestCase):
    def routines(self):
        return Routines(settings(left_on=True, left_s=180))

    def test_going_out_of_the_door_at_night_is_mentioned(self):
        routines = self.routines()
        routines.note(*left("door", lost=True), 0, NIGHT)
        notes = run(routines, 5, minute=NIGHT, occupancy=SEEN(-MIN_MS))
        self.assertEqual([detail["what"] for kind, detail in notes if kind == "routine.raised"], ["left"])

    def test_it_is_off_until_someone_turns_it_on(self):
        routines = Routines(settings())
        routines.note(*left("door", lost=True), 0, NIGHT)
        self.assertNotIn("routine.raised", kinds(run(routines, 5, minute=NIGHT, occupancy=SEEN(-MIN_MS))))

    def test_walking_past_the_door_is_not_leaving(self):
        routines = self.routines()
        routines.note(*left("door"), 0, NIGHT)
        self.assertNotIn("routine.raised", kinds(run(routines, 5, minute=NIGHT, occupancy=SEEN)))

    def test_nor_by_day(self):
        routines = self.routines()
        routines.note(*left("door", lost=True), 0, DAY)
        self.assertNotIn("routine.raised", kinds(run(routines, 5, minute=DAY, occupancy=SEEN(-MIN_MS))))

    def test_switching_it_off_ends_it(self):
        values = settings(left_on=True, left_s=180)
        routines = Routines(values)
        routines.note(*left("door", lost=True), 0, NIGHT)
        values["routines"]["left_on"] = False
        self.assertNotIn("routine.raised", kinds(run(routines, 5, minute=NIGHT, occupancy=SEEN(-MIN_MS))))

    def test_the_radar_going_down_ends_it(self):
        routines = self.routines()
        routines.note(*left("door", lost=True), 0, NIGHT)
        routines.note("zone.state", {"state": "unknown"}, 1000, NIGHT)
        self.assertNotIn("routine.raised", kinds(run(routines, 5, minute=NIGHT, occupancy=UNSURE)))

    def test_being_seen_again_ends_it(self):
        routines = self.routines()
        routines.note(*left("door", lost=True), 0, NIGHT)
        run(routines, 5, minute=NIGHT, occupancy=SEEN(-MIN_MS))
        self.assertEqual(kinds(run(routines, 1, start_min=6, minute=NIGHT)), ["routine.cleared"])


if __name__ == "__main__":
    unittest.main()
