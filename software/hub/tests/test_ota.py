"""Signed image checks and the update flow, against a stand-in for the gateway's update service."""
import asyncio
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import ota
from s2i_hub.ota import LinkLost, Refused, Updater, list_images, read_image

BODY = bytes(range(256)) * 8


def signed(version=(0, 2, 2), key=ota.TEAM_KEY_HASH, load=ota.LOAD_ADDRESS, magic=ota.MAGIC, body=BODY, encrypted=False):
    header = ota.HEADER.pack(magic, load, 32, 0, len(body), 0x100 | (0x04 if encrypted else 0), *version[:2], version[2], 0)
    digest = hashlib.sha256(header + body).digest()
    entries = b"".join(struct.pack("<BxH", kind, len(value)) + value for kind, value in (
        (ota.TLV_SHA256, digest), (ota.TLV_KEY_HASH, bytes.fromhex(key)), (ota.TLV_ECDSA, bytes(71))))
    if encrypted:  # the hash stays that of the plain code
        body = bytes(byte ^ 0x5A for byte in body)
    return header + body + struct.pack("<HH", ota.TLV_INFO, len(entries) + 4) + entries


class Images(unittest.TestCase):
    def check(self, data, listed=None):
        """listed: the SHA-256 the build's manifest lists for the file, if it has one (True: the file's own)."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "zephyr.signed.bin")
            path.write_bytes(data)
            if listed is not None:
                sha = hashlib.sha256(data).hexdigest() if listed is True else listed
                Path(folder, ota.MANIFEST_FILE).write_text(json.dumps({"files": {path.name: sha}}), encoding="utf-8")
            return read_image(path)

    def test_a_good_image_is_described(self):
        image = self.check(signed())
        self.assertIsNone(image["problem"])
        self.assertEqual(image["version"], "0.2.2")
        self.assertEqual(image["bytes"], len(signed()))

    def test_bad_files_are_refused_with_a_plain_reason(self):
        good = signed()
        damaged = good[:100] + b"\xff" + good[101:]
        cases = {"damaged": damaged, "cut short": good[:-30], "not an image": b"hello" * 40, "empty": b"",
                 "foreign key": signed(key="00" * 32), "wrong address": signed(load=0x1000), "wrong magic": signed(magic=1)}
        for name, data in cases.items():
            self.assertIsNotNone(self.check(data)["problem"], name)

    def test_an_encrypted_image_is_accepted_without_reading_its_code(self):
        data = signed(encrypted=True)
        image = self.check(data, listed=True)
        self.assertIsNone(image["problem"])
        self.assertNotEqual(hashlib.sha256(data[:32 + len(BODY)]).hexdigest(), image["hash"])  # what it carries is not what was hashed
        self.assertIsNotNone(self.check(signed(encrypted=True, key="00" * 32), listed=True)["problem"])

    def test_an_encrypted_image_is_told_by_its_builds_manifest(self):
        """Review C3-19, B-118: a damaged encrypted image was offered as sound, its hash being of the plain code."""
        data = signed(encrypted=True)
        self.assertEqual(self.check(data, listed="0" * 64)["problem"], "The file is damaged: it is not the file its build made")
        self.assertEqual(self.check(data)["problem"],
                         "This encrypted image cannot be checked: its build's manifest does not list it")
        self.assertIsNone(self.check(signed())["problem"], "a plain image is told by its own hash, manifest or not")

    def test_a_manifest_of_the_wrong_shape_is_that_images_problem(self):
        """Review P2R, B-118: files as a list, a string or a number threw, and no image at all was listed; a
        hash in capitals was taken for the file and its build id dropped."""
        with tempfile.TemporaryDirectory() as folder:
            good, odd = Path(folder, "0.3.1"), Path(folder, "0.3.2")
            good.mkdir()
            odd.mkdir()
            data = signed((0, 3, 1), encrypted=True)
            Path(good, "zephyr.signed.encrypted.bin").write_bytes(data)
            Path(good, ota.MANIFEST_FILE).write_text(json.dumps({"build_id": "AB" * 10, "files": {
                "zephyr.signed.encrypted.bin": hashlib.sha256(data).hexdigest().upper()}}), encoding="utf-8")
            Path(odd, "zephyr.signed.encrypted.bin").write_bytes(signed((0, 3, 2), encrypted=True))
            Path(odd, "zephyr.signed.bin").write_bytes(signed((0, 3, 2)))
            for files in (["zephyr.signed.encrypted.bin"], "x", 3):
                Path(odd, ota.MANIFEST_FILE).write_text(json.dumps({"files": files}), encoding="utf-8")
                ota._READ.clear()
                found = {image["version"]: image for image in list_images([folder])}
                self.assertEqual(found["0.3.1"]["problem"], None, files)
                self.assertEqual(found["0.3.1"]["build_id"], "ab" * 10, "its build id, the hash in capitals")
                self.assertEqual(found["0.3.2"]["problem"],
                                 "This encrypted image cannot be checked: its build's manifest cannot be read", files)
            plain = read_image(Path(odd, "zephyr.signed.bin"))
            self.assertIsNone(plain["problem"], "a plain image does not need the manifest")
            self.assertIsNone(plain["build_id"])

    def test_an_image_for_the_layout_before_0_3_0_is_refused(self):
        self.assertEqual(self.check(signed(load=0x20000))["problem"], "This image is not for this gateway")

    def test_a_build_with_both_files_is_listed_once_by_its_encrypted_one(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "0.3.1").mkdir()
            Path(folder, "0.3.1", "zephyr.signed.bin").write_bytes(signed((0, 3, 1)))
            Path(folder, "0.3.1", "zephyr.signed.encrypted.bin").write_bytes(signed((0, 3, 1), encrypted=True))
            Path(folder, "0.3.0").mkdir()
            Path(folder, "0.3.0", "zephyr.signed.bin").write_bytes(signed((0, 3, 0)))
            listed = [Path(image["file"]).name for image in list_images([folder])]
        self.assertEqual(listed, ["zephyr.signed.encrypted.bin", "zephyr.signed.bin"])

    def test_a_key_this_computer_trusts_is_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "zephyr.signed.bin")
            path.write_bytes(signed(key="11" * 32))
            self.assertIsNotNone(read_image(path)["problem"])
            self.assertIsNone(read_image(path, (ota.TEAM_KEY_HASH, "11" * 32))["problem"])

    def test_a_folder_of_releases_is_listed_newest_first(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, version in (("old", (0, 2, 9)), ("new", (0, 2, 10))):
                Path(folder, name).mkdir()
                Path(folder, name, "zephyr.signed.bin").write_bytes(signed(version))
            self.assertEqual([image["name"] for image in list_images([folder])], ["new", "old"])


class Bootloader(unittest.IsolatedAsyncioTestCase):
    async def test_a_bootloader_slow_to_list_its_slots_is_still_found(self):
        """11/2: with an encrypted image in slot 1, MCUboot took 13 s to list the slots, and the Hub gave up after 4."""
        asked = {}
        with mock.patch.object(ota.SerialLink, "__init__", self.made(asked)):
            link = await ota.SerialLink.find(["COM9"])
        self.assertIsNotNone(link)
        self.assertGreaterEqual(asked[("COM9", "ImageStatesRead")], 20)

    async def test_a_port_that_answers_nothing_is_passed_over_quickly(self):
        """COM10 is the network core's and silent: waiting 30 s for slots it will never list made recovery 34 s slower."""
        asked = {}
        with mock.patch.object(ota.SerialLink, "__init__", self.made(asked, silent="COM10")):
            link = await ota.SerialLink.find(["COM10", "COM9"])
        self.assertEqual(link.client.port, "COM9")
        self.assertEqual([name for port, name in asked if port == "COM10"], ["MCUMgrParametersRead"])
        self.assertLessEqual(asked[("COM10", "MCUMgrParametersRead")], 5)

    @staticmethod
    def made(asked, silent=None):
        """Stands in for SMP over a serial port, as MCUboot's recovery mode answers it."""
        class Client:
            def __init__(self, port):
                self.port = port

            async def connect(self):
                pass

            async def disconnect(self):
                pass

            async def request(self, request, timeout_s=None):
                asked[(self.port, type(request).__name__)] = timeout_s
                if self.port == silent:
                    raise TimeoutError("nothing on this port")
                return SimpleNamespace(images=[SimpleNamespace(active=None)])

        def init(link, port):
            link.client = Client(port)
        return init


class Gateway:
    build_id = "old"
    version = "0.2.1"
    confirmed = True
    connected = False
    boot_id = 1


class Link:
    """Scripted like the real service: state in the gateway survives a dropped link."""
    shared = None

    def __init__(self, drop_at=None, running="old", confirmed=True):
        self.log = []
        self.drop_at = drop_at
        self.running = running
        self.confirmed = confirmed
        self.slot1 = None
        self.sent_upto = 0

    def __call__(self):
        return self

    async def open(self):
        self.log.append("open")

    async def slots(self):
        slots = [{"slot": 0, "version": "0.2.1", "hash": self.running, "confirmed": self.confirmed, "pending": False, "active": True}]
        if self.slot1:
            slots.append({"slot": 1, "version": "0.2.2", "hash": self.slot1, "confirmed": False, "pending": False, "active": False})
        return slots

    async def send(self, data, allow_older, progress):
        while self.sent_upto < len(data):
            self.sent_upto += 256
            if self.drop_at and self.sent_upto >= self.drop_at:
                self.drop_at = None
                raise LinkLost("dropped")
            progress(min(self.sent_upto, len(data)))
        self.slot1 = read_image_hash(data)

    async def trial(self, image_hash):
        self.log.append("trial")

    async def restart(self):
        self.log.append("restart")

    async def close(self):
        self.log.append("close")


def read_image_hash(data):
    return hashlib.sha256(data[:len(BODY) + 32]).hexdigest()


class Proof(unittest.IsolatedAsyncioTestCase):
    """Things the gateway must not keep. Here the test passes when it stays on what it was running."""

    async def prove(self, link, after=None, gateway=None):
        updater = Updater()
        gateway = gateway or Gateway()
        with mock.patch.object(ota, "RETRY_S", 0), mock.patch.object(ota, "POLL_S", .01), mock.patch.object(ota, "RETURN_S", .3):
            updater.prove("Damaged 0.2.2", ota.damaged(signed()), read_image_hash(signed()), gateway, link)
            await asyncio.sleep(.03)
            for step in after or ():
                step(gateway)
                await asyncio.sleep(.03)
            await updater.task
        return updater.state, gateway

    def back_on_the_same_build(self, gateway):
        gateway.boot_id = 2

    async def test_a_gateway_that_comes_back_unchanged_has_refused_it(self):
        state, _ = await self.prove(Link(), [self.back_on_the_same_build])
        self.assertEqual(state["stage"], ota.DONE)
        self.assertTrue(state["proof"])

    async def test_it_goes_even_if_the_slot_already_holds_that_hash(self):
        link = Link()
        link.slot1 = read_image_hash(signed())
        await self.prove(link, [self.back_on_the_same_build])
        self.assertEqual(link.sent_upto >= len(signed()), True)

    async def test_a_gateway_that_keeps_it_has_failed(self):
        def kept(gateway):
            gateway.boot_id, gateway.build_id, gateway.version, gateway.confirmed = 2, "new", "0.2.2", True
        state, _ = await self.prove(Link(), [kept])
        self.assertEqual(state["stage"], ota.FAILED)
        self.assertIn("0.2.2", state["error"])

    async def test_software_on_trial_must_go_back_at_its_next_restart(self):
        def on_trial(gateway):
            gateway.boot_id, gateway.build_id, gateway.version, gateway.confirmed = 2, "new", "0.2.4", False

        def went_back(gateway):
            gateway.boot_id, gateway.build_id, gateway.version, gateway.confirmed = 3, "old", "0.2.1", True
        state, _ = await self.prove(Link(), [on_trial, went_back])
        self.assertEqual(state["stage"], ota.DONE)

    async def test_an_upload_that_fails_has_proved_nothing(self):
        """The gateway does not check signatures or hashes while an image arrives, so this is a fault, not a refusal."""
        class Failing(Link):
            async def send(self, data, allow_older, progress):
                raise Refused("flash write failed")
        state, _ = await self.prove(Failing())
        self.assertEqual(state["stage"], ota.FAILED)
        self.assertIn("flash", state["error"])

    async def test_something_meant_to_run_that_comes_straight_back_never_ran(self):
        updater, gateway = Updater(), Gateway()
        with mock.patch.object(ota, "RETRY_S", 0), mock.patch.object(ota, "POLL_S", .01), mock.patch.object(ota, "RETURN_S", .3):
            updater.prove("Faulty", signed(), read_image_hash(signed()), gateway, Link, at_least_s=.2)
            await asyncio.sleep(.03)
            self.back_on_the_same_build(gateway)
            await updater.task
        self.assertEqual(updater.state["stage"], ota.FAILED)
        self.assertIn("never ran", updater.state["error"])

    async def test_a_gateway_that_never_restarted_is_told_again_and_reported(self):
        made = []

        def link():
            made.append(Link())
            return made[-1]
        gateway = Gateway()
        gateway.connected = True
        updater = Updater()
        with mock.patch.object(ota, "RETRY_S", 0), mock.patch.object(ota, "POLL_S", .01), mock.patch.object(ota, "RETURN_S", .3), mock.patch.object(ota, "NUDGE_S", .05):
            updater.prove("Damaged", ota.damaged(signed()), read_image_hash(signed()), gateway, link)
            await updater.task
        self.assertEqual(len(made), 2)
        self.assertIn("did not restart", updater.state["error"])

    async def test_an_update_whose_restart_was_lost_is_told_again_and_says_so(self):
        """Fifth review, 11/21: the restart was never sent again, and the image waited for the next unrelated reset."""
        made = []

        def link():
            made.append(Link())
            return made[-1]
        gateway = Gateway()
        gateway.connected = True
        updater = Updater()
        with mock.patch.object(ota, "RETRY_S", 0), mock.patch.object(ota, "POLL_S", .01), mock.patch.object(ota, "RETURN_S", .3), mock.patch.object(ota, "NUDGE_S", .05):
            updater.start({"name": "0.2.2", "version": "0.2.2", "hash": read_image_hash(signed())}, signed(), gateway, link)
            await updater.task
        self.assertEqual(len(made), 2, "the restart told again")
        self.assertIn("did not restart", updater.state["error"])

    async def test_an_update_and_a_test_say_whose_gateway_they_are(self):
        """B-178: Gateway 2's update showed on Gateway 1's page as "Updated to 0.3.29"."""
        gateway = Gateway()
        gateway.id, gateway.connected = "gw-2", True
        for start in (lambda u: u.start({"name": "0.2.2", "version": "0.2.2", "hash": read_image_hash(signed())}, signed(),
                                        gateway, Link),
                      lambda u: u.prove("Damaged", ota.damaged(signed()), read_image_hash(signed()), gateway, Link)):
            updater = Updater()
            start(updater)
            self.assertEqual(updater.state["gateway"], "gw-2")
            updater.task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await updater.task

    async def test_the_next_update_does_not_trust_what_a_test_left_in_the_slot(self):
        updater, gateway = Updater(), Gateway()
        link = Link()
        link.slot1 = read_image_hash(signed())
        with mock.patch.object(ota, "RETRY_S", 0), mock.patch.object(ota, "POLL_S", .01), mock.patch.object(ota, "RETURN_S", .1):
            updater.prove("Damaged", ota.damaged(signed()), read_image_hash(signed()), gateway, lambda: link)
            await updater.task
            link.sent_upto = 0
            updater.start({"name": "0.2.2", "version": "0.2.2", "hash": read_image_hash(signed())}, signed(), gateway, lambda: link)
            await updater.task
        self.assertGreaterEqual(link.sent_upto, len(signed()))
        self.assertFalse(updater.slot_suspect)

    async def test_a_gateway_that_never_returns_is_not_a_pass(self):
        state, _ = await self.prove(Link())
        self.assertEqual(state["stage"], ota.FAILED)

    def test_damage_leaves_the_hash_it_carries_alone(self):
        self.assertEqual(ota.image_hash(ota.damaged(signed())), ota.image_hash(signed()))
        self.assertNotEqual(ota.damaged(signed()), signed())


class Flow(unittest.IsolatedAsyncioTestCase):
    def image(self):
        return {"name": "0.2.2", "version": "0.2.2", "hash": read_image_hash(signed())}

    async def run_update(self, link, gateway=None, after=None):
        updater = Updater()
        gateway = gateway or Gateway()
        with mock.patch.object(ota, "RETRY_S", 0), mock.patch.object(ota, "POLL_S", .01), mock.patch.object(ota, "RETURN_S", .3):
            updater.start(self.image(), signed(), gateway, link)
            if after:
                await asyncio.sleep(.02)
                after(gateway)
            await updater.task
        return updater.state

    def came_back(self, version, confirmed=True):
        def apply(gateway):
            gateway.boot_id, gateway.version, gateway.confirmed = 2, version, confirmed
        return apply

    async def test_a_full_update_sends_tries_and_confirms_by_itself(self):
        link = Link()
        state = await self.run_update(link, after=self.came_back("0.2.2"))
        self.assertEqual(state["stage"], ota.DONE)
        self.assertEqual(link.log[-3:], ["trial", "restart", "close"])
        self.assertEqual(state["sent"], state["total"])

    async def test_a_dropped_link_resumes_and_finishes(self):
        link = Link(drop_at=512)
        state = await self.run_update(link, after=self.came_back("0.2.2"))
        self.assertEqual(state["stage"], ota.DONE)
        self.assertEqual(link.log.count("open"), 2)

    async def test_a_link_that_never_holds_leaves_the_old_software(self):
        class Never(Link):
            async def open(self):
                raise LinkLost("Could not reach the gateway")
        state = await self.run_update(Never())
        self.assertEqual(state["stage"], ota.FAILED)
        self.assertIn("still running its old software", state["error"])

    async def test_an_image_already_running_is_refused(self):
        state = await self.run_update(Link(running=self.image()["hash"]))
        self.assertEqual(state["stage"], ota.FAILED)
        self.assertIn("already running", state["error"])

    async def test_an_unfinished_trial_is_left_alone(self):
        state = await self.run_update(Link(confirmed=False))
        self.assertEqual(state["stage"], ota.FAILED)
        self.assertIn("still trying", state["error"])

    async def test_a_gateway_that_rolled_back_is_reported(self):
        state = await self.run_update(Link(), after=self.came_back("0.2.1"))
        self.assertEqual(state["stage"], ota.FAILED)
        self.assertIn("went back", state["error"])

    async def test_a_gateway_that_never_returns_is_unknown_not_failed_silently(self):
        state = await self.run_update(Link())
        self.assertIn("unknown", state["error"])

    async def test_an_unexpected_failure_reaches_the_page(self):
        def broken():
            raise ImportError("no Bluetooth library")
        updater = Updater()
        updater.start(self.image(), signed(), Gateway(), broken)
        await updater.task
        self.assertEqual(updater.state["stage"], ota.FAILED)
        self.assertIn("no Bluetooth library", updater.state["error"])

    async def test_reinstalling_a_version_is_proved_by_the_build(self):
        def rebuilt(gateway):
            self.came_back("0.2.2")(gateway)
            gateway.build_id = "new"

        def on_this_version():
            gateway = Gateway()
            gateway.version = "0.2.2"
            return gateway

        self.assertEqual((await self.run_update(Link(), on_this_version(), self.came_back("0.2.2")))["stage"], ota.FAILED)
        self.assertEqual((await self.run_update(Link(), on_this_version(), rebuilt))["stage"], ota.DONE)

    async def test_a_refusal_is_not_retried(self):
        class Rude(Link):
            async def send(self, data, allow_older, progress):
                raise Refused("The gateway refused the image")
        link = Rude()
        state = await self.run_update(link)
        self.assertEqual(state["stage"], ota.FAILED)
        self.assertEqual(link.log.count("open"), 1)


if __name__ == "__main__":
    unittest.main()
