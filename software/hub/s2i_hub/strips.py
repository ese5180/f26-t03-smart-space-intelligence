"""Light strips on the walls, and where one is from a walk along it.

A strip is fixed to a wall, so it is kept the way a door is: which wall, how far along it from that wall's first corner,
and how long. Someone walking along a strip stands a little out from it, so the line they walked is moved onto the
nearest wall that runs the same way, and the strip is where that line meets the wall."""
import math
from itertools import combinations

from .rooms import in_room

WALL_NEAR_M = 1.0      # a wall this near the line someone walked carries the strip
WALL_TURN_DEG = 25     # and runs within this angle of it
OFF_LINE_M = .25       # a stop this far off the line through the rest was somewhere else: on the way there, or at a screen.
                       # A still person's median position wanders well under this, and stops half a metre apart stay apart from a stray line
PAIR_APART_M = .3      # two stops closer than this say nothing about which way a line runs
SHORTEST_M = .1
DEFAULT_HEIGHT_M = .3
DEFAULT_LEDS = 30   # the strip in use, 1 m of 30 LEDs (firmware/light_node/app.overlay); it was 60 (B-146)


def fit(spots):
    """The straight line through these spots, by least squares across it: its middle and its unit direction."""
    count = len(spots)
    cx = sum(x for x, _ in spots) / count
    cy = sum(y for _, y in spots) / count
    sxx = sum((x - cx) ** 2 for x, _ in spots)
    syy = sum((y - cy) ** 2 for _, y in spots)
    sxy = sum((x - cx) * (y - cy) for x, y in spots)
    angle = math.atan2(2 * sxy, sxx - syy) / 2
    return (cx, cy), (math.cos(angle), math.sin(angle))


def _off(spot, a, b):
    """How far a spot is from the line through a and b."""
    length = math.dist(a, b)
    return abs((b[0] - a[0]) * (spot[1] - a[1]) - (b[1] - a[1]) * (spot[0] - a[0])) / length


def on_line(spots):
    """The stops that lie along one line, in the order they were made. The line is the one through two of them that the
    most others lie near, the one they lie nearest if two tie, so one stray stop cannot pull it off the strip."""
    if len(spots) < 3:
        return list(spots)
    best = None
    for a, b in combinations(spots, 2):
        if math.dist(a, b) < PAIR_APART_M:
            continue
        near = [spot for spot in spots if _off(spot, a, b) <= OFF_LINE_M]
        score = (len(near), -sum(_off(spot, a, b) for spot in near))
        if best is None or score > best[0]:
            best = (score, near)
    return best[1] if best else list(spots)


def walls_of(outline):
    return list(zip(outline, outline[1:] + outline[:1]))


def place(spots, outline):
    """Where the strip is, from the stops someone made beside it. None if they made fewer than two along one line.
    wall is None when no wall runs along the line they walked, for a strip that is not on a wall or a room drawn wrong."""
    kept = on_line(spots)
    if len(kept) < 2:
        return None
    (cx, cy), (dx, dy) = fit(kept)
    along = [(x - cx) * dx + (y - cy) * dy for x, y in kept]
    ends = [(cx + dx * min(along), cy + dy * min(along)), (cx + dx * max(along), cy + dy * max(along))]
    found = {"stops": len(kept), "left_out": len(spots) - len(kept), "walked_m": round(max(along) - min(along), 2),
             "line": [[round(x, 2), round(y, 2)] for x, y in ends], "wall": None}
    if found["walked_m"] < SHORTEST_M:
        return found
    middle = ((ends[0][0] + ends[1][0]) / 2, (ends[0][1] + ends[1][1]) / 2)
    best = None
    for index, (a, b) in enumerate(walls_of(outline or [])):
        length = math.dist(a, b)
        if length == 0:
            continue
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        if math.degrees(math.acos(min(1.0, abs(dx * ux + dy * uy)))) > WALL_TURN_DEG:
            continue
        away = abs((middle[0] - a[0]) * uy - (middle[1] - a[1]) * ux)
        start, end = sorted((x - a[0]) * ux + (y - a[1]) * uy for x, y in ends)
        if away > WALL_NEAR_M or end < 0 or start > length:
            continue
        if best is None or away < best[0]:
            best = (away, index, max(0.0, start), min(length, end))
    if best and best[3] - best[2] >= SHORTEST_M:
        away, index, start, end = best
        found.update(wall=index, at=round(start, 2), length=round(end - start, 2), away_m=round(away, 2))
    return found


def overlapping(lights, wall, at, length):
    """The strips already on this wall that share some of it with a strip from at to at + length."""
    return [strip for strip in lights if strip["wall"] == wall and strip["at"] < at + length and at < strip["at"] + strip["length"]]


def with_measured(shape, found):
    """The room with the measured strip in place of any drawn where it is, keeping that one's height and LED count. It
    is the strip the light node drives, so it comes first, the one following and the practice stops go by: put last, two
    strips drawn [A, B] became [B, A'], and following someone went by B (review of 11/23, B-091). The rest keep their
    order."""
    lights = list(shape.get("lights") or [])
    same = overlapping(lights, found["wall"], found["at"], found["length"])
    kept = same[0] if same else {"height": DEFAULT_HEIGHT_M, "leds": DEFAULT_LEDS}
    strip = {"wall": found["wall"], "at": found["at"], "length": found["length"], "height": kept["height"], "leds": kept["leds"]}
    return {**shape, "lights": [strip, *(s for s in lights if s not in same)]}


def practice_stops(outline, lights=(), radar=None, inward_m=.35):
    """Three stops a practice person makes a step out from a strip: one end, the middle, the other end. The strip is the
    first one drawn, or else a metre and a bit in the middle of the longest wall the radar is not standing at."""
    walls = walls_of(outline)
    strip = next((s for s in lights if s["wall"] < len(walls)), None)
    if strip:
        a, b = walls[strip["wall"]]
        start, span = strip["at"], strip["length"]
    else:
        def standing_at(wall):
            return radar is not None and _off((radar["x"], radar["y"]), *wall) < .5
        a, b = max(walls, key=lambda wall: (not standing_at(wall), math.dist(*wall)))
        span = min(1.2, math.dist(a, b) - .4)
        start = (math.dist(a, b) - span) / 2
    length = math.dist(a, b)
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    side = 1 if in_room(outline, middle[0] - uy * inward_m, middle[1] + ux * inward_m) else -1
    nx, ny = -uy * side, ux * side
    return [(round(a[0] + ux * d + nx * inward_m, 2), round(a[1] + uy * d + ny * inward_m, 2)) for d in (start, start + span / 2, start + span)]
