"""Where a raised hand is, read from the point cloud round each person. Pure logic on the frame's own time.

The page lifts the figure's arm toward it as soon as the hand goes up, which a wave (gestures.py) can only say a second
or two later. And it is used: state.py gives hands.up to Steady (a track with a hand up is not held still), to Postures
(an arm up, not too close in, is a person standing or sitting with an arm raised, not taller) and to Statures (no
height learnt from a frame with a hand up). A change here moves sitting and standing, and so the floor rules after
them (review C7-18, B-147).

A raised point is the radar node's own (ti_frame.h): within 0.8 m of the track, 0.7 m or more above the mean height of
the points there, and below the ceiling line of postures.py, past which a point is a reflection. Static clutter is taken
out on the radar, so a hand shows only while it moves. A raised point with no Doppler at all is left out: on the
evening of 11/2, 45% of the frames with raised points and no wave going on had only such points, against 14% while
asked to wave.

On the six asked waves of 11/2 at 19:14, 1.6 to 1.8 m away, a raised point came in 12 to 28% of frames while waving and
0 to 8% in the five still seconds after. One frame is not enough, so a hand goes up with two raised frames within 1.5 s,
and stays up 0.8 s past that. It was up for 80% of the waving (60 to 100%), and for 4.4% of the time someone was in view
in 0.6 h that evening with no wave heard within a minute. That time was not labelled: reaching up or touching the head
can be a hand that really was up, and someone 186 cm tall standing close puts their head near the line.

A hand held up and still is all but gone: on 11/3 it came and went, the user said, and was hardly ever up. Nothing tells
it from a hand put down, since both leave no raised point, so all there is to choose is how long a hand seen up stays
up. Once it is up one raised frame keeps it there, and someone standing still keeps it 3 s past the last. Replayed,
the page showed the hand for 85% of 35 s of waving at 2 m that morning against 65% before, and for 71% of the asked
waves of 11/2 against 64%. The cost is in the seconds after those waves, the hand down: it stayed up for 39% of them
against 24%, and at a desk for 5% of the time against 3%.

The radar does see a hand held still, now and then: its minor-motion pass (sigProcChainCfg mode 3) looks for points that
barely move over eight frames and reports them at zero speed. Those cannot put a hand up, since heads and reflections
give them too, but once a hand is up they keep it there, for up to 10 s after it last moved. In 11:38:37 to 11:38:44 on
11/3, an arm up 1.7 m away, the hand was drawn for 61% of the time against 40%, and for 96% of the waving at 2 m that
morning against 85%; in the seconds after the asked waves of 11/2, the hand down, 42% against 39%.

The max profile of 11/3 (12.5 frames a second, four chirps added up) gives more stray points up there: someone at a
desk 0.8 m away for 17 minutes had a hand drawn 23% of the time, with two moving raised frames in 9% of 1.5 s spans and
three in 3%. So at that rate it takes three, as many for the time as two at 10. Replayed, the desk fell to 12%, the hand
was still drawn for 95% of the asked waves and 97% of the hands held up in the same trial, and at 10 frames a second
nothing changes. Shortening the 1.5 s too took the desk to 8% but lost the arm held up at 11:38 on the old profile.

In the wave trial that afternoon, standing 1.9 m off, the hand was drawn through nearly all of every 5 s with the hand
down. Raised points still came then, in 5% to 10% of frames: mostly the head at 1.6 to 1.75 m, which clears the mean by
0.7 m once the denser cloud takes in the legs, and each kept the hand up for 3 s more. A hand held up had them in a third
of its frames, most at zero speed, and waving in a quarter. So once up, a hand now stays up while 8% of the last 3 s
of frames had them, and goes 0.8 s after the last once they are fewer; a point every second or two no longer keeps it.
Whether someone is walking no longer matters: the track's speed read over 0.3 m/s while standing still in that trial,
which brought held hands down after 0.8 s. Replayed against how it was, in the 1.5 s before each next step of the two
trials of 11/3 the hand was drawn 78% and 73% of the time against 94% and 85%, at the desk 4% and 6% against 6% and 12%,
for hands held up 91% and 92% against 91% and 98%; on 11/2 in the seconds after the asked waves 21% against 46%, and
at 2 m on the morning of 11/3 for 78% of the waving against 88%. Leaving out raised points on the body's middle line,
the head's, or holding a still person's hand for less than 3 s did no better. What is left is mostly the 2 to 3 s
after a hand comes down, which the radar cannot tell from a hand held still.

Further off on the tall profiles the head line falls between the lines heights land on, r/16 apart. Standing 2.5 m off
on 11/5, a hand held up read 1.92 to 1.94 m in a third of the frames with points up there and 2.06 to 2.09 m in the
rest, and waving mostly 1.93 m, against a head line at 1.95 m for someone 1.85 m tall; standing still, nothing came
over 1.63 m in 86 of 89 frames. So where the lines are COARSE_STEP_M apart or more, from 2.24 m, a point counts over the
head on the line half a step under it. Replayed, that evening's coached round drew a raised hand in 514 of the camera's
700 frames against 354, sitting far off in 67 of 71 against none, and drew one where the camera saw none in 108 frames
against 51, most of them in the 2 s after a hand came down; at noon 604 of 789 against 575, wrongly 124 against 107, and
the rehearsals scored hands as well as before or better.

On the 6.5 cm profile of 11/4 the head reads where it is. Someone 1.85 m tall standing still 2 m off for a fall
rehearsal had their highest points at 1.77 to 1.91 m, never raised a hand, and was drawn with one up the whole time. So
a raised point must also be over the head, as standing or sitting puts it for someone of the height set for the room,
by HEAD_CLEAR_M; with no posture to go by, the mean alone says. Replayed, that stretch went from a hand drawn in all 125
frames to 16; sitting at the desk before it stayed at 1% of frames; three seat trials of 11/3 on the older profile
scored raised hands right 80%, 75% and 77% of the time, against 80%, 75% and 76%. Clearing the head by 0.15 m did no
better on the stretch and missed a hand held up standing in one trial; by 0.05 m it drew the hand 27% of the stretch.

That was not yet enough. In a rehearsal of everything in turn later that evening, standing still drew a hand 59% of the
time, from stray points 2.1 to 3.4 m up, one to three a second, and a hand raised sitting was never drawn: it reached
only 1.63 to 1.76 m, under the mean's 0.7 m, and was raised with hardly a fast point. With the head known, its line is
all that counts, moving or still, and a hand is up while points over it came in at least OVER_SHARE of the last
OVER_MS of frames. The hand held up came in all of them standing and sitting alike; standing still, sitting, the hand
lowered, a fall rehearsal standing still and ten minutes at the desk in at most 30%, but for 5% of three minutes at the
desk at 18:43. At 40% the hand up sitting dropped to 94%.

A hand held still shows over the head in bursts, as the radar's minor-motion pass sums eight frames at a time: in the
next rehearsal 16 such points one second, 1 the next and 6 the one after, and the hand was drawn for only 73% of a hand
held up standing and 52% sitting. So once up, it stays up while KEEP_SHARE of the last KEEP_MS of frames had them.
Replayed over both rehearsals, hands held up were drawn 100% of the time standing and 79% to 100% sitting, and every
stretch with the hand down, the desk included, was drawn right at least 95% of the time. Keeping it at 15% drew the
sitting hand 84% but a lowered one 89%; over 2.5 s, lowered hands fell to 74% to 76%.

When the radar hands a person to a new track, the hand they had up goes with them: a track turning up within 0.8 m
of one that went in the last 1.5 s takes on its raised hand. On 11/3 at 15:36 raising a hand split one person into two
tracks and which of them was shown changed, which brought the hand down each time; hands held up were drawn 63% of the
time instead of 53%.

Which side the hand is on is weaker. Across the beam the raised points sat 0.06 to 0.3 m off the middle of the track on
average, to the radar's left in one try and its right in five, but most of a try's frames on one side in only four,
with no camera to say which hand was used. So where the hand is goes out as measured, and the page keeps an arm until
the hand is clearly on the other side.

How far the hand is from the radar against the body says more, because range is measured far better than angle. A
waving hand is in front of the body. Waving at the radar 2 m away on 11/3, the hand was more than 5 cm nearer it than the
body in all of 35 seconds, 0.26 m in the middle, and in the asked waves of 11/2, 1.6 to 1.8 m away, in 30 of 31
seconds, 0.18 m; never was it as far behind. So each hand goes out with how much nearer the radar it is
than the body, and the page turns the figure to the side it is on: someone walking backwards does not face the way
they go."""
from collections import deque
import math
from statistics import fmean, median

from .protocol import frames_at


def spot_of(target):
    return target.get("x_mm", 0), target.get("y_mm", 0)

NEAR_M = .8              # the node's: points this close to a track are that person's
ABOVE_M = .7             # and this far above their mean height is an arm, not the head or the chest
CEILING_M = .95          # higher than this above the radar is a reflection
RADAR_CLEAR_M = .3       # and points this close to the radar across the floor are its own clutter: on 11/5 someone at a
                         # desk 0.7 m off was drawn a hand up half the time by points 0.1 m in front of it, at its height
HEAD_CLEAR_M = .10       # and a hand is this far over the head at least
SEATED_HEAD = .77        # sitting, the head is this share of someone's height off the floor: 1.42 m for 1.85 m
SEATED_FAR_M = .6        # sitting, points over the head further than this across the floor from the middle of the body are
                         # not their hand: held up or waving sitting they were 0.11 to 0.40 m from it on 11/5. On 11/9 a
                         # computer to the side of someone at the desk, about 2 m up, drew a hand in 10.3% of their seated
                         # frames, and 1.9% with this; 3.8% once they sat within 0.75 m of the radar. 0.45 m left 0.2%
                         # there, but hands held up sitting 2.4 m off were drawn 26% of the time, not 78% (11/6), and
                         # their waves 0%. Leaving out every place that kept giving still points also left out a sitter's
                         # own still body, and drew more hands elsewhere (9.4% to 15.5% on 11/5)
SEATED_SIDE_M = .22      # and the points over it, once this much over the line, this far to the side of the body: high
SEATED_HIGH_M = .06      # up right over it is the head of someone who stood up (_raised)
MOVING_MM_S = 100        # the node's raised_moving: slower than this up there is the head or a reflection more often
FRAMES, WINDOW_MS = 2.4, 1500   # a hand goes up with this many raised frames this recent at 10 a second, 2 then and 3 at 12.5,
                                # and one then keeps it up...
HOLD_MS = 800            # ...until this long after the last...
SHARE, SHARE_MS = .08, 3000   # ...or while this share of the frames this recent had them, moving or still
STILL_KEEP_MS = 10_000   # a hand up is kept up by raised points at zero speed too, until this long after it last moved
TAKE_OVER_MS = 1500      # a track turning up this soon within NEAR_M of one that went takes on its hand
OVER_MS, OVER_SHARE = 1500, .3   # with the head known: up once this share of this long's frames had points over it...
KEEP_MS, KEEP_SHARE = 2000, .2   # ...and kept up while this share of this long's frames still have
COARSE_STEP_M = .14      # on a fine grid, where heights land on lines this far apart or more, a line half a step under the
                         # head's counts as over it


class Hands:
    rate = 1.0   # frames a second over 10; FRAMES is counted at 10
    grid = 8     # heights land on lines range / grid apart, as the radar's profile has it (postures.py)

    def __init__(self):
        self.raised = {}     # track id: deque of (t_ms, x, y, z, points, nearer) for each frame with raised points, in mm
        self.up = {}         # track id: (t_ms, x, y, z, nearer) when its hand was last seen up, and where
        self.moved = {}      # track id: t_ms of the last frame its raised hand was seen moving
        self.hits = {}       # track id: deque of (t_ms, whether the frame had raised points) over SHARE_MS
        self.where = {}      # track id: (x, y) of the track in the last frame
        self.gone = []       # (t_ms, x, y, raised, up, moved, hits) of tracks that went, for one turning up there to take on
        self.over = {}       # track id: deque of (t_ms, points over the head this frame, or None) over OVER_MS
        self.close_in = set()   # tracks whose hand, drawn sitting by points over the head, is less than SEATED_SIDE_M
                                # across the floor from them: as often their head as they stand up (Postures leaves it out)

    def frame(self, targets, points, now_ms, radar=(0, 0), head=lambda track: None, seated=lambda track: False):
        """Raised hands, as {"track", "x_mm", "y_mm", "z_mm", "nearer_mm"} in the coordinates the tracks, the points and
        the radar's place share. nearer_mm is how much nearer the radar the hand is than the rest of the body. head(track
        id) is how high that person's head is, in mm from the radar as the points' heights are, or None, and seated(track
        id) whether that is a seated head."""
        hands = []
        for target in targets:
            track = target["id"]
            if track not in self.hits:
                self._take_over(target, now_ms)
            recent = self.raised.setdefault(track, deque())
            hits = self.hits.setdefault(track, deque())
            seen = self.up.get(track)
            top = head(track)
            if top is not None:
                if self._over_head(target, points, radar, top, now_ms, seated(track)):
                    seen = self.up[track]
                    hands.append({"track": track, "x_mm": round(seen[1]), "y_mm": round(seen[2]), "z_mm": round(seen[3]),
                                  "nearer_mm": round(seen[4])})
                continue
            spot = self._raised(target, points, radar, head_mm=top)
            still = None if spot else self._raised(target, points, radar, still=True, head_mm=top)
            if spot:
                self.moved[track] = now_ms
            elif seen and now_ms - self.moved.get(track, now_ms) <= STILL_KEEP_MS:
                spot = still
            hits.append((now_ms, bool(spot or still and now_ms - self.moved.get(track, now_ms) <= STILL_KEEP_MS)))
            while now_ms - hits[0][0] > SHARE_MS:
                hits.popleft()
            if spot:
                recent.append((now_ms, *spot))
            while recent and now_ms - recent[0][0] > WINDOW_MS:
                recent.popleft()
            if seen and now_ms - seen[0] > HOLD_MS and sum(hit for _, hit in hits) < SHARE * len(hits):
                del self.up[track]
                seen = None
            if spot and (seen or self.moved.get(track) == now_ms and len(recent) >= frames_at(FRAMES, self.rate)):
                weight = sum(entry[4] for entry in recent)
                seen = self.up[track] = (now_ms, *(sum(entry[i] * entry[4] for entry in recent) / weight for i in (1, 2, 3)),
                                         fmean(entry[5] for entry in recent))
            if seen:
                hands.append({"track": track, "x_mm": round(seen[1]), "y_mm": round(seen[2]), "z_mm": round(seen[3]),
                              "nearer_mm": round(seen[4])})
        tracks = {target["id"] for target in targets}
        self.gone = [entry for entry in self.gone if now_ms - entry[0] <= TAKE_OVER_MS]
        self.gone += [(now_ms, *self.where[track], self.raised.get(track), self.up.get(track), self.moved.get(track), self.hits[track])
                      for track in self.hits if track not in tracks and track in self.where]
        self.where = {target["id"]: spot_of(target) for target in targets}
        self.raised = {track: recent for track, recent in self.raised.items() if track in tracks}
        self.up = {track: seen for track, seen in self.up.items() if track in tracks}
        self.moved = {track: t_ms for track, t_ms in self.moved.items() if track in tracks}
        self.hits = {track: frames for track, frames in self.hits.items() if track in tracks}
        self.over = {track: frames for track, frames in self.over.items() if track in tracks}
        self.close_in &= set(self.up)
        return hands

    def _over_head(self, target, points, radar, head_mm, now_ms, seated=False):
        """Is this person's hand up, by points over their head in the last OVER_MS? Sets or clears up[track]."""
        track = target["id"]
        frames = self.over.setdefault(track, deque())
        side_mm = SEATED_SIDE_M * 1000 if seated else None
        step_mm = math.hypot(target.get("x_mm", 0) - radar[0], target.get("y_mm", 0) - radar[1]) / self.grid
        if self.grid > 8 and step_mm >= COARSE_STEP_M * 1000:
            head_mm -= step_mm / 2
        frames.append((now_ms, self._raised(target, points, radar, still=True, head_mm=head_mm, by_head=True, side_mm=side_mm)))
        while now_ms - frames[0][0] > max(OVER_MS, KEEP_MS):
            frames.popleft()
        window, share = (KEEP_MS, KEEP_SHARE) if track in self.up else (OVER_MS, OVER_SHARE)
        recent = [spot for seen_ms, spot in frames if now_ms - seen_ms <= window]
        spots = [spot for spot in recent if spot]
        if len(spots) < share * len(recent) or not spots:
            self.up.pop(track, None)
            return False
        weight = sum(spot[3] for spot in spots)
        self.up[track] = seen = (now_ms, *(sum(spot[i] * spot[3] for spot in spots) / weight for i in (0, 1, 2)), fmean(spot[4] for spot in spots))
        x, y = spot_of(target)
        if seated and math.hypot(seen[1] - x, seen[2] - y) < SEATED_SIDE_M * 1000:
            self.close_in.add(track)
        else:
            self.close_in.discard(track)
        return True

    def _take_over(self, target, now_ms):
        """A track that turns up where one has just gone is the same person, raised hand and all: the radar often hands a
        still person to a new track, and on 11/3 one person raising a hand was held as two, one going and the other
        staying."""
        x, y = spot_of(target)
        near = [entry for entry in self.gone if now_ms - entry[0] <= TAKE_OVER_MS and math.hypot(entry[1] - x, entry[2] - y) <= NEAR_M * 1000]
        if not near:
            return
        entry = max(near, key=lambda gone: gone[0])
        self.gone.remove(entry)
        track = target["id"]
        _, _, _, raised, up, moved, hits = entry
        if raised is not None:
            self.raised[track] = raised
        if up is not None:
            self.up[track] = up
        if moved is not None:
            self.moved[track] = moved
        self.hits[track] = hits

    @staticmethod
    def _raised(target, points, radar=(0, 0), still=False, head_mm=None, by_head=False, side_mm=None):
        """The mean of this frame's raised points round one track, how many, and how much nearer the radar they are than
        the rest of that person's points, or None. There is always a rest: the mean is lower than any raised point.
        Only moving points count, or with still, those at zero speed as well. With side_mm, raised points well over the
        line (SEATED_HIGH_M) whose mean is nearer than that across the floor to the middle of the rest are not a hand.
        At a desk 1 m from the radar on 11/5, standing up the points over the seated line were a median 1.69 to 1.79 m
        off the floor and 0.10 to 0.26 m from the middle of the body; a hand held up or waving sitting, 1.55 to 1.59 m,
        often out to the side, but held straight up as little as 0.11 m from it."""
        x0, y0 = target.get("x_mm", 0), target.get("y_mm", 0)
        near = [point for point in points if math.hypot(point[0] - x0, point[1] - y0) < NEAR_M * 1000
                and math.hypot(point[0] - radar[0], point[1] - radar[1]) >= RADAR_CLEAR_M * 1000]
        if not near:
            return None
        level = fmean(point[2] for point in near) + ABOVE_M * 1000
        if head_mm is not None:
            level = head_mm + HEAD_CLEAR_M * 1000 if by_head else max(level, head_mm + HEAD_CLEAR_M * 1000)
        up = [point for point in near if level <= point[2] <= CEILING_M * 1000 and (still or abs(point[3]) >= MOVING_MM_S)]
        if not up:
            return None
        body = [point for point in near if point[2] < level]
        if side_mm is not None and body:   # sitting: a point far out to the side of the body is something else
            middle = (median(point[0] for point in body), median(point[1] for point in body))
            up = [point for point in up if math.hypot(point[0] - middle[0], point[1] - middle[1]) <= SEATED_FAR_M * 1000]
            if not up:
                return None
        if side_mm is not None and body and fmean(point[2] for point in up) >= level + SEATED_HIGH_M * 1000:
            middle = (median(point[0] for point in body), median(point[1] for point in body))
            if math.hypot(fmean(point[0] for point in up) - middle[0], fmean(point[1] for point in up) - middle[1]) < side_mm:
                return None
        away = lambda point: math.hypot(point[0] - radar[0], point[1] - radar[1])
        nearer = median(map(away, body)) - fmean(map(away, up)) if body else 0
        return (*(fmean(point[i] for point in up) for i in range(3)), len(up), nearer)
