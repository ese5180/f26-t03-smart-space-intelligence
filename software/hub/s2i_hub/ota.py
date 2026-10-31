"""Update the gateway's software from this computer over Bluetooth, without a phone.

This side has little to get wrong. The gateway keeps running its old software until a whole image has arrived, MCUboot
only starts images signed with the team's key, and a new image runs on trial until it confirms itself, or the next
restart brings the old one back. So the Hub checks a file, sends it, asks for a trial and restarts. It never confirms
an image, because that would remove the way back."""
import asyncio
import hashlib
from pathlib import Path
import struct

MAGIC = 0x96F3B83D
HEADER = struct.Struct("<IIHHIIBBHI4x")
TLV_INFO = 0x6907
TLV_PROTECTED = 0x6908
TLV_SHA256, TLV_KEY_HASH, TLV_ECDSA = 0x10, 0x01, 0x22
TEAM_KEY_HASH = "9390542ee39fff617adc66819c2009d6734be1aefe0694372cd30466e88fb544"
LOAD_ADDRESS = 0x20000
MAX_IMAGE = 0xD0000 - 0x9F0
IMAGE_GLOB = "*/zephyr.signed.bin"
ATTEMPTS = 4
RETRY_S = 3
RETURN_S = 360           # swap 90 s, watchdog on a hung image 180 s, swap back 90 s; past that the outcome is unknown
POLL_S = 1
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


def read_image(path):
    """What a signed image says about itself. problem is None only for a file this gateway could run."""
    path = Path(path)
    data = path.read_bytes()
    image = {"file": str(path), "name": path.parent.name, "bytes": len(data), "version": None, "hash": None,
             "sha256": hashlib.sha256(data).hexdigest(), "problem": None}
    try:
        magic, load, header_size, protected, size, _, major, minor, revision, _ = HEADER.unpack_from(data)
        if magic != MAGIC:
            raise ValueError("This is not a signed image")
        image["version"] = f"{major}.{minor}.{revision}"
        end = header_size + size + protected
        tlvs = _tlvs(data, header_size + size)
        if load != LOAD_ADDRESS or len(data) > MAX_IMAGE:
            raise ValueError("This image is not for this gateway")
        if TLV_SHA256 not in tlvs or TLV_ECDSA not in tlvs:
            raise ValueError("The file is not signed")
        image["hash"] = tlvs[TLV_SHA256].hex()
        if hashlib.sha256(data[:end]).hexdigest() != image["hash"]:
            raise ValueError("The file is damaged")
        if tlvs.get(TLV_KEY_HASH, b"").hex() != TEAM_KEY_HASH:
            raise ValueError("This image was not signed with the team's key")
    except (ValueError, struct.error) as error:
        image["problem"] = str(error) if isinstance(error, ValueError) and not isinstance(error, struct.error) else "The file is damaged"
    return image


def list_images(folders):
    found = [read_image(path) for folder in folders if Path(folder).is_dir() for path in sorted(Path(folder).glob(IMAGE_GLOB))]
    return sorted(found, key=lambda image: (version_key(image["version"]) if image["version"] else (), image["name"]), reverse=True)


def version_key(text):
    return tuple(int(part) for part in text.split("."))


class BleLink:
    """The gateway's SMP service over Bluetooth."""
    DEVICE = "S2I-Gateway"

    def __init__(self):
        from bleak.exc import BleakError
        from smpclient import SMPClient
        from smpclient.exceptions import SMPBadSequence
        from smpclient.transport import SMPTransportDisconnected
        from smpclient.transport.ble import SMPBLETransport, SMPBLETransportException
        self.lost = (OSError, TimeoutError, asyncio.TimeoutError, BleakError, SMPBadSequence, SMPTransportDisconnected, SMPBLETransportException)
        self.client = SMPClient(SMPBLETransport(winrt={"use_cached_services": False}), self.DEVICE, timeout_s=10)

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
        try:
            await self.client.connect(connect_timeout_s=30)
        except self.lost as lost:
            raise LinkLost(str(lost) or "Could not reach the gateway by Bluetooth") from lost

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
        except self.lost:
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

    @property
    def busy(self):
        return self.task is not None and not self.task.done()

    def _set(self, stage, **fields):
        self.state = {**self.state, "stage": stage, **fields}

    def start(self, image, data, gateway, link_factory, allow_older=False):
        self.state = {"stage": CHECKING, "name": image["name"], "version": image["version"], "total": len(data), "sent": 0, "error": None, "before": gateway.version}
        self.task = asyncio.create_task(self._run(image, data, gateway, link_factory, allow_older))

    async def _attempt(self, image, data, link, allow_older):
        await link.open()
        slots = {slot["slot"]: slot for slot in await link.slots()}
        running = slots.get(0, {})
        if running.get("hash") == image["hash"]:
            raise Refused("The gateway is already running this image")
        if running and not running["confirmed"]:
            raise Refused("The gateway is still trying its last update. Wait for it to finish")
        if slots.get(1, {}).get("hash") != image["hash"]:
            self._set(SENDING)
            await link.send(data, allow_older, lambda offset: self._set(SENDING, sent=offset))
        self._set(MARKING, sent=len(data))
        await link.trial(image["hash"])
        await link.restart()

    async def _run(self, image, data, gateway, link_factory, allow_older):
        try:
            await self._update(image, data, gateway, link_factory, allow_older)
        except Exception as error:  # Whatever it was, the page must not wait for ever.
            self._set(FAILED, error=str(error) or type(error).__name__)

    async def _update(self, image, data, gateway, link_factory, allow_older):
        error = None
        for attempt in range(ATTEMPTS):
            link = link_factory()
            self._set(CONNECTING, attempt=attempt + 1)
            try:
                await self._attempt(image, data, link, allow_older)
                error = None
                break
            except Refused as refused:
                self._set(FAILED, error=str(refused))
                return
            except LinkLost as lost:
                error = str(lost) or "Bluetooth dropped"
                await asyncio.sleep(RETRY_S * (attempt + 1))
            finally:
                await link.close()
        if error:
            self._set(FAILED, error=f"{error}. The gateway is still running its old software.")
            return
        await self._await_return(image, gateway)

    async def _await_return(self, image, gateway):
        self._set(RESTARTING)
        boot, build = gateway.boot_id, gateway.build_id
        reinstall = self.state["before"] == image["version"]  # only the build can tell these apart
        for _ in range(int(RETURN_S / POLL_S)):
            await asyncio.sleep(POLL_S)
            if gateway.boot_id == boot or gateway.version is None:
                continue
            if gateway.version != image["version"] or (reinstall and gateway.build_id == build):
                self._set(FAILED, error=f"The gateway went back to {gateway.version}.")
                return
            if gateway.confirmed:
                self._set(DONE)
                return
        self._set(FAILED, error="The gateway has not come back, so the result is unknown. Check its power and Wi-Fi.")
