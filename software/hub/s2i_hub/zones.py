"""Tracks in, zone events and occupancy out. Pure logic on the frame's own time.

Occupied means a track is in the zone, not a confirmed person. Empty is only ever an observation:
fresh frames with nothing in the zone. Without fresh frames a zone is Unknown (SRS-03)."""
import math

# Which of overlapping areas holds someone (holding): the rest areas, whose rules keep the floor rules off
# someone low on them, before the rest (B-049)
HOLDING_FIRST = {"sofa": 0, "bed": 1, "seat": 2}

MARGIN_M = .15           # a track must clear the edge by this much to count as leaving
ENTER_MS = 300
LEAVE_MS = 1000
EMPTY_MS = 10_000        # GTRACK can lose a still person for a moment
MOVING_M_S = .2
UNKNOWN, OCCUPIED, EMPTY = "unknown", "occupied", "empty"


def contains(zone, x, y, margin=0):
    return (zone["x0"] - margin <= x <= zone["x1"] + margin
            and zone["y0"] - margin <= y <= zone["y1"] + margin)


def heading(target):
    """Direction of travel in radar terms, or None for a track that is barely moving."""
    vx, vy = target.get("vx_mm_s", 0) / 1000, target.get("vy_mm_s", 0) / 1000
    if math.hypot(vx, vy) < MOVING_M_S:
        return None
    if abs(vy) >= abs(vx):
        return "away" if vy > 0 else "toward"
    return "right" if vx > 0 else "left"


class Presence:
    def __init__(self, t_ms):
        self.first_ms = t_ms
        self.outside_ms = None
        self.confirmed = False
        self.last = None


class ZoneEngine:
    def __init__(self, zones=()):
        self.set_zones(zones)

    def set_zones(self, zones):
        self.zones = list(zones)
        self.present = {}        # (zone id, track id) -> Presence
        self.departed = {}       # (zone id, track id) -> (where it was last seen, when it went), of those that left in the last frame
        self.state = {z["id"]: UNKNOWN for z in self.zones}
        self.since = {z["id"]: None for z in self.zones}
        self.last_seen = {}
        self.observed_ms = None

    def _set(self, zone, state, t_ms):
        was = self.state[zone["id"]]
        if was == state:
            return []
        self.state[zone["id"]] = state
        self.since[zone["id"]] = t_ms
        return [("zone.state", {"zone": zone["id"], "name": zone["name"], "kind": zone["kind"], "state": state, "was": was})]

    def _presence(self, zone, target, t_ms):
        key = (zone["id"], target["id"])
        x, y = target.get("x_mm", 0) / 1000, target.get("y_mm", 0) / 1000
        presence = self.present.get(key)
        if presence is None:
            if contains(zone, x, y):
                self.present[key] = Presence(t_ms)
            return []
        presence.last = target
        if not presence.confirmed:
            if not contains(zone, x, y):
                del self.present[key]
            elif t_ms - presence.first_ms >= ENTER_MS:
                presence.confirmed = True
                return [("zone.entered", {"zone": zone["id"], "name": zone["name"], "kind": zone["kind"], "track": target["id"],
                                          "heading": heading(target)})]
            return []
        presence.outside_ms = None if contains(zone, x, y, MARGIN_M) else presence.outside_ms or t_ms
        return []

    def _departures(self, seen, t_ms):
        notes = []
        for key, presence in list(self.present.items()):
            zone_id, track = key
            if track not in seen:
                if not presence.confirmed:
                    del self.present[key]
                    continue
                presence.outside_ms = presence.outside_ms or t_ms
            if presence.outside_ms is None or t_ms - presence.outside_ms < LEAVE_MS:
                continue
            del self.present[key]
            zone = next(z for z in self.zones if z["id"] == zone_id)
            last = presence.last or {}
            self.departed[key] = (last, presence.outside_ms)
            lost = track not in seen and contains(zone, last.get("x_mm", 0) / 1000, last.get("y_mm", 0) / 1000, MARGIN_M)
            notes.append(("zone.left", {"zone": zone_id, "name": zone["name"], "kind": zone["kind"], "track": track, "lost": lost, "stayed_ms": t_ms - presence.first_ms,
                                        "heading": heading(presence.last) if presence.last else None}))
        return notes

    def frame(self, targets, t_ms):
        self.observed_ms = self.observed_ms or t_ms
        self.departed = {}
        notes = []
        for zone in self.zones:
            for target in targets:
                notes += self._presence(zone, target, t_ms)
        notes += self._departures({t["id"] for t in targets}, t_ms)
        for zone in self.zones:
            inside = any(z == zone["id"] and p.confirmed for (z, _), p in self.present.items())
            if inside:
                self.last_seen[zone["id"]] = t_ms
                notes += self._set(zone, OCCUPIED, t_ms)
            elif t_ms - self.last_seen.get(zone["id"], self.observed_ms) >= EMPTY_MS:
                notes += self._set(zone, EMPTY, t_ms)
        return notes

    def no_data(self, t_ms):
        """Frames stopped. What was in each zone is no longer known, in either direction."""
        self.present.clear()
        self.last_seen.clear()
        self.observed_ms = None
        notes = []
        for zone in self.zones:
            notes += self._set(zone, UNKNOWN, t_ms)
        return notes

    def holding(self, track):
        """The zone this track has been confirmed in, or None. Areas may overlap: the one whose rules come first by its
        kind, a sofa before a bed before a seat before anything else, then the first drawn. Taken in the order drawn, a
        path drawn first over a sofa read someone lying on the sofa on the floor, and a sofa drawn first over a path left
        the path to the sofa rules: the same room told apart by which was drawn first (review of 11/23, B-049)."""
        held = [z for z in self.zones if (z["id"], track) in self.present and self.present[z["id"], track].confirmed]
        return min(held, key=lambda z: HOLDING_FIRST.get(z.get("kind"), len(HOLDING_FIRST)), default=None)

    @property
    def watching(self):
        return self.observed_ms is not None

    def snapshot(self):
        result = []
        for zone in self.zones:
            tracks = sorted(t for (z, t), p in self.present.items() if z == zone["id"] and p.confirmed)
            result.append({**zone, "state": self.state[zone["id"]], "since_ms": self.since[zone["id"]],
                           "tracks": tracks})
        return result
