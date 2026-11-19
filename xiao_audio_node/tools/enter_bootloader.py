#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Put the XIAO into its UF2 bootloader so `west flash -r uf2` can run.

Sends the "1200 baud touch" (open the board's serial port at 1200 baud, then
close it). The firmware answers by writing 0x57 to GPREGRET and soft-resetting,
and the UF2 bootloader then shows the XIAO-SENSE drive. This script waits for
that drive and exits 0, so it can be chained in front of west flash:

    .venv/bin/python tools/enter_bootloader.py && west flash -r uf2 -d build

If the drive is already mounted it exits 0 immediately. If the running firmware
does not support the touch (or has crashed), it exits 1: double-tap RESET once.
"""

from __future__ import annotations

import argparse
import glob
import sys
import time
from pathlib import Path

import serial
from serial.tools import list_ports

ZEPHYR_VID = 0x2FE3
TOUCH_BAUD = 1200
MOUNT_GLOBS = (
    "/Volumes/*/INFO_UF2.TXT",  # macOS
    "/media/*/*/INFO_UF2.TXT",  # Linux desktop auto-mount
    "/run/media/*/*/INFO_UF2.TXT",
)


def uf2_drives() -> list[Path]:
    found = []
    for pattern in MOUNT_GLOBS:
        for info in glob.glob(pattern):
            try:
                text = Path(info).read_text(errors="replace")
            except OSError:
                continue
            if "nRF52840" in text or "XIAO" in text.upper():
                found.append(Path(info).parent)
    return found


def board_ports() -> list[str]:
    ports = [p.device for p in list_ports.comports() if p.vid == ZEPHYR_VID]
    if not ports:
        ports = [p.device for p in list_ports.comports() if "usbmodem" in p.device]
    return sorted(ports)


def touch(port: str) -> bool:
    """Open at 1200 baud and close. Returns False if the port can't be opened."""
    try:
        ser = serial.Serial(port, baudrate=TOUCH_BAUD)
    except (serial.SerialException, OSError) as exc:
        print(f"  {port}: 无法打开（{exc}）")
        return False
    try:
        ser.dtr = False
    except (serial.SerialException, OSError):
        pass
    ser.close()
    print(f"  {port}: 已发送 1200 波特率触发")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--timeout", type=float, default=10.0,
                    help="seconds to wait for the XIAO-SENSE drive (default 10)")
    args = ap.parse_args()

    drives = uf2_drives()
    if drives:
        print(f"UF2 盘已存在：{drives[0]}，可以直接 west flash")
        return 0

    ports = board_ports()
    if not ports:
        print("没找到 XIAO 的串口，也没有 XIAO-SENSE 盘。检查 USB 线；"
              "若板子程序已死机，请双击 RESET。")
        return 1

    print("让 XIAO 进入 UF2 烧录模式：")
    # One accepted touch is enough; the board resets right after it.
    for port in ports:
        if touch(port):
            break

    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        drives = uf2_drives()
        if drives:
            # Give macOS a moment to finish mounting before west copies the file.
            time.sleep(0.5)
            print(f"UF2 盘已出现：{drives[0]}")
            return 0
        time.sleep(0.2)

    print(f"{args.timeout:.0f} 秒内没有出现 XIAO-SENSE 盘。当前固件可能不支持自动进入，"
          "或程序已死机：请双击 RESET 后再 west flash。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
