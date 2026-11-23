"""The floor rules against what the review of 11/23 found could end or stall a concern about someone down (Bug表
B-002..B-007, B-021, B-023, B-024): none of these may make a real floor event be missed, only delayed."""
from datetime import datetime
import unittest

from s2i_hub.care import ALERT, CHECK, CareWatch
from s2i_hub.settings import DEFAULTS, merged

from tests.test_care_gaps import ON_FLOOR, Room

STANDING = {"x_mm": 100, "y_mm": 2000, "z_mm": -170}
SOFA = {"id": "sofa", "name": "Sofa", "kind": "sofa", "x0": -1.0, "y0": 2.3, "x1": 1.0, "y1": 3.3}


def kinds(room):
    return [kind for _, kind, _ in room.notes if kind.startswith("care.")]


class LostOnTheFloor(unittest.TestCase):
    def test_a_track_lost_seconds_after_going_down_is_still_asked_about(self):
        """B-002: read on the floor at 8.5 s, the track lost at 13 s: dropped as a passing track, never asked."""
        room = Room()
        t = room.run(5_000, [{"id": 1, **STANDING, "vx_mm_s": 400}], 0)
        t = room.run(13_000, [{"id": 1, **ON_FLOOR}], t)
        room.run(300_000, [], t)
        self.assertEqual(kinds(room)[:2], ["care.check", "care.alert"])

    def test_a_gap_before_the_first_question_does_not_end_it(self):
        """B-003: 30 s on the floor, a 3 s gap, the radar no longer tracking them after: nothing was ever said."""
        room = Room()
        t = room.run(30_000, [{"id": 1, **ON_FLOOR}], 0)
        t = room.gap(t + 3000, t)
        room.run(400_000, [], t)
        self.assertEqual(kinds(room)[:2], ["care.check", "care.alert"])

    def test_a_flaky_link_cannot_keep_putting_the_question_off(self):
        """B-003: a 2.5 s gap every 30 s restarted the wait each time, so they were never asked."""
        room = Room()
        t = 0
        while t < 600_000:
            t = room.run(t + 30_000, [{"id": 1, **ON_FLOOR}], t)
            t = room.gap(t + 2500, t)
        self.assertIn("care.alert", kinds(room))

    def test_staff_are_told_on_time_while_the_radar_is_silent(self):
        """B-004: asked at 40 s, frames stopped at 50 s for 10 min: no alert until frames came back."""
        room = Room()
        t = room.run(50_000, [{"id": 1, **ON_FLOOR}], 0)
        room.gap(t + 600_000, t)
        alerts = [(when, detail) for when, kind, detail in room.notes if kind == "care.alert"]
        self.assertTrue(alerts)
        self.assertLessEqual(alerts[0][0], 130_000)
        self.assertTrue(alerts[0][1]["radar_silent"])

    def test_the_number_moving_to_someone_else_does_not_end_the_alarm(self):
        """B-005: staff told, the same track number jumped 2.4 m onto someone standing and the alarm was cleared."""
        room = Room()
        t = room.run(130_000, [{"id": 1, **ON_FLOOR}], 0)
        self.assertIn("care.alert", kinds(room))
        room.run(t + 10_000, [{"id": 1, "x_mm": 2500, "y_mm": 2000, "z_mm": -170}], t)
        self.assertNotIn("care.cleared", kinds(room))
        self.assertEqual(room.state.care.snapshot(t + 10_000)["stage"], ALERT)

    def test_getting_up_where_they_were_still_ends_it(self):
        room = Room()
        t = room.run(130_000, [{"id": 1, **ON_FLOOR}], 0)
        room.run(t + 10_000, [{"id": 1, "x_mm": 150, "y_mm": 2050, "z_mm": -170}], t)
        self.assertIn("care.cleared", kinds(room))


class SofaWithItsRulesOff(unittest.TestCase):
    def test_on_the_floor_in_a_sofa_area_with_the_sofa_rules_off_is_asked_about(self):
        """B-023: with beds and sofas off, nothing watched someone low in a sofa area at all."""
        noon = int(datetime(2026, 11, 22, 12, 0).timestamp() * 1000)
        room = Room([SOFA], merged(DEFAULTS, {"rest": {"enabled": False}}), start_ms=noon)
        inside = {"id": 1, "x_mm": 100, "y_mm": 2400, "z_mm": -1040}
        room.run(noon + 300_000, [inside], noon, step=500)
        self.assertEqual(kinds(room)[:2], ["care.check", "care.alert"])


def target(x, y, vx=0.0, track=1):
    return {"id": track, "x_mm": int(x * 1000), "y_mm": int(y * 1000), "vx_mm_s": int(vx * 1000), "vy_mm_s": 0}


class Watch(unittest.TestCase):
    def setUp(self):
        self.care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        self.notes = []

    def frames(self, start_ms, seconds, posture, x=1.0, vx=0.0):
        for i in range(int(seconds * 10)):
            self.notes += self.care.frame([target(x, 2, vx)], None, lambda _: False, start_ms + i * 100,
                                          posture=lambda _: posture, dropped=lambda _: False)
        return start_ms + int(seconds * 1000)

    def test_a_wave_before_falling_does_not_silence_the_floor(self):
        """B-021: a wave read while up set the watch quiet, and the floor timer never started."""
        t = self.frames(0, 3, "stand")
        self.care.waved(1)
        self.frames(t, 300, "floor")
        self.assertIn("care.check", [kind for kind, _ in self.notes])

    def test_an_acknowledged_person_is_not_asked_again_at_once(self):
        t = self.frames(0, 50, "floor")
        self.care.acknowledge()
        self.notes = []
        self.frames(t, 30, "floor")
        self.assertEqual(self.notes, [])

    def test_an_abrupt_stop_read_while_still_upright_counts_when_the_floor_follows(self):
        """B-024: the stop came while the posture still read standing; each upright reading made a new watch and lost
        it, so the fall waited 40 s instead of 20 s to be asked about."""
        t = self.frames(0, 2, "stand", vx=1.8)
        t = self.frames(t, 2, "stand")
        start = t
        self.frames(t, 30, "floor")
        asked = [i for i, (kind, _) in enumerate(self.notes) if kind == "care.check"]
        self.assertTrue(asked)
        self.assertTrue(self.notes[asked[0]][1]["abrupt"])
        self.assertLess(self.care.snapshot(start + 30_000)["still_s"], 40)


if __name__ == "__main__":
    unittest.main()
