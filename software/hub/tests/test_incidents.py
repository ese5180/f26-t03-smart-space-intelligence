"""History, Alerts: each check-in and alarm as one row, with how fast it was answered (UI review, 11/21)."""
import unittest

from s2i_hub.incidents import incidents

S = 1000


def entries(*events):
    return [{"id": i, "t_ms": t, "kind": kind, "detail": detail} for i, (t, kind, detail) in enumerate(events, 1)]


class Concerns(unittest.TestCase):
    def test_a_fall_asked_about_then_the_alarm_then_someone_checked(self):
        rows = incidents(entries((100 * S, "care.check", {"track": 5, "floor": True, "still_s": 20}),
                                 (140 * S, "care.alert", {"track": 5, "floor": True, "still_s": 60}),
                                 (200 * S, "care.adopted", {"track": 3}),   # not one of KINDS; the API never passes it
                                 (440 * S, "alert.told_again", {"times": 2, "open_min": 5}),
                                 (500 * S, "care.cleared", {"track": 0, "floor": True, "reason": "acknowledged", "by": "Li"})))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row["rule"], row["floor"], row["since_ms"], row["asked_ms"], row["alarm_ms"]), ("care", True, 80 * S, 100 * S, 140 * S))
        self.assertEqual((row["end_ms"], row["reason"], row["by"], row["told"]), (500 * S, "acknowledged", "Li", 2),
                         "the radar handing them to another track is the same concern")

    def test_a_call_out_loud_and_a_sofa_rule_are_their_own_rows_and_an_open_one_has_no_end(self):
        rows = incidents(entries((0, "care.alert", {"track": None, "voice": "help", "still_s": 0}),
                                 (10 * S, "care.check", {"rule": "sudden", "place": "sofa", "name": "Sofa", "track": 4, "still_s": 20}),
                                 (15 * S, "care.called_again", {"track": None}),
                                 (30 * S, "care.cleared", {"track": None, "reason": "acknowledged"}),
                                 (40 * S, "care.said_fine", {"rule": "sudden", "track": 2})))
        sofa, voice = rows
        self.assertEqual((voice["rule"], voice["voice"], voice["end_ms"], voice["called_again"]), ("voice", True, 30 * S, 1))
        self.assertEqual((sofa["rule"], sofa["name"], sofa["end_ms"], sofa["said_fine"]), ("sudden", "Sofa", None, True))

    def test_two_people_down_at_once_are_one_concern_ended_by_the_first_answer(self):
        rows = incidents(entries((0, "care.check", {"track": 0, "floor": True, "still_s": 40}),
                                 (5 * S, "care.check", {"track": 5, "floor": True, "still_s": 40}),
                                 (9 * S, "care.cleared", {"track": 0, "reason": "acknowledged"}),
                                 (9 * S, "care.cleared", {"track": 5, "reason": "acknowledged"})))
        self.assertEqual([(r["asked_ms"], r["end_ms"]) for r in rows], [(0, 9 * S)])

    def test_an_end_with_nothing_open_is_left_out(self):
        self.assertEqual(incidents(entries((0, "care.cleared", {"track": 1, "reason": "moving"}))), [])


if __name__ == "__main__":
    unittest.main()
