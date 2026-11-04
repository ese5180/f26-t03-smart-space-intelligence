import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.parts import ARM, HEAD, LEG, TORSO, parts

RADAR_M = 1.46


def point(x_m, y_m, height_m, speed_mm_s=0):
    """In room coordinates with the radar at the origin, the way the Hub places them: height from the radar, in mm."""
    return [round(x_m * 1000), round(y_m * 1000), round((height_m - RADAR_M) * 1000), speed_mm_s, 40]


class Parts(unittest.TestCase):
    def standing(self, extra=()):
        body = [point(0, 2.0, h) for h in (.3, .5, .7, .95, 1.1, 1.25, 1.4, 1.55, 1.65, 1.7)]
        target = {"id": 1, "x_mm": 0, "y_mm": 2000}
        return parts([target], body + list(extra), (0, 0), RADAR_M, lambda track: "stand")["1"]

    def test_a_standing_body_from_the_feet_up(self):
        person = self.standing()
        labels = [p[3] for p in sorted(person["points"], key=lambda p: p[2])]
        self.assertEqual(labels[:3], [LEG, LEG, LEG])
        self.assertIn(TORSO, labels)
        self.assertEqual(labels[-1], HEAD)
        self.assertAlmostEqual(person["range_m"], 2.0)
        self.assertEqual(person["bearing_deg"], 0)

    def test_a_hand_out_to_the_side_is_an_arm(self):
        person = self.standing([point(.45, 2.0, 1.3, 400)])
        self.assertEqual(next(p for p in person["points"] if p[1] > .3)[3], ARM)

    def test_a_hand_over_the_head_is_an_arm(self):
        person = self.standing([point(0, 2.0, 1.95, 400)])
        self.assertEqual(max(person["points"], key=lambda p: p[2])[3], ARM)

    def test_sitting_the_legs_are_under_the_seat_line(self):
        body = [point(0, 1.6, h) for h in (.45, .5, .7, .85, 1.0, 1.15, 1.25)]
        person = parts([{"id": 2, "x_mm": 0, "y_mm": 1600}], body, (0, 0), RADAR_M, lambda track: "sit")["2"]
        self.assertEqual([p[3] for p in sorted(person["points"], key=lambda p: p[2])][:2], [LEG, LEG])
        self.assertEqual(person["hip_m"], .6)

    def test_points_by_someone_else_are_not_theirs(self):
        person = self.standing([point(1.5, 2.0, 1.2)])
        self.assertEqual(len(person["points"]), 10)

    def test_the_figure_is_their_height_standing_and_lower_sitting(self):
        target = {"id": 1, "x_mm": 0, "y_mm": 2000}
        body = [point(0, 2.0, h) for h in (.6, .9, 1.2)]
        standing = parts([target], body, (0, 0), RADAR_M, lambda track: "stand", 1.85)["1"]["figure"]
        self.assertEqual(standing["top"], 1.85)
        self.assertTrue(0 < standing["knee"] < standing["hip"] < standing["shoulder"] < standing["top"])
        self.assertEqual(standing["knee_ahead"], 0)
        sitting = parts([target], body, (0, 0), RADAR_M, lambda track: "sit", 1.85)["1"]["figure"]
        self.assertTrue(1.3 < sitting["top"] < 1.5)
        self.assertGreater(sitting["knee_ahead"], .3)
        self.assertIsNone(parts([target], body, (0, 0), RADAR_M, lambda track: "lie", 1.85)["1"]["figure"])
        self.assertIsNone(parts([target], body, (0, 0), RADAR_M, lambda track: "stand")["1"]["figure"])

    def test_facing_the_radar_is_toward_it(self):
        target = {"id": 1, "x_mm": 0, "y_mm": 2000}
        person = parts([target], [point(0, 2.0, 1.0)], (0, 0), RADAR_M, lambda track: "sit", 1.85, lambda track: [0, -1])["1"]
        self.assertEqual(person["facing"], [1, 0])
        person = parts([target], [point(0, 2.0, 1.0)], (0, 0), RADAR_M, lambda track: "sit", 1.85, lambda track: [1, 0])["1"]
        self.assertEqual(person["facing"], [0, 1])


if __name__ == "__main__":
    unittest.main()
