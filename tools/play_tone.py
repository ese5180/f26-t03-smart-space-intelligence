#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Ask the XIAO audio node to play a speaker test sound.

Sends one command byte on the board's PCM serial port (the same port
tools/live_waveform.py reads), then exits:
    tone   'T'  1 kHz sine for 1 s
    chime  'C'  C5-E5-G5-C6, about 1 s

The live waveform viewer opens that port exclusively, so close the viewer
first, or use its own speaker buttons instead (keys T and C).
The board logs "Played ..." on its log port when the sound has finished.

Usage:
    .venv/bin/python tools/play_tone.py              # tone
    .venv/bin/python tools/play_tone.py chime
    .venv/bin/python tools/play_tone.py tone --repeat 3
    .venv/bin/python tools/play_tone.py --port /dev/cu.usbmodem1103
"""

from __future__ import annotations

import argparse
import sys
import time

from live_waveform import CMD_CHIME, CMD_TONE, FrameParser, candidate_ports, open_and_probe

SOUNDS = {"tone": CMD_TONE, "chime": CMD_CHIME}
# Each sound lasts about 1 s; the board ignores commands while one is playing.
REPEAT_GAP_S = 1.5


def find_pcm_port(port: str | None):
    """Open the port that is streaming PCM frames, the same way the viewer does."""
    for device in [port] if port else candidate_ports():
        ser, _ = open_and_probe(device, FrameParser())
        if ser is not None:
            return ser
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sound", nargs="?", choices=sorted(SOUNDS), default="tone")
    ap.add_argument("--port", help="PCM serial port (default: auto-detect)")
    ap.add_argument("--repeat", type=int, default=1, help="play it N times")
    args = ap.parse_args(argv)

    ser = find_pcm_port(args.port)
    if ser is None:
        print("找不到正在发 PCM 帧的串口：检查 USB 线、固件，或先关掉 live_waveform.py",
              file=sys.stderr)
        return 1

    with ser:
        for i in range(max(args.repeat, 1)):
            if i:
                time.sleep(REPEAT_GAP_S)
            ser.write(SOUNDS[args.sound])
            ser.flush()
            print(f"{ser.port}: 已发送 {args.sound} ('{SOUNDS[args.sound].decode()}')")
        # Let the USB stack deliver the last byte before the port closes.
        time.sleep(0.1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
