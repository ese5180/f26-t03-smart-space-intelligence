"""The timeline and History's alerts after the review of 11/23 (B-019, B-020, B-150)."""
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.incidents import incidents
from s2i_hub.store import Timeline


class Timelines(unittest.TestCase):
    def test_a_detail_json_cannot_hold_does_not_stop_the_writes_after_it(self):
        with tempfile.TemporaryDirectory() as folder:
            timeline = Timeline(Path(folder) / "hub.db")
            timeline.add("gw-1", "odd", {"tracks": {1, 2}}, 1000, persist=True)
            timeline.add("gw-1", "care.alert", {"track": 1}, 2000, persist=True)
            self.assertEqual(len(timeline.unsaved), 0)
            kinds = [row[0] for row in timeline.db.execute("SELECT kind FROM timeline ORDER BY id")]
            self.assertEqual(kinds, ["odd", "care.alert"])
            timeline.db.close()

    def test_what_waits_to_be_written_is_pruned_too(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "hub.db"
            timeline = Timeline(path)
            other = sqlite3.connect(path)
            other.execute("BEGIN EXCLUSIVE")
            timeline.add("gw-1", "old", {}, 1000, persist=True)      # locked: waits
            other.rollback()
            other.close()
            timeline.prune(2000)
            timeline.add("gw-1", "new", {}, 3000, persist=True)
            self.assertEqual([r[0] for r in timeline.db.execute("SELECT t_ms FROM timeline")], [3000])
            timeline.db.close()


def entry(i, kind, t_s, **detail):
    return {"id": i, "kind": kind, "t_ms": t_s * 1000, "detail": {"track": 1, **detail}}


class Alerts(unittest.TestCase):
    def test_a_question_ended_by_a_gap_ends_its_row(self):
        rows = incidents([entry(1, "care.check", 100, still_s=40), entry(2, "care.unknown", 130),
                          entry(3, "care.check", 5000, still_s=40), entry(4, "care.cleared", 5100, reason="upright")])
        self.assertEqual([(r["asked_ms"], r["reason"]) for r in rows], [(5_000_000, "upright"), (100_000, "unknown")])

    def test_a_restart_ends_what_was_open(self):
        rows = incidents([entry(1, "care.alert", 100, still_s=120), entry(2, "care.check", 900, still_s=40)], restarts=[500_000])
        self.assertEqual([(r["reason"], r["end_ms"]) for r in rows], [(None, None), ("hub_restarted", 500_000)])


if __name__ == "__main__":
    unittest.main()
