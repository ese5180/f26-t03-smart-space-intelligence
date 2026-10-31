"""The two exercises a person does in front of the radar, on the frames' own clock."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.drills import PERIOD_MS, READY_MS, TRIES, VISIT_MS, WAVE_MS, Walk, WaveTrial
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


def ask(number):
    """When try number (from 0) begins, counted from a trial that started at 0."""
    return READY_MS + number * PERIOD_MS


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
        self.assertEqual(drill.phase(ask(1)), ("wave", 1))

    def test_ends_after_the_last_try(self):
        drill = self.play(())
        self.assertTrue(drill.running)
        drill.frame([at(1, 1)], HANDS, ask(TRIES))
        self.assertFalse(drill.running)

    def test_a_wave_when_asked_scores(self):
        result = self.play({ask(0) + 2500, ask(3) + 3000}).result()
        self.assertEqual((result["seen"], result["unasked"], result["tries"]), (2, 0, TRIES))

    def test_a_wave_just_after_the_end_of_the_try_still_counts_for_it(self):
        result = self.play({ask(1) + WAVE_MS + 800}).result()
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
        self.assertEqual(drill.snapshot()["asked"], 2)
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
        self.assertEqual(result["asks_ms"][:2], [ask(0), ask(1)])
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


if __name__ == "__main__":
    unittest.main()
