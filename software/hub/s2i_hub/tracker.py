"""Our own tracking of people, from the radar's point cloud, in place of the tracker on the radar chip (TI gtrack).

The chip's tracker holds tracks on reflections and on places people have left, and with several people it often has
one track too few: with three people in a classroom on 11/11 it gave three tracks in 79% of frames, and people.py can
only choose among the tracks it is given. Every frame's points reach the Hub whole (kind 7: 99.5% to 99.9% of frames
from 11/4 on, at home and in class), and they are the same points the radar node sums up for each track: worked out
again from kind 7, its summaries agreed in 99.8% to 99.97% of tracks. So people can be followed here from the points.

What a person looks like in those points (camera-labelled frames of 11/5 and 11/10, one person 0.6 to 3.3 m away): a
median of 6 to 8 points a frame within 0.5 m of them, none in 0.4% to 6% of frames close by and up to a quarter of the
frames past 2.5 m; 60% to 75% of them still (the radar's minor-motion pass, speed 0); spread 0.08 m across the beam
and 0.13 to 0.18 m along it at the median. Points away from anyone: none in most frames, two in one frame in ten.

So each track is a person's place with a constant-velocity Kalman filter on each floor axis. Every point within
GATE_M of a track's predicted place is that person's (the nearest track's when several reach it), and the middle of
them is the measurement, less sure the fewer they are. A person keeping still gives still points, and those hold
their place: the chip's tracker moves a track only with moving points, so a still person's track froze or slid onto a
reflection a metre off (people.py, Steady). Points no track takes are gathered over BIRTH_MS; a tight group of them
that recurs frame after frame, with some of them moving, is a new person: people come into a room walking. A track is
shown once it has had points in enough frames (CONFIRM_HITS of the last CONFIRM_FRAMES), and is let go once it has had
none for as long as what it was last doing allows: moments when walking (people leave), much longer when still (a
still person can give no points for a while).

Someone who goes down to the floor is kept there. In class on 11/11 and 11/18, once someone lay still with others
standing 0.85 m away, the radar gave them almost no points (0.3 to 0.4 low points a frame, against 1.9 to 3.6 lying
alone), while the chip's track was hidden as empty (people.py) or slid onto a neighbour within 5 to 10 s. So a track
the Hub's posture rules read on the floor (the caller says which: frame's floor) stays where it went down, held still,
with or without points, until those rules read it up again or DOWN_KEEP_MS pass; further than DOWN_OWN_M from it only
low points can be its, so a neighbour's body cannot take it away; it is never one body with an upright track; and once
a track begun beside it since walks off, they got up a step away and it goes. Whether someone is on the floor is the
posture rules' to say, from the highest points and the body's still points: judged here from the track's height
alone (v5 to v8), people sitting low were taken for down, held, and a second track grew beside them. Each track's
summary (the node's motions) is of
the points it took, not of everything within NEAR_M: the posture rules read a neighbour's head 0.85 m away as the
highest point of someone lying, and so never called them on the floor.

Nothing in the Hub uses it yet: it is scored offline against the radar's tracks first, and only shown people once the
results say so and the user agrees.
"""
import math

GATE_M = .6               # a point this far from where a track is expected can still be its person's
YOUNG_FRAMES = 10         # a track with points in fewer frames than this goes as a walker's does when they stop: kept
                          # longer, as someone keeping still, such tracks were left in empty rooms (14 recordings: shown
                          # with nobody in the picture 3.55% of the frames, 3.42% this way; nothing else changed)
BIRTH_MS = 1200           # unclaimed points are gathered this long to find someone new
BIRTH_EPS_M = .4          # points this close together are one body
BIRTH_POINTS = 8          # a new person: this many points over BIRTH_MS...
BIRTH_FRAMES = 4          # ...in this many frames...
BIRTH_MOVING = 2          # ...this many of them moving
STILL_BIRTH_MS = 3000     # or someone still: points over this long...
STILL_BIRTH_FRAMES = 20   # (once there have been this many frames to go by)
STILL_BIRTH_SHARE = .7    # ...in this share of the frames...
STILL_BIRTH_RATE = 2.5    # ...this many a frame, weighted (a person keeping still 0.6 to 3 m off: 2.4 to 5.5 a frame at the
                          # 5th percentile over 5 s, 6 to 8 at the median; the spot by the door on 11/5 about 0.4)
NEAR_BIRTH_M = 2.0        # beside someone, a new group has to go somewhere to be a person: a raised or waving arm makes a
TRAVEL_M = .3             # group of moving points of its own that stays put (its middle moves less than this in BIRTH_MS)
COLD_MS = 60_000          # for this long after the first frame anyone still is taken in; later only far from others
LYING_M, LYING_REACH_M = .6, 1.6   # lying down one body is as long as the person (people.py LYING_M, LYING_MM)
BIRTH_APART_M = 1.0       # and no nearer than this to a track already there: one body's points reach this far (v0, at
                          # 0.7 m, split one person at a desk into two tracks 0.37 to 0.9 m apart)
MIRROR_DEG = 15           # a group this close in bearing to someone shown...
MIRROR_RATIO = (1.6, 3.6) # ...this many times as far off...
MIRROR_SHARE = .5         # ...with fewer points than this share of theirs over BIRTH_MS is their reflection off a wall
                          # behind the radar (people.py _mirrored: 6% of their points at the median, 37% at the 90th)
CONFIRM_FRAMES, CONFIRM_HITS = 12, 7   # shown once points came in this many of the last frames
WALK_LOST_MS = 2500       # a track last seen moving goes after this long with no points...
STILL_LOST_MS = 60_000    # ...one last seen still after this long, if its points were a person's
TENTATIVE_LOST_MS = 600   # one never shown, after this
MOVING_M_S = .3           # faster than this a track is moving
MOVING_MS = 1000          # a track is moving while it has had fast points this recently
ACCEL_M_S2 = 1.5          # how fast a person's speed can change (the filter's process noise)
NEW_SD_M = .3             # how sure a new track is of its place
POINT_SD_M = .18          # one point's place about its person's middle
MIN_SD_M = .05
STILL_HOLD = .9           # with no points a track's speed fades by this much a frame: people stop
MERGE_M, MERGE_MS = .35, 1000   # two tracks this close this long are one person...
MERGE_ALONG_M, MERGE_ACROSS_M = .65, .3   # ...and so are two one behind the other along the beam: one body's points spread
                          # along it (sitting at a desk 0.75 m off, v1 held a second track 0.4 to 0.5 m behind for 33 s)
KEEP_RATE = .6            # a still track lives on points: this many a frame, on average over KEEP_S...
KEEP_S = 3.0
WEAK_SNR_DB = 14          # (a point fainter than this counts half)
LEVEL_M, LEVEL_FROM_M = .03, 2.0   # (and one at the radar's own height this far off counts a third: on 11/5 the spot by
                          # the door that held a track after the person left gave 1 point a frame, half of them there,
                          # 15.8 dB at the median, where a person 2.5 m off gave 5.5 to 9 at 20 to 25 dB)
STILL_FAINT_MS = 30_000   # ...and one with fewer than that goes after this long
FAR_FROM_M = 2.5          # further off, people give fewer points: both rates fall with the cube of the range, and a
FAR_WALK_LOST_MS = 15_000 # walker's track waits that much longer for points, at most this long,
FAR_WALK_BEARING_DEG = 55 # and only this far either side of straight ahead (the view is 70)
RULES_LOW_M = .17         # heights as the Hub's posture rules take them, the radar this much lower (state.py)
UPRIGHT_M = .9            # someone held down on the floor was once this high with points: on the morning of 11/10, with
                          # the room empty, two tracks born low and still 3.6 and 4.2 m off were read on the floor, held
                          # for 5 and 10 minutes, and asked and told about
DOWN_KEEP_MS = 600_000    # someone down is kept this long without points (the Hub asks at 20 to 40 s, alerts at 60 to
                          # 120, and keeps watching where a lost one was)
                          # Held still where they went down: a lying body's points spread along it, the Hub's care timer
                          # starts again when a track moves 0.45 m (care.STILL_M; v5 let it wander and asked 35 s late in
                          # a fall drill), and a neighbour's legs pulled it over to them in v7
DOWN_OWN_M = .6           # points this close to someone down can be theirs however high (getting up beside where the
                          # middle of the lying body was), the nearest track's as always; someone standing beside them is
                          # further off (0.85 m in class), and at 0.9 m (v6) took the track of someone lying down...
DOWN_POINT_M = .5         # ...further off, only points under this height (a lying body's; standing legs reach 0.9 m)...
DOWN_REACH_M = .9         # ...up to this far
WALKED_OFF_M = .8         # someone got up and walked off: a track begun beside them got this much further from them
DOWN_SETTLE_MS = 10_000   # and nobody new is begun beside someone this soon after they went down
DESCENT_WINDOW_MS, DESCENT_DROP_M = 1000, .25   # going down: the height fell this much within this long,
FAST_LOW_M = .9           # or its fast points are this low on average (a waving arm's are over the head or shoulder),
FAST_SHARE = .5           # and this share of its points are fast
RANGE_MIN_M = .15         # nearer the radar is its own clutter
RANGE_M = 4.0             # the radar sees this far (rangeSelCfg 0.1 4.0, the near-tall profile; 11/10, every point within
                          # 3.98 m): nobody is further, and a track its filter carries on past it is held at the edge,
                          # where its person stopped or went out. On 11/10 a track walked out of the far door went on to
                          # 4.55 m; on 11/18 at 16:13 one walked to the far spot, 3.93 m off, went on to 4.46 m, and came
                          # back with its person's points 10 s later (ended there, she was not shown for 20 s). Held at
                          # the edge, it is as sure of the place as of a new track's and has no speed: on 11/10 at 12:08 a
                          # track held there, ever less sure, took a stray point 1.7 m in, read on the floor and asked about
STATIC_BOX = (-3.0, 3.0, .5, 7.5)   # x from, to, y from, to (m): outside it the chip keeps nobody still (staticBoundaryBox);
                          # ours waits for points there only as long as for a walker. On 11/10, 2519 frames with nobody in
                          # the picture showed someone beside the radar, where people walked out past it
CEILING_M = .95           # higher than this above the radar is a reflection (postures.CEILING_M)
FLOOR_BELOW_M = .3        # lower than this under the floor is a reflection too
ARM_ABOVE_M, ARM_MOVING_M_S, FAST_M_S, NEAR_M = .7, .1, .3, .8   # the radar node's summary (ti_frame.c)
MAX_ID = 250              # track numbers stay clear of the node's summary entries (protocol.MOTION_IDS)


class Axis:
    """One floor axis of a constant-velocity Kalman filter: place p, speed v, and their covariance."""

    def __init__(self, p):
        self.p, self.v = p, 0.0
        self.pp, self.pv, self.vv = NEW_SD_M ** 2, 0.0, 1.0

    def predict(self, dt):
        q = ACCEL_M_S2 ** 2
        self.p += self.v * dt
        pp = self.pp + 2 * dt * self.pv + dt * dt * self.vv + q * dt ** 4 / 4
        pv = self.pv + dt * self.vv + q * dt ** 3 / 2
        vv = self.vv + q * dt * dt
        self.pp, self.pv, self.vv = pp, pv, vv

    def update(self, z, r):
        s = self.pp + r
        kp, kv = self.pp / s, self.pv / s
        e = z - self.p
        self.p += kp * e
        self.v += kv * e
        self.pp, self.pv, self.vv = (1 - kp) * self.pp, (1 - kp) * self.pv, self.vv - kv * self.pv


class Track:
    def __init__(self, number, x, y, z, t_ms):
        self.id = number
        self.ax, self.ay = Axis(x), Axis(y)
        self.z = z                 # height of its points from the radar, m (as the chip's tracks give z)
        self.born_ms = self.seen_ms = self.t_ms = t_ms
        self.hits = []             # 1 or 0 for each of the last CONFIRM_FRAMES frames
        self.confirmed = False
        self.moving = True         # people come in walking
        self.fast_ms = None        # when it last had fast points
        self.heights = []          # (t_ms, z) over DESCENT_WINDOW_MS
        self.at_edge = False       # held at the edge of the radar's range (RANGE_M) since its points stopped
        self.walk_from = (x, y)    # where it began, for 'walked'
        self.walked_ms = None
        self.close_ms = {}         # other track: since when the two have been within MERGE_M
        self.counts = []           # (t_ms, points it took) over BIRTH_MS
        self.rate = 3.0            # its points a frame, weighted (KEEP_RATE), smoothed over KEEP_S
        self.faint_ms = None       # since when that has been under KEEP_RATE
        self.down_ms = None        # since when the Hub has read it on the floor, or None
        self.upright = False       # seen upright with points (UPRIGHT_M): only someone who was up can go down
        self.mine = []             # the points it took this frame, as the protocol lists them
        self.frames_seen = 0       # frames it has had points in

    @property
    def x(self):
        return self.ax.p

    @property
    def y(self):
        return self.ay.p

    def speed(self):
        return math.hypot(self.ax.v, self.ay.v)

    def predict(self, t_ms):
        dt = max(0.0, (t_ms - self.t_ms) / 1000)
        self.t_ms = t_ms
        self.ax.predict(dt)
        self.ay.predict(dt)

    def recent_points(self, t_ms):
        return sum(n for t, n in self.counts if t_ms - t <= BIRTH_MS)

    def spread(self):
        return math.sqrt(max(self.ax.pp, self.ay.pp))


def _nearness(x, y):
    """How many of a near person's points one this far off gives: as many to FAR_FROM_M, then falling as the cube of the
    range. In class on 11/18 someone sitting 3.9 m off, at the edge of the radar's 4 m, gave 1 to 3 points a frame for
    everyone in view, and was neither kept nor found again while the chip's tracker held them. With the square, one
    point a frame there was just short of a still person's."""
    r = math.hypot(x, y)
    return 1.0 if r <= FAR_FROM_M else (FAR_FROM_M / r) ** 3


def _middle(members):
    return sum(m[1] for m in members) / len(members), sum(m[2] for m in members) / len(members)


def _keeps_still(x, y):
    """inside the chip's staticBoundaryBox"""
    return STATIC_BOX[0] <= x <= STATIC_BOX[1] and STATIC_BOX[2] <= y <= STATIC_BOX[3]


def _usable(point, radar_h):
    x, y, z = point[0] / 1000, point[1] / 1000, point[2] / 1000
    return y > 0 and math.hypot(x, y) >= RANGE_MIN_M and z <= CEILING_M and z + radar_h >= -FLOOR_BELOW_M   # (behind it: a reflection)


def _weight(p):
    """How much one point (as the protocol lists it) says a person is there."""
    w = .5 if p[4] / 4 < WEAK_SNR_DB else 1.0
    if abs(p[2]) / 1000 < LEVEL_M and math.hypot(p[0], p[1]) / 1000 >= LEVEL_FROM_M:
        w /= 3
    return w


def summarise(target, points):
    """The radar node's summary of the points near one track (firmware/radar_node/src/ti_frame.c, summarise_track), so
    the posture and wave rules tuned on it read our tracks the same way."""
    tx, ty = target["x_mm"] / 1000, target["y_mm"] / 1000
    near = [(p[2] / 1000, p[3] / 1000) for p in points if (p[0] / 1000 - tx) ** 2 + (p[1] / 1000 - ty) ** 2 < NEAR_M ** 2]
    out = {"track": target["id"], "near": 0, "toward": 0, "away": 0, "mean_m_s": 0.0, "height_m": 0.0, "top_m": 0.0,
           "raised": 0, "raised_moving": 0}
    if not near:
        return out
    fast = [v for _, v in near if abs(v) > FAST_M_S]
    height = sum(z for z, _ in near) / len(near)
    arm = [v for z, v in near if z >= height + ARM_ABOVE_M]
    out.update(near=min(len(near), 255), toward=sum(v < 0 for v in fast), away=sum(v > 0 for v in fast),
               mean_m_s=round(sum(fast) / len(fast), 3) if fast else 0.0, height_m=round(height, 3),
               top_m=round(max(z for z, _ in near), 3), raised=len(arm), raised_moving=sum(abs(v) > ARM_MOVING_M_S for v in arm))
    return out


class Tracker:
    def __init__(self, radar_height_m=1.63):
        self.radar_h = radar_height_m
        self.tracks = []
        self.pool = []             # (t_ms, x, y, z m, speed m/s, weight) of points no track took, over STILL_BIRTH_MS
        self.next_id = 0
        self.t_ms = None
        self.first_ms = None

    def _number(self):
        used = {t.id for t in self.tracks}
        while self.next_id in used:
            self.next_id = (self.next_id + 1) % (MAX_ID + 1)
        number = self.next_id
        self.next_id = (self.next_id + 1) % (MAX_ID + 1)
        return number

    def frame(self, t_ms, points, floor=()):
        """points: the frame's cloud as the protocol lists it ([x, y, z mm, speed mm/s, snr], radar coordinates); floor:
        the tracks the Hub's posture rules read on the floor now. Returns the people shown, as the radar's tracks are
        given (id, x_mm, y_mm, z_mm, vx_mm_s, vy_mm_s, vz_mm_s), and the node's summary of each (motions), nearest first."""
        for track in self.tracks:
            # (a floor reading on a track as high as someone upright is not of it: a walker just given the number of
            # someone down who got up, _got_up, keeps the floor the Hub read for them until it reads them again)
            if track.id in floor and track.upright and (track.down_ms is not None or track.z + self.radar_h - RULES_LOW_M < UPRIGHT_M):
                track.down_ms = track.down_ms or t_ms
            else:
                track.down_ms = None
        self.t_ms = t_ms
        self.first_ms = t_ms if self.first_ms is None else self.first_ms
        pts = [(p[0] / 1000, p[1] / 1000, p[2] / 1000, p[3] / 1000, _weight(p), p) for p in points if _usable(p, self.radar_h)]
        for track in self.tracks:
            track.predict(t_ms)
            r = math.hypot(track.x, track.y)
            if r > RANGE_M:
                track.ax.p, track.ay.p = track.x / r * RANGE_M, track.y / r * RANGE_M
                track.at_edge = True
            if track.at_edge:   # until its points come back
                for axis in (track.ax, track.ay):
                    axis.v = axis.pv = axis.vv = 0.0
                    axis.pp = min(axis.pp, NEW_SD_M ** 2)
        owned = self._associate(pts)
        for track, mine in zip(self.tracks, owned):
            self._update(track, mine, t_ms)
        claimed = {id(p) for mine in owned for p in mine}
        self.pool += [(t_ms, *p[:5]) for p in pts if id(p) not in claimed]
        self.pool = [p for p in self.pool if t_ms - p[0] <= STILL_BIRTH_MS]
        self._births(t_ms)
        self._merge(t_ms)
        self._got_up(t_ms)
        self.tracks = [t for t in self.tracks if not self._lost(t, t_ms)]
        shown = {t.id: t for t in self.tracks if t.confirmed}
        targets = [{"id": t.id, "x_mm": round(t.x * 1000), "y_mm": round(t.y * 1000), "z_mm": round(t.z * 1000),
                    **self._speed(t), "vz_mm_s": 0} for t in shown.values()]
        targets.sort(key=lambda t: math.hypot(t["x_mm"], t["y_mm"]))
        return targets, [summarise(t, shown[t["id"]].mine) for t in targets]

    def _speed(self, track):
        """The speed given for a track: the filter's, but no slower than the radar's own reading of its fast points this
        frame. The Hub's care sees a fall in a speed of 1.4 m/s or more that stops within 1.5 s (care.HARD_STOP_M_S), as
        the chip's tracks give it; the filter, made to follow people walking, never got there, and on 11/18 at 17:25 and
        in a drill on 11/4 a fall was asked about 17 and 2 s late."""
        vx, vy = track.ax.v, track.ay.v
        moving = [p for p in track.mine if abs(p[3]) / 1000 > FAST_M_S]   # (the protocol's points: mm and mm/s)
        fast = [abs(p[3]) / 1000 for p in moving]
        # only going down: a waving arm gives fast points too, high up, and the Hub's wave reading takes a track this fast
        # for someone walking (v20 saw none of 23 waves). Going down: the height fell, or the fast points are low, as a
        # falling body's are (the height of a track with a fall's points spread about lags behind)
        descending = bool(track.heights) and max(z for _, z in track.heights) - track.z >= DESCENT_DROP_M
        low = bool(moving) and sum(p[2] for p in moving) / len(moving) / 1000 + self.radar_h - RULES_LOW_M < FAST_LOW_M
        # and the body, not an arm: most of its points fast, as falling (an arm waving sitting down is low as well, and
        # in v21 three in five waves sitting were lost)
        whole = bool(track.mine) and len(fast) >= FAST_SHARE * len(track.mine)
        # (down already, a wave from the floor is a wave; and a fall is told by how soon someone standing is on the
        # floor, care.fall_within_s, not by a speed: the speeds of falls and everyday moves overlap)
        if fast and whole and (descending or low) and track.down_ms is None:
            radial = sum(fast) / len(fast)
            v = math.hypot(vx, vy)
            if v < radial:
                if v > 1e-6:
                    vx, vy = vx / v * radial, vy / v * radial
                else:
                    r = math.hypot(track.x, track.y) or 1.0
                    vx, vy = track.x / r * radial, track.y / r * radial
        return {"vx_mm_s": round(vx * 1000), "vy_mm_s": round(vy * 1000)}

    def _got_up(self, t_ms):
        """Someone down who got up a step from where the track holds them, and walked off under a track of their own
        begun beside it since, is not down there any more: the walker is them, and takes their number, so the Hub sees
        them up and walking, not gone (11/11 16:23, someone crouching read on the floor got up and walked off; with
        their track ended, care kept the floor watch of someone lost and told staff a minute on). Off, not to: on 11/4
        someone waving on the floor drew a track begun 1.2 m away onto them, and taking that walk for theirs left them
        unshown for 12 s."""
        walkers = [t for t in self.tracks if t.confirmed and t.down_ms is None and t.walked_ms is not None]
        for down in [t for t in self.tracks if t.down_ms is not None]:
            for w in walkers:
                began = math.hypot(w.walk_from[0] - down.x, w.walk_from[1] - down.y)
                now = math.hypot(w.x - down.x, w.y - down.y)
                if w.born_ms > down.down_ms and began <= LYING_REACH_M and now - began >= WALKED_OFF_M:
                    self.tracks.remove(down)
                    for t in self.tracks:
                        t.close_ms.pop(w.id, None)
                        t.close_ms.pop(down.id, None)
                    w.close_ms = {}
                    w.id = down.id
                    walkers.remove(w)
                    break

    def walked(self, number):
        """When this track first walked 0.8 m from where it began, or None (People.walked)."""
        return next((t.walked_ms for t in self.tracks if t.id == number), None)

    def _associate(self, pts):
        owned = [[] for _ in self.tracks]
        for p in pts:
            best, best_d, low = None, None, p[2] + self.radar_h - RULES_LOW_M < DOWN_POINT_M
            for i, t in enumerate(self.tracks):
                d = math.hypot(p[0] - t.x, p[1] - t.y)
                down = t.down_ms is not None
                if down:   # someone on the floor takes low points near them, or any right on them
                    reach = DOWN_REACH_M if low else DOWN_OWN_M
                else:
                    reach = GATE_M + 2 * t.spread()
                if d > reach:
                    continue
                # low points within their reach are theirs before anyone upright's: on 11/4 a stray track drawn by a
                # fall's points onto someone down was taken for them a moment, and the Hub asked 2.4 s late
                first = down and low
                taken_first = best is not None and self.tracks[best].down_ms is not None and low
                if best is None or (first and not taken_first) or (first == taken_first and d < best_d):
                    best, best_d = i, d
            if best is not None:
                owned[best].append(p)
        return owned

    def _update(self, track, mine, t_ms):
        track.mine = [p[5] for p in mine]
        track.hits = (track.hits + [1 if mine else 0])[-CONFIRM_FRAMES:]
        track.counts = [c for c in track.counts if t_ms - c[0] <= BIRTH_MS] + [(t_ms, len(mine))]
        weight = sum(p[4] for p in mine)
        track.rate += min(1.0, .08 / KEEP_S) * (weight - track.rate)
        if track.rate >= KEEP_RATE * _nearness(track.x, track.y):
            track.faint_ms = None
        elif track.faint_ms is None:
            track.faint_ms = t_ms
        if mine:
            track.at_edge = False
            n = len(mine)
            mx, my = sum(p[0] for p in mine) / n, sum(p[1] for p in mine) / n
            if track.down_ms is None:
                r = max(MIN_SD_M, POINT_SD_M / math.sqrt(n)) ** 2
                track.ax.update(mx, r)
                track.ay.update(my, r)
            track.z = .8 * track.z + .2 * sum(p[2] for p in mine) / n
            track.frames_seen += 1
            track.heights = [h for h in track.heights if t_ms - h[0] <= DESCENT_WINDOW_MS] + [(t_ms, track.z)]
            track.seen_ms = t_ms
            if any(abs(p[3]) > FAST_M_S for p in mine):
                track.fast_ms = t_ms
            # moving is the radar's own word, fast points: a sitter's points spread 0.9 m across, their middle jumped
            # about, and the filter's speed for them reached 0.9 m/s, so the track coasted 1.5 m onto the person sitting
            # beside them (11/18 t2-sit). Keeping still, a track's speed is nothing.
            track.moving = track.fast_ms is not None and t_ms - track.fast_ms <= MOVING_MS
            if not track.moving:
                track.ax.v = track.ay.v = 0.0
            if track.down_ms is not None:
                track.ax.v = track.ay.v = 0.0
            track.upright = track.upright or track.z + self.radar_h - RULES_LOW_M > UPRIGHT_M
        elif track.down_ms is not None:
            track.ax.v = track.ay.v = 0.0
        else:
            track.ax.v *= STILL_HOLD
            track.ay.v *= STILL_HOLD
        if not track.confirmed and sum(track.hits) >= CONFIRM_HITS:
            track.confirmed = True
        if track.walked_ms is None and math.hypot(track.x - track.walk_from[0], track.y - track.walk_from[1]) >= .8:
            track.walked_ms = t_ms

    def _groups(self):
        """The pool's points in groups no further than BIRTH_EPS_M apart, point to point (a grid keeps it quick)."""
        cell = {}
        for k, p in enumerate(self.pool):
            cell.setdefault((math.floor(p[1] / BIRTH_EPS_M), math.floor(p[2] / BIRTH_EPS_M)), []).append(k)
        seen, groups = set(), []
        for k in range(len(self.pool)):
            if k in seen:
                continue
            seen.add(k)
            group, frontier = [k], [k]
            while frontier:
                j = frontier.pop()
                cx, cy = math.floor(self.pool[j][1] / BIRTH_EPS_M), math.floor(self.pool[j][2] / BIRTH_EPS_M)
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        for m in cell.get((cx + dx, cy + dy), ()):
                            if m not in seen and math.hypot(self.pool[j][1] - self.pool[m][1], self.pool[j][2] - self.pool[m][2]) <= BIRTH_EPS_M:
                                seen.add(m)
                                group.append(m)
                                frontier.append(m)
            groups.append(group)
        return groups

    def _births(self, t_ms):
        """New people from the points no track took: a group recurring over BIRTH_MS with some of them moving (people come
        in walking), or, for someone already there and keeping still (the Hub starting, a person the radar lost), a group
        with as many points as a still person gives, frame after frame, over STILL_BIRTH_MS."""
        frames_now = len({p[0] for p in self.pool if t_ms - p[0] <= STILL_BIRTH_MS})
        for group in self._groups():
            members = [self.pool[k] for k in group]
            recent = [m for m in members if t_ms - m[0] <= BIRTH_MS]
            moving = sum(abs(m[4]) > FAST_M_S for m in recent)
            walking = len(recent) >= BIRTH_POINTS and len({m[0] for m in recent}) >= BIRTH_FRAMES and moving >= BIRTH_MOVING
            still = (frames_now >= STILL_BIRTH_FRAMES and len({m[0] for m in members}) >= STILL_BIRTH_SHARE * frames_now
                     and sum(m[5] for m in members) >= STILL_BIRTH_RATE * frames_now * _nearness(*_middle(members)))
            if not (walking or still):
                continue
            latest = [m for m in members if t_ms - m[0] <= 400] or members
            x = sum(m[1] for m in latest) / len(latest)
            y = sum(m[2] for m in latest) / len(latest)
            beside = any(t.confirmed and math.hypot(x - t.x, y - t.y) < NEAR_BIRTH_M for t in self.tracks)
            if beside and not self._travelled(recent):
                walking = False
            if beside and t_ms - self.first_ms > COLD_MS:
                still = False
            if not _keeps_still(x, y):
                still = False
            if not (walking or still):
                continue
            upright = sum(m[3] for m in members) / len(members) + self.radar_h - RULES_LOW_M >= UPRIGHT_M
            # beside someone down only someone up and walking is new (they got up a step away): on 11/18 at 17:25 the
            # arms of someone falling made two tracks beside them, the falling points were shared out, and the fall
            # was not seen as one
            # nor in the first seconds after they went down: on 11/4 in a fall drill the body flung points up beside them,
            # a track began there, the person's was taken for part of it a moment, and the Hub asked 2.4 s late
            if any(math.hypot(x - t.x, y - t.y) < BIRTH_APART_M for t in self.tracks
                   if not (walking and upright and t.down_ms is not None and t_ms - t.down_ms >= DOWN_SETTLE_MS)):
                continue
            if self._mirrored(x, y, len(recent), t_ms):
                continue
            z = sum(m[3] for m in members) / len(members)
            track = Track(self._number(), x, y, z, t_ms)
            track.moving = walking
            self.tracks.append(track)
            taken = set(group)
            self.pool = [p for k, p in enumerate(self.pool) if k not in taken]
            return self._births(t_ms)   # the pool changed; look again

    @staticmethod
    def _travelled(points):
        """Has a group of points moved on over BIRTH_MS (its first third against its last), as a person walking does?"""
        times = sorted({p[0] for p in points})
        if len(times) < 3:
            return False
        a, b = times[len(times) // 3], times[2 * len(times) // 3]
        first = [p for p in points if p[0] <= a]
        last = [p for p in points if p[0] >= b]
        fx, fy = sum(p[1] for p in first) / len(first), sum(p[2] for p in first) / len(first)
        lx, ly = sum(p[1] for p in last) / len(last), sum(p[2] for p in last) / len(last)
        return math.hypot(lx - fx, ly - fy) >= TRAVEL_M

    def _mirrored(self, x, y, count, t_ms):
        """Is a group of points at (x, y) someone's reflection: behind a person shown, in their bearing, and fainter?"""
        r = math.hypot(x, y)
        bearing = math.degrees(math.atan2(x, y))
        for t in self.tracks:
            if not t.confirmed:
                continue
            rt = math.hypot(t.x, t.y)
            turn = abs((bearing - math.degrees(math.atan2(t.x, t.y)) + 180) % 360 - 180)
            if rt > 0 and MIRROR_RATIO[0] <= r / rt <= MIRROR_RATIO[1] and turn <= MIRROR_DEG and count < MIRROR_SHARE * t.recent_points(t_ms):
                return True
        return False

    def _one_body(self, a, b):
        d = math.hypot(a.x - b.x, a.y - b.y)
        if d <= MERGE_M:
            return True
        down = a.down_ms is not None or b.down_ms is not None
        if down:
            if max(a.z, b.z) + self.radar_h - RULES_LOW_M >= LYING_M:   # (heights as the posture rules take them)
                return False   # someone on the floor beside someone upright are two
            if d <= LYING_REACH_M:
                return True    # a second low track on someone fallen, never seen upright and so never held down itself, was
                               # asked and told about as well (11/18 17:25)
        elif d <= LYING_REACH_M and max(a.z, b.z) + self.radar_h < LYING_M:
            return True        # both low: one body lying (people sitting low read low too as the posture rules take height:
                               # two sitting 1.5 m apart on 11/18 were made one when this was taken that way, v20)
        mx, my = (a.x + b.x) / 2, (a.y + b.y) / 2
        r = math.hypot(mx, my)
        if r <= 0:
            return False
        ux, uy = mx / r, my / r
        along = abs((a.x - b.x) * ux + (a.y - b.y) * uy)
        across = abs((a.x - b.x) * -uy + (a.y - b.y) * ux)
        return along <= MERGE_ALONG_M and across <= MERGE_ACROSS_M

    def _merge(self, t_ms):
        gone = set()
        for i, a in enumerate(self.tracks):
            for b in self.tracks[i + 1:]:
                if id(a) in gone or id(b) in gone:
                    continue
                if self._one_body(a, b):
                    since = a.close_ms.setdefault(b.id, t_ms)
                    if t_ms - since >= MERGE_MS:
                        older, younger = (a, b) if a.born_ms <= b.born_ms else (b, a)
                        if younger.down_ms is not None and older.down_ms is None:
                            older, younger = younger, older   # whoever is on the floor stays
                        gone.add(id(younger))
                        older.confirmed = older.confirmed or younger.confirmed
                else:
                    a.close_ms.pop(b.id, None)
        self.tracks = [t for t in self.tracks if id(t) not in gone]

    @staticmethod
    def _lost(track, t_ms):
        quiet = t_ms - track.seen_ms
        if not track.confirmed:
            return quiet > TENTATIVE_LOST_MS
        if track.down_ms is not None:
            return quiet > DOWN_KEEP_MS
        if track.frames_seen < YOUNG_FRAMES:   # begun on a few frames of points, and quiet since
            return quiet > WALK_LOST_MS
        if not track.moving and not _keeps_still(track.x, track.y):
            return quiet > WALK_LOST_MS
        if track.moving:
            wait = WALK_LOST_MS
            if abs(math.degrees(math.atan2(track.x, track.y))) <= FAR_WALK_BEARING_DEG:
                # far off, well inside the view: walking to a seat 3.9 m off on 11/18, the points stopped there longer
                # than 2.5 s, and the track went with its person sitting there. Not at the sides, where people walk out
                wait = min(WALK_LOST_MS / _nearness(track.x, track.y), FAR_WALK_LOST_MS)
            return quiet > wait
        return quiet > STILL_LOST_MS or (track.faint_ms is not None and t_ms - track.faint_ms > STILL_FAINT_MS)
