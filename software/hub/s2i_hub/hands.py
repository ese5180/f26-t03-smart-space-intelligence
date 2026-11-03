"""Where a raised hand is, read from the point cloud round each person. Pure logic on the frame's own time.

It is only drawn: the page lifts the figure's arm toward it as soon as the hand goes up, which a wave (gestures.py) can
only say a second or two later. Nothing is decided on it.

A raised point is the radar node's own (ti_frame.h): within 0.8 m of the track, 0.7 m or more above the mean height of
the points there, and below the ceiling line of postures.py, past which a point is a reflection. Static clutter is taken
out on the radar, so a hand shows only while it moves. A raised point with no Doppler at all is left out: on the
evening of 11/2, 45% of the frames with raised points and no wave going on had only such points, against 14% while
asked to wave.

On the six asked waves of 11/2 at 19:14, 1.6 to 1.8 m away, a raised point came in 12 to 28% of frames while waving and
0 to 8% in the five still seconds after. One frame is not enough, so a hand is up with two raised frames within 1.5 s,
and stays up 0.8 s past that. It was up for 80% of the waving (60 to 100%), and for 4.4% of the time someone was in view
in 0.6 h that evening with no wave heard within a minute. That time was not labelled: reaching up or touching the head
can be a hand that really was up, and someone 186 cm tall standing close puts their head near the line.

Which side the hand is on is weaker. Across the beam the raised points sat 0.06 to 0.3 m off the middle of the track on
average, to the radar's left in one try and its right in five, but most of a try's frames on one side in only four,
with no camera to say which hand was used. So where the hand is goes out as measured, and the page keeps an arm until
the hand is clearly on the other side."""
from collections import deque
import math
from statistics import fmean

NEAR_M = .8              # the node's: points this close to a track are that person's
ABOVE_M = .7             # and this far above their mean height is an arm, not the head or the chest
CEILING_M = .95          # higher than this above the radar is a reflection
MOVING_MM_S = 100        # the node's raised_moving: slower than this up there is the head or a reflection more often
FRAMES, WINDOW_MS = 2, 1500   # a hand is up with this many raised frames this recent...
HOLD_MS = 800            # ...and stays up this long after


class Hands:
    def __init__(self):
        self.raised = {}     # track id: deque of (t_ms, x, y, z, points) for each frame with raised points, in mm
        self.up = {}         # track id: (t_ms, x, y, z) when its hand was last up, and where

    def frame(self, targets, points, now_ms):
        """Raised hands, as {"track", "x_mm", "y_mm", "z_mm"} in the coordinates the tracks and points share."""
        hands = []
        for target in targets:
            track = target["id"]
            recent = self.raised.setdefault(track, deque())
            spot = self._raised(target, points)
            if spot:
                recent.append((now_ms, *spot))
            while recent and now_ms - recent[0][0] > WINDOW_MS:
                recent.popleft()
            if len(recent) >= FRAMES:
                weight = sum(entry[4] for entry in recent)
                self.up[track] = (now_ms, *(sum(entry[i] * entry[4] for entry in recent) / weight for i in (1, 2, 3)))
            seen = self.up.get(track)
            if seen and now_ms - seen[0] <= HOLD_MS:
                hands.append({"track": track, "x_mm": round(seen[1]), "y_mm": round(seen[2]), "z_mm": round(seen[3])})
        tracks = {target["id"] for target in targets}
        self.raised = {track: recent for track, recent in self.raised.items() if track in tracks}
        self.up = {track: seen for track, seen in self.up.items() if track in tracks}
        return hands

    @staticmethod
    def _raised(target, points):
        """The mean of this frame's raised points round one track, and how many, or None."""
        x0, y0 = target.get("x_mm", 0), target.get("y_mm", 0)
        near = [point for point in points if math.hypot(point[0] - x0, point[1] - y0) < NEAR_M * 1000]
        if not near:
            return None
        level = fmean(point[2] for point in near) + ABOVE_M * 1000
        up = [point for point in near if level <= point[2] <= CEILING_M * 1000 and abs(point[3]) >= MOVING_MM_S]
        if not up:
            return None
        return (*(fmean(point[i] for point in up) for i in range(3)), len(up))
