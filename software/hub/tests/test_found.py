"""Plain cases of what the properties in test_properties.py found. These run without hypothesis."""
from datetime import datetime
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.settings import DEFAULTS, merged
from s2i_hub.state import GatewayState

NOON = int(datetime(2026, 11, 2, 12, 0).timestamp() * 1000)
BATH = {"id": "bath", "name": "Bathroom", "kind": "bathroom", "x0": -1, "y0": 0, "x1": 1, "y1": 3}


def kinds(notes):
    return [kind for kind, _ in notes]


def frame(seq, *targets, boot=1):
    return {"kind": p.TARGETS, "gateway_boot_id": boot, "gateway_seq": seq, "gateway_uptime_ms": 1000, "source": "live_radar", "seq": seq,
            "frame": seq, "targets": list(targets)}


def person(track=1, x_mm=0, y_mm=2000, **fields):
    return {"id": track, "x_mm": x_mm, "y_mm": y_mm, **fields}


class State(unittest.TestCase):
    def state(self, zones=(), **change):
        state = GatewayState("gw", "gateway", zones=zones, settings=merged(DEFAULTS, change))
        state.connection(True, NOON)
        return state

    def test_the_routines_hear_when_the_gateway_goes(self):
        state = self.state([BATH], routines={"bathroom_on": True, "bathroom_s": 60})
        for i in range(10):
            state.packet(frame(i + 1, person()), NOON + i * 100)
        self.assertIsNotNone(state.routines.visit)
        state.connection(False, NOON + 1000, "No data for 4 s")
        self.assertIsNone(state.routines.visit)
        notes = [note for i in range(120) for note in state.tick(NOON + 1000 + i * 1000)]
        self.assertNotIn("routine.raised", kinds(notes))


if __name__ == "__main__":
    unittest.main()
