"""Short exercises with a real person, because a green status light cannot prove the sensing works.

Walk: someone visits every area, and each is ticked once the radar has put them there.
Wave: the Hub asks for waves at set times, so the answer is a score and not an impression. Every other try asks for a
hand raised and held still instead, which must not be heard as a wave: on 11/3 raising a hand was, and nothing measured it.
Postures: the Hub asks someone to stand, sit and lie down, and measures the height of each.
Trace: someone walks along the walls and the Hub draws the room from it.
Places: someone goes to the door, the bed, a chair and the bathroom door, and each becomes an area where the radar put them,
which is where it will put them later, whatever a tape measure says.
Results keep every time, so a run doubles as labelled data for tuning the detectors."""
import math
from statistics import median

from .rooms import in_room
from .tracing import Path, room_from_walk
from .zones import contains

VISIT_MS = 1000           # this long inside an area is a visit, not a track drifting through
REACH_M = .3              # a track wanders this far past a wall someone is standing at
WALK_LIMIT_MS = 300_000
READY_MS = 5000
WAVE_MS, STILL_MS = 5000, 5000
PERIOD_MS = WAVE_MS + STILL_MS
LATE_MS = 1500            # the detector answers after the wave has started to end
TRIES = 8                 # four waves and four hands held up, in turn
POSES = ("stand", "sit", "lie")
SETTLE_MS, HOLD_MS = 10_000, 20_000
POSE_MS = SETTLE_MS + HOLD_MS
ASKED, LOST, TIME_UP = "asked", "lost", "time"
PLACES = {"door": ("Entry", 1.2, 1.2), "bed": ("Bed", 1.8, 2.2), "seat": ("Chair", 1.0, 1.0), "bathroom": ("Bathroom door", 1.0, 1.0)}  # name, width, depth
PLACE_HOLD_MS = 3000      # staying this long marks a place
PLACE_STEADY_M = .4       # within this of where they stopped
PLACE_MOVED_M = 1.0       # the next place is this far from the last, or they have not gone there yet


def walkable(zones, outline):
    """The areas within the walls, and the names of those past them. A layout outlives the room drawn around it,
    and on 11/1 the sample Entry was still there, 2 m past a wall, so a walk could only wait for it until time ran out."""
    if not outline:
        return list(zones), []
    within, past = [], []
    for zone in zones:
        spots = [(x, y) for x in (zone["x0"], zone["x1"]) for y in (zone["y0"], zone["y1"])]
        spots.append(((zone["x0"] + zone["x1"]) / 2, (zone["y0"] + zone["y1"]) / 2))
        if any(in_room(outline, x, y, REACH_M) for x, y in spots):
            within.append(zone)
        else:
            past.append(zone["name"])
    return within, past


class Walk:
    kind = "walk"

    def __init__(self, zones, t_ms, left_out=()):
        self.zones = list(zones)
        self.left_out = list(left_out)
        self.started_ms = t_ms
        self.inside = {}
        self.seen = {}
        self.tracks = set()
        self.stopped = None
        self.running = True
        self.last_ms = t_ms

    def frame(self, targets, motion, t_ms):
        self.last_ms = t_ms
        self.tracks.update(t["id"] for t in targets)
        for zone in self.zones:
            if not any(contains(zone, t["x_mm"] / 1000, t["y_mm"] / 1000) for t in targets):
                self.inside.pop(zone["id"], None)
            elif t_ms - self.inside.setdefault(zone["id"], t_ms) >= VISIT_MS:
                self.seen.setdefault(zone["id"], t_ms)
        if len(self.seen) == len(self.zones):
            self.running = False

    def tick(self, t_ms):
        if t_ms - self.started_ms >= WALK_LIMIT_MS:
            self.stop(t_ms, TIME_UP)

    def wave(self, t_ms):
        pass

    def stop(self, t_ms, reason):
        self.last_ms = t_ms
        self.stopped = reason
        self.running = False

    def snapshot(self):
        return {"kind": self.kind, "running": self.running, "stopped": self.stopped, "breaks": max(0, len(self.tracks) - 1), "left_out": self.left_out,
                "areas": [{"id": z["id"], "name": z["name"], "seen": z["id"] in self.seen} for z in self.zones]}

    def result(self):
        missed = [z["name"] for z in self.zones if z["id"] not in self.seen]
        return {"seen": len(self.seen), "areas": len(self.zones), "missed": missed, "breaks": max(0, len(self.tracks) - 1),
                "took_ms": self.last_ms - self.started_ms, "stopped": self.stopped}


class Trace:
    kind = "trace"

    def __init__(self, radar, t_ms):
        self.radar = radar
        self.started_ms = self.last_ms = t_ms
        self.path = Path()
        self.room = None
        self.stopped = None
        self.running = True

    def frame(self, targets, motion, t_ms):
        self.last_ms = t_ms
        spots = [(t["x_mm"] / 1000, t["y_mm"] / 1000) for t in targets]
        if spots:
            last = self.path.points[-1] if self.path.points else spots[0]
            if self.path.add(*min(spots, key=lambda spot: math.dist(spot, last))) and room_from_walk(self.path, self.radar):
                self.stop(t_ms, None)

    def tick(self, t_ms):
        if t_ms - self.started_ms >= WALK_LIMIT_MS:
            self.stop(t_ms, TIME_UP)

    def wave(self, t_ms):
        pass

    def stop(self, t_ms, reason):
        self.last_ms = t_ms
        self.stopped = reason
        self.running = False
        self.room = room_from_walk(self.path, self.radar)

    def snapshot(self):
        return {"kind": self.kind, "running": self.running, "stopped": self.stopped, "walked": round(self.path.walked_m), "room": self.room}

    def result(self):
        return {"walked_m": round(self.path.walked_m, 1), "took_ms": self.last_ms - self.started_ms, "stopped": self.stopped,
                **({"width": self.room["width"], "depth": self.room["depth"]} if self.room else {})}


class Places:
    kind = "places"

    def __init__(self, t_ms):
        self.started_ms = self.last_ms = t_ms
        self.left = list(PLACES)
        self.found = {}
        self.stopped_at = None   # (x, y, t_ms) where someone has stopped
        self.previous = None
        self.stopped = None
        self.running = True

    def frame(self, targets, motion, t_ms):
        self.last_ms = t_ms
        spots = [(t["x_mm"] / 1000, t["y_mm"] / 1000) for t in targets]
        spots = [spot for spot in spots if self.previous is None or math.dist(spot, self.previous) >= PLACE_MOVED_M]
        if not spots:
            self.stopped_at = None
            return
        here = spots[0]
        if self.stopped_at is None or math.dist(here, self.stopped_at[:2]) > PLACE_STEADY_M:
            self.stopped_at = (*here, t_ms)
        elif t_ms - self.stopped_at[2] >= PLACE_HOLD_MS:
            self.found[self.left[0]] = here
            self.previous = here
            self._next()

    def _next(self):
        self.left.pop(0)
        self.stopped_at = None
        self.running = bool(self.left)

    def skip(self):
        self._next()

    def tick(self, t_ms):
        if t_ms - self.started_ms >= WALK_LIMIT_MS:
            self.stop(t_ms, TIME_UP)

    def wave(self, t_ms):
        pass

    def stop(self, t_ms, reason):
        self.last_ms = t_ms
        self.stopped = reason
        self.running = False

    def zones(self):
        made = []
        for kind, (x, y) in self.found.items():
            name, width, depth = PLACES[kind]
            made.append({"id": kind, "name": name, "kind": kind, "x0": round(x - width / 2, 2), "y0": round(y - depth / 2, 2),
                         "x1": round(x + width / 2, 2), "y1": round(y + depth / 2, 2)})
        return made

    def snapshot(self):
        return {"kind": self.kind, "running": self.running, "stopped": self.stopped, "place": self.left[0] if self.left else None,
                "step": len(PLACES) - len(self.left) + 1, "steps": len(PLACES), "found": list(self.found)}

    def result(self):
        return {"found": list(self.found), "took_ms": self.last_ms - self.started_ms, "stopped": self.stopped}


def asks(number):
    """What try number (from 0) of a wave trial asks for: a wave, or a hand held up and still."""
    return "hold" if number % 2 else "wave"


class WaveTrial:
    kind = "wave"

    def __init__(self, t_ms):
        self.started_ms = t_ms
        self.scored = set()
        self.seen_ms = []
        self.unasked_ms = []
        self.held_ms = []        # waves heard while a hand was held up
        self.someone = set()
        self.hands = False
        self.stopped = None
        self.running = True
        self.reached = ("ready", 0)

    def phase(self, t_ms):
        since = t_ms - self.started_ms - READY_MS
        if since < 0:
            return "ready", 0
        number = since // PERIOD_MS
        return (asks(number) if since % PERIOD_MS < WAVE_MS else "still"), number

    def _advance(self, t_ms):
        self.reached = self.phase(t_ms)
        if self.reached[1] >= TRIES:
            self.reached = "still", TRIES - 1
            self.running = False

    def frame(self, targets, motion, t_ms):
        self._advance(t_ms)
        kind, number = self.reached
        if kind == "wave" and targets:
            self.someone.add(number)
        self.hands = self.hands or motion is not None

    def tick(self, t_ms):
        self._advance(t_ms)

    def wave(self, t_ms):
        kind, number = self.phase(t_ms)
        if number >= TRIES:
            return
        since = (t_ms - self.started_ms - READY_MS) % PERIOD_MS
        if kind != "ready" and (kind != "still" or since < WAVE_MS + LATE_MS):
            if asks(number) == "hold":
                self.held_ms.append(t_ms)
            elif number not in self.scored:
                self.scored.add(number)
                self.seen_ms.append(t_ms)
        else:
            self.unasked_ms.append(t_ms)

    def stop(self, t_ms, reason):
        self.reached = self.phase(t_ms)
        self.stopped = reason
        self.running = False

    def _tries(self, what):
        """The tries of this kind begun so far."""
        kind, number = self.reached
        return [n for n in range(0 if kind == "ready" else min(number + 1, TRIES)) if asks(n) == what]

    def _asked(self):
        return len(self._tries("wave"))

    def snapshot(self):
        kind, number = self.reached
        return {"kind": self.kind, "running": self.running, "stopped": self.stopped, "phase": kind, "try": min(number + 1, TRIES), "tries": TRIES, "asked": self._asked(),
                "seen": len(self.scored), "unasked": len(self.unasked_ms), "holds": len(self._tries("hold")), "held": len(self.held_ms),
                "away": self._asked() - len(self.someone), "hands": self.hands}

    def result(self):
        asked = self._asked()
        when = lambda what: [self.started_ms + READY_MS + n * PERIOD_MS for n in self._tries(what)]
        return {"seen": len(self.scored), "tries": asked, "unasked": len(self.unasked_ms), "holds": len(self._tries("hold")), "held": len(self.held_ms),
                "away": asked - len(self.someone), "hands": self.hands, "asks_ms": when("wave"), "holds_ms": when("hold"), "seen_ms": self.seen_ms,
                "unasked_ms": self.unasked_ms, "held_ms": self.held_ms, "wave_ms": WAVE_MS, "stopped": self.stopped}


class PostureTrial:
    kind = "posture"

    def __init__(self, t_ms):
        self.started_ms = t_ms
        self.samples = {pose: [] for pose in POSES}
        self.reached = ("settle", 0)
        self.stopped = None
        self.running = True

    def phase(self, t_ms):
        since = t_ms - self.started_ms
        return ("settle" if since % POSE_MS < SETTLE_MS else "hold"), since // POSE_MS

    def tick(self, t_ms):
        self.reached = self.phase(t_ms)
        if self.reached[1] >= len(POSES):
            self.reached = "hold", len(POSES) - 1
            self.running = False

    def frame(self, targets, motion, t_ms):
        self.tick(t_ms)
        kind, number = self.reached
        if not self.running or kind != "hold" or not motion or not motion["near"]:
            return
        track = next((t for t in targets if t["id"] == motion["track"]), None)
        if track:
            self.samples[POSES[number]].append((motion["top_m"], motion["height_m"], track.get("z_mm", 0) / 1000, track["x_mm"] / 1000, track["y_mm"] / 1000))

    def wave(self, t_ms):
        pass

    def stop(self, t_ms, reason):
        self.tick(t_ms)
        self.stopped = reason
        self.running = False

    def _measured(self, number, pose):
        rows = self.samples[pose]
        start = self.started_ms + number * POSE_MS + SETTLE_MS
        medians = [round(median(column), 2) for column in zip(*rows)] if rows else [None] * 5
        return {"frames": len(rows), "holds_ms": [start, start + HOLD_MS], "top_m": medians[0], "height_m": medians[1],
                "track_z_m": medians[2], "x_m": medians[3], "y_m": medians[4]}

    def result(self):
        return {"poses": {pose: self._measured(number, pose) for number, pose in enumerate(POSES)}, "stopped": self.stopped}

    def snapshot(self):
        kind, number = self.reached
        return {"kind": self.kind, "running": self.running, "stopped": self.stopped, "phase": kind, "pose": POSES[number],
                "try": number + 1, "tries": len(POSES), "heights": {pose: self.result()["poses"][pose]["top_m"] for pose in POSES}}
