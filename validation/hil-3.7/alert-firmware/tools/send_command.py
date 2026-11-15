#!/usr/bin/env python3
"""Send newline-delimited LED commands and require their completion ACK."""

import argparse
import sys
import time

import serial
from serial.tools import list_ports


def read_line(port, deadline):
    """Accumulate partial USB reads until newline, bounded by a deadline."""
    data = bytearray()
    while time.monotonic() < deadline:
        byte = port.read(1)
        if byte == b"\n":
            return data.rstrip(b"\r").decode("ascii", errors="replace")
        data.extend(byte)
        if len(data) > 256:
            raise RuntimeError("设备回复超过 256 字节，无法识别固件协议")
    raise TimeoutError("等待设备回复超时；检查串口、DTR 与当前固件")


def main():
    parser = argparse.ArgumentParser(description="XIAO NeoPixel 分区命令发送器")
    parser.add_argument("commands", nargs="*", choices=["1", "2", "3", "4", "OFF", "ALERT"])
    parser.add_argument("--port", help="例如 /dev/cu.usbmodem101；未指定则尝试唯一匹配")
    parser.add_argument("--list", action="store_true", help="列出串口后退出")
    parser.add_argument("--hold", type=float, default=0.0, help="每条命令 ACK 后保持的秒数")
    parser.add_argument("--timeout", type=float, default=5.0, help="每次等待回复的超时秒数")
    args = parser.parse_args()
    ports = list(list_ports.comports())
    if args.list:
        for item in ports:
            print(f"{item.device}\t{item.description}\t{item.hwid}")
        return 0
    if not args.commands:
        parser.error("需要至少一个命令：1 / 2 / 3 / 4 / OFF / ALERT")
    if args.timeout <= 0 or args.hold < 0:
        parser.error("--timeout 必须大于零，--hold 不能为负")
    port_name = args.port
    if port_name is None:
        matches = [item.device for item in ports
                   if item.vid == 0x2FE3 and item.pid == 0x0004]
        if len(matches) != 1:
            parser.error("未找到唯一 Zephyr USB 串口；先用 --list，然后指定 --port")
        port_name = matches[0]
    with serial.Serial(port_name, baudrate=115200, timeout=0.1,
                       write_timeout=1, rtscts=False, dsrdtr=False) as port:
        # pySerial can assert DTR then flush input while opening, losing READY.
        # Give firmware time to observe a close, then start a fresh session.
        port.dtr = False
        time.sleep(0.1)
        port.reset_input_buffer()
        port.dtr = True
        deadline = time.monotonic() + args.timeout
        while True:
            line = read_line(port, deadline)
            print(line, flush=True)
            if line.startswith("READY ") or line.startswith("ERR STARTUP LED "):
                break
        for command in args.commands:
            port.write((command + "\n").encode("ascii"))
            port.flush()
            deadline = time.monotonic() + args.timeout
            while True:
                line = read_line(port, deadline)
                print(line, flush=True)
                if line == f"ACK {command}":
                    break
                if line.startswith("ERR "):
                    raise RuntimeError(f"命令 {command} 被设备拒绝：{line}")
            time.sleep(args.hold)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (serial.SerialException, TimeoutError, RuntimeError) as error:
        print(f"错误：{error}", file=sys.stderr)
        sys.exit(1)
