"""The desktop launcher: it starts the Hub once and opens a window, and the Hub outlives the window."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app


class Launching(unittest.TestCase):
    def test_a_running_hub_is_only_given_a_window(self):
        with mock.patch.object(app, "hub_is_up", return_value=True), mock.patch.object(app, "start_hub") as start, \
                mock.patch.object(app, "open_window") as window:
            app.main()
        start.assert_not_called()
        window.assert_called_once()

    def test_the_hub_is_started_and_left_running_when_the_window_closes(self):
        """The user, 11/21: closing the window closed the Hub, which nobody asked for."""
        with mock.patch.object(app, "hub_is_up", return_value=False), mock.patch.object(app, "start_hub") as start, \
                mock.patch.object(app, "open_window"):
            app.main()
        start.assert_called_once()
        self.assertFalse(hasattr(app, "close_hub"))

    def test_the_hub_does_not_end_with_the_launcher(self):
        with mock.patch.object(app.subprocess, "Popen") as popen, mock.patch.object(app, "hub_is_up", return_value=True), \
                mock.patch.object(app, "LOG", Path(self.id()).with_suffix(".log")) as log:
            app.start_hub()
            log.unlink(missing_ok=True)
            log.with_name("supervise.log").unlink(missing_ok=True)   # start_hub writes beside the Hub's log
        flags = popen.call_args.kwargs["creationflags"]
        self.assertIn("s2i_hub.supervise", popen.call_args.args[0])   # under supervise, which starts it again (B-010)
        self.assertTrue(flags & 0x00000200)   # CREATE_NEW_PROCESS_GROUP
        self.assertFalse(flags & 0x00000008)   # DETACHED_PROCESS would give each console child a window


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


if __name__ == "__main__":
    unittest.main()
