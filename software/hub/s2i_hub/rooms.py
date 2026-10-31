"""Room layouts in radar coordinates, in metres: x to the radar's right, y away from it.
Each different layout is one numbered file that never changes. Going back moves a pointer to an
earlier file, so it adds nothing, and a layout that already exists is used again."""
import json
from pathlib import Path

ROOM_ID = "default"
ZONE_KINDS = ("bed", "seat", "bathroom", "door", "path", "curtain", "other")

# Zones that fit the demo room model. A new room starts from these.
TEMPLATE = [
    {"id": "entry", "name": "Entry", "kind": "door", "x0": 2.8, "y0": .7, "x1": 3.9, "y1": 2.2},
    {"id": "walkway", "name": "Walkway", "kind": "path", "x0": -.2, "y0": 1.5, "x1": 2.7, "y1": 3.1},
    {"id": "bedside", "name": "Bedside", "kind": "bed", "x0": -.5, "y0": 3.3, "x1": 1.25, "y1": 5.3},
    {"id": "bathroom-door", "name": "Bathroom door", "kind": "bathroom", "x0": 1.75, "y0": 3.05, "x1": 3.1, "y1": 3.75},
    {"id": "window", "name": "Window", "kind": "curtain", "x0": -3.9, "y0": 3, "x1": -2.75, "y1": 4.9},
]


class Rooms:
    def __init__(self, directory: Path):
        self.directory = directory / ROOM_ID
        self.directory.mkdir(parents=True, exist_ok=True)
        self.pointer = self.directory / "current.txt"
        self.layout = self._in_use()

    def _paths(self):
        return sorted(self.directory.glob("v*.json"))

    @staticmethod
    def _read(path):
        return json.loads(path.read_text(encoding="utf-8"))

    def _in_use(self):
        paths = self._paths()
        if not paths:
            return {"room": ROOM_ID, "version": 0, "saved_ms": None, "zones": TEMPLATE}
        pointed = self.pointer.read_text(encoding="utf-8").strip() if self.pointer.is_file() else ""
        return (self.get(int(pointed)) if pointed.isdigit() else None) or self._read(paths[-1])

    def _distinct(self):
        """Earliest first. Older Hubs wrote a copy each time they went back, so copies can exist."""
        layouts = {}
        for layout in map(self._read, self._paths()):
            layouts.setdefault(json.dumps(layout["zones"], sort_keys=True), layout)
        return list(layouts.values())

    def current(self):
        return self.layout

    def versions(self):
        return [{"version": layout["version"], "saved_ms": layout["saved_ms"], "zones": len(layout["zones"]),
                 "in_use": layout["zones"] == self.layout["zones"]} for layout in self._distinct()]

    def get(self, version):
        path = self.directory / f"v{version:04d}.json"
        return self._read(path) if path.is_file() else None

    def use(self, version):
        self.layout = self.get(version)
        self.pointer.write_text(str(version), encoding="utf-8")
        return self.layout

    def save(self, zones, t_ms):
        known = next((layout for layout in self._distinct() if layout["zones"] == zones), None)
        if known:
            return self.use(known["version"])
        paths = self._paths()
        version = self._read(paths[-1])["version"] + 1 if paths else 1
        layout = {"room": ROOM_ID, "version": version, "saved_ms": t_ms, "zones": zones}
        (self.directory / f"v{version:04d}.json").write_text(json.dumps(layout, indent=1), encoding="utf-8")
        return self.use(version)
