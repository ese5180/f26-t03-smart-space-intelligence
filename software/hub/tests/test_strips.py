"""Where a light strip is, from the stops someone made beside it."""
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import strips
from s2i_hub.rooms import in_room

L_ROOM = [(0, 0), (5, 0), (5, 3), (3, 3), (3, 5), (0, 5)]
ALONG_FIRST_WALL = [(1.0, .35), (1.5, .32), (2.0, .38), (2.5, .35)]


class PlaceTests(unittest.TestCase):
    def test_stops_beside_a_wall_put_the_strip_on_it(self):
        found = strips.place(ALONG_FIRST_WALL, L_ROOM)
        self.assertEqual(found["wall"], 0)
        self.assertAlmostEqual(found["at"], 1.0, delta=.02)
        self.assertAlmostEqual(found["length"], 1.5, delta=.02)
        self.assertAlmostEqual(found["away_m"], .35, delta=.02)
        self.assertEqual(found["left_out"], 0)

    def test_a_stop_away_from_the_line_is_left_out(self):
        found = strips.place([(3.0, 2.5), *ALONG_FIRST_WALL, (2.0, 4.0)], L_ROOM)
        self.assertEqual(found["left_out"], 2)
        self.assertEqual((found["wall"], found["at"], found["length"]), (0, 1.0, 1.5))

    def test_one_stop_is_not_a_strip(self):
        self.assertIsNone(strips.place([(1, .3)], L_ROOM))
        self.assertIsNone(strips.place([], L_ROOM))

    def test_a_line_no_wall_runs_along_is_not_put_on_one(self):
        found = strips.place([(1, 1), (1.6, 1.6), (2.2, 2.2)], L_ROOM)
        self.assertIsNone(found["wall"])
        self.assertAlmostEqual(found["walked_m"], math.dist((1, 1), (2.2, 2.2)), delta=.02)

    def test_a_far_wall_does_not_carry_it(self):
        found = strips.place([(1, 2.0), (2, 2.0), (2.5, 2.0)], L_ROOM)
        self.assertIsNone(found["wall"])

    def test_a_strip_cannot_start_before_its_wall_does(self):
        found = strips.place([(-.2, .3), (.4, .3), (1.0, .3)], L_ROOM)
        self.assertEqual(found["at"], 0)
        self.assertAlmostEqual(found["length"], 1.0, delta=.02)

    def test_a_wall_the_other_way_round_still_gives_the_distance_from_its_first_corner(self):
        found = strips.place([(.3, 4.5), (.3, 3.5), (.3, 2.5)], L_ROOM)
        self.assertEqual(found["wall"], 5)        # (0, 5) to (0, 0)
        self.assertAlmostEqual(found["at"], .5, delta=.02)
        self.assertAlmostEqual(found["length"], 2.0, delta=.02)

    def test_the_line_keeps_the_order_the_stops_were_made_in(self):
        self.assertEqual(strips.on_line([(2.0, .3), (1.0, .3), (9, 9), (1.5, .3)]), [(2.0, .3), (1.0, .3), (1.5, .3)])


class MeasuredTests(unittest.TestCase):
    def test_the_measured_strip_replaces_the_drawn_one_and_keeps_its_height_and_leds(self):
        drawn = {"wall": 0, "at": .8, "length": 1.2, "height": 1.0, "leds": 30}
        other = {"wall": 2, "at": 0, "length": 1, "height": .3, "leds": 60}
        shape = {"outline": L_ROOM, "lights": [drawn, other]}
        made = strips.with_measured(shape, {"wall": 0, "at": 1.0, "length": 1.5})
        self.assertEqual(made["lights"], [{"wall": 0, "at": 1.0, "length": 1.5, "height": 1.0, "leds": 30}, other])   # the node's strip first (B-091)
        self.assertEqual(shape["lights"], [drawn, other])

    def test_a_new_strip_is_added_with_the_usual_height(self):
        made = strips.with_measured({"outline": L_ROOM}, {"wall": 1, "at": .5, "length": 1})
        self.assertEqual(made["lights"], [{"wall": 1, "at": .5, "length": 1, "height": strips.DEFAULT_HEIGHT_M, "leds": strips.DEFAULT_LEDS}])


class PracticeTests(unittest.TestCase):
    def test_practice_stops_are_inside_beside_the_longest_wall(self):
        stops = strips.practice_stops(L_ROOM)
        self.assertEqual(len(stops), 3)
        for x, y in stops:
            self.assertTrue(in_room(L_ROOM, x, y))
        found = strips.place(stops, L_ROOM)
        self.assertIn(found["wall"], (0, 5))
        self.assertAlmostEqual(found["away_m"], .35, delta=.02)

    def test_practice_walks_beside_the_strip_already_drawn(self):
        stops = strips.practice_stops(L_ROOM, [{"wall": 1, "at": .5, "length": 2, "height": .3, "leds": 60}])
        found = strips.place(stops, L_ROOM)
        self.assertEqual((found["wall"], found["at"], found["length"]), (1, .5, 2.0))

    def test_practice_keeps_away_from_the_wall_the_radar_stands_at(self):
        stops = strips.practice_stops(L_ROOM, radar={"x": 2.5, "y": 0})
        self.assertNotEqual(strips.place(stops, L_ROOM)["wall"], 0)


if __name__ == "__main__":
    unittest.main()
