"""The speaker node's USB link: its microphone up, speech and sounds down (firmware/audio_node/src/audio_link.h).

Every frame ends with CRC-16/CCITT-FALSE over the bytes after its two sync bytes; all fields are little endian.
  up    microphone  A5 5A | seq u16 | n u16 | flags u16 | int16 * n | crc   (100 ms of 16 kHz)
  up    status      A5 5B | seq u16 | len u16 | payload | crc            (once a second and on every change)
  down  command     5A A5 | seq u16 | len u16 | kind u16 | payload | crc
"""
import queue
import struct
import threading
import time

RATE = 16000
MIC_SYNC, STATUS_SYNC, DOWN_SYNC = b"\xa5\x5a", b"\xa5\x5b", b"\x5a\xa5"
MIC_GAP, MIC_PLAYING = 1, 2
PCM, END, STOP, SOUND, VOLUME = range(5)
SOUNDS = {"chime": 0, "alarm": 1, "test": 2, "heard": 3}
FOREVER = 255
MAX_PAYLOAD = 4096
STATES = ("idle", "speaking", "sound")
STATUS = struct.Struct("<BBBBHIIIIII")
FAULT = struct.Struct("<IBBHII8s")   # status version 3, after the two frame counts
STATUS_FIELDS = ("version", "state", "sound", "volume", "buffered_ms", "underruns", "overruns", "played", "mic_dropped",
                 "bad_frames", "uptime_s")
USB_VID, USB_PID = 0x2FE3, 0x0004
LINK_INTERFACE = "x.2"   # the node's second USB serial port; the radar node's XIAO has only x.0
CHUNK_MS = 40            # speech goes down in pieces this long...
LEAD_S = .25             # ...kept this far ahead of real time, inside the node's one-second buffer
PART_WAIT_S = 40         # how long a reply in parts waits for its next part (the Hub gives up on one after 30 s)
# After a reply's estimated end, until the node says it has played it out, at most this long. The node starts a stream
# only once 300 ms of it is there (B-174), and each underrun puts its end later still: what follows the reply (the siren
# after "staff are told", the time to answer a question) cut its last words short (review P3CV)
PLAYED_WAIT_S = 1.5


def _table():
    table = []
    for byte in range(256):
        crc = byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
        table.append(crc)
    return table


CRC_TABLE = _table()


def crc16(data, crc=0xFFFF):
    for byte in data:
        crc = ((crc << 8) & 0xFFFF) ^ CRC_TABLE[(crc >> 8) ^ byte]
    return crc


def encode_command(seq, kind, payload=b""):
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload too long")
    body = struct.pack("<HHH", seq & 0xFFFF, len(payload), kind) + bytes(payload)
    return DOWN_SYNC + body + struct.pack("<H", crc16(body))


def decode_status(payload):
    if len(payload) < STATUS.size:
        raise ValueError("short status")
    status = dict(zip(STATUS_FIELDS, STATUS.unpack_from(payload)))
    raw = status["state"]
    status["state"] = STATES[raw & 0x3F] if raw & 0x3F < len(STATES) else "unknown"
    status["speaker_ok"] = bool(raw & 0x40)
    if len(payload) >= STATUS.size + 8:   # version 2 (11/21): microphone frames heard, and sent over Bluetooth
        status["mic_heard"], status["mic_sent"] = struct.unpack_from("<II", payload, STATUS.size)
    if len(payload) >= STATUS.size + 8 + FAULT.size:   # version 3: how the node's start came about (its fault.h)
        cause, count, reason, _, pc, lr, thread = FAULT.unpack_from(payload, STATUS.size + 8)
        status["reset_cause"] = cause
        status["faults"] = count
        if count:
            status["last_fault"] = {"reason": reason, "pc": f"0x{pc:08x}", "lr": f"0x{lr:08x}",
                                    "thread": thread.split(b"\0")[0].decode("ascii", "replace")}
    status["mic_ok"] = bool(raw & 0x80)
    return status


class Parser:
    """Bytes from the node in, frames out. Anything that is not a whole, intact frame is skipped a byte at a time."""

    def __init__(self):
        self.buf = bytearray()
        self.bad = 0

    def feed(self, data):
        self.buf += data
        out = []
        buf = self.buf
        while True:
            i = buf.find(b"\xa5")
            if i < 0:
                buf.clear()
                break
            del buf[:i]
            if len(buf) < 6:
                break
            if buf[1] == 0x5A:
                if len(buf) < 8:
                    break
                seq, n, flags = struct.unpack_from("<HHH", buf, 2)
                size = 8 + 2 * n + 2
            elif buf[1] == 0x5B:
                seq, n = struct.unpack_from("<HH", buf, 2)
                size = 6 + n + 2
            else:
                del buf[:1]
                continue
            if n > MAX_PAYLOAD:
                del buf[:1]
                continue
            if len(buf) < size:
                break
            body = bytes(buf[2:size - 2])
            if struct.unpack_from("<H", buf, size - 2)[0] != crc16(body):
                self.bad += 1
                del buf[:1]
                continue
            if buf[1] == 0x5A:
                out.append(("mic", seq, flags, body[6:]))
            else:
                try:
                    out.append(("status", seq, decode_status(body[4:])))
                except ValueError:
                    self.bad += 1
            del buf[:size]
        return out


def _is_link(port):
    return port.vid == USB_VID and port.pid == USB_PID and (port.location or "").endswith(LINK_INTERFACE)


def usb_serial(port):
    """The node's USB serial number, its chip's own ID, or None: Windows makes one up, with "&" in it, for a node from
    before 11/21 that gives none, and that one names the USB socket, not the board."""
    serial = getattr(port, "serial_number", None)
    return serial if serial and "&" not in serial else None


def port_serial(device, ports=None):
    if ports is None:
        from serial.tools import list_ports
        ports = list_ports.comports()
    return next((usb_serial(port) for port in ports if port.device == device), None)


def link_serials(ports=None):
    """The USB serial numbers of the speaker nodes plugged in that give one."""
    if ports is None:
        from serial.tools import list_ports
        ports = list_ports.comports()
    return sorted({usb_serial(port) for port in ports if _is_link(port)} - {None})


def find_port(wanted="auto", ports=None, only=None):
    """The node's audio port, by its USB IDs and interface. A port named in Settings is used only if it is one too:
    the radar node's XIAO has the same IDs, and opening it must never happen by mistake. only: the USB serial numbers
    of the speaker nodes that may be opened, those certified (boards.py); None for any."""
    if ports is None:
        from serial.tools import list_ports
        ports = list_ports.comports()
    for port in ports:
        if _is_link(port) and wanted in ("auto", port.device) and (only is None or usb_serial(port) in only):
            return port.device
    return None


class NodeLink:
    """Owns the serial port in a thread of its own. on_mic(seq, flags, pcm bytes) and on_status(dict) are called from
    that thread; the caller hands them on to wherever they belong."""

    def __init__(self, port="auto", on_mic=None, on_status=None, opener=None, finder=find_port, on_far=None):
        self.port_setting = port
        self.on_mic = on_mic or (lambda *a: None)
        self.on_far = on_far or (lambda pcm: None)   # each piece of speech as it goes to the speaker
        self.on_status = on_status or (lambda status: None)
        self.opener = opener or self._open
        self.finder = finder
        self.uncertified = False   # a speaker node is plugged in that nobody has certified, so it is not opened
        self.serial = None
        self.port = None
        self.status = None
        self.status_at = 0.0
        self.seq = 0
        self.write_lock = threading.Lock()
        self.running = False
        self.thread = None
        self.speech = None        # the thread streaming speech, and its stop flag
        self.speech_stop = threading.Event()
        self.error = None
        self.wanted_volume = None
        self.lead_s = LEAD_S
        # When a microphone frame last came marked as heard while the node played, and last came unmarked: played, then
        # unmarked, the node has stopped, and what follows is an answer the assistant must take (review P3CW)
        self.playing_at = self.quiet_at = 0.0
        self.ends_unconfirmed = 0   # replies ended at PLAYED_WAIT_S, with no word that the node had played them out

    @staticmethod
    def _open(port):
        import serial
        s = serial.Serial(port, 115200, timeout=.05, write_timeout=1)
        s.dtr = True
        return s

    @property
    def connected(self):
        return self.serial is not None and time.monotonic() - self.status_at < 3

    def start(self):
        self.running = True
        self.thread = threading.Thread(target=self._run, name="voice-link", daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        self.speech_stop.set()
        if self.thread:
            self.thread.join(2)

    def _run(self):
        while self.running:
            port = self.finder(self.port_setting)
            if not port:
                self.error = ("The speaker node plugged in is not certified. Certify it in Devices, Boards, if it is yours"
                              if self.uncertified else "The speaker node is not plugged in" if self.port_setting == "auto" else
                              f"{self.port_setting} is not the speaker node's audio port")
                time.sleep(2)
                continue
            try:
                self.serial = self.opener(port)
                self.port, self.error = port, None
                if self.wanted_volume is not None:
                    self.send(VOLUME, bytes([self.wanted_volume]))
                parser = Parser()
                while self.running:
                    data = self.serial.read(8192)
                    for frame in parser.feed(data) if data else ():
                        if frame[0] == "mic":
                            self.mic_mark(frame[2])
                            self.on_mic(frame[1], frame[2], frame[3])
                        else:
                            self.status, self.status_at = frame[2], time.monotonic()
                            self.on_status(frame[2])
            except Exception as exc:   # unplugged, or the port taken: try again
                self.error = f"{port}: {exc}"
            finally:
                if self.serial is not None:
                    try:
                        self.serial.close()
                    except Exception:
                        pass
                self.serial = None
            time.sleep(1)

    def send(self, kind, payload=b""):
        with self.write_lock:
            if self.serial is None:
                return False
            frame = encode_command(self.seq, kind, payload)
            self.seq = (self.seq + 1) & 0xFFFF
            try:
                self.serial.write(frame)
            except Exception as exc:
                self.error = str(exc)
                return False
            return True

    def sound(self, name, repeat=0):
        self.cancel_speech()
        return self.send(SOUND, bytes([SOUNDS[name], repeat]))

    def stop_sound(self):
        self.cancel_speech()
        return self.send(STOP)

    def volume(self, level):
        """Sent now if the node is there, and again each time it is plugged back in."""
        self.wanted_volume = max(0, min(100, int(level)))
        return self.send(VOLUME, bytes([self.wanted_volume]))

    def cancel_speech(self):
        if self.speech and self.speech.is_alive():
            self.speech_stop.set()
            self.speech.join(1)

    def speak(self, pcm, done=None):
        """Streams 16 kHz mono int16 speech, paced to stay a little ahead of the node, replacing any still going."""
        parts = queue.Queue()
        parts.put(pcm)
        parts.put(None)
        self.speak_parts(parts, done)

    def speak_parts(self, parts, done=None):
        """Plays speech that arrives in parts on a queue, ended by None: each part as soon as it is there and the one
        before has been heard, so a reply made of a ready sentence and a new one starts at once. A part is bytes, or
        comes in pieces as (bytes, last) while it is being made, the pieces played as one stream."""
        self.cancel_speech()
        self.speech_stop = stop = threading.Event()
        sent = [0, 0.0]   # samples of the part going out, and when it started
        ended = [(None, 0.0)]   # the node's count of sounds played as the last part's end went down, and when

        def play(pcm, last=True):
            chunk = RATE * CHUNK_MS // 1000 * 2
            if not sent[0]:
                sent[1] = time.monotonic()
            elif sent[0] / RATE < time.monotonic() - sent[1]:
                sent[1] = time.monotonic() - sent[0] / RATE   # the next piece came late: its clock starts from now
            for k in range(0, len(pcm), chunk):
                if stop.is_set():
                    return False
                ahead = (sent[0] + k // 2) / RATE - (time.monotonic() - sent[1])
                if ahead > self.lead_s:
                    stop.wait(ahead - self.lead_s)
                if stop.is_set() or not self.send(PCM, pcm[k:k + chunk]):
                    return False
                self.on_far(pcm[k:k + chunk])
            sent[0] += len(pcm) // 2
            if not last:
                return True
            ended[0] = ((self.status or {}).get("played"), time.monotonic())
            self.send(END)
            stop.wait(max(0.0, sent[0] / RATE - (time.monotonic() - sent[1])) + .2)
            sent[0] = 0
            return not stop.is_set()

        def run():
            deadline = time.monotonic() + PART_WAIT_S
            while not stop.is_set():
                try:
                    item = parts.get(timeout=.1)
                except queue.Empty:
                    if time.monotonic() > deadline:
                        break
                    continue
                if item is None:
                    break
                pcm, last = item if isinstance(item, tuple) else (item, True)
                if (pcm or (last and sent[0])) and not play(pcm, last):
                    return
                deadline = time.monotonic() + PART_WAIT_S
            if sent[0] and not stop.is_set() and not play(b"", True):
                return
            if done and not stop.is_set():
                self.wait_played(stop, *ended[0])
            if done and not stop.is_set():
                done()

        self.speech = threading.Thread(target=run, name="voice-speech", daemon=True)
        self.speech.start()

    def mic_mark(self, flags):
        """A microphone frame came: marked as heard while the node played (MIC_PLAYING), or not."""
        if flags & MIC_PLAYING:
            self.playing_at = time.monotonic()
        else:
            self.quiet_at = time.monotonic()

    def wait_played(self, stop, played, at):
        """Until the node has played out what went down before its end went down (at, when its count of sounds played
        was played): its status says so (the count has gone on, as it does once a sound has drained from its speaker,
        and it is not speaking), or its microphone does (a frame marked as heard while it played came after the end
        went down, and an unmarked one after that). The microphone's word counts as well because an answer can only
        come unmarked: with the status late, "我没事" said once the node had stopped was taken for one from before the
        question ended, and dropped (review P3CW). At most PLAYED_WAIT_S, counted in ends_unconfirmed; at once when the
        node had said no count (no status yet). True when the node said so."""
        if played is None:
            return False
        deadline = time.monotonic() + PLAYED_WAIT_S
        while not stop.is_set() and time.monotonic() < deadline:
            status = self.status or {}
            if status.get("played") != played and status.get("state") != "speaking":
                return True
            if self.playing_at > at and self.quiet_at > self.playing_at:
                return True
            stop.wait(.02)
        if not stop.is_set():
            self.ends_unconfirmed += 1
        return False

    def snapshot(self):
        return {"port": self.port, "connected": self.connected, "error": self.error, "status": self.status,
                "uncertified": self.uncertified, "ends_unconfirmed": self.ends_unconfirmed}
