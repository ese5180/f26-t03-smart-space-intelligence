"""A room drawn by walking round it, so nobody needs a tape measure.

TI's guidance for people counting suggests setting the boundary from a walk round the walls, and this does it in the Hub.
The walls are the smallest rectangle that holds the path, turned to fit, because a radar is rarely square to the room.
That also gives its heading. Points are kept by distance walked, so a pause does not weigh more than a stride, and a little
is trimmed from each side for the odd stray track.

A rectangle is all it finds, and only as far as the radar can see: a wall behind the radar or an alcove has to be drawn."""
import math

STEP_M = .2              # a new point after walking this far
TRIM = .02               # of the points, from each side
WALL_GAP_M = .35         # people walking along a wall keep about this far from it
MIN_WALKED_M = 8         # shorter than this has not been round a room
CLOSED_M = 1.2           # ending this close to the start is a lap...
WHOLE_LAP = .85          # ...if the walk was at least this much of the way round what it found
MIN_SIDE_M = 1.5
WHOLE_AREA = .6          # a lap encloses at least this much of the rectangle round it
TURNS = range(-45, 46)   # degrees, and a turn of 90 is the same rectangle


class Path:
    def __init__(self):
        self.points = []
        self.walked_m = 0

    def add(self, x, y):
        """Says if this was far enough from the last point to count."""
        if not self.points:
            self.points.append((x, y))
            return True
        step = math.dist(self.points[-1], (x, y))
        if step < STEP_M:
            return False
        self.walked_m += step
        self.points.append((x, y))
        return True

    @property
    def closed(self):
        return self.walked_m >= MIN_WALKED_M and math.dist(self.points[0], self.points[-1]) <= CLOSED_M


def _span(values):
    ordered = sorted(values)
    cut = int(len(ordered) * TRIM)
    return ordered[cut], ordered[len(ordered) - 1 - cut]


def _turned(points, degrees):
    across, along = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return [(x * across - y * along, x * along + y * across) for x, y in points]


def _fit(points):
    """The turn that gives the smallest rectangle, with the extent of the points at that turn."""
    best = None
    for degrees in TURNS:
        turned = _turned(points, degrees)
        low_x, high_x = _span(x for x, _ in turned)
        low_y, high_y = _span(y for _, y in turned)
        area = (high_x - low_x) * (high_y - low_y)
        if best is None or area < best[0]:
            best = area, degrees, low_x, high_x, low_y, high_y
    return best[1:]


def _enclosed(points):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))) / 2


def room_from_walk(path, radar):
    """path is in room coordinates, as tracks are placed now. Returns the outline and the radar's new heading, or None
    if this walk cannot give a room. The radar stays where it is in the room, and what is drawn turns with it."""
    if not path.closed:
        return None  # a walk that is not a lap says where someone went, not where the walls are
    from_radar = [(x - radar["x"], y - radar["y"]) for x, y in path.points]
    turn, low_x, high_x, low_y, high_y = _fit(from_radar)
    width, depth = high_x - low_x, high_y - low_y
    if path.walked_m < WHOLE_LAP * 2 * (width + depth):
        return None  # back near the start, but only part of the way round
    if width < MIN_SIDE_M or depth < MIN_SIDE_M or _enclosed(from_radar) < WHOLE_AREA * width * depth:
        return None  # there and back, or round on the spot, encloses no room
    x0, x1 = min(low_x - WALL_GAP_M, 0) + radar["x"], max(high_x + WALL_GAP_M, 0) + radar["x"]
    y0, y1 = min(low_y - WALL_GAP_M, 0) + radar["y"], max(high_y + WALL_GAP_M, 0) + radar["y"]
    x0, y0, x1, y1 = [round(value, 2) for value in (x0, y0, x1, y1)]
    return {"outline": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], "heading": (radar["heading"] + turn + 180) % 360 - 180, "turn": turn,
            "width": round(x1 - x0, 1), "depth": round(y1 - y0, 1)}
