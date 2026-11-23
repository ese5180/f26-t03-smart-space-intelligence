"""One step failing after a note must not keep the others from running, least of all telling staff (review of 11/23, B-009)."""
import asyncio
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.hub import Config, Hub
from s2i_hub.insights import Insights
from s2i_hub.rooms import DEFAULT_RADAR
from s2i_hub.state import GatewayState


def hub_in(folder):
    return Hub(Config(Path(folder), [], [], True, [Path(folder) / "images"], Path(folder) / "test", Path(folder) / "private", None, None))


class NotesIsolated(unittest.TestCase):
    def test_an_insights_file_that_cannot_be_written_does_not_keep_staff_from_being_told(self):
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
                sent = []
                with mock.patch.object(hub, "_send_alert", lambda s, d, *rest: sent.append(d)), \
                        mock.patch.object(hub.insights, "event", side_effect=OSError(28, "No space left on device")):
                    hub._notes(state, [("care.check", {"track": 1, "floor": True, "still_s": 40}),
                                       ("care.alert", {"track": 1, "floor": True, "still_s": 120})], 1_000_000)
                self.assertEqual(len(sent), 1)
                self.assertEqual(hub.told[state.id]["times"], 1)   # the timeline (None here, not started) failing too
        asyncio.run(run())

    def test_insights_say_a_failed_write_instead_of_raising_it(self):
        with tempfile.TemporaryDirectory() as folder:
            insights = Insights(Path(folder))
            insights.event("link.lost", 1_000_000)
            with mock.patch("s2i_hub.insights.write_whole", side_effect=PermissionError(13, "in use")):
                insights.flush()
            self.assertIn("in use", insights.problem)
            insights.flush()
            self.assertIsNone(insights.problem)


class AlertReceipts(unittest.TestCase):
    """Codex's review of ab2cf17: alert A's message, answered after alert B was raised in the same room, made B read
    "sent", and B's own message failing everywhere after left it so: the voice would then say staff had the message."""

    def after(self, a, b, then=(), b_first=False):
        """A (a call for help) and B (on the floor) raised in one room before either message goes; a and b are what
        their messages get back, B's first when b_first. then: ("wave" | "reminder", answer) sent after, in order.
        Returns (B's state, the page's failed ways) after the two, and after each of then."""
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                hub.settings.values["notify"]["ntfy_url"] = "http://127.0.0.1:9/never"
                state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
                hub.states[state.id] = state
                answers = {"help out loud": a, "on the floor": b}

                async def send(settings, title, message, urgent=False):
                    if "help out loud" in message and b_first:
                        for _ in range(5):
                            await asyncio.sleep(0)   # A's answer comes late, after B's
                    await asyncio.sleep(0)
                    return next(answer for key, answer in answers.items() if key in message)

                def settled():
                    return hub.alert_state(state.id), (hub.staff_last.get(state.id) or {}).get("failed")

                async def done():
                    while hub.sending:
                        await asyncio.sleep(0)

                with mock.patch("s2i_hub.hub.notify.send", send), mock.patch("s2i_hub.hub.RESEND_S", ()), \
                        mock.patch.object(state, "concern", lambda now: {"stage": "alert"}), \
                        mock.patch.object(hub, "_record", lambda *args: None):   # no timeline before start
                    hub._notes(state, [("care.alert", {"track": None, "voice": "help", "still_s": 0})], 0)   # A
                    hub._notes(state, [("care.alert", {"track": 1, "floor": True, "still_s": 120})], 0)      # B
                    await done()
                    seen = [settled()]
                    for n, (what, answer) in enumerate(then):
                        if what == "wave":
                            answers["waving"] = answer
                            hub._notes(state, [("care.waved", {"track": 1})], 0)
                        else:
                            answers["Nobody has said they looked"] = answer
                            hub._tell_again(state, (n + 1) * 10 * 60_000)
                        await done()
                        seen.append(settled())
                return seen
        return asyncio.run(run())

    def test_an_earlier_alerts_receipt_is_not_this_ones(self):
        self.assertEqual(self.after([("ntfy", None)], [("ntfy", "refused")]), [("failed", ["ntfy"])])

    def test_an_earlier_alerts_receipt_coming_after_this_ones_failure_changes_nothing(self):
        """Codex's review of 09ac4cd: B failed, then A's answer came: the page lost B's failure."""
        self.assertEqual(self.after([("ntfy", None)], [("ntfy", "refused")], b_first=True), [("failed", ["ntfy"])])

    def test_this_alerts_own_receipt_counts_whatever_came_of_the_one_before(self):
        self.assertEqual(self.after([("ntfy", "refused")], [("ntfy", None)]), [("sent", [])])
        self.assertEqual(self.after([("ntfy", None)], [("ntfy", None), ("webhook", "timed out")]), [("sent", ["webhook"])])

    def test_a_wave_message_that_goes_through_is_not_the_alerts(self):
        """Codex's review of 09ac4cd: a message only saying someone waved went, and B read "sent"."""
        self.assertEqual(self.after([("ntfy", None)], [("ntfy", "refused")], then=[("wave", [("ntfy", None)])]),
                         [("failed", ["ntfy"]), ("failed", ["ntfy"])])

    def test_this_alerts_reminder_that_goes_through_counts(self):
        self.assertEqual(self.after([("ntfy", None)], [("ntfy", "refused")], then=[("reminder", [("ntfy", None)])]),
                         [("failed", ["ntfy"]), ("sent", [])])


class Rehearsal(unittest.TestCase):
    """Review of 11/23 (B-038): a Fall drill in a real room went to staff as a real, urgent alert, to Memfault and Home
    Assistant as one, and into the day's counts. Codex's reviews 8 to 10: a real call for help, someone else alone in
    view, and a track cleared and back were taken for the rehearsal. A concern is the rehearsal's only where the person
    rehearsing is (the mat, at 1, 1 here) with nobody else in view."""

    MAT = (1.0, 1.0)

    def told(self, steps, drill_end=None, kind="fall"):
        """steps: (people in view as (track, x, y), notes) in turn, a second apart, with a rehearsal running since 900 s
        whose person stood at MAT. Each care.alert opens its concern and each care.cleared ends it, as the care watch
        does. Returns what staff got, the care events counted, the day's care counts, and whether Home Assistant takes
        the room's alerts for the rehearsal's."""
        from s2i_hub.care import concern_key

        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                hub.settings.values["notify"]["ntfy_url"] = "http://127.0.0.1:9/never"
                state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
                hub.states[state.id] = state
                drill = mock.Mock(running=True, kind=kind, started_ms=900_000)
                drill._spot = (lambda: self.MAT) if kind == "fall" else (lambda: None)
                hub.drill, hub.drill_gateway, hub.drill_spot, hub.drill_person = drill, state.id, self.MAT, 1
                sent, events, counted, open_ = [], [], [], {}

                async def send(settings, title, message, urgent=False):
                    sent.append((title, message, urgent))
                    return [("ntfy", None)]
                with mock.patch("s2i_hub.hub.notify.send", send), mock.patch("s2i_hub.hub.RESEND_S", ()), \
                        mock.patch.object(hub, "_record", lambda *args: None), \
                        mock.patch.object(state, "open_concerns", lambda: dict(open_)), \
                        mock.patch.object(hub, "_send_care_event", lambda *args: events.append(args[1])), \
                        mock.patch.object(hub.insights, "event", lambda *args: counted.append(args)):
                    now = 1_000_000
                    for seen, notes in steps:
                        state.frame = {"targets": [{"id": track, "x_mm": x * 1000, "y_mm": y * 1000} for track, x, y in seen],
                                       "t_ms": now}
                        for kind_, detail in notes:
                            if kind_ == "care.alert":
                                open_[concern_key(detail)] = "alert"
                            if kind_ == "care.cleared":
                                open_.pop(concern_key(detail), None)
                        hub._notes(state, notes, now)
                        now += 1000
                    while hub.sending:
                        await asyncio.sleep(0)
                    helps = hub.homeassistant.rehearsing(state.id)
                    if drill_end:   # the drill ends, they are still down: told again
                        hub.drill = None
                        with mock.patch.object(state, "concern", lambda now: {"stage": "alert"}):
                            hub._tell_again(state, now + 10 * 60_000)
                        while hub.sending:
                            await asyncio.sleep(0)
                return sent, events, counted, helps
        return asyncio.run(run())

    @staticmethod
    def down(track, x, y, still_s, kind="care.alert", **more):
        return kind, {"track": track, "floor": True, "still_s": still_s, "x": x, "y": y, **more}

    def fall(self):
        return [(((1, 1.0, 1.0),), [self.down(1, 1.0, 1.0, 40, "care.check"), self.down(1, 1.0, 1.0, 120)])]

    def urgent(self, steps, **options):
        return [urgent for _, _, urgent in self.told(steps, **options)[0]]

    def test_a_rehearsals_alert_says_so_and_counts_nowhere(self):
        sent, events, counted, helps = self.told(self.fall(), drill_end=True)
        self.assertTrue(all(title.startswith("Rehearsal: ") and "rehearsal" in message and not urgent for title, message, urgent in sent), sent)
        self.assertEqual(len(sent), 2, "the alert and its reminder after the drill")
        self.assertEqual((events, [args for args in counted if args[0].startswith("care.")]), ([], []))
        self.assertTrue(helps)

    def test_a_call_for_help_out_loud_during_a_rehearsal_is_real(self):
        """Codex's review 8: a voice call for help went out as "Rehearsal:", not urgent, and Home Assistant said OFF."""
        sent, events, _, helps = self.told([(((2, 1.0, 1.0),), [("care.alert", {"track": 2, "voice": "help", "still_s": 0})])])
        self.assertEqual([(title, urgent) for title, _, urgent in sent], [("Please check on Demo room", True)])
        self.assertEqual(events, ["care.alert"])
        self.assertFalse(helps)

    def test_the_rehearsals_own_fall_stays_one_and_a_real_alert_beside_it_is_real(self):
        steps = self.fall() + [(((1, 1.0, 1.0), (2, 3.5, 3.0)), [("care.alert", {"track": 2, "voice": "help", "still_s": 0})])]
        sent, events, _, helps = self.told(steps)
        self.assertEqual([urgent for _, _, urgent in sent], [False, True])
        self.assertTrue(sent[0][0].startswith("Rehearsal: "))
        self.assertEqual(events, ["care.alert"], "only the real alert is counted")
        self.assertFalse(helps, "Home Assistant: someone needs help")

    def test_a_concern_from_before_the_rehearsal_or_with_someone_else_there_is_real(self):
        before = [(((1, 1.0, 1.0),), [self.down(1, 1.0, 1.0, 300)])]   # down since 700 s; the drill began at 900
        self.assertEqual(self.urgent(before), [True])
        crowded = [(((1, 1.0, 1.0), (3, 1.4, 1.2)), [self.down(1, 1.0, 1.0, 40)])]
        self.assertEqual(self.urgent(crowded), [True])

    def test_someone_alone_in_view_away_from_the_rehearsal_is_real(self):
        """Codex's review 10: in a Posture rehearsal, track 2 alone in view, the person rehearsing out of it, fell for real."""
        elsewhere = [(((2, 3.5, 3.0),), [self.down(2, 3.5, 3.0, 30)])]
        self.assertEqual(self.urgent(elsewhere, kind="posture"), [True])
        self.assertEqual(self.urgent(elsewhere), [True])

    def test_lying_still_on_the_mat_out_of_view_is_the_rehearsals(self):
        """The tracker drops someone lying still: their own track, on the mat, with nobody in view, is them."""
        lost = [((), [self.down(1, 1.1, 0.9, 30)])]
        self.assertEqual(self.urgent(lost), [False])

    def test_a_new_track_or_someone_else_on_the_mat_is_real(self):
        """Codex's review 11: the person rehearsing left, and another guest alone near the mat fell for real: it went
        out as the rehearsal's. Nor is a new track where theirs was lost known to be them."""
        other = [((), []), (((2, 1.2, 1.1),), [self.down(2, 1.2, 1.1, 20)])]
        self.assertEqual(self.urgent(other, kind="posture"), [True])
        new_track = [((), [self.down(4, 1.1, 0.9, 30)])]
        self.assertEqual(self.urgent(new_track), [True])

    def test_a_track_cleared_and_down_again_elsewhere_is_judged_afresh(self):
        """Codex's review 9: once cleared, the same track's next alert kept the rehearsal's mark."""
        steps = self.fall() + [(((1, 1.0, 1.0),), [self.down(1, 1.0, 1.0, 0, "care.cleared")]),
                               (((1, 3.5, 3.0),), [self.down(1, 3.5, 3.0, 20)])]
        sent, events, _, helps = self.told(steps)
        self.assertEqual([urgent for _, _, urgent in sent], [False, True])
        self.assertEqual(events, ["care.alert"])
        self.assertFalse(helps)

    def test_a_rehearsal_concern_taken_on_by_a_new_track_stays_the_rehearsals(self):
        steps = [(((1, 1.0, 1.0),), [self.down(1, 1.0, 1.0, 40, "care.check")]),
                 (((5, 1.0, 1.0),), [self.down(5, 1.0, 1.0, 41, "care.adopted", was=1), self.down(5, 1.0, 1.0, 100)])]
        sent, _, _, helps = self.told(steps)
        self.assertEqual([urgent for _, _, urgent in sent], [False])
        self.assertTrue(helps)

    def test_with_nobody_or_two_in_view_as_it_began_nothing_is_the_rehearsals(self):
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
                hub.states[state.id] = state
                hub.drill, hub.drill_gateway, hub.drill_spot = mock.Mock(running=True, kind="fall", started_ms=900_000, _spot=lambda: (1.0, 1.0)), state.id, None
                hub.drill_person = None   # nobody, or two, in view as it began: whatever the Fall drill finds later
                state.frame = {"targets": [{"id": 1, "x_mm": 1000, "y_mm": 1000}], "t_ms": 1_000_000}
                return hub._rehearsals_own(state, {"track": 1, "x": 1.0, "y": 1.0, "still_s": 10}, 1_000_000)
        self.assertFalse(asyncio.run(run()))


if __name__ == "__main__":
    unittest.main()
