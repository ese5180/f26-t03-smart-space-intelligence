from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol
from s2i_hub.people import APART_MM, FORGET_MS, HEARD_FRAMES, HEARD_POINTS, HEARD_REACH_MM, MOVED_MM, RETURN_MS, People
from s2i_hub.state import GatewayState

GHOST = (750, 3500)
PERIOD_MS = 100


def track(track_id, x, y):
    return {"id": track_id, "x_mm": x, "y_mm": y}


def ids(people, *targets, t_ms=0):
    return [target["id"] for target in people.among(list(targets), t_ms)]


class SecondTrack(unittest.TestCase):
    def setUp(self):
        self.people = People()
        ids(self.people, track(1, 0, 700), t_ms=0)

    def test_the_first_track_in_an_empty_room_counts_at_once(self):
        self.assertEqual(ids(People(), track(1, 500, 2000)), [1])

    def test_of_two_tracks_found_together_the_nearer_counts_whatever_the_order(self):
        self.assertEqual(ids(People(), track(0, *GHOST), track(1, 0, 700)), [1])
        self.assertEqual(ids(People(), track(1, 0, 700), track(0, *GHOST)), [1])

    def test_a_track_that_stays_put_beside_a_person_does_not_count(self):
        for step in range(1, 100):
            jitter = step % 5 * 40
            self.assertEqual(ids(self.people, track(1, 0, 700), track(2, GHOST[0] + jitter, GHOST[1]), t_ms=step * PERIOD_MS), [1])

    def test_a_second_person_counts_once_they_have_walked_in(self):
        for step in range(1, 9):
            ids(self.people, track(1, 0, 700), track(2, -2000, 3000 - step * 100), t_ms=step * PERIOD_MS)
        self.assertEqual(ids(self.people, track(1, 0, 700), track(2, -2000, 3000 - MOVED_MM - 100), t_ms=900), [1, 2])

    def test_having_walked_they_may_sit_still(self):
        ids(self.people, track(1, 0, 700), track(2, -2000, 3000), t_ms=100)
        for step in range(2, 600):
            seen = ids(self.people, track(1, 0, 700), track(2, -2000, 3000 - MOVED_MM), t_ms=step * PERIOD_MS)
        self.assertEqual(seen, [1, 2])

    def test_the_doubtful_track_does_not_inherit_the_room_when_the_person_is_lost(self):
        ids(self.people, track(1, 0, 700), track(2, *GHOST), t_ms=100)
        self.assertEqual(ids(self.people, track(2, *GHOST), t_ms=200), [])


class Heard(unittest.TestCase):
    """11/1, 17:45: someone at the desk sat at 0.8 m from the radar for 107 s, their track full of points. Another person's track
    was running when it began, and sitting down is not walking, so the room showed nobody at all once the other track ended."""
    SEAT = track(2, -300, 800)
    AWAY = track(1, 2300, 1600)

    def setUp(self):
        self.people = People()
        self.people.among([self.AWAY], 0)

    def hear(self, *targets, frames=HEARD_FRAMES, on=2, points=HEARD_POINTS):
        for frame in range(1, frames + 1):
            seen = self.people.among(list(targets), frame * PERIOD_MS, {"track": on, "near": points})
        return [target["id"] for target in seen]

    def test_someone_who_sat_down_counts_once_the_radar_hears_them(self):
        self.assertEqual(self.hear(self.AWAY, self.SEAT, frames=HEARD_FRAMES - 1), [1])
        self.assertEqual(self.hear(self.AWAY, self.SEAT, frames=HEARD_FRAMES + 1), [1, 2])

    def test_they_count_when_the_other_track_has_gone(self):
        self.hear(self.AWAY, self.SEAT, frames=3)
        self.assertEqual(self.hear(self.SEAT), [2])

    def test_a_point_here_and_there_is_not_a_body(self):
        self.assertEqual(self.hear(self.AWAY, self.SEAT, points=HEARD_POINTS - 1, frames=50), [1])

    def test_points_on_another_track_say_nothing_of_this_one(self):
        self.assertEqual(self.hear(self.AWAY, self.SEAT, on=1, frames=50), [1])

    def test_a_false_track_far_from_the_radar_stays_false_however_loud(self):
        far = track(2, 700, HEARD_REACH_MM)
        self.assertEqual(self.hear(self.AWAY, far, frames=50), [1])

    def test_one_person_showing_as_two_tracks_stays_one(self):
        people = People()
        people.among([track(1, 0, 700)], 0)
        beside = track(2, APART_MM - 100, 700)
        for frame in range(1, 50):
            seen = people.among([track(1, 0, 700), beside], frame * PERIOD_MS, {"track": 2, "near": 6})
        self.assertEqual([target["id"] for target in seen], [1])


class SameTrackAgain(unittest.TestCase):
    def test_someone_the_tracker_lost_is_known_when_found_nearby(self):
        people = People()
        ids(people, track(1, 0, 700), t_ms=0)
        ids(people, track(1, 0, 700), track(2, -2000, 3000), t_ms=100)
        ids(people, track(1, 0, 700), track(2, -2000, 2000), t_ms=200)
        ids(people, track(1, 0, 700), t_ms=FORGET_MS + 1000)
        self.assertEqual(ids(people, track(1, 0, 700), track(3, -2000, 2300), t_ms=FORGET_MS + 1100), [1, 3])

    def test_that_memory_runs_out(self):
        people = People()
        ids(people, track(1, 0, 3000), t_ms=0)
        for t_ms in range(FORGET_MS + 100, RETURN_MS + 2 * FORGET_MS, FORGET_MS):
            ids(people, track(2, 0, 700), t_ms=t_ms)
        self.assertEqual(ids(people, track(2, 0, 700), track(3, 0, 3000), t_ms=t_ms + 100), [2])

    def test_a_freed_id_starts_again(self):
        people = People()
        ids(people, track(1, 0, 700), track(2, 0, 2000), t_ms=0)
        ids(people, track(1, 0, 700), track(2, 0, 3000), t_ms=100)
        self.assertEqual(ids(people, track(1, 0, 700), t_ms=100 + FORGET_MS + 1), [1])
        self.assertEqual(ids(people, track(1, 0, 700), track(2, -2500, 1000), t_ms=100 + FORGET_MS + 100), [1])


class InTheState(unittest.TestCase):
    def setUp(self):
        self.state = GatewayState("gw-1", "gateway", "10.0.0.2:7402", zones=[
            {"id": "bedside", "name": "Bedside", "kind": "bed", "x0": .3, "x1": 1.2, "y0": 3.2, "y1": 3.9}])
        self.state.connection(True, 0)
        self.seq = 0

    def frame(self, *targets):
        self.seq += 1
        targets = [{**t, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0} for t in targets]
        packet = {"kind": protocol.TARGETS, "gateway_boot_id": 1, "gateway_seq": self.seq, "gateway_uptime_ms": self.seq * PERIOD_MS,
                  "source": "live_radar", "seq": self.seq, "frame": self.seq, "targets": targets}
        return self.state.packet(packet, self.seq * PERIOD_MS)

    def test_a_ghost_is_no_figure_and_fills_no_area(self):
        for _ in range(40):
            self.frame(track(1, 0, 700), track(2, *GHOST))
        self.assertEqual([t["id"] for t in self.state.frame["targets"]], [1])
        self.assertNotEqual(next(z for z in self.state.zones.snapshot() if z["id"] == "bedside")["state"], "occupied")

    def test_a_new_boot_starts_with_a_clean_slate(self):
        self.frame(track(1, 0, 700), track(2, *GHOST))
        self.state._rebooted({"gateway_boot_id": 2, "gateway_uptime_ms": 1000}, 500)
        self.assertEqual(self.state.people.tracks, {})


if __name__ == "__main__":
    unittest.main()
