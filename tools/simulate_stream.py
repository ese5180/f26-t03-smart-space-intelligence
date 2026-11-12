#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fake XIAO PCM port for trying the viewer without hardware.

Creates a pseudo-terminal, prints its path, and writes real-time PCM frames in
the firmware's format: a quiet noise floor with a tone burst every 2 s.

    .venv/bin/python tools/simulate_stream.py
    # in another terminal, with the printed path:
    .venv/bin/python tools/live_waveform.py --port /dev/ttys012
"""

from __future__ import annotations

import argparse
import binascii
import os
import struct
import sys
import time
import tty

import numpy as np

SAMPLE_RATE = 16000
FRAME_SAMPLES = 1600  # 100 ms, same as the firmware


def make_frame(seq: int, samples: np.ndarray, flags: int = 0) -> bytes:
    body = struct.pack("<HHH", seq & 0xFFFF, len(samples), flags)
    body += samples.astype("<i2").tobytes()
    crc = binascii.crc_hqx(body, 0xFFFF)
    return b"\xA5\x5A" + body + struct.pack("<H", crc)


def synth(start: int, count: int, rng: np.random.Generator) -> np.ndarray:
    t = (start + np.arange(count)) / SAMPLE_RATE
    noise = rng.normal(0, 120, count)
    phase = t % 2.0
    envelope = np.where(phase < 0.6, np.sin(np.pi * phase / 0.6), 0.0)
    tone = 9000 * envelope * np.sin(2 * np.pi * 440 * t) * (1 + 0.5 * np.sin(2 * np.pi * 3 * t))
    return np.clip(noise + tone, -32768, 32767).astype(np.int16)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rate", type=float, default=SAMPLE_RATE,
                    help="real sample rate to emulate (frames still say 1600 samples)")
    ap.add_argument("--drop-every", type=int, default=0,
                    help="skip one frame every N frames to test loss counting")
    ap.add_argument("--corrupt-every", type=int, default=0,
                    help="flip a byte in one frame every N frames to test CRC")
    ap.add_argument("--seconds", type=float, default=0, help="stop after N s (0 = forever)")
    args = ap.parse_args()

    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    print(os.ttyname(slave), flush=True)

    rng = np.random.default_rng(1)
    period = FRAME_SAMPLES / args.rate
    start = time.monotonic()
    seq = 0
    pending = bytearray()
    next_frame = start
    try:
        while not args.seconds or time.monotonic() - start < args.seconds:
            if time.monotonic() >= next_frame:
                frame = make_frame(seq, synth(seq * FRAME_SAMPLES, FRAME_SAMPLES, rng))
                seq += 1
                next_frame += period
                if args.drop_every and seq % args.drop_every == 0:
                    frame = b""
                elif args.corrupt_every and seq % args.corrupt_every == 0:
                    frame = frame[:100] + bytes([frame[100] ^ 0xFF]) + frame[101:]
                pending += frame
                if len(pending) > 64 * 1024:
                    pending.clear()  # nobody reading: drop, like the firmware does
            # The pty buffer is small, so push bytes out in pieces as it drains.
            try:
                written = os.write(master, pending)
                del pending[:written]
            except BlockingIOError:
                pass
            time.sleep(0.002)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
