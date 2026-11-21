"""What the radar does to a concern under way (fourth review, 11/21), through GatewayState as the Hub feeds it."""
import unittest

from s2i_hub import protocol as p
from datetime import datetime

from s2i_hub.rooms import DEFAULT_RADAR
from s2i_hub.settings import DEFAULTS, merged
from s2i_hub.state import GatewayState

ON_FLOOR = {"x_mm": 100, "y_mm": 2000, "z_mm": -1040}
STANDING_FAR = {"x_mm": 2000, "y_mm": 3500, "z_mm": -170}


class Room:
    def __init__(self, zones=(), settings=None, start_ms=0):
        self.state = GatewayState("gw-1", "gateway", "x", list(zones), settings or DEFAULTS, {**DEFAULT_RADAR, "height": 1.63})
        self.state.connection(True, start_ms)
        self.seq = 0
        self.notes = []

    def run(self, until_ms, targets, t_ms, step=100):
        tick = t_ms
        while t_ms < until_ms:
            self.seq += 1
            packet = {"kind": p.TARGETS, "gateway_boot_id": 1, "gateway_seq": self.seq, "gateway_uptime_ms": 1000,
                      "source": "live_radar", "seq": self.seq & 0xFFFF, "frame": self.seq, "targets": targets}
            self.notes += [(t_ms, kind, detail) for kind, detail in self.state.packet(packet, t_ms)]
            if t_ms - tick >= 1000 or step >= 1000 or tick == t_ms:
                tick = t_ms
                self.notes += [(t_ms, kind, detail) for kind, detail in self.state.tick(t_ms)]
            t_ms += step
        return t_ms

    def gap(self, until_ms, t_ms):
        """No frames, the Hub still ticking: the areas go unknown after 2 s."""
        while t_ms < until_ms:
            self.notes += [(t_ms, kind, detail) for kind, detail in self.state.tick(t_ms)]
            t_ms += 100
        return t_ms

    def kinds(self):
        return [kind for _, kind, _ in self.notes if kind.startswith("care.")]


class TrackNumbersComeBack(unittest.TestCase):
    def test_someone_else_given_the_lost_number_does_not_end_the_alarm(self):
        room = Room()
        t = room.run(150_000, [{"id": 1, **ON_FLOOR}], 0)
        t = room.run(210_000, [], t)              # the radar drops the person on the floor
        self.assertEqual(room.state.care.snapshot(t)["stage"], "alert")
        t = room.run(240_000, [{"id": 1, **STANDING_FAR}], t)   # number 1 again, someone else 2.5 m away, standing
        self.assertNotIn("care.cleared", room.kinds())
        self.assertEqual(room.state.care.snapshot(t)["stage"], "alert")
        self.assertEqual(list(room.state.open_concerns().values()), ["alert"])

    def test_the_same_person_coming_back_where_they_were_still_ends_it_by_getting_up(self):
        room = Room()
        t = room.run(150_000, [{"id": 1, **ON_FLOOR}], 0)
        t = room.run(160_000, [], t)
        room.run(175_000, [{"id": 1, "x_mm": 150, "y_mm": 2050, "z_mm": -170}], t)
        self.assertIn("care.cleared", room.kinds())


class UpAtNight(unittest.TestCase):
    def test_getting_up_after_the_sleepers_track_was_lost_is_a_night_trip(self):
        """Fourth review, 11/21: the radar lets a still sleeper go; a new track on them as they got up reset when they
        went to bed, so getting up never counted and the night-up rule never asked."""
        bed = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -1.5, "y0": 3.0, "x1": 0.5, "y1": 5.0}
        start = int(datetime(2026, 11, 21, 23, 0).timestamp() * 1000)
        room = Room([bed], merged(DEFAULTS, {"routines": {"night_on": True}}), start)
        t = room.run(start + 10_000, [{"id": 1, "x_mm": 2000, "y_mm": 2000, "z_mm": -170, "vx_mm_s": 400}], start)
        t = room.run(t + 60_000, [{"id": 1, "x_mm": -500, "y_mm": 4000, "z_mm": -720}], t)
        t = room.run(t + 2 * 3_600_000, [], t, step=500)                         # asleep, the track let go
        t = room.run(t + 3000, [{"id": 2, "x_mm": -500, "y_mm": 4000, "z_mm": -720}], t)   # a new track as they get up
        t = room.run(t + 5000, [{"id": 2, "x_mm": 1500, "y_mm": 1500, "z_mm": -170, "vx_mm_s": 600}], t)
        room.run(t + 45 * 60_000, [{"id": 2, "x_mm": 1500, "y_mm": 1500, "z_mm": -170}], t, step=500)
        night = [kind for _, kind, detail in room.notes if detail.get("rule") == "night"]
        self.assertEqual(night, ["care.check", "care.alert"])


class Gaps(unittest.TestCase):
    def test_a_three_second_gap_does_not_end_a_question_about_someone_on_the_floor(self):
        """Fourth review, 11/21: the radar dropped them, they were asked, a 3 s gap came, and staff were never told."""
        with_gap, without = Room(), Room()
        for room, gap in ((with_gap, True), (without, False)):
            t = room.run(30_000, [{"id": 1, **ON_FLOOR}], 0)
            t = room.run(60_000, [], t)
            if gap:
                t = room.gap(63_000, t)
            room.run(10 * 60_000, [], t)
        self.assertNotIn("care.unknown", with_gap.kinds())
        alarm = [when for when, kind, _ in with_gap.notes if kind == "care.alert"]
        self.assertEqual(alarm, [when for when, kind, _ in without.notes if kind == "care.alert"])
        self.assertTrue(alarm)


if __name__ == "__main__":
    unittest.main()
