import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.zones import EMPTY_MS, ZoneEngine, contains, heading

BED = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -1, "y0": 2, "x1": 1, "y1": 4}


def at(x, y, track=1, vx=0, vy=0):
    return {"id": track, "x_mm": int(x * 1000), "y_mm": int(y * 1000), "vx_mm_s": vx, "vy_mm_s": vy}


def run(engine, targets, start, seconds):
    """Feed the same targets at 10 frames a second; return the notes and the last time."""
    notes = []
    now = start
    for step in range(int(seconds * 10)):
        now = start + step * 100
        notes += engine.frame(targets, now)
    return notes, now


def names(notes):
    return [name for name, _ in notes]


def states(notes):
    return [detail["state"] for name, detail in notes if name == "zone.state"]


class Geometry(unittest.TestCase):
    def test_margin_widens_the_zone(self):
        self.assertFalse(contains(BED, 1.1, 3))
        self.assertTrue(contains(BED, 1.1, 3, .15))

    def test_heading_needs_real_movement(self):
        self.assertIsNone(heading({"vx_mm_s": 50, "vy_mm_s": 0}))
        self.assertEqual(heading({"vx_mm_s": 0, "vy_mm_s": 900}), "away")
        self.assertEqual(heading({"vx_mm_s": 0, "vy_mm_s": -900}), "toward")
        self.assertEqual(heading({"vx_mm_s": -900, "vy_mm_s": 0}), "left")


class Overlapping(unittest.TestCase):
    def test_the_area_held_is_by_its_kind_not_by_which_was_drawn_first(self):
        """B-049: a path drawn first over a sofa read someone lying on the sofa as on the floor."""
        path = {"id": "path", "name": "Path", "kind": "path", "x0": -2, "y0": 1, "x1": 2, "y1": 5}
        sofa = {"id": "sofa", "name": "Sofa", "kind": "sofa", "x0": -1, "y0": 2, "x1": 1, "y1": 4}
        for zones in ([path, sofa], [sofa, path], [path, BED, sofa]):
            engine = ZoneEngine([dict(z) for z in zones])
            run(engine, [at(0, 3)], 0, 2)
            self.assertEqual(engine.holding(1)["kind"], "sofa", [z["id"] for z in zones])
        engine = ZoneEngine([dict(path), dict(BED)])
        run(engine, [at(0, 3)], 0, 2)
        self.assertEqual(engine.holding(1)["kind"], "bed")
        run(engine, [at(1.5, 1.5)], 3000, 2)
        self.assertEqual(engine.holding(1)["kind"], "path", "only the path there")


class Occupancy(unittest.TestCase):
    def setUp(self):
        self.engine = ZoneEngine([BED])

    def state(self):
        return self.engine.snapshot()[0]["state"]

    def test_starts_unknown_not_empty(self):
        self.assertEqual(self.state(), "unknown")

    def test_a_passing_glimpse_does_not_enter(self):
        self.engine.frame([at(0, 3)], 0)
        self.engine.frame([at(0, 3)], 100)
        notes = self.engine.frame([at(3, 3)], 200)
        self.assertNotIn("zone.entered", names(notes))
        self.assertEqual(self.state(), "unknown")

    def test_entering_needs_a_sustained_track(self):
        notes, _ = run(self.engine, [at(0, 3)], 0, 1)
        self.assertEqual(names(notes).count("zone.entered"), 1)
        self.assertEqual(self.state(), "occupied")
        self.assertEqual(self.engine.snapshot()[0]["tracks"], [1])

    def test_empty_requires_fresh_frames_for_the_whole_hold(self):
        notes, _ = run(self.engine, [], 0, EMPTY_MS / 1000 - 1)
        self.assertEqual(states(notes), [])
        notes, _ = run(self.engine, [], EMPTY_MS - 1000, 1.5)
        self.assertEqual(states(notes), ["empty"])

    def test_leaving_needs_to_clear_the_margin_for_a_second(self):
        _, now = run(self.engine, [at(0, 3)], 0, 1)
        notes, now = run(self.engine, [at(1.1, 3)], now + 100, 3)
        self.assertNotIn("zone.left", names(notes))
        notes, _ = run(self.engine, [at(2, 3, vx=900)], now + 100, 2)
        left = [detail for name, detail in notes if name == "zone.left"]
        self.assertEqual(len(left), 1)
        self.assertEqual(left[0]["heading"], "right")

    def test_track_lost_in_the_zone_still_holds_it_occupied_for_a_while(self):
        _, now = run(self.engine, [at(0, 3)], 0, 1)
        notes, now = run(self.engine, [], now + 100, 5)
        self.assertIn("zone.left", names(notes))
        self.assertEqual(self.state(), "occupied")
        notes, _ = run(self.engine, [], now + 100, EMPTY_MS / 1000)
        self.assertEqual(states(notes), ["empty"])

    def test_lost_data_makes_occupied_unknown_never_empty(self):
        _, now = run(self.engine, [at(0, 3)], 0, 1)
        notes = self.engine.no_data(now + 2000)
        self.assertEqual(states(notes), ["unknown"])

    def test_lost_data_makes_empty_unknown_too(self):
        run(self.engine, [], 0, EMPTY_MS / 1000 + 1)
        self.assertEqual(self.state(), "empty")
        self.engine.no_data(20_000)
        self.assertEqual(self.state(), "unknown")

    def test_after_lost_data_empty_must_be_observed_again(self):
        run(self.engine, [], 0, EMPTY_MS / 1000 + 1)
        self.engine.no_data(20_000)
        notes, _ = run(self.engine, [], 30_000, 5)
        self.assertEqual(states(notes), [])
        self.assertEqual(self.state(), "unknown")

    def test_two_tracks_keep_the_zone_when_one_leaves(self):
        _, now = run(self.engine, [at(0, 3), at(.5, 3, track=2)], 0, 1)
        notes, _ = run(self.engine, [at(0, 3)], now + 100, 20)
        self.assertIn("zone.left", names(notes))
        self.assertEqual(states(notes), [])
        self.assertEqual(self.state(), "occupied")

    def test_new_layout_starts_over(self):
        run(self.engine, [at(0, 3)], 0, 1)
        self.engine.set_zones([{**BED, "id": "chair", "name": "Chair"}])
        self.assertEqual(self.engine.snapshot()[0]["state"], "unknown")
        self.assertEqual(self.engine.snapshot()[0]["tracks"], [])


if __name__ == "__main__":
    unittest.main()
