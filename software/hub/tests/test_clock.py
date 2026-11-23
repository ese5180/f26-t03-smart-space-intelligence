"""The Hub's clock is steady: the computer's clock set back or forward moves no timer (review of 11/23, B-054)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import clock


class Steady(unittest.TestCase):
    def test_the_computers_clock_going_back_or_forward_does_not_move_it(self):
        start = clock.wall_ms()
        real = clock.time.time
        with mock.patch.object(clock.time, "time", lambda: real() - 3600):   # set back an hour
            back = clock.wall_ms()
            self.assertGreater(clock.drift_ms(), -3_700_000)
            self.assertLess(clock.drift_ms(), -3_500_000)
        with mock.patch.object(clock.time, "time", lambda: real() + 3600):   # forward an hour
            forward = clock.wall_ms()
        self.assertLessEqual(start, back)
        self.assertLessEqual(back, forward)
        self.assertLess(forward - start, 5_000)

    def test_the_hub_and_its_voice_keep_to_it(self):
        """Each read the computer's clock: set back, the voice's times and the care's would have disagreed."""
        from s2i_hub import hub
        from s2i_hub.voice import service
        self.assertIs(hub.wall_ms, clock.wall_ms)
        self.assertIs(service.wall_ms, clock.wall_ms)

    def test_nothing_else_reads_the_computers_clock_for_the_hubs_own_times(self):
        """Codex's review 8: History was pruned, incidents listed and Home Assistant timed by the computer's clock."""
        from s2i_hub import api, homeassistant, loopwatch, workshop
        for module in (api, homeassistant, loopwatch, workshop):
            self.assertIs(module.wall_ms, clock.wall_ms, module.__name__)


class ClockJumps(unittest.TestCase):
    """The computer's clock 30 days fast, then 30 days slow, with the Hub's clock where it was."""

    def hub(self, folder):
        from s2i_hub.store import Timeline
        from tests.test_notes_isolated import hub_in
        hub = hub_in(folder)
        hub.timeline = Timeline(Path(folder) / "hub.db")
        return hub

    def test_history_written_now_is_kept_however_the_computers_clock_is_set(self):
        import tempfile
        from s2i_hub import hub as H
        real = clock.time.time
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder)
            hub.settings.values["privacy"]["keep_days"] = 7
            hub.timeline.add("gw-1", "care.alert", {"track": 1}, clock.wall_ms(), persist=True)
            hub.timeline.stored.add("gw-1")
            for jump in (30 * 86_400, -30 * 86_400):
                with mock.patch.object(H.time, "time", lambda: real() + jump):
                    hub.tidy_records()
                self.assertEqual([e["kind"] for e in hub.timeline.history("gw-1", ["care.alert"], limit=10)], ["care.alert"])
            hub.timeline.db.close()

    def test_the_incident_list_and_home_assistant_go_by_the_hubs_clock(self):
        import asyncio
        import tempfile
        from s2i_hub import api, homeassistant
        from s2i_hub.state import GatewayState
        from s2i_hub.rooms import DEFAULT_RADAR
        real = clock.time.time
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder)
            state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
            hub.states[state.id] = state
            hub.timeline.add("gw-1", "care.alert", {"track": 1, "still_s": 120}, clock.wall_ms(), persist=True)
            app = api.create_app(hub)   # no lifespan without `with`: the Hub is not started
            listing = next(route.endpoint for route in app.routes if getattr(route, "path", "") == "/api/incidents")
            with mock.patch.object(api.time, "time", lambda: real() + 30 * 86_400):
                listed = asyncio.run(listing(gateway="gw-1", days=7))   # on this thread, which SQLite needs
            self.assertEqual(len(listed), 1)
            hub.timeline.db.close()
        # Home Assistant takes its time from the Hub's clock, which frames are stamped with
        steps = []

        async def step(now_ms):
            steps.append(now_ms)
            raise asyncio.CancelledError
        link = homeassistant.HomeAssistant.__new__(homeassistant.HomeAssistant)
        link.step, link._close = step, (lambda: asyncio.sleep(0))
        with mock.patch.object(homeassistant, "CHECK_S", 0), mock.patch.object(homeassistant.time, "time", lambda: real() + 30 * 86_400):
            try:
                asyncio.run(link.run())
            except asyncio.CancelledError:
                pass
        self.assertLess(abs(steps[0] - clock.wall_ms()), 5_000)


if __name__ == "__main__":
    unittest.main()
