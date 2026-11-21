"""History reads a real room's events from SQLite, a page at a time and filtered there (UI review, 11/21: practice's
reminders and area changes pushed a real room's alerts out of memory within hours)."""
from pathlib import Path
import tempfile
import unittest

from s2i_hub.store import KEEP, Timeline, group_of


class History(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.timeline = Timeline(Path(self.folder.name, "hub.db"))

    def tearDown(self):
        self.timeline.close()
        self.folder.cleanup()

    def test_a_write_that_fails_does_not_raise_and_goes_in_with_the_next(self):
        """Fifth review, 11/21: a care alert whose timeline write failed (the database locked) was never sent."""
        import sqlite3
        other = sqlite3.connect(Path(self.folder.name, "hub.db"), timeout=0, isolation_level=None)
        other.execute("BEGIN EXCLUSIVE")
        entry = self.timeline.add("gw-1", "care.alert", {"track": 3}, 1000, persist=True)
        self.assertEqual(entry["kind"], "care.alert")
        self.assertEqual(len(self.timeline.unsaved), 1)
        other.execute("COMMIT")
        other.close()
        self.timeline.add("gw-1", "care.cleared", {"track": 3}, 2000, persist=True)
        self.assertEqual(len(self.timeline.unsaved), 0)
        kinds = [r[0] for r in self.timeline.db.execute("SELECT kind FROM timeline ORDER BY id")]
        self.assertEqual(kinds, ["care.alert", "care.cleared"])

    def test_a_real_rooms_alert_outlives_practice_filling_memory(self):
        self.timeline.add("gw-1", "care.alert", {"track": 3}, 1000, persist=True)
        for i in range(KEEP + 50):
            self.timeline.add("sim", "care.remind", {}, 2000 + i, persist=False)
            self.timeline.add("gw-1", "zone.state", {"name": "Bed"}, 2000 + i, persist=True)
        alerts = self.timeline.list("gw-1", group="alert")
        self.assertEqual([e["kind"] for e in alerts], ["care.alert"])
        self.assertEqual(self.timeline.list("gw-1", skip=("zone.state",)), alerts)

    def test_pages_go_back_oldest_first(self):
        for i in range(10):
            self.timeline.add("gw-1", "link.connected", {}, i, persist=True)
        newest = self.timeline.list("gw-1", limit=4)
        self.assertEqual([e["t_ms"] for e in newest], [6, 7, 8, 9])
        earlier = self.timeline.list("gw-1", limit=4, before_id=newest[0]["id"])
        self.assertEqual([e["t_ms"] for e in earlier], [2, 3, 4, 5])

    def test_only_some_kinds(self):
        for kind in ("routine.night_summary", "zone.entered", "routine.night_summary"):
            self.timeline.add("gw-1", kind, {}, 0, persist=True)
            self.timeline.add("sim", kind, {}, 0, persist=False)
        for gateway in ("gw-1", "sim"):
            self.assertEqual(len(self.timeline.list(gateway, only=("routine.night_summary",), limit=1)), 1, gateway)
            self.assertEqual(len(self.timeline.list(gateway, only=("routine.night_summary",))), 2, gateway)

    def test_groups_match_the_page(self):
        self.assertEqual([group_of(k) for k in ("care.check", "alert.raised", "posture.changed", "zone.entered", "link.lost", "flag")],
                         ["alert", "alert", "zone", "zone", "device", "device"])
        for kind in ("care.check", "posture.changed", "link.lost"):
            self.timeline.add("gw-1", kind, {}, 0, persist=True)
            self.timeline.add("sim", kind, {}, 0, persist=False)
        for gateway in ("gw-1", "sim"):   # SQLite and memory filter alike
            self.assertEqual([e["kind"] for e in self.timeline.list(gateway, group="device")], ["link.lost"], gateway)
            self.assertEqual([e["kind"] for e in self.timeline.list(gateway, group="zone")], ["posture.changed"], gateway)


if __name__ == "__main__":
    unittest.main()
