"""Short exercises with a real person, because a green status light cannot prove the sensing works.

Walk: someone visits every area, and each is ticked once the radar has put them there.
Wave: the Hub asks for waves at set times, so the answer is a score and not an impression. Every other try asks for a
hand raised and held still instead, which must not be heard as a wave: on 11/3 raising a hand was, and nothing measured it.
Postures: the Hub asks someone to stand, sit and lie down, and measures the height of each.
Seat: on a chair, the Hub asks for a hand raised, a wave and a reach while sitting, and for standing up and sitting down,
and scores what it read each time: on 11/3 a sitter raising an arm was read as standing and as walking about, and nobody
had written down when they had done what.
Fall: someone stands on a mat, goes down to the floor at the chime, lies still a minute and a half and gets up, and the
Hub scores the whole alarm: how soon they read on the floor, whether their track held while they lay still, and when it
asked and when it told staff. On 11/4 someone lying still 2 m off gave the 6.5 cm profile almost no points.
Full: all of that in turn beside a chair and a mat, with a hand up standing and sitting, struggling on the floor and a
wave for help from it, so one run scores postures, raised hands and the alarm together.
Trace: someone walks along the walls and the Hub draws the room from it.
Places: someone goes to the door, the bed, a chair and the bathroom door, and each becomes an area where the radar put them,
which is where it will put them later, whatever a tape measure says.
Strip: someone stops beside a light strip every step or so from one end to the other, and the Hub puts it on that wall.
Results keep every time, so a run doubles as labelled data for tuning the detectors."""
import math
from statistics import median

from . import strips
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
STRIP_READY_MS = 10_000   # to walk over to one end of the light strip
STRIP_HOLD_MS = 5000      # standing this long beside it marks a stop
STRIP_STEADY_M = .3       # within this of where they stopped
STRIP_APART_M = .2        # a stop this close to the last is the same one again
STRIP_STOPS = 12
STRIP_LIMIT_MS = 180_000
SIT, STAND = "sit", "stand"
SEAT_STEPS = (            # name, posture asked for, hand up asked for (None: either), a wave asked for
    ("sit", SIT, False, False),
    ("sit_hold", SIT, True, False),
    ("sit_down", SIT, False, False),
    ("sit_wave", SIT, True, True),
    ("sit_down", SIT, False, False),
    ("sit_reach", SIT, None, False),
    ("sit_back", SIT, False, False),
    ("stand", STAND, False, False),
    ("stand_hold", STAND, True, False),
    ("stand_down", STAND, False, False),
    ("sit_again", SIT, False, False),
    ("stand_again", STAND, False, False),
    ("sit_again", SIT, False, False),
)
STEP_MS, SCORED_FROM_MS = 8000, 3000   # each step, and how long into it someone has had to do it
FALL_STEPS = (("stand", 10_000), ("down", 6000), ("lie", 90_000), ("up", 15_000))   # lying outlasts the 60 s to an alert
FALL_READY_MS = 8000     # to get onto the mat
FALL_NEAR_M = 1.5        # a track this close to where they stood is them
FULL_STEPS = (           # name, posture asked for, hand up asked for (None: either), how long
    ("stand", STAND, False, 8000),
    ("stand_hand", STAND, True, 8000),
    ("stand_lower", STAND, False, 6000),
    ("sit", SIT, False, 10_000),
    ("sit_hand", SIT, True, 8000),
    ("sit_lower", SIT, False, 6000),
    ("stand_up", STAND, False, 10_000),
    ("fall", "floor", None, 10_000),
    ("lie", "floor", False, 35_000),
    ("struggle", "floor", None, 15_000),
    ("floor_wave", "floor", None, 12_000),   # down 72 s in all, past the 60 s to an alert after a fall
    ("get_up", STAND, False, 15_000),
)
FULL_DOWN, FULL_UP = 7, 11   # the steps that go down to the floor and get up from it
FULL_READY_MS, FULL_SCORED_FROM_MS = 8000, 3000
FULL_LATE, FULL_LATE_MS = ("sit", "stand_up", "fall", "get_up"), 5000   # whole-body moves are scored from later: on 11/4 going
# down began 6 s after the chime and getting up 7 s after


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


class Strip:
    """Someone has ten seconds to get to one end of a light strip, then stops beside it for five seconds at a time, a step
    further along each time, to the other end. The line through the stops, moved onto the wall it runs along, is the strip."""
    kind = "strip"

    def __init__(self, outline, t_ms, drawn=()):
        self.outline = outline
        self.drawn = list(drawn)       # the strips drawn when it began, to compare with
        self.started_ms = self.last_ms = t_ms
        self.stops = []
        self.still = None              # where they stopped, since when, and where the radar put them since
        self.found = None
        self.stopped = None
        self.running = True

    def phase(self, t_ms):
        return "ready" if t_ms - self.started_ms < STRIP_READY_MS else "walk"

    def frame(self, targets, motion, t_ms):
        self.last_ms = t_ms
        spots = [(t["x_mm"] / 1000, t["y_mm"] / 1000) for t in targets]
        if not spots or self.phase(t_ms) == "ready":
            self.still = None
            return
        last = self.still[0] if self.still else self.stops[-1] if self.stops else spots[0]
        here = min(spots, key=lambda spot: math.dist(spot, last))
        if self.still is None or math.dist(here, self.still[0]) > STRIP_STEADY_M:
            self.still = (here, t_ms, [here])
            return
        self.still[2].append(here)
        if t_ms - self.still[1] < STRIP_HOLD_MS:
            return
        samples = self.still[2]
        stop = (round(median(x for x, _ in samples), 2), round(median(y for _, y in samples), 2))
        self.still = None
        if not self.stops or math.dist(stop, self.stops[-1]) >= STRIP_APART_M:
            self.stops.append(stop)
        if len(self.stops) >= STRIP_STOPS:
            self.stop(t_ms, None)

    def tick(self, t_ms):
        if t_ms - self.started_ms >= STRIP_LIMIT_MS:
            self.stop(t_ms, TIME_UP)

    def wave(self, t_ms):
        pass

    def stop(self, t_ms, reason):
        self.last_ms = t_ms
        self.stopped = reason
        self.running = False
        self.found = strips.place(self.stops, self.outline)
        if self.found and self.found["wall"] is not None:
            same = strips.overlapping(self.drawn, self.found["wall"], self.found["at"], self.found["length"])
            self.found["drawn"] = {"at": same[0]["at"], "length": same[0]["length"]} if same else None

    def snapshot(self):
        holding = self.still and min(1, (self.last_ms - self.still[1]) / STRIP_HOLD_MS)
        return {"kind": self.kind, "running": self.running, "stopped": self.stopped, "phase": self.phase(self.last_ms),
                "left_s": max(0, math.ceil((STRIP_READY_MS - (self.last_ms - self.started_ms)) / 1000)),
                "stops": [list(stop) for stop in self.stops], "holding": round(holding or 0, 1), "found": self.found}

    def result(self):
        found = self.found or {}
        return {"stops": len(self.stops), "took_ms": self.last_ms - self.started_ms, "stopped": self.stopped,
                **{key: found[key] for key in ("wall", "at", "length", "away_m", "walked_m", "left_out") if key in found}}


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


def from_radar(target, radar):
    """Metres from the radar, (x, y) in the room, to a target placed in the room."""
    return math.hypot(target.get("x_mm", 0) / 1000 - radar[0], target.get("y_mm", 0) / 1000 - radar[1])


class SeatTrial:
    """On a chair: a hand raised, a wave and a reach while sitting, standing up and sitting down. Each step is scored from
    3 s in, on the person nearest the radar: the posture read, a raised hand drawn or not, how far the figure moved off
    where it was while sitting, and any wave heard."""
    kind = "seat"

    def __init__(self, t_ms, radar=(0.0, 0.0)):
        self.radar = radar   # where the radar is in the room: the room's origin was taken for it (review C7-14, B-144)
        self.started_ms = t_ms
        self.tallies = [{"frames": 0, "posture": 0, "hand_frames": 0, "hand": 0, "waves": 0, "moved_m": 0.0, "seen": 0} for _ in SEAT_STEPS]
        self.where = [None] * len(SEAT_STEPS)
        self.reached = ("ready", 0)
        self.stopped = None
        self.running = True

    def phase(self, t_ms):
        since = t_ms - self.started_ms - READY_MS
        if since < 0:
            return "ready", 0
        number = since // STEP_MS
        return SEAT_STEPS[min(number, len(SEAT_STEPS) - 1)][0], number

    def _scored(self, t_ms):
        """The step whose scored part this time falls in, or None."""
        since = t_ms - self.started_ms - READY_MS
        number = since // STEP_MS
        if since < 0 or number >= len(SEAT_STEPS) or since % STEP_MS < SCORED_FROM_MS:
            return None
        return number

    def tick(self, t_ms):
        self.reached = self.phase(t_ms)
        if self.reached[1] >= len(SEAT_STEPS):
            self.reached = SEAT_STEPS[-1][0], len(SEAT_STEPS) - 1
            self.running = False

    def frame(self, targets, motion, t_ms, hands=()):
        self.tick(t_ms)
        number = self._scored(t_ms) if self.running else None
        if number is None or not targets:
            return
        person = min(targets, key=lambda target: from_radar(target, self.radar))
        _, posture, hand, _ = SEAT_STEPS[number]
        tally = self.tallies[number]
        tally["frames"] += 1
        tally["posture"] += person.get("posture") == posture
        if hand is not None:
            tally["hand_frames"] += 1
            tally["hand"] += any(h["track"] == person["id"] for h in hands) == hand
        spot = (person.get("x_mm", 0) / 1000, person.get("y_mm", 0) / 1000)
        if posture == SIT:
            self.where[number] = self.where[number] or spot
            tally["moved_m"] = max(tally["moved_m"], round(math.dist(spot, self.where[number]), 2))

    def wave(self, t_ms):
        since = t_ms - self.started_ms - READY_MS
        number = since // STEP_MS
        if since < 0 or number >= len(SEAT_STEPS):
            return
        if SEAT_STEPS[number][3]:
            self.tallies[number]["seen"] += 1
        else:
            self.tallies[number]["waves"] += 1

    def stop(self, t_ms, reason):
        self.tick(t_ms)
        self.stopped = reason
        self.running = False

    def _share(self, right, of):
        counted = [(t[right], t[of]) for t in self.tallies if t[of]]
        return round(sum(r for r, _ in counted) / sum(n for _, n in counted), 2) if counted else None

    def result(self):
        steps = [{"step": name, "at_ms": self.started_ms + READY_MS + number * STEP_MS, "posture": posture, "hand": hand,
                  "posture_right": round(t["posture"] / t["frames"], 2) if t["frames"] else None,
                  "hand_right": round(t["hand"] / t["hand_frames"], 2) if t["hand_frames"] else None,
                  "moved_m": t["moved_m"] if posture == SIT else None, "waves": t["waves"], "seen": t["seen"]}
                 for number, ((name, posture, hand, _), t) in enumerate(zip(SEAT_STEPS, self.tallies))]
        done = [step for step, t in zip(steps, self.tallies) if t["frames"]]
        return {"steps": done, "posture_right": self._share("posture", "frames"), "hand_right": self._share("hand", "hand_frames"),
                "moved_m": max((step["moved_m"] or 0 for step in done), default=None), "waves": sum(t["waves"] for t in self.tallies),
                "wave_seen": any(t["seen"] for t in self.tallies), "step_ms": STEP_MS, "scored_from_ms": SCORED_FROM_MS, "stopped": self.stopped}

    def snapshot(self):
        kind, number = self.reached
        result = self.result()
        return {"kind": self.kind, "running": self.running, "stopped": self.stopped, "phase": kind, "try": number + 1, "tries": len(SEAT_STEPS),
                "posture_right": result["posture_right"], "hand_right": result["hand_right"], "moved_m": result["moved_m"],
                "waves": result["waves"], "wave_seen": result["wave_seen"],
                "wrong": [step["step"] for step in result["steps"] if step["posture_right"] is not None and step["posture_right"] < .5]}


class PostureTrial:
    kind = "posture"

    def __init__(self, t_ms, radar=(0.0, 0.0)):
        self.radar = radar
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


class FallTrial:
    """On a mat: stand still, go down to the floor at the chime, lie still, get up. Times count from the chime that asked.
    The person is the track nearest the radar within FALL_NEAR_M of where they stood, whatever its number, because the
    tracker may drop someone lying still and start them again."""
    kind = "fall"

    def __init__(self, t_ms, radar=(0.0, 0.0)):
        self.radar = radar
        self.started_ms = t_ms
        self.reached = ("ready", 0)
        self.stood = []           # where they stood, frame by frame, in the stand step
        self.counts = {name: {"frames": 0, "posture": 0, "seen": 0} for name, _ in FALL_STEPS}
        self.floor_ms = self.up_ms = None
        self.asked_ms = self.alerted_ms = self.cleared_ms = None
        self.lost_ms = self.longest_lost_ms = 0
        self.gap_from = None
        self.frames = self.extra = 0
        self.now_ms = t_ms
        self.stopped = None
        self.running = True

    def _starts(self):
        start, starts = self.started_ms + FALL_READY_MS, {}
        for name, length in FALL_STEPS:
            starts[name] = start
            start += length
        return starts, start

    def phase(self, t_ms):
        starts, _ = self._starts()
        if t_ms < starts["stand"]:
            return "ready", 0
        for number, (name, length) in enumerate(FALL_STEPS):
            if t_ms < starts[name] + length:
                return name, number + 1
        return FALL_STEPS[-1][0], len(FALL_STEPS) + 1

    def tick(self, t_ms):
        self.now_ms = t_ms
        self.reached = self.phase(t_ms)
        if self.reached[1] > len(FALL_STEPS):
            self.reached = FALL_STEPS[-1][0], len(FALL_STEPS)
            if self.running:
                self._gap_ends(self._starts()[0]["up"])
            self.running = False

    def _spot(self):
        return (median(x for x, _ in self.stood), median(y for _, y in self.stood)) if self.stood else None

    def _gap_ends(self, t_ms):
        if self.gap_from is not None:
            gap = max(0, t_ms - self.gap_from)
            self.lost_ms += gap
            self.longest_lost_ms = max(self.longest_lost_ms, gap)
            self.gap_from = None

    def frame(self, targets, motion, t_ms):
        self.tick(t_ms)
        name, _ = self.reached
        if not self.running or name == "ready":
            return
        self.frames += 1
        self.extra += len(targets) >= 2
        starts, _ = self._starts()
        spot = None if name == "stand" else self._spot()
        near = [t for t in targets if spot is None or math.dist((t.get("x_mm", 0) / 1000, t.get("y_mm", 0) / 1000), spot) <= FALL_NEAR_M]
        person = min(near, key=lambda t: from_radar(t, self.radar)) if near else None
        tally = self.counts[name]
        tally["frames"] += 1
        if name == "lie" and person is None:
            self.gap_from = t_ms if self.gap_from is None else self.gap_from
        else:
            self._gap_ends(t_ms)
        if person is None:
            return
        tally["seen"] += 1
        posture = person.get("posture")
        if name == "stand":
            self.stood.append((person.get("x_mm", 0) / 1000, person.get("y_mm", 0) / 1000))
            tally["posture"] += posture == "stand"
        elif name in ("down", "lie"):
            if posture == "floor" and self.floor_ms is None:
                self.floor_ms = t_ms - starts["down"]
            tally["posture"] += posture == "floor"
        else:
            if posture == "stand" and self.up_ms is None:
                self.up_ms = t_ms - starts["up"]
            tally["posture"] += posture == "stand"

    def care(self, kind, t_ms):
        """What the care watch said, as the timeline got it."""
        if not self.running:
            return
        starts, _ = self._starts()
        if kind == "care.check" and self.asked_ms is None and t_ms >= starts["down"]:
            self.asked_ms = t_ms - starts["down"]
        elif kind == "care.alert" and self.alerted_ms is None and t_ms >= starts["down"]:
            self.alerted_ms = t_ms - starts["down"]
        elif kind == "care.cleared" and self.cleared_ms is None and t_ms >= starts["up"]:
            self.cleared_ms = t_ms - starts["up"]

    def wave(self, t_ms):
        pass

    def stop(self, t_ms, reason):
        self.tick(t_ms)
        self._gap_ends(t_ms)
        self.stopped = reason
        self.running = False

    def result(self):
        seconds = lambda ms: None if ms is None else round(ms / 1000, 1)
        share = lambda name: round(self.counts[name]["posture"] / self.counts[name]["seen"], 2) if self.counts[name]["seen"] else None
        lie = self.counts["lie"]
        spot = self._spot()
        return {"spot": spot and [round(spot[0], 2), round(spot[1], 2)], "range_m": spot and round(math.dist(spot, self.radar), 2),
                "stood_right": share("stand"), "floor_after_s": seconds(self.floor_ms), "floor_share": share("lie"),
                "lie_seen": round(lie["seen"] / lie["frames"], 2) if lie["frames"] else None,
                "lost_s": seconds(self.lost_ms), "longest_lost_s": seconds(self.longest_lost_ms),
                "asked_after_s": seconds(self.asked_ms), "alerted_after_s": seconds(self.alerted_ms),
                "up_after_s": seconds(self.up_ms), "cleared_after_s": seconds(self.cleared_ms),
                "extra_share": round(self.extra / self.frames, 2) if self.frames else None,
                "steps": [[name, length] for name, length in FALL_STEPS], "ready_ms": FALL_READY_MS, "stopped": self.stopped}

    def snapshot(self):
        name, number = self.reached
        starts, _ = self._starts()
        left = None
        if self.running and name != "ready":
            left = max(0, round((starts[name] + dict(FALL_STEPS)[name] - self.now_ms) / 1000))
        result = self.result()
        return {"kind": self.kind, "running": self.running, "stopped": self.stopped, "phase": name, "try": number, "tries": len(FALL_STEPS),
                "left_s": left, "on_floor": self.floor_ms is not None, "asked": self.asked_ms is not None, "alerted": self.alerted_ms is not None,
                **{key: result[key] for key in ("floor_after_s", "floor_share", "lie_seen", "lost_s", "longest_lost_s", "asked_after_s",
                                                "alerted_after_s", "up_after_s", "cleared_after_s", "extra_share", "range_m", "stood_right")}}


class FullTrial:
    """Everything in one go beside a chair and a mat: standing, a hand up standing, sitting, a hand up sitting, standing
    up, going down to the floor, lying still, struggling down there, waving for help from the floor and getting up. Each
    step is scored from FULL_SCORED_FROM_MS in, on the person nearest the radar: the posture read and, where one was asked
    for, the raised hand drawn or not. The care watch is scored from the chime to go down: when it asked and when it told
    staff, whether anything on the floor ended the concern, which it must not, whether the wave from the floor was passed
    on, and how soon getting up ended it. Waves heard where none was made are counted."""
    kind = "full"

    def __init__(self, t_ms, radar=(0.0, 0.0)):
        self.radar = radar
        self.started_ms = t_ms
        self.tallies = [{"frames": 0, "posture": 0, "hand_frames": 0, "hand": 0, "extra": 0, "waves": 0} for _ in FULL_STEPS]
        self.reached = ("ready", 0)
        self.asked_ms = self.alerted_ms = self.up_cleared_ms = None
        self.cleared_down = []    # steps on the floor in which the concern ended
        self.passed_on = 0        # waves from the floor passed on as a call for help
        self.stopped = None
        self.running = True

    def _starts(self):
        start, starts = self.started_ms + FULL_READY_MS, []
        for _, _, _, length in FULL_STEPS:
            starts.append(start)
            start += length
        return starts, start

    def _step(self, t_ms):
        """The number of the step this time falls in, or None before the first and after the last."""
        starts, end = self._starts()
        if t_ms < starts[0] or t_ms >= end:
            return None
        return max(number for number, start in enumerate(starts) if start <= t_ms)

    def phase(self, t_ms):
        number = self._step(t_ms)
        if number is None:
            return ("ready", 0) if t_ms < self._starts()[0][0] else (FULL_STEPS[-1][0], len(FULL_STEPS) + 1)
        return FULL_STEPS[number][0], number + 1

    def tick(self, t_ms):
        self.reached = self.phase(t_ms)
        if self.reached[1] > len(FULL_STEPS):
            self.reached = FULL_STEPS[-1][0], len(FULL_STEPS)
            self.running = False

    def frame(self, targets, motion, t_ms, hands=()):
        self.tick(t_ms)
        number = self._step(t_ms) if self.running else None
        if number is None or t_ms - self._starts()[0][number] < (FULL_LATE_MS if FULL_STEPS[number][0] in FULL_LATE else FULL_SCORED_FROM_MS):
            return
        tally = self.tallies[number]
        tally["frames"] += 1
        tally["extra"] += len(targets) >= 2
        if not targets:
            return
        person = min(targets, key=lambda target: from_radar(target, self.radar))
        _, posture, hand, _ = FULL_STEPS[number]
        tally["posture"] += person.get("posture") == posture
        if hand is not None:
            tally["hand_frames"] += 1
            tally["hand"] += any(h["track"] == person["id"] for h in hands) == hand

    def care(self, kind, t_ms):
        if not self.running:
            return
        starts, _ = self._starts()
        down, up = starts[FULL_DOWN], starts[FULL_UP]
        number = self._step(t_ms)
        if kind == "care.check" and self.asked_ms is None and t_ms >= down:
            self.asked_ms = t_ms - down
        elif kind == "care.alert" and self.alerted_ms is None and t_ms >= down:
            self.alerted_ms = t_ms - down
        elif kind == "care.waved" and number is not None and FULL_STEPS[number][1] == "floor":
            self.passed_on += 1   # struggling down there is waved for help as much as the wave asked for
        elif kind == "care.cleared" and number is not None:
            if down <= t_ms < up and t_ms - down >= FULL_SCORED_FROM_MS:
                self.cleared_down.append(FULL_STEPS[number][0])
            elif t_ms >= up and self.up_cleared_ms is None:
                self.up_cleared_ms = t_ms - up

    def wave(self, t_ms):
        """A wave heard where none was made counts against it. On the floor any wave is a call for help."""
        number = self._step(t_ms)
        if number is not None and FULL_STEPS[number][1] != "floor":
            self.tallies[number]["waves"] += 1

    def stop(self, t_ms, reason):
        self.tick(t_ms)
        self.stopped = reason
        self.running = False

    def _share(self, right, of, names=None):
        counted = [(t[right], t[of]) for (name, *_), t in zip(FULL_STEPS, self.tallies) if t[of] and (names is None or name in names)]
        return round(sum(r for r, _ in counted) / sum(n for _, n in counted), 2) if counted else None

    def result(self):
        seconds = lambda ms: None if ms is None else round(ms / 1000, 1)
        starts, _ = self._starts()
        steps = [{"step": name, "at_ms": start, "posture": posture, "hand": hand,
                  "posture_right": round(t["posture"] / t["frames"], 2) if t["frames"] else None,
                  "hand_right": round(t["hand"] / t["hand_frames"], 2) if t["hand_frames"] else None,
                  "extra": round(t["extra"] / t["frames"], 2) if t["frames"] else None, "waves": t["waves"]}
                 for (name, posture, hand, _), t, start in zip(FULL_STEPS, self.tallies, starts)]
        floor = [name for name, posture, *_ in FULL_STEPS if posture == "floor"]
        return {"steps": [step for step, t in zip(steps, self.tallies) if t["frames"]],
                "posture_right": self._share("posture", "frames"), "floor_right": self._share("posture", "frames", floor),
                "hand_right": self._share("hand", "hand_frames"), "extra_share": self._share("extra", "frames"),
                "asked_after_s": seconds(self.asked_ms), "alerted_after_s": seconds(self.alerted_ms),
                "cleared_down": self.cleared_down, "passed_on": self.passed_on, "up_cleared_after_s": seconds(self.up_cleared_ms),
                "waves": sum(t["waves"] for t in self.tallies), "scored_from_ms": FULL_SCORED_FROM_MS, "stopped": self.stopped}

    def snapshot(self):
        name, number = self.reached
        result = self.result()
        starts, _ = self._starts()
        return {"kind": self.kind, "running": self.running, "stopped": self.stopped, "phase": name, "try": number, "tries": len(FULL_STEPS),
                "asked": self.asked_ms is not None, "alerted": self.alerted_ms is not None,
                "wrong": [step["step"] for step in result["steps"] if step["posture_right"] is not None and step["posture_right"] < .5],
                **{key: result[key] for key in ("posture_right", "floor_right", "hand_right", "extra_share", "asked_after_s", "alerted_after_s",
                                                "cleared_down", "passed_on", "up_cleared_after_s", "waves")}}
