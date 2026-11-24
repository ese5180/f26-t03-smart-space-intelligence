"""A deliberate hand wave, read from how the points around a standing person move. Pure logic on the frame's own time.

The radar node reports, for the nearest track, how many nearby points move fast and their mean radial speed. A track
alone shows nothing: its velocity during a wave looks like standing still. Counted here are separate bursts of fast
motion. A push or a raised arm makes one or two; a wave keeps going. Direction cannot be required, because the radar
looks for 13 ms in every 100 and often catches the hand going the same way twice.

The numbers come from 16 labelled waves of our own and from 25 other people's gestures and daily movement in mHomeGes.
At these settings 8 of 16 two-second waves were recognised, at 0.07 false events a minute during other deliberate
gestures and 1.4 an hour in daily activity. A lower speed limit recognised 11 of 16 but gave 17 false events an hour,
and a curtain that moves by itself is worse than having to wave for longer.

Those bursts need a hand moving toward or away from the radar, close enough to make points. Beyond about 2 m a wave
leaves almost none, but with elevation on it shows up another way: while the hand moves over the head, points appear
well above the track. They stop when the hand stops, so a raised hand held still does not count. On the 10/31 recording
the camera saw moving hands in the same seconds the radar saw these points, at 2.4 m and with a sideways wave too.

A hand going to and fro shows best as the fast points turning from one direction to the other, which a push or a reach
does not do, so two turns within two seconds is a wave at any distance. It is the oldest idea in this field (WiSee, 2013),
and on our recordings it found 13 of the 16 waves where the bursts alone found 8. A turn is seen at about 0.5 m/s.

Raised points are weaker evidence: on 10/31 they came at 0.8 frames a second with the hand still and 2 to 3 with it
waving. So beyond 2 m, where turns are too sparse to count, they need a fast frame to go with them and a body staying
where it is. Close up, a hand beside the head makes them far thicker. Six in a second was seen 45 times in 1.5 hours
of trying to wave and twice in 1.3 hours of not, and without it those tries were missed.

All that was too eager with someone sitting down. In about 40 minutes at a desk on 11/1 it fired 26 times, most with no
fast points at all: a sitter's track read 0.7 m, so a head at 1.15 m stood "0.45 m above the track". So a wave now has to
be a size. Within 2 m the hand must be 1.7 m off the floor, the height of a raised hand whoever is doing it, and held up
for 7 frames in 2 s, and turns need 8 fast points both ways with the hand up. Beyond 2 m the height grid is too coarse for
that, so what is said above stands. Replayed, the desk fell from 26 to 3 and the 11 from the two spells of waving stayed;
the camera's far waves stayed at 2 of 3, and the labelled 10/26 waves went from 13 of 26 to 12.

Raised points could still come with no hand behind them. On the evening of 11/1 most false waves had no fast point at all:
one point a frame jumping a step on the height grid, often with the track resting on a reflection (one opened the curtain),
and once a height that stayed at 2.15 m for over a second. So close up a raised frame needs 3 points, those points must not
all sit at one height, and fast points all going one way are a lean or a reach. Replayed, the two evening sessions fell from
13 waves to 4, and the 11 from the spells of waving, the camera's 2 of 3 and the labelled 12 of 26 all stayed.

Far enough off, raised frames say nothing at all. Heights land on lines range / 8 apart below the radar, so from
16 x (1.46 - 1.28) = 2.9 m the line nearest a seated head 1.28 m up is the radar's own, half a metre and more above the
track, and every frame with a point on the head is raised. On 11/2 someone at a desk 5.1 to 5.3 m away was heard waving
six times in 40 minutes, every time from raised frames alone, and a wave is what the curtain listens for. So raised frames
count only out to there. Every wave a drill has asked for was within 2.4 m, and further out the arm the node counts and
the turns still work.

Close up, a hand up was still taken for a hand waving. On the morning of 11/3 someone holding a hand out 1.1 to 1.3 m away
was heard waving six times in 40 s, and then 13 times in 17 minutes sitting at a desk 0.65 m away beside a point that
never moved. In the two seconds before each the node saw fast points in one frame at most, and never in a frame with the
hand up. In the asked waves this way heard, four or five of the frames with the hand up had fast points too, and two to
five in a spell of waving at 1.9 m on 11/1. So close up the hand must be seen moving fast in two of the frames it is up
in, the size asked for on 11/1. Any two fast frames would not do: walking up to the radar after holding a hand up made two.
It costs a wave made flat to the radar right in front of it: in a spell of waving at 0.85 m on 11/1 hardly a point moved
along the beam, and those six are no longer heard.

Further off the arm rule had the same fault. At 1.5 to 1.9 m on 11/3 raising a hand was heard as a wave, seven times out
of eight from the arm rule, which counted every frame with arm points. A hand held up gives them still: the radar's
minor-motion pass (sigProcChainCfg mode 3) finds points that barely move over eight frames and reports them at zero
speed; in 11:38:37 to 11:38:43 of that try, 1.7 m off, raised points came every second and nearly all of them at zero
speed. So only frames with the arm moving
count now, six in 3 s. That kept all 17 asked waves and the six at 2 m that morning, and took that try from eight waves
to three; which of the eight were waves was not written down, so the wave trial now asks for hands held up as well.

On the max profile that afternoon (12.5 frames a second, four chirps added up) the trial heard all four asked waves and
all four hands held up as waves too. Raising a hand moves it fast for 0.3 to 0.85 s, toward the radar and then away as it
passes the radar's height; held up, the denser cloud has raised points in frame after frame, and arm points that creep at
0.1 to 0.3 m/s. Each rule that let that through now needs something a wave has and a raised hand has not. Close up, the
fast frames must have gone on for a second with no gap over 0.7 s, and still be going: the asked waves there had gone on
1.1 to 1.5 s when heard, the hands raised 0.3 to 0.85 s. The arm rule needs its frames in both halves of its 3 s and
something fast in the last second. Far off, the fast frames must go both ways, as lowering a hand goes one way after raised
frames enough. Turns close up need the hand up in a frame that moves fast, since a point 2 m up came by itself in 3% to 9%
of frames at a desk. Replayed over every recording with a trial or labelled waving since 10/31 and about 4.5 hours of
other use, asked waves heard stayed at 20 of 23, hands held up heard went from 4 of 4 to none, waves nobody asked for from
79 to 37, and every spell of labelled waving still had one heard, though 3 of the 8 heard in them are gone.

The next trial heard all four waves and none of the hands held up, but lowering one was heard as a wave by the arm rule:
it turns once, like raising, and the head standing there after counted as arm points moving. So the arm rule's fast
frames must turn twice within 2.5 s. Replayed as above with that trial too, asked waves heard stayed at 24 of 27, hands
held up heard went from 1 of 8 to none, and waves nobody asked for from 40 to 35.

In the third trial two hands held up were heard. One was 2.04 m off, where the rule for raised points far off took it:
raising a hand goes both ways, and held up the hand leaves raised points in every frame. That rule is for a grid too
coarse to tell a hand's height, and with heights in 32 steps the close-up rules hold out to twice as far, 4 m. The
other was raised slowly, fast for 1.04 s; on that profile the asked waves had gone on 1.1 to 1.5 s when heard and went
on, so close up there it takes 1.2 s. On the old profile two asked waves of 11/2 were heard at 1.0 and 1.1 s and then
stopped, so it stays at 1 s on its grid. Replayed over every trial and labelled waving, asked waves heard stayed at 28
of 31 and hands held up heard went from 2 of 12 to none.

Sitting, a wave was seldom heard. In three seat trials on 11/3, on a chair 1.7 to 1.9 m away, the waving hand read 1.35
to 1.68 m off the floor, never the 1.7 m a raised hand needs before turns count, and 1 wave in 3 was heard. For
someone read sitting, from 1.1 m out, the hand counts as up from 1.5 m: over the highest a seated head reads, and over
the radar's own height, which on the finer grid is where whatever is near it lands, frame after frame at a desk. There
their fast points must also go each way at least 0.3 times as often as the other, as sitting back after reaching forward
turned too, 39 one way and 3 the other. Replayed, all three seat trials' waves were heard and nothing else in them, and
over every trial and labelled waving asked waves heard stayed at 32 of 35, hands held up at none of 16, waves at other
times went from 46 to 48, both within a spell of arm movement already heard as waving, and in hours with nobody waving
from 9 to 8.

In a fourth seat trial that evening the waving hand read only 0.72 to 1.36 m, and turned up to 8 times within 2 s, both
ways alike. Over the four, the steps asking for a wave turned like that up to 1, 2, 4 and 8 times, and no step without a
wave more than twice, so a sitter turning 4 times so, from 1.1 m out, is waving however low the hand reads. Replayed,
all four trials' waves were heard and nothing else in them; asked waves heard stayed at 32 of 35, hands held up at none,
and waves at other times went from 48 to 49.

None of this has been measured properly. The waves are one person's, the evening's were never labelled, and the numbers
were chosen on the same recordings they are quoted from."""
from collections import deque
import itertools
import math

from .protocol import frames_at

WALK_M_S = .7            # a track faster than this is walking, and walking swings the arms
SETTLE_MS = 1000         # stay quiet this long after walking
FAST_M_S = .3
PEAK_M_S = 1.0           # a burst must reach this to count
GAP_MS = 200             # a burst survives this long without motion
WINDOW_MS = 2500
BURSTS = 3
COOLDOWN_MS = 3000
REARM_MS = 800           # one long wave is one wave: the hand must rest before another can begin
OVERHEAD_M = .4          # a point this far above the track is a hand over the head
OVERHEAD = ((4, 500), (6, 2000), (8, 3000))  # this many such frames within this long are a wave
OVERHEAD_KEPT_MS = OVERHEAD[-1][1]
BUILDING_MS = 1000       # the page shows a wave beginning from the frames this recent
FLIPS = 2                # the hand changing direction this many times...
FLIP_PEAK_M_S = .5       # ...each way reaching this speed...
FLIP_WINDOW_MS = 2000    # ...within this long is a wave
FLIP_GAP_MS = 900        # a turn takes no longer than this
RUN_JOIN_MS = 300        # fast frames the same way this close are one stroke
CEILING_M = .95          # a point this far above the radar is 2.4 m up: a reflection, not a hand
FAR_M = 2.0              # beyond this the turns are too sparse to count, so raised points have to do; on the grid of GRID,
                         # and as much further as a finer grid is fine
SUPPORT_MS = 2500        # those raised points need a fast frame this recent...
ONE_WAY = 6              # ...not this many all one way, which is reaching or leaning...
DRIFT_M = .4             # ...and a body that has not moved this far
WALKED_SEEN_MS = 500     # bursts by someone seen this long at least, off the floor...
WALKED_M_S = .3          # ...going at this speed or more, fitted to every place seen (least squares)...
WALKED_M = .2            # ...this far on that way within SUPPORT_MS, by that fitted speed...
WALKED_ONWARD = .8       # ...and onward that steadily (net over the way gone, both along it) are their legs walking...
WALKED_EVERY_MS = 250    # ...the way gone taken from where the body was this far apart: frame by frame, a track's
                         # jitter of 2.5 cm made a straight walk at 0.5 m/s read 0.71 of the way (Codex's review P2Q)
NEAR_BURST = (12, 2000)  # close up, raised points as thick as this are a hand beside the head... (7 until 11/9, when an hour
                         # of class gave 58 waves nobody made, 39 of them this way; 12 took them to 32 and kept 5 of 8 coached waves)
NEAR_MOVING = 5          # ...waving, with fast points in this many of the frames it is up in. Without, it is held up
RAISED_POINTS = 3        # fewer points than this close up is the height grid jumping, not an arm
RAISED_SPREAD_M = .1     # a moving hand does not stay at one height. Something that does is held still or is not a hand
RADAR_M = 1.46           # how high the radar is, where the caller does not say
HAND_UP_M = 1.7          # a raised hand is this far off the floor. Above the track is not enough: a sitter's track reads low
SEATED_HAND_M = 1.5      # someone sitting raises it this far, over the highest a seated head reads (SEATED_HEAD_M) and
SEATED_OVER_RADAR_M = .02   # over the radar's own height, where everything near it lands on the finer grid...
SEATED_FROM_M = 1.1      # ...from this far out: nearer, at a desk, the head and shoulders read there...
SEATED_BALANCE = .3      # ...and waving it, their fast points go one way at least this share as often as the other.
SEATED_TURNS = 4         # Turning this often, both ways like that, a sitter is waving however low the hand reads.
SEATED_POINTS = 16       # Turning less, the hand up, they must have this many fast points: sitting down quickly has fewer
BIG_POINTS = 10          # turns count as a wave with this many fast points...
BIG_EACH_WAY = 2         # ...at least this many of them each way...
BIG_HAND_FRAMES = 2      # ...and close up, on a radar with elevation, the hand up in this many frames...
BIG_UP_FAST = 1          # ...this many of them with fast points too
ARM_FROM_M = 1.5         # from this far out an arm counts on its own: points well above the body, which only nodes from 11/2 count
ARM = (6, 3000)          # this many frames with the arm moving within this long...
ARM_EACH_HALF = 2        # ...this many of them in each half of that time...
ARM_FAST_MS = 1000       # ...something near it moving fast this recently: a held hand's points still creep...
ARM_TURNS = 2            # ...the fast frames turning this often within SUPPORT_MS...
ARM_DRIFT_M = .6         # ...and a body that has not gone further than this
MOVING_FOR_MS = 1000     # close up, fast frames must have gone on this long, on the grid of GRID...
MOVING_FOR_FINE_MS = 1200   # ...and this long on a finer one, whose denser cloud keeps a wave's run of them unbroken...
MOVING_GAP_MS = 700      # ...with no gap longer than this...
STILL_AFTER_MS = 400     # ...up to this long ago
SEATED_HEAD_M = 1.28     # the highest a seated head read on 11/1, someone 186 cm tall at a desk
HEAD_CLEAR_M = .15       # with this person's own head height learnt (stature.py), a hand is up this far over it. The fixed
                         # lines above are one person's: on 11/9 in class, someone tall standing by the radar had their head
                         # over HAND_UP_M, moved, and 55 of 58 waves that hour came from a head read as a raised hand
GRID = 8                 # heights land on lines range / GRID apart: 16 elevation bins (radar_cfg.h), 32 and 16 with the tall profile


class Burst:
    def __init__(self, t_ms, speed):
        self.start_ms = self.end_ms = t_ms
        self.peak = abs(speed)


class Run:
    """One stroke of the hand: fast frames all going the same way."""

    def __init__(self, sign, t_ms, speed):
        self.sign = sign
        self.start_ms = self.end_ms = t_ms
        self.peak = abs(speed)


class WaveDetector:
    grid = GRID   # the radar's own, which the caller says
    rate = 1.0    # frames a second over 10: counts of frames, and of points over frames, were tuned at 10

    def _n(self, count):
        return frames_at(count, self.rate)

    @property
    def far_m(self):
        return FAR_M * self.grid / GRID

    def __init__(self):
        self.bursts = []
        self.track = None
        self.quiet_until_ms = 0
        self.last_wave_ms = None
        self.waiting = False
        self.moved_ms = None
        self.overhead = deque()
        self.hand_up = deque()   # (t_ms, height) of highest points at the height of a raised hand
        self.seen_up = deque()   # t_ms of the same by the node's own top, where the caller has lowered it (node_top_m)
        self.has_height = False
        self.runs = []
        self.fast = deque()      # (t_ms, toward, away) of frames with fast points
        self.body = deque()      # (t_ms, x, y)
        self.arm = deque()       # t_ms of frames with arm points moving
        self.t_ms = 0
        self.radar_m = RADAR_M
        self.seated = False
        self.floor = False

    def _clear(self):
        self.bursts = []
        self.runs = []
        self.overhead.clear()
        self.hand_up.clear()
        self.seen_up.clear()
        self.fast.clear()
        self.arm.clear()

    def reset(self):
        self._clear()
        self.body.clear()
        self.track = None

    def _note(self, speed, t_ms):
        last = self.bursts[-1] if self.bursts else None
        if last and t_ms - last.end_ms <= GAP_MS:
            last.end_ms = t_ms
            last.peak = max(last.peak, abs(speed))
        else:
            self.bursts.append(Burst(t_ms, speed))

    def _stroke(self, speed, t_ms):
        sign = 1 if speed > 0 else -1
        last = self.runs[-1] if self.runs else None
        if last and last.sign == sign and t_ms - last.end_ms <= RUN_JOIN_MS:
            last.end_ms = t_ms
            last.peak = max(last.peak, abs(speed))
        else:
            self.runs.append(Run(sign, t_ms, speed))

    @property
    def strong(self):
        return sum(burst.peak >= PEAK_M_S for burst in self.bursts)

    @property
    def flips(self):
        strokes = [run for run in self.runs if self.t_ms - run.end_ms <= FLIP_WINDOW_MS and run.peak >= FLIP_PEAK_M_S]
        return sum(a.sign != b.sign and b.start_ms - a.end_ms <= FLIP_GAP_MS for a, b in zip(strokes, strokes[1:]))

    def _overhead_within(self, ms):
        return sum(self.t_ms - t_ms <= ms for t_ms in self.overhead)

    @property
    def building(self):
        """How far a wave has got, for the page to show. One raised frame alone says nothing: they come by themselves.
        Nor do raised frames with nothing seen moving fast: that is a hand held up."""
        raised = self._overhead_within(BUILDING_MS) - 1 if self.fast else 0
        return min(BURSTS, max(self.strong, self.flips + 1 if self.flips else 0, raised))

    def _one_way(self):
        toward, away = sum(row[1] for row in self.fast), sum(row[2] for row in self.fast)
        return max(toward, away) >= self._n(ONE_WAY) and min(toward, away) == 0

    def _steady_far_away(self):
        """Raised points alone happen on their own. From far away they count only with the hand seen moving, and with
        the person staying where they are, because reaching and leaning raise points too."""
        return self.fast and not self._one_way() and self._to_and_fro() and self._drift() < DRIFT_M

    def _fitted_velocity(self):
        """The body's velocity fitted to every place within SUPPORT_MS (least squares on x and y against time), m/s."""
        t0 = self.body[0][0]
        times = [(row[0] - t0) / 1000 for row in self.body]
        mean_t = sum(times) / len(times)
        spread = sum((t - mean_t) ** 2 for t in times)
        if spread <= 0:
            return 0.0, 0.0
        slopes = []
        for axis in (1, 2):
            mean_p = sum(row[axis] for row in self.body) / len(self.body)
            slopes.append(sum((t - mean_t) * (row[axis] - mean_p) for t, row in zip(times, self.body)) / spread)
        return slopes[0], slopes[1]

    def _drift(self):
        """How far apart the body has been within SUPPORT_MS."""
        return max((math.dist(a[1:], b[1:]) for a in self.body for b in self.body), default=0)

    def _walking(self):
        """Whether the body has been going one way within SUPPORT_MS, as walking does: at WALKED_M_S or more fitted to
        every place, WALKED_M on by that speed, and onward that steadily along the fitted way. Only the going along it is
        measured: taken over the whole way gone, a 5 cm sway, then 7.5, made a walk read crooked and a wave; and the
        distance is the fitted one, not the start and end along the way: in the first 0.66 s a sway of 10 cm turned the
        way enough to take a walk at 0.35 m/s for 0.19 m (Codex's reviews P2R to P2T). Every phase of a sway of up to
        10 cm either side every 0.6 s, at 66 or 100 ms a frame. Wider, the body goes sideways faster than it walks, and
        at 66 ms its first 0.66 s cannot tell which way it is going. Never on the floor, where nobody walks and a wave
        is passed on to staff. The 44 waves of the recordings' wave steps: two fitted 0.3 m/s or more, one on the floor
        and one in class not by bursts."""
        if self.floor or len(self.body) < 3 or self.body[-1][0] - self.body[0][0] < WALKED_SEEN_MS:
            return False
        vx, vy = self._fitted_velocity()
        speed = math.hypot(vx, vy)
        if speed < WALKED_M_S:
            return False
        kept = [self.body[0]]
        for row in itertools.islice(self.body, 1, None):
            if row[0] - kept[-1][0] >= WALKED_EVERY_MS:
                kept.append(row)
        if kept[-1] is not self.body[-1]:
            kept.append(self.body[-1])
        along = [(row[1] * vx + row[2] * vy) / speed for row in kept]
        steps = [later - earlier for earlier, later in zip(along, along[1:])]
        net, way = sum(steps), sum(abs(step) for step in steps)
        span_s = (self.body[-1][0] - self.body[0][0]) / 1000
        return speed * span_s >= WALKED_M and net >= WALKED_ONWARD * way

    def _to_and_fro(self):
        """Fast frames going both ways. Lowering a hand that was held up goes one way, and the raised frames the hand
        left behind are still counted then."""
        return any(row[3] < 0 for row in self.fast) and any(row[3] > 0 for row in self.fast)

    def _moving_for(self):
        """How long the fast frames have gone on without a break, up to now, or 0 if they have stopped. Raising a hand
        is over within a second and the hand then stays still; a wave goes on."""
        times = [row[0] for row in self.fast]
        if not times or self.t_ms - times[-1] > STILL_AFTER_MS:
            return 0
        start = times[-1]
        for earlier, later in zip(reversed(times[:-1]), reversed(times[1:])):
            if later - earlier > MOVING_GAP_MS:
                break
            start = earlier
        return times[-1] - start

    def _hand_moving(self):
        """Up at more than one height, and moving fast while it is up: not held up, and not someone moving off after.
        And moving for a while: raising the hand is moving it fast while it is up, for under a second."""
        heights = [height for t_ms, height in self.hand_up if self.t_ms - t_ms <= NEAR_BURST[1]]
        return (bool(heights) and max(heights) - min(heights) >= RAISED_SPREAD_M and self._up_while_fast(NEAR_BURST[1]) >= self._n(NEAR_MOVING)
                and not self._one_way() and self._moving_for() >= (MOVING_FOR_MS if self.grid <= GRID else MOVING_FOR_FINE_MS))

    def _up_while_fast(self, ms):
        """Frames this recent with the hand up and something near it moving fast."""
        fast = {row[0] for row in self.fast}
        return sum(self.t_ms - t_ms <= ms and t_ms in fast for t_ms, _ in self.hand_up)

    def _big_enough(self, range_m):
        """Turning is not enough: a sitter's hands do it at a keyboard. A wave moves a lot of the arm, both ways, up high,
        and up while it moves: a point up high now and then comes by itself."""
        toward, away = sum(row[1] for row in self.fast), sum(row[2] for row in self.fast)
        if toward + away < self._n(BIG_POINTS) or min(toward, away) < self._n(BIG_EACH_WAY):
            return False
        if self.seated and not self._both_ways():   # at any range: on 11/9 pulling a chair in 0.8 m off went 100 toward, 4 away
            return False
        if self.seated and range_m >= SEATED_FROM_M and toward + away < self._n(SEATED_POINTS):
            return False
        return (not self.has_height or range_m >= self.far_m
                or (len(self.hand_up) >= self._n(BIG_HAND_FRAMES) and self._up_while_fast(SUPPORT_MS) >= BIG_UP_FAST))

    def _both_ways(self):
        """Fast points one way at least SEATED_BALANCE as often as the other: sitting back after reaching forward goes
        mostly one way."""
        toward, away = sum(row[1] for row in self.fast), sum(row[2] for row in self.fast)
        return min(toward, away) >= SEATED_BALANCE * max(toward, away)

    def _seated_waving(self, range_m):
        """A sitter turning again and again, both ways: in four seat trials the waves turned up to 1 to 8 times within 2 s,
        and nothing else sitting more than twice, with the hand read anywhere from 0.7 to 1.7 m."""
        toward, away = sum(row[1] for row in self.fast), sum(row[2] for row in self.fast)
        return (self.seated and range_m >= SEATED_FROM_M and self.flips >= SEATED_TURNS and toward + away >= self._n(BIG_POINTS)
                and min(toward, away) >= self._n(BIG_EACH_WAY) and self._both_ways())

    def _arm_waving(self):
        """An arm up and moving, frame after frame, by someone staying where they are. Held up, it is up and still.
        Moving in both halves of the time, too: raising it moves it in one. And moving fast lately: held up, its points
        still creep at 0.1 to 0.3 m/s, which counts as moving here. And going to and fro: raising a hand and lowering it
        turn once each, toward the radar and away as the hand passes its height."""
        frames, ms = ARM
        drift = max((math.dist(a[1:], b[1:]) for a in self.body for b in self.body), default=0)
        recent = [t_ms for t_ms in self.arm if self.t_ms - t_ms <= ms]
        older = sum(self.t_ms - t_ms > ms / 2 for t_ms in recent)
        halves = min(older, len(recent) - older) >= self._n(ARM_EACH_HALF)
        lately = any(self.t_ms - row[0] <= ARM_FAST_MS for row in self.fast)
        signs = [row[3] > 0 for row in self.fast]
        turning = sum(a != b for a, b in zip(signs, signs[1:])) >= ARM_TURNS
        return len(recent) >= self._n(frames) and halves and lately and turning and drift < ARM_DRIFT_M

    def _waving(self, range_m):
        # sitting close by, bursts need a hand seen up as well: on 11/9 at a desk 0.96 m off, 1 to 3 fast points a frame
        # at the thighs or the desk, 0.7 to 1.0 m off the floor, made bursts twice with no hand up. Seen by the node's own
        # top: a real wave there, both hands beside the head, was up only by that
        bursts = self.strong >= BURSTS and (not self.seated or range_m >= SEATED_FROM_M or bool(self.seen_up))
        # and not by someone walking up slowly: at 0.35 to 0.5 m/s, under WALK_M_S, the legs' swing made bursts enough,
        # a track new or not (review C7-10, B-097; Codex's reviews P2P to P2S). Walking goes on one way, steadily
        # (_walking), whatever its sway to the side. Not by how far the track wanders (DRIFT_M): someone waving on the
        # floor wandered 0.93 m on 11/4 and was lost. Nor by the fast points all going one way: a wave the radar catches
        # only going one way is still a wave
        bursts = bursts and not self._walking()
        if bursts or (self.flips >= FLIPS and self._big_enough(range_m)) or self._seated_waving(range_m):
            return True
        if range_m >= ARM_FROM_M and self._arm_waving():
            return True
        if range_m >= self.far_m:
            seated_head_is_raised = range_m > 2 * self.grid * (self.radar_m - SEATED_HEAD_M)
            return not seated_head_is_raised and any(self._overhead_within(ms) >= self._n(frames) for frames, ms in OVERHEAD) and self._steady_far_away()
        return self._overhead_within(NEAR_BURST[1]) >= self._n(NEAR_BURST[0]) and self._hand_moving()

    def _trim(self, t_ms):
        while self.overhead and t_ms - self.overhead[0] > OVERHEAD_KEPT_MS:
            self.overhead.popleft()
        while self.fast and t_ms - self.fast[0][0] > SUPPORT_MS:
            self.fast.popleft()
        while self.hand_up and t_ms - self.hand_up[0][0] > SUPPORT_MS:
            self.hand_up.popleft()
        while self.seen_up and t_ms - self.seen_up[0] > SUPPORT_MS:
            self.seen_up.popleft()
        while self.body and t_ms - self.body[0][0] > SUPPORT_MS:
            self.body.popleft()
        while self.arm and t_ms - self.arm[0] > ARM[1]:
            self.arm.popleft()
        self.bursts = [burst for burst in self.bursts if t_ms - burst.end_ms <= WINDOW_MS]
        self.runs = [run for run in self.runs if t_ms - run.end_ms <= FLIP_WINDOW_MS]

    def frame(self, motion, track_speed, t_ms, track_z_m=0, where=(0, 0), radar_m=RADAR_M, seated=False, head_m=None,
              floor=False):
        """motion comes from the radar node, or None without a track, track_z_m is the track's height from the radar,
        where is its position from the radar, radar_m how high the radar is, seated whether they are read sitting and
        floor whether on the floor.
        head_m is how high this person's head reads, sitting or standing as they are now, off the floor as radar_m takes it,
        or None while it is not known.
        Returns True on the frame a wave is recognised."""
        self.t_ms = t_ms
        self.radar_m = radar_m
        self.seated = seated
        self.floor = floor
        if motion is None:
            self.reset()
            return False
        if motion["track"] != self.track:
            self.reset()
            self.track = motion["track"]
        if track_speed > WALK_M_S:
            self.quiet_until_ms = t_ms + SETTLE_MS
            self._clear()
            return False
        self.body.append((t_ms, *where))
        lift = motion["top_m"] - track_z_m
        far = math.hypot(*where) >= self.far_m
        real = motion["near"] >= (1 if far else RAISED_POINTS) and motion["top_m"] <= CEILING_M
        if head_m is None:
            up = real and motion["top_m"] + radar_m >= HAND_UP_M
            seated_up = (real and seated and math.hypot(*where) >= SEATED_FROM_M
                         and motion["top_m"] >= max(SEATED_HAND_M - radar_m, SEATED_OVER_RADAR_M))
        else:   # over this person's own head, and never below the fixed line: those were set on someone 1.86 m tall
            line = max(SEATED_HAND_M if seated else HAND_UP_M, head_m + HEAD_CLEAR_M)
            up = real and motion["top_m"] + radar_m >= line
            seated_up = up and seated and math.hypot(*where) >= SEATED_FROM_M
        own = motion.get("node_top_m")   # the node's top, where the caller took a lower one from the cloud near the body
        own_up = (up or seated_up) if own is None else (
            motion["near"] >= (1 if far else RAISED_POINTS) and own <= CEILING_M
            and own + radar_m >= (HAND_UP_M if head_m is None else max(SEATED_HAND_M if seated else HAND_UP_M, head_m + HEAD_CLEAR_M)))
        high = real and lift >= OVERHEAD_M and (up or far)
        self.has_height = self.has_height or bool(motion["near"] and (motion["top_m"] or track_z_m))
        fast = motion["toward"] + motion["away"] and abs(motion["mean_m_s"]) > FAST_M_S
        arm = motion.get("raised", 0) > 0   # a raised hand far off reads 2.6 to 3.5 m up, so the ceiling says nothing here
        # Far off a standing head reads 0.4 m above the track, so raised frames never stop and the next wave never came:
        # on 11/2 a wave at 2.4 m went unseen. A node that counts the arm says itself when the hand has come down.
        hand = (arm or fast) if far and "raised" in motion else (high or fast or arm)
        if hand:
            self.moved_ms = t_ms
        elif self.waiting and t_ms - self.moved_ms >= REARM_MS:
            self.waiting = False
        if not self.waiting:
            if arm and motion.get("raised_moving", 0):
                self.arm.append(t_ms)
            if high:
                self.overhead.append(t_ms)
            if up or seated_up:
                self.hand_up.append((t_ms, motion["top_m"]))
            if own_up:
                self.seen_up.append(t_ms)
            if fast:
                self.fast.append((t_ms, motion["toward"], motion["away"], motion["mean_m_s"]))
                self._stroke(motion["mean_m_s"], t_ms)
                if not high:
                    self._note(motion["mean_m_s"], t_ms)
        self._trim(t_ms)
        cooling = self.last_wave_ms is not None and t_ms - self.last_wave_ms < COOLDOWN_MS
        if t_ms < self.quiet_until_ms or cooling or not self._waving(math.hypot(*where)):
            return False
        self.last_wave_ms = t_ms
        self.moved_ms = t_ms
        self.waiting = True
        self._clear()
        return True
