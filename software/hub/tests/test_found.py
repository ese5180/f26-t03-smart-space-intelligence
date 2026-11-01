"""Plain cases of what the properties in test_properties.py found. These run without hypothesis."""
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.care import CareWatch
from s2i_hub.hub import Config, Hub
from s2i_hub.postures import Postures
from s2i_hub.settings import DEFAULTS, merged
from s2i_hub.state import GatewayState
from s2i_hub.store import Timeline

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

    def test_a_frame_after_a_long_silence_is_not_a_long_look(self):
        state = self.state([BATH])
        state.packet(frame(1), NOON)
        state.packet(frame(2), NOON + 15_000)
        self.assertEqual(state.zones.snapshot()[0]["state"], "unknown")

    def test_a_computer_waking_up_tells_nobody_that_someone_has_not_moved(self):
        state = self.state(care={"check_s": 5, "alert_s": 10})
        for i in range(30):
            state.packet(frame(i + 1, person()), NOON + i * 100)
        notes = state.packet(frame(40, person()), NOON + 3_600_000)
        self.assertEqual([kind for kind in kinds(notes) if kind in ("care.check", "care.alert")], [])

    def test_frames_stopping_right_after_a_new_layout_still_end_a_concern(self):
        state = self.state([BATH], care={"check_s": 1, "alert_s": 3})
        for i in range(20):
            state.packet(frame(i + 1, person()), NOON + i * 100)
        self.assertIsNotNone(state.snapshot(NOON + 2000)["care"])
        state.zones.set_zones([])
        state.tick(NOON + 6000)
        self.assertIsNone(state.snapshot(NOON + 6000)["care"])

    def test_a_restart_with_no_version_heard_yet_is_not_an_update(self):
        state = self.state()
        state.packet({"kind": p.GATEWAY_INFO, "gateway_boot_id": 1, "gateway_seq": 1, "gateway_uptime_ms": 1, "version": "0.2.1", "confirmed": True, "build_id": "00"}, NOON)
        notes = state.packet(frame(0, boot=2), NOON + 5000)
        self.assertIn("gateway.restart_done", kinds(notes))
        self.assertNotIn("gateway.updated", kinds(notes))


class Care(unittest.TestCase):
    def setUp(self):
        self.care = CareWatch(check_s=10, alert_s=30, abrupt_check_s=2, abrupt_alert_s=5)

    def still(self, seconds, start_ms, posture=None, x_mm=1000):
        notes = []
        for i in range(seconds * 10):
            notes += self.care.frame([person(x_mm=x_mm)], None, lambda track: False, start_ms + i * 100, posture=lambda track: posture)
        return notes

    def blink(self, t_ms):
        return self.care.frame([], None, lambda track: False, t_ms)

    def test_a_track_that_blinks_is_not_lost_and_still_reaches_staff(self):
        self.still(5, NOON)
        self.blink(NOON + 5000)
        self.assertEqual(kinds(self.still(30, NOON + 5100)), ["care.check", "care.alert"])
        self.assertFalse(self.care.watches[1].lost)

    def test_a_track_back_in_view_keeps_its_concern_from_a_new_one_beside_it(self):
        self.still(12, NOON)
        self.blink(NOON + 12_000)
        self.care.frame([person(track=0, x_mm=1200), person()], None, lambda track: False, NOON + 12_100)
        self.assertEqual(self.care.snapshot(NOON + 12_100)["track"], 1)

    def test_a_blink_after_someone_has_looked_asks_nobody(self):
        self.still(12, NOON)
        self.care.acknowledge()
        self.blink(NOON + 12_000)
        self.assertEqual(self.still(40, NOON + 12_100), [])

    def test_a_person_kept_quiet_about_does_not_stay_kept_quiet_about_for_ever(self):
        self.still(12, NOON)
        self.care.acknowledge()
        self.blink(NOON + 12_000)
        self.blink(NOON + 60_000)
        self.assertEqual(self.care.watches, {})

    def test_a_wave_for_help_is_passed_on_in_each_new_concern(self):
        self.still(3, NOON, "floor")
        self.assertEqual(kinds(self.care.waved(1)), ["care.waved"])
        self.care.acknowledge()
        self.still(1, NOON + 3000, x_mm=3000)
        self.still(1, NOON + 4000)
        self.still(3, NOON + 5000, "floor")
        self.assertEqual(kinds(self.care.waved(1)), ["care.waved"])


class Heights(unittest.TestCase):
    def test_a_new_track_takes_nothing_from_one_still_in_the_frame(self):
        postures = Postures()
        for i in range(40):
            postures.frame([person(z_mm=-1040)], 1.46, NOON + i * 100)
        postures.frame([person(track=0, x_mm=200, z_mm=-1040), person(z_mm=-1040)], 1.46, NOON + 4000)
        self.assertEqual((postures.of(0), postures.of(1)), (None, "floor"))

    def test_the_clock_going_back_does_not_hold_up_someone_reaching_the_floor(self):
        postures = Postures()
        for i in range(40):
            postures.frame([person(z_mm=-170)], 1.46, NOON + i * 100)
        for i in range(40):
            postures.frame([person(z_mm=-1040)], 1.46, NOON - 60_000 + i * 100)
        self.assertEqual(postures.of(1), "floor")


class HubCases(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.hub = Hub(Config(Path(self.folder.name)))
        self.hub.timeline = Timeline(Path(self.folder.name, "hub.db"))
        self.addCleanup(self.hub.timeline.close)
        self.addCleanup(self.hub.recorder.close)
        self.hub.settings.update({"routines": {"bathroom_on": True}})
        self.hub.rooms.save([BATH], NOON)
        self.state = self.hub.states["gw"] = GatewayState("gw", "gateway", zones=[BATH], settings=self.hub.settings)
        self.hub.on_connection("gw", True, t_ms=NOON)

    def test_a_duplicate_or_a_bad_packet_is_not_a_frame_in_the_days_totals(self):
        self.hub.on_packet("gw", frame(1, person()), t_ms=NOON)
        self.hub.on_packet("gw", frame(1, person()), t_ms=NOON + 100)
        self.hub.on_packet("gw", {"kind": p.TARGETS, "gateway_boot_id": 1, "gateway_seq": 2, "gateway_uptime_ms": 1, "invalid": "Short targets header"}, t_ms=NOON + 200)
        self.assertEqual(self.hub.insights.today["frames"], 1)

    def test_a_visit_ends_with_the_area_it_was_in(self):
        for i in range(10):
            self.hub.on_packet("gw", frame(i + 1, person()), t_ms=NOON + i * 100)
        self.assertIsNotNone(self.state.routines.visit)
        self.hub.save_layout([])
        self.assertIsNone(self.state.routines.visit)


if __name__ == "__main__":
    unittest.main()
