"""How long the desktop launcher keeps the Hub running."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app


class FakeHub:
    def __init__(self, dies_after=None):
        self.polls = 0
        self.dies_after = dies_after

    def poll(self):
        self.polls += 1
        return 1 if self.dies_after is not None and self.polls > self.dies_after else None


class WaitingForWindows(unittest.TestCase):
    def wait(self, answers, hub=None):
        """Run the wait against the page counts in answers, then count how many it asked for."""
        pages = mock.Mock(side_effect=[*answers, *[0] * 100])
        with mock.patch.object(app, "windows_open", pages), mock.patch.object(app.time, "sleep"):
            app.wait_for_windows_to_close(hub or FakeHub())
        return pages.call_count

    def test_the_hub_stops_soon_after_the_last_window_closes(self):
        self.assertEqual(self.wait([1, 1, 1]), 3 + app.CLOSE_GRACE_S)

    def test_a_reload_inside_the_grace_keeps_the_hub(self):
        self.assertEqual(self.wait([1, 0, 0, 1, 0]), 4 + app.CLOSE_GRACE_S)

    def test_reopening_the_window_a_moment_after_closing_keeps_the_hub(self):
        """11/2: reopened 3 s after closing, the window found the Hub gone and nothing started another."""
        self.assertEqual(self.wait([1, *[0] * 10, 1, 1]), 13 + app.CLOSE_GRACE_S)

    def test_a_hub_too_busy_to_answer_is_not_stopped(self):
        """11/19: replays filled the computer, the Hub answered too slowly 30 times, and the launcher stopped it."""
        self.assertEqual(self.wait([1, *[None] * 200, 0]), 1 + 200 + app.CLOSE_GRACE_S)

    def test_a_window_that_never_connects_does_not_keep_the_hub(self):
        self.assertEqual(self.wait([]), app.OPEN_TIMEOUT_S)

    def test_the_wait_ends_if_the_hub_stops_by_itself(self):
        self.assertEqual(self.wait([1] * 50, FakeHub(dies_after=4)), 4)

    def test_sleeping_with_a_window_open_does_not_stop_the_hub(self):
        clock = iter(range(0, 10 ** 7, 3600))  # every poll, an hour has passed on the clock
        with mock.patch.object(app.time, "monotonic", lambda: next(clock)):
            self.assertEqual(self.wait([1, 1, 1, 1, 1, 1]), 6 + app.CLOSE_GRACE_S)


class FindingTheHub(unittest.TestCase):
    def test_a_hub_is_there_when_something_holds_the_port_however_slow_it_answers(self):
        import socket
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            with mock.patch.object(app, "PORT", listener.getsockname()[1]):
                self.assertTrue(app.hub_is_up())   # nothing ever answers on it
            port = listener.getsockname()[1]
        with mock.patch.object(app, "PORT", port):
            self.assertFalse(app.hub_is_up())


class ClosingTheHub(unittest.TestCase):
    def test_the_hub_is_asked_to_close_and_stopped_outright_only_if_it_does_not(self):
        for closes in (True, False):
            hub = mock.Mock()
            hub.poll.return_value = None
            hub.wait.side_effect = None if closes else subprocess.TimeoutExpired("run.py", app.QUIT_TIMEOUT_S)
            with mock.patch.object(app.urllib.request, "urlopen") as urlopen:
                app.close_hub(hub)
            request = urlopen.call_args[0][0]
            self.assertEqual((request.full_url, request.method), (app.URL + "api/quit", "POST"))
            self.assertEqual(hub.terminate.called, not closes)

    def test_software_being_written_is_waited_for(self):
        hub = mock.Mock()
        hub.poll.return_value = None
        busy = app.urllib.error.HTTPError(app.URL + "api/quit", 409, "Conflict", {}, None)
        with mock.patch.object(app.urllib.request, "urlopen", side_effect=[busy, busy, mock.MagicMock()]) as urlopen, \
                mock.patch.object(app.time, "sleep") as sleep:
            app.close_hub(hub)
        self.assertEqual((urlopen.call_count, sleep.call_count), (3, 2))
        hub.terminate.assert_not_called()

    def test_a_hub_that_already_stopped_is_left_alone(self):
        hub = mock.Mock()
        hub.poll.return_value = 1
        with mock.patch.object(app.urllib.request, "urlopen") as urlopen:
            app.close_hub(hub)
        urlopen.assert_not_called()
        hub.terminate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
