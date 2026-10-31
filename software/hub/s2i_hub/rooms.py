"""Room layouts in radar coordinates, in metres: x to the radar's right, y away from it.
Every save is a new numbered file, so an earlier layout is never overwritten."""
import json
from pathlib import Path

ROOM_ID = "default"
ZONE_KINDS = ("bed", "bathroom", "door", "path", "curtain", "other")

# Zones that fit the demo room model. A new room starts from these.
TEMPLATE = [
    {"id": "entry", "name": "Entry", "kind": "door", "x0": 2.8, "y0": .7, "x1": 3.9, "y1": 2.2},
    {"id": "walkway", "name": "Walkway", "kind": "path", "x0": -.2, "y0": 1.5, "x1": 2.7, "y1": 3.1},
    {"id": "bedside", "name": "Bedside", "kind": "bed", "x0": -.5, "y0": 3.3, "x1": 1.25, "y1": 5.3},
    {"id": "bathroom-door", "name": "Bathroom door", "kind": "bathroom", "x0": 1.75, "y0": 3.05, "x1": 3.1, "y1": 3.75},
    {"id": "window", "name": "Window", "kind": "curtain", "x0": -3.9, "y0": 2, "x1": -2.9, "y1": 4.8},
]


class Rooms:
    def __init__(self, directory: Path):
        self.directory = directory / ROOM_ID
        self.directory.mkdir(parents=True, exist_ok=True)
        paths = self._paths()
        self.layout = self._read(paths[-1]) if paths else {"room": ROOM_ID, "version": 0, "saved_ms": None, "zones": TEMPLATE}

    def _paths(self):
        return sorted(self.directory.glob("v*.json"))

    @staticmethod
    def _read(path):
        return json.loads(path.read_text(encoding="utf-8"))

    def current(self):
        return self.layout

    def versions(self):
        return [{key: layout[key] for key in ("version", "saved_ms")} | {"zones": len(layout["zones"])}
                for layout in map(self._read, self._paths())]

    def get(self, version):
        path = self.directory / f"v{version:04d}.json"
        return self._read(path) if path.is_file() else None

    def save(self, zones, t_ms):
        version = self.layout["version"] + 1
        self.layout = {"room": ROOM_ID, "version": version, "saved_ms": t_ms, "zones": zones}
        (self.directory / f"v{version:04d}.json").write_text(json.dumps(self.layout, indent=1), encoding="utf-8")
        return self.layout
