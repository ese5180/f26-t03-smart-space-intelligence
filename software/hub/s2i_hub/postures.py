"""Standing, sitting or on the floor, read from how high a track is. Pure logic on the frame's own time.

A track's height is measured from the radar, so it takes the height the radar is mounted at to know how far that is off
the floor. Software without elevation reports exactly 0 for every track: such a track has no posture at all, because
guessing "standing" would switch off the care that depends on this.

The numbers come from one labelled recording on 10/31, filmed for the answers: one person, radar 1.46 m up, level.
Sitting on a chair 1 m away read 0.98 to 1.12 m, standing there 1.25 to 1.48, standing 2.4 m away 1.17 to 1.19, and on
the floor 2.2 to 2.8 m away 0.41 to 0.45. Sitting on the floor and lying on it read the same, so the low state is only
"floor". Nobody has yet been measured sitting on a chair 2 m away, where sitting and standing may be harder to separate.
After a walk the height sits low for about 15 s before it settles, so a track that has just walked counts as standing.
Walking is judged by how far the track went. Its reported speed will not do: it reads 0.3 m/s while walking and while
sitting alike, and a track holding still with no points can keep a stale speed for as long as it stays.

Real use that evening was less tidy. Someone at a desk read from 0.65 to 1.2 m, and a single line between postures
changed the answer 207 times in under four hours and once reported them still on the floor. So each boundary has a
margin: a track stays on the side it came from until it is clearly past. That cut the changes to 72 and raised the
labelled recording from 94.6% to 96.4%, but the margins were set on those same two recordings.

Half of those 72 changes had no movement near them: the height had drifted, or the track had twitched. Nobody goes from
sitting to standing without moving, so sitting and standing now only swap with fast points or a walk in the last 15 s.
Going to the floor does not wait for that, because someone can get there with no fast points at all.

Sitting and standing are told apart by the mean of the highest point, not the track. Elevation has no interpolation, so a
reading lands on a grid of r/8. Walking past, the median of that drifts down with distance while the mean holds at 1.22 m
from 1.5 to 3 m, because the noise moves it between two grid lines. A track also stops updating when nothing moves.
The line under standing falls with distance for the same reason. mm-ADL, a public set of 11 people with a radar at 1.53 m,
agrees: mean over median took standing against sitting from 75% to 85% when put on our grid.

The highest point also stops a slumped sitter being called on the floor. Three readings of the track near 0.6 m had their
highest points at 0.84 to 1.05 m, where a person really on the floor had 0.43 m. All of this was chosen on recordings of
one person, and nobody has yet been measured sitting 2 m away.

A fast drop shows in the mean height of the points, not in the track or in Doppler: on mm-ADL at our resolution speed told
a fall from sitting down no better than chance, and a drop of 0.6 m within 1.5 s to below 0.6 m found 74% of falls on
people it had not seen. It also fires on 11% of sitting down and 16% of getting into bed, so it is only ever evidence. A
track that has lost its points keeps its last height for a long time, so a height is not trusted beyond 30 s without them.

Close by, all that was too slow. Someone 186 cm tall at a desk on 11/1 read 1.19 to 1.28 m sitting and 1.4 to 1.6 m
standing, yet sitting down took 8.7 s to show on the labelled recording and over 30 s at worst that day: the line sat on
top of the seated reading, stray points at 2 m held up a 5 s mean, and anyone who had walked was standing for 15 s. The
grid is fine enough there for a short median, which ignores the strays. So within 1.3 m the line is one height, crossed on
2 s of readings going down and 3 s coming up, with fast points in the last 5 s. Replayed, sitting down shows 2.7 s after
being asked on the labelled recording, and within 4.7 s every time at the desk on 11/1. The track's own height was tried
as a second way up and dropped: it stood sitters up, 37 changes in those 14 minutes became 55. All this is fitted to one
tall person. Someone shorter who gets up close by may keep reading as sitting until they walk.

On the max profile of 11/3 (32 height steps, four chirps added up) someone at a desk 0.75 m away who leaned in to reach
for something was stood up for 4 s: their highest point read 1.43 to 1.49 m, the radar's own height, where it reads 1.0 to
1.3 m sitting back. This radar measures height from two rows of antennas, and up close whatever is nearest its own height
pulls the reading there. Standing up puts the head above it now and then. Each time this rule stood someone up on the
labelled recording and at the desk on 11/1, 13% to 43% of the last 3 s of highest points were more than 0.1 m above the
radar; the lean-in had 11%, and three other changes on 11/3 that nobody wrote down had 3% to 8%. So standing up close by
needs 15%. Replayed, the labelled recording and the desk on 11/1 gave the same results as before, and the lean-in stayed
seated. Nobody has been labelled standing up close by on the max profile yet.

Further off it was the same on that profile. Someone sitting on a chair 1.1 to 1.5 m away and raising an arm now and
then was stood up 13 times in 84 s. Their highest point averaged 1.26 to 1.41 m over 5 s with no arm up, on the line or
over it, while standing 1.3 to 2.1 m away it averaged 1.38 to 1.79. What told them apart was the head: more than 0.1 m
above the radar in a median 0 to 3% of frames sitting, at any distance that day, and 27 to 44% standing. So the line
stands someone up only with the head up too, wherever heights land on lines no more than 0.14 m apart (to 2.2 m with
32 height steps; on 16 the far rule is as it was). Frames with an arm up are left out of it, those in which the node
counts arm points or a raised hand is drawn, and if they are most of the frames nothing changes until the arm comes
down: an arm raised high lifted the body's mean with it and slipped past both. The close-by rule also holds until the
track is 0.25 m past its edge, since a sitter's track there wandered across it and the rules took turns. Replayed, that
sitting went from 13 changes to 1 (sitting down), raising an arm high from 2 to 0, and standing in three wave trials
stayed standing throughout.

Calling it the floor when the highest points are low, whatever the track says, would catch a slow slide that leaves the
track up high. It was tried and dropped: seated people showed the same thing, and it gave a false alert in one evening.

Lying on a bed needs a bed area, because height alone cannot tell it from sitting: on mm-ADL a bed read 0.74 m. Inside a
bed area a reading from the floor line to 0.85 m is lying down. No bed has been measured with our radar, and hotel beds
are higher than the sofas in that set.

Far off the grid cannot tell the floor from a chair at all. Readings land on lines r/8 apart below the radar, and the
highest point keeps a sitter off the floor only while it reads above 0.8 m. Mounted at 1.46 m, from 8 x 0.66 = 5.3 m away
even the first line under the radar is lower than that, so a seated head reads like someone on the floor. On 11/2
someone sitting at a desk 5.0 to 5.4 m away read on the floor in 15% of 38 minutes, their highest points at 0.79 m, and
the Hub asked three times whether they were all right and told staff once. The floor was only ever measured out to
2.8 m. So once that line is less than 0.1 m above 0.8 m, from 4.5 m at this height, a track has no posture, as without
elevation, and the long waits look after someone who really is down there. Taking the cut at 3.4 m, where the second
line goes under the floor line, was tried first: someone who walked out through a door 3.9 m away at 19:23 then lost
their standing posture and got an abrupt-stop alert. A track gets its posture back 0.2 m nearer, so that someone
standing at the line does not keep losing it."""
from collections import deque
import math
from statistics import mean, median

from .protocol import by_track, frames_at

STAND, SIT, FLOOR, LIE = "stand", "sit", "floor", "lie"
UPRIGHT = (STAND, SIT)
OFF_THE_FLOOR = (STAND, SIT, LIE)

FLOOR_M = .6             # below this a track is on the floor...
OFF_FLOOR_M = .75        # ...until it is above this
BED_M, OFF_BED_M = .85, .95   # in a bed area, lying down below this, and until above this
SEATED_M = 1.1           # below this it is sitting...
RISEN_M = 1.25           # ...until it is above this
MIN_WINDOW_MS = 1000     # less than this is a reading or two, and one frame can jump a whole elevation step
FORGET_MS = 30_000       # a track back within this is the same person, and keeps what was known about them
SAME_PLACE_M = 1.0       # so is a new track this close to where one ended
WINDOW_MS = 3000        # height is the median of this long, because single frames jump by a whole elevation step
WALKED_M = .8            # going this far within the window is walking
AFTER_WALK_MS = 15_000
TOP_MS, TOP_MIN = 5000, 5   # the highest point is averaged over this long, from at least this many frames with points
FLOOR_TOP_M = .8         # with its highest points above this, a track is not on the floor
SEAT_LINE_M = 1.12       # the highest point is below this when sitting close by
SEAT_STEPS = 1.5         # and the line under standing falls 1.5 elevation steps for each metre away, .1875 m on 16 bins
SEAT_MARGIN = .025       # the margin around it, for each metre away
FAST_NEEDED, FAST_MS = 10, 15_000  # sitting and standing only swap with this many fast points this recently
NEAR_M = 1.3             # closer than this, sitting and standing are read by the line below...
NEAR_BACK_M = .25        # ...until this much further off again
NEAR_LINE_M = 1.33
NEAR_DOWN_M, NEAR_DOWN_MS = .04, 2000   # sitting is this far under the line, over this long
NEAR_UP_M, NEAR_UP_MS = .05, 3000       # standing is this far over it, over this long
NEAR_FAST_MS = 5000      # and both need the fast points this recently
HEAD_ABOVE_M, HEAD_SHARE = .1, .15   # and standing needs the highest point this far above the radar in this share of frames,
HEAD_STEP_M = .14        # close by, and further off where heights land on lines no further apart than this,
ARMLESS_SHARE = .6       # in frames with no arm up, which must be this share of them
WALKING_MS = 2000        # with fast points, a track that walked this recently is on its feet, however low its top reads
SWAP_MS = 2000           # sitting and standing swap at most this often. Nobody does it faster, and the windows behind them differ
CEILING_M = .95          # higher than this above the radar is a reflection
LEVEL_MS = 500           # the height of the points is the median of this long
DROP_M, DROP_MS = .6, 1500   # the points going down this far within this long...
DROP_TO_M = .6           # ...to this low is someone going down
DROP_KEPT_MS = 60_000
HEARD_MS = 30_000        # how long a track's height stands without any points near it
GRID = 8                 # heights land on lines range / GRID apart: 16 elevation bins (radar_cfg.h), 32 and 16 with the tall profile
LINE_MARGIN_M = .1       # no posture once the first line under the radar is less than this above FLOOR_TOP_M...
BACK_M = .2              # ...until the track is this much nearer again
FLOOR_MEASURED_M = 2.8   # but never nearer than the floor has been measured


class Track:
    def __init__(self):
        self.recent = deque()    # (t_ms, height above the floor, x, y)
        self.has_height = False
        self.walked_ms = None
        self.posture = None
        self.swapped_ms = None
        self.last = None         # (t_ms, x, y) when last seen
        self.tops = deque()      # (t_ms, height of the highest point near this track)
        self.armless = deque()   # the same, from frames with no arm up: none counted by the node, no raised hand drawn
        self.near = False        # read by the close-by rule
        self.fast = deque()      # (t_ms, fast points near this track)
        self.has_motion = False
        self.levels = deque()    # (t_ms, mean height of the points near this track)
        self.smooth = deque()    # (t_ms, median of those)
        self.dropped_ms = None
        self.heard_ms = None


class Postures:
    grid = GRID   # the radar's own, which its status says
    rate = 1.0    # frames a second over 10; the counts of frames and fast points were tuned at 10

    def __init__(self):
        self.tracks = {}
        self.t_ms = 0

    def of(self, track):
        """The posture of a track, or None while it is not known."""
        entry = self.tracks.get(track)
        return entry.posture if entry else None

    def below(self, track, height_m):
        """Is this track reading lower than this, on what has been seen lately?"""
        entry = self.tracks.get(track)
        return bool(entry and entry.recent) and median(sample[1] for sample in entry.recent) < height_m

    def dropped(self, track):
        """Did this track's points fall fast, a short while ago?"""
        entry = self.tracks.get(track)
        return bool(entry and entry.dropped_ms is not None and self.t_ms - entry.dropped_ms <= DROP_KEPT_MS)

    def heard(self, track):
        """Is this track's height still worth believing? False once the radar node has gone quiet about it."""
        entry = self.tracks.get(track)
        return not (entry and entry.has_motion) or self.t_ms - entry.heard_ms <= HEARD_MS

    def _on_the_floor(self, entry, height, in_bed):
        if entry.posture == FLOOR and not in_bed:
            return height < OFF_FLOOR_M
        return height < FLOOR_M and not (len(entry.tops) >= frames_at(TOP_MIN, self.rate) and median(top for _, top in entry.tops) > FLOOR_TOP_M)

    def _upright(self, entry, height, radar_height_m):
        """What the track looks to be, by its highest points if there are enough, or else by its own height."""
        if len(entry.tops) < frames_at(TOP_MIN, self.rate):
            return SIT if height < (RISEN_M if entry.posture == SIT else SEATED_M) else STAND
        away = math.hypot(*entry.last[1:])
        line = max(SEAT_LINE_M, radar_height_m - SEAT_STEPS / self.grid * away)
        line += SEAT_MARGIN * away * (1 if entry.posture == SIT else -1)
        if mean(top for _, top in entry.tops) < line:
            return SIT
        fine = away / self.grid <= HEAD_STEP_M
        return SIT if entry.posture == SIT and fine and not self._head_up(entry, entry.last[0], radar_height_m, TOP_MS) else STAND

    def _head_up(self, entry, t_ms, radar_height_m, ms):
        """Has the head shown above the radar in enough of these frames, those with an arm up left out?"""
        tops = [top for seen_ms, top in entry.armless if t_ms - seen_ms <= ms]
        every = sum(t_ms - seen_ms <= ms for seen_ms, _ in entry.tops)
        if len(tops) < max(frames_at(TOP_MIN, self.rate), ARMLESS_SHARE * every):
            return False   # an arm up most of the time: nothing to tell by
        return sum(top > radar_height_m + HEAD_ABOVE_M for top in tops) >= HEAD_SHARE * len(tops)

    def _close_by(self, entry, t_ms, radar_height_m):
        """Stays as it was unless the readings are clear, so a few frames with no points change nothing."""
        if sum(count for seen_ms, count in entry.fast if t_ms - seen_ms <= NEAR_FAST_MS) < frames_at(FAST_NEEDED, self.rate):
            return entry.posture
        if entry.walked_ms is not None and t_ms - entry.walked_ms < WALKING_MS:
            return STAND
        sitting = entry.posture == SIT
        tops = [top for seen_ms, top in entry.tops if t_ms - seen_ms <= (NEAR_UP_MS if sitting else NEAR_DOWN_MS)]
        if len(tops) < frames_at(TOP_MIN, self.rate):
            return entry.posture
        if sitting:
            head = self._head_up(entry, t_ms, radar_height_m, NEAR_UP_MS)
            return STAND if median(tops) > NEAR_LINE_M + NEAR_UP_M and head else SIT
        return SIT if median(tops) < NEAR_LINE_M - NEAR_DOWN_M else STAND

    def _read(self, entry, t_ms, radar_height_m, in_bed):
        if t_ms - entry.recent[0][0] < MIN_WINDOW_MS:
            return entry.posture
        height = median(sample[1] for sample in entry.recent)
        if self._on_the_floor(entry, height, in_bed):
            return FLOOR
        if in_bed and height < (OFF_BED_M if entry.posture == LIE else BED_M):
            return LIE
        away = math.hypot(*entry.last[1:])
        entry.near = away <= NEAR_M or (entry.near and away <= NEAR_M + NEAR_BACK_M)
        if entry.has_motion and entry.posture in UPRIGHT and entry.near:
            return self._close_by(entry, t_ms, radar_height_m)
        walked = entry.walked_ms is not None and t_ms - entry.walked_ms < AFTER_WALK_MS
        wanted = STAND if walked else self._upright(entry, height, radar_height_m)
        moved = sum(count for _, count in entry.fast) >= frames_at(FAST_NEEDED, self.rate) or (entry.walked_ms is not None and t_ms - entry.walked_ms < FAST_MS)
        return entry.posture if entry.has_motion and entry.posture in UPRIGHT and not moved else wanted

    @staticmethod
    def _points(entry, motion, radar_height_m, t_ms, hand_up=False):
        """What the radar node said about the points near this track. It only says for one track at a time."""
        entry.has_motion = True
        if motion["near"]:
            entry.heard_ms = t_ms
            entry.levels.append((t_ms, motion["height_m"] + radar_height_m))
        entry.heard_ms = entry.heard_ms or t_ms
        if motion["near"] and motion["top_m"] <= CEILING_M:
            entry.tops.append((t_ms, motion["top_m"] + radar_height_m))
            if not motion.get("raised", 0) and not hand_up:
                entry.armless.append((t_ms, motion["top_m"] + radar_height_m))
        if motion["toward"] + motion["away"]:
            entry.fast.append((t_ms, motion["toward"] + motion["away"]))

    @staticmethod
    def _went_down(entry, t_ms):
        while entry.levels and t_ms - entry.levels[0][0] > LEVEL_MS:
            entry.levels.popleft()
        if not entry.levels:
            return
        level = median(height for _, height in entry.levels)
        entry.smooth.append((t_ms, level))
        while t_ms - entry.smooth[0][0] > DROP_MS:
            entry.smooth.popleft()
        if level <= DROP_TO_M and max(height for _, height in entry.smooth) - level >= DROP_M:
            entry.dropped_ms = t_ms

    @staticmethod
    def _trim(entry, t_ms):
        while abs(t_ms - entry.recent[0][0]) > WINDOW_MS:   # abs: a clock put back leaves readings from the future
            entry.recent.popleft()
        while entry.tops and abs(t_ms - entry.tops[0][0]) > TOP_MS:
            entry.tops.popleft()
        while entry.armless and abs(t_ms - entry.armless[0][0]) > TOP_MS:
            entry.armless.popleft()
        while entry.fast and abs(t_ms - entry.fast[0][0]) > FAST_MS:
            entry.fast.popleft()

    def _new_track(self, track, x, y, t_ms, seen):
        """Trackers often end a still person's track and begin another on the spot. That is the same person, so the
        new track starts from what was known, and the margin around each boundary carries over."""
        here = set(self.tracks) - seen
        gone = [other for other in here if self.tracks[other].last and self.tracks[other].last[0] < t_ms
                and math.hypot(self.tracks[other].last[1] - x, self.tracks[other].last[2] - y) <= SAME_PLACE_M]
        entry = Track()
        if gone:
            previous = self.tracks.pop(max(gone, key=lambda other: self.tracks[other].last[0]))
            entry.posture, entry.dropped_ms = previous.posture, previous.dropped_ms
        self.tracks[track] = entry
        return entry

    @staticmethod
    def _too_soon(entry, posture, t_ms):
        """Only between sitting and standing: going down must always show at once."""
        return (posture in UPRIGHT and entry.posture in UPRIGHT and entry.swapped_ms is not None
                and abs(t_ms - entry.swapped_ms) < SWAP_MS)

    def frame(self, targets, radar_height_m, t_ms, motion=None, in_bed=lambda track: False, hand_up=lambda track: False):
        """targets are this frame's tracks, motion the radar node's summary of one track or a list with one per track, and
        in_bed(track id) says if a track is in a bed area, and hand_up(track id) if a raised hand is drawn for it. Returns a
        note for each track whose posture changed."""
        self.t_ms = t_ms
        told = by_track(motion)
        notes = []
        reach = max(self.grid * (radar_height_m - FLOOR_TOP_M - LINE_MARGIN_M), FLOOR_MEASURED_M)
        seen = {target["id"] for target in targets}
        for target in targets:
            track = target["id"]
            x, y = target.get("x_mm", 0) / 1000, target.get("y_mm", 0) / 1000
            entry = self.tracks.get(track) or self._new_track(track, x, y, t_ms, seen)
            entry.last = (t_ms, x, y)
            z_m = target.get("z_mm", 0) / 1000
            entry.has_height = entry.has_height or z_m != 0
            if not entry.has_height:
                continue
            entry.recent.append((t_ms, z_m + radar_height_m, x, y))
            if track in told:
                self._points(entry, told[track], radar_height_m, t_ms, hand_up(track))
                self._went_down(entry, t_ms)
            elif entry.has_motion and told:
                entry.heard_ms = t_ms  # it spoke of someone else, so this says nothing about this track
            self._trim(entry, t_ms)
            if math.hypot(x - entry.recent[0][2], y - entry.recent[0][3]) >= WALKED_M:
                entry.walked_ms = t_ms
            far = math.hypot(x, y) > reach - (BACK_M if entry.posture is None else 0)
            posture = None if far else self._read(entry, t_ms, radar_height_m, in_bed(track))
            if posture != entry.posture and not self._too_soon(entry, posture, t_ms):
                if entry.posture is not None and posture is not None:
                    notes.append(("posture.changed", {"track": track, "posture": posture, "was": entry.posture}))
                entry.posture = posture
                entry.swapped_ms = t_ms
        self.tracks = {track: entry for track, entry in self.tracks.items() if entry.last and t_ms - entry.last[0] <= FORGET_MS}
        return notes
