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
        with mock.patch.object(app, "port_holder", return_value="hub"), mock.patch.object(app, "start_hub") as start, \
                mock.patch.object(app, "open_window") as window:
            app.main()
        start.assert_not_called()
        window.assert_called_once()

    def test_at_sign_in_the_hub_is_started_with_no_window(self):
        """Review P2S: started at sign-in, the Hub opened its window on the desktop each time."""
        with mock.patch.object(app, "port_holder", side_effect=[None, "hub", "hub"]), \
                mock.patch.object(app, "start_hub") as start, mock.patch.object(app, "open_window") as window, \
                mock.patch.object(sys, "argv", ["app.py", "--gateway", "auto", app.BACKGROUND]):
            app.main()
            self.assertEqual(sys.argv, ["app.py", "--gateway", "auto"], "not passed on to the Hub")
        start.assert_called_once()
        window.assert_not_called()

    def test_the_hub_is_started_and_left_running_when_the_window_closes(self):
        """The user, 11/21: closing the window closed the Hub, which nobody asked for."""
        with mock.patch.object(app, "port_holder", side_effect=[None, "hub", "hub"]), \
                mock.patch.object(app, "start_hub") as start, mock.patch.object(app, "open_window"):
            app.main()
        start.assert_called_once()
        self.assertFalse(hasattr(app, "close_hub"))

    def test_another_program_on_the_port_is_said_and_nothing_started(self):
        """B-105: another program on the port was taken for the Hub, and the window opened on it."""
        with mock.patch.object(app, "port_holder", return_value="other"), mock.patch.object(app, "start_hub") as start, \
                mock.patch.object(app, "open_window") as window, mock.patch.object(app, "say") as said:
            app.main()
        start.assert_not_called()
        window.assert_not_called()
        self.assertIn("Another program", said.call_args.args[0])

    def test_a_hub_that_did_not_start_is_said(self):
        with mock.patch.object(app, "port_holder", return_value=None), mock.patch.object(app, "start_hub"), \
                mock.patch.object(app, "open_window") as window, mock.patch.object(app, "say") as said:
            app.main()
        window.assert_not_called()
        self.assertIn("did not start", said.call_args.args[0])

    def test_a_port_held_and_not_known_starts_nothing_and_opens_no_window(self):
        """Codex's review 19B: whatever held the port and dropped the connection was taken for the Hub."""
        with mock.patch.object(app, "port_holder", return_value="busy"), mock.patch.object(app, "start_hub") as start, \
                mock.patch.object(app, "open_window") as window, mock.patch.object(app, "say") as said, \
                mock.patch.object(app.time, "sleep"), mock.patch.object(app, "START_TIMEOUT_S", 0):
            app.main()
        start.assert_not_called()
        window.assert_not_called()
        self.assertIn("has not said it is S²I Hub", said.call_args.args[0])

    def test_started_here_the_port_is_looked_at_once_and_busy_is_waited_for(self):
        """Codex's review 22C: after starting the Hub, "hub" then "busy" from two looks warned with no wait."""
        with mock.patch.object(app, "port_holder", side_effect=[None, "hub", "busy"]), \
                mock.patch.object(app, "start_hub"), mock.patch.object(app, "open_window") as window, \
                mock.patch.object(app, "say") as said:
            app.main()
        window.assert_called_once()
        said.assert_not_called()
        with mock.patch.object(app, "port_holder", side_effect=[None, "busy", "busy", "hub"]), \
                mock.patch.object(app, "start_hub"), mock.patch.object(app, "open_window") as window, \
                mock.patch.object(app.time, "sleep"):
            app.main()
        window.assert_called_once()

    def test_started_here_a_moment_with_the_port_free_is_waited_through(self):
        """Codex's review 23C: after start_hub saw the Hub, a look with the port free for a moment said it had not
        started."""
        with mock.patch.object(app, "port_holder", side_effect=[None, None, None, "hub"]), \
                mock.patch.object(app, "start_hub"), mock.patch.object(app, "open_window") as window, \
                mock.patch.object(app, "say") as said, mock.patch.object(app.time, "sleep"):
            app.main()
        window.assert_called_once()
        said.assert_not_called()
        with mock.patch.object(app, "port_holder", return_value=None), mock.patch.object(app, "start_hub"), \
                mock.patch.object(app, "open_window") as window, mock.patch.object(app, "say") as said, \
                mock.patch.object(app.time, "sleep"), mock.patch.object(app, "START_TIMEOUT_S", 0):
            app.main()
        window.assert_not_called()
        self.assertIn("did not start", said.call_args.args[0])

    def test_a_busy_hub_that_then_says_so_gets_its_window(self):
        with mock.patch.object(app, "port_holder", side_effect=["busy", "busy", "hub"]), \
                mock.patch.object(app, "start_hub") as start, mock.patch.object(app, "open_window") as window, \
                mock.patch.object(app.time, "sleep"):
            app.main()
        start.assert_not_called()
        window.assert_called_once()

    def test_starting_and_waiting_share_the_one_time(self):
        """Codex's review 24C: start_hub waited 20 s and main 20 s more; "within 20 s" was said at 40."""
        clock = [0.0]
        with mock.patch.object(app.subprocess, "Popen"), mock.patch.object(app, "LOG", Path(self.id()).with_suffix(".log")) as log, \
                mock.patch.object(app, "port_holder", return_value=None), mock.patch.object(app, "open_window"), \
                mock.patch.object(app, "say") as said, mock.patch.object(app.time, "monotonic", lambda: clock[0]), \
                mock.patch.object(app.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s)):
            app.main()
            log.unlink(missing_ok=True)
            log.with_name("supervise.log").unlink(missing_ok=True)
        self.assertIn("did not start", said.call_args.args[0])
        self.assertLessEqual(clock[0], app.START_TIMEOUT_S + 1)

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
    def test_a_port_held_with_no_answer_is_busy_not_the_hub(self):
        import socket
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            with mock.patch.object(app, "PORT", listener.getsockname()[1]):
                self.assertEqual(app.port_holder(), "busy")   # nothing ever answers on it
                self.assertFalse(app.hub_is_up())
            port = listener.getsockname()[1]
        with mock.patch.object(app, "PORT", port):
            self.assertIsNone(app.port_holder())

    def serve(self, reply):
        """A listener on a free port that answers every connection with reply(connection), on its own thread."""
        import socket
        import threading
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        self.addCleanup(listener.close)

        def run():
            while True:
                try:
                    connection, _ = listener.accept()
                except OSError:
                    return
                with connection:
                    reply(connection)
        threading.Thread(target=run, daemon=True).start()
        return listener.getsockname()[1]

    def test_a_connection_dropped_unanswered_is_not_the_hub(self):
        """Codex's review 19B: a listener that closed the HTTP connection was taken for the Hub."""
        port = self.serve(lambda connection: connection.recv(1024))   # reads the request, closes without a word
        with mock.patch.object(app, "PORT", port):
            self.assertEqual(app.port_holder(), "busy")

    def test_a_slow_answer_is_given_up_within_the_look_s_time(self):
        """Codex's review 25C: an answer sent a piece at a time took a look of 0.2 s to 0.8 s."""
        import time as clock

        def slowly(connection):
            connection.recv(1024)
            connection.sendall(b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n")
            for piece in (b'{"op', b'en": ', b'0}'):
                clock.sleep(.25)
                try:
                    connection.sendall(piece)
                except OSError:
                    return
        port = self.serve(slowly)
        with mock.patch.object(app, "PORT", port):
            began = clock.monotonic()
            self.assertEqual(app.port_holder(.2), "busy")
            self.assertLess(clock.monotonic() - began, .45)
            self.assertEqual(app.port_holder(3.0), "hub", "given the time, the same answer is the Hub's")

    def test_the_looks_keep_within_the_one_time(self):
        clock = [0.0]
        budgets = []

        def look(budget=3.0):
            budgets.append(round(budget, 3))
            clock[0] += budget   # each look as slow as it may be
            return "busy"
        with mock.patch.object(app, "port_holder", look), mock.patch.object(app.time, "monotonic", lambda: clock[0]), \
                mock.patch.object(app.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s)):
            self.assertEqual(app.held_until_known(20, waiting=("busy", None)), "busy")
        self.assertLessEqual(clock[0], 20 + 1e-6)
        self.assertTrue(all(budget <= 3 for budget in budgets))

    def test_an_answer_cut_short_of_its_length_is_not_the_hub(self):
        """Codex's review 26C: 11 bytes of the 139 it said, then closed, and the window opened."""
        def short(connection):
            connection.recv(1024)
            connection.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: 139\r\n\r\n{\"open\": 0}")
        port = self.serve(short)
        with mock.patch.object(app, "PORT", port):
            self.assertEqual(app.port_holder(), "busy")

        def whole(connection):
            connection.recv(1024)
            connection.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: 11\r\n\r\n{\"open\": 0}")
        port = self.serve(whole)
        with mock.patch.object(app, "PORT", port):
            self.assertEqual(app.port_holder(), "hub")

    def test_an_answer_that_is_not_http_is_another_program(self):
        """Codex's review 19B: a status line that was not HTTP raised in the launcher."""
        def garbage(connection):
            connection.recv(1024)
            connection.sendall(b"SSH-2.0-OpenSSH_9.6\r\n")
        port = self.serve(garbage)
        with mock.patch.object(app, "PORT", port):
            self.assertEqual(app.port_holder(), "other")

    def test_a_program_that_answers_otherwise_is_not_the_hub(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import threading
        for body, holder in ((b"<html>not found</html>", "other"), (b'{"open": 0}', "hub")):
            class Answer(BaseHTTPRequestHandler):
                def do_GET(self):
                    self.send_response(200 if holder == "hub" else 404)
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, *args):
                    pass
            server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with mock.patch.object(app, "PORT", server.server_address[1]):
                    self.assertEqual(app.port_holder(), holder)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
