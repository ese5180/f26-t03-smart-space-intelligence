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
                with mock.patch.object(hub, "_send_alert", lambda s, d: sent.append(d)), \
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


if __name__ == "__main__":
    unittest.main()
