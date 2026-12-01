"""Change which Wi-Fi network the gateway joins, over its USB cable, with no reflashing.

The gateway only ever tries the first network it holds: its stored-network connect stops at the first
request that is accepted, not the first that works. Choosing a network therefore means moving it to the
front, and the shell can only do that by deleting and adding again. The gateway's listing shows passwords,
so they are read here for that one step and are never returned, logged or written anywhere.

The same cable asks what the gateway can hear, which works whether or not it is on a network."""
from dataclasses import dataclass, replace
import inspect
import re
import subprocess
import threading
import time

SEGGER_VID = 0x1366
BAUD = 115200
PROMPT = "uart:~$"
QUIET_S = .25
ANSWER_S = 2
PROBE_S = .5               # the DK's other port stays silent, and this happens on every visit to Devices
BUSY_PROBE_S = 2           # joining a network can hold the shell for a moment
CHUNK, CHUNK_GAP_S = 24, .02   # the shell's receive ring is 64 bytes
MIN_PASSWORD, MAX_PASSWORD = 8, 64
MAX_SSID = 32
MAX_NETWORKS = 16         # CONFIG_WIFI_CREDENTIALS_MAX_ENTRIES from 0.3.0; images before it hold 2 and say so themselves
WRITE_TRIES = 2
SCAN_S, SCAN_DONE = 15, "Scan request done"
NEARBY_S, NEARBY_DONE = 8, "Nearby done"
REPORT_S, REPORT_DONE = 30, ("stack_result=", "no upload attempted")
REPORT_BYTES = re.compile(r"Diagnostics upload bytes=(-?\d+)")
CRASH_BACK_S, CRASH_TRY_S = 150, 10   # a crash: the gateway restarts, joins its Wi-Fi again and can then send
SECURITY = {"OPEN": 0, "WPA2-PSK": 1, "WPA2-PSK-SHA256": 2, "WPA3-SAE-HNP": 3, "WPA3-SAE-H2E": 4, "WPA3-SAE-AUTO": 5, "WPA-PSK": 9}
HIDDEN = {"WPA3-SAE-H2E", "WPA3-SAE-AUTO"}   # the shell lists these without their passwords
PROTECTION = {"MFP_DISABLED": 0, "MFP_REQUIRED": 2}
ENTRY = re.compile(r'network ssid: "(?P<ssid>.*)", ssid_len: (?P<ssid_len>\d+), type: (?P<kind>[^,\r\n]+)'
                   r'(?:, password: "(?P<password>.*)", password_len: (?P<password_len>\d+))?(?P<rest>.*)')
SCAN_ROW = re.compile(r"\d+\s+\| (?P<ssid>.*?)\s+\d+\s+\| \d+\s+\((?P<band>[\d.]+)GHz\s*\) \| (?P<rssi>-?\d+)\s*\| "
                      r"(?P<kind>.+?)\s*\| [0-9A-Fa-f:]{17} \| (?P<protection>\w+)")
HEARD_ROW = re.compile(r"HEARD (?P<address>[0-9A-F:]{17}) (?P<signal>-?\d+) ?(?P<name>.*)")
LINK_ROW = re.compile(r"LINK (?P<role>\w+) (?P<address>[0-9A-F:]{17})")
OWN_NETWORK = re.compile(r"^\s*SSID\s*:\s*(.+?)\s*$", re.MULTILINE)
ON_NETWORK = re.compile(r"(?<!B)SSID: (.*?)\s*$", re.MULTILINE)
FOLDS = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\s")  # the shell folds a long help line at 80 columns


class WifiError(Exception):
    """Says what went wrong in words someone can act on. Never holds a password."""


class NoAnswer(WifiError):
    """The port opened and nothing answered with the shell's prompt: no S²I shell running there now (a new board,
    or one not running), unlike a port another program holds."""


@dataclass(eq=True)
class Network:
    ssid: str
    kind: str = "WPA2-PSK"
    password: str = ""
    band: int = 0
    channel: int = 0
    protection: str = "MFP_OPTIONAL"

    def __repr__(self):
        return f"Network({self.ssid!r})"  # A traceback must not carry the password.


def quoted(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def add_command(network):
    if network.kind not in SECURITY:
        raise WifiError(f"{network.ssid} uses {network.kind}, which this cannot move")
    if network.kind != "OPEN" and not network.password:
        raise WifiError(f"The gateway will not show the password for {network.ssid}, so it cannot be moved. Forget it, then add it again")
    parts = ["wifi cred add -s", quoted(network.ssid), "-k", str(SECURITY[network.kind])]
    if network.password:
        parts += ["-p", quoted(network.password)]
    if network.band:
        parts += ["-b", str(network.band)]
    if network.channel:
        parts += ["-c", str(network.channel)]
    if network.protection in PROTECTION and network.kind != "WPA-PSK":
        parts += ["-w", str(PROTECTION[network.protection])]
    return " ".join(parts)


def parse(text):
    """Every network in a listing. A line that does not add up is an error, not a network to lose."""
    networks = []
    for line in text.splitlines():
        if "network ssid:" not in line:
            continue
        found = ENTRY.search(line)
        if not found or len(found["ssid"]) != int(found["ssid_len"]) or len(found["password"] or "") != int(found["password_len"] or 0):
            raise WifiError("The gateway's list came back garbled. Try again")
        rest = found["rest"]
        band = re.search(r"band: (2\.4|5)GHz", rest)
        channel = re.search(r"channel: (\d+)", rest)
        protection = re.search(r"MFP_\w+", rest)
        networks.append(Network(found["ssid"], found["kind"], found["password"] or "", {"2.4": 2, "5": 5}[band[1]] if band else 0,
                                int(channel[1]) if channel else 0, protection[0] if protection else ""))
    return networks


def parse_scan(text):
    """Each named network once, strongest first. A hidden network has no name to join it by."""
    rows = [row for row in map(SCAN_ROW.search, text.splitlines()) if row and row["ssid"]]
    heard = {}
    for row in sorted(rows, key=lambda row: int(row["rssi"]), reverse=True):
        network = heard.setdefault(row["ssid"], {"ssid": row["ssid"], "kind": row["kind"], "protection": row["protection"],
                                                 "signal": int(row["rssi"]), "bands": []})
        if row["band"] not in network["bands"]:
            network["bands"].append(row["band"])
    return list(heard.values())


def computer_network(run=subprocess.run):
    """The Wi-Fi this computer is on, so someone moving the gateway can be told whether to follow it. None if it cannot say."""
    try:
        answer = run(["netsh", "wlan", "show", "interfaces"], capture_output=True, timeout=3, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = OWN_NETWORK.search(answer.decode("utf-8", "replace"))
    return found[1] if found else None


def parse_nearby(text):
    """What is connected to the gateway, and what it heard: named devices first, then the closest."""
    lines = text.splitlines()
    heard = [{"address": row["address"], "signal": int(row["signal"]), "name": row["name"].strip()}
             for row in map(HEARD_ROW.search, lines) if row]
    return {"links": [{"role": row["role"], "address": row["address"]} for row in map(LINK_ROW.search, lines) if row],
            "heard": sorted(heard, key=lambda device: (not device["name"], -device["signal"]))}


def joined(text):
    """The network `wifi status` says the gateway is on, or None while it is still looking."""
    found = ON_NETWORK.search(text) if "State: COMPLETED" in text else None
    return found[1] if found else None


def check_new(ssid, password):
    for text in (ssid, password):
        if not (text.isascii() and text.isprintable()):
            raise WifiError("Use plain letters, numbers and symbols. The gateway's shell drops anything else")
    if not 1 <= len(ssid) <= MAX_SSID:
        raise WifiError(f"A network name is 1 to {MAX_SSID} characters")
    if password and not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise WifiError(f"A Wi-Fi password is {MIN_PASSWORD} to {MAX_PASSWORD} characters")


class Shell:
    """The gateway's serial shell."""

    def __init__(self, link):
        self.link = link

    def run(self, command, answer_s=ANSWER_S, until=None):
        """Waits for `until` when the prompt comes back long before the answer does."""
        self.link.reset_input_buffer()
        line = (command + "\r\n").encode("ascii")
        for start in range(0, len(line), CHUNK):
            self.link.write(line[start:start + CHUNK])
            time.sleep(CHUNK_GAP_S)
        data, last, end = b"", time.monotonic(), time.monotonic() + answer_s
        while time.monotonic() < end:
            piece = self.link.read(4096)
            if piece:
                data, last = data + piece, time.monotonic()
                if until and any(mark.encode() in data for mark in ((until,) if isinstance(until, str) else until)):
                    break
            elif not until and PROMPT.encode() in data and time.monotonic() - last >= QUIET_S:
                break
        return data.decode("utf-8", "replace")

    def close(self):
        self.link.close()


DEVICE = re.compile(r"Device=(\S+)")


def identify(shell):
    """Which gateway is on the other end of the shell: its device serial, as its IDENTITY gives it to the Hub over Wi-Fi
    (boards.py), and its J-Link's USB serial number. Either may be None: software before 0.3.16 says the first but
    has no IDENTITY, and practice has no USB."""
    found = DEVICE.search(shell.run("s2i diagnostics", until="Device="))
    port = getattr(getattr(shell, "link", None), "port", None)
    jlink = None
    if port:
        try:
            from serial.tools import list_ports
            jlink = next((p.serial_number for p in list_ports.comports() if p.device == port), None)
        except ImportError:
            pass
    return {"serial": found[1] if found else None, "jlink": jlink}


def usb_jlinks():
    """The serial numbers of the J-Links plugged in by USB, one for each board, for the page to choose among."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    return sorted({p.serial_number for p in list_ports.comports() if p.vid == SEGGER_VID and p.serial_number})


def jlink_ports(serial=None):
    """The J-Link serial ports, or only those of the J-Link with this serial number (leading zeros aside)."""
    from serial.tools import list_ports
    return sorted(p.device for p in list_ports.comports() if p.vid == SEGGER_VID
                  and (serial is None or (p.serial_number or "").lstrip("0") == str(serial).lstrip("0")))


def usb_shell(port=None, expect=None, jlink=None):
    """Find the J-Link serial port that answers with the shell's prompt. The DK has two. With more than one gateway on
    USB, the one used is the gateway expected (its device serial, as its IDENTITY gave it), found by asking each
    J-Link's own ports which gateway it is: a customer may have many gateways and cannot unplug all but one (the user,
    11/26). With none expected, none is guessed at. With one expected and one board there, that board must say it is
    the one too. jlink: only that J-Link's ports, the board a panel showed (review of P3BW)."""
    try:
        import serial
        from serial.tools import list_ports
    except ImportError as missing:
        raise WifiError("A part of FallSentry Hub is missing. Run install.ps1 again") from missing

    found = [p for p in list_ports.comports() if p.vid == SEGGER_VID]
    jlinks = sorted({getattr(p, "serial_number", None) or "" for p in found})
    if jlink and not port:
        mine = sorted(p.device for p in found if (getattr(p, "serial_number", None) or "").lstrip("0") == str(jlink).lstrip("0"))
        if not mine:
            raise WifiError(f"The board seen before (J-Link {jlink}) is not plugged in by USB now, so nothing was changed. "
                            "Plug it in, or look at the gateway again")
        found = [p for p in found if p.device in mine]
        jlinks = [jlink]
    if not port and len(jlinks) > 1:
        # Two gateways on USB (11/21: Gateway 2 plugged in beside Gateway 1): the first to answer would be set up, maybe
        # the one in use, while the page said nothing of which
        if not expect:
            raise WifiError("Two gateways are plugged in by USB, and the Hub does not know which is the one chosen here. "
                            "Unplug the one you are not setting up, then try again")
        problem = None
        for jlink in jlinks:
            try:
                shell = _answering(sorted(p.device for p in found if (getattr(p, "serial_number", None) or "") == jlink), serial)
            except WifiError as error:
                problem = problem or error   # it may be the one: said below if no other is
                continue
            if identify(shell).get("serial") == expect:
                return shell
            shell.close()
        if problem is not None:
            raise WifiError(f"None of the other gateways plugged in by USB is the one chosen here, and one could not be "
                            f"asked: {problem}")
        raise WifiError(f"None of the gateways plugged in by USB is the one chosen here ({expect}), so nothing was "
                        "changed. Plug it in, or choose it on the page")
    ports = [port] if port else sorted(p.device for p in found)
    if not ports:
        return None
    shell = _answering(ports, serial)
    if expect:
        # one board alone is asked too: with the gateway chosen unplugged and another plugged in, a crash test or a
        # report went to that other one (review of P3BV)
        answered = identify(shell).get("serial")
        if answered != expect:
            shell.close()
            raise WifiError(f"The gateway plugged in by USB ({answered or 'it does not say which'}) is not the one "
                            f"chosen here ({expect}), so nothing was done. Plug in the right one, or choose it on the page")
    return shell


def _answering(ports, serial):
    """The shell on the first of these ports to answer with its prompt, or why none did."""
    busy = False
    for wait_s in (PROBE_S, BUSY_PROBE_S):
        for name in ports:
            try:
                link = serial.Serial(name, BAUD, timeout=.05)
            except serial.SerialException:
                busy = True
                continue
            shell = Shell(link)
            if PROMPT in shell.run("", wait_s):
                return shell
            shell.close()
    if busy:
        raise WifiError("Another program has the gateway's USB port open. Close it and try again")
    raise NoAnswer("The gateway is plugged in but did not answer. Try again in a moment")


HEARD = (("Phone hotspot", 11, "2.4GHz", -44, "WPA3-SAE-AUTO", "Required"), ("Home Wi-Fi", 44, "5GHz", -52, "WPA2-PSK"),
         ("Home Wi-Fi", 6, "2.4GHz", -58, "WPA2-PSK"), ("Cafe Guest", 1, "2.4GHz", -71, "OPEN"), ("Office", 36, "5GHz", -77, "WPA2 Enterprise"))
NEARBY = ("LINK radar AA:BB:CC:00:00:01", "HEARD AA:BB:CC:00:00:02 -48 S2I-Light", "HEARD AA:BB:CC:00:00:03 -66 Pat's headphones",
          "HEARD AA:BB:CC:00:00:04 -74 ", "HEARD AA:BB:CC:00:00:05 -83 ")


class PracticeShell:
    """Answers like the gateway, so practice mode and the tests use the same code as the real thing."""

    def __init__(self, networks=()):
        self.networks = list(networks)
        self.commands = []

    def run(self, command, answer_s=None, until=None):
        self.commands.append(command)
        if command == "wifi cred list":
            return "".join(self._line(network) for network in self.networks) + PROMPT
        if command == "wifi status":
            return f"State: COMPLETED\r\nSSID: {self.networks[0].ssid}\r\n{PROMPT}"
        if command == "wifi scan":
            return "Scan requested\r\n" + "".join(self.scan_row(number, *row) for number, row in enumerate(HEARD, 1)) + SCAN_DONE + "\r\n"
        if command == "mflt test assert":
            return "*** Booting nRF Connect SDK ***\r\n"
        if command == "s2i upload":
            return "Diagnostics upload queued\r\nDiagnostics upload bytes=1024 stack_unused=4096 stack_result=0\r\n" + PROMPT
        if command == "s2i_ble":
            return "s2i_ble - status|test|live|live_radar|targets_off|targets_on|reconnect|stop|near\r\n\x1b[10Cby\r\n" + PROMPT
        if command == "s2i_ble nearby":
            return "\r\n".join(NEARBY) + "\r\n" + NEARBY_DONE + "\r\n"
        if command.startswith("wifi cred add"):
            self._add(command)
        elif command.startswith("wifi cred delete"):
            ssid = command.split(" ", 3)[3].strip('"').replace('\\"', '"').replace("\\\\", "\\")
            self.networks = [n for n in self.networks if n.ssid != ssid]
        return PROMPT

    def _add(self, command):
        fields = dict(re.findall(r'-(\w) ("(?:[^"\\]|\\.)*"|\S+)', command))
        text = lambda key: fields.get(key, '""')[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        if len(self.networks) < MAX_NETWORKS:
            kind = next(name for name, number in SECURITY.items() if number == int(fields["k"]))
            protection = {v: k for k, v in PROTECTION.items()}.get(int(fields.get("w", 1)), "MFP_OPTIONAL")
            self.networks.append(Network(text("s"), kind, text("p"), int(fields.get("b", 0)), int(fields.get("c", 0)), protection))

    @staticmethod
    def scan_row(number, ssid, channel, band, rssi, security, protection="Disable"):
        return (f"{number:<4} | {ssid:<32} {len(ssid):<5} | {channel:<4} ({band:<6}) | {rssi:<4} | {security:<20} | "
                f"00:11:22:33:44:{number:02X} | {protection:<8}\r\n")

    @staticmethod
    def _line(n):
        secret = f', password: "{n.password}", password_len: {len(n.password)}' if n.kind != "OPEN" and n.kind not in HIDDEN else ""
        band = {2: ", band: 2.4GHz", 5: ", band: 5GHz"}.get(n.band, "")
        channel = f", channel: {n.channel}" if n.channel else ""
        return f'  network ssid: "{n.ssid}", ssid_len: {len(n.ssid)}, type: {n.kind}{secret}{band}{channel}, {n.protection}\r\n'

    def close(self):
        pass


class GatewayWifi:
    """One conversation with the gateway at a time. `open_shell` gives None when it is not plugged in."""

    def __init__(self, open_shell=usb_shell):
        self.open_shell = open_shell
        # whether it can be told which gateway is wanted (usb_shell can; practice's has only the one)
        self.takes_expect = "expect" in inspect.signature(open_shell).parameters
        self.takes_jlink = "jlink" in inspect.signature(open_shell).parameters
        self.lock = threading.Lock()
        # what each board heard, by who it is: one cache for every room's board gave a network the kind another board
        # had heard it as, and it was stored so (review of P3BY)
        self.heard = {}
        self.who = None   # who the board of this conversation is, asked once when needed, while the lock is held

    def _with_shell(self, work, expect=None, jlink=None, seen=None):
        """expect: the device serial of the gateway chosen, when known: with several on USB, its board is the one used
        (usb_shell). seen: a dict of the caller's own, filled with who the board is (identify) through this same shell,
        so that what a result is shown with is the board it came from: kept on this object, shared by every room, it
        was read after another call had put another board there (review of P3BX). It is filled before work runs, and
        may refuse the board as it is told who it is (raising WifiError): then nothing is asked of it (api.Seen); and
        it is told how work went (seen.finish) while the shell and the lock are still held, by this thread: a request
        cancelled meanwhile let go of what it held while the shell went on writing (review of P3CG)."""
        with self.lock:
            if jlink and self.takes_jlink:
                shell = self.open_shell(expect=expect, jlink=jlink)
            else:
                shell = self.open_shell(expect=expect) if expect and self.takes_expect else self.open_shell()
            if shell is None:
                return None
            done = False
            try:
                self.who = None
                if seen is not None:
                    seen.clear()
                    seen.update(self._whose(shell))
                result = work(shell)
                done = True
                return result
            finally:
                finish = getattr(seen, "finish", None)
                if finish is not None:
                    finish(done)
                shell.close()

    def _check(self, shell, expect):
        """Before anything is written: the board on the USB cable is the gateway chosen on the page, when the Hub knows
        that one by its IDENTITY. It changed whichever was plugged in (review of 11/23, B-064)."""
        if expect is None:
            return
        found = identify(shell).get("serial")
        if found is None:
            raise WifiError("The board plugged in by USB does not say which gateway it is, so nothing was changed. "
                            "Plug in the gateway chosen here")
        if found != expect:
            raise WifiError(f"The gateway plugged in by USB ({found}) is not the one chosen here ({expect}), so nothing "
                            "was changed. Plug in the right one, or choose it on the page")

    def _read(self, shell):
        answer = shell.run("wifi cred list")
        if PROMPT not in answer:  # silence is not an empty list
            raise WifiError("The gateway did not answer. Try again")
        return parse(answer)

    def _write(self, shell, networks):
        """Put these on the gateway in this order. It never starts unless every one can be put back,
        and it deletes only networks in this list, because a password it does not hold is lost for good."""
        for network in networks:
            add_command(network)
        names = {network.ssid for network in networks}
        for _ in range(WRITE_TRIES):
            for network in self._read(shell):
                if network.ssid in names:
                    shell.run(f"wifi cred delete {quoted(network.ssid)}")
            for network in networks:
                shell.run(add_command(network))
            if self._read(shell) == [replace(n, password="") if n.kind in HIDDEN else n for n in networks]:
                return
        raise WifiError("The gateway did not keep its networks. Add them again here")

    @staticmethod
    def _shown(networks, on=None):
        return [{"ssid": n.ssid, "open": n.kind == "OPEN", "first": index == 0, "connected": n.ssid == on} for index, n in enumerate(networks)]

    @staticmethod
    def _heard(network):
        ssid = network["ssid"]
        blocked = None
        if network["kind"] not in SECURITY:
            blocked = "Needs a sign-in the gateway cannot do"
        elif not (ssid.isascii() and ssid.isprintable()):
            blocked = "Its name has characters the gateway cannot take"
        return {"ssid": ssid, "signal": network["signal"], "bands": network["bands"], "open": network["kind"] == "OPEN", "blocked": blocked}

    def _whose(self, shell):
        """Who the board on this shell is (identify), asked once in a conversation, and only by what needs it: what it
        heard is kept by it, and a page is told it; a crash test or a report need not ask."""
        if self.who is None:
            self.who = identify(shell)
        return self.who

    def _board(self, shell):
        who = self._whose(shell)
        return who.get("serial") or who.get("jlink") or ""

    def _new(self, ssid, password, board=""):
        """Stored the way it was heard, because a WPA3 network turns a WPA2 request away."""
        heard = self.heard.get(board, {}).get(ssid)
        if heard is None:
            return Network(ssid, "WPA2-PSK" if password else "OPEN", password)
        if heard["kind"] not in SECURITY:
            raise WifiError(f"{ssid} needs a sign-in the gateway cannot do")
        if heard["kind"] == "OPEN":
            return Network(ssid, "OPEN")
        if not password:
            raise WifiError(f"{ssid} needs its password")
        return Network(ssid, heard["kind"], password, protection="MFP_REQUIRED" if heard["protection"] == "Required" else "MFP_OPTIONAL")

    def _listen(self, shell):
        answer = shell.run("wifi scan", SCAN_S, SCAN_DONE)
        if SCAN_DONE not in answer:
            raise WifiError("The gateway could not listen just now. It may be joining a network. Try again in a moment")
        self.heard[self._board(shell)] = {network["ssid"]: network for network in parse_scan(answer)}

    def scan(self, expect=None, seen=None, jlink=None):
        """The Wi-Fi networks the gateway can hear. None when it is not plugged in. jlink: only that board (the
        page's choice, with several plugged in and the room having none of its own yet)."""
        def work(shell):
            self._listen(shell)
            return [self._heard(network) for network in self.heard.get(self._board(shell), {}).values()]

        return self._with_shell(work, expect, jlink, seen)

    def bluetooth(self, expect=None, jlink=None, seen=None):
        """What is connected to the gateway and what it can hear. None when it is not plugged in."""
        def work(shell):
            if "nearby" not in FOLDS.sub("", shell.run("s2i_ble")):
                return {"supported": False, "links": [], "heard": []}
            answer = shell.run("s2i_ble nearby", NEARBY_S, NEARBY_DONE)
            if NEARBY_DONE not in answer:
                raise WifiError("The gateway did not finish listening. Try again")
            return {"supported": True, **parse_nearby(answer)}

        return self._with_shell(work, expect, jlink, seen)

    def report(self, expect=None):
        """Have the gateway send its health report to the cloud. How many bytes went, or None when it is not plugged in."""
        def work(shell):
            answer = shell.run("s2i upload", REPORT_S, REPORT_DONE)
            sent = REPORT_BYTES.search(answer)
            if sent is None:
                words = " ".join(line.strip() for line in answer.splitlines() if "no upload attempted" in line)
                raise WifiError(words or "The gateway did not say whether the report went. Try again")
            return int(sent[1])

        return self._with_shell(work, expect)

    def crash(self, expect=None):
        """Crash the gateway on purpose with Memfault's own test (an assert), so it keeps a coredump and a reboot reason,
        then send the report that carries them, once it has restarted and joined its Wi-Fi. How many bytes went, or
        None when it is not plugged in. The J-Link's serial port stays open while the board restarts."""
        def work(shell):
            shell.run("mflt test assert", 3, "Booting")
            end = time.monotonic() + CRASH_BACK_S
            while time.monotonic() < end:
                time.sleep(CRASH_TRY_S)
                sent = REPORT_BYTES.search(shell.run("s2i upload", REPORT_S, REPORT_DONE))
                if sent and int(sent[1]) >= 0:
                    return int(sent[1])
            raise WifiError("The gateway restarted but did not send its report yet. Press Send report in a minute")

        return self._with_shell(work, expect)

    def list(self, expect=None, seen=None, jlink=None):
        """None when the gateway is not plugged in. Asks which gateway it is too, so the page can say which board this
        acts on (sixth review, 11/21: it acted on the one plugged in, whichever was chosen)."""
        def work(shell):
            return self._shown(self._read(shell), joined(shell.run("wifi status")))

        return self._with_shell(work, expect, jlink, seen)

    def add(self, ssid, password, expect=None, jlink=None, seen=None):
        """Add a network and make it the one the gateway joins. Saying it again replaces the password. expect: the
        device serial of the gateway chosen, when known (_check)."""
        check_new(ssid, password)

        def work(shell):
            self._check(shell, expect)
            networks = self._read(shell)
            others = [n for n in networks if n.ssid != ssid]
            if len(others) >= MAX_NETWORKS:
                raise WifiError(f"The gateway holds {MAX_NETWORKS} networks. Forget one first")
            if ssid not in self.heard.get(self._board(shell), {}):
                try:
                    self._listen(shell)
                except WifiError:
                    pass  # Typed by hand, it can still go in as the common kind.
            self._write(shell, [self._new(ssid, password, self._board(shell)), *others])
            shell.run("wifi disconnect")
            return self._shown(self._read(shell))

        return self._with_shell(work, expect, jlink, seen)

    def use(self, ssid, expect=None, jlink=None, seen=None):
        def work(shell):
            self._check(shell, expect)
            networks = self._read(shell)
            chosen = next((n for n in networks if n.ssid == ssid), None)
            if chosen is None:
                raise WifiError(f"The gateway does not hold {ssid} any more")
            if networks[0] is not chosen:
                self._write(shell, [chosen, *(n for n in networks if n is not chosen)])
            shell.run("wifi disconnect")
            return self._shown(self._read(shell))

        return self._with_shell(work, expect, jlink, seen)

    def forget(self, ssid, expect=None, jlink=None, seen=None):
        def work(shell):
            self._check(shell, expect)
            networks = self._read(shell)
            if ssid not in [n.ssid for n in networks]:
                raise WifiError(f"The gateway does not hold {ssid}")
            if len(networks) == 1:
                raise WifiError("That is the only network it holds. Add another first")
            shell.run(f"wifi cred delete {quoted(ssid)}")
            return self._shown(self._read(shell))

        return self._with_shell(work, expect, jlink, seen)
