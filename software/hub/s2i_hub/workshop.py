"""Making the gateway's software and proving it safe, from the Hub.

The teaching team asks to see a signed update and what happens to an update that should not run. Each of those is one
button here, done on the real gateway: a damaged image, one signed with a key made up on the spot, and one that hangs.

The signing key stays on this computer and never reaches Git. A computer without one makes its own, so a teammate can
build and flash their own board without being handed the team's key. A board only runs images signed with the key its
bootloader was built with, so such a board has to be installed in full over USB first.

The SDK's own tools do the work. They can run for minutes, so each runs on a thread with its output read a line at a time."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import string
import subprocess
import sys
import tempfile
import threading
import time

from .clock import wall_ms
from . import gateway_wifi, ota
from .files import write_whole

SDK_VERSION = "v3.4.0"
ROOTS = (Path("C:/ncs"), Path.home() / "ncs", Path("/opt/nordic/ncs"))
BOARD = "nrf7002dk/nrf5340/cpuapp"
KEY_FILE = "gateway-signing-p256.pem"
ENCRYPTION_KEY_FILE = "gateway-encryption-p256.pem"   # MCUboot's own key from 0.3.0; images are encrypted to it
KEY_HASH_FILE = "gateway-signing-key-hash.txt"
MEMFAULT_FILE = "memfault.conf"
SLOT_BYTES = 0xE0000
# nRF7002 DK's SPI NOR starts at 0x10000000 in nrfutil. The last page of slot 1
# holds MCUboot's pending-swap magic. The next page is scratch (app.overlay).
SECONDARY_TRAILER_PAGES = "0x100df000-0x100e0000"
# The last page of slot 0 in the board's own flash (0x10000 to 0xf0000, app.overlay; storage, with the Wi-Fi
# networks, starts right after it) holds MCUboot's magic and flags for the software that runs. Software on trial and
# not yet confirmed leaves "go back" there: written over USB, the new software was swapped out at the next start and
# the old one came back (11/26, Gateway 1: 0.3.22 over USB onto an unconfirmed trial, and it started 0.3.21)
PRIMARY_TRAILER_PAGES = "0xef000-0xf0000"
PROGRAM = "chip_erase_mode=ERASE_RANGES_TOUCHED_BY_FIRMWARE,verify=VERIFY_READ"
LOG_LINES = 5
SECRET = re.compile(r"PROJECT_KEY")
STEP = re.compile(r"\[(\d+)/(\d+)\]")
ATTEMPTS = 3
RETURN_S = 180           # after flashing over USB, Wi-Fi and the Hub's search take about 90 s at home, longer on a busy network
POLL_S = 1
TOOL_S = 900             # no tool here takes this long; one that does has hung
FAULTY_RAN_S = 150       # measured 450 s on 11/2: the swap, the watchdog and the swap back. Quicker means it never ran
RESULTS_FILE = "software.json"
MANIFEST_FILE = ota.MANIFEST_FILE   # a build's version and each file's SHA-256, written beside them when it is built
NO_SDK = "This needs the nRF Connect SDK v3.4.0 on this computer"
NOT_LIVE = "This needs the real gateway, connected"
NO_USB = "Plug the gateway into this computer by USB first"
CHOOSE_NEW_BOARD = ("Choose which one is the new board, by its J-Link number, then press Install again. Nothing "
                    "was written")
NOT_WAITING = "The gateway is not waiting for recovery. Hold Button 1, press RESET, let go, and try again"
NO_XIAO = "Plug the radar's XIAO into this computer by USB first"
XIAO_USB = (0x2FE3, 0x0004)
XIAO_FOLDER = "releases-xiao"
RADAR_BUILD = "radar"   # only files named for the radar are offered: a light or speaker build would end fall sensing
UF2_INFO = "INFO_UF2.TXT"
TOUCH_BAUD = 1200
TOUCH_S = .3
UF2_WAIT_S = 20
RADAR_LOG = re.compile(rb"rx_bytes=\d+ frames=\d+ parse_err=\d+")   # the radar node's own log line (radar_node/src/main.c)
RADAR_LISTEN_S = 6                                                  # it logs that line every 5 s
JOBS = ("slots", "report", "crash", "damaged", "signature", "faulty", "recover", "build", "install", "radar")
# Jobs whose result is no one gateway's. Every other one's is kept for the gateway it ran on, and each gateway's page shows
# its own: one result for all made Gateway 1's page say "Updated to 0.3.29" after Gateway 2 was (11/28, B-178).
GATEWAY_FREE = ("build",)


class Tools:
    """The SDK and the toolchain that goes with it."""

    def __init__(self, sdk, toolchain):
        self.sdk, self.toolchain = sdk, toolchain
        exe = ".exe" if os.name == "nt" else ""
        self.python = toolchain / "opt" / "bin" / f"python{exe}"
        self.nrfutil = toolchain / "nrfutil" / "bin" / f"nrfutil{exe}"
        self.imgtool = sdk / "bootloader" / "mcuboot" / "scripts" / "imgtool.py"

    def environment(self):
        env = os.environ.copy()
        for item in json.loads((self.toolchain / "environment.json").read_text())["env_vars"]:
            if item["type"] == "relative_paths":
                value = os.pathsep.join(str(self.toolchain / path) for path in item["values"])
                if item.get("existing_value_treatment") == "prepend_to":
                    value += os.pathsep + env.get(item["key"], "")
            else:
                value = item["value"]
            env[item["key"]] = value
        env["ZEPHYR_BASE"] = str(self.sdk / "zephyr")
        env["PYTHONUTF8"] = "1"
        return env


def toolchain_for(root):
    """The toolchain the SDK's manager says goes with this version, or failing that the only one there."""
    try:
        listed = json.loads((root / "toolchains" / "toolchains.json").read_text())
        for entry in (item for group in listed for item in group.get("toolchains", [])):
            if SDK_VERSION in entry.get("ncs_versions", []):
                return root / "toolchains" / entry["identifier"]["bundle_id"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    found = sorted(root.glob("toolchains/*/environment.json"))
    return found[0].parent if len(found) == 1 else None


def find_tools(roots=ROOTS):
    """The SDK on this computer, or None."""
    for root in roots:
        toolchain = toolchain_for(root) if (root / SDK_VERSION / "zephyr").is_dir() else None
        if toolchain and (toolchain / "environment.json").is_file():
            return Tools(root / SDK_VERSION, toolchain)
    return None


RUNNING = set()
HIDDEN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def stop_tool(process):
    """A build is a tree of programs, and killing only the top one leaves the rest writing to the build folder."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, creationflags=HIDDEN)
    else:
        process.kill()


def stop_tools():
    for process in list(RUNNING):
        stop_tool(process)


def run_tool(command, env, cwd, line):
    """Run a tool, handing over its output a line at a time. Returns its exit code."""
    process = subprocess.Popen([str(part) for part in command], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", creationflags=HIDDEN)
    RUNNING.add(process)
    limit = threading.Timer(TOOL_S, stop_tool, [process])
    limit.start()
    try:
        for text in process.stdout:
            line(text.rstrip())
        return process.wait()
    finally:
        limit.cancel()
        RUNNING.discard(process)
        process.stdout.close()   # read to its end, or the tool stopped: a pipe left to the collector (B-112)


def source_version(source):
    text = (source / "firmware" / "gateway" / "VERSION").read_text()
    return tuple(int(re.search(rf"{name}\s*=\s*(\d+)", text)[1]) for name in ("VERSION_MAJOR", "VERSION_MINOR", "PATCHLEVEL"))


def next_version(source, images):
    """One past both the source and anything already built, so a new build can always be installed over them."""
    known = [source_version(source)] + [ota.version_key(image["version"]) for image in images if image["version"]]
    major, minor, patch = max(known)
    return f"{major}.{minor}.{patch + 1}"


def stage_source(source, stage, version):
    """Copy the sources and set the version there, so the repository stays as it is. A file that has not changed is
    left alone, which keeps the next build quick. Zephyr cannot build from a path with spaces, and this one has none."""
    gateway = source / "firmware" / "gateway"
    files = {path.relative_to(gateway): path.read_bytes() for path in gateway.rglob("*")
             if path.is_file() and not any(part.startswith("build") for part in path.relative_to(gateway).parts)}
    for path in (source / "firmware" / "common").glob("*.h"):
        files[Path("shared-interface", path.name)] = path.read_bytes()
    major, minor, patch = version.split(".")
    numbers = {b"VERSION_MAJOR": major, b"VERSION_MINOR": minor, b"PATCHLEVEL": patch}
    for name, number in numbers.items():
        files[Path("VERSION")] = re.sub(name + rb"\s*=\s*\d+", name + b" = " + number.encode(), files[Path("VERSION")])
    files[Path("g2.conf")] = re.sub(rb'FW_VERSION="[\d.]+"', b'FW_VERSION="' + version.encode() + b'"', files[Path("g2.conf")])
    for relative, data in files.items():
        target = stage / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or target.read_bytes() != data:
            target.write_bytes(data)
    for path in [path for path in stage.rglob("*") if path.is_file() and path.relative_to(stage) not in files]:
        path.unlink()  # a file deleted from the repository must stop having an effect


def build_command(tools, stage, build, signing, extra=None):
    configs = [stage / "g2.conf", stage / "ble.conf", *([extra] if extra else [])]
    return [tools.python, "-m", "west", "build", "--sysbuild", "-b", BOARD, "-d", build, stage, "--",
            "-DSB_EXTRA_CONF_FILE=" + ";".join(path.as_posix() for path in (signing, stage / "sysbuild-g2.conf")),
            "-DEXTRA_CONF_FILE=" + ";".join(path.as_posix() for path in configs),
            "-Ds2i-gateway_S2I_COMMON_DIR=" + (stage / "shared-interface").as_posix()]


def xiao_ports():
    """The radar's XIAO serial ports. Not the speaker node's: a XIAO too, it says it is the "S2I Audio Node" (its ports
    "S2I Audio Log" and "S2I Audio Link"), and "Radar node software" sent it the restart into its bootloader and could
    write the radar's file onto it (review of 11/23, B-071)."""
    from serial.tools import list_ports
    audio = lambda port: "audio" in " ".join(str(getattr(port, k, "") or "") for k in ("product", "description", "interface")).lower()
    return [port.device for port in list_ports.comports() if (port.vid, port.pid) == XIAO_USB and not audio(port)]


def xiao_app_ports():
    """Every XIAO's serial ports while its own program runs, the speaker node's included. In its bootloader a XIAO has
    other USB IDs and a drive instead, so a board on this list is not the one whose drive appeared."""
    from serial.tools import list_ports
    return [port.device for port in list_ports.comports() if (port.vid, port.pid) == XIAO_USB]


def port_serial(port):
    """The USB serial number of the board behind this port, or None."""
    from serial.tools import list_ports
    return next((p.serial_number for p in list_ports.comports() if p.device == port), None)


DRIVE_SERIALS = ("Get-CimInstance Win32_DiskDrive | Where-Object { $_.InterfaceType -eq 'USB' } | ForEach-Object { $d = $_; "
                 "$letters = @($d | Get-CimAssociatedInstance -ResultClassName Win32_DiskPartition | "
                 "Get-CimAssociatedInstance -ResultClassName Win32_LogicalDisk | ForEach-Object { $_.DeviceID }); "
                 "[pscustomobject]@{serial=$d.SerialNumber; letters=($letters -join ',')} } | ConvertTo-Json -Compress")


def usb_drive_serials(timeout=30):
    """Each USB disk's drive letter and its USB serial number, as Windows has them: {"G:": "606EDDDDA333352D"}. A
    XIAO's bootloader drive carries the serial number its own program's port has (seen 11/25: COM8 and drive G: of the
    radar's board, both 606EDDDDA333352D), which is what ties the drive to the radar's board (review of P3AR). None
    when Windows does not say: no disk at all is {}."""
    if sys.platform != "win32":
        return None
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", DRIVE_SERIALS],
                              capture_output=True, text=True, timeout=timeout, creationflags=HIDDEN)
        if done.returncode != 0:
            return None
        items = json.loads(done.stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    found = {}
    for item in [items] if isinstance(items, dict) else items if isinstance(items, list) else []:
        serial = str(item.get("serial") or "").strip()
        for letter in str(item.get("letters") or "").split(","):
            if letter.strip():
                found[letter.strip().upper()] = serial
    return found


def drive_letter(root):
    return str(root)[:2].upper()


def xiao_boards():
    """Every XIAO plugged in, the speaker node's included, by its USB serial number: one board has two ports."""
    from serial.tools import list_ports
    return {port.serial_number or port.device for port in list_ports.comports() if (port.vid, port.pid) == XIAO_USB}


def says_radar(port):
    """Whether the XIAO on this port is a radar node: its log, every 5 s, counts what it has read from the radar
    ("rx_bytes=... frames=... parse_err=..."), which no other node's does. Opened at the log's speed, never the 1200
    baud that restarts it. A board that says nothing in RADAR_LISTEN_S is not taken for one (review of 3009a88:
    any XIAO with the right USB IDs was written)."""
    import serial
    try:
        with serial.Serial(port, 115200, timeout=.2) as link:
            heard, end = b"", time.monotonic() + RADAR_LISTEN_S
            while time.monotonic() < end:
                heard = (heard + link.read(4096))[-8192:]
                if RADAR_LOG.search(heard):
                    return True
    except (serial.SerialException, OSError):
        return False
    return False


def touch(port):
    """Opening the port at this speed is how the XIAO is told to restart into its bootloader."""
    import serial
    with serial.Serial(port, TOUCH_BAUD):
        time.sleep(TOUCH_S)


def uf2_drives():
    """A board in its bootloader shows up as a small drive with this file on it."""
    roots = [Path(f"{letter}:/") for letter in string.ascii_uppercase] if os.name == "nt" else [
        *Path("/Volumes").glob("*"), *Path("/media").glob("*/*"), *Path("/run/media").glob("*/*")]
    return [root for root in roots if (root / UF2_INFO).exists() and "xiao" in (root / UF2_INFO).read_text(errors="replace").lower()]


def code_of(data):
    """The bare program inside a signed image."""
    _, _, header_size, _, size, *_ = ota.HEADER.unpack_from(data)
    return data[header_size:header_size + size], header_size


class Workshop:
    """One job at a time, and not during an update. state is what the page shows while one runs."""

    def __init__(self, images, test_images, private, data_dir, source, tools=find_tools, run=run_tool, on_done=lambda job, result: None,
                 radar_images=None):
        self.images, self.test_images = [Path(folder) for folder in images], Path(test_images) if test_images else None
        self.private, self.data_dir, self.source = Path(private), Path(data_dir), Path(source)
        # an installed Hub's own; by default this computer's private folder (review P2S)
        self.radar_folder = Path(radar_images) if radar_images else self.private / XIAO_FOLDER
        self.tools = tools
        self.run_tool = run
        self.on_done = on_done
        self.state = {"job": None}
        self.task = None
        self.results = self._load()
        self.secret = self._memfault_key()

    def _memfault_key(self):
        try:
            found = re.search(r'"([^"]+)"', (self.private / MEMFAULT_FILE).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return None
        return found[1] if found else None

    def stop(self):
        """The Hub is closing. Nothing is left running behind it."""
        stop_tools()
        if self.task:
            self.task.cancel()

    def _load(self):
        try:
            return json.loads((self.data_dir / RESULTS_FILE).read_text())
        except (OSError, ValueError):
            return {}

    @property
    def busy(self):
        return self.task is not None and not self.task.done()

    def keys(self):
        """Team images, and any built on this computer with a key of its own."""
        try:
            return (ota.TEAM_KEY_HASH, (self.private / KEY_HASH_FILE).read_text().strip())
        except OSError:
            return (ota.TEAM_KEY_HASH,)

    def usable_images(self):
        return [image for image in ota.list_images(self.images, self.keys()) if not image["problem"]]

    def _faulty(self):
        found = ota.image_files(self.test_images) if self.test_images and self.test_images.is_dir() else []
        return found[0] if found else None

    def live(self):
        """Sent with every update of the page, so it reads no files."""
        return {**self.state, "results": self.results}

    def details(self):
        images = self.usable_images()
        return {"sdk": self.tools() is not None, "key": (self.private / KEY_FILE).exists(), "faulty": self._faulty() is not None,
                "radar_images": [path.name for path in self._radar_images()],
                "next": next_version(self.source, images) if self._has_source() else None,
                "images": [{"name": image["name"], "version": image["version"], "whole": (Path(image["file"]).parent / "boot.hex").exists()} for image in images]}

    def _radar_images(self):
        """The radar's software, and not another board's left in the same folder: a light node build sat in this list on
        11/20, one choice away from being written over the radar's."""
        return sorted((path for path in self.radar_folder.glob("*.uf2") if path.name.startswith(RADAR_BUILD)),
                      reverse=True)

    def _has_source(self):
        return (self.source / "firmware" / "gateway" / "VERSION").exists()

    def say(self, stage):
        self.state = {**self.state, "stage": stage}

    def _heard(self, text):
        if text and not SECRET.search(text) and not (self.secret and self.secret in text):
            log = self.state.get("log", []) + [text[:160]]
            self.state = {**self.state, "log": log[-LOG_LINES:]}
            step = STEP.search(text)
            if step:
                self.state = {**self.state, "step": [int(step[1]), int(step[2])]}

    def begin(self, job, gateway, updater, link, wifi, image=None, whole=False, expect=None):
        """Returns why it cannot start, or None once it has. expect: who the gateway is, as far as the Hub knows,
        {"serial": its device serial from its IDENTITY, "jlink": its J-Link's serial from USB}, for the jobs that write
        a board over USB: the one board on the cable was written whichever gateway it was (review of 11/23, B-029)."""
        if self.busy or updater.busy:
            return "Something else is running. Wait for it to finish"
        live = gateway.kind == "gateway" and gateway.connected
        if job in ("damaged", "signature", "faulty") and not live:
            return NOT_LIVE
        if job in ("recover", "install", "radar") and gateway.kind != "gateway":
            return NOT_LIVE   # practice writes no real board, the radar's XIAO included (review R1, CX-007; review of 3009a88)
        expect = expect or {}
        if job in ("report", "crash") and gateway.kind == "gateway" and not expect.get("serial"):
            # a crash on purpose, or a report, for the board on the cable: which gateway that is must be known, or it
            # went to another one plugged in (review of P3BV)
            return ("The Hub does not know which board this gateway is yet, so it cannot tell it from another plugged "
                    "in by USB. Connect it over Wi-Fi first")
        if job == "install" and not whole and not expect.get("serial"):
            return ("The Hub does not know which board this gateway is yet. Connect it over Wi-Fi first, or tick New board "
                    "for a board that has never run this project's gateway firmware")
        if job == "recover" and not expect.get("jlink"):
            return ("The Hub has never seen this gateway on USB, so it cannot tell its bootloader from another board's. "
                    "Open its Wi-Fi panel once while it runs and is plugged in")
        if job in ("signature", "build", "install") and self.tools() is None:
            return NO_SDK
        if job == "build" and not (self._has_source() and self.images):
            return "The firmware sources are not here"
        if job == "faulty" and self._faulty() is None:
            return "There is no faulty test image on this computer"
        if job in ("install", "recover"):
            # every file it would write, and the board's own bootloader, are checked before anything starts
            try:
                chosen = self._image(image)
                self._artifacts(chosen, job, whole)
            except ValueError as error:
                return str(error)
            refused = None if job == "install" and whole else self._wrong_key(image, expect.get("jlink"), gateway.boot_key)
            if refused:
                return refused
        work = {"slots": lambda: self._slots(link),
                "report": lambda: self._report(wifi, expect.get("serial")),
                "crash": lambda: self._crash(wifi, expect.get("serial")),
                "damaged": lambda: self._damaged(gateway, updater, link),
                "signature": lambda: self._signature(gateway, updater, link),
                "faulty": lambda: self._hanging(gateway, updater, link),
                "recover": lambda: self._recover(gateway, image, expect),
                "build": self._build,
                "install": lambda: self._install(gateway, image, whole, expect),
                "radar": lambda: self._radar(image)}[job]
        whose = None if job in GATEWAY_FREE else getattr(gateway, "id", None)
        self.state = {"job": job, "gateway": whose, "stage": "Starting", "log": []}
        self.task = asyncio.create_task(self._run(job, work, whose))
        return None

    async def _run(self, job, work, whose=None):
        """whose: the gateway it ran on, kept with its result and under its own in results["by_gateway"] (B-178);
        results[job] stays the last of any, as before."""
        try:
            good, words, *extra = await work()
        except Exception as error:  # Whatever it was, the page must not wait for ever.
            good, words, extra = False, str(error) or type(error).__name__, []
        self.results[job] = {"good": good, "words": words, "t_ms": int(wall_ms()), **(extra[0] if extra else {})}
        if not good:
            self.results[job]["log"] = self.state.get("log", [])  # the tool's own last words are the useful part
        if whose is not None:
            self.results[job]["gateway"] = whose
            self.results.setdefault("by_gateway", {}).setdefault(whose, {})[job] = self.results[job]
        self.state = {"job": None}
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            write_whole(self.data_dir / RESULTS_FILE, json.dumps(self.results))
        except OSError:
            pass  # The result still reaches the page and the timeline.
        self.on_done(job, self.results[job])

    async def _slots(self, link):
        self.say("Asking the gateway by Bluetooth")
        error = None
        for _ in range(ATTEMPTS):
            current = link()
            try:
                await current.open()
                rows = await current.slots()
                break
            except ota.LinkLost as lost:
                error = str(lost) or "Bluetooth dropped"
            finally:
                await current.close()
        else:
            return False, f"Could not read them: {error}"
        words = ". ".join(f"Slot {row['slot']}: {row['version']}" + "".join(
            f", {name}" for name, on in (("running", row["active"]), ("confirmed", row["confirmed"]), ("waiting to run", row["pending"])) if on) for row in rows)
        return True, words or "Nothing is stored", {"slots": rows}

    async def _report(self, wifi, expect=None):
        self.say("Asking the gateway to send it")
        try:
            sent = await asyncio.to_thread(wifi.report, expect)
        except gateway_wifi.WifiError as error:
            return False, str(error)
        if sent is None:
            return False, NO_USB
        if sent < 0:
            return False, f"The upload failed (error {sent}). Check the gateway's Wi-Fi and internet"
        return True, f"Sent {sent} bytes to the cloud over Wi-Fi" if sent else "Sent. There was nothing new to report"

    async def _crash(self, wifi, expect=None):
        self.say("Crashing the gateway, then waiting for it to restart and join its Wi-Fi")
        try:
            sent = await asyncio.to_thread(wifi.crash, expect)
        except gateway_wifi.WifiError as error:
            return False, str(error)
        if sent is None:
            return False, NO_USB
        return True, f"It crashed, restarted and sent {sent} bytes: the coredump and the reboot reason are in Memfault"

    def _other_image(self, gateway):
        """A good image that is not the one running, because the gateway will not take its own hash on trial."""
        for image in self.usable_images():
            if image["version"] != gateway.version:
                return image
        raise ValueError("This needs another version to test with. Build one first")

    async def _prove(self, name, data, image_hash, gateway, updater, link, words, at_least_s=0):
        if updater.busy:
            return False, "An update started in the meantime, so the test did not run"
        before = gateway.version
        updater.prove(name, data, image_hash, gateway, link, at_least_s)
        self.say("Sending it, then watching the gateway restart")
        await updater.task
        if updater.state["stage"] != ota.DONE:
            return False, updater.state["error"] or "It did not finish"
        return True, words.format(before=before)

    async def _damaged(self, gateway, updater, link):
        image = self._other_image(gateway)
        data = ota.damaged(Path(image["file"]).read_bytes())
        return await self._prove(f"Damaged {image['version']}", data, image["hash"], gateway, updater, link,
                                 "Refused. The gateway is still running {before}")

    @staticmethod
    def _plain(image):
        """The build's unencrypted file, or None. MCUboot decrypts only while swapping an update in, so code written
        straight into the running slot, or signed again here, has to be this one."""
        file = Path(image["file"])
        plain = file.parent / "zephyr.signed.bin"
        return plain if plain.exists() else None

    def _sign_with_a_stranger(self, image):
        """Sign the same code with a key made up here and thrown away, so only the signature is wrong."""
        tools = self.tools()
        env = tools.environment()
        code, header_size = code_of((self._plain(image) or Path(image["file"])).read_bytes())
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "code.bin").write_bytes(code)
            for command in (["keygen", "-k", folder / "stranger.pem", "-t", "ecdsa-p256"],
                            ["sign", "--key", folder / "stranger.pem", "--header-size", hex(header_size), "--pad-header", "--align", "4",
                             "--version", image["version"], "--slot-size", hex(SLOT_BYTES), "--rom-fixed", hex(ota.LOAD_ADDRESS),
                             "--security-counter", "1",  # so the signature, and nothing else, is what is wrong
                             folder / "code.bin", folder / "signed.bin"]):
                if self.run_tool([tools.python, tools.imgtool, *command], env, folder, self._heard):
                    raise ValueError("Could not make the test image")
            return (folder / "signed.bin").read_bytes()

    async def _signature(self, gateway, updater, link):
        image = self._other_image(gateway)
        self.say("Signing it with a key the gateway has never seen")
        data = await asyncio.to_thread(self._sign_with_a_stranger, image)
        return await self._prove("Wrong signature", data, ota.image_hash(data), gateway, updater, link,
                                 "Refused. The gateway is still running {before}")

    async def _hanging(self, gateway, updater, link):
        path = self._faulty()
        data = path.read_bytes()
        problem = ota.read_image(path, self.keys())["problem"]
        if problem:
            return False, f"This gateway would not run the faulty test image, so it would prove nothing: {problem}"
        return await self._prove("Faulty software", data, ota.image_hash(data), gateway, updater, link,
                                 "It ran, never confirmed itself, and the gateway went back to {before}", FAULTY_RAN_S)

    def _key(self, tools, env):
        """The signing key, made here if this computer has none. It never goes into the build folder or to Git."""
        key = self.private / KEY_FILE
        if not key.exists():
            self.private.mkdir(parents=True, exist_ok=True)
            self.say("Making a signing key for this computer")
            if self.run_tool([tools.python, tools.imgtool, "keygen", "-k", key, "-t", "ecdsa-p256"], env, self.private, self._heard):
                raise ValueError("Could not make a signing key")
        return key

    def _build_blocking(self, version):
        tools = self.tools()
        env = tools.environment()
        key = self._key(tools, env)
        root = self.private.parent / "build"  # beside the key, on a short path: the build goes deep and Windows has a limit
        if " " in str(root):
            raise ValueError("Zephyr cannot build in a folder with a space in its path. Start the Hub with --private somewhere without one")
        stage, build = root / "s2i-gateway", root / "gateway"
        root.mkdir(parents=True, exist_ok=True)
        stage_source(self.source, stage, version)
        signing = root / "signing.conf"
        lines = [f'SB_CONFIG_BOOT_SIGNATURE_KEY_FILE="{key.as_posix()}"']
        encryption = self.private / ENCRYPTION_KEY_FILE
        if encryption.exists():
            lines.append(f'SB_CONFIG_BOOT_ENCRYPTION_KEY_FILE="{encryption.as_posix()}"')
        signing.write_text("\n".join(lines) + "\n")
        memfault = self.private / MEMFAULT_FILE
        self.say(f"Building and signing {version}")
        code = self.run_tool(build_command(tools, stage, build, signing, memfault if memfault.exists() else None), env, tools.sdk, self._heard)
        if code:
            raise ValueError("The build failed")
        output = self.images[0] / version
        output.mkdir(parents=True, exist_ok=True)
        for origin, name in ((build / "s2i-gateway/zephyr/zephyr.signed.bin", "zephyr.signed.bin"),
                             (build / "s2i-gateway/zephyr/zephyr.signed.encrypted.bin", "zephyr.signed.encrypted.bin"),
                             (build / "s2i-gateway/zephyr/zephyr.signed.hex", "zephyr.signed.hex"),
                             (build / "mcuboot/zephyr/zephyr.hex", "boot.hex"), (build / "hci_ipc/zephyr/zephyr.hex", "radio.hex"),
                             # Memfault reads heartbeats and traces with the ELF of the same build. Heartbeats that arrive
                             # before it are dropped (11/17), so it goes up to Symbol Files before the update.
                             (build / "s2i-gateway/zephyr/zephyr.elf", "zephyr.elf")):
            if origin.exists():
                shutil.copy(origin, output / name)
        files = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(output.iterdir())
                 if path.is_file() and path.name != MANIFEST_FILE}
        write_whole(output / MANIFEST_FILE, json.dumps({"version": version, "files": files,
                                                        "build_id": ota.elf_build_id(output / "zephyr.elf")}, indent=1))
        data = (output / "zephyr.signed.bin").read_bytes()
        _, _, header_size, _, size, *_ = ota.HEADER.unpack_from(data)
        key_hash = ota._tlvs(data, header_size + size)[ota.TLV_KEY_HASH].hex()
        if key_hash != ota.TEAM_KEY_HASH:
            write_whole(self.private / KEY_HASH_FILE, key_hash)
        return len(data), key_hash == ota.TEAM_KEY_HASH

    async def _build(self):
        version = next_version(self.source, self.usable_images())
        started = time.monotonic()
        size, team = await asyncio.to_thread(self._build_blocking, version)
        minutes = (time.monotonic() - started) / 60
        key = "the team's key" if team else "this computer's own key"
        return True, f"Built {version}: {size:,} bytes, signed with {key}, in {minutes:.1f} minutes"

    def jlinks(self, tools=None, env=None):
        """The serial numbers of the J-Links plugged in by USB (nrfutil), or none without the tools."""
        tools = tools or self.tools()
        if tools is None:
            return []
        lines = []
        self.run_tool([tools.nrfutil, "device", "list", "--traits", "jlink", "--json"], env or tools.environment(), None,
                      lines.append)
        found = []
        for line in lines:
            try:
                found = json.loads(line).get("data", {}).get("devices") or found
            except ValueError:
                pass
        return [device["serialNumber"] for device in found if device.get("serialNumber")]

    def _board(self, tools, env, expect=None, whole=False):
        """This gateway's J-Link among the boards plugged in, or an error saying what is wrong. A customer may have
        many gateways on USB and cannot unplug all but one (the user, 11/26: "如果客户也有很多个gw，但是没法拔掉怎么办"),
        so with several the board is chosen by who this gateway is, never by being the only one there:
        - by its J-Link's serial, when the Hub has seen it on USB (boards.py);
        - otherwise, of the boards the Hub knows as no other gateway's, the one that says over its own J-Link's
          shell that it is this gateway (expect: "board", its id in boards.py; "serial", the device serial the
          board says, with no "gateway:" before it: compared with that, the Hub's own id was never matched, and a
          board beside it that said nothing was written as the new one; review of P3BV);
        - for New board, always the board the person chose on the page ("chosen"), one board or several: one that
          says nothing may be a new board or a gateway not running now, and which is new is theirs to say (reviews
          of P3BV, P3BW).
        A board that could not be asked where it might be the one, and nothing is written. One board alone is taken as
        before. _which checks the board chosen before anything is written."""
        serials = self.jlinks(tools, env)
        if not serials:
            raise ValueError(NO_USB)
        expect = expect or {}
        same = lambda a, b: bool(a) and bool(b) and str(a).lstrip("0") == str(b).lstrip("0")
        if whole:
            # which board is written whole is the person's to say, every time, and it must be there as they said: left
            # to the room's own J-Link, a choice not made rewrote a gateway in use, bootloader and all; and with the
            # cable changed while they confirmed, the one board left was taken (review of P3BW)
            chosen = expect.get("chosen")
            if not chosen:
                raise ValueError(CHOOSE_NEW_BOARD)
            mine = [serial for serial in serials if same(serial, chosen)]
            if not mine:
                raise ValueError("The board chosen as the new one is not plugged in by USB any more. Nothing was written")
            return mine[0]
        if expect.get("jlink"):
            mine = [serial for serial in serials if same(serial, expect["jlink"])]
            if mine:
                return mine[0]
            if len(serials) > 1:
                raise ValueError("This gateway's board is not among the boards plugged in by USB. Plug it in")
        if len(serials) == 1:
            return serials[0]
        others = [b.get("usb") for b in self.known_jlinks() if not same(b.get("id"), expect.get("board"))]
        unknown = [serial for serial in serials if not any(same(serial, other) for other in others)]
        said, failed = {}, None
        for serial in unknown:
            try:
                said[serial] = self._ask_board(serial) or {}
            except ValueError as error:
                failed = failed or error   # it may be the one: said below if no other is
        mine = [serial for serial, answer in said.items() if same(answer.get("serial"), expect.get("serial"))]
        if len(mine) == 1:
            return mine[0]   # device serials are the boards' own: no other can be this gateway
        if failed is not None:
            raise failed
        raise ValueError("None of the boards plugged in by USB says it is this gateway. Plug it in while it runs, "
                         "or tick New board for a board that has never run this project's gateway firmware")

    def _ask_board(self, board):
        """What the board on this J-Link says it is over its USB shell, {"serial", "jlink"}, or None when nothing there
        answers. Only this J-Link's own ports are asked; with none, nothing is: asking any port found another board,
        which answered for this one (review of 3009a88). A port that opens and says nothing is a board running no S²I
        shell now; one that would not open may be a running gateway, and is an error (review of P3BV)."""
        failed = None
        for port in gateway_wifi.jlink_ports(board):
            shell = None
            try:
                shell = gateway_wifi.usb_shell(port)
                if shell:
                    return gateway_wifi.identify(shell)
            except gateway_wifi.NoAnswer:
                pass   # opened, and nothing there answers
            except gateway_wifi.WifiError as error:
                failed = error
            finally:
                if shell:
                    shell.close()
        if failed is not None:
            # a port another program holds, or that would not open, is not a board that said nothing: it may be a
            # running gateway (review of 34a9450)
            raise ValueError(f"The Hub could not ask the board who it is: {failed}. Close any other program using it, then try again")
        return None

    def _which(self, board, expect, whole):
        """That the board chosen (_board) is this gateway, or why not. By its J-Link's serial when the Hub has seen it;
        otherwise by asking the board itself over its own J-Link's shell, where both its device serial and that J-Link
        must be this gateway's. A New board install may go to a board that does not answer as an S²I gateway (it has
        never run S²I, or is not running now), never to one the Hub knows as another gateway's, and never to one that
        answers as another gateway (review of 11/23, B-029; review of 3009a88)."""
        same = lambda a, b: bool(a) and bool(b) and str(a).lstrip("0") == str(b).lstrip("0")
        others = [b for b in self.known_jlinks() if not same(b.get("id"), expect.get("board"))]
        if any(same(other.get("usb"), board) for other in others):
            raise ValueError("The board plugged in is another gateway, not this one. Plug this gateway in by USB")
        if expect.get("jlink"):
            if not same(board, expect["jlink"]):
                raise ValueError("The board plugged in is not this gateway. Plug this gateway in by USB")
            return
        said = self._ask_board(board)
        if said and said.get("jlink") and not same(said["jlink"], board):
            raise ValueError("The board that answered is not the one that would be written. Plug this gateway in by USB")
        if said and said.get("serial"):
            if same(said["serial"], expect.get("serial")):
                return
            raise ValueError("The board plugged in is running this project's gateway firmware as another gateway. New board is for a board that is not; "
                             "to set up this one, connect it over Wi-Fi first" if whole else
                             "The board plugged in is not this gateway. Plug this gateway in by USB")
        if not whole:
            raise ValueError("The board plugged in did not say which gateway it is. Plug this gateway in by USB while it runs, "
                             "or tick New board for a board that has never run this project's gateway firmware")

    def known_jlinks(self):
        """The gateways the Hub has seen on USB (boards.py's records), set by the Hub."""
        return []

    def _install_blocking(self, folder, whole, expect=None, name=None, running=None):
        tools = self.tools()
        env = tools.environment()
        board = self._board(tools, env, expect or {}, whole)
        self._which(board, expect or {}, whole)
        refused = None if whole or name is None else self._wrong_key(name, board, running)   # by this board's own bootloader
        if refused:
            raise ValueError(refused)
        # USB replaces slot 0 directly. Clear slot 1's swap marker first, or MCUboot could boot a pending OTA image
        # after reset; and slot 0's own, or it could go back from the software written to the one on trial before it.
        # Keep the rest of SPI NOR and internal settings.
        self.say("Clearing the pending gateway update marker")
        for pages in (SECONDARY_TRAILER_PAGES, PRIMARY_TRAILER_PAGES):
            if self.run_tool([tools.nrfutil, "device", "erase", "--serial-number", board, "--core", "application",
                              "--pages", pages], env, None, self._heard):
                raise ValueError("Could not clear the gateway's pending update marker. No firmware was written")
        steps =([("network", "radio.hex"), ("application", "boot.hex")] if whole else []) + [("application", "zephyr.signed.hex")]
        for core, name in steps:
            self.say(f"Writing {name}")
            if self.run_tool([tools.nrfutil, "device", "program", "--serial-number", board, "--core", core, "--firmware", folder / name,
                              "--options", PROGRAM], env, None, self._heard):
                raise ValueError(f"Could not write {name}")
        if self.run_tool([tools.nrfutil, "device", "reset", "--serial-number", board], env, None, self._heard):
            raise ValueError("Written, but the board did not restart. Press RESET")
        return board

    def _image(self, name):
        image = next((image for image in self.usable_images() if image["name"] == name), None)
        if image is None:
            raise ValueError("That software is not here any more")
        return image

    async def _came_back(self, gateway, boot, image):
        """A restart is the only proof the new software started: a gateway that never left is still running the old one.
        And the build, where known: another build of the same version, on trial before it, came back as written
        (11/26, 0.3.22 e40f3eeb and 3d216da0; review of P3BV)."""
        self.say("Waiting for the gateway to come back")
        for _ in range(int(RETURN_S / POLL_S)):
            await asyncio.sleep(POLL_S)
            if gateway.connected and gateway.boot_id != boot and ota.same_build(image, gateway.version,
                                                                                getattr(gateway, "build_id", None)):
                return True
        return False

    def _wrong_key(self, name, jlink=None, running=None):
        """Why this software must not go onto this board alone (its bootloader stays), or None. A bootloader starts only
        software signed with the key it holds: the team's, unless this Hub wrote its own bootloader to this very board
        with New board, which it records. Both ways are refused: this computer's own key onto a board with the team's
        bootloader (fifth review, 11/21), and the team's onto a board this Hub gave its own (review of 3009a88).
        Either way the board would stay dead until a New board install."""
        try:
            image = self._image(name)
        except ValueError as error:
            return str(error)
        key = image.get("key_hash")
        held = self._held_key(jlink, running)
        if held is None:
            return ("The Hub does not know which key this board's bootloader holds: it has no record of the board, and "
                    "the software it runs does not say which key started it (0.3.20 and earlier cannot, and it must be "
                    "connected over Wi-Fi to say). Tick New board to write the bootloader too")
        if key is None or key == held:
            return None
        if held == ota.TEAM_KEY_HASH:
            return ("This software is signed with this computer's own key, which a board with the team's bootloader will not "
                    "start. Tick New board to write this computer's bootloader with it")
        return ("This board's bootloader holds this computer's own key (New board wrote it), and will not start software "
                "signed with another. Choose a build signed here, or tick New board to write that build's bootloader with it")

    def _held_key(self, jlink, running):
        """The key this board's bootloader holds: as this Hub wrote it with New board, else the one the board says its
        running software is signed with. running is that key's whole hash as the board reports it (BOOT_KEY, 0.3.21 on),
        read from the software's own signature TLVs: its bootloader started it, so holds that key. The build id said only
        which code it runs, and one build may be signed with either key (review 8); three bytes of the hash only
        which of this computer's keys it might be (review 9, B-029). It must be one of this computer's keys
        exactly. None when nothing says."""
        record = self.results.get("boards", {}).get(str(jlink).lstrip("0")) if jlink else None
        if record:
            return record
        running = str(running or "").lower()
        return running if len(running) == 64 and running in self.keys() else None

    def _artifacts(self, image, job, whole):
        """Every file this job will write, checked before any is written: they are all there, the signed image in each
        is the build chosen (ota.check_signed: version, code, signer, not withdrawn), and each matches the build's
        manifest where it has one. The list checked one file of a build and USB wrote another, and a New board install
        found a file missing only after writing the first (review of 3009a88, B-027, B-029). Returns the paths
        in the order they are written; raises ValueError saying what is wrong."""
        folder = Path(image["file"]).parent
        if (folder / ota.WITHDRAWN_MARK).exists():
            raise ValueError(f"{image['version']} was withdrawn (its folder says so). Never install it")
        keys = self.keys()
        if job == "install":
            names = (["radio.hex", "boot.hex"] if whole else []) + ["zephyr.signed.hex"]
        else:
            names = ["zephyr.signed.bin"]
        missing = [name for name in names if not (folder / name).is_file()]
        if missing:
            raise ValueError(f"This build has no {' or '.join(missing)}, so nothing was written")
        for name in names:
            try:
                if name == "zephyr.signed.hex":
                    ota.check_signed(ota.hex_image(folder / name), image, keys)
                elif name == "zephyr.signed.bin":
                    ota.check_signed((folder / name).read_bytes(), image, keys, plain=Path(image["file"]).name != name)
                else:
                    ota.check_hex(folder / name)
            except ValueError as error:
                raise ValueError(f"{name} {error}. Nothing was written") from error
        # The build's own list of what it made, written when it was built: every file written must be on it, as it was
        # made. Matching versions and lengths alone do not say two files are of one build (review of 34a9450).
        manifest = folder / MANIFEST_FILE
        try:
            made = json.loads(manifest.read_text(encoding="utf-8"))
            listed = made["files"]
            if made.get("version") != image["version"] or not isinstance(listed, dict):
                raise ValueError
        except FileNotFoundError:
            raise ValueError(f"This build has no {MANIFEST_FILE} saying which files it made together, so nothing was "
                             "written. Build it again on this computer") from None
        except (ValueError, KeyError, TypeError, OSError):
            raise ValueError(f"This build's {MANIFEST_FILE} cannot be read, or is for another version, so nothing was written") from None
        for name in names:
            if name not in listed:
                raise ValueError(f"This build's {MANIFEST_FILE} does not list {name}, so nothing was written")
            if hashlib.sha256((folder / name).read_bytes()).hexdigest() != listed[name]:
                raise ValueError(f"{name} is not the file this build made (its {MANIFEST_FILE} says otherwise). Nothing was written")
        return [folder / name for name in names]

    async def _install(self, gateway, name, whole, expect=None):
        image = self._image(name)
        folder = Path(image["file"]).parent
        if whole and not (folder / "boot.hex").exists():
            return False, "Only software built by this Hub can be written to a new board"
        self._artifacts(image, "install", whole)   # again, as they are now, just before writing
        boot = gateway.boot_id
        board = await asyncio.to_thread(self._install_blocking, folder, whole, expect, name, gateway.boot_key)
        if await self._came_back(gateway, boot, image):
            if whole:
                # this board's bootloader now holds this key
                self.results.setdefault("boards", {})[str(board).lstrip("0")] = image.get("key_hash")
            return True, f"Installed {image['version']} over USB, and the gateway is running it"
        return False, f"Wrote {image['version']} over USB, but the gateway has not been seen running it. If it was signed with another key, tick New board"

    def _radar_blocking(self, path):
        """Copying the file is the whole of it: the board writes it and restarts by itself, often before the copy returns.

        Only a XIAO that says it is a radar node is restarted (says_radar), and only the drive that appears as that very
        port goes away, with every other XIAO's port still there, is written: the light and speaker nodes are XIAOs with
        the same USB IDs, and look the same in their bootloader (review of 11/23, B-071; review of 3009a88)."""
        if uf2_drives():
            # A XIAO already waiting in its bootloader could be any node's: only a drive that appears after the radar's
            # own XIAO is told to restart is written
            raise ValueError("A XIAO is already waiting in its bootloader, and the Hub cannot tell which node it is. "
                             "Unplug it and plug it back in, then try again")
        ports = xiao_ports()
        if not ports:
            raise ValueError(NO_XIAO)
        self.say("Finding the radar's XIAO")
        radars = [port for port in ports if says_radar(port)]
        if not radars:
            raise ValueError("No XIAO plugged in says it is a radar node, so nothing was written. Plug in the radar's XIAO "
                             "while it runs, and wait for it to start")
        if len(radars) > 1:
            raise ValueError("More than one radar node is plugged in. Leave only the one to write")
        # Beside other XIAOs (the light and speaker nodes) too (the user, 11/25: no unplugging them): what ties the
        # drive that appears to the radar's board (review of 34a9450) is that the radar's own port goes, every other
        # XIAO's own port, the speaker node's included, stays, and one new drive appears. A board in its bootloader has
        # no such port, so the drive can only be the radar's. Anything else, and nothing is written.
        radar = radars[0]
        radar_serial = port_serial(radar)
        others = set(xiao_app_ports()) - {radar}
        # Whose the drive is, by its USB serial number, is known before the restart or nothing is restarted: with no
        # way to tell, the first drive to appear was taken for the radar's, whichever board it was (review of P3AS)
        if not radar_serial or usb_drive_serials() is None:
            raise ValueError("Windows does not say which XIAO a drive belongs to here, so the radar's XIAO is not written "
                             "automatically. Nothing was changed")
        if uf2_drives():
            # one came while the radar was looked for: it would be taken for the radar's (review of P3AR)
            raise ValueError("A XIAO started its bootloader meanwhile, and the Hub cannot tell which node it is. Unplug it "
                             "and plug it back in, then try again")
        self.say("Restarting the radar's XIAO into its bootloader")
        touch(radar)
        for _ in range(int(UF2_WAIT_S / TOUCH_S)):
            drives = uf2_drives()
            if len(drives) > 1:
                raise ValueError("More than one XIAO started its bootloader. Leave only the radar's plugged in")
            if drives:
                break
            time.sleep(TOUCH_S)
        else:
            raise ValueError("The XIAO's drive did not appear. Unplug it and plug it back in, then try again")
        now = set(xiao_app_ports())
        if radar in now or not others <= now:
            # the drive is not the radar's: its port is still there, or another node's went away as well
            raise ValueError("The drive that appeared may not be the radar's XIAO, so nothing was written. Try again; if "
                             "it happens again, unplug the light and speaker nodes' XIAOs for the write")
        # Whose the drive is, by its USB serial number: a new drive whose board was not known yet, with the radar's port
        # gone and the others' there, was taken for the radar's (review of P3AR). Not said, with other XIAOs plugged in,
        # nothing is written; with the radar's alone, the drive can only be its.
        owner = None
        # Windows lists a new disk a moment after its drive letter: looked for till UF2_WAIT_S in all, each look given
        # only what is left, so the radar never waits in its bootloader much past it (review of P3AT: 66 looks of up
        # to 30 s each)
        until = time.monotonic() + UF2_WAIT_S
        left = UF2_WAIT_S
        while owner is None and left > 0:
            # the last look and the pause after it too have only what is left (review of P3AU: at least 0.1 s and a
            # whole pause were given past it)
            owner = (usb_drive_serials(timeout=left) or {}).get(drive_letter(drives[0]))
            left = until - time.monotonic()
            if owner is None and left > 0:
                time.sleep(min(TOUCH_S, left))
                left = until - time.monotonic()
        if owner is None:
            # one board or several: never written by a guess (review of P3AS). It waits in its bootloader, open as a
            # drive: copying the file onto it by hand, or unplugging it and plugging it back in, ends that
            raise ValueError(f"Windows did not say whose the drive {drive_letter(drives[0])} is, so nothing was written. "
                             f"If it is the radar's XIAO, copy {path.name} onto it, or unplug it and plug it back in")
        if owner.upper() != radar_serial.upper():
            raise ValueError("The drive that appeared is not the radar's XIAO, so nothing was written. Try again")
        self.say(f"Writing {path.name}")
        try:
            shutil.copyfile(path, drives[0] / path.name)
        except OSError:
            pass  # The board can vanish as the last block lands; whether it worked shows when it comes back.
        for _ in range(int(UF2_WAIT_S / TOUCH_S)):
            time.sleep(TOUCH_S)
            if radar in xiao_ports():
                break
        else:
            raise ValueError("The XIAO did not come back. Check its cable, then try again")
        if not says_radar(radar):
            raise ValueError("The XIAO came back but does not say it is a radar node: the file may not have been the "
                             "radar's, or it did not start")

    async def _radar(self, name):
        path = next((path for path in self._radar_images() if path.name == name), None)
        if path is None:
            return False, "That file is not here any more"
        await asyncio.to_thread(self._radar_blocking, path)
        return True, f"Wrote {path.stem}. The radar reconnects by itself in about 30 seconds"

    async def _recover(self, gateway, name, expect=None):
        image = self._image(name)
        plain = self._plain(image)
        if plain is None:
            return False, "This build has no unencrypted image, and the bootloader writes code into place as it comes"
        self._artifacts(image, "recover", False)   # the file the bootloader gets is this build's, checked as it is now
        refused = self._wrong_key(name, (expect or {}).get("jlink"), gateway.boot_key)
        if refused:
            return False, refused
        data = plain.read_bytes()
        boot = gateway.boot_id
        self.say("Looking for the waiting bootloader")
        # only on this gateway's own J-Link: the first bootloader to answer was written, whichever board it was (B-029)
        link = await ota.SerialLink.find(gateway_wifi.jlink_ports((expect or {}).get("jlink")))
        if link is None:
            return False, NOT_WAITING
        try:
            self.say(f"Writing {image['version']} over USB. This takes about 3 minutes")
            await link.send(data, lambda offset: self.say(f"Writing {image['version']} over USB: {offset * 100 // len(data)}%"))
            await link.restart()
        finally:
            await link.close()
        if await self._came_back(gateway, boot, image):
            return True, f"Restored {image['version']} through the bootloader, and the gateway is running it"
        return False, f"Wrote {image['version']} through the bootloader, but the gateway has not been seen running it. Press RESET and look again"
