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
    Assistant as one, and into the day's counts."""

    def test_a_rehearsals_alert_says_so_and_counts_nowhere(self):
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                hub.settings.values["notify"]["ntfy_url"] = "http://127.0.0.1:9/never"
                state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
                hub.states[state.id] = state
                hub.drill, hub.drill_gateway = mock.Mock(running=True, kind="fall", started_ms=900_000), state.id
                sent, events, counted = [], [], []

                async def send(settings, title, message, urgent=False):
                    sent.append((title, message, urgent))
                    return [("ntfy", None)]

                with mock.patch("s2i_hub.hub.notify.send", send), mock.patch("s2i_hub.hub.RESEND_S", ()),                         mock.patch.object(hub, "_record", lambda *args: None),                         mock.patch.object(hub, "_send_care_event", lambda *args: events.append(args)),                         mock.patch.object(hub.insights, "event", lambda *args: counted.append(args)):
                    hub._notes(state, [("care.check", {"track": 1, "floor": True, "still_s": 40}),
                                       ("care.alert", {"track": 1, "floor": True, "still_s": 120})], 1_000_000)
                    while hub.sending:
                        await asyncio.sleep(0)
                    helps = hub.homeassistant.rehearsing(state.id)
                    hub.drill = None                           # the drill ends, they are still down: told again
                    with mock.patch.object(state, "concern", lambda now: {"stage": "alert"}):
                        hub._tell_again(state, 1_000_000 + 10 * 60_000)
                    while hub.sending:
                        await asyncio.sleep(0)
                return sent, events, counted, helps
        sent, events, counted, helps = asyncio.run(run())
        self.assertTrue(all(title.startswith("Rehearsal: ") and "rehearsal" in message and not urgent for title, message, urgent in sent), sent)
        self.assertEqual(len(sent), 2)
        self.assertEqual((events, [args for args in counted if args[0].startswith("care.")]), ([], []))
        self.assertTrue(helps)

    def told(self, notes, people=1, then=None, then_people=None):
        """What staff get for these notes with a Fall rehearsal running since 900 s, and what Home Assistant says."""
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                hub.settings.values["notify"]["ntfy_url"] = "http://127.0.0.1:9/never"
                state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
                state.frame = {"targets": [{"id": n} for n in range(people)], "t_ms": 1_000_000}
                hub.states[state.id] = state
                hub.drill, hub.drill_gateway = mock.Mock(running=True, kind="fall", started_ms=900_000), state.id
                sent, events = [], []

                async def send(settings, title, message, urgent=False):
                    sent.append((title, urgent))
                    return [("ntfy", None)]
                with mock.patch("s2i_hub.hub.notify.send", send), mock.patch("s2i_hub.hub.RESEND_S", ()), \
                        mock.patch.object(hub, "_record", lambda *args: None), \
                        mock.patch.object(hub, "_send_care_event", lambda *args: events.append(args[1])):
                    hub._notes(state, notes, 1_000_000)
                    if then:
                        if then_people is not None:
                            state.frame = {"targets": [{"id": n} for n in range(then_people)], "t_ms": 1_001_000}
                        hub._notes(state, then, 1_001_000)
                    while hub.sending:
                        await asyncio.sleep(0)
                return sent, events, hub.homeassistant.rehearsing(state.id)
        return asyncio.run(run())

    def test_a_call_for_help_out_loud_during_a_rehearsal_is_real(self):
        """Codex's review 8: a voice call for help went out as "Rehearsal:", not urgent, and Home Assistant said OFF."""
        sent, events, rehearsing = self.told([("care.alert", {"track": 2, "voice": "help", "still_s": 0})])
        self.assertEqual(sent, [("Please check on Demo room", True)])
        self.assertEqual(events, ["care.alert"])
        self.assertFalse(rehearsing)

    def test_the_rehearsals_own_fall_stays_one_and_a_real_alert_beside_it_is_real(self):
        rehearsal = [("care.check", {"track": 1, "floor": True, "still_s": 40}),
                     ("care.alert", {"track": 1, "floor": True, "still_s": 70})]
        sent, events, rehearsing = self.told(rehearsal, then=[("care.alert", {"track": 2, "voice": "help", "still_s": 0})])
        self.assertEqual([urgent for _, urgent in sent], [False, True])
        self.assertTrue(sent[0][0].startswith("Rehearsal: "))
        self.assertEqual(events, ["care.alert"], "only the real alert is counted")
        self.assertFalse(rehearsing, "Home Assistant: someone needs help")

    def test_a_concern_from_before_the_rehearsal_or_with_someone_else_there_is_real(self):
        before = [("care.alert", {"track": 1, "floor": True, "still_s": 300})]   # down since 700 s, the drill began at 900
        self.assertEqual([urgent for _, urgent in self.told(before)[0]], [True])
        crowded = [("care.alert", {"track": 1, "floor": True, "still_s": 40})]
        self.assertEqual([urgent for _, urgent in self.told(crowded, people=2)[0]], [True])

    def test_a_rehearsal_concern_taken_on_by_a_new_track_stays_the_rehearsals(self):
        rehearsal = [("care.check", {"track": 1, "floor": True, "still_s": 40})]
        adopted = [("care.adopted", {"track": 5, "was": 1, "floor": True, "still_s": 41}),
                   ("care.alert", {"track": 5, "floor": True, "still_s": 100})]
        sent, events, rehearsing = self.told(rehearsal, then=adopted, then_people=2)   # two tracks in view while it is taken on
        self.assertEqual([urgent for _, urgent in sent], [False])
        self.assertTrue(rehearsing)


if __name__ == "__main__":
    unittest.main()
