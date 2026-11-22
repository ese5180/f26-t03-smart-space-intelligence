from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol
from s2i_hub.people import (APART_MM, FORGET_MS, FOUND_SINCE_MS, HEARD_FRAMES, HEARD_POINTS, HEARD_REACH_MM, MOVED_MM, MOVING_MS,
                            MOVING_POINTS, QUIET_MS, RETURN_MS, GHOST_MS, TWIN_FRAMES, WOBBLE_MM, People, Steady)
from s2i_hub.state import GatewayState

GHOST = (750, 3500)
PERIOD_MS = 100


def track(track_id, x, y):
    return {"id": track_id, "x_mm": x, "y_mm": y}


def spot_of(target):
    return target["x_mm"], target["y_mm"]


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


class KeptAlive(unittest.TestCase):
    """11/11 in a classroom: two and three people standing 2.4 to 2.8 m from the radar, one of them not counted for whole steps.
    The tracker had begun their track again when tracks swapped over, it had not walked, and it was too far out to be heard,
    though the radar moved it with points every frame, as it does a body."""

    def setUp(self):
        self.people = People()
        self.t_ms = 0

    def run_with(self, counted, x, y, frames, still=False):
        if not self.t_ms:
            self.people.among([track(1, *counted)], 0)
        for _ in range(frames):
            self.t_ms += PERIOD_MS
            wobble = 0 if still else (self.t_ms // PERIOD_MS % 3 - 1) * 30
            targets = [track(1, *counted), track(2, x + wobble, y)]
            seen = self.people.among(targets, self.t_ms, [{"track": 1, "near": 20}, {"track": 2, "near": 6}])
        return [target["id"] for target in seen]

    def test_a_far_track_the_radar_keeps_moving_with_points_counts_after_three_seconds(self):
        self.assertEqual(self.run_with((-1000, 2200), 900, 2500, 25), [1])
        self.assertEqual(self.run_with((-1000, 2200), 900, 2500, 15), [1, 2])

    def test_one_the_radar_does_not_move_stays_doubtful(self):
        self.assertEqual(self.run_with((-1000, 2200), 900, 2500, 60, still=True), [1])

    def test_one_where_a_counted_person_would_be_reflected_stays_doubtful(self):
        self.assertEqual(self.run_with((300, 1200), 650, 2700, 60), [1])

    def test_one_further_out_than_the_far_reach_stays_doubtful(self):
        self.assertEqual(self.run_with((-1000, 2200), 900, 3300, 60), [1])

    def test_nobody_else_counted_means_the_rule_does_not_apply(self):
        people = People()
        people.among([track(1, -1000, 2200)], 0)
        for frame in range(1, 40):   # the person's track ends: the far one alone is not taken for a body this way
            seen = people.among([track(2, 900 + (frame % 3 - 1) * 30, 2500)], frame * PERIOD_MS, [{"track": 2, "near": 6}])
        self.assertEqual(people._kept_alive(people.tracks[2], track(2, 900, 2500), []), False)


class SlidingAlone(unittest.TestCase):
    """11/1, 19:18:43: someone sitting at (-0.2, 0.8), and their track slid to a reflection at (-1.5, 1.4) with no fast point."""
    SEAT = (-200, 800)
    REFLECTION = (-1500, 1400)

    def setUp(self):
        self.steady = Steady()
        self.t_ms = 0

    def frame(self, x, y, fast=0, tid=1, others=()):
        """One frame of a track the radar node is talking about."""
        self.t_ms += PERIOD_MS
        motion = {"track": tid, "near": 3, "toward": fast, "away": 0}
        seen = self.steady.among([{**track(tid, x, y), "z_mm": -300}, *others], self.t_ms, motion)
        return {t["id"]: (t["x_mm"], t["y_mm"]) for t in seen}

    def slide(self, tid=1):
        for step in range(30):
            done = step / 29
            seen = self.frame(round(self.SEAT[0] + done * (self.REFLECTION[0] - self.SEAT[0])), round(self.SEAT[1] + done * (self.REFLECTION[1] - self.SEAT[1])), tid=tid)
        return seen

    def test_a_track_sliding_off_leaves_the_person_where_they_are(self):
        self.frame(*self.SEAT)
        self.assertEqual(self.slide()[1], self.SEAT)

    def test_its_height_stays_behind_too(self):
        self.frame(*self.SEAT)
        self.slide()
        self.t_ms += PERIOD_MS
        seen = self.steady.among([{**track(1, *self.REFLECTION), "z_mm": 0, "vx_mm_s": 40}], self.t_ms, {"track": 1, "near": 3, "toward": 0, "away": 0})
        self.assertEqual((seen[0]["z_mm"], seen[0]["vx_mm_s"]), (-300, 0))

    def test_a_track_coming_nearer_is_believed_without_speed(self):
        """A reflection is always further off than what it reflects."""
        self.frame(*self.REFLECTION)
        self.assertEqual(self.frame(*self.SEAT)[1], self.SEAT)

    def test_a_fidget_does_not_settle_them_on_the_reflection(self):
        self.frame(*self.SEAT)
        self.slide()
        self.assertEqual(self.frame(*self.REFLECTION, fast=MOVING_POINTS - 1)[1], self.SEAT)

    def test_a_held_track_is_owned_up_to(self):
        self.frame(*self.SEAT)
        self.assertFalse(self.steady.holding(1))
        self.slide()
        self.assertTrue(self.steady.holding(1))

    def test_a_small_wobble_still_shows(self):
        self.frame(*self.SEAT)
        wobble = (self.SEAT[0] + WOBBLE_MM - 100, self.SEAT[1])
        self.assertEqual(self.frame(*wobble)[1], wobble)

    def test_someone_walking_is_followed(self):
        self.frame(0, 800)
        for step in range(1, 40):
            seen = self.frame(0, 800 + step * 100, fast=2)
        self.assertEqual(seen[1], (0, 800 + 39 * 100))

    def test_they_stay_where_they_stopped(self):
        for step in range(40):
            self.frame(0, 800 + step * 100, fast=2)
        for _ in range(MOVING_MS // PERIOD_MS + 1):
            self.frame(0, 4700)
        self.assertEqual(self.frame(0, 4700)[1], (0, 4700))

    def test_a_little_speed_is_not_enough_to_call_it_moving(self):
        self.frame(*self.SEAT)
        for step in range(30):
            seen = self.frame(self.SEAT[0] - step * 50, self.SEAT[1], fast=int(step == 3) * (MOVING_POINTS - 1))
        self.assertEqual(seen[1], self.SEAT)

    def test_a_source_that_says_nothing_of_its_points_is_left_alone(self):
        steady = Steady()
        steady.among([track(1, *self.SEAT)], 100)
        self.assertEqual(steady.among([track(1, *self.REFLECTION)], 200), [track(1, *self.REFLECTION)])

    def test_a_track_beside_them_has_found_them(self):
        self.frame(*self.SEAT)
        self.slide()
        self.assertEqual(self.frame(*self.REFLECTION, others=[track(2, -300, 800)]), {2: (-300, 800)})

    def test_someone_already_beside_them_is_not_their_reflection(self):
        """11/2 in class: three people stood within a metre of each other, and a track that wobbled off its person was
        handed to a neighbour who had been there all along, so one of the three was not shown for 30% of the frames."""
        neighbour = track(2, -300, 1500)
        for _ in range(FOUND_SINCE_MS // PERIOD_MS + 10):
            self.frame(*self.SEAT, others=[neighbour])
        for step in range(30):
            done = step / 29
            seen = self.frame(round(self.SEAT[0] + done * (self.REFLECTION[0] - self.SEAT[0])),
                              round(self.SEAT[1] + done * (self.REFLECTION[1] - self.SEAT[1])), others=[neighbour])
        self.assertEqual(seen, {1: self.SEAT, 2: (-300, 1500)})

    def test_they_go_where_that_track_goes(self):
        """Getting up gives a new track, and the reflection left behind must not stay in the seat as a second person."""
        self.frame(*self.SEAT)
        self.slide()
        for step in range(40):
            self.t_ms += PERIOD_MS
            seen = self.steady.among([track(1, *self.REFLECTION), track(2, -300 + step * 100, 800)], self.t_ms, {"track": 2, "near": 3, "toward": 2, "away": 0})
        self.assertEqual([t["id"] for t in seen], [2])

    def test_someone_walking_past_does_not_take_their_place(self):
        self.frame(*self.SEAT)
        self.slide()
        for step in range(46):
            self.t_ms += PERIOD_MS
            seen = self.steady.among([track(1, *self.REFLECTION), track(2, 2500 - step * 100, 800)], self.t_ms, {"track": 2, "near": 3, "toward": 2, "away": 0})
        self.assertEqual({t["id"]: spot_of(t) for t in seen}, {1: self.SEAT, 2: (-2000, 800)})

    def test_someone_the_node_is_not_talking_about_is_followed(self):
        self.frame(2000, 3000)
        for step in range(1, 30):
            self.t_ms += PERIOD_MS
            seen = self.steady.among([track(1, 2000, 3000 - step * 100), track(2, 0, 700)], self.t_ms, {"track": 2, "near": 3, "toward": 0, "away": 0})
        self.assertEqual(spot_of(seen[0]), (2000, 3000 - 29 * 100))

    def test_a_new_track_on_the_reflection_is_still_them(self):
        self.frame(*self.SEAT)
        self.slide()
        self.t_ms += FORGET_MS + PERIOD_MS
        self.assertEqual(self.frame(*self.REFLECTION, tid=2), {2: self.SEAT})

    def test_that_memory_runs_out(self):
        self.frame(*self.SEAT)
        self.slide()
        self.t_ms += RETURN_MS + FORGET_MS
        self.frame(0, 3000, tid=3)
        self.t_ms += PERIOD_MS
        self.assertEqual(self.frame(*self.REFLECTION, tid=2)[2], self.REFLECTION)


def summed(*counts):
    """What a node from 11/2 says of each track: (track id, points round it)."""
    return [{"track": track_id, "near": near, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": 0, "top_m": 0} for track_id, near in counts]


class HeardDown(unittest.TestCase):
    """11/11 in class: someone lay down 1.7 m from a person standing, and from 8 s on their track had no points; it was
    hidden as hollow for the rest of the 40 s. With tracking.heard_down on, a track heard going down is kept."""
    RADAR = 1.46
    LYING = (-740, 2000)
    STANDER = (970, 2460)

    def at(self, track_id, spot, height_m):
        return {"id": track_id, "x_mm": spot[0], "y_mm": spot[1], "z_mm": round((height_m - self.RADAR) * 1000)}

    def told(self, track_id, near, points_m):
        return {"track": track_id, "near": near, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": points_m - self.RADAR, "top_m": 0}

    def room(self, people, lying):
        """Both in, the stander walking in, then the other going down as lying(ms from going down) says: (track height,
        points on it, their mean height). Returns the ids shown at the end."""
        t, seen = 0, []
        for i in range(30):   # the stander walks in from 3 m to the side; the other stands with points
            x = 3000 - i * (3000 - self.STANDER[0]) // 29
            people.among([self.at(1, self.LYING, 1.2), self.at(2, (x, self.STANDER[1]), 1.2)], t,
                         [self.told(1, 8, 1.1), {**self.told(2, 8, 1.1), "toward": 3}])
            t += PERIOD_MS
        for i in range(20):
            people.among([self.at(1, self.LYING, 1.2), self.at(2, self.STANDER, 1.2)], t, [self.told(1, 8, 1.1), self.told(2, 8, 1.1)])
            t += PERIOD_MS
        for k in range(int((GHOST_MS + 5000) / PERIOD_MS)):
            height, near, points = lying(k * PERIOD_MS)
            seen = [x["id"] for x in people.among([self.at(1, self.LYING, height), self.at(2, self.STANDER, 1.2)], t,
                                                  [self.told(1, near, points), self.told(2, 8, 1.1)])]
            t += PERIOD_MS
        return seen

    @staticmethod
    def lay_down(ms):
        """down with points in 2 s, the body's points low too, then none"""
        if ms < 2000:
            return 1.2 - ms / 2000 * 1.1, 8, 1.1 - ms / 2000 * .9
        return (.1, 4, .2) if ms < 2500 else (.07, 0, .2)

    @staticmethod
    def left_sinking(ms):
        """a track left behind: its points stop, then its height sinks with none on it"""
        return max(.07, 1.2 - ms / 2000 * 1.1), 0, 1.1

    @staticmethod
    def walked_off_low(ms):
        """11/5 21:46: walking off, a second of points at walking height while the track reads low, then none"""
        return (.3, 3, .9) if ms < 1000 else (.3, 0, .9)

    def people(self, on):
        people = People()
        people.heard_down = on
        return people

    def test_off_someone_lying_with_no_points_beside_another_is_hidden_as_before(self):
        self.assertEqual(self.room(self.people(False), self.lay_down), [2])

    def test_on_someone_heard_going_down_is_kept_with_no_points(self):
        self.assertEqual(sorted(self.room(self.people(True), self.lay_down)), [1, 2])

    def test_on_a_track_left_behind_that_sinks_with_no_points_is_hidden_as_before(self):
        self.assertEqual(self.room(self.people(True), self.left_sinking), [2])

    def test_on_a_track_low_with_points_at_walking_height_is_hidden_as_before(self):
        self.assertEqual(self.room(self.people(True), self.walked_off_low), [2])

    def test_on_walking_out_to_the_edge_low_is_hidden_as_before(self):
        """11/18 16:29 in class: someone walked 3 m out to the side of the radar's view, upright now and then, and the
        track was left there 0.5 m up with low points; it is not someone gone down where they stood"""
        people = self.people(True)
        t = 0
        for i in range(30):
            people.among([self.at(1, self.LYING, 1.2), self.at(2, self.STANDER, 1.2)], t, [self.told(1, 8, 1.1), self.told(2, 8, 1.1)])
            t += PERIOD_MS
        for i in range(int((GHOST_MS + 8000) / PERIOD_MS)):
            walked = min(i, 60)
            spot = (self.LYING[0] - walked * 50, self.LYING[1] - walked * 15)
            height, near, points = (1.0 if walked % 4 else .9, 6, .9) if walked < 60 else (.5, 0, .5)
            if 55 <= walked < 60:
                height, points = .5, .4
            people.among([self.at(1, spot, height), self.at(2, self.STANDER, 1.2)], t, [self.told(1, near, points), self.told(2, 8, 1.1)])
            t += PERIOD_MS
        self.assertFalse(people.tracks[1].down_heard)
        self.assertFalse(people._kept_down({"id": 1, "z_mm": round((.5 - self.RADAR) * 1000)}))

    def test_on_a_track_left_behind_by_someone_walking_out_a_metre_is_not_heard_going_down(self):
        """11/5 21:46: walking out of the room, the track followed 1.1 m and sank, the points low only at the end"""
        people = self.people(True)
        t = 0
        for i in range(30):
            people.among([self.at(1, self.LYING, 1.2), self.at(2, self.STANDER, 1.2)], t, [self.told(1, 8, 1.1), self.told(2, 8, 1.1)])
            t += PERIOD_MS
        for i in range(40):   # 1.1 m in 4 s, sinking from 1.0 to 0.46 m, the points at walking height but for the last
            spot = (self.LYING[0] + i * 28, self.LYING[1] - i * 5)
            points = .42 if i == 39 else .7
            people.among([self.at(1, spot, 1.0 - i * .0135), self.at(2, self.STANDER, 1.2)], t,
                         [{**self.told(1, 9, points), "toward": 2}, self.told(2, 8, 1.1)])
            t += PERIOD_MS
        self.assertFalse(people.tracks[1].down_heard)

    def test_on_getting_up_again_clears_it(self):
        people = self.people(True)
        self.room(people, self.lay_down)
        self.assertTrue(people.tracks[1].down_heard)
        people.among([self.at(1, self.LYING, 1.2), self.at(2, self.STANDER, 1.2)], 10 ** 6, [self.told(1, 8, 1.1), self.told(2, 8, 1.1)])
        self.assertFalse(people.tracks[1].down_heard)


class Mirror(unittest.TestCase):
    """11/3 from 18:51, alone at home: a track 3.8 to 4.3 m off in the bearing of someone sitting 1.7 m away, with 0 to 3
    points a frame against their 10 or so, showed as a second person in a fifth of the frames."""

    def run_for(self, far_at, far_points, told=True):
        """The second track walks in to far_at and stays there, the first sits 1.7 m out."""
        people, seen = People(), None
        for i in range(60):
            x, y = (far_at[0] * min(i, 20) / 20, far_at[1] - 1000 + 1000 * min(i, 20) / 20)
            counts = ((1, 10), (2, far_points)) if told else ((1, 10),)
            seen = [t["id"] for t in people.among([track(1, 0, 1700), track(2, round(x), round(y))], i * PERIOD_MS, summed(*counts))]
        return seen

    def test_a_track_twice_as_far_behind_someone_with_few_points_goes(self):
        self.assertEqual(self.run_for((0, 3800), 2), [1])

    def test_with_as_many_points_it_is_someone_else(self):
        self.assertEqual(self.run_for((0, 3800), 10), [1, 2])

    def test_off_to_one_side_it_is_someone_else(self):
        self.assertEqual(self.run_for((2400, 2950), 2), [1, 2])

    def test_without_the_node_saying_of_every_track_nothing_changes(self):
        self.assertEqual(self.run_for((0, 3800), 2, told=False), [1, 2])

    def close_by(self, far_at, far_points=10):
        """Someone at a desk 0.56 m from the radar, and a second track walking in to far_at."""
        people, seen = People(), None
        for i in range(60):
            x, y = (far_at[0] * min(i, 20) / 20, far_at[1] + 1000 - 1000 * min(i, 20) / 20)
            seen = [t["id"] for t in people.among([track(1, -280, 490), track(2, round(x), round(y))], i * PERIOD_MS,
                                                  summed((1, 10), (2, far_points)))]
        return seen

    def test_close_to_the_radar_the_reflection_goes_whatever_its_points(self):
        """11/3 at 19:38: 1.2 m off, 2.1 times as far and 24 degrees round, with as many points as the person."""
        self.assertEqual(self.close_by((-130, 1210)), [1])

    def test_someone_further_back_but_well_round_is_someone_else(self):
        self.assertEqual(self.close_by((900, 900)), [1, 2])


class Hollow(unittest.TestCase):
    """11/2 in class: the radar kept a track for minutes on the seat someone had left, with 0 to 4 points in each 5 s,
    and the Hub showed it as a person sitting there. Someone really sitting there had 30 to 60 points a second."""

    def run_for(self, people, ms, *placed, start_ms=0):
        seen = None
        for t_ms in range(start_ms, start_ms + ms, PERIOD_MS):
            seen = [t["id"] for t in people.among([track(i, x, y) for i, x, y, _ in placed], t_ms, summed(*((i, n) for i, _, _, n in placed)))]
        return seen

    def test_a_track_with_no_body_on_it_goes_once_someone_real_is_here(self):
        self.assertEqual(self.run_for(People(), GHOST_MS + 2000, (1, 0, 1500, 5), (2, -500, 1000, 0)), [1])

    def test_someone_alone_and_still_is_never_hidden(self):
        """An empty room shown for an occupied one is the worse mistake."""
        self.assertEqual(self.run_for(People(), GHOST_MS + 5000, (2, -500, 1000, 0)), [2])

    def test_such_a_track_is_said_to_be_hollow_until_points_come(self):
        people = People()
        self.run_for(people, GHOST_MS - 1000, (2, -500, 1000, 0))
        self.assertFalse(people.hollow(2, GHOST_MS - 1100))
        self.run_for(people, 3000, (2, -500, 1000, 0), start_ms=GHOST_MS - 1000)
        self.assertTrue(people.hollow(2, GHOST_MS + 1900))
        self.run_for(people, 1000, (2, -500, 1000, 5), start_ms=GHOST_MS + 2000)
        self.assertFalse(people.hollow(2, GHOST_MS + 2900))
        self.assertFalse(people.hollow(7, GHOST_MS + 2900))

    def test_a_track_that_gets_points_again_comes_back(self):
        people = People()
        self.run_for(people, GHOST_MS + 2000, (1, 0, 1500, 5), (2, -500, 1000, 0))
        # the two began 0.7 m apart, so they are one body (OneBody): the track that got its points back is the one shown
        self.assertEqual(self.run_for(people, 2000, (1, 0, 1500, 5), (2, -500, 1000, 5), start_ms=GHOST_MS + 2000), [2])

    def test_sitting_down_where_the_empty_track_was_shows_one_person(self):
        """The seat's old track picks up the new sitter's points, so only having been hollow tells it apart."""
        people = People()
        self.run_for(people, GHOST_MS + 2000, (1, 0, 3000, 5), (2, -500, 1000, 0))
        for i in range(20):   # walk to the seat
            self.run_for(people, PERIOD_MS, (1, -500, 3000 - i * 100, 5), (2, -500, 1000, 0), start_ms=GHOST_MS + 2000 + i * PERIOD_MS)
        self.assertEqual(self.run_for(people, 3000, (1, -450, 1050, 5), (2, -500, 1000, 5), start_ms=GHOST_MS + 4000), [1])

    def test_two_tracks_close_together_from_the_start_are_one_person(self):
        """11/4: one body on the 6.5 cm profile held two tracks with points 0.53 m apart; the room shows one."""
        self.assertEqual(self.run_for(People(), GHOST_MS + 2000, (1, 0, 2000, 5), (2, 300, 2000, 5)), [1])

    def test_a_track_quiet_for_three_seconds_goes_as_well(self):
        """11/3 at 15:35: the track of someone who had walked to their desk stayed 20 s where they had stood."""
        people = People()
        self.assertEqual(self.run_for(people, 2000, (1, 0, 600, 8), (2, 1300, 900, 8)), [1, 2])
        self.assertEqual(self.run_for(people, QUIET_MS + 500, (1, 0, 600, 8), (2, 1300, 900, 0), start_ms=2000), [1])

    def test_two_quiet_people_both_stay(self):
        people = People()
        self.run_for(people, 2000, (1, 0, 600, 8), (2, 1300, 900, 8))
        self.assertEqual(self.run_for(people, QUIET_MS + 500, (1, 0, 600, 0), (2, 1300, 900, 0), start_ms=2000), [1, 2])

    def test_older_nodes_say_nothing_of_the_far_track_and_it_stays(self):
        people = People()
        for t_ms in range(0, GHOST_MS + 2000, PERIOD_MS):
            seen = [t["id"] for t in people.among([track(1, 0, 1500), track(2, -500, 1000)], t_ms, summed((1, 5)))]
        self.assertEqual(seen, [2])   # kept, though nothing was said of its points; 0.7 m apart from the start they are one body


class Twins(unittest.TestCase):
    def test_when_one_of_them_ends_the_other_carries_on(self):
        people = People()
        for i in range(TWIN_FRAMES + 5):
            ids(people, track(1, 0, 1000), track(2, 250, 1000), t_ms=i * PERIOD_MS)
        self.assertEqual(ids(people, track(2, 250, 1000), t_ms=(TWIN_FRAMES + 5) * PERIOD_MS), [2])

    def test_two_people_side_by_side_both_show(self):
        people = People()
        ids(people, track(1, -350, 2000), t_ms=0)
        for i in range(1, 30):
            seen = ids(people, track(1, -350, 2000), track(2, 350, 3000 - min(i, 10) * 100), t_ms=i * PERIOD_MS)
        self.assertEqual(seen, [1, 2])


def high(track_id, x, y, up_m):
    """A track centred up_m off the floor, with the radar 1.46 m up."""
    return {**track(track_id, x, y), "z_mm": round((up_m - 1.46) * 1000)}


class Split(unittest.TestCase):
    """11/3 at 15:36: raising a hand 1.9 m away pulled a second track onto the arm, 0.2 to 0.4 m from the first and 1.7 to
    2.0 m off the floor, and one person was shown as two."""

    def run_for(self, *placed, frames=20):
        people = People()
        for i in range(frames):
            seen = ids(people, *placed, t_ms=i * PERIOD_MS)
        return seen

    def test_a_track_on_the_arm_is_the_same_person(self):
        self.assertEqual(self.run_for(high(1, 0, 1900, 1.0), high(2, -300, 1850, 1.9)), [1])

    def test_whichever_of_the_two_it_is(self):
        self.assertEqual(self.run_for(high(1, 0, 1900, 1.9), high(2, -300, 1850, 1.0)), [2])

    def test_only_one_shows_while_it_takes_a_moment(self):
        self.assertEqual(len(self.run_for(high(1, 0, 1900, 1.0), high(2, -300, 1850, 1.9), frames=TWIN_FRAMES - 1)), 1)

    def test_or_from_where_they_walked_after(self):
        """The arm's track stayed put after the hand came down and they walked to their desk 0.9 m from it."""
        self.assertEqual(self.run_for(high(1, -250, 850, 1.0), high(2, -330, 1740, 2.0)), [1])

    def test_a_track_born_on_the_arm_goes_at_once(self):
        """In the seat trial at 17:38 a second person showed for 0.9 s when a hand went up."""
        people = People()
        for i in range(20):
            ids(people, high(1, 0, 1900, 1.0), t_ms=i * PERIOD_MS)
        seen = [ids(people, high(1, 0, 1900, 1.0), high(2, -300, 1850, 1.9), t_ms=(20 + i) * PERIOD_MS) for i in range(5)]
        self.assertEqual(seen, [[1]] * 5)

    def test_two_tracks_side_by_side_from_the_start_are_one_person_whatever_their_heights(self):
        self.assertEqual(self.run_for(high(1, 0, 1900, 1.25), high(2, -400, 1900, .8)), [1])

    def test_someone_further_off_is_someone_else(self):
        people = People()
        for i in range(30):   # the second walks in and stops 1.2 m from the first
            seen = ids(people, high(1, 0, 1000, 1.0), high(2, 0, 3500 - min(i, 13) * 100, 1.9), t_ms=i * PERIOD_MS)
        self.assertEqual(seen, [1, 2])

    def test_a_high_track_alone_still_shows(self):
        self.assertEqual(self.run_for(high(1, 0, 1900, 1.9)), [1])

    def test_without_heights_one_body_is_still_one_person(self):
        self.assertEqual(len(self.run_for(track(1, 0, 1900), track(2, -300, 1850))), 1)


class LeftStill(unittest.TestCase):
    """11/5 at 23:04: walking from a desk to 2.5 m away, someone's old track was left 1.1 to 1.4 m behind them, the radar
    not moving it at all for 32 s, with points from their arm round it, and the room showed two people."""

    OLD = (-1346, 2233)

    def run_through(self, people, frames, start=0, walker=True, other=None):
        """The old track stays put. A walker comes in from 3.5 m and stands swaying 1.2 m from it; other, if given, is
        (x, from y, to y) of someone walking at the same time, further off."""
        seen = None
        for i in range(start, start + frames):
            targets, counts = [high(1, *self.OLD, .9)], [(1, 3)]
            if walker and i >= start + frames - 400:
                step = i - (start + frames - 400)
                sway = (i % 7) * 15
                targets.append(high(2, -100 + sway, max(2450, 3500 - step * 100) - sway, 1.1))
                counts.append((2, 8))
            if other and i >= start + frames - 400 and i < start + frames - 380:
                step = i - (start + frames - 400)
                targets.append(high(3, other[0], other[1] + (other[2] - other[1]) * step / 20, 1.1))
                counts.append((3, 8))
            seen = [t["id"] for t in people.among(targets, i * PERIOD_MS, summed(*counts))]
        return seen

    def test_left_still_beside_someone_moving_is_nobody(self):
        self.assertEqual(self.run_through(People(), 6400), [2])

    def test_still_with_nobody_moving_near_is_someone(self):
        self.assertEqual(self.run_through(People(), 6400, walker=False), [1])

    def test_not_before_the_room_has_been_watched_a_while(self):
        """Started with people already in, the Hub has not yet seen whether there are two."""
        self.assertEqual(self.run_through(People(), 800), [1, 2])

    def watched(self, people, frames=6000):
        """Ten minutes of one person sitting still on their own, the radar moving their track now and then."""
        for i in range(frames):
            people.among([high(1, *self.OLD, .9)] if i < 50 else [high(1, self.OLD[0] + (i // 50) % 2, self.OLD[1], .9)],
                         i * PERIOD_MS, summed((1, 3)))
        return frames

    def test_one_still_far_longer_than_the_person_beside_it_is_nobody(self):
        """11/5 at noon, sitting still 3.1 m off: their own track stopped 1 to 7 s at a time, the old one 0.6 m off for
        16 to 32 s."""
        people = People()
        start = self.watched(people)
        for i in range(start, start + 400):   # in from 4 m, then still 0.6 m from the old track, moved once every 5 s
            step = i - start
            y = max(2650, 4000 - step * 100)
            x = -900 + (step // 50) % 2 * 10 if y == 2650 else -900
            seen = [t["id"] for t in people.among([high(1, *self.OLD, .9), high(2, x, y, .9)], i * PERIOD_MS,
                                                  summed((1, 3), (2, 6)))]
        self.assertEqual(seen, [2])

    def test_of_two_tracks_on_top_of_each_other_one_is_shown(self):
        """At noon the old track sat 0.2 m from the person's, the radar moving each in turn."""
        people = People()
        start = self.watched(people)
        for i in range(start, start + 60):   # in from 4 m to 0.2 m from the old track, and both wobble
            a, b = (i % 2) * 20, (i % 3) * 20
            y = max(2433, 4000 - (i - start) * 100)
            seen = [t["id"] for t in people.among([high(1, -1346 + a, 2233, .9), high(2, -1346 + b, y, .9)], i * PERIOD_MS,
                                                  summed((1, 5), (2, 5)))]
        self.assertEqual(len(seen), 1)

    def test_not_once_two_have_been_seen_moving_at_once(self):
        """In class on 11/2, three people standing still near each other kept tracks the radar did not move either, and
        two people walking about at once had been seen minutes before."""
        self.assertEqual(self.run_through(People(), 6400, other=(2500, 0, 2000)), [1, 2])


class AtTheRadar(unittest.TestCase):
    """11/4 from 22:39: someone at a desk 0.7 to 1.2 m from the radar had a second track 0.12 to 0.4 m from it, where their
    arm reached across the desk."""

    def test_a_track_at_the_radar_is_nobody_beside_someone(self):
        """Sitting still, the person's track stopped by the radar; the one at the radar moving with the arm."""
        people = People()
        for i in range(6000):   # ten minutes at the desk, the radar moving their track now and then
            people.among([track(1, (i // 50) % 2, 900)], i * PERIOD_MS, summed((1, 6)))
        for i in range(6000, 6100):
            seen = [t["id"] for t in people.among([track(1, 0, 900), track(2, -150 + i % 3 * 20, 200)], i * PERIOD_MS,
                                                  summed((1, 6), (2, 6)))]
        self.assertEqual(seen, [1])

    def test_on_its_own_it_still_counts(self):
        """An occupied room shown empty is the worse mistake."""
        self.assertEqual(ids(People(), track(1, 0, 300)), [1])

    def test_steady_puts_nobody_there(self):
        """Believing a track that came nearer, Steady held one person 0.25 m from the radar for two minutes while the radar
        had them 0.8 to 0.95 m away."""
        steady = Steady()
        for i in range(10):
            steady.among([track(1, 0, 900)], i * PERIOD_MS, {"track": 1, "near": 6, "toward": 0, "away": 0})
        steady.among([track(1, 0, 250)], 1000, {"track": 1, "near": 6, "toward": 0, "away": 0})
        out = steady.among([track(1, 0, 900)], 1100, {"track": 1, "near": 6, "toward": 0, "away": 0})
        self.assertEqual(spot_of(out[0]), (0, 900))


class ArmUp(unittest.TestCase):
    """11/3 at 16:51: someone on a chair 1.1 m away raised an arm and their track was pulled 0.77 m along it."""

    def run_for(self, armed):
        steady, out = Steady(), None
        for i in range(30):   # sitting still
            steady.among([track(1, 0, 1100)], i * PERIOD_MS, {"track": 1, "near": 6, "toward": 0, "away": 0})
        for i in range(30):   # the arm goes up, with fast points, and the track follows it
            out = steady.among([track(1, 550, 650)], 3000 + i * PERIOD_MS, {"track": 1, "near": 8, "toward": 4, "away": 4}, armed)
        return spot_of(out[0])

    def test_with_a_hand_up_they_stay_where_they_sat(self):
        self.assertEqual(self.run_for({1}), (0, 1100))

    def test_otherwise_the_track_is_followed(self):
        self.assertEqual(self.run_for(set()), (550, 650))

    def test_going_further_than_an_arm_reaches_is_walking(self):
        steady, out = Steady(), None
        for i in range(30):
            steady.among([track(1, 0, 1100)], i * PERIOD_MS, {"track": 1, "near": 6, "toward": 0, "away": 0})
        for i in range(30):
            out = steady.among([track(1, 0, 2300)], 3000 + i * PERIOD_MS, {"track": 1, "near": 8, "toward": 4, "away": 4}, {1})
        self.assertEqual(spot_of(out[0]), (0, 2300))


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


class OneBody(unittest.TestCase):
    """11/4: on the 6.5 cm profile one person at a desk held two tracks 0.37 to 0.77 m apart for minutes, both with points."""

    def test_a_track_that_begins_beside_someone_is_them(self):
        people = People()
        ids(people, track(1, 0, 1000), t_ms=0)
        for i in range(1, 50):
            seen = ids(people, track(1, 0, 1000), track(2, 300 + (i % 5) * 60, 1300), t_ms=i * PERIOD_MS)
        self.assertEqual(seen, [1])

    def test_once_clear_of_them_for_a_while_it_is_someone_else(self):
        people = People()
        ids(people, track(1, 0, 1000), t_ms=0)
        for i in range(1, 10):
            ids(people, track(1, 0, 1000), track(2, 400, 1300), t_ms=i * PERIOD_MS)
        for i in range(10, 60):   # walks off to 2 m away and stays
            seen = ids(people, track(1, 0, 1000), track(2, 400 + min(i - 10, 16) * 100, 1300), t_ms=i * PERIOD_MS)
        self.assertEqual(seen, [1, 2])

    def test_wandering_past_the_line_a_moment_is_not_getting_clear(self):
        people = People()
        ids(people, track(1, 0, 1000), t_ms=0)
        for i in range(1, 60):
            x = 1100 if i % 10 == 0 else 500   # out past 1 m for one frame in ten
            seen = ids(people, track(1, 0, 1000), track(2, x, 1000), t_ms=i * PERIOD_MS)
        self.assertEqual(seen, [1])

    def test_held_back_where_they_were_is_not_getting_clear(self):
        """11/5 at 23:32: one person at a desk held two tracks, and Steady kept one where it had been, 1.11 m from the
        other, while the radar had the two 0.35 to 0.45 m apart. After 3 s they counted as two for nearly 8 minutes."""
        people = People()
        ids(people, track(1, 0, 1300), t_ms=0)
        for i in range(1, 10):
            people.among([track(1, 0, 1300), track(2, 600, 1200)], i * PERIOD_MS)
        for i in range(10, 80):
            seen = [t["id"] for t in people.among([track(1, -100, 1300), track(2, 1000, 1200)], i * PERIOD_MS,
                                                  raw=[track(1, 450, 1250), track(2, 850, 1200)])]
        self.assertEqual(seen, [1])

    def test_when_the_first_ends_the_second_carries_on(self):
        people = People()
        ids(people, track(1, 0, 1000), t_ms=0)
        for i in range(1, 10):
            ids(people, track(1, 0, 1000), track(2, 400, 1300), t_ms=i * PERIOD_MS)
        for i in range(10, 40):
            seen = ids(people, track(2, 400, 1300), t_ms=i * PERIOD_MS)
        self.assertEqual(seen, [2])

    def test_a_chair_pulled_up_is_nobody(self):
        """11/4: a chair pulled up held a track that began 1.13 m off, came 0.9 m and sat 0.1 to 0.6 m from the person,
        0.19 to 0.78 m off the floor all the while: it never walked upright."""
        people = People()
        ids(people, high(1, 0, 2000, 1.2), t_ms=0)
        for i in range(1, 60):
            seen = ids(people, high(1, 0, 2000, 1.2), high(2, max(400, 1200 - i * 100), 2000, .5), t_ms=i * PERIOD_MS)
        self.assertEqual(seen, [1])

    def test_someone_who_walks_up_beside_another_stays_someone(self):
        """People arrive upright and from further off, so a group stays a group however close they then stand."""
        people = People()
        ids(people, high(1, 0, 2000, 1.2), t_ms=0)
        for i in range(1, 80):   # walks in from 3.5 m and stops 0.4 m beside the first
            seen = ids(people, high(1, 0, 2000, 1.2), high(2, 400, max(2000, 3500 - i * 100), 1.2), t_ms=i * PERIOD_MS)
        self.assertEqual(seen, [1, 2])

    def test_alone_a_track_beside_someone_stays_them_when_only_they_move_off(self):
        """11/9: a track begun on a reflection 0.83 m from a seated person was shown as a second person once they
        rolled their chair back 0.4 m, though it had moved 0.1 m itself."""
        people = People()
        t = 0
        for i in range(6100):   # watched alone more than COMPANY_MEMORY_MS
            t = i * PERIOD_MS
            ids(people, high(1, 0, 900, 1.0), t_ms=t)
        for i in range(1, 30):
            ids(people, high(1, 0, 900, 1.0), high(2, 700, 450, 1.0), t_ms=t + i * PERIOD_MS)
        for i in range(30, 100):   # they roll back 0.45 m: 1.1 m apart for 7 s
            seen = ids(people, high(1, 0, 1350, 1.0), high(2, 750, 450, 1.0), t_ms=t + i * PERIOD_MS)
        self.assertEqual(seen, [1])

    def test_but_down_near_the_floor_it_gets_clear_as_before(self):
        """Going down, a body may go on in a new track beside the old one: that has to be able to count."""
        people = People()
        t = 0
        for i in range(6100):
            t = i * PERIOD_MS
            ids(people, high(1, 0, 900, 1.0), t_ms=t)
        for i in range(1, 30):
            ids(people, high(1, 0, 900, 1.0), high(2, 700, 450, .3), t_ms=t + i * PERIOD_MS)
        for i in range(30, 100):
            seen = ids(people, high(1, 0, 2500, 1.0), high(2, 750, 450, .3), t_ms=t + i * PERIOD_MS)
        self.assertIn(2, seen)

    def test_lying_down_one_body_reaches_further(self):
        """11/4: going down to the floor split one body's two tracks 1.45 m apart, and lying there they were 0.85 m apart."""
        people = People()
        ids(people, high(1, 0, 2000, 1.0), t_ms=0)
        for i in range(1, 20):
            ids(people, high(1, 0, 2000, 1.0), high(2, 500, 2000, 1.0), t_ms=i * PERIOD_MS)
        for i in range(20, 80):   # down on the floor, the two ends of the body 1.3 m apart
            seen = ids(people, high(1, 0, 2000, .3), high(2, 1300, 2000, .3), t_ms=i * PERIOD_MS)
        self.assertEqual(seen, [1])

    def test_getting_up_and_walking_off_leaves_the_old_track_behind(self):
        """11/4: up from a desk and 1.3 m to a mat in a track begun beside the old one, which stayed put, without points,
        for over 90 s and was shown sitting at the desk."""
        people = People()
        for i in range(10):
            people.among([high(1, 0, 1000, 1.0)], i * PERIOD_MS, summed((1, 5)))
        for i in range(10, 120):   # the new track walks off upright; the old one stays where it was, with no points
            y = min(2300, 1100 + (i - 10) * 60)
            seen = [t["id"] for t in people.among([high(1, 0, 1000, 1.0), high(2, 0, y, 1.2)], i * PERIOD_MS, summed((1, 0), (2, 5)))]
        self.assertEqual(seen, [2])

    def test_someone_standing_still_with_points_is_not_left_behind(self):
        people = People()
        for i in range(10):
            people.among([high(1, 0, 1000, 1.2)], i * PERIOD_MS, summed((1, 5)))
        for i in range(10, 120):
            y = min(2300, 1100 + (i - 10) * 60)
            seen = [t["id"] for t in people.among([high(1, 0, 1000, 1.2), high(2, 0, y, 1.2)], i * PERIOD_MS, summed((1, 5), (2, 5)))]
        self.assertEqual(seen, [1, 2])


class FoundDown(unittest.TestCase):
    """11/21 20:56: someone on the floor 2.9 m from the radar, the user at the desk; the user walked past behind them, their
    track was lost there, and walking back past them took the floor track with them to the desk. New tracks then began
    where the person still was, low, with points, and none was counted for 20 minutes. With tracking.found_down on, a
    new track down low there is them found again."""
    HER = (1800, 2300)
    DESK = (-400, 600)

    def room(self, people, walker=True, back_after_ms=20_000):
        t = 0

        def step(targets, told):
            nonlocal t
            shown = [x["id"] for x in people.among(targets, t, summed(*told))]
            t += PERIOD_MS
            return shown

        for _ in range(30):   # down on the floor, alone in the room
            step([high(1, *self.HER, .6)], [(1, 3)])
        for _ in range(20):   # the user at the desk, heard close to the radar
            step([high(1, *self.HER, .6), high(2, *self.DESK, 1.2)], [(1, 3), (2, 6)])
        if walker:
            for i in range(30):   # someone walks in from beside the radar to behind them, and is lost there
                x, y = 2160 + i * 20, 300 + i * 90
                step([high(1, *self.HER, .6), high(2, *self.DESK, 1.2), high(3, x, y, 1.2)], [(1, 3), (2, 6), (3, 6)])
        for _ in range(50):
            step([high(1, *self.HER, .6), high(2, *self.DESK, 1.2)], [(1, 3), (2, 6)])
        for i in range(15):   # the floor track goes up and off to the desk
            x, y = self.HER[0] - i * 80, self.HER[1] - i * 53
            step([high(1, x, y, .6 + i * .07), high(2, *self.DESK, 1.2)], [(1, 6), (2, 6)])
        for _ in range(int(back_after_ms / PERIOD_MS)):
            step([high(1, 600, 1500, 1.2), high(2, *self.DESK, 1.2)], [(1, 6), (2, 6)])
        for _ in range(30):   # a new track where they were, low, a few points
            shown = step([high(1, 600, 1500, 1.2), high(2, *self.DESK, 1.2), high(5, 1850, 2280, .55)], [(1, 6), (2, 6), (5, 2)])
        return shown

    @staticmethod
    def people(on):
        people = People()
        people.found_down = on
        return people

    def test_off_the_new_track_where_they_were_is_not_counted(self):
        self.assertEqual(sorted(self.room(self.people(False))), [1, 2])

    def test_on_the_new_track_where_they_were_is_them_found_again(self):
        self.assertEqual(sorted(self.room(self.people(True))), [1, 2, 5])

    def test_on_with_nobody_else_near_them_they_got_up_themselves(self):
        self.assertEqual(sorted(self.room(self.people(True), walker=False)), [1, 2])

    def test_on_a_new_track_there_a_long_while_later_is_not_counted(self):
        self.assertEqual(sorted(self.room(self.people(True), back_after_ms=70_000)), [1, 2])

    def lost(self, people, gap_ms, last_jump=True):
        """21:02 that evening: the track on them was lost while they were down, its last frame 1.06 m off them, and the
        next one there began 32 s later, the user at the desk all the while."""
        t = 0

        def step(targets, told):
            nonlocal t
            shown = [x["id"] for x in people.among(targets, t, summed(*told))]
            t += PERIOD_MS
            return shown

        for _ in range(30):
            step([high(1, *self.HER, .6)], [(1, 3)])
        for _ in range(120):
            step([high(1, *self.HER, .6), high(2, *self.DESK, 1.2)], [(1, 3), (2, 6)])
        if last_jump:
            step([high(1, 2500, 1580, .6), high(2, *self.DESK, 1.2)], [(1, 0), (2, 6)])
        for _ in range(int(gap_ms / PERIOD_MS)):
            step([high(2, *self.DESK, 1.2)], [(2, 6)])
        for _ in range(30):
            shown = step([high(2, *self.DESK, 1.2), high(5, 1700, 2300, .6)], [(2, 6), (5, 2)])
        return shown

    def test_off_lost_while_down_a_new_track_there_after_half_a_minute_is_not_counted(self):
        self.assertEqual(self.lost(self.people(False), 32_000), [2])

    def test_on_lost_while_down_a_new_track_there_after_half_a_minute_is_them(self):
        self.assertEqual(sorted(self.lost(self.people(True), 32_000)), [2, 5])

    def test_on_lost_while_down_a_new_track_there_a_long_while_later_is_not_counted(self):
        self.assertEqual(self.lost(self.people(True), 70_000), [2])
