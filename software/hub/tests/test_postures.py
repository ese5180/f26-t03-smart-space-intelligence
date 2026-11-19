"""The heights below are the ones read from the 10/31 labelled recording, with the radar 1.46 m up."""
from collections import deque
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.postures import AFTER_WALK_MS, BODY_LEAST, FLOOR, Bodies, Facing, Postures, SIT, STAND, WINDOW_MS

FRAME_MS = 100
RADAR_M = 1.46


def target(height_m, x=0.0, y=1.0, track=1):
    return {"id": track, "x_mm": int(x * 1000), "y_mm": int(y * 1000), "z_mm": round((height_m - RADAR_M) * 1000)}


def hold(postures, height_m, seconds=4, start_ms=0, x=0.0, y=1.0, top=None, fast=0, track=1, head=None):
    """top is the highest point near the track, above the floor, and fast the fast points each frame. Leave top out for a
    source that says nothing about its points. head, if given, is the highest point in every fourth frame instead: standing
    close by, the head shows above the radar now and then."""
    notes = []
    for i in range(int(seconds * 1000 / FRAME_MS)):
        highest = head if head is not None and i % 4 == 0 else top
        motion = None if top is None else {"track": track, "near": 5, "toward": fast, "away": 0, "mean_m_s": 0, "height_m": 0, "top_m": highest - RADAR_M}
        notes += postures.frame([target(height_m, x, y, track)], RADAR_M, start_ms + i * FRAME_MS, motion)
    return notes


class CloseByTests(unittest.TestCase):
    """At a desk a metre away. On 11/1 someone 186 cm tall read 1.19 to 1.28 m sitting and 1.4 to 1.6 m standing by the
    highest point, and sitting down took 8 s to show."""

    @staticmethod
    def motion(top, near=5, fast=2):
        return {"track": 1, "near": near, "toward": fast, "away": 0, "mean_m_s": 0, "height_m": 0, "top_m": top - RADAR_M}

    def standing(self):
        postures = Postures()
        hold(postures, 1.35, seconds=8, top=1.5, fast=2)
        return postures

    def sitting(self):
        postures = self.standing()
        hold(postures, 1.05, seconds=4, start_ms=8000, top=1.24, fast=2)
        self.assertEqual(postures.of(1), SIT)
        return postures

    def test_sitting_down_shows_within_three_seconds(self):
        postures = self.standing()
        hold(postures, 1.05, seconds=3, start_ms=8000, top=1.24, fast=2)
        self.assertEqual(postures.of(1), SIT)

    def test_sitting_and_standing_do_not_swap_frame_by_frame(self):
        """11/1: a high reading left over in the longer window said stand, the shorter one said sit, six swaps in a second."""
        postures = self.sitting()
        notes = hold(postures, 1.05, seconds=1, start_ms=12000, top=2.1, fast=2)
        notes += hold(postures, 1.05, seconds=3, start_ms=13000, top=.95, fast=2)
        self.assertLessEqual(len(notes), 2)

    def test_going_down_shows_at_once_whatever_just_changed(self):
        postures = self.standing()
        hold(postures, 1.05, seconds=3, start_ms=8000, top=1.24, fast=2)
        self.assertEqual(postures.of(1), SIT)
        hold(postures, .3, seconds=5, start_ms=11000, top=.4, fast=2)   # on the floor by every reading from 2.5 s, held 2 s
        self.assertEqual(postures.of(1), FLOOR)

    def test_sitting_down_right_after_walking_up_shows_as_soon(self):
        postures = Postures()
        for i in range(60):
            postures.frame([target(1.3, 0, 3 - i * .0333)], RADAR_M, i * FRAME_MS, self.motion(1.5))
        hold(postures, 1.05, seconds=5, start_ms=6000, top=1.24, fast=2)
        self.assertEqual(postures.of(1), SIT)

    def test_getting_up_shows_within_four_seconds(self):
        postures = self.sitting()
        hold(postures, 1.3, seconds=4, start_ms=12_000, top=1.5, fast=2, head=1.75)
        self.assertEqual(postures.of(1), STAND)

    def test_leaning_in_does_not_stand_a_sitter_up(self):
        """11/3 on the max profile, 0.75 m away: leaning in to reach for something put the highest point at 1.43 to 1.49 m,
        the radar's own height, and they were stood up for 4 s."""
        postures = self.sitting()
        hold(postures, 1.3, seconds=6, start_ms=12_000, top=1.46, fast=2)
        self.assertEqual(postures.of(1), SIT)

    def test_stray_high_points_do_not_stand_a_sitter_up(self):
        postures = self.sitting()
        for i in range(80):
            postures.frame([target(1.05)], RADAR_M, 12_000 + i * FRAME_MS, self.motion(2.25 if i % 10 == 0 else 1.24))
        self.assertEqual(postures.of(1), SIT)

    def test_arms_moving_at_a_desk_do_not_stand_a_sitter_up(self):
        postures = self.sitting()
        hold(postures, 1.05, seconds=20, start_ms=12_000, top=1.33, fast=2)
        self.assertEqual(postures.of(1), SIT)

    def test_a_sitter_the_radar_stops_seeing_stays_sitting(self):
        postures = self.sitting()
        for i in range(100):
            postures.frame([target(1.3)], RADAR_M, 12_000 + i * FRAME_MS, self.motion(RADAR_M, near=0, fast=0))
        self.assertEqual(postures.of(1), SIT)

    def test_a_sliding_track_with_no_fast_points_does_not_stand_a_sitter_up(self):
        """The track moved a metre onto a reflection while they sat there."""
        postures = self.sitting()
        hold(postures, 1.05, seconds=6, start_ms=12_000, top=1.24)
        for i in range(40):
            postures.frame([target(1.3, -i * .02)], RADAR_M, 18_000 + i * FRAME_MS, self.motion(1.46, near=1, fast=0))
        self.assertEqual(postures.of(1), SIT)

    def test_nothing_changes_without_fast_points(self):
        postures = self.standing()
        hold(postures, 1.35, seconds=6, start_ms=8000, top=1.5)
        hold(postures, 1.35, seconds=25, start_ms=14_000, top=1.24)
        self.assertEqual(postures.of(1), STAND)

    def test_walking_past_close_by_is_standing_though_the_top_reads_low(self):
        postures = self.standing()
        for i in range(30):
            postures.frame([target(1.25, -1.2 + i * .08, .7)], RADAR_M, 8000 + i * FRAME_MS, self.motion(1.22))
        self.assertEqual(postures.of(1), STAND)

    def test_standing_two_metres_away_is_not_held_to_the_line_for_close_by(self):
        postures = Postures()
        hold(postures, 1.2, seconds=8, y=2.0, top=1.22, fast=2)
        self.assertEqual(postures.of(1), STAND)


class OnAChair(unittest.TestCase):
    """11/3 on the max profile (32 height steps): someone on a chair 1.1 to 1.5 m away, raising an arm now and then, was
    stood up 13 times in 84 s. Sitting, their highest point sat on the line; standing, the head shows above the radar."""

    def frames(self, postures, seconds, start_ms, top, y=1.45, head=None, arm=None, fast=2):
        for i in range(int(seconds * 1000 / FRAME_MS)):
            highest = head if head is not None and i % 4 == 0 else arm if arm is not None and i % 3 == 0 else top
            motion = {"track": 1, "near": 6, "toward": fast, "away": 0, "mean_m_s": 0, "height_m": -.4,
                      "top_m": highest - RADAR_M, "raised": int(arm is not None and i % 3 == 0)}
            postures.frame([target(1.05, 0, y)], RADAR_M, start_ms + i * FRAME_MS, motion)

    def sitting(self):
        postures = Postures()
        postures.grid = 16
        self.frames(postures, 6, 0, 1.15)
        self.assertEqual(postures.of(1), SIT)
        return postures

    def test_a_sitter_reading_on_the_line_stays_sitting(self):
        postures = self.sitting()
        self.frames(postures, 10, 6000, 1.40)
        self.assertEqual(postures.of(1), SIT)

    def test_standing_up_shows_the_head(self):
        postures = self.sitting()
        self.frames(postures, 10, 6000, 1.40, head=1.75)
        self.assertEqual(postures.of(1), STAND)

    def test_an_arm_raised_is_not_the_head(self):
        postures = self.sitting()
        self.frames(postures, 10, 6000, 1.40, arm=2.05)
        self.assertEqual(postures.of(1), SIT)

    def test_nor_when_the_node_misses_the_arm_but_a_hand_is_drawn(self):
        postures = Postures()
        postures.grid = 16
        self.frames(postures, 6, 0, 1.15)
        for i in range(100):
            motion = {"track": 1, "near": 6, "toward": 2, "away": 0, "mean_m_s": 0, "height_m": -.2,
                      "top_m": (1.9 if i % 2 else 1.4) - RADAR_M, "raised": 0}
            postures.frame([target(1.05, 0, 1.45)], RADAR_M, 6000 + i * FRAME_MS, motion, hand_up=lambda track: True)
        self.assertEqual(postures.of(1), SIT)

    def test_on_the_old_grid_further_off_it_is_as_it_was(self):
        """16 height steps put lines 0.18 m apart at 1.45 m, too coarse to see the head by."""
        postures = Postures()
        self.frames(postures, 6, 0, 1.0)
        self.frames(postures, 10, 6000, 1.40)
        self.assertEqual(postures.of(1), STAND)


class StillBody(unittest.TestCase):
    """11/3, a trial on a chair 1.6 m away (max profile): the still points' median read 0.80 to 0.93 m sitting, an arm up,
    waving and reaching included, and 1.11 to 1.12 m standing 1.3 m away, where the highest point read sitting."""

    def play(self, postures, seconds, start_ms, body, y, top=1.25, raised_moving=0, fast=2, hand=False):
        for i in range(int(seconds * 1000 / FRAME_MS)):
            motion = {"track": 1, "near": 6, "toward": fast, "away": 0, "mean_m_s": 0, "height_m": -.4, "top_m": top - RADAR_M,
                      "raised": int(bool(raised_moving)), "raised_moving": raised_moving}
            postures.frame([target(1.0, 0, y if not callable(y) else y(i))], RADAR_M, start_ms + i * FRAME_MS, motion,
                           hand_up=lambda track: hand, body=lambda track: body)

    def seated(self):
        postures = Postures()
        postures.grid = 16
        self.play(postures, 6, 0, .86, 1.6, top=1.15)
        self.assertEqual(postures.of(1), SIT)
        return postures

    def stand_up(self, postures, start_ms):
        """Up out of the chair 1.6 m away and forwards to 1.3 m, a burst of fast points, then standing still."""
        self.play(postures, 1, start_ms, .86, lambda i: 1.6 - i * .03, top=1.2, fast=4)
        self.play(postures, 4, start_ms + 1000, 1.12, 1.3, top=1.3)

    def test_standing_up_in_front_of_the_chair_shows(self):
        postures = self.seated()
        self.stand_up(postures, 6000)
        self.assertEqual(postures.of(1), STAND)

    def test_an_arm_up_sitting_leaves_them_sitting(self):
        postures = self.seated()
        self.play(postures, 8, 6000, .90, 1.6, top=1.55, raised_moving=2, hand=True)
        self.assertEqual(postures.of(1), SIT)

    def test_sitting_down_again_shows(self):
        postures = self.seated()
        self.stand_up(postures, 6000)
        self.play(postures, 4, 11_000, 1.12, 1.3, top=1.3)
        self.play(postures, 1, 15_000, 1.0, lambda i: 1.3 + i * .05, top=1.1, fast=4)   # back into the chair
        self.play(postures, 5, 16_000, .84, 1.8, top=1.1)
        self.assertEqual(postures.of(1), SIT)

    def test_waving_standing_does_not_sit_them_down(self):
        """Waving moves the body too, and what is left still is the legs: 0.84 to 0.91 m standing 1.9 m away."""
        postures = self.seated()
        self.stand_up(postures, 6000)
        self.play(postures, 6, 11_000, .85, 1.3, raised_moving=3)
        self.assertEqual(postures.of(1), STAND)

    def test_a_moment_without_still_points_changes_nothing(self):
        postures = self.seated()
        self.stand_up(postures, 6000)
        self.play(postures, 3, 11_000, None, 1.3, top=1.20)
        self.assertEqual(postures.of(1), STAND)

    def test_without_a_point_cloud_the_highest_points_decide(self):
        postures = Postures()
        postures.grid = 16
        self.play(postures, 6, 0, None, 1.6, top=1.15)
        self.play(postures, 8, 6000, None, 1.6, top=1.80)
        self.assertEqual(postures.of(1), STAND)

    def test_close_to_the_radar_it_is_left_to_the_highest_points(self):
        """At a desk 0.75 m away a sitter read 1.02 m, too near the line."""
        postures = Postures()
        postures.grid = 16
        self.play(postures, 6, 0, None, .8, top=1.15)
        self.play(postures, 10, 6000, 1.12, .8, top=1.15)
        self.assertEqual(postures.of(1), SIT)


class WalkThenStop(unittest.TestCase):
    """Areas play no part (11/4): someone who walks somewhere and stops reads by the line wherever they are."""

    def walk_then_stop(self, body, y=1.6):
        postures = Postures()
        postures.grid = 16
        for i in range(30):   # 2 m in 3 s, then still
            motion = {"track": 1, "near": 6, "toward": 2, "away": 0, "mean_m_s": .6, "height_m": -.4, "top_m": 1.3 - RADAR_M,
                      "raised": 0, "raised_moving": 0}
            postures.frame([target(1.0, 0, y + 2 - i / 15)], RADAR_M, i * FRAME_MS, motion, body=lambda track: body)
        for i in range(30, 100):   # a sitter's highest points read 0.8 to 1.2 m
            motion = {"track": 1, "near": 6, "toward": 1, "away": 0, "mean_m_s": 0, "height_m": -.4, "top_m": 1.1 - RADAR_M,
                      "raised": 0, "raised_moving": 0}
            postures.frame([target(1.0, 0, y)], RADAR_M, i * FRAME_MS, motion, body=lambda track: body)
        return postures.of(1)

    def test_over_the_line_is_standing(self):
        self.assertEqual(self.walk_then_stop(1.0), STAND)

    def test_under_it_is_sitting(self):
        self.assertEqual(self.walk_then_stop(.92), SIT)
        self.assertEqual(self.walk_then_stop(.84), SIT)


class FarBody(unittest.TestCase):
    """11/5, coached with the camera, 16 height bins: the body's still points read 0.83 to 0.99 m standing 2.4 to 2.5 m
    away, on lines 0.16 m apart there, and 0.66 to 0.76 m sitting 2.6 to 2.7 m away."""

    def play(self, postures, seconds, start_ms, body, y, top, fast=0, hand=False):
        for i in range(int(seconds * 1000 / FRAME_MS)):
            motion = {"track": 1, "near": 8, "toward": fast, "away": 0, "mean_m_s": 0, "height_m": -.6, "top_m": top - RADAR_M,
                      "raised": int(hand), "raised_moving": 0}
            postures.frame([target(.9, 0, y if not callable(y) else y(i))], RADAR_M, start_ms + i * FRAME_MS, motion,
                           hand_up=lambda track: hand, body=lambda track: body)

    def seated(self):
        postures = Postures()
        postures.grid = 16
        self.play(postures, 20, 0, .75, 2.7, 1.0)
        self.assertEqual(postures.of(1), SIT)
        return postures

    def test_standing_on_the_lower_line_after_a_walk_is_standing(self):
        postures = Postures()
        postures.grid = 16
        self.play(postures, 6, 0, 1.05, 1.5, 1.4, fast=1)
        self.assertEqual(postures.of(1), STAND)
        self.play(postures, 2, 6000, .99, lambda i: 1.5 + i * .0475, 1.3, fast=2)   # walking out to 2.45 m
        self.play(postures, 12, 8000, .84, 2.45, 1.15, fast=1)
        self.assertEqual(postures.of(1), STAND)

    def test_lowering_a_hand_sitting_is_not_standing_up(self):
        """23:06 that evening: a burst as the hand came down, and the body 0.94 to 0.97 m for under 2 s, then back."""
        postures = self.seated()
        self.play(postures, 1, 20_000, .75, 2.7, 1.3, fast=4)
        self.play(postures, 1.8, 21_000, .96, 2.66, 1.3)
        self.play(postures, 6, 22_800, .75, 2.66, 1.3)
        self.assertEqual(postures.of(1), SIT)

    def test_a_hand_held_up_sitting_is_not_standing(self):
        """In a rehearsal on 11/4, 2.7 m off, a hand held up lifted the body's still points to 0.96 to 1.14 m."""
        postures = self.seated()
        self.play(postures, 6, 20_000, 1.05, 2.7, 1.46, fast=2, hand=True)
        self.assertEqual(postures.of(1), SIT)


class StoodUp(unittest.TestCase):
    """11/3, seven seat trials 1.6 to 2.2 m away: each stand-up was a burst of fast points with the track 0.32 to 0.94 m
    nearer the radar and then the highest points at 1.21 to 1.55 m, while the body's still points standing read 0.79 to
    1.20, as often under the line as over it. Reaching forward moved the track as far but left the highest points at
    0.94 to 1.15; each sit-down went 0.51 to 0.87 m back with the track and the body lower."""

    def play(self, postures, seconds, start_ms, height, body, y, top, fast=0):
        for i in range(int(seconds * 1000 / FRAME_MS)):
            motion = {"track": 1, "near": 8, "toward": fast, "away": 0, "mean_m_s": -.5 if fast else 0, "height_m": height - .1 - RADAR_M,
                      "top_m": top - RADAR_M, "raised": 0, "raised_moving": 0}
            postures.frame([target(height, 0, y if not callable(y) else y(i))], RADAR_M, start_ms + i * FRAME_MS, motion,
                           body=lambda track: body)

    def seated(self):
        postures = Postures()
        postures.grid = 16
        self.play(postures, 10, 0, .55, .62, 1.9, .85, fast=1)
        self.assertEqual(postures.of(1), SIT)
        return postures

    def test_standing_up_shows_though_the_body_reads_under_the_line(self):
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .04, 1.0, fast=4)   # up and forwards
        self.play(postures, 4, 11_000, .95, .79, 1.5, 1.3)
        self.assertEqual(postures.of(1), STAND)

    def test_reaching_forward_leaves_them_sitting(self):
        """The arm drags the track as far, but the highest points stay low."""
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .04, .95, fast=4)
        self.play(postures, 4, 11_000, .8, .75, 1.5, 1.0)
        self.assertEqual(postures.of(1), SIT)

    def test_a_hand_up_leaves_them_sitting(self):
        """The highest points go as high, but the track stays where it was."""
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .01, 1.3, fast=4)
        self.play(postures, 4, 11_000, .7, .7, 1.8, 1.45)
        self.assertEqual(postures.of(1), SIT)

    def test_standing_up_where_they_sat_shows_once_the_move_is_over(self):
        """11/3 23:25: the track came 0.20 m nearer and stayed there."""
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .02, 1.0, fast=4)
        self.play(postures, 1, 11_000, .95, .79, 1.7, 1.24)
        self.assertEqual(postures.of(1), SIT)   # too short a move to tell at once
        self.play(postures, 3, 12_000, .95, .79, 1.7, 1.24)
        self.assertEqual(postures.of(1), STAND)

    def test_standing_up_in_place_shows_by_the_body_rising_over_the_line(self):
        """11/4, 6.5 cm profile: up beside the chair 2.1 m off, the track 0.14 m nearer, the body 0.21 m higher."""
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .01, 1.0, fast=4)
        self.play(postures, 4, 11_000, .95, 1.07, 1.8, 1.4)   # as measured: the body at 1.07 m, over the line
        self.assertEqual(postures.of(1), STAND)

    def test_a_body_rising_but_under_the_line_leaves_them_sitting(self):
        """The same rise with the body still under the line is no stand-up: a hand held up sitting lifted it 0.17 m."""
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .01, 1.0, fast=4)
        self.play(postures, 4, 11_000, .6, .79, 1.8, 1.0)
        self.assertEqual(postures.of(1), SIT)

    def test_a_hand_dragging_the_track_and_letting_go_leaves_them_sitting(self):
        """Waving and holding a hand up dragged the track 0.22 m nearer and it came back."""
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .022, 1.3, fast=4)
        self.play(postures, 5, 11_000, .7, .7, 1.9, 1.45)
        self.assertEqual(postures.of(1), SIT)

    def far_seated(self, y=3.2):
        postures = Postures()
        postures.grid = 16
        self.play(postures, 10, 0, .5, .55, y, .84, fast=1)
        self.assertEqual(postures.of(1), SIT)
        return postures

    def test_far_off_a_stand_up_has_fewer_fast_points_and_reads_lower(self):
        """11/3 3.2 m off: 24 and 25 fast points a second at 12.5 frames a second, the highest points at 1.08 m."""
        postures = self.far_seated()
        self.play(postures, 1, 10_000, .55, .58, lambda i: 3.2 - i * .03, 1.0, fast=2)
        self.play(postures, 4, 11_000, .75, .7, 2.9, 1.08)
        self.assertEqual(postures.of(1), STAND)

    def test_far_off_a_seated_wave_is_too_few_fast_points(self):
        postures = self.far_seated()
        self.play(postures, 5, 10_000, .55, .58, 3.2, 1.25, fast=1)
        self.assertEqual(postures.of(1), SIT)

    def test_close_by_standing_up_after_holding_a_hand_up(self):
        """11/3 1.3 m off: a hand held up and waved for 16 s read as high as standing, then they stood up."""
        postures = Postures()
        postures.grid = 16
        self.play(postures, 10, 0, .55, .62, 1.38, 1.05, fast=1)        # sitting
        self.play(postures, 14, 10_000, .55, .62, 1.38, 1.38, fast=1)   # a hand up and waving
        self.assertEqual(postures.of(1), SIT)
        self.play(postures, 1, 24_000, .6, .62, lambda i: 1.38 - i * .03, 1.1, fast=4)
        self.play(postures, 4, 25_000, .85, .8, 1.15, 1.24)
        self.assertEqual(postures.of(1), STAND)

    def test_rolling_back_from_a_desk_and_in_again_leaves_them_sitting(self):
        """11/5 23:02: rolled back in the chair to 1.34 m and in again to 1.03 to 1.15 m, a burst with the track 0.36 m nearer and
        the highest points from 0.97 to 1.19 m. Sitting at a desk that close reads 1.12 to 1.14 m."""
        postures = Postures()
        postures.grid = 16
        self.play(postures, 10, 0, .55, .72, 1.34, .97, fast=1)
        self.assertEqual(postures.of(1), SIT)
        self.play(postures, 1, 10_000, .6, .72, lambda i: 1.34 - i * .033, 1.0, fast=4)   # in to 1.03 m
        self.play(postures, 4, 11_000, .75, .82, 1.15, 1.19)
        self.assertEqual(postures.of(1), SIT)

    def test_without_the_burst_nothing_changes(self):
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .04, 1.0, fast=1)
        self.play(postures, 4, 11_000, .95, .79, 1.5, 1.3)
        self.assertEqual(postures.of(1), SIT)

    def test_sitting_down_again_shows_when_they_go_back_into_the_seat(self):
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .04, 1.0, fast=4)
        self.play(postures, 8, 11_000, .95, .79, 1.5, 1.3)
        self.assertEqual(postures.of(1), STAND)
        self.play(postures, 1, 19_000, .8, .7, lambda i: 1.5 + i * .05, 1.0, fast=4)   # back and down
        self.play(postures, 5, 20_000, .55, .62, 1.95, .85)
        self.assertEqual(postures.of(1), SIT)

    def test_standing_up_soon_after_sitting_down_shows(self):
        """11/4: sat down, then stood up as the next burst began 1.3 s later, and was read sitting 10 s more."""
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .04, 1.0, fast=4)
        self.play(postures, 8, 11_000, .95, .79, 1.5, 1.3)
        self.play(postures, 1, 19_000, .8, .7, lambda i: 1.5 + i * .05, 1.0, fast=4)   # back and down
        self.play(postures, 3, 20_000, .55, .62, 1.98, .9)
        self.assertEqual(postures.of(1), SIT)
        self.play(postures, 1, 23_000, .6, .62, lambda i: 1.98 - i * .04, 1.0, fast=4)   # and straight up again
        self.play(postures, 4, 24_000, .95, .79, 1.6, 1.3)
        self.assertEqual(postures.of(1), STAND)

    def test_a_clear_stand_up_shows_within_two_seconds(self):
        """In the eighth trial the highest points were at 1.3 m or more 1.5 to 2.5 s after the burst."""
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .04, 1.3, fast=4)
        self.play(postures, 1, 11_000, .95, .79, 1.5, 1.32)
        self.assertEqual(postures.of(1), STAND)

    def test_but_a_reach_not_so_high_waits_and_stays_sitting(self):
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .04, 1.2, fast=4)
        self.play(postures, 1, 11_000, .8, .75, 1.5, 1.2)
        self.assertEqual(postures.of(1), SIT)

    def test_a_clear_sit_down_shows_within_two_seconds(self):
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .04, 1.0, fast=4)
        self.play(postures, 8, 11_000, .95, .79, 1.5, 1.3)
        self.play(postures, 1, 19_000, .8, .7, lambda i: 1.5 + i * .05, 1.0, fast=4)
        self.play(postures, 1, 20_000, .55, .62, 1.98, .9)
        self.assertEqual(postures.of(1), SIT)

    def test_lowering_a_hand_standing_leaves_them_standing(self):
        """No burst, and the body's still points read low: 0.79 m standing 1.3 m away."""
        postures = self.seated()
        self.play(postures, 1, 10_000, .6, .62, lambda i: 1.9 - i * .04, 1.0, fast=4)
        self.play(postures, 12, 11_000, .95, .6, 1.5, 1.3, fast=1)
        self.assertEqual(postures.of(1), STAND)


class LowDown(unittest.TestCase):
    """11/3: sitting 1.9 m away on a chair read 0.57 m with the highest points at 0.81, and lying on the floor on 10/31
    read 0.41 and 0.43. With no seat area to say otherwise (11/4), both read as the floor; only a sudden fall alarms."""

    def read(self, height, top):
        postures = Postures()
        for i in range(60):
            motion = {"track": 1, "near": 6, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": height - RADAR_M, "top_m": top - RADAR_M}
            postures.frame([target(height, 0, 1.9)], RADAR_M, i * FRAME_MS, motion)
        return postures.of(1)

    def test_a_low_sitter_reads_as_the_floor(self):
        self.assertEqual(self.read(.57, .79), FLOOR)

    def test_lying_on_the_floor_is_the_floor(self):
        self.assertEqual(self.read(.41, .45), FLOOR)


class FacingTests(unittest.TestCase):
    """Sitting facing the radar 1.6 to 1.9 m away, points 0.4 to 0.7 m off the floor clustered 0.3 to 0.6 m nearer the
    radar than the body. Points further than the body are as likely its own reflection."""

    def knees_at(self, x_mm, y_mm, frames=20):
        facing = Facing()
        for i in range(frames):
            body = [[dx, 1700 + dy, round((h - RADAR_M) * 1000), 0, 40] for dx, dy, h in ((-60, 0, .95), (40, 30, 1.1), (0, -20, 1.25), (20, 10, 1.0))]
            knees = [[x_mm + 30 * (i % 3 - 1), y_mm, round((.5 - RADAR_M) * 1000), 0, 40], [x_mm, y_mm + 40, round((.55 - RADAR_M) * 1000), 0, 40]]
            facing.frame([target(1.0, 0, 1.7)], body + knees, i * FRAME_MS, RADAR_M, (0, 0))
        return facing.toward(1)

    def test_knees_nearer_the_radar_face_it(self):
        x, y = self.knees_at(0, 1300)
        self.assertAlmostEqual(x, 0, delta=.15)
        self.assertLess(y, -.95)

    def test_knees_off_to_one_side_face_that_way(self):
        x, y = self.knees_at(450, 1700)
        self.assertGreater(x, .9)

    def test_points_further_than_the_body_say_nothing(self):
        self.assertIsNone(self.knees_at(0, 2150))

    def test_too_few_say_nothing(self):
        self.assertIsNone(self.knees_at(0, 1300, frames=3))


class BodiesTests(unittest.TestCase):
    def test_the_median_of_the_still_points(self):
        bodies = Bodies()
        still = [[0, 1300, -600 + 10 * i, 0, 40] for i in range(30)]
        moving = [[0, 1300, 500, 300, 40]] * 30
        bodies.frame([target(1.0, 0, 1.3)], still + moving, 0)
        self.assertAlmostEqual(bodies.height(1, RADAR_M), RADAR_M - .45, places=2)

    def test_too_few_say_nothing(self):
        bodies = Bodies()
        bodies.frame([target(1.0, 0, 1.3)], [[0, 1300, -600, 0, 40]] * (BODY_LEAST - 1), 0)
        self.assertIsNone(bodies.height(1, RADAR_M))

    def test_points_by_someone_else_are_not_theirs(self):
        bodies = Bodies()
        bodies.frame([target(1.0, 0, 1.3)], [[2000, 1300, -600, 0, 40]] * 40, 0)
        self.assertIsNone(bodies.height(1, RADAR_M))


class MarginTests(unittest.TestCase):
    """A height near a boundary stays on the side it came from. Without this, someone sitting at a desk on the evening of
    10/31 read as sitting, standing and on the floor by turns, and was once reported as still on the floor."""

    def after(self, *steps):
        postures = Postures()
        for i, height in enumerate(steps):
            hold(postures, height, seconds=8, start_ms=i * 8000)
        return postures.of(1)

    def test_someone_seated_who_reads_a_little_high_stays_seated(self):
        self.assertEqual(self.after(1.03, 1.2), SIT)

    def test_someone_seated_who_stands_up_is_standing(self):
        self.assertEqual(self.after(1.03, 1.3), STAND)

    def test_someone_standing_who_reads_a_little_low_stays_standing(self):
        self.assertEqual(self.after(1.3, 1.14), STAND)

    def test_someone_standing_who_sits_down_is_sitting(self):
        self.assertEqual(self.after(1.3, 1.03), SIT)

    def test_someone_slumped_in_a_chair_is_not_on_the_floor(self):
        self.assertEqual(self.after(1.03, .66), SIT)

    def test_someone_who_goes_down_is_on_the_floor(self):
        self.assertEqual(self.after(1.03, .42), FLOOR)

    def test_someone_on_the_floor_who_reads_a_little_high_stays_there(self):
        self.assertEqual(self.after(.42, .7), FLOOR)

    def test_someone_who_gets_up_from_the_floor_onto_a_chair_is_sitting(self):
        self.assertEqual(self.after(.42, 1.03), SIT)

    def test_sitting_just_up_off_the_floor_is_only_passing(self):
        """Raised hands take the head as standing then (state._head_mm), not over the seated line."""
        postures = Postures()
        hold(postures, .42, seconds=8)
        hold(postures, 1.03, seconds=3, start_ms=8000)
        self.assertEqual(postures.of(1), SIT)
        self.assertTrue(postures.just_up(1))
        hold(postures, 1.03, seconds=8, start_ms=11_000)
        self.assertEqual(postures.of(1), SIT)
        self.assertFalse(postures.just_up(1))

    def test_someone_first_seen_slumped_is_sitting(self):
        self.assertEqual(self.after(.66), SIT)


class MovingFirst(unittest.TestCase):
    """Nobody goes from sitting to standing without moving."""

    def test_a_track_that_drifts_without_moving_stays_sitting(self):
        postures = Postures()
        hold(postures, 1.03, top=1.05)
        hold(postures, 1.3, seconds=10, start_ms=4000, top=1.3)
        self.assertEqual(postures.of(1), SIT)

    def test_getting_up_takes_fast_points_and_then_shows(self):
        postures = Postures()
        hold(postures, 1.03, top=1.05)
        hold(postures, 1.3, seconds=10, start_ms=4000, top=1.5, fast=2, head=1.75)
        self.assertEqual(postures.of(1), STAND)

    def test_sitting_down_takes_them_too(self):
        postures = Postures()
        hold(postures, 1.3, top=1.3)
        hold(postures, 1.03, seconds=10, start_ms=4000, top=1.05, fast=2)
        self.assertEqual(postures.of(1), SIT)

    def test_going_to_the_floor_does_not_wait_for_them(self):
        postures = Postures()
        hold(postures, 1.03, top=1.05)
        hold(postures, .42, seconds=8, start_ms=4000, top=.45)
        self.assertEqual(postures.of(1), FLOOR)

    def test_a_source_that_says_nothing_about_its_points_is_not_held_back(self):
        postures = Postures()
        hold(postures, 1.03)
        hold(postures, 1.3, seconds=8, start_ms=4000)
        self.assertEqual(postures.of(1), STAND)


class HighestPoint(unittest.TestCase):
    def test_a_slumped_sitter_is_not_on_the_floor(self):
        postures = Postures()
        hold(postures, .58, seconds=8, top=.95)
        self.assertNotEqual(postures.of(1), FLOOR)

    def test_someone_really_on_the_floor_is(self):
        postures = Postures()
        hold(postures, .42, seconds=8, top=.43)
        self.assertEqual(postures.of(1), FLOOR)

    def test_an_arm_raised_on_the_floor_does_not_get_them_up(self):
        postures = Postures()
        hold(postures, .42, seconds=8, top=.43)
        hold(postures, .42, seconds=8, start_ms=8000, top=1.2)
        self.assertEqual(postures.of(1), FLOOR)

    def test_standing_far_away_reads_as_standing_though_the_highest_point_is_lower(self):
        postures = Postures()
        hold(postures, 1.05, seconds=8, y=2.4, top=1.2, fast=2)
        self.assertEqual(postures.of(1), STAND)

    def test_sitting_close_by_reads_as_sitting(self):
        postures = Postures()
        hold(postures, 1.05, seconds=8, y=1.0, top=1.05, fast=2)
        self.assertEqual(postures.of(1), SIT)

    def test_a_reflection_is_not_the_highest_point(self):
        postures = Postures()
        hold(postures, 1.05, seconds=8, y=1.0, top=3.2, fast=2)
        self.assertEqual(postures.of(1), SIT)

    def test_a_track_too_low_to_be_in_bed_is_said_to_be(self):
        postures = Postures()
        hold(postures, .42)
        self.assertTrue(postures.below(1, .55))
        self.assertFalse(postures.below(2, .55))


class FarOff(unittest.TestCase):
    """11/2: someone at a desk 5.0 to 5.4 m away read 0.56 to 0.81 m, highest points 0.79 m, on the grid line there."""

    def test_someone_sitting_far_off_is_never_on_the_floor(self):
        postures = Postures()
        notes = hold(postures, .56, seconds=60, x=-.7, y=5.2, top=.79)
        self.assertIsNone(postures.of(1))
        self.assertEqual(notes, [])

    def test_the_floor_is_still_seen_within_reach(self):
        postures = Postures()
        hold(postures, .42, seconds=8, y=2.8, top=.43)
        self.assertEqual(postures.of(1), FLOOR)

    def test_with_heights_in_32_steps_the_reach_doubles(self):
        """The tall profile puts the lines range / 16 apart: 16 x (1.46 - 0.8 - 0.1) = 8.96 m, past the room."""
        postures = Postures()
        postures.grid = 16
        hold(postures, .56, seconds=8, x=-.7, y=5.2, top=.79)
        self.assertIsNotNone(postures.of(1))

    def test_someone_walking_out_of_a_door_closer_in_keeps_standing(self):
        """19:23 that evening, 3.9 m away: without a posture the walk out became an abrupt stop."""
        postures = Postures()
        hold(postures, 1.2, seconds=8, x=-2.3, y=3.1, top=1.46, fast=2)
        self.assertEqual(postures.of(1), STAND)

    def test_walking_out_of_reach_loses_the_posture_and_back_in_finds_it(self):
        """At 1.46 m up the reach is 8 x (1.46 - 0.8 - 0.1) = 4.48 m, and the posture comes back within 4.28 m."""
        postures = Postures()
        hold(postures, 1.05, seconds=8, y=4.0, top=1.2, fast=2)
        self.assertEqual(postures.of(1), STAND)
        hold(postures, 1.05, seconds=1, start_ms=8000, y=4.4, top=1.2, fast=2)
        self.assertEqual(postures.of(1), STAND)
        hold(postures, 1.05, seconds=1, start_ms=9000, y=4.6, top=1.2, fast=2)
        self.assertIsNone(postures.of(1))
        hold(postures, 1.05, seconds=1, start_ms=10000, y=4.4, top=1.2, fast=2)
        self.assertIsNone(postures.of(1))
        hold(postures, 1.05, seconds=4, start_ms=11000, y=4.2, top=1.2, fast=2)
        self.assertEqual(postures.of(1), STAND)


class BedHeight(unittest.TestCase):
    """Height alone cannot tell lying on a bed from sitting, and areas play no part (11/4)."""

    def still(self, height_m, postures=None, start_ms=0):
        postures = postures or Postures()
        for i in range(40):
            postures.frame([target(height_m)], RADAR_M, start_ms + i * FRAME_MS, None)
        return postures

    def test_a_bed_reading_is_sitting(self):
        self.assertEqual(self.still(.74).of(1), SIT)

    def test_sitting_on_the_edge_of_the_bed_is_sitting(self):
        self.assertEqual(self.still(1.0).of(1), SIT)

    def test_too_low_for_a_bed_is_the_floor(self):
        self.assertEqual(self.still(.42).of(1), FLOOR)

    def test_sitting_up_is_seen(self):
        postures = self.still(.74)
        self.assertEqual(self.still(1.05, postures, 4000).of(1), SIT)


class GoingDown(unittest.TestCase):
    """The mean height of the points near a track, which sees a drop the track itself does not."""

    def run_through(self, postures, levels, start_ms=0, near=5, track=1):
        for i, level in enumerate(levels):
            motion = {"track": track, "near": near, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": level - RADAR_M, "top_m": level + .1 - RADAR_M}
            postures.frame([target(1.0, 0, 1, track)], RADAR_M, start_ms + i * FRAME_MS, motion)
        return start_ms + len(levels) * FRAME_MS

    def test_a_fast_drop_to_the_floor_is_seen(self):
        postures = Postures()
        self.run_through(postures, [1.1] * 20 + [.3] * 20)
        self.assertTrue(postures.dropped(1))

    def quiet(self, postures, height_m, start_ms, frames, y=2.1, x=0):
        for i in range(frames):
            postures.frame([target(height_m, x, y)], RADAR_M, start_ms + i * FRAME_MS,
                           {"track": 1, "near": 0, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": 0, "top_m": 0})

    def test_an_upright_track_with_no_points_on_it_does_not_go_to_the_floor(self):
        """11/5: a track left 2.1 m off as its person walked on stayed 0.22 m up with 3 or 4 frames of points in 5 s,
        and read on the floor for 24 s."""
        postures = Postures()
        hold(postures, 1.3, seconds=8, y=2.1, top=1.6)
        self.assertEqual(postures.of(1), STAND)
        self.quiet(postures, .3, 8000, 300)
        self.assertNotEqual(postures.of(1), FLOOR)

    def test_a_track_whose_points_stopped_a_moment_ago_does_not_go_to_the_floor(self):
        """11/5 21:46: someone walked out of the room, their track stopped dead 1.7 m off with no points on it, and 3.6 s
        after the last of them the highest points left from walking off read under FLOOR_TOP_M. It went on the floor."""
        postures = Postures()
        hold(postures, 1.3, seconds=8, y=1.7, top=1.6)
        self.assertEqual(postures.of(1), STAND)
        for i in range(10):   # walking off: a second of low points, and no drop
            postures.frame([target(.3, 0, 1.7)], RADAR_M, 8000 + i * FRAME_MS, {"track": 1, "near": 3, "toward": 0, "away": 0,
                           "mean_m_s": 0, "height_m": .9 - RADAR_M, "top_m": .7 - RADAR_M})
        self.quiet(postures, .3, 9000, 100, y=1.7)
        self.assertFalse(postures.dropped(1))
        self.assertNotEqual(postures.of(1), FLOOR)

    def test_going_down_slowly_with_points_on_the_track_is_on_the_floor(self):
        """No drop, but the points are there as they get down: lowering themselves, or a slow fall."""
        postures = Postures()
        hold(postures, 1.3, seconds=8, y=1.7, top=1.6)
        for i in range(100):
            postures.frame([target(.3, 0, 1.7)], RADAR_M, 8000 + i * FRAME_MS, {"track": 1, "near": 5, "toward": 0, "away": 0,
                           "mean_m_s": 0, "height_m": .9 - RADAR_M, "top_m": .7 - RADAR_M})
        self.assertFalse(postures.dropped(1))
        self.assertEqual(postures.of(1), FLOOR)

    def test_walking_out_low_far_off_is_not_the_floor(self):
        """11/10: walking out 3.8 to 3.9 m away the track read 0.48 m and the highest points 0.51 to 0.78 m. It read on
        the floor for the last second or so of points, then stayed there with nobody in it, and staff were told."""
        postures = Postures()
        place = dict(x=-1.2, y=3.85)
        hold(postures, 1.0, seconds=8, top=.7, **place)
        self.assertIn(postures.of(1), (SIT, STAND))
        hold(postures, .45, seconds=1.8, start_ms=8000, top=.7, **place)   # the last of the walk, low
        self.quiet(postures, .45, 9800, 300, **place)                      # gone, and the track left behind
        self.assertFalse(postures.dropped(1))
        self.assertNotEqual(postures.of(1), FLOOR)

    def test_going_down_slowly_is_the_floor_once_it_has_read_so_two_seconds(self):
        postures = Postures()
        hold(postures, 1.3, seconds=8, y=1.7, top=1.6)
        hold(postures, .3, seconds=3.5, start_ms=8000, y=1.7, top=.7)   # the highest points read under 0.8 m from 2.6 s
        self.assertEqual(postures.of(1), STAND)
        hold(postures, .3, seconds=2, start_ms=11_500, y=1.7, top=.7)
        self.assertEqual(postures.of(1), FLOOR)

    @staticmethod
    def first_floor_after_a_drop(postures):
        hold(postures, 1.3, seconds=8, y=2.1, top=1.6)
        frames = [(level, level + .1) for level in [1.1] * 10 + [.3] * 10] + [(.3, .4)] * 40
        for i, (level, top) in enumerate(frames):
            postures.frame([target(.3, 0, 2.1)], RADAR_M, 8000 + i * FRAME_MS, {"track": 1, "near": 5, "toward": 0, "away": 0,
                           "mean_m_s": 0, "height_m": level - RADAR_M, "top_m": top - RADAR_M})
            if postures.of(1) == FLOOR:
                return 8000 + i * FRAME_MS

    def test_with_a_drop_seen_it_does_not_wait(self):
        postures = Postures()
        at = self.first_floor_after_a_drop(postures)
        self.assertTrue(postures.dropped(1))
        unheld = Postures()
        unheld._on_the_floor = unheld._floor_reading   # the floor rule alone
        self.assertEqual(at, self.first_floor_after_a_drop(unheld))
        self.assertIsNotNone(at)

    def test_with_a_drop_seen_it_goes_to_the_floor_all_the_same(self):
        """Lying still on the 6.5 cm profile there are next to no points, but going down there were."""
        postures = Postures()
        hold(postures, 1.3, seconds=8, y=2.1, top=1.6)
        for i, level in enumerate([1.1] * 10 + [.3] * 10):
            postures.frame([target(.3, 0, 2.1)], RADAR_M, 8000 + i * FRAME_MS, {"track": 1, "near": 5, "toward": 0, "away": 0,
                           "mean_m_s": 0, "height_m": level - RADAR_M, "top_m": level + .1 - RADAR_M})
        self.quiet(postures, .3, 10_000, 300)
        self.assertEqual(postures.of(1), FLOOR)

    def test_a_drop_of_a_point_or_two_is_not(self):
        """11/5: the track left at a doorway, 0 to 2 points a frame, read a drop; falls had 7 to 14 a frame going down."""
        postures = Postures()
        self.run_through(postures, [1.1] * 20 + [.3] * 20, near=1)
        self.assertFalse(postures.dropped(1))

    @staticmethod
    def far_seat(body):
        """Sitting still on a chair 3.1 m off on the 16-bin grid, 11/5 at noon: the track 0.58 m up and the highest points on
        the lines at 0.67 and 0.87 m, which is what sitting on the floor reads there."""
        postures = Postures()
        postures.grid = 16
        points = lambda top: {"track": 1, "near": 5, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": .6 - RADAR_M, "top_m": top - RADAR_M}
        for i in range(80):
            postures.frame([target(1.0, 0, 3.1)], RADAR_M, i * FRAME_MS, points(.9), body=lambda track: .6)
        for i in range(80, 300):
            postures.frame([target(.58, 0, 3.1)], RADAR_M, i * FRAME_MS, points(.67 if i % 3 else .87), body=lambda track: body)
        return postures

    def test_far_off_with_the_body_still_up_at_a_seat_is_not_the_floor(self):
        """The body's still points read 0.41 to 0.64 m on that chair, against 0.25 to 0.36 m sitting on the floor 3 m off
        on 11/4 and under 0.27 m lying there."""
        self.assertEqual(self.far_seat(.5).of(1), SIT)

    def test_far_off_with_the_body_down_too_it_is(self):
        self.assertEqual(self.far_seat(.25).of(1), FLOOR)

    def test_it_is_forgotten_after_a_minute(self):
        postures = Postures()
        end = self.run_through(postures, [1.1] * 20 + [.3] * 20)
        self.run_through(postures, [.3] * 10, start_ms=end + 61_000)
        self.assertFalse(postures.dropped(1))

    def test_a_single_stray_frame_is_not(self):
        postures = Postures()
        self.run_through(postures, [1.1] * 10 + [.3] + [1.1] * 10)
        self.assertFalse(postures.dropped(1))

    def test_lowering_slowly_is_not(self):
        postures = Postures()
        self.run_through(postures, [1.1 - i * .01 for i in range(80)])
        self.assertFalse(postures.dropped(1))

    def test_sitting_down_is_not(self):
        postures = Postures()
        self.run_through(postures, [1.3] * 20 + [.8] * 20)
        self.assertFalse(postures.dropped(1))

    def test_starting_low_is_not(self):
        postures = Postures()
        self.run_through(postures, [.3] * 30)
        self.assertFalse(postures.dropped(1))

    def test_the_track_that_replaces_it_keeps_it(self):
        postures = Postures()
        end = self.run_through(postures, [1.1] * 20 + [.3] * 20)
        self.run_through(postures, [.3] * 5, start_ms=end + 500, track=2)
        self.assertTrue(postures.dropped(2))


class FallWithin(unittest.TestCase):
    """care.fall_within_s: read standing, then on the floor this soon, is a fall (the speeds of falls and of everyday
    moves overlap, so how soon someone gets down tells instead)"""

    @staticmethod
    def down(postures, start_ms, frames=100):
        for i in range(frames):   # on the way down and lying, points on the track all along, no sudden drop
            postures.frame([target(.3, 0, 1.7)], RADAR_M, start_ms + i * FRAME_MS, {"track": 1, "near": 5, "toward": 0,
                           "away": 0, "mean_m_s": 0, "height_m": .9 - RADAR_M, "top_m": .7 - RADAR_M})

    def test_off_a_slow_reading_on_the_floor_is_no_fall(self):
        postures = Postures()
        hold(postures, 1.3, seconds=8, y=1.7, top=1.6)
        self.down(postures, 8000)
        self.assertEqual(postures.of(1), FLOOR)
        self.assertFalse(postures.dropped(1))

    def test_on_the_floor_soon_after_standing_is_a_fall(self):
        postures = Postures()
        postures.fall_within_ms = 6000   # straight down, the floor reads 4.6 s after the last upright frame
        hold(postures, 1.3, seconds=8, y=1.7, top=1.6)
        self.assertEqual(postures.of(1), STAND)
        self.down(postures, 8000)
        self.assertEqual(postures.of(1), FLOOR)
        self.assertTrue(postures.dropped(1))

    def test_on_the_floor_later_than_that_is_no_fall(self):
        postures = Postures()
        postures.fall_within_ms = 4000   # straight down, the floor reads 4.6 s after the last upright frame
        hold(postures, 1.3, seconds=8, y=1.7, top=1.6)
        self.down(postures, 8000)
        self.assertEqual(postures.of(1), FLOOR)
        self.assertFalse(postures.dropped(1))


class HeardDown(unittest.TestCase):
    """tracking.heard_down: someone heard going down needs no points now to be on the floor (11/11 class: lying 1.7 m
    from someone standing gave none from 8 s on)."""

    @staticmethod
    def told(near, level_m=0.0, top_m=0.0):
        return {"track": 1, "near": near, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": level_m - RADAR_M if near else 0,
                "top_m": top_m - RADAR_M if near else 0}

    def go_down(self, postures, body=lambda track: None):
        """standing with points, lowering themselves with points (theirs low too) over 5 s, too slow for a drop, half a
        second of points down there, then none"""
        hold(postures, 1.3, seconds=8, y=1.7, top=1.6)
        t = 8000
        for i in range(50):
            level = 1.3 - i / 49 * .68
            postures.frame([target(level, 0, 1.7)], RADAR_M, t, self.told(6, level - .1, level + .1))
            t += FRAME_MS
        for i in range(5):
            postures.frame([target(.3, 0, 1.7)], RADAR_M, t, self.told(4, .25, .4))
            t += FRAME_MS
        for i in range(300):
            postures.frame([target(.3, 0, 1.7)], RADAR_M, t, self.told(0), body=body)
            t += FRAME_MS

    def postures(self, on):
        postures = Postures()
        postures.heard_down = on
        return postures

    def test_off_their_points_stopping_on_the_way_down_keeps_them_off_the_floor_as_before(self):
        postures = self.postures(False)
        self.go_down(postures)
        self.assertFalse(postures.dropped(1))
        self.assertNotEqual(postures.of(1), FLOOR)

    def test_on_someone_heard_going_down_is_on_the_floor_with_no_points(self):
        postures = self.postures(True)
        self.go_down(postures)
        self.assertFalse(postures.dropped(1))
        self.assertEqual(postures.of(1), FLOOR)

    def test_on_a_track_left_behind_that_sinks_with_no_points_is_not_on_the_floor(self):
        postures = self.postures(True)
        hold(postures, 1.3, seconds=8, y=2.1, top=1.6)
        for i in range(300):
            postures.frame([target(.3, 0, 2.1)], RADAR_M, 8000 + i * FRAME_MS, self.told(0))
        self.assertNotEqual(postures.of(1), FLOOR)

    def test_on_walking_off_low_at_walking_height_is_not_on_the_floor(self):
        """11/5 21:46, as in GoingDown: a second of points at walking height while the track reads low"""
        postures = self.postures(True)
        hold(postures, 1.3, seconds=8, y=1.7, top=1.6)
        for i in range(10):
            postures.frame([target(.3, 0, 1.7)], RADAR_M, 8000 + i * FRAME_MS, self.told(3, .9, .7))
        for i in range(100):
            postures.frame([target(.3, 0, 1.7)], RADAR_M, 9000 + i * FRAME_MS, self.told(0))
        self.assertNotEqual(postures.of(1), FLOOR)

    def test_on_walking_out_with_low_points_at_the_end_is_not_on_the_floor(self):
        """11/18 16:29: 3 m walked out to the edge of the view, the points low for the last half second, then none"""
        postures = self.postures(True)
        t = 0
        for i in range(80):
            postures.frame([target(1.0 if i % 4 else .9, -.05 * i, 1.7 + .01 * i)], RADAR_M, t, self.told(6, .9, 1.2), walked=lambda track: 0)
            t += FRAME_MS
        for i in range(5):
            postures.frame([target(.5, -4.0, 2.5)], RADAR_M, t, self.told(4, .4, .55))
            t += FRAME_MS
        for i in range(300):
            postures.frame([target(.5, -4.0, 2.5)], RADAR_M, t, self.told(0))
            t += FRAME_MS
        self.assertNotEqual(postures.of(1), FLOOR)

    def test_on_a_track_left_behind_by_someone_walking_out_a_metre_is_not_on_the_floor(self):
        """11/5 21:46: the track followed them 1.1 m and sank, the points low only at the end, then none"""
        postures = self.postures(True)
        hold(postures, 1.3, seconds=8, y=1.75, top=1.6)
        t = 8000
        for i in range(40):
            level = 1.0 - i * .0135
            postures.frame([target(level, .028 * i, 1.75)], RADAR_M, t, self.told(9, .42 if i == 39 else .7, .9))
            t += FRAME_MS
        for i in range(300):
            postures.frame([target(.46, 1.1, 1.75)], RADAR_M, t, self.told(0))
            t += FRAME_MS
        self.assertNotEqual(postures.of(1), FLOOR)

    def test_on_a_low_track_beside_a_sitting_one_is_one_person_and_not_on_the_floor(self):
        """11/11 17:07: someone sitting down had two tracks 0.17 m apart, the upper one sitting and the low one heard
        going down with them"""
        postures = self.postures(True)
        t = 0
        for i in range(80):   # both upright with points
            postures.frame([target(1.3, 0, 1.7), target(1.3, .17, 1.7, track=2)], RADAR_M, t,
                           [self.told(6, 1.2, 1.6), {**self.told(6, 1.2, 1.6), "track": 2}])
            t += FRAME_MS
        for i in range(50):   # sitting down: the upper track to a seat, the low one with them to the floor
            level = 1.3 - i / 49 * .68
            postures.frame([target(level, 0, 1.7), target(max(.9, level + .1), .17, 1.7, track=2)], RADAR_M, t,
                           [self.told(6, level - .1, level + .1), {**self.told(6, .9, 1.0), "track": 2}])
            t += FRAME_MS
        for i in range(5):
            postures.frame([target(.3, 0, 1.7), target(.9, .17, 1.7, track=2)], RADAR_M, t,
                           [self.told(4, .25, .4), {**self.told(6, .9, 1.0), "track": 2}])
            t += FRAME_MS
        for i in range(300):
            postures.frame([target(.3, 0, 1.7), target(.9, .17, 1.7, track=2)], RADAR_M, t,
                           [self.told(0), {**self.told(6, .9, 1.0), "track": 2}])
            t += FRAME_MS
        self.assertIn(postures.of(2), (SIT, STAND))
        self.assertNotEqual(postures.of(1), FLOOR)

    def test_on_the_body_still_up_still_says_no(self):
        """on the 16-bin grid, where the body's still points tell (Bodies): 0.41 to 0.64 m on a chair"""
        postures = self.postures(True)
        postures.grid = 16
        self.go_down(postures, body=lambda track: .6)
        self.assertNotEqual(postures.of(1), FLOOR)


class Heard(unittest.TestCase):
    def test_a_source_that_says_nothing_of_its_points_is_believed(self):
        postures = Postures()
        hold(postures, 1.05, seconds=40)
        self.assertTrue(postures.heard(1))

    def test_a_height_with_points_near_it_is_believed(self):
        postures = Postures()
        hold(postures, 1.05, seconds=40, top=1.1)
        self.assertTrue(postures.heard(1))

    def test_a_height_with_no_points_near_it_goes_stale(self):
        postures = Postures()
        hold(postures, 1.05, seconds=2, top=1.1)
        for i in range(320):
            postures.frame([target(1.05, 0, 1)], RADAR_M, 2000 + i * FRAME_MS,
                           {"track": 1, "near": 0, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": 0, "top_m": 0})
        self.assertFalse(postures.heard(1))

    def test_a_summary_about_someone_else_says_nothing_of_this_track(self):
        postures = Postures()
        hold(postures, 1.05, seconds=2, top=1.1)
        for i in range(320):
            postures.frame([target(1.05, 0, 1)], RADAR_M, 2000 + i * FRAME_MS,
                           {"track": 2, "near": 3, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": 0, "top_m": 0})
        self.assertTrue(postures.heard(1))

    def test_a_track_nobody_knows_is_not_held_against_anyone(self):
        self.assertTrue(Postures().heard(7))


class ComingBack(unittest.TestCase):
    """Trackers end a still person's track and begin another on the spot, sometimes with the same number."""

    def test_a_first_reading_is_not_a_posture(self):
        postures = Postures()
        postures.frame([target(.42)], RADAR_M, 0)
        self.assertIsNone(postures.of(1))

    def test_a_track_back_after_a_gap_keeps_its_posture(self):
        postures = Postures()
        hold(postures, .42)
        postures.frame([], RADAR_M, 5000)
        self.assertEqual(postures.frame([target(.75)], RADAR_M, 6000), [])
        self.assertEqual(postures.of(1), FLOOR)

    def test_a_new_track_on_the_spot_carries_on_from_the_old_one(self):
        postures = Postures()
        hold(postures, .42)
        postures.frame([], RADAR_M, 5000)
        postures.frame([target(.70, track=2)], RADAR_M, 6000)
        self.assertEqual(postures.of(2), FLOOR)

    def test_the_margin_carries_over_too(self):
        postures = Postures()
        hold(postures, .42)
        postures.frame([], RADAR_M, 5000)
        hold(postures, .70, start_ms=6000)
        self.assertEqual(postures.of(1), FLOOR)

    def test_a_new_track_across_the_room_is_someone_else(self):
        postures = Postures()
        hold(postures, .42)
        postures.frame([], RADAR_M, 5000)
        postures.frame([target(.42, x=3, track=2)], RADAR_M, 6000)
        self.assertIsNone(postures.of(2))

    def test_a_person_is_forgotten_after_a_while(self):
        postures = Postures()
        hold(postures, .42)
        postures.frame([], RADAR_M, 40_000)
        self.assertIsNone(postures.of(1))


class PostureTests(unittest.TestCase):
    def test_each_height_reads_as_its_posture(self):
        for height, posture in ((1.03, SIT), (1.3, STAND), (1.18, STAND), (.42, FLOOR)):
            postures = Postures()
            hold(postures, height)
            self.assertEqual(postures.of(1), posture, height)

    def test_software_without_elevation_gives_no_posture_at_all(self):
        postures = Postures()
        for i in range(50):
            postures.frame([{"id": 1, "x_mm": 0, "y_mm": 1000, "z_mm": 0}], RADAR_M, i * FRAME_MS)
        self.assertIsNone(postures.of(1))

    def test_a_track_from_a_source_with_no_height_gives_no_posture(self):
        postures = Postures()
        postures.frame([{"id": 1, "x_mm": 0, "y_mm": 1000}], RADAR_M, 0)
        self.assertIsNone(postures.of(1))

    def test_a_track_nobody_has_measured_is_unknown(self):
        self.assertIsNone(Postures().of(7))

    def test_the_height_is_from_the_floor_not_from_the_radar(self):
        for radar_m, posture in ((1.2, SIT), (1.46, STAND)):
            postures = Postures()
            for i in range(30):
                postures.frame([{"id": 1, "x_mm": 0, "y_mm": 1000, "z_mm": -300}], radar_m, i * FRAME_MS)
            self.assertEqual(postures.of(1), posture)

    def test_one_jump_of_a_whole_elevation_step_changes_nothing(self):
        postures = Postures()
        hold(postures, 1.03)
        postures.frame([target(1.46)], RADAR_M, 4000)
        self.assertEqual(postures.of(1), SIT)

    def test_a_change_is_noted_once(self):
        postures = Postures()
        hold(postures, 1.03)
        notes = hold(postures, 1.3, start_ms=4000)
        self.assertEqual(notes, [("posture.changed", {"track": 1, "posture": STAND, "was": SIT})])

    def test_the_first_posture_of_a_track_is_not_a_change(self):
        self.assertEqual(hold(Postures(), 1.3), [])

    def test_height_lags_after_a_walk_so_the_walker_counts_as_standing(self):
        postures = Postures()
        hold(postures, 1.3)
        for i in range(30):
            postures.frame([target(1.0, 0, 1 + i * .05)], RADAR_M, 4000 + i * FRAME_MS)
        hold(postures, .95, seconds=10, start_ms=7000, y=2.5)
        self.assertEqual(postures.of(1), STAND)

    def test_sitting_is_believed_once_the_walk_is_over(self):
        postures = Postures()
        for i in range(30):
            postures.frame([target(1.0, 0, 1 + i * .05)], RADAR_M, i * FRAME_MS)
        hold(postures, 1.0, seconds=(AFTER_WALK_MS + WINDOW_MS) / 1000 + 1, start_ms=3000, y=2.5)
        self.assertEqual(postures.of(1), SIT)

    def test_a_walker_who_drops_to_the_floor_is_on_the_floor_at_once(self):
        postures = Postures()
        for i in range(30):
            postures.frame([target(1.2, 0, 1 + i * .05)], RADAR_M, i * FRAME_MS)
        hold(postures, .42, start_ms=3000, y=2.5)
        self.assertEqual(postures.of(1), FLOOR)


    def test_two_people_are_kept_apart(self):
        postures = Postures()
        for i in range(30):
            postures.frame([target(1.03, track=1), target(1.3, 1, 2, track=2)], RADAR_M, i * FRAME_MS)
        self.assertEqual((postures.of(1), postures.of(2)), (SIT, STAND))

class AfterAWalkSitting(unittest.TestCase):
    """11/9: sitting down on a wheeled chair rolled it to and fro, which kept the walk fresh and the person standing 4.7 s."""

    def entry(self, over, top=1.0, arm_ms=None):
        from s2i_hub.postures import Track as Entry
        entry = Entry.__new__(Entry)
        entry.posture, entry.arm_ms = STAND, arm_ms
        entry.overs = deque((i * 100, over) for i in range(10))
        entry.tops = deque((i * 100, top) for i in range(10))
        return entry

    def test_the_body_well_under_the_line_is_sitting(self):
        self.assertTrue(Postures()._sat_after_walk(self.entry(-.35), 950))

    def test_not_while_only_a_little_under_it(self):
        self.assertFalse(Postures()._sat_after_walk(self.entry(-.2), 950))

    def test_nor_with_the_highest_points_up_at_a_standing_head(self):
        self.assertFalse(Postures()._sat_after_walk(self.entry(-.35, top=1.4), 950))

    def test_nor_with_an_arm_up(self):
        self.assertFalse(Postures()._sat_after_walk(self.entry(-.35, arm_ms=900), 950))


class RoseCloseBy(unittest.TestCase):
    """11/9: standing up 0.9 m from the radar, the head was over what it sees and they read sitting 8 s; the mean height of
    the points rose 0.37 m a second after they were up."""

    def rose(self, now_m, top_m=1.4):
        from s2i_hub.postures import Track as Entry
        entry = Entry.__new__(Entry)
        entry.rises = deque([(t, -.6) for t in range(0, 10_000, 100)] + [(t, now_m) for t in range(10_500, 12_000, 100)])
        entry.tops = deque((t, top_m) for t in range(10_500, 12_000, 100))
        return Postures()._rose(entry, 12_000)

    def test_up_by_ROSE_M_is_standing_up(self):
        self.assertTrue(self.rose(-.6 + .4))

    def test_less_is_not(self):
        self.assertFalse(self.rose(-.6 + .3))

    def test_nor_sitting_up_from_leaning_back(self):
        """11/6: the mean rose 0.35 m, the highest points 1.08 to 1.19 m off the floor."""
        self.assertFalse(self.rose(-.6 + .4, top_m=1.15))


class RollingTheChair(unittest.TestCase):
    """11/9: rolling a wheeled chair 0.85 m in 3 s, 0.7 m from the radar, was read as a walk and standing for 2.5 s."""

    def test_a_sitter_rolling_close_by_is_not_walking(self):
        postures = Postures()
        hold(postures, .85, seconds=8, y=.7, top=1.1, fast=1)
        self.assertEqual(postures.of(1), SIT)
        for i in range(30):   # 0.9 m back in 3 s
            motion = {"track": 1, "near": 5, "toward": 0, "away": 2, "mean_m_s": .3, "height_m": 0, "top_m": 1.1 - RADAR_M}
            postures.frame([target(.85, 0, .7 + i * .03)], RADAR_M, 8000 + i * FRAME_MS, motion)
        hold(postures, .85, seconds=1, start_ms=11_000, y=1.6, top=1.1, fast=1)
        self.assertEqual(postures.of(1), SIT)


class LineSatAfterAWalk(unittest.TestCase):
    """11/9: walking in, someone stood 1.07 m off with their highest points 1 mm under the close-by line and read sitting
    28 s, the body 0.11 to 0.22 m over its line. Sat down by the line alone just after a walk, the body stands them up."""

    def by_body(self, over, marked=True):
        from s2i_hub.postures import Track as Entry

        class Fixed(Postures):
            def _body_over(self, entry, away):
                return over

        entry = Entry.__new__(Entry)
        entry.posture, entry.walked_ms, entry.last = SIT, None, (20_000, .56, .95)
        entry.swapped_ms = 14_000
        entry.line_sat_ms = 14_000 if marked else None
        return Fixed()._by_body(entry, 1.07)

    def test_the_body_over_its_line_stands_them_up(self):
        self.assertEqual(self.by_body(.12), STAND)

    def test_not_while_it_is_not_over_it(self):
        self.assertEqual(self.by_body(.02), SIT)


class HandedOnInTheSameMillisecond(unittest.TestCase):
    """11/9: two frames arrived in the same millisecond as a seated person's track was handed on, and the new track began
    with nothing known."""

    def test_the_new_track_carries_on_from_the_old(self):
        postures = Postures()
        hold(postures, .85, seconds=8, y=.9, top=1.1, fast=1)
        self.assertEqual(postures.of(1), SIT)
        postures.frame([target(.85, 0, .9, track=2)], RADAR_M, 7900, {"track": 2, "near": 5, "toward": 0, "away": 0,
                                                                     "mean_m_s": 0, "height_m": 0, "top_m": 1.1 - RADAR_M})
        self.assertEqual(postures.of(2), SIT)



if __name__ == "__main__":
    unittest.main()
