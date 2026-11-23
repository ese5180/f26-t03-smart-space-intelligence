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

    def test_a_restart_after_the_last_entry_ends_it_too(self):
        rows = incidents([entry(1, "care.check", 1, still_s=40), entry(2, "care.alert", 2, still_s=120)], restarts=[3000])
        self.assertEqual([(r["reason"], r["end_ms"]) for r in rows], [("hub_restarted", 3000)])


class DaysKept(unittest.TestCase):
    def test_a_day_that_could_not_be_written_at_midnight_is_written_later(self):
        """Codex's review of aea101d: the day before was dropped for the new one when it could not be written."""
        from unittest import mock
        from datetime import datetime
        from s2i_hub.insights import Insights
        day1 = int(datetime(2026, 11, 22, 23, 59).timestamp() * 1000)
        day2 = int(datetime(2026, 11, 23, 0, 1).timestamp() * 1000)
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            insights.event("care.alert", day1)
            insights.event("care.alert", day1)
            with mock.patch("s2i_hub.insights.write_whole", side_effect=OSError(28, "full")):
                insights.event("care.alert", day2)
            insights.flush()
            import json
            kept = json.loads((Path(folder) / "2026-11-22.json").read_text(encoding="utf-8"))
            self.assertEqual(kept["day"], "2026-11-22")
            self.assertIsNone(insights.problem)

    def test_the_clock_going_back_to_a_day_that_waits_keeps_what_waited(self):
        """Codex's review of 3db1049: writes failing over midnight, then a note on the day before: [2, 1], not [3, 1]."""
        from unittest import mock
        from datetime import datetime
        import json
        from s2i_hub.insights import Insights
        day1 = int(datetime(2026, 11, 22, 23, 59).timestamp() * 1000)
        day2 = int(datetime(2026, 11, 23, 0, 1).timestamp() * 1000)
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            insights.event("care.check", day1)
            insights.event("care.check", day1)
            with mock.patch("s2i_hub.insights.write_whole", side_effect=OSError(28, "full")):
                insights.event("care.check", day2)
                insights.event("care.check", day1 + 30_000)   # the clock set back a minute
            insights.flush()
            counts = [json.loads((Path(folder) / f"{day}.json").read_text(encoding="utf-8"))["concerns"]
                      for day in ("2026-11-22", "2026-11-23")]
            self.assertEqual(counts, [3, 1])


class PruneWhileLocked(unittest.TestCase):
    def test_old_history_the_database_refused_to_delete_goes_after_the_next_write(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "hub.db"
            timeline = Timeline(path)
            timeline.add("gw-1", "old", {}, 500, persist=True)
            other = sqlite3.connect(path)
            other.execute("BEGIN EXCLUSIVE")
            timeline.add("gw-1", "old", {}, 1000, persist=True)   # waits
            timeline.prune(2000)                                 # refused: locked
            other.rollback()
            other.close()
            timeline.add("gw-1", "new", {}, 3000, persist=True)
            self.assertEqual([r[0] for r in timeline.db.execute("SELECT t_ms FROM timeline ORDER BY t_ms")], [3000])
            timeline.db.close()


if __name__ == "__main__":
    unittest.main()
