"""validation/mvp/care-events/send_test_events.py, with the USB console and the gateway's port stood in for (B-140,
Codex's review 20B): a console named that does not answer fails rather than passing on the counts alone."""
import contextlib
import importlib.util
import io
from pathlib import Path
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[3] / "validation" / "mvp" / "care-events" / "send_test_events.py"

try:
    import serial  # noqa: F401
except ImportError:
    serial = None


def load():
    spec = importlib.util.spec_from_file_location("send_test_events", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Quiet:
    """A console that never shows the prompt."""

    def __init__(self, *args, **kwargs):
        self.closed = False

    def write(self, data):
        pass

    def read(self, size):
        return b""

    def close(self):
        self.closed = True


@unittest.skipIf(serial is None, "needs pyserial")
class SendTestEvents(unittest.TestCase):
    def setUp(self):
        self.script = load()
        self.connect = mock.patch.object(self.script.socket, "create_connection").start()
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(self.script.time, "monotonic", side_effect=iter(range(0, 10_000, 3))).start()

    def run_main(self, *args, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.script.main(*args, **kwargs)
        return code, out.getvalue()

    def test_a_console_named_that_does_not_answer_fails_before_sending_anything(self):
        with mock.patch.object(self.script.serial, "Serial", Quiet):
            code, out = self.run_main("192.0.2.1", "COM9")
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)
        self.assertNotIn("PASS", out)
        self.connect.assert_not_called()

    def test_a_console_named_that_cannot_be_opened_fails(self):
        def refused(*args, **kwargs):
            raise self.script.serial.SerialException("could not open port 'COM9'")
        with mock.patch.object(self.script.serial, "Serial", refused):
            code, out = self.run_main("192.0.2.1", "COM9")
        self.assertEqual(code, 1)
        self.connect.assert_not_called()

    def test_no_console_on_usb_fails_unless_counts_only(self):
        with mock.patch.object(self.script.list_ports, "comports", return_value=[]):
            code, out = self.run_main("192.0.2.1")
        self.assertEqual(code, 1)
        self.assertIn("--counts-only", out)
        self.connect.assert_not_called()

    def test_counts_only_says_what_it_did_not_see(self):
        statuses = iter([{"frames_rejected": 3}, {"frames_rejected": 3}, {"frames_rejected": 4}, None])
        with mock.patch.object(self.script, "last_status", lambda *args: next(statuses)):
            code, out = self.run_main("192.0.2.1", counts_only=True)
        self.assertEqual(code, 0)
        self.assertIn("PASS (counts only", out)
        self.assertIn("not seen", out)

    def test_counts_only_still_fails_on_the_counts(self):
        statuses = iter([{"frames_rejected": 3}, {"frames_rejected": 4}, {"frames_rejected": 5}, None])
        with mock.patch.object(self.script, "last_status", lambda *args: next(statuses)):
            code, out = self.run_main("192.0.2.1", counts_only=True)
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)


if __name__ == "__main__":
    unittest.main()
