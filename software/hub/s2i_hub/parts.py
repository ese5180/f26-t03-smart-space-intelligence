"""Which of a person's radar points are their head, their torso, their arms and their legs, for the page to show.

This is for looking at, so that someone can say when it is wrong, not for deciding anything. The radar gives tens of
points a frame round a person, each with a place and a speed toward or away from it, and the parts are told apart by
where a point is against the person's own middle and height:

- across the beam, the person's middle is where their points under 1.2 m off the floor are; an arm is out from it;
- the head is the top of the still points down that middle (a hand held up is still too, but out to the side or above
  the head's height while it moves);
- the legs are under the hip, which sitting is just above the seat and standing about half the body's height;
- the torso is what is left down the middle.
"""
import math
from statistics import median

HEAD, TORSO, ARM, LEG = 0, 1, 2, 3
NAMES = ("head", "torso", "arm", "leg")
NEAR_MM = 900            # points this close to a track, across the floor, are that person's
LOW_M = 1.2              # their middle is where their points under this height are, across the beam
MIDDLE_MM = 220          # and down the middle is this far either side of it
STILL_MM_S = 100         # still: slower than this
HEAD_M = .28             # the head is the top this deep of the still points down the middle
SEATED_HIP_M = .6        # sitting the legs are under this, the thighs and knees out in front
STANDING_HIP = .55       # standing under this share of the top, at least
STANDING_HIP_M = .75
CEILING_M = .95          # higher than this above the radar is a reflection (postures.CEILING_M)


def parts(targets, points, radar=(0, 0), radar_height_m=1.46, posture_of=lambda track: None):
    """For each target: where it is from the radar, and each of its points as [ahead, across, height, part, moving]: ahead
    in metres nearer the radar than the track, across in metres to the radar's right, height off the floor."""
    out = {}
    ceiling = (CEILING_M) * 1000
    for target in targets:
        x0, y0 = target.get("x_mm", 0), target.get("y_mm", 0)
        r = math.hypot(x0 - radar[0], y0 - radar[1]) or 1
        ux, uy = (x0 - radar[0]) / r, (y0 - radar[1]) / r      # away from the radar
        near = [p for p in points if math.hypot(p[0] - x0, p[1] - y0) < NEAR_MM and p[2] <= ceiling]
        rows = []
        for p in near:
            dx, dy = p[0] - x0, p[1] - y0
            rows.append((-(dx * ux + dy * uy) / 1000, (dx * uy - dy * ux) / 1000, p[2] / 1000 + radar_height_m, abs(p[3]) >= STILL_MM_S))
        low = sorted(a for _, a, h, _ in rows if h < LOW_M)
        middle = low[len(low) // 2] if low else 0.0
        down = [h for _, a, h, moving in rows if abs(a - middle) * 1000 <= MIDDLE_MM and not moving]
        top = sorted(down)[int(.9 * (len(down) - 1))] if down else None
        posture = posture_of(target["id"])
        if posture == "sit":
            hip = SEATED_HIP_M
        else:
            hip = max(STANDING_HIP_M, STANDING_HIP * top) if top else STANDING_HIP_M
        labelled = []
        for ahead, across, height, moving in rows:
            side = abs(across - middle) * 1000 > MIDDLE_MM
            if height < hip:
                part = LEG
            elif top is not None and height > top + .05:
                part = ARM          # over the head: a hand up
            elif side or (moving and top is not None and height >= top - .45):
                part = ARM
            elif top is not None and height >= top - HEAD_M:
                part = HEAD
            else:
                part = TORSO
            labelled.append([round(ahead, 2), round(across, 2), round(height, 2), part, int(moving)])
        bearing = math.degrees(math.atan2(x0 - radar[0], y0 - radar[1]))
        counts = [sum(row[3] == part for row in labelled) for part in range(4)]
        out[str(target["id"])] = {"range_m": round(r / 1000, 2), "bearing_deg": round(bearing), "posture": posture,
                                  "top_m": top and round(top, 2), "hip_m": round(hip, 2), "middle_m": round(middle, 2),
                                  "counts": dict(zip(NAMES, counts)), "points": labelled}
    return out
