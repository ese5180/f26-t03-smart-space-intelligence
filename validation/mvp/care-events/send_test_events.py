"""Take the Hub's place on the gateway's TCP port, send one test check-in and one test alert, and watch the USB log.

Stop the Hub first: the gateway keeps one receiver. The script writes nothing to the gateway's shell except an empty line
to find the prompt and, at the end, `s2i upload`, so the heartbeat with the counts goes up as well.

    python send_test_events.py GATEWAY_IP [--port COMx | --counts-only]

With more than one gateway on USB, name the one at GATEWAY_IP with --port: the first that answered was taken, and its
log could be another gateway's (review of 11/23, B-140). A console named, or the only one, that does not answer with
the prompt is a FAIL: going on without it, the PASS said nothing of the log or the upload (Codex's review 20B). With
no gateway on USB at all, --counts-only checks only what the gateway refused, and says so.

The two test events count in Memfault as a real check-in and alert do (room_care_checks, room_care_alerts): run it on
a gateway whose counts are for testing. It ends with PASS or FAIL: the two events taken, the unknown one refused, and
the USB log watched and the upload asked for, unless --counts-only.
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


def find_shell(wanted=None):
    """The gateway's USB console: the J-Link port that answers with the shell prompt. wanted: the one named; without
    it, the only one: with two, whichever answered first was taken. (None, None) when none answers; one named that
    cannot be opened is as one that does not answer."""
    found = []
    ports = [wanted] if wanted else sorted(info.device for info in list_ports.comports() if info.vid == SEGGER_VID)
    for port in ports:
        try:
            link = serial.Serial(port, 115200, timeout=.1)
        except (serial.SerialException, OSError) as exc:
            print(f"  {port}: {exc}", flush=True)
            continue
        link.write(b"\r\n")
        seen, end = b"", time.monotonic() + 2
        while time.monotonic() < end:
            seen += link.read(256)
        if b"uart:~$" in seen:
            found.append((port, link))
        else:
            link.close()
    if len(found) > 1:
        for _, link in found:
            link.close()
        sys.exit(f"More than one gateway on USB ({', '.join(port for port, _ in found)}): name the one at the address "
                 f"given with --port")
    return found[0] if found else (None, None)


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


def main(host, wanted=None, counts_only=False):
    if counts_only:
        port, link = None, None
        print("USB shell: none (--counts-only: the log and the upload are not watched)", flush=True)
    else:
        port, link = find_shell(wanted)
        if link is None:
            # what the log and the upload show was part of the test; without them a PASS would claim what was not seen
            print(f"FAIL: {'the console ' + wanted if wanted else 'no gateway console on USB'} did not answer with "
                  f"the prompt. Check the cable and that nothing else has the port open, or run with --counts-only to "
                  f"check only what the gateway refuses.", flush=True)
            return 1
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
    print("  (the two test events count in Memfault as a real check-in and alert do)", flush=True)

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
    # judged: the two taken (nothing more refused), the unknown one refused once
    counts = [status and status["frames_rejected"] for status in (before, after, bad)]
    passed = None not in counts and counts[1] == counts[0] and counts[2] == counts[1] + 1
    if passed and counts_only:
        print("PASS (counts only: the two taken and the unknown one refused; the USB log and the upload were not seen)")
    else:
        print("PASS" if passed else f"FAIL: frames_rejected before, after the two, after the unknown one: {counts}")
    print("done", time.strftime("%H:%M:%S"))
    return 0 if passed else 1


if __name__ == "__main__":
    args = sys.argv[1:]
    wanted = None
    counts_only = "--counts-only" in args
    if counts_only:
        args.remove("--counts-only")
    if "--port" in args:
        at = args.index("--port")
        if at + 1 >= len(args):
            sys.exit(__doc__)
        wanted = args[at + 1]
        del args[at:at + 2]
    if len(args) != 1 or (counts_only and wanted):
        sys.exit(__doc__)
    sys.exit(main(args[0], wanted, counts_only))
