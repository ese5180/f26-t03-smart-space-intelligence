"""The patterns below are the shapes seen in the 10/26 labelled recordings: + away from the radar, - toward it."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.gestures import COOLDOWN_MS, NEAR_BURST, ONE_WAY, OVERHEAD, RAISED_POINTS, SETTLE_MS, WaveDetector

FRAME_MS = 100
SPEEDS = {"+": 1.5, "-": -1.5, ".": 0, "f": .8, "g": -.8, "s": .35, "t": -.35}


def motion(symbol, track=1):
    speed = SPEEDS[symbol]
    return {"track": track, "near": 6, "toward": int(speed < 0) * 2, "away": int(speed > 0) * 2, "mean_m_s": speed,
            "height_m": 0, "top_m": 0}


def run(detector, pattern, start_ms=0, speed=0):
    return [start_ms + i * FRAME_MS for i, symbol in enumerate(pattern) if detector.frame(motion(symbol), speed, start_ms + i * FRAME_MS)]


def waving(frames):
    """Heights from the radar of a hand going to and fro beside the head."""
    return [.6 if i % 2 else .45 for i in range(frames)]


def overhead(detector, tops, start_ms=0, track_z_m=-.28, speed=0, near=3, fast_every=0):
    """tops are heights from the radar, one for each frame, or None for a frame with no point near the track. Every
    fast_every frames a hand that is up is seen going fast as well, away and toward in turn, too slowly to count as a turn."""
    frames = []
    for i, top in enumerate(tops):
        sign = (-1) ** (i // fast_every) if fast_every and i % fast_every == 0 and top else 0
        frames.append({"track": 1, "near": 0 if top is None else near, "toward": int(sign < 0), "away": int(sign > 0), "mean_m_s": .4 * sign,
                       "height_m": 0, "top_m": top or 0})
    return [start_ms + i * FRAME_MS for i, frame in enumerate(frames) if detector.frame(frame, speed, start_ms + i * FRAME_MS, track_z_m)]


MOVING = 3   # a waving hand close up: fast points in one frame in three


def stroke(detector, tops, start_ms, step=FRAME_MS):
    """Turns of the hand, with the highest point near the track at these heights from the radar."""
    speeds = [1.0, 1.0, -1.0, -1.0] * 6
    fired = []
    for i, (top, speed) in enumerate(zip(tops, speeds)):
        frame = {"track": 1, "near": 4, "toward": int(speed < 0) * 2, "away": int(speed > 0) * 2, "mean_m_s": speed, "height_m": -.3, "top_m": top}
        if detector.frame(frame, 0, start_ms + i * step, -.3, (0, 1)):
            fired.append(start_ms + i * step)
    return fired


class SizeTests(unittest.TestCase):
    """At a desk on 11/1 a sitter's track read 0.7 m off the floor, 0.76 under the radar, and a head at 1.15 m looked raised."""

    def test_a_sitters_head_is_not_a_raised_hand(self):
        self.assertEqual(overhead(WaveDetector(), [-.31] * 40, track_z_m=-.76), [])

    def test_a_moving_hand_up_close_by_is_a_wave(self):
        self.assertTrue(overhead(WaveDetector(), waving(15), fast_every=MOVING))

    def test_nor_raised_slowly_on_the_max_profile(self):
        """11/3 15:37:16, 1.9 m off: a hand raised slowly moved fast for 1.04 s, toward the radar and then away, and was
        heard as a wave. On the finer grid of that profile a wave's fast frames go on longer before it is heard."""
        def raised(grid):
            detector, fired = WaveDetector(), []
            detector.rate, detector.grid = 1.25, grid
            for i, top in enumerate(waving(60)):
                sign = -1 if i < 7 else 1 if i < 14 else 0
                frame = {"track": 1, "near": 4, "toward": 2 * (sign < 0), "away": 2 * (sign > 0), "mean_m_s": .6 * sign, "height_m": 0, "top_m": top}
                if detector.frame(frame, 0, i * 80, -.28, (0, 1.9)):
                    fired.append(i)
            return fired
        self.assertEqual(raised(16), [])

    def test_a_finer_grid_keeps_the_close_up_rules_further_out(self):
        """At 2.04 m on 11/3 a hand raised and held was heard as a wave by the rule for raised points far off, which is
        for a grid too coarse there to tell a hand's height; with heights in 32 steps it is fine out to twice as far."""
        detector = WaveDetector()
        self.assertEqual(detector.far_m, 2.0)
        detector.grid = 16
        self.assertEqual(detector.far_m, 4.0)

    def test_a_hand_raised_and_then_held_up_is_not_a_wave(self):
        """11/3, 1.9 m off at 12.5 frames a second: raising a hand moved it fast for under a second, toward the radar and
        then away as it passed the radar's height, and then it was held with points up in frame after frame. All four
        hands held up in the wave trial were heard as waves."""
        detector, fired = WaveDetector(), []
        detector.rate = 1.25
        for i, top in enumerate(waving(60)):
            sign = -1 if i < 4 else 1 if i < 8 else 0
            frame = {"track": 1, "near": 4, "toward": 2 * (sign < 0), "away": 2 * (sign > 0), "mean_m_s": .6 * sign, "height_m": 0, "top_m": top}
            if detector.frame(frame, 0, i * 80, -.28, (0, 1.9)):
                fired.append(i)
        self.assertEqual(fired, [])

    def test_a_hand_up_for_a_moment_is_not(self):
        self.assertEqual(overhead(WaveDetector(), waving(5) + [None] * 40, fast_every=MOVING), [])

    def test_a_hand_held_up_is_not_a_wave(self):
        """11/3: a hand held out 1.1 to 1.3 m away was heard waving six times in 40 s, with fast points in one frame at most
        of the two seconds before each."""
        self.assertEqual(overhead(WaveDetector(), waving(400)), [])
        self.assertEqual(overhead(WaveDetector(), waving(400), fast_every=NEAR_BURST[1] // FRAME_MS + 1), [])

    def test_nor_is_moving_off_after_holding_one_up(self):
        """11/3: two fast frames from walking up to the radar, just after holding a hand up, were heard as a wave."""
        detector = WaveDetector()
        self.assertEqual(overhead(detector, waving(15)), [])
        steps = [{"track": 1, "near": 3, "toward": int(i % 2 == 0), "away": int(i % 2), "mean_m_s": .4 * (-1) ** (i + 1), "height_m": 0, "top_m": 0}
                 for i in range(2)]
        self.assertFalse(any(detector.frame(step, .4, 1500 + i * FRAME_MS, -.28) for i, step in enumerate(steps)))

    def test_nor_does_the_page_show_one_beginning(self):
        detector = WaveDetector()
        overhead(detector, waving(NEAR_BURST[0] - 1))
        self.assertEqual(detector.building, 0)

    def test_a_height_that_stays_put_is_not_a_hand(self):
        """11/1: 15 frames at 2.15 m off the floor, no fast point in any of them, from someone sitting down."""
        self.assertEqual(overhead(WaveDetector(), [.69] * 40), [])

    def test_one_point_jumping_on_the_height_grid_is_not_an_arm(self):
        self.assertEqual(overhead(WaveDetector(), waving(40), near=RAISED_POINTS - 1), [])

    def test_a_lean_is_not_a_wave(self):
        """11/1: sitting at a desk, raised points with ten fast points all going away."""
        detector = WaveDetector()
        fired = []
        for i, top in enumerate(waving(30)):
            frame = {"track": 1, "near": 4, "toward": 0, "away": ONE_WAY, "mean_m_s": .4, "height_m": 0, "top_m": top}
            if detector.frame(frame, 0, i * FRAME_MS, -.3):
                fired.append(i)
        self.assertEqual(fired, [])

    def test_a_hand_held_up_for_a_moment_far_away_needs_no_height_of_its_own(self):
        """The grid is 0.3 m at 2.4 m, so a raised hand reads less than it is."""
        detector = WaveDetector()
        fired = []
        for i in range(30):
            frame = {"track": 1, "near": 3, "toward": 1, "away": 1, "mean_m_s": .4 * (-1) ** i, "height_m": 0, "top_m": .1}
            if detector.frame(frame, 0, i * FRAME_MS, -.3, (0, 2.4)):
                fired.append(i)
        self.assertTrue(fired)

    def test_a_seated_head_far_off_is_not_a_hand_however_the_hands_move(self):
        """11/2: at a desk 5.3 m away the head read on the radar's own line, 0.7 m over the track, with fast points from
        typing in many frames. Six waves were heard in 40 minutes."""
        def typing(detector):
            fired = []
            for i in range(60):
                frame = {"track": 1, "near": 3, "toward": 1, "away": 1, "mean_m_s": .4 * (-1) ** i, "height_m": -.6, "top_m": 0}
                if detector.frame(frame, 0, i * FRAME_MS, -.7, (-.6, 5.3)):
                    fired.append(i)
            return fired
        self.assertEqual(typing(WaveDetector()), [])

    def test_turning_hands_at_a_keyboard_are_not_a_wave(self):
        self.assertEqual(stroke(WaveDetector(), [-.1] * 24, 0), [])

    def test_turning_a_raised_hand_is_a_wave(self):
        self.assertTrue(stroke(WaveDetector(), [.4] * 24, 0))

    def test_turning_hands_with_a_stray_point_up_high_are_not_a_wave(self):
        """11/3 on the max profile: someone at a desk 0.8 m away reached for something with both hands turning, and two
        frames in which nothing moved had a point 2 m up. Such points came in 3% to 9% of frames sitting there."""
        detector, fired = WaveDetector(), []
        speeds = [1.0, 1.0, -1.0, -1.0, 0] * 5
        for i, speed in enumerate(speeds):
            top = .55 if speed == 0 and i in (9, 19) else -.1
            frame = {"track": 1, "near": 4, "toward": int(speed < 0) * 2, "away": int(speed > 0) * 2, "mean_m_s": speed, "height_m": -.3, "top_m": top}
            if detector.frame(frame, 0, i * FRAME_MS, -.3, (0, .8)):
                fired.append(i)
        self.assertEqual(fired, [])

    def test_small_turns_are_not_a_wave_without_elevation_either(self):
        detector = WaveDetector()
        pattern = "f.g.f.g"
        fired = [i for i, symbol in enumerate(pattern) if detector.frame({**motion(symbol), "toward": int(symbol == "g"), "away": int(symbol == "f")}, 0, i * FRAME_MS)]
        self.assertEqual(fired, [])


def spaced(*gaps):
    """Raised frames this many frames apart."""
    tops = [.6]
    for gap in gaps:
        tops += [0] * (gap - 1) + [.6]
    return tops


FAR = (0, 2.4)


class CloseUpTests(unittest.TestCase):
    """Sitting a metre or so away, a hand beside the head shows as raised points in thick bursts."""

    def test_a_thick_burst_of_raised_points_is_a_wave(self):
        """Once the hand has been seen moving for a second: fast frames every third frame, the fifth 1.2 s after the first."""
        self.assertEqual(overhead(WaveDetector(), waving(13) + [0] * 20, fast_every=MOVING), [1200])

    def test_a_raised_hand_held_still_is_not(self):
        self.assertEqual(overhead(WaveDetector(), [0, -.3] * 30), [])

    def test_a_few_stray_points_are_not(self):
        self.assertEqual(overhead(WaveDetector(), waving(NEAR_BURST[0] - 1) + [0] * 40), [])

    def test_the_top_of_a_head_is_not(self):
        self.assertEqual(overhead(WaveDetector(), [.1] * 40, track_z_m=-.17), [])

    def test_a_reflection_above_the_ceiling_is_not_a_hand(self):
        self.assertEqual(overhead(WaveDetector(), [1.9] * 40), [])

    def test_software_without_elevation_never_sees_it(self):
        self.assertEqual(overhead(WaveDetector(), [0] * 60, track_z_m=0), [])

    def test_frames_with_no_point_near_the_track_say_nothing(self):
        self.assertEqual(overhead(WaveDetector(), [None] * 60, track_z_m=-1), [])

    def test_walking_does_not_count(self):
        self.assertEqual(overhead(WaveDetector(), waving(40), speed=1.2), [])

    def test_one_long_wave_is_one_wave(self):
        self.assertEqual(len(overhead(WaveDetector(), waving(120), fast_every=MOVING)), 1)

    def test_another_wave_needs_a_rest_first(self):
        detector = WaveDetector()
        first = overhead(detector, waving(20) + [0] * 60, fast_every=MOVING)
        self.assertEqual(len(first), 1)
        self.assertEqual(len(overhead(detector, waving(20), start_ms=first[0] + COOLDOWN_MS + 5000, fast_every=MOVING)), 1)

    def test_the_page_hears_a_wave_begin_at_once(self):
        detector = WaveDetector()
        overhead(detector, [.6, .6], fast_every=1)
        self.assertEqual(detector.building, 1)

    def test_the_page_ignores_one_stray_point(self):
        detector = WaveDetector()
        overhead(detector, [.6])
        self.assertEqual(detector.building, 0)

    def test_the_page_lets_go_when_the_hand_stops(self):
        detector = WaveDetector()
        overhead(detector, [.6, .6] + [0] * 12)
        self.assertEqual(detector.building, 0)

    def test_the_page_starts_again_after_a_wave(self):
        detector = WaveDetector()
        self.assertEqual(len(overhead(detector, waving(13), fast_every=MOVING)), 1)
        self.assertEqual(detector.building, 0)


class FarAwayTests(unittest.TestCase):
    """2.4 m from the radar a hand makes few fast points, and raised points come by themselves even with the hand still."""

    def go(self, tops, fast_at=(0, 2), speed_m_s=.6, drift=0, both_ways=True):
        """The hand is seen moving fast in the frames fast_at, away and back in turn unless both_ways is False."""
        detector, events = WaveDetector(), []
        for i, top in enumerate(tops):
            moving = i in fast_at
            sign = -1 if both_ways and sum(j < i for j in fast_at) % 2 else 1
            frame = {"track": 1, "near": 3, "toward": 2 if moving and sign < 0 else 0, "away": 2 if moving and sign > 0 else 0,
                     "mean_m_s": sign * speed_m_s if moving else 0, "height_m": 0, "top_m": top}
            if detector.frame(frame, 0, i * FRAME_MS, -.28, (0, 2.4 + i * drift)):
                events.append(i * FRAME_MS)
        return events

    def test_raised_points_with_the_hand_moving_are_a_wave(self):
        self.assertEqual(self.go([.6] * 4 + [0] * 20), [300])

    def test_raised_points_with_nothing_moving_are_not(self):
        self.assertEqual(self.go([.6] * 20, fast_at=()), [])

    def test_a_steadier_wave_takes_longer(self):
        self.assertEqual(self.go(spaced(3, 3, 3, 3, 3) + [0] * 20, fast_at=(0, 3)), [1500])

    def test_a_slow_wave_still_gets_there(self):
        self.assertEqual(self.go(spaced(4, 4, 5, 4, 4, 5, 4) + [0] * 20, fast_at=(8, 21)), [3000])

    def test_they_have_to_come_close_together(self):
        frames, within = OVERHEAD[-1]
        gap = int(within / FRAME_MS / (frames - 2))
        self.assertEqual(self.go(([.6] + [0] * gap) * 12), [])

    def test_leaning_in_one_direction_is_not(self):
        self.assertEqual(self.go([.6] * 8, fast_at=range(4), both_ways=False), [])

    def test_lowering_a_hand_held_up_is_not(self):
        """11/3 at 2 m: a hand held up left raised points in frame after frame, and lowering it went away from the radar
        in two or three frames. Both hands lowered that far off were heard as waves."""
        self.assertEqual(self.go([.6] * 20 + [0] * 10, fast_at=(20, 21), both_ways=False), [])

    def test_someone_on_the_move_is_not(self):
        self.assertEqual(self.go([.6] * 8, drift=.2), [])


ARM_AT = (0, 1.7)   # far enough out for the arm rule, near enough that raised frames alone (FAR_M) say nothing


def arm(detector, raised, start_ms=0, where=ARM_AT, speed=0, moving=None, fast_every=4):
    """raised is the arm points the node counted in each frame, the way a node from 11/2 does, and moving how many of
    them moved; all of them unless said. Every fast_every frames a point near the person moves fast, away and toward in
    turn, as within a second of every arm wave in the 11/2 trials."""
    fired = []
    for i, count in enumerate(raised):
        fast = bool(fast_every) and i % fast_every == 0
        sign = -1 if fast and (i // fast_every) % 2 else 1
        frame = {"track": 1, "near": 4, "toward": int(fast and sign < 0), "away": int(fast and sign > 0), "mean_m_s": .4 * sign * fast,
                 "height_m": -.4, "top_m": .3 if count else -.2,
                 "raised": count, "raised_moving": count if moving is None else moving[i]}
        if detector.frame(frame, speed, start_ms + i * FRAME_MS, -.4, where):
            fired.append(start_ms + i * FRAME_MS)
    return fired


class ArmTests(unittest.TestCase):
    """11/2 Try waving at 2.2-2.4 m with two people nearer: frames with arm points were 6, 4, 17, 10 and 12 in five
    seconds of waving and at most 3 in five seconds of standing still. The old rules found three of the six."""

    def test_an_arm_up_in_frame_after_frame_is_a_wave(self):
        self.assertTrue(arm(WaveDetector(), [1, 0] * 10))

    def test_an_arm_now_and_then_is_not(self):
        self.assertEqual(arm(WaveDetector(), ([1] + [0] * 15) * 3), [])

    def test_points_that_never_move_are_not_an_arm_waving(self):
        detector = WaveDetector()
        frames = [{"track": 1, "near": 4, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": -.4, "top_m": .3, "raised": 2, "raised_moving": 0}] * 30
        self.assertFalse(any(detector.frame(frame, 0, i * FRAME_MS, -.4, (0, 2.3)) for i, frame in enumerate(frames)))

    def test_an_arm_raised_and_held_is_not(self):
        """11/3 11:38:37-11:38:48, 1.7 m off: arm points came in frame after frame, the radar's minor-motion pass reporting
        them at zero speed, and moving ones only in the frames below. The arm rule as it was heard a wave in it."""
        moved = {0, 21, 33, 87, 90, 91, 100, 106}
        self.assertEqual(arm(WaveDetector(), [1, 0] * 55, moving=[int(i in moved) for i in range(110)]), [])

    def test_at_15_frames_a_second_it_takes_the_same_time_of_arm(self):
        """Six moving frames in 3 s at 10 frames a second are nine at 15: frames 66 ms apart, the arm in every third."""
        def at_15(frames):
            detector = WaveDetector()
            detector.rate = 100 / 66
            fired = []
            for i in range(45):
                count = int(i % 3 == 0 and i // 3 < frames)
                fast = i % 4 == 0
                sign = -1 if (i // 4) % 2 else 1
                frame = {"track": 1, "near": 4, "toward": int(fast and sign < 0), "away": int(fast and sign > 0), "mean_m_s": .4 * sign * fast, "height_m": -.4,
                         "top_m": .3 if count else -.2, "raised": count, "raised_moving": count}
                if detector.frame(frame, 0, i * 66, -.4, ARM_AT):
                    fired.append(i)
            return fired
        self.assertEqual(at_15(8), [])
        self.assertTrue(at_15(9))

    def test_lowering_a_hand_held_up_is_not(self):
        """11/3 14:57:16-17, 1.8 m off at 12.5 frames a second: lowering a hand that had been held up went toward the radar
        and then away, once each, and the head standing there after counted as arm points moving."""
        detector = WaveDetector()
        detector.rate = 1.25
        moving = {0, 4, 13, 17, 21, 22, 27, 28, 31}
        fired = []
        for i in range(40):
            sign = -1 if 20 <= i < 24 else 1 if 24 <= i < 27 else 0
            frame = {"track": 1, "near": 8, "toward": 2 * (sign < 0), "away": 2 * (sign > 0), "mean_m_s": .4 * sign, "height_m": -.4,
                     "top_m": .5 if i in moving else 0, "raised": int(i in moving), "raised_moving": int(i in moving)}
            if detector.frame(frame, 0, i * 80, -.4, (0, 1.84)):
                fired.append(i)
        self.assertEqual(fired, [])

    def test_an_arm_moving_only_while_it_was_raised_is_not(self):
        """11/3 14:19:35-37, 1.9 m off at 12.5 frames a second: raising the hand moved it fast for 0.6 s, and held up its
        points crept at 0.1 to 0.3 m/s, which counts as moving, with nothing fast. Heard as a wave by the arm rule."""
        detector = WaveDetector()
        detector.rate = 1.25
        moving = {2, 4, 5, 6, 7, 8, 9, 10, 18, 20, 21, 30, 31, 40}
        fired = []
        for i in range(50):
            sign = -1 if i < 3 else 1 if 4 <= i < 8 else 0
            frame = {"track": 1, "near": 12, "toward": 2 * (sign < 0), "away": 2 * (sign > 0), "mean_m_s": .7 * sign, "height_m": -.4,
                     "top_m": .6 if i >= 2 else 0, "raised": int(i >= 2), "raised_moving": int(i in moving)}
            if detector.frame(frame, 0, i * 80, -.4, (0, 1.9)):
                fired.append(i)
        self.assertEqual(fired, [])

    def test_someone_walking_with_their_arms_is_not(self):
        self.assertEqual(arm(WaveDetector(), [1, 0] * 10, speed=1.0), [])

    def test_a_head_that_reads_high_does_not_hold_off_the_next_wave(self):
        """11/2 at 2.4 m: after one wave a head 0.4 m above the track kept the detector waiting through the next."""
        detector = WaveDetector()
        self.assertTrue(arm(detector, [1, 0] * 10))
        head = {"track": 1, "near": 4, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": -.4, "top_m": .2, "raised": 0, "raised_moving": 0}
        for i in range(30):
            detector.frame(head, 0, 2000 + i * FRAME_MS, -.4, ARM_AT)
        self.assertTrue(arm(detector, [1, 0] * 10, start_ms=5000))

    def test_older_nodes_count_no_arm_and_nothing_changes(self):
        detector = WaveDetector()
        frames = [{"track": 1, "near": 4, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": -.4, "top_m": -.2}] * 30
        self.assertFalse(any(detector.frame(frame, 0, i * FRAME_MS, -.4, (0, 2.3)) for i, frame in enumerate(frames)))


class SeatedTests(unittest.TestCase):
    """11/3, three seat trials on a chair 1.7 to 1.9 m away (32 height steps): waving sitting, the hand read 1.35 to
    1.68 m off the floor, never the 1.7 m a raised hand needs, and 1 wave in 3 was heard. Sitting back after reaching
    forward turned too, its fast points 39 one way and 3 the other."""
    RADAR = 1.46

    def play(self, strokes, seated, hand_m=1.57, away=1.75):
        """strokes is a pattern of frames: + away from the radar, - toward it, both with the hand at hand_m, . still with the
        hand down, h still with it up."""
        detector = WaveDetector()
        detector.grid = 16
        heard = []
        for i, symbol in enumerate(strokes):
            sign = {"+": 1, "-": -1, ".": 0, "h": 0}[symbol]
            top = hand_m if symbol != "." else 1.15
            frame = {"track": 1, "near": 9, "toward": 3 * (sign < 0), "away": 3 * (sign > 0), "mean_m_s": .6 * sign,
                     "height_m": -.6, "top_m": top - self.RADAR, "raised": 0, "raised_moving": 0}
            if detector.frame(frame, .2, i * FRAME_MS, -.6, (0, away), self.RADAR, seated):
                heard.append(i)
        return heard

    WAVE = "....++..--..++......"   # turning twice: heard by the hand's height

    def test_a_sitter_waving_is_heard(self):
        self.assertNotEqual(self.play(self.WAVE, seated=True), [])

    def test_the_same_from_someone_standing_is_not(self):
        """Standing, a hand that high is the head and shoulders."""
        self.assertEqual(self.play(self.WAVE, seated=False), [])

    def test_sitting_back_after_reaching_forward_is_not(self):
        self.assertEqual(self.play("..+++++.-.+++++.-.++++++......", seated=True), [])

    def test_a_hand_held_up_sitting_is_not(self):
        self.assertEqual(self.play("." * 4 + "++" + "h" * 40, seated=True, hand_m=1.6), [])

    def test_a_hand_no_higher_than_a_seated_head_is_not(self):
        """At a desk a sitter's hands turn at the keyboard, and a seated head reads up to 1.28 m."""
        self.assertEqual(self.play(self.WAVE, seated=True, hand_m=1.3), [])

    def test_nor_one_at_the_radars_own_height(self):
        """On the finer grid whatever is near the radar's height reads at it: 1.46 m, in frame after frame at a desk."""
        self.assertEqual(self.play(self.WAVE, seated=True, hand_m=1.46), [])

    def test_at_a_desk_it_is_left_as_it_was(self):
        self.assertEqual(self.play(self.WAVE, seated=True, away=.9), [])

    def test_turning_again_and_again_is_a_wave_however_low_the_hand(self):
        """The fourth trial's wave read 0.72 to 1.36 m and turned up to 8 times within 2 s."""
        self.assertNotEqual(self.play("..+-+-+-+-......", seated=True, hand_m=1.2), [])

    def test_but_not_turning_that_often(self):
        self.assertEqual(self.play("..++..--..++......", seated=True, hand_m=1.2), [])

    def test_nor_from_someone_standing(self):
        self.assertEqual(self.play("..+-+-+-+-......", seated=False, hand_m=1.2), [])

    def test_sitting_down_quickly_is_not(self):
        """11/3 at 20:01: turning twice, the hand read up high once, with 15 fast points against a wave's 34 to 62."""
        self.assertEqual(self.play("..++..-..++.......", seated=True), [])

    def test_close_in_fast_points_nearly_all_one_way_are_not_enough(self):
        """11/9 0.81 m off: pulling the chair in to the desk went 100 toward and 4 away, and turned twice."""
        detector = WaveDetector()
        detector.seated = True
        detector.fast.append((0, 100, 4))
        self.assertFalse(detector._big_enough(.81))
        detector.fast[0] = (0, 60, 40)
        self.assertTrue(detector._big_enough(.81))


class SeatedBurstTests(unittest.TestCase):
    """11/9 at a desk 0.96 m off: 1 to 3 fast points a frame at the thighs or the desk made bursts twice, no hand up."""

    def waving(self, range_m, hand_up):
        from s2i_hub.gestures import BURSTS, Burst
        detector = WaveDetector()
        detector.seated, detector.t_ms = True, 0
        detector.bursts = [Burst(i * 300, 2.0) for i in range(BURSTS)]
        if hand_up:
            detector.seen_up.append(0)
        return detector._waving(range_m)

    def test_close_by_bursts_alone_are_not_a_wave(self):
        self.assertFalse(self.waving(.96, hand_up=False))

    def test_with_a_hand_seen_up_they_are(self):
        self.assertTrue(self.waving(.96, hand_up=True))

    def test_further_off_bursts_are_enough(self):
        self.assertTrue(self.waving(1.5, hand_up=False))


class TurnTests(unittest.TestCase):
    """A hand going to and fro. Two turns within two seconds, at a modest speed, is a wave at any distance."""

    def test_to_and_fro_is_a_wave(self):
        self.assertEqual(len(run(WaveDetector(), "..ff..gg..ff....")), 1)

    def test_it_is_answered_at_the_second_turn(self):
        self.assertEqual(run(WaveDetector(), "ff.gg.ff......"), [600])

    def test_there_and_back_once_is_not(self):
        self.assertEqual(run(WaveDetector(), "..ff..gg........"), [])

    def test_slow_movement_does_not_count(self):
        self.assertEqual(run(WaveDetector(), "ss.tt.ss.tt.ss."), [])

    def test_strokes_too_far_apart_are_not_turns(self):
        self.assertEqual(run(WaveDetector(), "ff" + "." * 12 + "gg" + "." * 12 + "ff"), [])

    def test_the_page_shows_a_turn(self):
        detector = WaveDetector()
        run(detector, "ff.gg")
        self.assertEqual(detector.building, 2)


class WaveTests(unittest.TestCase):
    def test_a_wave_is_one_event(self):
        self.assertEqual(len(run(WaveDetector(), "...++...--...++...--...++..")), 1)

    def test_three_bursts_are_enough(self):
        self.assertEqual(len(run(WaveDetector(), "..++....--....++...")), 1)

    def test_bursts_walking_up_slowly_are_not_a_wave(self):
        """Review C7-10, B-097: walking up to the radar at 0.5 m/s, under the walking speed, the legs' swing made bursts
        enough. Waving where they stand, or with the track wandering 0.9 m on the floor, is still a wave."""
        pattern = "." * 25 + "..-...-...-...-...."   # the legs' fast points one way, toward the radar, as in C7-10

        def walk(step_m, sway_m=0.0):
            detector, fired = WaveDetector(), []
            for i, symbol in enumerate(pattern):
                t_ms = i * FRAME_MS
                where = (sway_m * (-1) ** (i // 3), 3.2 - step_m * i)
                if detector.frame(motion(symbol), .5, t_ms, 0, where):
                    fired.append(t_ms)
            return fired

        self.assertEqual(walk(.5 * FRAME_MS / 1000), [])
        self.assertEqual(len(walk(0)), 1)
        self.assertEqual(len(walk(0, sway_m=.45)), 1)

    def test_bursts_on_a_new_track_walking_up_slowly_are_not_a_wave(self):
        """Codex's review P2P, B-097: a track new to the radar, walking up at 0.5 m/s, made a wave 1 s on, with 0.5 m
        gone; at 0.35 m/s, 0.875 m in 2.5 s."""
        def walk(speed_m_s, pattern="..-...-...-...-....-...-...-...."):
            detector, fired = WaveDetector(), []
            for i, symbol in enumerate(pattern):
                t_ms = i * FRAME_MS
                if detector.frame(motion(symbol), speed_m_s, t_ms, 0, (0, 3.2 - speed_m_s * t_ms / 1000)):
                    fired.append(t_ms)
            return fired

        for speed in (.5, .35):
            self.assertEqual(walk(speed), [], speed)
        self.assertEqual(len(walk(0)), 1, "waving where they stand")

    def test_bursts_walking_up_slowly_with_the_track_jittering_are_not_a_wave(self):
        """Codex's review P2Q, B-097: the track 2.5 cm to one side, then the other, frame after frame, made a straight
        walk at 0.5 m/s read crooked, and a wave."""
        def walk(speed_m_s, jitter_m, pattern="..-...-...-...-....-...-...-...."):
            detector, fired = WaveDetector(), []
            for i, symbol in enumerate(pattern):
                t_ms = i * FRAME_MS
                where = (jitter_m * (-1) ** i, 3.2 - speed_m_s * t_ms / 1000)
                if detector.frame(motion(symbol), speed_m_s, t_ms, 0, where):
                    fired.append(t_ms)
            return fired

        for speed in (.5, .35):
            self.assertEqual(walk(speed, .025), [], speed)
        self.assertEqual(len(walk(0, .025)), 1, "waving where they stand, the track jittering")
        self.assertEqual(len(walk(0, .2)), 1, "or wandering 0.4 m from side to side")

    def test_bursts_walking_up_slowly_with_a_sway_or_at_66_ms_are_not_a_wave(self):
        """Codex's review P2R, B-097: a sway of 5 cm every 600 ms made a walk at 0.35 m/s read crooked, and a wave at
        2.6 s; at 66 ms a frame, a straight one at 0.35 m/s made a wave at 660 ms, 0.23 m gone."""
        import math as m

        def walk(speed_m_s, frame_ms, sway_m=0.0, pattern="..-...-...-...-....-...-...-...-...-...."):
            detector, fired = WaveDetector(), []
            for i, symbol in enumerate(pattern):
                t_ms = i * frame_ms
                where = (sway_m * m.sin(2 * m.pi * (t_ms + 150) / 600), 3.2 - speed_m_s * t_ms / 1000)   # 5 cm either side
                if detector.frame(motion(symbol), speed_m_s, t_ms, 0, where):
                    fired.append(t_ms)
            return fired

        self.assertEqual(walk(.35, FRAME_MS, sway_m=.05), [])
        self.assertEqual(walk(.35, 66), [])
        self.assertEqual(walk(.5, 66, sway_m=.05), [])
        self.assertEqual(len(walk(0, 66)), 1, "waving where they stand, at 66 ms")
        self.assertEqual(len(walk(0, FRAME_MS, sway_m=.05)), 1, "and swaying where they stand")

    def test_bursts_walking_up_slowly_however_wide_the_sway_are_not_a_wave(self):
        """Codex's review P2S, B-097: the same walk at 0.35 m/s with a sway of 7.5 cm, not 5, made a wave at 1 s: the
        sway was taken into the way gone. Only the going along the way is measured now, so no sway to the side counts.
        Waving where they stand, swaying as wide, or waving on the floor while the track wanders on, is still a wave."""
        import math as m

        def walk(speed_m_s, sway_m, frame_ms=FRAME_MS, floor=False, pattern="..-...-...-...-....-...-...-...-...-...."):
            detector, fired = WaveDetector(), []
            for i, symbol in enumerate(pattern):
                t_ms = i * frame_ms
                where = (sway_m * m.sin(2 * m.pi * (t_ms + 150) / 600), 3.2 - speed_m_s * t_ms / 1000)
                if detector.frame(motion(symbol), speed_m_s, t_ms, 0, where, floor=floor):
                    fired.append(t_ms)
            return fired

        for sway in (.075, .1, .15):   # either side, every 600 ms
            self.assertEqual(walk(.35, sway), [], sway)
            self.assertEqual(walk(.5, sway, 66), [], sway)
            self.assertEqual(len(walk(0, sway)), 1, f"waving where they stand, swaying {sway}")
        self.assertEqual(len(walk(.35, .075, floor=True)), 1, "on the floor nobody walks: a wave is a wave")

    def test_bursts_walking_up_slowly_with_a_sway_at_any_phase_are_not_a_wave(self):
        """Codex's review P2T, B-097: at 66 ms a frame, 0.35 m/s with a sway of 10 cm begun where it crosses the middle
        made a wave at 660 ms: the sway turned the fitted way, and along it the walk had gone 0.194 m. Every phase, both
        frame periods, and waving where they stand at every phase."""
        import math as m

        def walk(speed_m_s, sway_m, phase_ms, frame_ms, pattern="..-...-...-...-....-...-...-...-...-...."):
            detector, fired = WaveDetector(), []
            for i, symbol in enumerate(pattern):
                t_ms = i * frame_ms
                where = (sway_m * m.sin(2 * m.pi * (t_ms + phase_ms) / 600), 3.2 - speed_m_s * t_ms / 1000)
                if detector.frame(motion(symbol), speed_m_s, t_ms, 0, where):
                    fired.append(t_ms)
            return fired

        for frame_ms in (66, FRAME_MS):
            for sway in (.05, .075, .1):
                for phase in range(0, 600, 50):
                    for speed in (.35, .5):
                        self.assertEqual(walk(speed, sway, phase, frame_ms), [], (speed, sway, phase, frame_ms))
                    self.assertEqual(len(walk(0, sway, phase, frame_ms)), 1, ("where they stand", sway, phase, frame_ms))

    def test_catching_the_hand_going_the_same_way_still_counts(self):
        self.assertEqual(len(run(WaveDetector(), "..+...+...+...+....")), 1)

    def test_a_push_and_lowering_the_arm_are_not_a_wave(self):
        self.assertEqual(run(WaveDetector(), "......-.--............+.++..."), [])

    def test_slow_motion_does_not_count(self):
        self.assertEqual(run(WaveDetector(), "..f...f...f...f...f..."), [])

    def test_walking_is_ignored_and_the_settling_time_is_respected(self):
        detector = WaveDetector()
        self.assertEqual(run(detector, "..++..--..++..--..", speed=1.2), [])
        self.assertEqual(run(detector, "+..-..+..-", start_ms=1750), [])
        self.assertLess(1750 + 9 * FRAME_MS, 1700 + SETTLE_MS)

    def test_a_second_wave_waits_for_the_cooldown(self):
        detector = WaveDetector()
        first = run(detector, "..++..--..++..--.....")
        self.assertEqual(len(first), 1)
        run(detector, "." * 12, start_ms=first[0] + 100)
        self.assertEqual(run(detector, "++..--..++..--", start_ms=first[0] + 1400), [])
        self.assertEqual(len(run(detector, "." * 10 + "++..--..++..--", start_ms=first[0] + COOLDOWN_MS + 100)), 1)

    def test_one_long_wave_is_one_event(self):
        self.assertEqual(len(run(WaveDetector(), "..++..--..++..--" * 6)), 1)

    def test_changing_track_starts_over(self):
        detector = WaveDetector()
        for i, symbol in enumerate("..++..--.."):
            detector.frame(motion(symbol, 1), 0, i * FRAME_MS)
        self.assertFalse(any(detector.frame(motion(symbol, 2), 0, 1000 + i * FRAME_MS) for i, symbol in enumerate("++.")))

    def test_losing_the_track_starts_over(self):
        detector = WaveDetector()
        run(detector, "..++..--..++..")
        detector.frame(None, 0, 1500)
        self.assertEqual(run(detector, "--", start_ms=1600), [])


class MotionEntryTests(unittest.TestCase):
    def test_the_summary_leaves_the_target_list(self):
        summary = {"track": 3, "near": 40, "toward": 7, "away": 2, "mean_m_s": -1.25, "height_m": .5, "top_m": 1.1, "raised": 2, "raised_moving": 1}
        target = {"id": 3, "x_mm": 100, "y_mm": 2000, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0}
        raw = p.encode_targets({"frame": 9, "targets": [target], "motion": summary}, seq=1)
        decoded = p.decode_targets(raw)
        self.assertEqual([t["id"] for t in decoded["targets"]], [3])
        self.assertEqual(decoded["motion"], summary)

    def test_a_frame_without_a_summary_has_none(self):
        self.assertNotIn("motion", p.decode_targets(p.encode_targets({"frame": 1, "targets": []}, seq=0)))

    def test_a_node_can_speak_of_every_track(self):
        """From 11/2 the node sums up the points round each track, the nearest first, so someone further off can wave."""
        near = {"track": 3, "near": 40, "toward": 7, "away": 2, "mean_m_s": -1.25, "height_m": .5, "top_m": 1.1, "raised": 0, "raised_moving": 0}
        far = {"track": 5, "near": 9, "toward": 1, "away": 3, "mean_m_s": .5, "height_m": .25, "top_m": .75, "raised": 3, "raised_moving": 2}
        targets = [{"id": track, "x_mm": 100, "y_mm": y, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0} for track, y in ((3, 1000), (5, 2500))]
        decoded = p.decode_targets(p.encode_targets({"frame": 9, "targets": targets, "motions": [near, far]}, seq=1))
        self.assertEqual([t["id"] for t in decoded["targets"]], [3, 5])
        self.assertEqual((decoded["motion"], decoded["motions"]), (near, [near, far]))


if __name__ == "__main__":
    unittest.main()
