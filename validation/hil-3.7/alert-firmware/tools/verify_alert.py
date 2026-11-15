#!/usr/bin/env python3
"""Capture one ALERT with a physical Logic 8 or verify an exported CH0 CSV."""

import argparse
import csv
import json
import subprocess
import sys
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener


SAMPLE_RATE = 25_000_000
CAPTURE_SECONDS = 5
FRAME_GAP = Decimal("0.00005")
MIN_INTERVAL_MS = Decimal("475")
MAX_INTERVAL_MS = Decimal("525")
MIN_TAIL_SECONDS = Decimal("0.5")
RED_FRAME = [0x001900] * 8 + [0] * 22
BLACK_FRAME = [0] * 30


def saleae_call(name, arguments):
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": name, "arguments": arguments}}
    request = Request(
        "http://127.0.0.1:10530/",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"},
    )
    # The instrument listens locally even when a system HTTP proxy is in use.
    with build_opener(ProxyHandler({})).open(request, timeout=12) as response:
        reply = json.load(response)
    if "error" in reply:
        raise RuntimeError(f"{name}: {reply['error']}")
    result = reply["result"]
    if result.get("isError"):
        raise RuntimeError(f"{name}: {result['content'][0]['text']}")
    return result.get("structuredContent", {})


def capture_alert(port, directory):
    directory.mkdir(parents=True, exist_ok=True)
    raw_csv = directory / "digital.csv"
    capture_file = directory / "neopixel-alert.sal"
    report_file = directory / "alert-verification.txt"
    for path in (raw_csv, capture_file, report_file):
        if path.exists():
            raise FileExistsError(f"{path} already exists. Choose a new output directory.")

    response = saleae_call("get_devices", {"includeSimulationDevices": False})
    devices = [device for device in response["devices"]
               if not device["isSimulation"] and device["deviceType"] == "Logic8"]
    if len(devices) != 1:
        raise RuntimeError("Connect exactly one physical Logic 8 to Logic 2.")
    response = saleae_call("start_capture", {
        "deviceId": devices[0]["deviceId"],
        "logicDeviceConfiguration": {
            "logicChannels": {"digitalChannels": [0]},
            "digitalSampleRate": SAMPLE_RATE,
        },
        "captureConfiguration": {"timedCaptureMode": {"durationSeconds": CAPTURE_SECONDS}},
    })
    capture_id = response["captureId"]
    time.sleep(0.25)
    sender = Path(__file__).with_name("send_command.py")
    result = subprocess.run(
        [sys.executable, str(sender), "--port", port, "ALERT"],
        capture_output=True, text=True,
    )

    saleae_call("wait_capture", {"captureId": capture_id})
    saleae_call("export_raw_data_csv", {
        "captureId": capture_id, "directory": str(directory),
        "logicChannels": {"digitalChannels": [0]}, "analogDownsampleRatio": 1,
    })
    saleae_call("save_capture", {"captureId": capture_id, "filepath": str(capture_file)})

    serial_output = result.stdout + result.stderr
    ack = result.returncode == 0 and serial_output.splitlines().count("ACK ALERT") == 1
    passed, report = verify_capture(raw_csv)
    report = (
        f"Instrument: physical Logic 8, CH0 digital at {SAMPLE_RATE // 1_000_000} MS/s\n"
        f"Stimulus: one ALERT command on {port}\n"
        f"{serial_output.rstrip()}\n"
        f"{report}\n"
        f"Single ALERT acknowledgment: {'PASS' if ack else 'FAIL'}\n"
        f"Overall: {'PASS' if passed and ack else 'FAIL'}"
    )
    report_file.write_text(report + "\n", encoding="utf-8")
    return passed and ack, report


def read_frames(path):
    """Group the CH0 high pulses by the low gaps between data frames."""
    frames = []
    state = 0
    last_time = Decimal("-1")
    last_fall = None
    with path.open(newline="", encoding="utf-8-sig") as file:
        rows = csv.reader(file)
        if next(rows, None) != ["Time [s]", "Channel 0"]:
            raise ValueError("Expected Logic 2 digital CSV exported for CH0 only.")
        for row_number, (timestamp, level) in enumerate(rows, start=2):
            now = Decimal(timestamp)
            next_state = int(level)
            if not now.is_finite() or now < 0 or now < last_time or next_state not in (0, 1):
                raise ValueError(f"Invalid timestamp or CH0 level on row {row_number}.")
            if row_number == 2 and next_state != 0:
                raise ValueError("The capture must start with CH0 idle low.")
            if state == 0 and next_state == 1:
                if last_fall is None or now - last_fall > FRAME_GAP:
                    frames.append((now, []))
                rise = now
            elif state == 1 and next_state == 0:
                frames[-1][1].append(now - rise)
                last_fall = now
            last_time = now
            state = next_state
    if state != 0:
        raise ValueError("The capture ended in the middle of a high pulse.")
    return frames, last_time - last_fall if last_fall is not None else Decimal("0")


def decode_pixels(pulses):
    # The measured I2S encoding uses ~0.32 us high for 0 and ~0.64 us for 1.
    # Reject suspicious pulses before comparing the decoded pixel data.
    bits = []
    for pulse in pulses:
        if Decimal("0.00000024") <= pulse <= Decimal("0.00000044"):
            bits.append("0")
        elif Decimal("0.00000052") <= pulse <= Decimal("0.00000076"):
            bits.append("1")
        else:
            raise ValueError(f"unexpected high-pulse width {pulse * 1_000_000:.3f} us")
    return [int("".join(bits[offset:offset + 24]), 2)
            for offset in range(0, len(bits), 24)]


def verify_capture(path):
    frames, tail_seconds = read_frames(path)
    failures = []
    report = [f"Frame count: {len(frames)} (expected 6)"]
    if len(frames) != 6:
        failures.append("Expected exactly six frames.")
    for index, (start, pulses) in enumerate(frames):
        label = f"Frame {index + 1}"
        is_red = index % 2 == 0
        expected = RED_FRAME if is_red else BLACK_FRAME
        interval_text = ""
        if index:
            interval = (start - frames[index - 1][0]) * 1000
            interval_text = f", interval={interval:.3f} ms"
            if not MIN_INTERVAL_MS <= interval <= MAX_INTERVAL_MS:
                failures.append(f"{label}: {interval:.3f} ms outside 475–525 ms.")
        report.append(f"{label}: t={start:.6f} s{interval_text}, {len(pulses)} bits"
                      f", expected {'red on pixels 0–7' if is_red else 'all black'}")
        if len(pulses) != 720:
            failures.append(f"{label}: expected 720 bits for 30 pixels.")
            continue
        try:
            pixels = decode_pixels(pulses)
        except ValueError as error:
            failures.append(f"{label}: {error}.")
            continue
        if pixels != expected:
            failures.append(f"{label}: GRB pixel data did not match.")
        report[-1] += f", nonzero pixels={sum(bool(pixel) for pixel in pixels)}"

    report.append(f"Observed idle after last falling edge: {tail_seconds * 1000:.3f} ms")
    if tail_seconds < MIN_TAIL_SECONDS:
        failures.append("Expected at least 500 ms of idle after the last frame.")
    report.extend(f"FAIL: {failure}" for failure in failures)
    report.append(f"Waveform verification: {'FAIL' if failures else 'PASS'}")
    return not failures, "\n".join(report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    capture = modes.add_parser("capture", help="Capture and verify one physical ALERT")
    capture.add_argument("--port", required=True, help="XIAO USB serial port")
    capture.add_argument("--output", required=True, type=Path, help="Evidence directory")
    verify = modes.add_parser("verify", help="Verify an existing CH0 digital.csv")
    verify.add_argument("csv", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "capture":
            passed, report = capture_alert(args.port, args.output.resolve())
        else:
            passed, report = verify_capture(args.csv)
        print(report)
        return 0 if passed else 1
    except (InvalidOperation, OSError, RuntimeError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
