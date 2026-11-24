"""Update the gateway's software from this computer over Bluetooth, without a phone.

This side has little to get wrong. The gateway keeps running its old software until a whole image has arrived, MCUboot
only starts images signed with the team's key, and a new image runs on trial until it confirms itself, or the next
restart brings the old one back. So the Hub checks a file, sends it, asks for a trial and restarts. It never confirms
an image, because that would remove the way back."""
import asyncio
import hashlib
import json
from pathlib import Path
import struct

MAGIC = 0x96F3B83D
HEADER = struct.Struct("<IIHHIIBBHI4x")
TLV_INFO = 0x6907
TLV_PROTECTED = 0x6908
TLV_SHA256, TLV_KEY_HASH, TLV_ECDSA = 0x10, 0x01, 0x22
TEAM_KEY_HASH = "9390542ee39fff617adc66819c2009d6734be1aefe0694372cd30466e88fb544"
LOAD_ADDRESS = 0x10000   # from 0.3.0, when MCUboot gave the application 64 KB; images for 0x20000 cannot run there
MAX_IMAGE = 0xE0000 - 0xA00
IMAGE_GLOB = "*/zephyr.signed.bin"
ENCRYPTED_GLOB = "*/zephyr.signed.encrypted.bin"   # what goes over the air from 0.3.0
MANIFEST_FILE = "manifest.json"   # a build's version, each file's SHA-256 and its build id, written beside them
FLAG_ENCRYPTED = 0x0C    # AES-128 or AES-256
ATTEMPTS = 4
RETRY_S = 3
SCAN_S = 6               # Bluetooth is searched this long for gateways before each connection
# Versions never to be installed, by any way the Hub has (Bluetooth, USB, recovery): 0.3.19 moved the speaker link to
# 2M PHY, which crowded the gateway's Wi-Fi and slowed the radar, and was taken back in 0.3.20 (11/22). A folder of
# images with a file named WITHDRAWN in it is refused the same way (review of 11/23, B-027).
WITHDRAWN = {"0.3.19": "0.3.19 was withdrawn: its 2M Bluetooth link crowded the gateway's Wi-Fi. Never install it"}
WITHDRAWN_MARK = "WITHDRAWN"
# measured 11/2 with 896 KB slots: swap 130 s, watchdog on a hung image 180 s, swap back and Wi-Fi 140 s; from 0.3.21 a
# trial nobody keeps waits 300 s for the Hub before it goes back (gateway main.c), so 130 + 10 + 300 + 130 + 140
RETURN_S = 780
POLL_S = 1
NUDGE_S = 60             # a gateway still up this long after being told to restart never got the message
PRACTICE_BYTES = 810_000
SIM_CHUNK = 60_000
SIM_STEP_S = .15
SIM_SWAP_S, SIM_WIFI_S, SIM_CONFIRM_S = 5, 2, 8

IDLE, CHECKING, CONNECTING, SENDING, MARKING, RESTARTING, DONE, FAILED = (
    "idle", "checking", "connecting", "sending", "marking", "restarting", "done", "failed")


class LinkLost(Exception):
    """Bluetooth dropped. The old software is untouched and the transfer can resume."""


class Refused(Exception):
    """The gateway or this file said no; trying again will not help."""


def _tlvs(data, start):
    """{type: value} of the trailer, or a ValueError."""
    tlvs = {}
    cursor = start
    while cursor < len(data):
        magic, total = struct.unpack_from("<HH", data, cursor)
        if magic not in (TLV_INFO, TLV_PROTECTED):
            raise ValueError("The file has no signature block")
        end = cursor + total
        if end > len(data):
            raise ValueError("The file is cut short")
        cursor += 4
        while cursor < end:
            kind, length = struct.unpack_from("<BxH", data, cursor)
            tlvs[kind] = data[cursor + 4:cursor + 4 + length]
            cursor += 4 + length
    return tlvs


def image_hash(data):
    """The hash an image carries, which is what the gateway is told to try."""
    _, _, header_size, _, size, *_ = HEADER.unpack_from(data)
    return _tlvs(data, header_size + size)[TLV_SHA256].hex()


def damaged(data):
    """The image as a bad download would leave it: 16 bytes wrong in the middle of the code, and its hash unchanged."""
    copy = bytearray(data)
    middle = len(copy) // 2
    for index in range(middle, middle + 16):
        copy[index] ^= 0xFF
    return bytes(copy)


def read_image(path, keys=(TEAM_KEY_HASH,)):
    """What a signed image says about itself. problem is None only for a file this gateway could run."""
    path = Path(path)
    data = path.read_bytes()
    image = {"file": str(path), "name": path.parent.name, "bytes": len(data), "version": None, "hash": None,
             "sha256": hashlib.sha256(data).hexdigest(), "problem": None}
    try:
        magic, load, header_size, protected, size, flags, major, minor, revision, _ = HEADER.unpack_from(data)
        if magic != MAGIC:
            raise ValueError("This is not a signed image")
        image["version"] = f"{major}.{minor}.{revision}"
        image["code_bytes"] = size
        end = header_size + size + protected
        tlvs = _tlvs(data, header_size + size)
        if load != LOAD_ADDRESS or len(data) > MAX_IMAGE:
            raise ValueError("This image is not for this gateway")
        if TLV_SHA256 not in tlvs or TLV_ECDSA not in tlvs:
            raise ValueError("The file is not signed")
        image["hash"] = tlvs[TLV_SHA256].hex()
        # An encrypted image carries the hash of its plain code, which only MCUboot can read back.
        if not flags & FLAG_ENCRYPTED and hashlib.sha256(data[:end]).hexdigest() != image["hash"]:
            raise ValueError("The file is damaged")
        image["key_hash"] = tlvs.get(TLV_KEY_HASH, b"").hex()
        listed, build_id, unreadable = manifest_listing(path)
        image["build_id"] = build_id if listed == image["sha256"] else None
        if image["key_hash"] not in keys:
            raise ValueError("This image was not signed with the team's key")
        if image["version"] in WITHDRAWN:
            raise ValueError(WITHDRAWN[image["version"]])
        if (path.parent / WITHDRAWN_MARK).exists():
            raise ValueError(f"{image['version']} was withdrawn (its folder says so). Never install it")
        # An encrypted image's hash is of its plain code, which only MCUboot reads back: here the file itself is told
        # by its build's manifest, which lists it as it was made. Unchecked, a damaged one was offered as sound, and
        # the gateway only rolled back (review C3-19, B-118).
        if flags & FLAG_ENCRYPTED:
            if unreadable:
                raise ValueError("This encrypted image cannot be checked: its build's manifest cannot be read")
            if listed is None:
                raise ValueError("This encrypted image cannot be checked: its build's manifest does not list it")
            if listed != image["sha256"]:
                raise ValueError("The file is damaged: it is not the file its build made")
    except (ValueError, struct.error) as error:
        image["problem"] = str(error) if isinstance(error, ValueError) and not isinstance(error, struct.error) else "The file is damaged"
    return image


def manifest_listing(path):
    """What the build's manifest says of this file, read once: (the SHA-256 it lists for it, the build's id, whether
    the manifest is there and unreadable). Hashes and ids lowercase, each None when not given. A manifest of the wrong
    shape is this image's problem, not the whole list's: files as a list or a number threw, and no image was listed
    (Codex's review P2R, B-118); and a hash in capitals was taken in one place and not the other."""
    where = Path(path).parent / MANIFEST_FILE
    if not where.exists():
        return None, None, False
    try:
        made = json.loads(where.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None, True
    files = made.get("files") if isinstance(made, dict) else None
    if not isinstance(files, dict):
        return None, None, True
    listed = files.get(Path(path).name)
    found = made.get("build_id")
    return (listed.lower() if isinstance(listed, str) else None,
            found.lower() if isinstance(found, str) and len(found) >= 16 else None, False)


def manifest_sha256(path):
    """The SHA-256 the build's manifest lists for this file, or None."""
    return manifest_listing(path)[0]


def manifest_build_id(path, sha256):
    """The build id the build's manifest keeps (the GNU build id of its ELF), only where the manifest lists this very
    file: a manifest beside another file says nothing of it. None when unknown."""
    listed, build_id, _ = manifest_listing(path)
    return build_id if listed is not None and listed == str(sha256).lower() else None


def same_build(image, version, build_id):
    """Whether a gateway that says this version and build id runs this very image: the version, and the build wherever
    the image's is known. Two builds of one version are told apart by their build id alone: kept, or called a success,
    by the version, another build of it was too (Codex's review 8, B-057)."""
    if short_version(version) != image.get("version"):
        return False
    known = image.get("build_id")
    return not known or (bool(build_id) and set(build_id) != {"0"} and known.startswith(str(build_id).lower()))


def image_files(folder):
    """One file per build: the encrypted one where the build made it, since that is what should travel."""
    folder = Path(folder)
    plain = {path.parent: path for path in folder.glob(IMAGE_GLOB)}
    plain.update({path.parent: path for path in folder.glob(ENCRYPTED_GLOB)})
    return sorted(plain.values())


_READ = {}   # what read_image said, while the file, its folder's marks and the keys are as they were


def read_image_kept(path, keys=(TEAM_KEY_HASH,)):
    """read_image, said again while nothing it reads has changed: every look at the images hashed all of them, on the
    Hub's own loop (review of 11/23, B-107)."""
    path = Path(path)
    try:
        seen = path.stat()
        marks = tuple(mark.stat().st_mtime_ns if mark.exists() else None
                      for mark in (path.parent / WITHDRAWN_MARK, path.parent / MANIFEST_FILE))
    except OSError:
        return read_image(path, keys)
    key = (str(path), seen.st_mtime_ns, seen.st_size, tuple(keys), marks)
    if key not in _READ:
        if len(_READ) > 256:
            _READ.clear()
        _READ[key] = read_image(path, keys)
    return dict(_READ[key])


def list_images(folders, keys=(TEAM_KEY_HASH,)):
    found = [read_image_kept(path, keys) for folder in folders if Path(folder).is_dir() for path in image_files(folder)]
    return sorted(found, key=lambda image: (version_key(image["version"]) if image["version"] else (), image["name"]), reverse=True)


def version_key(text):
    return tuple(int(part) for part in text.split("."))


class NeedsConfirm(str):
    """A refusal the person may lift by confirming, on the page, what only they can see; confirm names what. The page
    asks, then sends the same request again with it confirmed."""

    def __new__(cls, words, confirm):
        made = super().__new__(cls, words)
        made.confirm = confirm
        return made


def short_version(text):
    """major.minor.revision: SMP may add the build number ("0.3.20.0")."""
    return ".".join(str(text).split(".")[:3]) if text else None


def same_address(a, b):
    return bool(a) and bool(b) and a.replace("-", ":").upper() == b.replace("-", ":").upper()


def check_signed(data, image, keys=(TEAM_KEY_HASH,), plain=False):
    """That these bytes, about to be written, are the build chosen: a signed image of the same version and the same
    code as the listed one, signed with a key this computer trusts, and not withdrawn. The list checked one file of a
    build and USB wrote another (Codex's review of 3009a88, B-027). The hash an image carries covers its header, so
    the build's unencrypted file (plain, for the bootloader) carries another than the encrypted one listed: it must
    then be unencrypted, and of the same code length. Raises ValueError."""
    try:
        magic, load, header_size, protected, size, flags, major, minor, revision, _ = HEADER.unpack_from(data)
        if magic != MAGIC or load != LOAD_ADDRESS:
            raise ValueError("is not a signed image for this gateway")
        tlvs = _tlvs(data, header_size + size)
        version = f"{major}.{minor}.{revision}"
        end = header_size + size + protected
        if TLV_SHA256 not in tlvs or TLV_ECDSA not in tlvs:
            raise ValueError("is not signed")
        if not flags & FLAG_ENCRYPTED and hashlib.sha256(data[:end]).hexdigest() != tlvs[TLV_SHA256].hex():
            raise ValueError("is damaged")
    except struct.error as error:
        raise ValueError("is damaged") from error
    if version in WITHDRAWN:
        raise ValueError(WITHDRAWN[version])
    if version != image["version"]:
        raise ValueError(f"holds {version}, not the {image['version']} chosen: the build's files do not match")
    if plain:
        listed = image.get("code_bytes")   # an encrypted build rounds its code up to whole 16-byte blocks
        if flags & FLAG_ENCRYPTED or (listed is not None and listed not in (size, -(-size // 16) * 16)):
            raise ValueError(f"is not the unencrypted copy of the {image['version']} chosen: the build's files do not match")
        if image.get("key_hash") and tlvs.get(TLV_KEY_HASH, b"").hex() != image["key_hash"]:
            raise ValueError(f"is signed with another key than the {image['version']} chosen: the build's files do not match")
    elif tlvs[TLV_SHA256].hex() != image["hash"]:
        raise ValueError(f"is another {version} than the one chosen: the build's files do not match")
    if tlvs.get(TLV_KEY_HASH, b"").hex() not in keys:
        raise ValueError("was not signed with a key this computer trusts")


def elf_build_id(path):
    """The GNU build id an ELF carries (hex), or None. A gateway reports the first 8 bytes of it as its build_id
    (GATEWAY_INFO, from Memfault's build info), which says which build it runs, not only which version."""
    try:
        data = Path(path).read_bytes()
        if data[:4] != b"\x7fELF" or data[4] != 1:
            return None
        shoff = struct.unpack_from("<I", data, 0x20)[0]
        size, count, names = struct.unpack_from("<HHH", data, 0x2E)
        sections = [struct.unpack_from("<10I", data, shoff + i * size) for i in range(count)]
        table = sections[names][4]
        for section in sections:
            if data[table + section[0]:].split(b"\0", 1)[0] == b".note.gnu.build-id":
                at = section[4]
                name_size, desc_size, _ = struct.unpack_from("<III", data, at)
                start = at + 12 + ((name_size + 3) & ~3)
                return data[start:start + desc_size].hex()
    except (OSError, struct.error, IndexError):
        return None
    return None


def check_hex(path):
    """That a file is whole Intel HEX, every line's checksum right and an end record at the end: a file cut short or
    damaged is found before anything is written. Raises ValueError."""
    ended = False
    for number, line in enumerate(Path(path).read_text(encoding="ascii", errors="replace").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            raw = bytes.fromhex(line[1:]) if line.startswith(":") else b""
        except ValueError:
            raw = b""
        if len(raw) < 5 or len(raw) != raw[0] + 5 or sum(raw) & 0xFF:
            raise ValueError(f"is damaged at line {number}")
        ended = raw[3] == 1
    if not ended:
        raise ValueError("is cut short")


def hex_image(path):
    """The signed image an Intel HEX file puts at LOAD_ADDRESS, as bytes (what USB writes there). Anything it leaves
    out inside is 0xFF, which check_signed then finds damaged."""
    memory, end, base = bytearray(b"\xff" * MAX_IMAGE), 0, 0
    for number, line in enumerate(Path(path).read_text(encoding="ascii", errors="replace").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            raw = bytes.fromhex(line[1:]) if line.startswith(":") else b""
        except ValueError:
            raw = b""
        if len(raw) < 5 or len(raw) != raw[0] + 5 or sum(raw) & 0xFF:
            raise ValueError(f"line {number} is not Intel HEX, or is damaged")
        count, address, kind = raw[0], int.from_bytes(raw[1:3], "big"), raw[3]
        if kind == 0:
            start = base + address - LOAD_ADDRESS
            if 0 <= start and start + count <= MAX_IMAGE:
                memory[start:start + count] = raw[4:4 + count]
                end = max(end, start + count)
        elif kind == 1:
            break
        elif kind == 2:
            base = int.from_bytes(raw[4:6], "big") << 4
        elif kind == 4:
            base = int.from_bytes(raw[4:6], "big") << 16
    if not end:
        raise ValueError("puts nothing where the gateway's software goes")
    return bytes(memory[:end])


class BleLink:
    """The gateway's SMP service over Bluetooth."""
    DEVICE = "S2I-Gateway"

    def __init__(self, target=None):
        """target: which gateway this job is for, one dict shared by every attempt and restart of the job:
        {"address": its Bluetooth address, as its IDENTITY reports it from 0.3.21 or as first checked here; "version":
        what the room's gateway says it runs over Wi-Fi}. Nothing is written or restarted on any other gateway."""
        from bleak.exc import BleakError
        from smpclient import SMPClient
        from smpclient.exceptions import SMPBadSequence
        from smpclient.transport import SMPTransportDisconnected
        from smpclient.transport.ble import SMPBLETransport, SMPBLETransportException
        self.lost = (OSError, TimeoutError, asyncio.TimeoutError, BleakError, SMPBadSequence, SMPTransportDisconnected, SMPBLETransportException)
        self.client = None   # made in open(), for the one gateway found
        self._make = lambda address: SMPClient(SMPBLETransport(winrt={"use_cached_services": False}), address, timeout_s=10)
        self.target = target if target is not None else {}

    async def _ask(self, request):
        from smpclient.generics import error
        try:
            response = await self.client.request(request)
        except self.lost as lost:
            raise LinkLost(str(lost)) from lost
        if error(response):
            raise Refused(f"The gateway refused: {response}")
        return response

    async def open(self):
        """Every gateway advertises the same name, and connecting by it reached whichever answered first: with two
        switched on, an update, its trial and its restart could go to the other room's gateway (review of 11/23, B-013).

        A gateway that reports its Bluetooth address in its IDENTITY (0.3.21 on) is reached at that address alone,
        whoever else is on the air. One that does not (0.3.20 and before) is reached only when it is the one gateway
        advertising, and only if it runs what the room's gateway says it runs over Wi-Fi; its address is then kept for
        every later attempt and restart of the same job, so a different gateway turning up half way is never used
        (Codex's review of 3009a88). Two gateways on the same version, one of them off the air, cannot be told apart
        this way: the page says to switch the others off."""
        from bleak import BleakScanner
        try:
            found = [d for d in await BleakScanner.discover(timeout=SCAN_S) if (d.name or "") == self.DEVICE]
        except self.lost as lost:
            raise LinkLost(str(lost) or "Bluetooth is not available") from lost
        address = self.target.get("address")
        if not address and not self.target.get("alone"):
            # nothing says which gateway is this room's: only the person can, by switching the others off and saying so
            # on the page (Codex's review of 34a9450)
            raise Refused("This gateway's software cannot say which gateway it is over Bluetooth. Switch off every other "
                          "S²I gateway near this computer and confirm, or update it over USB")
        if address:
            found = [d for d in found if same_address(d.address, address)]
            if not found:
                raise LinkLost("This room's gateway is not on Bluetooth right now")
        elif len(found) > 1:
            raise Refused(f"{len(found)} S²I gateways are on Bluetooth, and the Hub cannot tell which one is this room's. "
                          "Switch the others off for the update, or update this one over USB")
        elif not found:
            raise LinkLost("No gateway found over Bluetooth")
        self.client = self._make(found[0].address)
        try:
            await self.client.connect(connect_timeout_s=30)
        except self.lost as lost:
            raise LinkLost(str(lost) or "Could not reach the gateway by Bluetooth") from lost
        if not address:
            want = self.target.get("version")
            running = next((slot for slot in await self.slots() if slot["slot"] == 0), {})
            if not want or short_version(running.get("version")) != short_version(want):
                raise Refused(f"The gateway on Bluetooth runs {short_version(running.get('version')) or 'something unknown'}, "
                              f"not the {want or 'version'} this room's gateway says it runs over Wi-Fi, so it may be another "
                              "room's. Switch the other gateways off, or update this one over USB")
            self.target["address"] = found[0].address   # this job's gateway from now on

    async def slots(self):
        from smpclient.requests.image_management import ImageStatesRead
        images = (await self._ask(ImageStatesRead())).images
        return [{"slot": s.slot, "version": s.version, "hash": s.hash.hex() if s.hash else None,
                 "confirmed": bool(s.confirmed), "pending": bool(s.pending), "active": bool(s.active)} for s in images]

    async def send(self, data, allow_older, progress):
        from smpclient.exceptions import SMPUploadError
        try:
            async for offset in self.client.upload(data, upgrade=not allow_older, first_timeout_s=90, subsequent_timeout_s=10):
                progress(offset)
        except SMPUploadError as refused:
            raise Refused(f"The gateway refused the image: {refused}") from refused
        except self.lost as lost:
            raise LinkLost(str(lost)) from lost

    async def trial(self, image_hash):
        from smpclient.requests.image_management import ImageStatesWrite
        await self._ask(ImageStatesWrite(hash=bytes.fromhex(image_hash)))

    async def restart(self):
        from smpclient.requests.os_management import ResetWrite
        try:
            await self._ask(ResetWrite())
        except LinkLost:
            pass  # The gateway often goes before its answer arrives.

    async def close(self):
        try:
            await self.client.disconnect()
        except Exception:
            pass  # Closing a link that never opened raises whatever the transport raises, and there is nothing to do.


class SerialLink:
    """MCUboot's recovery mode over the USB cable. It writes the running slot directly, so no working application is
    needed. It lists what it holds, but knows little else: it has no idea what buffer sizes are, so this says."""
    FIND_S, ANSWER_S, FIRST_S, NEXT_S = 6, 4, 60, 10
    LIST_S = 30   # MCUboot hashes both slots to list them: 13 s on 11/2 with an encrypted image in slot 1
    PAYLOAD = 512

    def __init__(self, port):
        from smpclient import SMPClient
        from smpclient.transport.serial import SMPSerialTransport
        from smpclient.transport.serial.encoded import BufferSize
        self.client = SMPClient(SMPSerialTransport(BufferSize(self.PAYLOAD), timeout=1), port, timeout_s=self.ANSWER_S)

    @classmethod
    async def find(cls, ports):
        """The port with a bootloader waiting on it, or None. An application answers these requests too, so only a list
        with nothing running marks the bootloader."""
        from smpclient.requests.image_management import ImageStatesRead
        from smpclient.requests.os_management import MCUMgrParametersRead
        for port in ports:
            link = cls(port)
            try:
                await asyncio.wait_for(link.client.connect(), cls.FIND_S)
                # MCUboot answers this at once, if only to say it does not know it: a port with nothing on it is left
                # before the long wait for a list of slots
                await asyncio.wait_for(link.client.request(MCUMgrParametersRead(), timeout_s=cls.ANSWER_S), cls.ANSWER_S + 1)
                images = (await asyncio.wait_for(link.client.request(ImageStatesRead(), timeout_s=cls.LIST_S), cls.LIST_S + 1)).images
                if not any(image.active for image in images):
                    return link
            except Exception:
                pass  # Whatever a port without a bootloader does, it is simply not the one.
            await link.close()
        return None

    async def send(self, data, progress):
        async for offset in self.client.upload(data, first_timeout_s=self.FIRST_S, subsequent_timeout_s=self.NEXT_S):
            progress(offset)

    async def restart(self):
        from smpclient.requests.os_management import ResetWrite
        try:
            await self.client.request(ResetWrite())
        except (OSError, TimeoutError, asyncio.TimeoutError):
            pass  # The bootloader often goes before its answer arrives.

    async def close(self):
        try:
            await self.client.disconnect()
        except Exception:
            pass


class PracticeLink:
    """The built-in gateway plays the part, with a shortened transfer."""

    def __init__(self, fake, version):
        self.fake = fake
        self.version = version

    async def open(self):
        await asyncio.sleep(SIM_STEP_S)

    async def slots(self):
        return [{"slot": 0, "version": ".".join(map(str, self.fake.version)), "hash": "practice-old", "confirmed": True, "pending": False, "active": True}]

    async def send(self, data, allow_older, progress):
        for offset in range(0, len(data), SIM_CHUNK):
            await asyncio.sleep(SIM_STEP_S)
            progress(min(offset + SIM_CHUNK, len(data)))

    async def trial(self, image_hash):
        pass

    async def restart(self):
        self.task = asyncio.create_task(self.fake.restart(swap_s=SIM_SWAP_S, wifi_s=SIM_WIFI_S, version=version_key(self.version), confirm_after_s=SIM_CONFIRM_S))

    async def close(self):
        pass


class Updater:
    """One update at a time. state is what the page shows."""

    def __init__(self):
        self.state = {"stage": IDLE}
        self.task = None
        self.slot_suspect = False  # a safety test leaves the second slot holding something with a good image's hash

    @property
    def busy(self):
        return self.task is not None and not self.task.done()

    def _set(self, stage, **fields):
        self.state = {**self.state, "stage": stage, **fields}

    def start(self, image, data, gateway, link_factory, allow_older=False):
        # the board it starts on, by its IDENTITY: the one that must come back with the build (Codex's review 9, B-057)
        self.state = {"stage": CHECKING, "name": image["name"], "version": image["version"], "total": len(data), "sent": 0,
                      "error": None, "before": gateway.version, "board": getattr(gateway, "board", None)}
        self.task = asyncio.create_task(self._run(image, data, gateway, link_factory, allow_older))

    def prove(self, name, data, image_hash, gateway, link_factory, at_least_s=0):
        """Offer the gateway something it must not keep, and see that it stays on what it was running. Software that is
        meant to run and fail has to take at_least_s to come back, or the bootloader refused it and it never ran."""
        self.state = {"stage": CHECKING, "name": name, "version": None, "total": len(data), "sent": 0, "error": None, "before": gateway.version, "proof": True}
        self.slot_suspect = True
        self.task = asyncio.create_task(self._prove({"name": name, "version": None, "hash": image_hash}, data, gateway, link_factory, at_least_s))

    async def _attempt(self, image, data, link, allow_older):
        await link.open()
        slots = {slot["slot"]: slot for slot in await link.slots()}
        running = slots.get(0, {})
        if running.get("hash") == image["hash"]:
            raise Refused("The gateway is already running this image")
        if running and not running["confirmed"]:
            raise Refused("The gateway is still trying its last update. Wait for it to finish")
        if self.slot_suspect or slots.get(1, {}).get("hash") != image["hash"]:  # a damaged image keeps its hash
            self._set(SENDING)
            await link.send(data, allow_older, lambda offset: self._set(SENDING, sent=offset))
            self.slot_suspect = bool(self.state.get("proof"))
        self._set(MARKING, sent=len(data))
        await link.trial(image["hash"])
        await link.restart()

    async def _run(self, image, data, gateway, link_factory, allow_older):
        try:
            await self._update(image, data, gateway, link_factory, allow_older)
        except Exception as error:  # Whatever it was, the page must not wait for ever.
            self._set(FAILED, error=str(error) or type(error).__name__)

    async def _deliver(self, image, data, link_factory, allow_older):
        """True once the image is on trial and the gateway is restarting. Otherwise the state says what happened."""
        error = None
        for attempt in range(ATTEMPTS):
            link = link_factory()
            self._set(CONNECTING, attempt=attempt + 1)
            try:
                await self._attempt(image, data, link, allow_older)
                return True
            except Refused as refused:
                self._set(FAILED, error=str(refused))
                return False
            except LinkLost as lost:
                error = str(lost) or "Bluetooth dropped"
                await asyncio.sleep(RETRY_S * (attempt + 1))
            finally:
                await link.close()
        self._set(FAILED, error=f"{error}. The gateway is still running its old software.")
        return False

    # Which start of the gateway, and which build, it was on before anything was sent: taken once sending was over, a
    # gateway that restarted as the last of it came in was on its new start already, and its restart was never seen
    # (review of 11/23, B-148)

    async def _update(self, image, data, gateway, link_factory, allow_older):
        before = (gateway.boot_id, gateway.build_id)
        if await self._deliver(image, data, link_factory, allow_older):
            await self._await_return(image, gateway, link_factory, before)

    async def _prove(self, image, data, gateway, link_factory, at_least_s):
        try:
            before = (gateway.boot_id, gateway.build_id)
            if await self._deliver(image, data, link_factory, True):
                await self._await_refusal(gateway, link_factory, at_least_s, before)
        except Exception as error:
            self._set(FAILED, error=str(error) or type(error).__name__)

    @staticmethod
    async def _restart_again(link_factory):
        """The restart can be lost along with the link, and the image would then wait for whenever the gateway next restarts."""
        link = link_factory()
        try:
            await link.open()
            await link.restart()
        except (LinkLost, Refused):
            pass
        finally:
            await link.close()

    async def _await_refusal(self, gateway, link_factory, at_least_s, before=None):
        """Back on the same build and confirmed. If something else confirms itself, the test has failed. If something else
        is running unconfirmed, it is on trial, and a restart must bring the old software back."""
        self._set(RESTARTING)
        boot, build = before or (gateway.boot_id, gateway.build_id)
        for poll in range(int(RETURN_S / POLL_S)):
            await asyncio.sleep(POLL_S)
            if gateway.boot_id == boot:
                if poll == int(NUDGE_S / POLL_S) and gateway.connected:
                    await self._restart_again(link_factory)
                continue
            if gateway.version is None:
                continue
            if gateway.build_id != build:
                if gateway.confirmed:
                    self._set(FAILED, error=f"The gateway kept {gateway.version}. It should not have.")
                    return
            elif gateway.confirmed:
                if poll * POLL_S < at_least_s:
                    self._set(FAILED, error="The bootloader turned it down, so it never ran. Nothing was tested.")
                else:
                    self._set(DONE)
                return
        stuck = gateway.connected and gateway.boot_id == boot
        self._set(FAILED, error="The gateway did not restart, and the test image is still waiting for its next restart." if stuck
                  else "The gateway has not come back. Check that it has power.")

    async def _await_return(self, image, gateway, link_factory, before=None):
        """Back on the new version and confirmed. Still up on the old boot after NUDGE_S, it never got the restart, which
        is told again, as the refusal tests do: it was not, and the image waited for whatever restarted the gateway
        next, a power blip at night, costing minutes of radar (fifth review, 11/21)."""
        self._set(RESTARTING)
        boot, build = before or (gateway.boot_id, gateway.build_id)
        reinstall = self.state["before"] == image["version"]  # only the build can tell these apart
        for poll in range(int(RETURN_S / POLL_S)):
            await asyncio.sleep(POLL_S)
            if gateway.boot_id == boot:
                if poll == int(NUDGE_S / POLL_S) and gateway.connected:
                    await self._restart_again(link_factory)
                continue
            if gateway.version is None:
                continue
            board = self.state.get("board")
            if board is not None and getattr(gateway, "board", None) is None:
                continue   # which board this is comes with its IDENTITY, just after
            if board is not None and gateway.board != board:
                self._set(FAILED, error="Another gateway answered on this link, so whether the update took is not known. "
                                        "Connect the gateway that was updated.")
                return
            if gateway.version != image["version"]:
                self._set(FAILED, error=f"The gateway went back to {gateway.version}.")
                return
            if not same_build(image, gateway.version, gateway.build_id) or (reinstall and not image.get("build_id")
                                                                             and gateway.build_id == build):
                self._set(FAILED, error=f"The gateway runs {gateway.version}, but not the build sent: it went back to the one it had.")
                return
            if gateway.confirmed:
                # a build with no build id is known only by its version: said so, not called checked (Codex's review 9)
                self._set(DONE, unchecked=None if image.get("build_id") else
                          f"The gateway runs {gateway.version}. This build has no build id, so which build it runs could not be checked.")
                return
        if gateway.connected and gateway.boot_id == boot:
            self._set(FAILED, error="The gateway did not restart, so it still runs its old software; the new one waits for its next "
                                    "restart. Press its RESET button, or update again.")
        else:
            self._set(FAILED, error="The gateway has not come back, so the result is unknown. Check its power and Wi-Fi.")
