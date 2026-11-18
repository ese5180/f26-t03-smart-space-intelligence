"""Take the Hub's place on the gateway's TCP port, send one test check-in and one test alert, and watch the USB log.

Stop the Hub first: the gateway keeps one receiver. The script writes nothing to the gateway's shell except an empty line
to find the prompt and, at the end, `s2i upload`, so the heartbeat with the counts goes up as well.

    python send_test_events.py GATEWAY_IP
"""
import socket
import sys
import threading
import time
from pathlib import Path

import serial
from serial.tools import list_ports

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "software" / "hub"))
from s2i_hub import protocol as p  # noqa: E402

PORT = 7402
SEGGER_VID = 0x1366
KEEP = ("Care ", "Alert upload", "Diagnostics", "release check")


def find_shell():
    """The gateway's USB console: the J-Link port that answers with the shell prompt."""
    for port in sorted(info.device for info in list_ports.comports() if info.vid == SEGGER_VID):
        link = serial.Serial(port, 115200, timeout=.1)
        link.write(b"\r\n")
        seen, end = b"", time.monotonic() + 2
        while time.monotonic() < end:
            seen += link.read(256)
        if b"uart:~$" in seen:
            return port, link
        link.close()
    return None, None


def show_log(link, stop):
    buffer = b""
    while not stop.is_set():
        buffer += link.read(512)
        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            text = line.decode("utf-8", "replace").strip()
            if any(word in text for word in KEEP):
                print(f"  usb {time.strftime('%H:%M:%S')} {text}", flush=True)


def last_status(decoder, sock, seconds):
    """The last gateway status in this many seconds. Its frames_rejected counts what the gateway refused."""
    last, end = None, time.monotonic() + seconds
    sock.settimeout(.5)
    while time.monotonic() < end:
        try:
            data = sock.recv(8192)
        except socket.timeout:
            continue
        for message in decoder.feed(data):
            if "invalid" in message:
                continue
            if message["kind"] == p.GATEWAY_STATUS:
                last = message
            elif message["kind"] == p.GATEWAY_INFO:
                print("  gateway", message["version"], "confirmed", message["confirmed"], flush=True)
    return last


def main(host):
    port, link = find_shell()
    print("USB shell:", port, flush=True)
    stop = threading.Event()
    if link:
        threading.Thread(target=show_log, args=(link, stop), daemon=True).start()

    sock = socket.create_connection((host, PORT), timeout=5)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    decoder = p.StreamDecoder()
    sock.sendall(p.envelope(p.HELLO) + p.envelope(p.INFO_REQUEST))
    before = last_status(decoder, sock, 4)
    print("before: frames_rejected", before and before["frames_rejected"], flush=True)

    print(time.strftime("%H:%M:%S"), "send a test check-in (not moving) and a test alert (on the floor, fast drop)", flush=True)
    sock.sendall(p.envelope(p.CARE_EVENT, p.encode_care_event("check", "still")) +
                 p.envelope(p.CARE_EVENT, p.encode_care_event("alert", "floor", sudden=True)))
    after = last_status(decoder, sock, 4)
    print("after:  frames_rejected", after and after["frames_rejected"], flush=True)

    sock.sendall(p.envelope(p.CARE_EVENT, bytes((1, 9, 1, 0))))   # an unknown event must be refused
    bad = last_status(decoder, sock, 3)
    print("after a bad one: frames_rejected", bad and bad["frames_rejected"], flush=True)

    last_status(decoder, sock, 25)   # the alert's own upload is due about 3 s after it
    sock.close()

    if link:
        print(time.strftime("%H:%M:%S"), "s2i upload: the heartbeat with the counts", flush=True)
        link.write(b"s2i upload\r\n")
        time.sleep(30)
        stop.set()
        time.sleep(.3)
        link.close()
    print("done", time.strftime("%H:%M:%S"))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
