#!/usr/bin/env python3
"""Capture and compare XIAO current at 5 V using a physical Nordic PPK2."""

import argparse
from array import array
import csv
import math
import os
from pathlib import Path
import select
import statistics
import subprocess
import sys
import time


RATE = 100_000
VOLTAGE_MV = 5_000
CAPTURE_SECONDS = 22
IDLE_START = 3
IDLE_END = 8
PRESS_SECONDS = 9
BIN_SAMPLES = RATE // 10
OVERCURRENT_SAMPLES = RATE // 20
OVERCURRENT_UA = 75_000
SAMPLE_HEADER = ("sample_index", "current_uA")


def select_port(api, port):
    ports = api.list_devices()
    if port is not None:
        if port not in ports:
            raise ValueError(f"Requested port is not enumerated as a PPK2: {port}. Found: {ports}")
        return port
    if len(ports) != 1:
        raise ValueError(f"Connect one PPK2 or specify --port from the PPK2 list: {ports}")
    return ports[0]


def drain_stopped_stream(ppk):
    """Discard samples left buffered by an interrupted session."""
    quiet_since = time.monotonic()
    deadline = quiet_since + 3.0
    while time.monotonic() - quiet_since < 0.5:
        if time.monotonic() > deadline:
            raise RuntimeError("PPK2 did not stop streaming before setup.")
        if ppk.get_data():
            quiet_since = time.monotonic()


def capture(output, requested_port, speak):
    from ppk2_api.ppk2_api import PPK2_API

    class CheckedPPK2(PPK2_API):
        # ppk2-api 0.9.2 otherwise logs write errors without informing the caller.
        def _write_serial(self, command):
            payload = bytes(command)
            if self.ser.write(payload) != len(payload):
                raise OSError("Incomplete PPK2 serial command.")
            self.ser.flush()

        def get_data(self):
            # Read as data becomes available on macOS instead of polling in_waiting.
            if os.name != "posix":
                time.sleep(0.005)
                return super().get_data()
            fd = self.ser.fileno()
            if not select.select([fd], [], [], 0.025)[0]:
                return b""
            data = os.read(fd, 65_536)
            if not data:
                raise OSError("PPK2 serial stream closed.")
            return data

    port = select_port(PPK2_API, requested_port)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", newline="") as raw_file:
        writer = csv.writer(raw_file)
        writer.writerow(SAMPLE_HEADER)
        samples = array("d")
        ppk = CheckedPPK2(port, timeout=1, write_timeout=1, exclusive=True)
        abort = None
        try:
            ppk.toggle_DUT_power("OFF")
            ppk.stop_measuring()
            drain_stopped_stream(ppk)
            if not ppk.get_modifiers():
                raise RuntimeError("Could not read the PPK2 calibration data. Reconnect it and retry.")
            ppk.use_source_meter()
            ppk.set_source_voltage(VOLTAGE_MV)
            print(f"{port}: {VOLTAGE_MV / 1_000:.1f} V Source Meter. "
                  "Keep the button released until PRESS.", flush=True)
            ppk.toggle_DUT_power("ON")
            ppk.start_measuring()
            start = time.monotonic()
            pending = b""
            press_announced = False
            overcurrent_start = 0
            while time.monotonic() - start < CAPTURE_SECONDS:
                data = pending + ppk.get_data()
                end = len(data) - len(data) % 4
                pending = data[end:]
                if end:
                    current, _ = ppk.get_samples(data[:end])
                    if len(current) != end // 4:
                        raise RuntimeError("PPK2 discarded samples while decoding its serial stream.")
                    samples.extend(current)
                    while len(samples) - overcurrent_start >= OVERCURRENT_SAMPLES:
                        stop = overcurrent_start + OVERCURRENT_SAMPLES
                        if statistics.fmean(samples[overcurrent_start:stop]) > OVERCURRENT_UA:
                            abort = "overcurrent: a 50 ms block exceeded 75 mA"
                            break
                        overcurrent_start = stop
                if abort:
                    break
                if not press_announced and time.monotonic() - start >= PRESS_SECONDS:
                    print("\aPRESS: tap D3 once now, then release it. Look for the wake LED.", flush=True)
                    if speak:
                        subprocess.Popen(["/usr/bin/say", "Press and release the wake button now"])
                    press_announced = True
        finally:
            try:
                ppk.toggle_DUT_power("OFF")
            finally:
                try:
                    ppk.stop_measuring()
                finally:
                    ppk.ser.close()

        # Do not let formatting or disk I/O slow down the hardware stream.
        writer.writerows((index, f"{value:.3f}") for index, value in enumerate(samples))
    print(f"PPK2 OFF command sent. Saved {len(samples):,} samples to {output}.", flush=True)
    if abort:
        raise RuntimeError(abort)
    # PPK2 supplies nominal 100 kS/s and its serial records lack sequence numbers.
    if not (CAPTURE_SECONDS - 0.6) * RATE <= len(samples) <= (CAPTURE_SECONDS + 0.6) * RATE:
        raise RuntimeError(f"Sample count disagrees with the {CAPTURE_SECONDS} s capture. Check USB and retry.")


def load_trace(path):
    samples = array("d")
    with path.open(newline="") as raw_file:
        reader = csv.reader(raw_file)
        if tuple(next(reader, ())) != SAMPLE_HEADER:
            raise ValueError(f"{path} is not a raw CSV produced by this tool.")
        for index, (index_text, current_text) in enumerate(reader):
            if int(index_text) != index:
                raise ValueError(f"Sample index is missing or out of order in {path}.")
            current = float(current_text)
            if not math.isfinite(current):
                raise ValueError(f"Invalid current reading at sample {index} in {path}.")
            samples.append(current)
    if not (CAPTURE_SECONDS - 0.6) * RATE <= len(samples) <= (CAPTURE_SECONDS + 0.6) * RATE:
        raise ValueError(f"Incomplete capture in {path}: {len(samples):,} samples.")
    return samples


def trace_report(path):
    samples = load_trace(path)
    idle = samples[IDLE_START * RATE:IDLE_END * RATE]
    idle_mean = statistics.fmean(idle)
    bins = [statistics.fmean(samples[start:start + BIN_SAMPLES])
            for start in range(0, len(samples) - BIN_SAMPLES + 1, BIN_SAMPLES)]
    wake_floor = idle_mean + max(250.0, abs(idle_mean) * 0.15)
    idle_tolerance = max(30.0, abs(idle_mean) * 0.20)
    idle_bins = bins[IDLE_START * 10:IDLE_END * 10]
    idle_seconds = [statistics.fmean(idle_bins[start:start + 10])
                    for start in range(0, len(idle_bins), 10)]
    settled = (all(abs(value - idle_mean) <= idle_tolerance for value in idle_seconds)
               and not any(value >= wake_floor for value in idle_bins))
    wake = next((index for index in range(PRESS_SECONDS * 10, len(bins) - 2)
                 if all(value >= wake_floor for value in bins[index:index + 3])), None)
    back_to_idle = wake is not None and any(
        all(abs(value - idle_mean) <= idle_tolerance for value in bins[index:index + 5])
        for index in range(wake + 3, len(bins) - 4)
    )
    ok = settled and wake is not None and back_to_idle
    wake_text = f"{wake / 10:.1f} s" if wake is not None else "missing"
    line = (
        f"{path.name}: 3–8 s mean {idle_mean:.3f} µA, {len(idle):,} idle samples\n"
        f"  Per-second idle means: {', '.join(f'{value:.3f}' for value in idle_seconds)} µA\n"
        f"  Settled idle: {'yes' if settled else 'no'}\n"
        f"  Wake-like current rise: {wake_text} (>= {wake_floor:.3f} µA for 300 ms)\n"
        f"  Returned to idle: {'yes' if back_to_idle else 'no'}"
    )
    return idle_mean, ok, line


def compare(baseline, optimized):
    before, before_ok, before_report = trace_report(baseline)
    after, after_ok, after_report = trace_report(optimized)
    if before <= 0 or after <= 0:
        raise ValueError("Both calibrated idle means must be positive to demonstrate a reduction.")
    savings = (1 - after / before) * 100
    passed = before_ok and after_ok and savings >= 10
    print(before_report, after_report, sep="\n")
    print(f"Idle current reduction: {savings:.2f}% (require at least 10%).")
    print(f"PPK2 trace checks: {'PASS' if passed else 'FAIL'}")
    print("Verify that the observed current rise matches the operator's button tap and LED indication.")
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("capture", help="Source 5.0 V and record a 22 s raw trace")
    record.add_argument("output", type=Path)
    record.add_argument("--port", help="Explicit PPK2 serial port. Default: the only enumerated PPK2.")
    record.add_argument("--speak", action="store_true", help="Read the press prompt aloud on macOS")
    inspect = commands.add_parser("inspect", help="Check the idle and wake windows of one trace")
    inspect.add_argument("trace", type=Path)
    verify = commands.add_parser("compare", help="Compare the same 3–8 s idle window in two raw traces")
    verify.add_argument("baseline", type=Path)
    verify.add_argument("optimized", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "capture":
            capture(args.output, args.port, args.speak)
            return 0
        if args.command == "inspect":
            _, passed, report = trace_report(args.trace)
            print(report)
            return 0 if passed else 1
        return 0 if compare(args.baseline, args.optimized) else 1
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Capture interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
