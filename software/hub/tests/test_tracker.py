from pathlib import Path
import math
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.tracker import (CEILING_M, COLD_MS, FAR_WALK_LOST_MS, MAX_ID, NEAR_M, RANGE_M, RANGE_MIN_M, STILL_BIRTH_MS,
                             STILL_LOST_MS, WALK_LOST_MS, Axis, Tracker, summarise)

FRAME_MS = 80
RADAR_H = 1.63


def body(x, y, n=7, height=1.2, speed=0.0, spread=.08, snr_db=22, rng=None):
    """n points of someone standing at (x, y) m, their middle height m over the floor, as the protocol lists points"""
    rng = rng or random.Random(1)
    return [[round((x + rng.gauss(0, spread)) * 1000), round((y + rng.gauss(0, spread)) * 1000),
             round((height - RADAR_H + rng.gauss(0, .15)) * 1000), round(speed * 1000), snr_db * 4] for _ in range(n)]


def run(tracker, frames, t0=0, floor=()):
    """frames: a list of each frame's points; floor: the tracks the Hub reads on the floor meanwhile. Returns the targets
    of the last frame and the time after it."""
    out = []
    t = t0
    for points in frames:
        out, _ = tracker.frame(t, points, floor)
        t += FRAME_MS
    return out, t


def still(x, y, seconds, **kw):
    rng = random.Random(7)
    return [body(x, y, rng=rng, **kw) for _ in range(int(seconds * 1000 / FRAME_MS))]


class Filter(unittest.TestCase):
    def test_an_axis_comes_to_where_it_is_measured(self):
        a = Axis(0.0)
        for _ in range(50):
            a.predict(.08)
            a.update(1.0, .05 ** 2)
        self.assertAlmostEqual(a.p, 1.0, delta=.02)

    def test_an_axis_learns_a_steady_speed(self):
        a = Axis(0.0)
        for k in range(1, 60):
            a.predict(.08)
            a.update(k * .08 * .8, .05 ** 2)
        self.assertAlmostEqual(a.v, .8, delta=.1)


class Births(unittest.TestCase):
    def test_someone_already_keeping_still_when_the_hub_starts_is_found(self):
        out, _ = run(Tracker(RADAR_H), still(0.0, 2.0, STILL_BIRTH_MS / 1000 + 2))
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["x_mm"] / 1000, 0.0, delta=.15)
        self.assertAlmostEqual(out[0]["y_mm"] / 1000, 2.0, delta=.15)

    def test_an_empty_room_has_nobody(self):
        out, _ = run(Tracker(RADAR_H), [[] for _ in range(100)])
        self.assertEqual(out, [])

    def test_someone_walking_in_is_found_and_followed(self):
        rng = random.Random(3)
        frames = [body(-2.0 + .8 * k * FRAME_MS / 1000, 2.0, speed=.8, rng=rng) for k in range(50)]
        out, _ = run(Tracker(RADAR_H), frames)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["x_mm"] / 1000, -2.0 + .8 * 49 * FRAME_MS / 1000, delta=.3)

    def test_two_people_keeping_still_apart_are_two(self):
        rng = random.Random(5)
        frames = [body(-.8, 2.0, rng=rng) + body(.8, 2.0, rng=rng) for _ in range(60)]
        out, _ = run(Tracker(RADAR_H), frames)
        self.assertEqual(len(out), 2)

    def test_one_body_is_one_person(self):
        rng = random.Random(6)
        frames = [body(0.0, 2.0, n=12, spread=.2, rng=rng) for _ in range(100)]
        out, _ = run(Tracker(RADAR_H), frames)
        self.assertEqual(len(out), 1)

    def test_a_faint_group_behind_someone_in_their_bearing_is_their_reflection(self):
        tracker = Tracker(RADAR_H)
        _, t = run(tracker, still(0.0, 1.0, STILL_BIRTH_MS / 1000 + 2, n=10))
        rng = random.Random(8)
        frames = [body(0.0, 1.0, n=10, rng=rng) + body(0.0, 2.6, n=2, speed=.5, rng=rng) for _ in range(80)]
        out, _ = run(tracker, frames, t)
        self.assertEqual(len(out), 1)
        self.assertLess(out[0]["y_mm"], 1500)

    def test_after_the_start_someone_still_beside_a_person_is_not_taken_in_without_walking(self):
        tracker = Tracker(RADAR_H)
        _, t = run(tracker, still(0.0, 1.5, COLD_MS / 1000 + 1))
        rng = random.Random(9)
        out, _ = run(tracker, [body(0.0, 1.5, rng=rng) + body(1.4, 1.5, n=4, rng=rng) for _ in range(60)], t)
        self.assertEqual(len(out), 1)


class Losses(unittest.TestCase):
    def test_someone_who_walks_out_goes_soon(self):
        rng = random.Random(3)
        tracker = Tracker(RADAR_H)
        out, t = run(tracker, [body(-2.0 + .8 * k * FRAME_MS / 1000, 2.0, speed=.8, rng=rng) for k in range(50)])
        self.assertEqual(len(out), 1)
        out, _ = run(tracker, [[] for _ in range(int(WALK_LOST_MS * 1.5 / FRAME_MS))], t)   # (2.7 m off: a little longer)
        self.assertEqual(out, [])

    def test_someone_keeping_still_is_kept_through_a_gap_with_no_points(self):
        tracker = Tracker(RADAR_H)
        out, t = run(tracker, still(0.0, 2.0, 6))
        self.assertEqual(len(out), 1)
        out, t = run(tracker, [[] for _ in range(int(10_000 / FRAME_MS))], t)
        self.assertEqual(len(out), 1)
        self.assertLess(10_000, STILL_LOST_MS)

    def test_track_numbers_stay_clear_of_the_node_summary_entries(self):
        tracker = Tracker(RADAR_H)
        tracker.next_id = MAX_ID
        out, _ = run(tracker, still(0.0, 2.0, STILL_BIRTH_MS / 1000 + 2))
        self.assertLessEqual(out[0]["id"], MAX_ID)


class Merges(unittest.TestCase):
    def test_two_tracks_on_one_body_lying_down_become_one(self):
        tracker = Tracker(RADAR_H)
        _, t = run(tracker, still(-.4, 2.0, 6, height=.25) + [])
        tracker.tracks[0].confirmed = True
        rng = random.Random(4)
        frames = [body(-.4, 2.0, n=4, height=.25, rng=rng) + body(.6, 2.0, n=4, height=.25, rng=rng) for _ in range(80)]
        out, _ = run(tracker, frames, t)
        self.assertEqual(len(out), 1)

    def test_someone_lying_down_beside_someone_standing_stays_two(self):
        """11/18 classroom: one lay down 0.85 m from someone standing; a lying body's reach is for two low tracks only"""
        tracker = Tracker(RADAR_H)
        rng = random.Random(10)
        walk_in = [body(-2.5 + 1.65 * k / 40, 2.4, speed=.8, rng=rng) + body(2.0 - 2.0 * k / 40, 2.6, speed=.8, rng=rng) for k in range(41)]
        out, t = run(tracker, walk_in + [body(-.85, 2.4, rng=rng) + body(0.0, 2.6, rng=rng) for _ in range(40)])
        self.assertEqual(len(out), 2)
        down = [body(-.85, 2.4, rng=rng) + body(0.0, 2.6, n=4, height=1.2 - .95 * k / 40, rng=rng) for k in range(41)]
        lying = [body(-.85, 2.4, rng=rng) + body(0.0, 2.6, n=4, height=.25, rng=rng) for _ in range(200)]
        out, _ = run(tracker, down + lying, t)
        self.assertEqual(len(out), 2)
        self.assertLess(min(o["z_mm"] for o in out) / 1000 + RADAR_H, .6)


class Floor(unittest.TestCase):
    """11/11 and 11/18 classrooms: lying still beside people standing, someone gives the radar almost no points. The
    Hub's posture rules say who is on the floor (frame's floor)."""

    def setUp(self):
        self.tracker = Tracker(RADAR_H)
        self.rng = random.Random(12)
        rng = self.rng
        walk_in = [body(-2.5 + 1.65 * k / 40, 2.4, speed=.8, rng=rng) + body(2.0 - 2.0 * k / 40, 2.6, speed=.8, rng=rng) for k in range(41)]
        out, t = run(self.tracker, walk_in + [body(-.85, 2.4, rng=rng) + body(0.0, 2.6, rng=rng) for _ in range(40)])
        self.id = self.lying(out)[0]["id"]
        self.floor = {self.id}
        _, t = run(self.tracker, [body(-.85, 2.4, rng=rng) + body(0.0, 2.6, n=6, height=1.2 - .95 * k / 30, rng=rng) for k in range(31)], t)
        _, self.t = run(self.tracker, [body(-.85, 2.4, rng=rng) + body(0.0, 2.6, n=6, height=.25, rng=rng) for _ in range(10)], t, self.floor)

    @staticmethod
    def lying(out):
        return [o for o in out if abs(o["x_mm"]) < 400]

    def test_someone_on_the_floor_is_kept_where_they_went_down_with_no_points_beside_someone_standing(self):
        rng = self.rng
        frames = [body(-.85, 2.4, rng=rng) + body(2.5 - 1.65 * k / 40, 2.6, speed=.8, rng=rng) for k in range(41)]
        frames += [body(-.85, 2.4, rng=rng) + body(.85, 2.6, rng=rng) for _ in range(int(120_000 / FRAME_MS))]
        out, _ = run(self.tracker, frames, self.t, self.floor)
        self.assertEqual(len(out), 3)
        lying = self.lying(out)
        self.assertEqual([o["id"] for o in lying], [self.id])
        self.assertAlmostEqual(lying[0]["y_mm"] / 1000, 2.6, delta=.3)

    def test_the_summary_of_someone_lying_is_of_their_own_points_not_their_neighbours(self):
        out, motions = None, None
        t = self.t
        for _ in range(20):
            out, motions = self.tracker.frame(t, body(-.85, 2.4, rng=self.rng) + body(0.0, 2.6, n=4, height=.25, rng=self.rng), self.floor)
            t += FRAME_MS
        k = next(i for i, o in enumerate(out) if o["id"] == self.id)
        self.assertGreater(motions[k]["near"], 0)
        self.assertLess(motions[k]["top_m"] + RADAR_H, .8)

    def test_someone_on_the_floor_is_held_still_though_their_points_spread_along_the_body(self):
        rng = self.rng
        lying = self.lying(run(self.tracker, [[]], self.t, self.floor)[0])[0]
        frames = [body(-.85, 2.4, rng=rng) + body(rng.uniform(-.7, .7), 2.6 + rng.uniform(-.3, .3), n=3, height=.25, spread=.3, rng=rng)
                  for _ in range(int(60_000 / FRAME_MS))]
        out, _ = run(self.tracker, frames, self.t + FRAME_MS, self.floor)
        now = next(o for o in out if o["id"] == self.id)
        self.assertLess(math.hypot(now["x_mm"] - lying["x_mm"], now["y_mm"] - lying["y_mm"]) / 1000, .45)

    def test_someone_getting_up_a_step_away_and_walking_off_leaves_nobody_down(self):
        rng = self.rng
        frames = [body(-.85, 2.4, rng=rng) for _ in range(10)]
        frames += [body(-.85, 2.4, rng=rng) + body(1.0 + .8 * k * FRAME_MS / 1000, 2.6, speed=.8, rng=rng) for k in range(30)]
        out, _ = run(self.tracker, frames, self.t, self.floor)   # (to 2.9 m across, 3.9 m off: the radar sees 4 m)
        self.assertEqual(len(out), 2)
        self.assertNotIn(self.id, [t.id for t in self.tracker.tracks])
        self.assertGreater(max(o["x_mm"] for o in out), 2000)

    def test_a_track_drawn_onto_someone_down_does_not_take_them_off_the_floor(self):
        """11/4 20:25: someone waving on the floor drew a track begun 1.2 m away onto them; it walked to them, not off"""
        rng = self.rng
        frames = [body(-.85, 2.4, rng=rng) + body(1.2 - 1.1 * k / 30, 2.6, speed=.8, n=4, height=.6, rng=rng) for k in range(31)]
        frames += [body(-.85, 2.4, rng=rng) + body(.1, 2.6, n=4, height=.6, speed=.5, rng=rng) for _ in range(60)]
        run(self.tracker, frames, self.t, self.floor)
        self.assertIn(self.id, [t.id for t in self.tracker.tracks])

    def test_arms_moving_on_the_floor_make_no_new_track_beside_someone_down(self):
        """11/18 17:25: falling, someone's arms made two tracks beside them and the fall was not seen as one"""
        rng = self.rng
        frames = [body(-.85, 2.4, rng=rng) + body(0.0, 2.6, n=4, height=.25, rng=rng) + body(.7, 2.7, n=4, height=.3, speed=1.0, rng=rng)
                  for _ in range(40)]
        out, _ = run(self.tracker, frames, self.t, self.floor)
        self.assertEqual(len(out), 2)

    def test_read_up_again_they_are_followed_again(self):
        rng = self.rng
        _, t = run(self.tracker, [body(-.85, 2.4, rng=rng) + body(0.0, 2.6, n=6, height=.25 + .95 * k / 40, rng=rng) for k in range(41)],
                   self.t, self.floor)
        out, _ = run(self.tracker, [body(-.85, 2.4, rng=rng) + body(.3 + .8 * k * FRAME_MS / 1000, 2.6, speed=.8, rng=rng) for k in range(20)], t)
        self.assertTrue(all(t.down_ms is None for t in self.tracker.tracks))
        me = next(o for o in out if o["id"] == self.id)
        self.assertGreater(me["x_mm"], 600)


class KeepingStill(unittest.TestCase):
    def test_a_sitter_whose_points_jump_about_does_not_coast_onto_the_person_beside_them(self):
        """11/18 t2-sit: two people sat 1.5 m apart; one gave 1 or 2 points a frame spread 0.9 m across, the filter read a
        speed of up to 0.9 m/s into that, and the track coasted onto the other sitter and was merged away"""
        tracker = Tracker(RADAR_H)
        rng = random.Random(31)
        left, right = (-.6, 2.2), (.9, 2.5)
        out, t = run(tracker, still(*left, STILL_BIRTH_MS / 1000 + 1, n=9, height=.9) )
        walk = [body(2.5 - 1.6 * k / 30, right[1], speed=.8, rng=rng) + body(*left, n=9, height=.9, rng=rng) for k in range(31)]
        out, t = run(tracker, walk + [body(*right, n=4, height=.9, rng=rng) + body(*left, n=9, height=.9, rng=rng) for _ in range(20)], t)
        self.assertEqual(len(out), 2)
        mine = max(out, key=lambda o: o["x_mm"])["id"]
        frames = []
        for i in range(400):
            pts = body(*left, n=9, height=.9, rng=rng)
            if i % 2 == 0:   # one or two points across the sitter, still (speed 0), in runs to one side then the other
                side = -.45 if (i // 12) % 2 else .3
                pts += [[round((right[0] + side + rng.uniform(-.1, .1)) * 1000), round(right[1] * 1000), -700, 0, 80]
                        for _ in range(rng.choice((1, 2)))]
            frames.append(pts)
        out, _ = run(tracker, frames, t)
        me = next((o for o in out if o["id"] == mine), None)
        self.assertIsNotNone(me)
        self.assertLess(abs(me["x_mm"] / 1000 - right[0]), .5)
        self.assertEqual(len(out), 2)


    def test_keeping_still_a_track_has_no_speed_to_coast_on(self):
        """what moved that track was its speed, read into points jumping about: still points give none"""
        tracker = Tracker(RADAR_H)
        rng = random.Random(32)
        out, t = run(tracker, still(.9, 2.5, STILL_BIRTH_MS / 1000 + 1, n=6, height=.9))
        track = tracker.tracks[0]
        for i in range(60):   # points in runs to one side and the other of them, all still
            side = -.45 if (i // 6) % 2 else .3
            run(tracker, [[[round((.9 + side + rng.uniform(-.1, .1)) * 1000), 2500, -700, 0, 80]]], t)
            t += FRAME_MS
        self.assertEqual((track.ax.v, track.ay.v), (0.0, 0.0))
        before = (track.x, track.y)
        run(tracker, [[] for _ in range(30)], t)
        self.assertLess(math.hypot(track.x - before[0], track.y - before[1]), .01)


class FarOff(unittest.TestCase):
    """11/18: someone sitting 3.9 m off, at the edge of the radar's range, gave about a point a frame"""

    def test_someone_still_far_off_with_a_point_a_frame_is_found_and_kept(self):
        tracker = Tracker(RADAR_H)
        rng = random.Random(41)
        frames = [body(.1, 3.9, n=1, height=.9, rng=rng) for _ in range(int(60_000 / FRAME_MS))]
        out, _ = run(tracker, frames)
        self.assertEqual(len(out), 1)

    def test_someone_who_walks_to_a_seat_far_off_and_goes_quiet_is_shown_there(self):
        """11/18 16:09, the '3 m' seat 4.0 m off: a track carried on past the radar's range is ended (11/10, people walking
        out), and the one sitting there is found again (on 11/18 a new track began on the spot 0.8 s later)"""
        tracker = Tracker(RADAR_H)
        rng = random.Random(42)
        walk = [body(0.0, 1.5 + 2.4 * k / 40, speed=.8, rng=rng) for k in range(41)]
        quiet = [[] for _ in range(int(5000 / FRAME_MS))]
        sitting = [body(0.0, 3.9, n=1, height=.9, rng=rng) for _ in range(int(20_000 / FRAME_MS))]
        out, t = run(tracker, walk)
        self.assertEqual(len(out), 1)
        out, _ = run(tracker, quiet + sitting, t)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(math.hypot(out[0]["x_mm"], out[0]["y_mm"] - 3900) / 1000, 0, delta=.5)

    def test_a_walker_is_not_carried_past_the_radars_range_and_goes_when_nobody_comes_back(self):
        """11/10 12:07: walking out of the far door, the points ended 3.7 m off and the track went on to 4.55 m"""
        tracker = Tracker(RADAR_H)
        rng = random.Random(43)
        out, t = run(tracker, [body(-1.0, 2.0 + 1.7 * k / 30, speed=.8, rng=rng) for k in range(31)])
        self.assertEqual(len(out), 1)
        for _ in range(int(3000 / FRAME_MS)):
            out, _ = tracker.frame(t, [])
            t += FRAME_MS
            for o in out:
                self.assertLessEqual(math.hypot(o["x_mm"], o["y_mm"]) / 1000, RANGE_M + .01)
        out, _ = run(tracker, [[] for _ in range(int(FAR_WALK_LOST_MS / FRAME_MS))], t)
        self.assertEqual(out, [])

    def test_a_walker_held_at_the_edge_of_the_range_takes_no_stray_point_inside(self):
        """11/10 12:08: held at the edge, ever less sure of the place, the track took a stray point 1.7 m in"""
        tracker = Tracker(RADAR_H)
        rng = random.Random(45)
        out, t = run(tracker, [body(-1.0, 2.0 + 1.7 * k / 30, speed=.8, rng=rng) for k in range(31)])
        number = out[0]["id"]
        out, t = run(tracker, [[] for _ in range(int(2000 / FRAME_MS))], t)
        out, _ = run(tracker, [[[150, 2490, -1400, 0, 88]] * 2 for _ in range(3)], t)
        self.assertNotIn(number, [o["id"] for o in out if math.hypot(o["x_mm"] - 150, o["y_mm"] - 2490) < 500])
        self.assertTrue(all(math.hypot(tr.x - .15, tr.y - 2.49) > 1.0 for tr in tracker.tracks if tr.id == number))

    def test_nobody_is_kept_still_beside_the_radar(self):
        """11/10: walking out past the radar's side, the points stopped 0.15 m in front of it and the track was shown 30 s;
        the chip keeps nobody still there (staticBoundaryBox from 0.5 m)"""
        tracker = Tracker(RADAR_H)
        rng = random.Random(44)
        out, t = run(tracker, [body(-1.0, 1.5 - 1.2 * k / 20, speed=.8, rng=rng) for k in range(21)])
        out, t = run(tracker, [body(-1.0, .3, n=3, rng=rng) for _ in range(int(2000 / FRAME_MS))], t)   # a moment there
        self.assertEqual(len(out), 1)
        out, _ = run(tracker, [[] for _ in range(int(4000 / FRAME_MS))], t)
        self.assertEqual(out, [])

    def test_as_few_points_close_by_are_nobody(self):
        tracker = Tracker(RADAR_H)
        rng = random.Random(41)
        frames = [body(.1, 1.8, n=1, height=.9, rng=rng) if i % 3 == 0 else [] for i in range(int(60_000 / FRAME_MS))]
        out, _ = run(tracker, frames)
        self.assertEqual(out, [])


class FallSpeed(unittest.TestCase):
    def test_a_fall_gives_the_speed_the_radar_reads_and_none_once_still(self):
        """the Hub's care sees a fall in a speed of 1.4 m/s or more that stops within 1.5 s"""
        tracker = Tracker(RADAR_H)
        out, t = run(tracker, still(0.0, 2.0, STILL_BIRTH_MS / 1000 + 1))
        rng = random.Random(51)
        speeds = []
        for i in range(8):   # going down fast: points moving 1.8 m/s
            out, _ = tracker.frame(t, body(0.0, 2.0, n=6, height=1.0 - i * .1, speed=1.8, rng=rng))
            t += FRAME_MS
            speeds.append(math.hypot(out[0]["vx_mm_s"], out[0]["vy_mm_s"]) / 1000)
        for i in range(20):  # still on the floor
            out, _ = tracker.frame(t, body(0.0, 2.0, n=4, height=.25, rng=rng))
            t += FRAME_MS
        self.assertGreaterEqual(max(speeds), 1.4)
        self.assertLessEqual(max(speeds), 2.5)   # the radar's 1.8 m/s across the floor, not a thousand times it
        self.assertLess(math.hypot(out[0]["vx_mm_s"], out[0]["vy_mm_s"]) / 1000, .2)


    def test_a_speed_read_down_to_the_floor_is_given_across_it(self):
        """the radar reads speed along its line of sight; 11/18 17:25, 1.35 m/s read 2.9 m off and 1.2 m down"""
        tracker = Tracker(RADAR_H)
        out, t = run(tracker, still(0.0, 2.9, STILL_BIRTH_MS / 1000 + 1, height=.3))
        out, _ = tracker.frame(t, [[0, 2900, round((.3 - RADAR_H) * 1000), 1350, 88]] * 5)
        across = 1.35 * math.hypot(2.9, .3 - RADAR_H) / 2.9
        self.assertAlmostEqual(math.hypot(out[0]["vx_mm_s"], out[0]["vy_mm_s"]) / 1000, across, delta=.02)
        self.assertGreaterEqual(across, 1.4)

    @staticmethod
    def down(tracker, rng):
        """someone standing 2.6 m off who goes down and lies there, read on the floor: their track and the time after"""
        out, t = run(tracker, still(0.0, 2.6, STILL_BIRTH_MS / 1000 + 2))
        number = out[0]["id"]
        _, t = run(tracker, [body(0.0, 2.6, n=6, height=1.2 - .95 * k / 30, rng=rng) for k in range(31)], t)
        _, t = run(tracker, [body(0.0, 2.6, n=6, height=.25, rng=rng) for _ in range(20)], t, {number})
        return number, t

    def test_someone_down_who_moves_one_way_on_the_floor_is_given_that_speed(self):
        """11/18 17:25: lying down took 4 s, then the body moved 1.35 m/s one way and stopped; the chip's track gave 1.69"""
        tracker = Tracker(RADAR_H)
        rng = random.Random(53)
        number, t = self.down(tracker, rng)
        out, _ = tracker.frame(t, body(0.0, 2.6, n=5, height=.25, speed=1.35, rng=rng), {number})
        self.assertGreaterEqual(math.hypot(out[0]["vx_mm_s"], out[0]["vy_mm_s"]) / 1000, 1.4)

    def test_someone_down_waving_from_the_floor_is_not_made_fast(self):
        """11/4 19:55: a wave from the floor went +1.75 then -1.75 m/s half a second apart, and has to read as a wave"""
        tracker = Tracker(RADAR_H)
        rng = random.Random(54)
        number, t = self.down(tracker, rng)
        top = 0.0
        for i in range(20):
            out, _ = tracker.frame(t, body(0.0, 2.6, n=5, height=.35, speed=1.75 if (i // 3) % 2 else -1.75, rng=rng), {number})
            t += FRAME_MS
            if i >= 3:   # once it has gone both ways
                top = max(top, math.hypot(out[0]["vx_mm_s"], out[0]["vy_mm_s"]) / 1000)
        self.assertLess(top, 1.4)

    def test_a_waving_arm_does_not_make_someone_fast(self):
        """the Hub's wave reading takes a fast track for someone walking"""
        tracker = Tracker(RADAR_H)
        out, t = run(tracker, still(0.0, 2.0, STILL_BIRTH_MS / 1000 + 1))
        rng = random.Random(52)
        top = 0.0
        for i in range(30):   # standing, an arm up moving 1.2 m/s
            pts = body(0.0, 2.0, n=6, height=1.1, rng=rng) + body(.25, 2.0, n=2, height=1.8, speed=1.2 if i % 2 else -1.2, rng=rng)
            out, _ = tracker.frame(t, pts)
            t += FRAME_MS
            top = max(top, math.hypot(out[0]["vx_mm_s"], out[0]["vy_mm_s"]) / 1000)
        self.assertLess(top, .7)


class NotDown(unittest.TestCase):
    def test_a_low_track_the_hub_does_not_read_on_the_floor_is_not_held(self):
        tracker = Tracker(RADAR_H)
        run(tracker, still(0.0, 2.0, STILL_BIRTH_MS / 1000 + 2, height=.25))
        self.assertTrue(tracker.tracks)
        self.assertTrue(all(t.down_ms is None for t in tracker.tracks))

    def test_a_track_never_upright_is_not_held_down_however_the_hub_reads_it(self):
        """11/10 morning, the room empty: tracks born low and still 4 m off, read on the floor, were held and asked about"""
        tracker = Tracker(RADAR_H)
        out, t = run(tracker, still(-1.0, 3.7, STILL_BIRTH_MS / 1000 + 2, height=.3))
        self.assertTrue(out)
        run(tracker, [[]], t, {o["id"] for o in out})
        self.assertTrue(all(tr.down_ms is None for tr in tracker.tracks))

    def test_points_behind_the_radar_are_reflections(self):
        tracker = Tracker(RADAR_H)
        out, _ = run(tracker, [[[1200, -400, -1300, 0, 88]] * 8 for _ in range(100)])
        self.assertEqual(out, [])


class Points(unittest.TestCase):
    def test_points_at_the_radar_above_the_ceiling_or_under_the_floor_are_left_out(self):
        tracker = Tracker(RADAR_H)
        bad = [[0, round(RANGE_MIN_M * 500), -500, 0, 88], [0, 2000, round((CEILING_M + .2) * 1000), 0, 88],
               [0, 2000, round(-(RADAR_H + .5) * 1000), 0, 88]]
        out, _ = run(tracker, [bad * 3 for _ in range(100)])
        self.assertEqual(out, [])

    def test_the_summary_of_a_track_is_the_nodes(self):
        target = {"id": 3, "x_mm": 0, "y_mm": 2000}
        points = [[0, 2000, -400, 0, 80], [100, 2100, -600, 500, 80], [0, 2000, 600, -400, 80], [0, 2000 + round(NEAR_M * 1000) + 10, 0, 0, 80]]
        m = summarise(target, points)
        self.assertEqual(m["track"], 3)
        self.assertEqual(m["near"], 3)
        self.assertEqual((m["toward"], m["away"]), (1, 1))
        self.assertAlmostEqual(m["height_m"], -0.133, places=3)
        self.assertAlmostEqual(m["top_m"], 0.6, places=3)
        self.assertEqual((m["raised"], m["raised_moving"]), (1, 1))
        self.assertAlmostEqual(m["mean_m_s"], 0.05, places=3)

    def test_the_summary_of_a_track_with_no_points_is_empty(self):
        m = summarise({"id": 1, "x_mm": 0, "y_mm": 2000}, [])
        self.assertEqual(m["near"], 0)
        self.assertEqual(m["top_m"], 0.0)

    def test_targets_come_nearest_first(self):
        rng = random.Random(11)
        frames = [body(.9, 3.0, rng=rng) + body(-.9, 1.2, rng=rng) for _ in range(60)]
        out, _ = run(Tracker(RADAR_H), frames)
        self.assertEqual(len(out), 2)
        ranges = [math.hypot(t["x_mm"], t["y_mm"]) for t in out]
        self.assertEqual(ranges, sorted(ranges))


if __name__ == "__main__":
    unittest.main()
