"""Room layouts in radar coordinates, in metres: x to the radar's right, y away from it.
Each different layout is one numbered file that never changes. Going back moves a pointer to an
earlier file, so it adds nothing, and a layout that already exists is used again."""
import json
import math
import os
from pathlib import Path
import sys

ROOM_ID = "default"
ZONE_KINDS = ("bed", "seat", "sofa", "bathroom", "door", "path", "curtain", "other")

# Zones that fit the demo room model. A new room starts from these.
TEMPLATE = [
    {"id": "entry", "name": "Entry", "kind": "door", "x0": 2.8, "y0": .7, "x1": 3.9, "y1": 2.2},
    {"id": "walkway", "name": "Walkway", "kind": "path", "x0": -.2, "y0": 1.5, "x1": 2.7, "y1": 3.1},
    {"id": "bedside", "name": "Bedside", "kind": "bed", "x0": -.5, "y0": 3.3, "x1": 1.25, "y1": 5.3},
    {"id": "bathroom-door", "name": "Bathroom door", "kind": "bathroom", "x0": 1.75, "y0": 3.05, "x1": 3.1, "y1": 3.75},
    {"id": "window", "name": "Window", "kind": "curtain", "x0": -3.9, "y0": 3, "x1": -2.75, "y1": 4.9},
]


HEIGHT_UNITS = ("m", "cm", "in", "ft")   # how the height was entered, to show it back the same way
RADAR_HEIGHT_M = (.3, 4.0)


ITEM_TYPES = ("bed", "nightstand", "desk", "chair", "armchair", "sofa", "wardrobe", "table", "tv", "plant", "lamp", "rug",
              "bath", "shower", "toilet", "sink")
OPENING_TYPES = ("door", "window")
DEFAULT_RADAR = {"x": 0.0, "y": 0.0, "heading": 0.0, "range": 6.2, "fov": 140.0, "height": 1.59}   # 62.5 in, moved 11/20 (1.63 m on 11/4)


def in_room(outline, x, y, margin=0):
    """Is this point within the outline, or within margin of its walls?"""
    inside = False
    near = False
    for (ax, ay), (bx, by) in zip(outline, outline[1:] + outline[:1]):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            inside = not inside
        across, up = bx - ax, by - ay
        span = across * across + up * up
        along = max(0, min(1, ((x - ax) * across + (y - ay) * up) / span)) if span else 0
        near = near or math.hypot(x - ax - along * across, y - ay - along * up) <= margin
    return inside or near


def crossing(a, b, c, d):
    """True if segment ab properly crosses segment cd."""
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def tangled(outline):
    """True if any two walls cross, which no real room does."""
    walls = list(zip(outline, outline[1:] + outline[:1]))
    return any(crossing(*walls[i], *walls[j]) for i in range(len(walls)) for j in range(i + 2, len(walls))
               if not (i == 0 and j == len(walls) - 1))


def shortest_wall(outline):
    return min(math.dist(a, b) for a, b in zip(outline, outline[1:] + outline[:1]))


def floor_area(outline):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(outline, outline[1:] + outline[:1]))) / 2


def _stored(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def _numbers(row, keys):
    return isinstance(row, dict) and all(type(row.get(key)) in (int, float) and abs(row[key]) < 2 ** 53 for key in keys)


def _good_layout(layout, path):
    return (isinstance(layout, dict) and type(layout.get("version")) is int and path.name == f"v{layout['version']:04d}.json"
            and isinstance(layout.get("zones"), list)
            and all(_numbers(zone, ("x0", "y0", "x1", "y1")) and all(isinstance(zone.get(key), str) for key in ("id", "name", "kind")) for zone in layout["zones"]))


def _write(path, text):
    """Whole or not at all: a power cut mid-write leaves the old file, not half a new one that reads as no room."""
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def _good_height(row):
    return (_numbers(row, ("height",)) and RADAR_HEIGHT_M[0] <= row["height"] <= RADAR_HEIGHT_M[1]
            and row.get("unit") in HEIGHT_UNITS)


def _finite(value):
    """No Infinity or NaN anywhere in it: one door at Infinity saved, and the room could never be read again (sixth
    review, 11/21)."""
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(map(_finite, value.values()))
    if isinstance(value, list):
        return all(map(_finite, value))
    return True


def _good_shape(shape):
    return (isinstance(shape, dict) and _numbers(shape.get("radar"), DEFAULT_RADAR) and isinstance(shape.get("outline"), list)
            and all(isinstance(corner, list) and len(corner) == 2 and _numbers(dict(enumerate(corner)), (0, 1)) for corner in shape["outline"])
            and _finite(shape))


def _good_strip(strip, walls):
    """A light strip as the page saves one (api.LightStrip): on a wall the room has, with numbers that are numbers."""
    if not isinstance(strip, dict):
        return False
    wall, leds = strip.get("wall"), strip.get("leds", 1)
    numbers = [strip.get(key, 0) for key in ("at", "length", "height")]
    return (isinstance(wall, int) and not isinstance(wall, bool) and 0 <= wall < walls
            and isinstance(leds, int) and not isinstance(leds, bool) and leds >= 1
            and all(isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n) and n >= 0 for n in numbers)
            and _finite(strip)
            and strip.get("length", 0) > 0)


def _strips_kept(shape):
    """The room with only the light strips that can be used: one written wrong (by hand, or by an older Hub) stopped the
    page's state, the light strip and the alarm light that follow it (review of 11/23, B-099)."""
    if "lights" not in shape:
        return shape
    strips = shape["lights"]
    if strips is None:
        return {**shape, "lights": []}   # null, as an older Hub or a hand wrote it, is none (Codex's review 12)
    walls = len(shape["outline"])
    kept = [strip for strip in strips if _good_strip(strip, walls)] if isinstance(strips, list) else []
    if not isinstance(strips, list) or len(kept) != len(strips):
        print(f"rooms: {(len(strips) if isinstance(strips, list) else 1) - len(kept)} light strip entry(ies) could not be "
              f"used and were left out", file=sys.stderr, flush=True)
    return {**shape, "lights": kept}


class Rooms:
    """A file a power loss cut short is passed over, so the Hub still starts, on the last good layout."""

    def __init__(self, directory: Path):
        self.directory = directory / ROOM_ID
        self.directory.mkdir(parents=True, exist_ok=True)
        self.pointer = self.directory / "current.txt"
        self.layout = self._in_use()
        self.shape_path = self.directory / "shape.json"
        shape = _stored(self.shape_path) if self.shape_path.is_file() else None
        # the strips first: one at NaN failed the whole room's check, and the walls and radar went with it (Codex's
        # review 11, B-099)
        if isinstance(shape, dict) and isinstance(shape.get("outline"), list) and "lights" in shape:
            shape = _strips_kept(shape)
        self.shape = shape if _good_shape(shape) else None
        # The radar's height as someone entered it, drawn room or not: standing, sitting and the floor are told from it
        self.height_path = self.directory / "radar.json"
        height = _stored(self.height_path) if self.height_path.is_file() else None
        self.height = height if _good_height(height) else None
        if self.height is None and self.shape and _good_height({"height": self.shape["radar"]["height"], "unit": "m"}):
            self.height = {"height": self.shape["radar"]["height"], "unit": "m"}   # entered with the room, before radar.json

    def _paths(self):
        return [path for path in sorted(self.directory.glob("v*.json")) if self._read(path)]

    @staticmethod
    def _read(path):
        layout = _stored(path)
        return layout if _good_layout(layout, path) else None

    def _in_use(self):
        paths = self._paths()
        if not paths:
            return {"room": ROOM_ID, "version": 0, "saved_ms": None, "zones": TEMPLATE}
        pointed = self.pointer.read_text(encoding="utf-8", errors="replace").strip() if self.pointer.is_file() else ""
        return (self.get(int(pointed)) if pointed.isdecimal() else None) or self._read(paths[-1])

    def _distinct(self):
        """Earliest first. Older Hubs wrote a copy each time they went back, so copies can exist."""
        layouts = {}
        for layout in map(self._read, self._paths()):
            layouts.setdefault(json.dumps(layout["zones"], sort_keys=True), layout)
        return list(layouts.values())

    def current(self):
        return self.layout

    def radar(self):
        """Where the radar stands in the room. The sample room has it at the origin, looking along y. The height is the
        one entered, if one was."""
        radar = self.shape["radar"] if self.shape else DEFAULT_RADAR
        return {**radar, "height": self.height["height"]} if self.height else radar

    def set_height(self, height, unit):
        """The radar's height in metres, and the unit it was entered in. A drawn room takes it too."""
        self.height = {"height": round(height, 4), "unit": unit}
        _write(self.height_path, json.dumps(self.height))
        if self.shape:
            self.shape = {**self.shape, "radar": {**self.shape["radar"], "height": self.height["height"]}}
            _write(self.shape_path, json.dumps(self.shape, indent=1))
        return self.height

    def walls(self):
        """The outline of a room someone has drawn. The sample room has none worth trusting."""
        return [tuple(corner) for corner in self.shape["outline"]] if self.shape else None

    @property
    def previous_path(self):
        return self.shape_path.with_name("shape.previous.json")

    def previous(self):
        """The room drawn before going back to the sample room, or None."""
        shape = _stored(self.previous_path) if self.previous_path.is_file() else None
        return shape if _good_shape(shape) else None

    def save_shape(self, shape):
        """Going back to the sample room keeps the height entered; a drawn room's height is the one entered from now. The
        room drawn is set aside, not deleted: going back took it away for good at one click (sixth review, 11/21)."""
        if shape is None and self.shape is not None:
            _write(self.previous_path, json.dumps(self.shape, indent=1))
        self.shape = shape
        if shape is None:
            self.shape_path.unlink(missing_ok=True)
        else:
            _write(self.shape_path, json.dumps(shape, indent=1))
            # A room saved with the height nobody entered is not someone entering it: the default became "entered", and
            # the warning that postures are read from an unmeasured height went away (sixth review, 11/21)
            entered = self.height["height"] if self.height else DEFAULT_RADAR["height"]
            if shape["radar"]["height"] != entered:
                self.set_height(shape["radar"]["height"], self.height["unit"] if self.height else "m")
        return shape

    def versions(self):
        return [{"version": layout["version"], "saved_ms": layout["saved_ms"], "zones": len(layout["zones"]),
                 "in_use": layout["zones"] == self.layout["zones"]} for layout in self._distinct()]

    def get(self, version):
        path = self.directory / f"v{version:04d}.json"
        return self._read(path) if path.is_file() else None

    def use(self, version):
        self.layout = self.get(version)
        _write(self.pointer, str(version))
        return self.layout

    def save(self, zones, t_ms):
        known = next((layout for layout in self._distinct() if layout["zones"] == zones), None)
        if known:
            return self.use(known["version"])
        paths = self._paths()
        version = self._read(paths[-1])["version"] + 1 if paths else 1
        layout = {"room": ROOM_ID, "version": version, "saved_ms": t_ms, "zones": zones}
        _write(self.directory / f"v{version:04d}.json", json.dumps(layout, indent=1))
        return self.use(version)
