"""Reproduce the open-time READY flush race with a deterministic USB peer."""
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "send_command", Path(__file__).resolve().parents[1] / "tools/send_command.py")
sender = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sender)


class FlushedReadyPort:
    """Model an open port whose implicit DTR-high READY was already flushed."""
    def __init__(self):
        self.received = bytearray()
        self.low_since = None
        self.cleared_while_low = False
        self.current_dtr = True
        self.writes = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    @property
    def dtr(self):
        return self.current_dtr

    @dtr.setter
    def dtr(self, value):
        if not value:
            self.low_since = time.monotonic()
        elif self.low_since is not None and self.cleared_while_low:
            # Firmware must have time to observe low in its 10 ms poll loop.
            if time.monotonic() - self.low_since >= 0.05:
                self.received.extend(b"READY commands=1,2,3,4,OFF\r\n")
        self.current_dtr = value

    def reset_input_buffer(self):
        self.received.clear()
        self.cleared_while_low = not self.current_dtr

    def read(self, count):
        if self.received:
            data = bytes(self.received[:count])
            del self.received[:count]
            return data
        time.sleep(0.001)
        return b""

    def write(self, data):
        self.writes.append(data)
        self.received.extend(b"ACK " + data.rstrip(b"\n") + b"\r\n")
        return len(data)

    def flush(self):
        pass


class SenderHandshakeTest(unittest.TestCase):
    def test_recovers_when_open_time_ready_was_flushed(self):
        port = FlushedReadyPort()
        output = io.StringIO()
        with patch.object(sender.serial, "Serial", return_value=port), \
             patch.object(sender.list_ports, "comports", return_value=[]), \
             patch.object(sys, "argv", ["send_command.py", "--port", "fake", "--timeout", "0.2", "1"]), \
             contextlib.redirect_stdout(output):
            try:
                result = sender.main()
            except TimeoutError as error:
                self.fail(f"open-time READY loss was not recovered: {error}")
            self.assertEqual(result, 0)
        self.assertEqual(port.writes, [b"1\n"])
        self.assertIn("READY commands=1,2,3,4,OFF", output.getvalue())
        self.assertIn("ACK 1", output.getvalue())


if __name__ == "__main__":
    unittest.main()
