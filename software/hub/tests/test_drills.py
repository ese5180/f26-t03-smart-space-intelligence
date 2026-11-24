"""The exercises a person does in front of the radar, on the frames' own clock."""
import math
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import tracing
from s2i_hub.drills import (ASKED, FALL_READY_MS, FALL_STEPS, FULL_DOWN, FULL_READY_MS, FULL_SCORED_FROM_MS, FULL_STEPS, FULL_UP, FullTrial, PERIOD_MS, POSE_MS, POSES, READY_MS, SCORED_FROM_MS, SEAT_STEPS, SETTLE_MS, STEP_MS,
                            STRIP_HOLD_MS, STRIP_READY_MS, TIME_UP, TRIES, VISIT_MS, WALK_LIMIT_MS, WAVE_MS, FallTrial, Places, PostureTrial, SeatTrial,
                            Strip, Trace, Walk, WaveTrial, walkable)
from s2i_hub.hub import Config, Hub

FRAME_MS = 100
BED = {"id": "bed", "name": "Bed", "kind": "bed", "x0": 0, "y0": 0, "x1": 1, "y1": 1}
DOOR = {"id": "door", "name": "Door", "kind": "door", "x0": 3, "y0": 3, "x1": 4, "y1": 4}
HANDS = {"track": 1, "near": 6, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": 0, "top_m": 0}


def at(x, y, track=1):
    return {"id": track, "x_mm": round(x * 1000), "y_mm": round(y * 1000)}


def walk_to(drill, x, y, start_ms, stay_ms, track=1):
    for t in range(start_ms, start_ms + stay_ms, FRAME_MS):
        drill.frame([at(x, y, track)], None, t)
    return start_ms + stay_ms


def posed(top_m, height_m=-.2):
    return {**HANDS, "top_m": top_m, "height_m": height_m}


def hold(drill, number, top_m):
    for t in range(number * POSE_MS, (number + 1) * POSE_MS, FRAME_MS):
        drill.frame([{**at(0, 2), "z_mm": -200}], posed(top_m), t)


class Postures(unittest.TestCase):
    def test_asks_for_each_in_turn_with_time_to_get_there(self):
        drill = PostureTrial(0)
        self.assertEqual(drill.snapshot()["pose"], "stand")
        self.assertEqual(drill.snapshot()["phase"], "settle")
        drill.tick(SETTLE_MS)
        self.assertEqual(drill.snapshot()["phase"], "hold")
        drill.tick(POSE_MS)
        self.assertEqual((drill.snapshot()["pose"], drill.snapshot()["phase"], drill.snapshot()["try"]), ("sit", "settle", 2))

    def test_only_the_hold_counts(self):
        drill = PostureTrial(0)
        drill.frame([at(0, 2)], posed(.9), SETTLE_MS - 100)
        self.assertEqual(drill.result()["poses"]["stand"]["frames"], 0)
        drill.frame([at(0, 2)], posed(.9), SETTLE_MS + 100)
        self.assertEqual(drill.result()["poses"]["stand"]["frames"], 1)

    def test_a_run_gives_each_pose_its_height_and_its_times(self):
        drill = PostureTrial(0)
        for number, top in enumerate((.6, .1, -.4)):
            hold(drill, number, top)
        drill.tick(3 * POSE_MS)
        self.assertFalse(drill.running)
        result = drill.result()
        self.assertEqual([result["poses"][pose]["top_m"] for pose in POSES], [.6, .1, -.4])
        self.assertEqual(result["poses"]["sit"]["holds_ms"], [POSE_MS + SETTLE_MS, 2 * POSE_MS])
        self.assertEqual(result["poses"]["lie"]["track_z_m"], -.2)

    def test_a_frame_without_points_near_the_person_is_no_measurement(self):
        drill = PostureTrial(0)
        drill.frame([at(0, 2)], {**HANDS, "near": 0}, SETTLE_MS + 100)
        drill.frame([at(0, 2)], None, SETTLE_MS + 200)
        self.assertEqual(drill.result()["poses"]["stand"]["frames"], 0)

    def test_stopping_early_keeps_what_was_measured(self):
        drill = PostureTrial(0)
        hold(drill, 0, .6)
        drill.stop(POSE_MS + 100, "asked")
        self.assertEqual(drill.result()["poses"]["stand"]["top_m"], .6)
        self.assertIsNone(drill.result()["poses"]["lie"]["top_m"])
        self.assertEqual(drill.result()["stopped"], "asked")

    def test_a_snapshot_says_what_was_measured(self):
        drill = PostureTrial(0)
        hold(drill, 0, .6)
        drill.stop(POSE_MS, "asked")
        self.assertEqual(drill.snapshot()["heights"]["stand"], .6)


def ask(number):
    """When try number (from 0) begins, counted from a trial that started at 0."""
    return READY_MS + number * PERIOD_MS


class SeatTests(unittest.TestCase):
    """On a chair: hand up, wave, reach, stand up, sit down, each step scored from SCORED_FROM_MS in."""

    def run_through(self, read=lambda name, posture, hand: (posture, hand), drift=0.0):
        """Every step done as asked, and read as read() says."""
        drill = SeatTrial(0)
        for number, (name, posture, hand, wave) in enumerate(SEAT_STEPS):
            start = READY_MS + number * STEP_MS
            for i, t in enumerate(range(start, start + STEP_MS, FRAME_MS)):
                shown, up = read(name, posture, hand)
                person = {**at(drift * (i % 2), 1.2), "posture": shown}
                drill.frame([person], None, t, [{"track": 1}] if up else [])
            if wave:
                drill.wave(start + 4000)
        drill.tick(READY_MS + len(SEAT_STEPS) * STEP_MS)
        return drill

    def test_it_asks_for_each_step_in_turn(self):
        drill = SeatTrial(0)
        self.assertEqual(drill.snapshot()["phase"], "ready")
        drill.tick(READY_MS)
        self.assertEqual((drill.snapshot()["phase"], drill.snapshot()["try"]), ("sit", 1))
        drill.tick(READY_MS + 7 * STEP_MS)
        self.assertEqual((drill.snapshot()["phase"], drill.snapshot()["try"]), ("stand", 8))
        drill.tick(READY_MS + len(SEAT_STEPS) * STEP_MS)
        self.assertFalse(drill.running)

    def test_the_person_nearest_the_radar_where_it_stands_is_scored(self):
        """Review C7-14, B-144: the one nearest the room's origin was scored, with the radar elsewhere."""
        drill = SeatTrial(0, (3.0, 0.0))
        for number, (name, posture, hand, wave) in enumerate(SEAT_STEPS):
            start = READY_MS + number * STEP_MS
            for t in range(start, start + STEP_MS, FRAME_MS):
                by_the_radar = {**at(2.8, 1.0, 1), "posture": posture}
                by_the_origin = {**at(0.3, 1.0, 2), "posture": "nothing asked"}
                drill.frame([by_the_origin, by_the_radar], None, t, [{"track": 1}] if hand else [])
        drill.tick(READY_MS + len(SEAT_STEPS) * STEP_MS)
        self.assertEqual(drill.result()["posture_right"], 1)

    def test_all_read_right_scores_full_marks(self):
        result = self.run_through().result()
        self.assertEqual((result["posture_right"], result["hand_right"], result["waves"], result["wave_seen"]), (1, 1, 0, True))
        self.assertEqual(len(result["steps"]), len(SEAT_STEPS))

    def test_a_sitter_read_standing_when_raising_a_hand_shows_in_that_step(self):
        read = lambda name, posture, hand: ("stand" if name == "sit_hold" else posture, hand)
        drill = self.run_through(read)
        step = next(step for step in drill.result()["steps"] if step["step"] == "sit_hold")
        self.assertEqual(step["posture_right"], 0)
        self.assertEqual(drill.snapshot()["wrong"], ["sit_hold"])

    def test_the_moments_after_each_chime_are_not_scored(self):
        drill = SeatTrial(0)
        drill.frame([{**at(0, 1.2), "posture": "stand"}], None, READY_MS + SCORED_FROM_MS - 100)
        self.assertIsNone(drill.result()["posture_right"])
        drill.frame([{**at(0, 1.2), "posture": "sit"}], None, READY_MS + SCORED_FROM_MS + 100)
        self.assertEqual(drill.result()["posture_right"], 1)

    def test_a_reach_is_not_scored_for_the_hand(self):
        read = lambda name, posture, hand: (posture, True if name == "sit_reach" else hand)
        self.assertEqual(self.run_through(read).result()["hand_right"], 1)

    def test_a_wave_not_asked_for_is_counted(self):
        drill = SeatTrial(0)
        drill.wave(READY_MS + STEP_MS + 4000)   # holding a hand up
        self.assertEqual((drill.result()["waves"], drill.snapshot()["waves"]), (1, 1))

    def test_how_far_the_figure_moved_while_sitting(self):
        self.assertEqual(self.run_through(drift=.3).result()["moved_m"], .3)


class FallTests(unittest.TestCase):
    """On a mat: stand, go down at the chime, lie still, get up, scored on what the Hub showed and what its care watch said."""

    @staticmethod
    def starts():
        out, t = {}, FALL_READY_MS
        for name, length in FALL_STEPS:
            out[name] = t
            t += length
        return out, t

    def run_through(self, floor_after_ms=2000, gone=(), asked_ms=20_000, alerted_ms=60_000, stranger=None):
        """Read on the floor floor_after_ms after the chime to go down until 3 s after the one to get up; gone holds the
        stretches of lying, from its start, with no track; stranger is a second track somewhere."""
        drill = FallTrial(0)
        starts, end = self.starts()
        for t in range(0, end + FRAME_MS, FRAME_MS):
            down = starts["down"] + floor_after_ms <= t < starts["up"] + 3000
            people = [] if any(a <= t - starts["lie"] < b for a, b in gone) else [{**at(0, 2.2), "posture": "floor" if down else "stand"}]
            if stranger:
                people.append({**at(*stranger, track=7), "posture": "floor"})
            drill.frame(people, None, t)
            if asked_ms is not None and t == starts["down"] + asked_ms:
                drill.care("care.check", t)
            if alerted_ms is not None and t == starts["down"] + alerted_ms:
                drill.care("care.alert", t)
            if t == starts["up"] + 4000:
                drill.care("care.cleared", t)
        return drill

    def test_it_asks_for_each_step_in_turn(self):
        drill = FallTrial(0)
        starts, end = self.starts()
        self.assertEqual(drill.snapshot()["phase"], "ready")
        for number, (name, _) in enumerate(FALL_STEPS, 1):
            drill.tick(starts[name] + 500)
            self.assertEqual((drill.snapshot()["phase"], drill.snapshot()["try"]), (name, number))
        drill.tick(end)
        self.assertFalse(drill.running)

    def test_a_fall_read_and_raised_is_timed_from_the_chime(self):
        result = self.run_through().result()
        self.assertEqual((result["floor_after_s"], result["asked_after_s"], result["alerted_after_s"]), (2.0, 20.0, 60.0))
        self.assertEqual((result["floor_share"], result["lie_seen"], result["lost_s"], result["extra_share"]), (1.0, 1.0, 0, 0))
        self.assertEqual((result["up_after_s"], result["cleared_after_s"], result["stood_right"], result["range_m"]), (3.0, 4.0, 1.0, 2.2))

    def test_a_track_gone_while_they_lie_is_timed(self):
        result = self.run_through(gone=((10_000, 40_000), (50_000, 55_000))).result()
        self.assertEqual((result["lost_s"], result["longest_lost_s"]), (35.0, 30.0))
        self.assertAlmostEqual(result["lie_seen"], 55 / 90, places=2)

    def test_lying_on_until_the_end_is_counted_as_gone_to_the_last(self):
        lie = dict(FALL_STEPS)["lie"]
        result = self.run_through(gone=((lie - 10_000, lie + 1),)).result()
        self.assertEqual(result["longest_lost_s"], 10.0)

    def test_nobody_asked_or_told_says_so(self):
        result = self.run_through(asked_ms=None, alerted_ms=None).result()
        self.assertEqual((result["asked_after_s"], result["alerted_after_s"]), (None, None))

    def test_a_question_before_going_down_is_not_theirs(self):
        drill = FallTrial(0)
        starts, _ = self.starts()
        drill.care("care.check", starts["stand"] + 1000)
        self.assertIsNone(drill.result()["asked_after_s"])

    def test_someone_else_on_the_floor_far_off_is_not_them_but_shows(self):
        result = self.run_through(stranger=(-2, 4)).result()
        self.assertEqual(result["floor_share"], 1.0)
        self.assertEqual(result["extra_share"], 1.0)
        never = self.run_through(floor_after_ms=10**9, stranger=(-2, 4)).result()
        self.assertIsNone(never["floor_after_s"])


class FullTests(unittest.TestCase):
    """Everything in turn: standing, hands up, sitting, the floor, struggling, a wave for help, getting up."""

    @staticmethod
    def starts():
        out, t = [], FULL_READY_MS
        for *_, length in FULL_STEPS:
            out.append(t)
            t += length
        return out, t

    def run_through(self, read=lambda name, posture, hand: (posture, bool(hand)), care=(), waves=()):
        """Every step done as asked and read as read() says; care is (kind, ms after the step began, step name)."""
        drill = FullTrial(0)
        starts, end = self.starts()
        for number, (name, posture, hand, length) in enumerate(FULL_STEPS):
            for t in range(starts[number], starts[number] + length, FRAME_MS):
                shown, up = read(name, posture, hand)
                drill.frame([{**at(0, 2.2), "posture": shown}], None, t, [{"track": 1}] if up else [])
        for kind, after_ms, step in care:
            drill.care(kind, starts[[s[0] for s in FULL_STEPS].index(step)] + after_ms)
        for after_ms, step in waves:
            drill.wave(starts[[s[0] for s in FULL_STEPS].index(step)] + after_ms)
        drill.tick(end)
        return drill

    def test_the_steps_come_in_turn_and_it_ends(self):
        drill = FullTrial(0)
        starts, end = self.starts()
        self.assertEqual(drill.snapshot()["phase"], "ready")
        for number, (name, *_) in enumerate(FULL_STEPS):
            drill.tick(starts[number] + 100)
            self.assertEqual((drill.snapshot()["phase"], drill.snapshot()["try"]), (name, number + 1))
        drill.tick(end)
        self.assertFalse(drill.running)
        self.assertEqual((FULL_STEPS[FULL_DOWN][0], FULL_STEPS[FULL_UP][0]), ("fall", "get_up"))

    def test_all_read_right_with_the_alarm_on_time_scores_full_marks(self):
        care = (("care.check", 23_000, "lie"), ("care.alert", 5000, "floor_wave"), ("care.waved", 6000, "floor_wave"),
                ("care.cleared", 4000, "get_up"))
        drill = self.run_through(care=care)
        result = drill.result()
        self.assertEqual((result["posture_right"], result["floor_right"], result["hand_right"], result["extra_share"]), (1, 1, 1, 0))
        self.assertEqual((result["asked_after_s"], result["alerted_after_s"], result["passed_on"], result["up_cleared_after_s"]), (33.0, 65.0, 1, 4.0))
        self.assertEqual((result["cleared_down"], result["waves"]), ([], 0))

    def test_struggling_read_as_getting_up_and_ending_the_concern_shows(self):
        read = lambda name, posture, hand: ("sit" if name == "struggle" else posture, bool(hand))
        drill = self.run_through(read, care=(("care.check", 20_000, "lie"), ("care.cleared", 5000, "struggle")))
        result = drill.result()
        self.assertEqual(result["cleared_down"], ["struggle"])
        self.assertEqual(drill.snapshot()["wrong"], ["struggle"])
        self.assertLess(result["floor_right"], 1)

    def test_a_head_read_as_a_raised_hand_costs_the_hand_score(self):
        read = lambda name, posture, hand: (posture, True if name == "stand" else bool(hand))
        step = next(s for s in self.run_through(read).result()["steps"] if s["step"] == "stand")
        self.assertEqual(step["hand_right"], 0)

    def test_a_wave_heard_outside_the_wave_for_help_counts_against_it(self):
        drill = self.run_through(waves=((4000, "sit_hand"), (4000, "floor_wave")))
        self.assertEqual(drill.result()["waves"], 1)

    def test_the_moments_after_each_chime_are_not_scored(self):
        drill = FullTrial(0)
        starts, _ = self.starts()
        drill.frame([{**at(0, 2.2), "posture": "sit"}], None, starts[0] + FULL_SCORED_FROM_MS - 100)
        self.assertIsNone(drill.result()["posture_right"])


class WalkTests(unittest.TestCase):
    def test_a_track_passing_through_is_not_a_visit(self):
        drill = Walk([BED, DOOR], 0)
        walk_to(drill, .5, .5, 0, VISIT_MS - FRAME_MS)
        self.assertEqual(drill.snapshot()["areas"][0]["seen"], False)

    def test_finishes_once_every_area_is_seen(self):
        drill = Walk([BED, DOOR], 0)
        t = walk_to(drill, .5, .5, 0, VISIT_MS + FRAME_MS)
        self.assertTrue(drill.running)
        t = walk_to(drill, 2, 2, t, 500)
        walk_to(drill, 3.5, 3.5, t, VISIT_MS + FRAME_MS)
        self.assertFalse(drill.running)
        self.assertEqual(drill.result(), {"seen": 2, "areas": 2, "missed": [], "breaks": 0, "took_ms": 2600, "stopped": None})

    def test_stopping_early_names_what_was_missed(self):
        drill = Walk([BED, DOOR], 0)
        walk_to(drill, .5, .5, 0, VISIT_MS + FRAME_MS)
        drill.stop(2000, "asked")
        result = drill.result()
        self.assertEqual((result["seen"], result["missed"], result["stopped"]), (1, ["Door"], "asked"))

    def test_counts_how_often_the_radar_lost_the_person(self):
        drill = Walk([BED, DOOR], 0)
        t = walk_to(drill, 2, 2, 0, 500, track=4)
        t = walk_to(drill, 2, 2, t, 500, track=9)
        walk_to(drill, 2, 2, t, 500, track=12)
        self.assertEqual(drill.snapshot()["breaks"], 2)

    def test_an_area_past_the_walls_is_left_out_and_named(self):
        """11/1: the sample Entry was still in the layout, 2 m past the drawn wall, so the walk could only ever wait for it."""
        room = [(-.5, -.5), (2, -.5), (2, 2), (-.5, 2)]
        zones, left_out = walkable([DOOR, BED], room)
        drill = Walk(zones, 0, left_out)
        self.assertEqual(drill.snapshot()["left_out"], ["Door"])
        walk_to(drill, .5, .5, 0, VISIT_MS + FRAME_MS)
        self.assertFalse(drill.running)

    def test_an_area_reaching_into_the_room_is_kept(self):
        room = [(-2, -2), (.2, -2), (.2, 2), (-2, 2)]
        self.assertEqual(walkable([BED], room), ([BED], []))

    def test_without_walls_every_area_counts(self):
        self.assertEqual(walkable([BED, DOOR], None), ([BED, DOOR], []))

    def test_gives_up_after_five_minutes(self):
        drill = Walk([BED, DOOR], 0)
        drill.tick(299_000)
        self.assertTrue(drill.running)
        drill.tick(300_000)
        self.assertEqual(drill.result()["stopped"], "time")


class WaveTrialTests(unittest.TestCase):
    def play(self, waves_at, extra=()):
        drill = WaveTrial(0)
        for t in range(0, ask(TRIES), FRAME_MS):
            drill.frame([at(1, 1)], HANDS, t)
            if t in waves_at:
                drill.wave(t)
        return drill

    def test_the_phases_follow_the_clock(self):
        drill = WaveTrial(0)
        self.assertEqual(drill.phase(ask(0) - 1), ("ready", 0))
        self.assertEqual(drill.phase(ask(0)), ("wave", 0))
        self.assertEqual(drill.phase(ask(0) + WAVE_MS), ("still", 0))
        self.assertEqual(drill.phase(ask(1)), ("hold", 1))

    def test_ends_after_the_last_try(self):
        drill = self.play(())
        self.assertTrue(drill.running)
        drill.frame([at(1, 1)], HANDS, ask(TRIES))
        self.assertFalse(drill.running)

    def test_a_wave_when_asked_scores(self):
        result = self.play({ask(0) + 2500, ask(2) + 3000}).result()
        self.assertEqual((result["seen"], result["unasked"], result["held"], result["tries"], result["holds"]), (2, 0, 0, TRIES // 2, TRIES // 2))

    def test_a_wave_just_after_the_end_of_the_try_still_counts_for_it(self):
        result = self.play({ask(2) + WAVE_MS + 800}).result()
        self.assertEqual((result["seen"], result["unasked"]), (1, 0))

    def test_a_wave_nobody_asked_for_is_counted_against_it(self):
        result = self.play({ask(0) - 1000, ask(1) + WAVE_MS + 2000}).result()
        self.assertEqual((result["seen"], result["unasked"]), (0, 2))

    def test_two_waves_in_one_try_count_once(self):
        result = self.play({ask(0) + 1000, ask(0) + 4000}).result()
        self.assertEqual((result["seen"], result["unasked"]), (1, 0))

    def test_nothing_counts_after_the_last_try(self):
        drill = WaveTrial(0)
        drill.wave(ask(TRIES))
        self.assertEqual((drill.result()["seen"], drill.result()["unasked"]), (0, 0))

    def test_a_trial_cut_short_counts_only_what_was_asked(self):
        drill = WaveTrial(0)
        drill.frame([at(1, 1)], HANDS, ask(1) + 100)
        drill.stop(ask(1) + 200, "asked")
        self.assertEqual((drill.snapshot()["asked"], drill.snapshot()["holds"]), (1, 1))
        self.assertEqual(WaveTrial(0).snapshot()["asked"], 0)

    def test_a_try_with_nobody_in_view_is_named(self):
        drill = WaveTrial(0)
        for t in range(0, ask(TRIES), FRAME_MS):
            drill.frame([] if drill.phase(t)[1] == 0 else [at(1, 1)], HANDS, t)
        self.assertEqual(drill.result()["away"], 1)

    def test_says_when_the_radar_sent_no_hand_movement(self):
        drill = WaveTrial(0)
        drill.frame([at(1, 1)], None, 0)
        self.assertFalse(drill.result()["hands"])

    def test_keeps_every_time_so_the_run_can_be_used_as_labels(self):
        result = self.play({ask(0) + 2500}).result()
        self.assertEqual((result["asks_ms"][:2], result["holds_ms"][:2]), ([ask(0), ask(2)], [ask(1), ask(3)]))
        self.assertEqual(result["seen_ms"], [ask(0) + 2500])


class HubDrills(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.folder.name), simulate=True))
        await self.hub.start()
        self.hub.states["sim"].connected = True

    async def asyncTearDown(self):
        await self.hub.stop()
        self.folder.cleanup()

    def test_needs_a_live_radar(self):
        self.hub.states["sim"].frame_times.clear()
        self.assertIn("radar", self.hub.start_drill("sim", "walk"))

    def test_a_recording_cannot_be_rehearsed(self):
        self.hub.states["replay"] = type(self.hub.states["sim"])("replay", "replay")
        self.assertIn("live", self.hub.start_drill("replay", "walk"))

    def test_a_fall_trial_hears_the_care_watch(self):
        self.hub.states["sim"].frame_times.append(self.now())
        self.assertIsNone(self.hub.start_drill("sim", "fall"))
        self.hub.drill.reached = ("lie", 3)
        starts, _ = self.hub.drill._starts()
        self.hub._notes(self.hub.states["sim"], [("care.check", {"track": 1, "abrupt": False, "floor": True, "lost": False, "x": 0, "y": 2})],
                        starts["down"] + 20_000)
        self.assertEqual(self.hub.drill.result()["asked_after_s"], 20.0)

    def test_only_one_at_a_time(self):
        self.hub.states["sim"].frame_times.append(self.now())
        self.assertIsNone(self.hub.start_drill("sim", "wave"))
        self.assertIn("already", self.hub.start_drill("sim", "wave"))

    def now(self):
        from s2i_hub.hub import wall_ms
        return wall_ms()

    def test_stop_leaves_the_result_then_done_clears_it(self):
        self.hub.states["sim"].frame_times.append(self.now())
        self.hub.start_drill("sim", "wave")
        self.hub.end_drill()
        drill = self.hub.snapshot()["drill"]
        self.assertFalse(drill["running"])
        self.assertEqual(drill["stopped"], "asked")
        self.hub.end_drill()
        self.assertIsNone(self.hub.snapshot()["drill"])

    def test_the_result_goes_on_the_timeline(self):
        self.hub.states["sim"].frame_times.append(self.now())
        self.hub.start_drill("sim", "walk")
        self.hub.end_drill()
        kinds = [entry["kind"] for entry in self.hub.timeline.list("sim")]
        self.assertIn("drill.walk", kinds)

    def test_losing_the_radar_ends_it_and_says_so(self):
        state = self.hub.states["sim"]
        state.frame_times.append(self.now())
        self.hub.start_drill("sim", "wave")
        state.frame_times.clear()
        self.hub.review_drill(self.now())
        self.assertEqual(self.hub.snapshot()["drill"]["stopped"], "lost")


    def test_a_strip_needs_a_room_with_walls(self):
        self.hub.states["sim"].frame_times.append(self.now())
        self.assertIn("Room", self.hub.start_drill("sim", "strip"))

    def test_a_strip_found_on_a_wall_goes_into_the_room(self):
        self.hub.save_shape({"outline": [[0, 0], [5, 0], [5, 5], [0, 5]], "radar": {"x": 2.5, "y": 0, "heading": 0, "range": 6, "fov": 140, "height": 1.6},
                             "items": [], "openings": [], "lights": []})
        self.hub.states["sim"].frame_times.append(self.now())
        self.assertIsNone(self.hub.start_drill("sim", "strip"))
        drill = self.hub.drill
        for x, y in ((1, .35), (2, .35), (3, .35)):
            drill.stops.append((x, y))
        self.hub.end_drill()
        shape = self.hub.measured_strip()
        self.assertEqual(shape["lights"], [{"wall": 0, "at": 1.0, "length": 2.0, "height": .3, "leds": 30}])
        self.assertIn("drill.strip", [entry["kind"] for entry in self.hub.timeline.list("sim")])


class TurningTheRoomTests(unittest.TestCase):
    def test_furniture_turns_with_the_radar(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = Hub(Config(data_dir=Path(folder)))
            hub.rooms.save_shape({"outline": [(-6, -6), (6, -6), (6, 6), (-6, 6)], "radar": {"x": 0, "y": 0, "heading": 0, "range": 6, "fov": 140, "height": 1.46},
                                  "items": [{"type": "bed", "x": 0, "y": 3, "turn": 10}], "openings": []})
            hub.drill = SimpleNamespace(kind="trace", room={"turn": 90, "heading": 90, "outline": [(-6, -6), (6, -6), (6, 6), (-6, 6)]})
            self.assertEqual(hub.traced_shape()["items"], [{"type": "bed", "x": -3, "y": 0, "turn": 100}])

    def test_a_second_press_does_not_turn_them_again(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = Hub(Config(data_dir=Path(folder)))
            hub.drill = SimpleNamespace(kind="trace", room={"turn": 90, "heading": 90, "outline": [(-6, -6), (6, -6), (6, 6), (-6, 6)]})
            hub.use_trace(hub.traced_shape(), [])
            self.assertIsNone(hub.traced_shape())

    def test_areas_and_furniture_turn_with_the_radar(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = Hub(Config(data_dir=Path(folder)))
            hub.save_layout([{"id": "bed", "name": "Bed", "kind": "bed", "x0": 1, "y0": 3, "x1": 2, "y1": 5}])
            hub.drill = SimpleNamespace(kind="trace", room={"turn": 90, "heading": 90, "outline": [(-6, -6), (6, -6), (6, 6), (-6, 6)]})
            self.assertEqual(hub.traced_zones(), [{"id": "bed", "name": "Bed", "kind": "bed", "x0": -4.5, "x1": -3.5, "y0": .5, "y1": 2.5}])


class PlacesTests(unittest.TestCase):
    def stay(self, drill, x, y, seconds=3.5, start_ms=0):
        for i in range(int(seconds * 1000 / FRAME_MS)):
            drill.frame([at(x, y)], None, start_ms + i * FRAME_MS)
        return start_ms + int(seconds * 1000)

    def test_staying_marks_the_place(self):
        drill = Places(0)
        self.stay(drill, 2, 1)
        self.assertEqual(drill.found, {"door": (2, 1)})
        self.assertEqual(drill.snapshot()["place"], "bed")

    def test_walking_past_does_not(self):
        drill = Places(0)
        for i in range(50):
            drill.frame([at(i * .1, 1)], None, i * FRAME_MS)
        self.assertEqual(drill.found, {})

    def test_staying_where_the_last_one_was_does_not_mark_the_next(self):
        drill = Places(0)
        self.stay(drill, 2, 1, seconds=8)
        self.assertEqual(list(drill.found), ["door"])

    def test_all_four_ends_it(self):
        drill = Places(0)
        end = self.stay(drill, 2, 1)
        end = self.stay(drill, -1, 4, start_ms=end)
        end = self.stay(drill, -3, 2, start_ms=end)
        self.stay(drill, 2, 4, start_ms=end)
        self.assertFalse(drill.running)
        self.assertEqual(sorted(z["kind"] for z in drill.zones()), ["bathroom", "bed", "door", "seat"])

    def test_something_the_room_does_not_have_can_be_skipped(self):
        drill = Places(0)
        drill.skip()
        self.assertEqual(drill.snapshot()["place"], "bed")
        self.assertEqual(drill.snapshot()["step"], 2)

    def test_skipping_them_all_ends_it_with_nothing(self):
        drill = Places(0)
        for _ in range(4):
            drill.skip()
        self.assertFalse(drill.running)
        self.assertEqual(drill.zones(), [])

    def test_an_area_is_centred_where_they_stood(self):
        drill = Places(0)
        self.stay(drill, 2, 1)
        self.assertEqual(drill.zones(), [{"id": "door", "name": "Entry", "kind": "door", "x0": 1.4, "y0": .4, "x1": 2.6, "y1": 1.6}])

    def test_nobody_there_starts_the_wait_again(self):
        drill = Places(0)
        self.stay(drill, 2, 1, seconds=2)
        drill.frame([], None, 2000)
        self.stay(drill, 2, 1, seconds=2, start_ms=2100)
        self.assertEqual(drill.found, {})


def lap(path, corners, step=.1):
    points = [*corners, corners[0]]
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        for i in range(round(math.dist((ax, ay), (bx, by)) / step)):
            at = i * step / math.dist((ax, ay), (bx, by))
            path.add(ax + (bx - ax) * at, ay + (by - ay) * at)
    path.add(*corners[0])


class TraceTests(unittest.TestCase):
    RADAR = {"x": 0, "y": 0, "heading": 0}
    CORNERS = ((-2, .5), (2, .5), (2, 3.5), (-2, 3.5))

    def walked(self, corners=CORNERS, radar=RADAR):
        path = tracing.Path()
        lap(path, corners)
        return tracing.room_from_walk(path, radar)

    def test_a_lap_gives_the_room(self):
        room = self.walked()
        self.assertEqual((room["width"], room["depth"]), (4.7, 3.9))
        self.assertEqual(room["heading"], 0)

    def test_the_walls_are_a_step_outside_the_walk(self):
        xs, ys = zip(*self.walked()["outline"])
        self.assertEqual((min(xs), max(xs), max(ys)), (-2.35, 2.35, 3.85))

    def test_the_radar_stays_in_the_room(self):
        self.assertEqual(min(y for _, y in self.walked()["outline"]), 0)

    def test_a_radar_set_at_an_angle_is_found(self):
        turn = math.radians(-20)
        tilted = [(x * math.cos(turn) - y * math.sin(turn), x * math.sin(turn) + y * math.cos(turn)) for x, y in self.CORNERS]
        room = self.walked(tilted)
        self.assertEqual(room["heading"], 20)
        self.assertAlmostEqual(room["width"], 4.7, delta=.1)

    def test_the_new_heading_is_added_to_the_old(self):
        room = self.walked(radar={"x": 0, "y": 0, "heading": 170})
        self.assertEqual(room["heading"], 170)

    def test_a_radar_placed_elsewhere_moves_the_walls_with_it(self):
        corners = [(x + 2.5, y + 1) for x, y in self.CORNERS]
        xs, ys = zip(*self.walked(corners, {"x": 2.5, "y": 1, "heading": 0})["outline"])
        self.assertEqual((min(xs), max(xs)), (.15, 4.85))

    def test_a_stray_track_does_not_move_a_wall(self):
        path = tracing.Path()
        lap(path, self.CORNERS)
        last = path.points[-1]
        path.points.insert(40, (0, 9))
        path.points[-1] = last
        self.assertLess(tracing.room_from_walk(path, self.RADAR)["depth"], 4.5)

    def test_a_walk_that_does_not_come_back_gives_nothing(self):
        path = tracing.Path()
        for i in range(120):
            path.add(i * .25, 0)
        self.assertIsNone(tracing.room_from_walk(path, self.RADAR))

    def test_back_near_the_start_after_part_of_the_way_gives_nothing(self):
        path = tracing.Path()
        lap(path, ((-2, .5), (2, .5), (2, 3.5)))
        for i in range(30):
            path.add(-2 + i * .1, 3.5)
        self.assertIsNone(tracing.room_from_walk(path, self.RADAR))

    def test_there_and_back_along_a_wall_gives_nothing(self):
        path = tracing.Path()
        for i in range(60):
            path.add(-3 + i * .1, 1)
        for i in range(60):
            path.add(3 - i * .1, 1.05)
        self.assertIsNone(tracing.room_from_walk(path, self.RADAR))

    def test_there_and_back_round_a_corner_gives_nothing(self):
        path = tracing.Path()
        out = [(i * .1, 1) for i in range(40)] + [(4, 1 + i * .1) for i in range(30)]
        for x, y in [*out, *reversed(out)]:
            path.add(x, y)
        self.assertIsNone(tracing.room_from_walk(path, self.RADAR))

    def test_round_and_round_on_the_spot_gives_nothing(self):
        path = tracing.Path()
        for i in range(400):
            path.add(1 + .5 * math.cos(i / 5), 2 + .5 * math.sin(i / 5))
        self.assertIsNone(tracing.room_from_walk(path, self.RADAR))

    def test_a_short_walk_gives_nothing(self):
        path = tracing.Path()
        lap(path, ((0, 1), (1, 1), (1, 2), (0, 2)))
        self.assertIsNone(tracing.room_from_walk(path, self.RADAR))

    def test_it_finishes_itself_when_the_lap_closes(self):
        drill = Trace(self.RADAR, 0)
        points = [*self.CORNERS, self.CORNERS[0]]
        t_ms = 0
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            for i in range(40):
                t_ms += 100
                drill.frame([{"id": 1, "x_mm": round((ax + (bx - ax) * i / 40) * 1000), "y_mm": round((ay + (by - ay) * i / 40) * 1000)}], None, t_ms)
        self.assertFalse(drill.running)
        self.assertEqual(drill.snapshot()["room"]["depth"], 3.9)

    def test_stopping_early_says_there_is_no_room(self):
        drill = Trace(self.RADAR, 0)
        drill.frame([{"id": 1, "x_mm": 0, "y_mm": 1000}], None, 100)
        drill.stop(200, ASKED)
        self.assertIsNone(drill.snapshot()["room"])
        self.assertNotIn("width", drill.result())

    def test_time_runs_out(self):
        drill = Trace(self.RADAR, 0)
        drill.tick(WALK_LIMIT_MS)
        self.assertEqual(drill.stopped, TIME_UP)


if __name__ == "__main__":
    unittest.main()


ROOM = [(0, 0), (5, 0), (5, 5), (0, 5)]


class StripTests(unittest.TestCase):
    def stay(self, drill, x, y, ms, start_ms):
        for t in range(start_ms, start_ms + ms, FRAME_MS):
            drill.frame([at(x, y)], None, t)
        return start_ms + ms

    def test_nothing_counts_in_the_ten_seconds_to_get_there(self):
        drill = Strip(ROOM, 0)
        self.stay(drill, 1, .3, STRIP_READY_MS, 0)
        self.assertEqual(drill.stops, [])
        self.assertEqual(drill.snapshot()["phase"], "ready")

    def test_each_five_seconds_still_beside_it_is_a_stop(self):
        drill = Strip(ROOM, 0)
        t = self.stay(drill, 1, .3, STRIP_HOLD_MS + 200, STRIP_READY_MS)
        t = self.stay(drill, 1.6, .3, STRIP_HOLD_MS + 200, t)
        self.stay(drill, 2.2, .3, STRIP_HOLD_MS + 200, t)
        self.assertEqual(drill.stops, [(1, .3), (1.6, .3), (2.2, .3)])

    def test_walking_along_without_stopping_marks_nothing(self):
        drill = Strip(ROOM, 0)
        for i in range(60):
            drill.frame([at(1 + i * .05, .3)], None, STRIP_READY_MS + i * FRAME_MS)
        self.assertEqual(drill.stops, [])

    def test_staying_on_marks_the_same_stop_once(self):
        drill = Strip(ROOM, 0)
        self.stay(drill, 1, .3, 3 * STRIP_HOLD_MS, STRIP_READY_MS)
        self.assertEqual(drill.stops, [(1, .3)])

    def test_done_finds_the_strip_on_the_wall(self):
        drill = Strip(ROOM, 0, drawn=[{"wall": 0, "at": .9, "length": 1.5, "height": .3, "leds": 60}])
        t = STRIP_READY_MS
        for x in (1, 1.5, 2, 2.5):
            t = self.stay(drill, x, .35, STRIP_HOLD_MS + 200, t)
        drill.stop(t, ASKED)
        found = drill.snapshot()["found"]
        self.assertEqual((found["wall"], found["at"], found["length"]), (0, 1.0, 1.5))
        self.assertEqual(found["drawn"], {"at": .9, "length": 1.5})
        self.assertEqual(drill.result()["stops"], 4)

    def test_stopping_after_one_stop_finds_nothing(self):
        drill = Strip(ROOM, 0)
        t = self.stay(drill, 1, .3, STRIP_HOLD_MS + 200, STRIP_READY_MS)
        drill.stop(t, ASKED)
        self.assertIsNone(drill.snapshot()["found"])

    def test_it_ends_after_three_minutes(self):
        drill = Strip(ROOM, 0)
        drill.tick(180_000)
        self.assertEqual(drill.stopped, TIME_UP)
