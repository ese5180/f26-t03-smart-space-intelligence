from pathlib import Path
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.presence import ALL_FEATURES, FILL, PROFILE, VETO_HIDE, VETO_SHOW, Presence, Trees, load, percentile
from s2i_hub.settings import DEFAULTS
from s2i_hub.state import GatewayState

RADAR = {"x": 0.0, "y": 0.0, "heading": 0.0, "height": 1.63}


def track(track_id, x, y, z=0):
    return {"id": track_id, "x_mm": x, "y_mm": y, "z_mm": z}


class Chances:
    """Stands in for the trees: the same chance for every track."""
    def __init__(self, chance):
        self.row_chance = chance

    def chance(self, row):
        return self.row_chance

    @staticmethod
    def of(chance):
        return Chances(chance)


class ByTrack:
    """Stands in for the trees: a chance per track, told apart by the track's height, 10 mm a track number."""
    def __init__(self, chances):
        self.chances = chances

    def chance(self, row):
        z = round((row[ALL_FEATURES.index("track_h")] - RADAR["height"]) * 1000)
        return self.chances[z // 10]


class Percentile(unittest.TestCase):
    def test_it_is_numpys_linear_percentile(self):
        values = [1.0, 2.0, 3.0, 4.0]
        self.assertAlmostEqual(percentile(values, 10), 1.3)
        self.assertAlmostEqual(percentile(values, 50), 2.5)
        self.assertAlmostEqual(percentile(values, 90), 3.7)
        self.assertEqual(percentile([5.0], 90), 5.0)


class TreesTests(unittest.TestCase):
    def spec(self):
        # one tree on 1.5s_rate: <= 10 (or missing) gives -2, more gives +2
        return {"features": ["1.5s_rate"], "baseline": 0.0,
                "trees": [[[0, 10.0, 1, 1, 2, 0.0], [-1, 0, 0, 0, 0, -2.0], [-1, 0, 0, 0, 0, 2.0]]]}

    def row(self, rate):
        row = [0.0] * len(ALL_FEATURES)
        row[ALL_FEATURES.index("1.5s_rate")] = rate
        return row

    def test_a_split_goes_left_at_or_under_its_threshold(self):
        trees = Trees(self.spec())
        self.assertAlmostEqual(trees.chance(self.row(10.0)), 1 / (1 + math.exp(2)))
        self.assertAlmostEqual(trees.chance(self.row(11.0)), 1 / (1 + math.exp(-2)))

    def test_a_missing_value_goes_the_way_it_was_trained_to(self):
        trees = Trees(self.spec())
        self.assertAlmostEqual(trees.chance(self.row(float("nan"))), 1 / (1 + math.exp(2)))

    def test_the_shipped_model_reads_and_gives_a_chance(self):
        trees = load()
        self.assertTrue(set(trees.features) <= set(ALL_FEATURES))
        self.assertNotIn("age", trees.features)   # how long a track has lasted told the recording, not the body
        p = trees.chance([float("nan")] * len(ALL_FEATURES))
        self.assertTrue(0 <= p <= 1)


class Features(unittest.TestCase):
    def test_points_count_for_the_track_they_are_nearest(self):
        p = Presence()
        p.note([track(1, 0, 2000), track(2, 1000, 2000)], 0)
        # three points by track 1, one between nearer track 2, one far off
        p.cloud(0, [[0, 2000, 0, 0, 40], [100, 2000, 0, 0, 40], [0, 2100, 0, 0, 40], [600, 2000, 0, 0, 40],
                    [5000, 5000, 0, 0, 40]])
        rows = p.features([track(1, 0, 2000), track(2, 1000, 2000)], 100, RADAR)
        rate, own = ALL_FEATURES.index("0.5s_rate"), ALL_FEATURES.index("0.5s_own_rate")
        self.assertAlmostEqual(rows[0][rate], 4 / .5)    # within 0.6 m of track 1: all but the far one
        self.assertAlmostEqual(rows[0][own], 3 / .5)     # nearer track 1 than track 2
        self.assertAlmostEqual(rows[1][rate], 1 / .5)
        self.assertAlmostEqual(rows[1][own], 1 / .5)

    def test_old_points_leave_the_windows(self):
        p = Presence()
        p.note([track(1, 0, 2000)], 0)
        p.cloud(0, [[0, 2000, 0, 0, 40]])
        rows = p.features([track(1, 0, 2000)], 5000, RADAR)
        self.assertEqual(rows[0][ALL_FEATURES.index("4.0s_rate")], 0)
        self.assertAlmostEqual(rows[0][ALL_FEATURES.index("10.0s_rate")], 1 / 10)
        self.assertAlmostEqual(rows[0][ALL_FEATURES.index("since_point")], 5.0)

    def test_a_track_that_stops_counts_how_long_it_has_stood(self):
        p = Presence()
        for i in range(10):
            p.note([track(1, i * 100, 2000)], i * 100)
        for i in range(10, 41):
            p.note([track(1, 900, 2000)], i * 100)
        rows = p.features([track(1, 900, 2000)], 4000, RADAR)
        self.assertAlmostEqual(rows[0][ALL_FEATURES.index("frozen")], 3.1)
        self.assertEqual(rows[0][ALL_FEATURES.index("moves_3s")], 0)
        self.assertAlmostEqual(rows[0][ALL_FEATURES.index("path_10s")], .9)


class Deciding(unittest.TestCase):
    def run_frames(self, presence, raw, inside, shown, frames):
        out = None
        for i in range(frames):
            out = presence.frame(raw, inside, shown, i * 100, RADAR)
        return [t["id"] for t in out]

    def test_without_a_model_the_rules_stand(self):
        p = Presence()
        shown = [track(1, 0, 2000)]
        self.assertEqual(p.frame(shown, shown, shown, 0, RADAR), shown)

    def test_a_track_the_model_is_sure_is_nobody_is_hidden(self):
        p = Presence(Chances.of(.05))
        raw = [track(1, 0, 2000)]
        self.assertEqual(self.run_frames(p, raw, raw, raw, 10), [])

    def test_a_hidden_track_is_not_brought_back_while_someone_is_shown(self):
        p = Presence(Chances.of(.99))
        raw = [track(1, 0, 2000), track(2, 1500, 2000)]
        self.assertEqual(self.run_frames(p, raw, raw, raw[:1], 10), [1])

    def test_when_the_veto_leaves_nobody_the_likeliest_hidden_track_is_shown(self):
        p = Presence(ByTrack({1: .05, 2: .7, 3: .9}))
        raw = [track(1, 0, 2000, 10), track(2, 1000, 2000, 20), track(3, -1000, 2000, 30)]
        self.assertEqual(self.run_frames(p, raw, raw, raw[:1], 10), [3])

    def test_a_likely_track_far_from_the_vetoed_one_is_not_shown_instead(self):
        p = Presence(ByTrack({1: .05, 2: .9}))
        raw = [track(1, 0, 2000, 10), track(2, 0, 4000, 20)]
        self.assertEqual(self.run_frames(p, raw, raw, raw[:1], 10), [])

    def test_none_is_shown_instead_if_none_is_likely_enough(self):
        p = Presence(ByTrack({1: .05, 2: FILL - .1}))
        raw = [track(1, 0, 2000, 10), track(2, 1000, 2000, 20)]
        self.assertEqual(self.run_frames(p, raw, raw, raw[:1], 10), [])

    def test_in_between_the_rules_stand(self):
        p = Presence(Chances.of(.7))
        raw = [track(1, 0, 2000), track(2, 1500, 2000)]
        self.assertEqual(self.run_frames(p, raw, raw, raw[:1], 10), [1])

    def test_a_vetoed_track_needs_the_chance_back_over_the_higher_line(self):
        p = Presence(Chances.of(.1))
        raw = [track(1, 0, 2000)]
        self.run_frames(p, raw, raw, raw, 10)
        p.trees = Chances.of((VETO_HIDE + VETO_SHOW) / 2)   # between the lines: stays hidden
        out = [t["id"] for t in [p.frame(raw, raw, raw, 1000 + i * 100, RADAR) for i in range(60)][-1]]
        self.assertEqual(out, [])
        p.trees = Chances.of(.9)
        out = [t["id"] for t in [p.frame(raw, raw, raw, 7000 + i * 100, RADAR) for i in range(60)][-1]]
        self.assertEqual(out, [1])

    def test_lines_are_in_order(self):
        self.assertLess(VETO_HIDE, VETO_SHOW)
        self.assertLessEqual(VETO_HIDE, FILL)


class InTheHub(unittest.TestCase):
    def test_off_by_default(self):
        self.assertFalse(DEFAULTS["tracking"]["learned"])
        state = GatewayState("gw-1", "gateway", "", settings=DEFAULTS)
        self.assertIsNone(state._learned())

    def state(self, kind, profile):
        state = GatewayState("gw-1", kind, "", settings={**DEFAULTS, "tracking": {"learned": True}})
        state.radar.status = {"profile": profile}
        return state

    def test_on_for_the_radar_and_replays(self):
        for kind in ("gateway", "replay"):
            self.assertIsNotNone(self.state(kind, PROFILE)._learned())

    def test_only_with_the_radar_settings_it_was_trained_on(self):
        self.assertIsNone(self.state("gateway", "fine-tall")._learned())
        self.assertIsNone(GatewayState("gw-1", "gateway", "", settings={**DEFAULTS, "tracking": {"learned": True}})._learned())

    def test_never_for_the_practice_person_who_has_no_points(self):
        self.assertIsNone(self.state("simulator", PROFILE)._learned())


if __name__ == "__main__":
    unittest.main()
