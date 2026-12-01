"""Building and the safety tests, with the SDK's tools and the gateway stood in for."""
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import gateway_wifi, ota, workshop
from s2i_hub.gateway_wifi import GatewayWifi, Network, PracticeShell
from tests.test_ota import Gateway, Link, read_image_hash, signed

VERSION = "VERSION_MAJOR = 0\nVERSION_MINOR = 2\nPATCHLEVEL = 7\nVERSION_TWEAK = 0\nEXTRAVERSION =\n"
EXPECT = {"board": "gateway:F4CE36001658", "serial": "F4CE36001658", "jlink": "1050764645"}   # as Hub.start_software


class Live(Gateway):
    kind = "gateway"
    connected = True
    version = "0.2.7"
    build_id = "0.2.7-build"   # as its manifest keeps it (build): what it runs, said by its GATEWAY_INFO
    boot_key = ota.TEAM_KEY_HASH   # 0.3.21 on: the team's key started what it runs (BOOT_KEY)


def source_tree(folder):
    gateway = folder / "firmware" / "gateway"
    (gateway / "src").mkdir(parents=True)
    (gateway / "build-old").mkdir()
    (folder / "firmware" / "common").mkdir()
    (gateway / "VERSION").write_text(VERSION)
    (gateway / "g2.conf").write_text('CONFIG_MEMFAULT_NCS_FW_VERSION="0.2.7"\n')
    (gateway / "src" / "main.c").write_text("int main(void) { return 0; }\n")
    (gateway / "build-old" / "junk").write_text("left over")
    (folder / "firmware" / "common" / "s2i_ble.h").write_text("#define S2I 1\n")


def to_hex(data, address=ota.LOAD_ADDRESS):
    """Intel HEX putting data at address, as the build's .hex files do."""
    lines, base = [], None

    def record(kind, at, payload):
        raw = bytes([len(payload)]) + at.to_bytes(2, "big") + bytes([kind]) + payload
        return ":" + (raw + bytes([-sum(raw) & 0xFF])).hex().upper()

    for offset in range(0, len(data), 16):
        here = address + offset
        if here >> 16 != base:
            base = here >> 16
            lines.append(record(4, 0, base.to_bytes(2, "big")))
        lines.append(record(0, here & 0xFFFF, data[offset:offset + 16]))
    lines.append(record(1, 0, b""))
    return "\n".join(lines) + "\n"


def build(folder, version, key=ota.TEAM_KEY_HASH, whole=False, plain=True, encrypted=False):
    """A build's folder as the Hub makes it: the signed image, its .hex, and for a new board the bootloader and radio."""
    folder.mkdir(parents=True, exist_ok=True)
    data = signed(version, key=key, encrypted=encrypted)
    if plain:
        (folder / "zephyr.signed.bin").write_bytes(signed(version, key=key))
    if encrypted:
        (folder / "zephyr.signed.encrypted.bin").write_bytes(data)
    (folder / "zephyr.signed.hex").write_text(to_hex(data))
    if whole:
        for name in ("boot.hex", "radio.hex"):
            (folder / name).write_text(to_hex(bytes(32), 0))
    manifest(folder, version)


def manifest(folder, version):
    """The build's list of what it made, as the Hub writes it when it builds (workshop._build_blocking), with a build id
    named for its version and signer, as a gateway running it reports it."""
    import hashlib
    files = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.iterdir()
             if path.is_file() and path.name != workshop.MANIFEST_FILE}
    name = ".".join(map(str, version))
    (folder / workshop.MANIFEST_FILE).write_text(json.dumps({"version": name, "files": files, "build_id": f"{name}-build"}))


class FakeTools:
    def __init__(self, folder):
        self.sdk = folder
        self.python, self.nrfutil, self.imgtool = folder / "python", folder / "nrfutil", folder / "imgtool.py"

    def environment(self):
        return {}


class Bench(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.private, self.images, self.data = self.root / "private", self.root / "releases", self.root / "hub"
        self.private.mkdir()
        self.images.mkdir()
        self.data.mkdir()
        self.tree = self.root / "repo"
        source_tree(self.tree)
        self.commands = []
        self.done = []

    def image(self, version, **options):
        build(self.images / ".".join(map(str, version)), version, **options)

    def workshop(self, tools=True, run=None, test_images=None):
        made = workshop.Workshop([self.images], test_images, self.private, self.data, self.tree, tools=lambda: FakeTools(self.root) if tools else None,
                                 run=run or self.ran, on_done=lambda job, result: self.done.append((job, result)))
        return made

    def ran(self, command, env, cwd, line):
        self.commands.append([str(part) for part in command])
        return 0

    async def finish(self, bench, job, gateway=None, updater=None, link=Link, wifi=None, **options):
        if job in ("install", "recover", "report", "crash"):
            # who the gateway is: its board and its J-Link (B-029); New board, the board the person chose (P3BW)
            options.setdefault("expect", {**EXPECT, "chosen": EXPECT["jlink"]} if options.get("whole") else EXPECT)
        reason = bench.begin(job, gateway or Live(), updater or ota.Updater(), link, wifi, **options)
        self.assertIsNone(reason)
        await bench.task
        return bench.results[job]


class Versions(Bench):
    def test_a_new_build_goes_past_the_source(self):
        self.assertEqual(workshop.next_version(self.tree, []), "0.2.8")

    def test_a_new_build_goes_past_what_is_already_built(self):
        self.assertEqual(workshop.next_version(self.tree, [{"version": "0.2.12"}, {"version": "0.2.9"}]), "0.2.13")

    def test_the_copy_carries_the_version_and_the_repository_keeps_its_own(self):
        stage = self.root / "stage"
        workshop.stage_source(self.tree, stage, "0.2.9")
        self.assertIn("PATCHLEVEL = 9", (stage / "VERSION").read_text())
        self.assertIn('"0.2.9"', (stage / "g2.conf").read_text())
        self.assertIn("PATCHLEVEL = 7", (self.tree / "firmware/gateway/VERSION").read_text())

    def test_old_build_folders_do_not_come_along(self):
        stage = self.root / "stage"
        workshop.stage_source(self.tree, stage, "0.2.9")
        self.assertFalse((stage / "build-old").exists())
        self.assertTrue((stage / "shared-interface" / "s2i_ble.h").exists())

    def test_a_file_deleted_from_the_repository_goes_from_the_copy(self):
        stage = self.root / "stage"
        extra = self.tree / "firmware/gateway/src/old.c"
        extra.write_text("int gone;")
        workshop.stage_source(self.tree, stage, "0.2.9")
        extra.unlink()
        workshop.stage_source(self.tree, stage, "0.2.9")
        self.assertFalse((stage / "src/old.c").exists())

    def test_a_file_that_has_not_changed_is_left_alone(self):
        stage = self.root / "stage"
        workshop.stage_source(self.tree, stage, "0.2.9")
        before = (stage / "src" / "main.c").stat().st_mtime_ns
        workshop.stage_source(self.tree, stage, "0.2.10")
        self.assertEqual((stage / "src" / "main.c").stat().st_mtime_ns, before)


class Stopping(Bench):
    def test_a_tool_runs_to_the_end_and_hands_over_its_lines(self):
        lines = []
        code = workshop.run_tool([sys.executable, "-c", "print('one'); print('two')"], None, None, lines.append)
        self.assertEqual((code, lines), (0, ["one", "two"]))

    def test_a_tool_that_hangs_is_stopped(self):
        with mock.patch.object(workshop, "TOOL_S", .3):
            code = workshop.run_tool([sys.executable, "-c", "import time; print('up', flush=True); time.sleep(60)"], None, None, lambda text: None)
        self.assertNotEqual(code, 0)

    async def test_closing_the_hub_stops_what_is_running(self):
        bench = self.workshop()
        bench.state = {"job": "build"}
        bench.task = asyncio.create_task(asyncio.sleep(30))
        bench.stop()
        await asyncio.sleep(0)
        self.assertTrue(bench.task.cancelled() or bench.task.cancelling())

    async def test_a_result_that_cannot_be_saved_still_ends_the_job(self):
        bench = self.workshop()
        with mock.patch.object(Path, "write_text", side_effect=OSError("disk full")):
            await self.finish(bench, "slots")
        self.assertIsNone(bench.state["job"])

    async def test_a_memfault_key_is_hidden_wherever_it_appears(self):
        (self.private / workshop.MEMFAULT_FILE).write_text('CONFIG_MEMFAULT_NCS_PROJECT_KEY="abcdefghijklmnop1234"\n')
        bench = self.workshop()
        bench.state = {"job": "build", "log": []}
        bench._heard("warning: value abcdefghijklmnop1234 was not applied")
        self.assertEqual(bench.state["log"], [])


class Finding(unittest.TestCase):
    def test_the_toolchain_is_the_one_listed_for_this_sdk(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / workshop.SDK_VERSION / "zephyr").mkdir(parents=True)
            for name in ("aaa", "bbb"):
                (root / "toolchains" / name).mkdir(parents=True)
                (root / "toolchains" / name / "environment.json").write_text("{}")
            (root / "toolchains" / "toolchains.json").write_text(json.dumps([{"toolchains": [
                {"identifier": {"bundle_id": "aaa"}, "ncs_versions": ["v2.9.0"]}, {"identifier": {"bundle_id": "bbb"}, "ncs_versions": [workshop.SDK_VERSION]}]}]))
            self.assertEqual(workshop.find_tools([root]).toolchain.name, "bbb")

    def test_the_sdk_is_found_with_its_toolchain(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / workshop.SDK_VERSION / "zephyr").mkdir(parents=True)
            (root / "toolchains" / "abc").mkdir(parents=True)
            (root / "toolchains" / "abc" / "environment.json").write_text("{}")
            tools = workshop.find_tools([root])
            self.assertEqual(tools.toolchain.name, "abc")

    def test_a_computer_without_it_says_so(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(workshop.find_tools([Path(folder)]))


class Refusals(Bench):
    async def test_the_safety_tests_need_the_real_gateway(self):
        gateway = Live()
        gateway.kind = "simulator"
        for job in ("damaged", "signature", "faulty"):
            self.assertEqual(self.workshop().begin(job, gateway, ota.Updater(), Link, None), workshop.NOT_LIVE)

    async def test_they_need_it_connected(self):
        gateway = Live()
        gateway.connected = False
        self.assertEqual(self.workshop().begin("damaged", gateway, ota.Updater(), Link, None), workshop.NOT_LIVE)

    async def test_recovery_works_with_the_gateway_off_the_network(self):
        gateway = Live()
        gateway.connected = False
        bench = self.workshop()
        self.image((0, 2, 7))
        with mock.patch.object(ota.SerialLink, "find", mock.AsyncMock(return_value=None)), mock.patch.object(gateway_wifi, "jlink_ports", lambda serial=None: []):
            result = await self.finish(bench, "recover", gateway, image="0.2.7")
        self.assertFalse(result["good"])
        self.assertEqual(result["words"], workshop.NOT_WAITING)

    async def test_building_needs_the_sdk(self):
        self.assertEqual(self.workshop(tools=False).begin("build", Live(), ota.Updater(), Link, None), workshop.NO_SDK)

    async def test_only_one_job_at_a_time(self):
        bench = self.workshop()
        hold = asyncio.Event()

        class Slow(Link):
            async def open(self):
                await hold.wait()
        self.assertIsNone(bench.begin("slots", Live(), ota.Updater(), Slow, None))
        self.assertIn("Wait", bench.begin("damaged", Live(), ota.Updater(), Link, None))
        hold.set()
        await bench.task

    async def test_not_during_an_update(self):
        updater = ota.Updater()
        updater.task = asyncio.create_task(asyncio.sleep(1))
        self.addCleanup(updater.task.cancel)
        self.assertIn("Wait", self.workshop().begin("slots", Live(), updater, Link, None))

    async def test_a_faulty_image_this_gateway_would_not_run_proves_nothing(self):
        folder = self.root / "tests" / "hang"
        folder.mkdir(parents=True)
        (folder / "zephyr.signed.bin").write_bytes(signed((0, 2, 4), key="22" * 32))
        result = await self.finish(self.workshop(test_images=self.root / "tests"), "faulty")
        self.assertFalse(result["good"])
        self.assertIn("prove nothing", result["words"])

    async def test_without_a_faulty_image_it_says_so(self):
        self.assertIn("faulty", self.workshop().begin("faulty", Live(), ota.Updater(), Link, None))

    def test_a_faulty_image_goes_encrypted_when_it_was_built_so(self):
        folder = self.root / "tests" / "0.3.1-hang"
        folder.mkdir(parents=True)
        (folder / "zephyr.signed.bin").write_bytes(signed((0, 3, 1)))
        (folder / "zephyr.signed.encrypted.bin").write_bytes(signed((0, 3, 1), encrypted=True))
        self.assertEqual(self.workshop(test_images=self.root / "tests")._faulty().name, "zephyr.signed.encrypted.bin")

    def test_a_stranger_signs_the_plain_code_of_an_encrypted_build(self):
        folder = self.images / "0.3.1"
        folder.mkdir()
        (folder / "zephyr.signed.bin").write_bytes(signed((0, 3, 1)))
        (folder / "zephyr.signed.encrypted.bin").write_bytes(signed((0, 3, 1), encrypted=True))
        (folder / ota.MANIFEST_FILE).write_text(json.dumps({"version": "0.3.1", "files": {   # as its build lists them (B-118)
            name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
            for name in ("zephyr.signed.bin", "zephyr.signed.encrypted.bin")}}), encoding="utf-8")
        signed_code = []

        def imgtool(command, env, cwd, line):
            if "sign" in [str(part) for part in command]:
                signed_code.append((Path(cwd) / "code.bin").read_bytes())
                (Path(cwd) / "signed.bin").write_bytes(b"by a stranger")
            return 0
        bench = self.workshop(run=imgtool)
        image = bench.usable_images()[0]
        self.assertEqual(Path(image["file"]).name, "zephyr.signed.encrypted.bin")
        self.assertEqual(bench._sign_with_a_stranger(image), b"by a stranger")
        self.assertEqual(signed_code, [workshop.code_of(signed((0, 3, 1)))[0]])


class Jobs(Bench):
    async def test_the_slots_are_read_and_described(self):
        class Slots(Link):
            async def slots(self):
                return [{"slot": 0, "version": "0.2.7", "hash": "a", "confirmed": True, "pending": False, "active": True},
                        {"slot": 1, "version": "0.2.8", "hash": "b", "confirmed": False, "pending": False, "active": False}]
        result = await self.finish(self.workshop(), "slots", link=Slots)
        self.assertEqual(result["words"], "Slot 0: 0.2.7, running, confirmed. Slot 1: 0.2.8")
        self.assertEqual(len(result["slots"]), 2)

    async def test_bluetooth_gets_a_few_tries_at_the_slots(self):
        tries = []

        class Flaky(Link):
            async def open(self):
                tries.append(1)
                if len(tries) < 3:
                    raise ota.LinkLost("dropped")

            async def slots(self):
                return []
        result = await self.finish(self.workshop(), "slots", link=Flaky)
        self.assertTrue(result["good"])
        self.assertEqual(len(tries), 3)

    async def test_the_report_says_how_much_went(self):
        wifi = GatewayWifi(lambda: PracticeShell([Network("Home Wi-Fi", password="practice-only")]))
        with mock.patch.object(PracticeShell, "close", lambda self: None, create=True):
            result = await self.finish(self.workshop(), "report", wifi=wifi)
        self.assertEqual(result["words"], "Sent 1024 bytes to the cloud over Wi-Fi")

    async def test_a_crash_is_caught_and_reported(self):
        wifi = GatewayWifi(lambda: PracticeShell([Network("Home Wi-Fi", password="practice-only")]))
        shells = []
        real = PracticeShell.run
        def run(shell, command, *args):
            shells.append(command)
            return real(shell, command, *args)
        with (mock.patch.object(PracticeShell, "close", lambda self: None, create=True),
              mock.patch.object(PracticeShell, "run", run), mock.patch.object(gateway_wifi, "CRASH_TRY_S", 0)):
            result = await self.finish(self.workshop(), "crash", wifi=wifi)
        self.assertTrue(result["good"])
        self.assertEqual(shells[:2], ["mflt test assert", "s2i upload"])
        self.assertIn("1024 bytes", result["words"])

    async def test_a_crash_needs_the_cable(self):
        result = await self.finish(self.workshop(), "crash", wifi=GatewayWifi(lambda: None))
        self.assertFalse(result["good"])
        self.assertEqual(result["words"], workshop.NO_USB)

    async def test_the_report_needs_the_cable(self):
        result = await self.finish(self.workshop(), "report", wifi=GatewayWifi(lambda: None))
        self.assertFalse(result["good"])
        self.assertEqual(result["words"], workshop.NO_USB)

    async def test_a_refused_image_is_a_pass(self):
        self.image((0, 2, 8))
        gateway, updater = Live(), ota.Updater()

        async def comes_back():
            await asyncio.sleep(.05)
            gateway.boot_id = 2
        with mock.patch.object(ota, "POLL_S", .01), mock.patch.object(ota, "RETURN_S", .5):
            helper = asyncio.create_task(comes_back())
            result = await self.finish(self.workshop(), "damaged", gateway, updater)
            await helper
        self.assertTrue(result["good"], result)
        self.assertIn("still running 0.2.7", result["words"])

    async def test_a_gateway_that_kept_it_is_reported_as_a_failure(self):
        self.image((0, 2, 8))
        gateway, updater = Live(), ota.Updater()

        async def kept():
            await asyncio.sleep(.05)
            gateway.boot_id, gateway.build_id, gateway.version, gateway.confirmed = 2, "new", "0.2.8", True
        with mock.patch.object(ota, "POLL_S", .01), mock.patch.object(ota, "RETURN_S", .5):
            helper = asyncio.create_task(kept())
            result = await self.finish(self.workshop(), "damaged", gateway, updater)
            await helper
        self.assertFalse(result["good"])

    async def test_the_tests_need_another_version_to_work_with(self):
        self.image((0, 2, 7))
        result = await self.finish(self.workshop(), "damaged")
        self.assertFalse(result["good"])
        self.assertIn("another version", result["words"])

    async def test_results_are_kept_and_reported(self):
        await self.finish(self.workshop(), "slots")
        again = self.workshop()
        self.assertIn("slots", again.results)
        self.assertEqual(self.done[0][0], "slots")

    async def test_each_gateway_keeps_its_own_results(self):
        """B-178: one result for all showed Gateway 2's on Gateway 1's page."""
        one, two = Live(), Live()
        one.id, two.id = "gw-1", "gw-2"
        bench = self.workshop()
        reason = bench.begin("slots", one, ota.Updater(), Link, None)
        self.assertIsNone(reason)
        self.assertEqual(bench.state["gateway"], "gw-1", "the running job says whose it is")
        await bench.task
        first = bench.results["slots"]
        second = await self.finish(bench, "slots", two)
        self.assertEqual((first["gateway"], second["gateway"]), ("gw-1", "gw-2"))
        self.assertIs(bench.results["by_gateway"]["gw-1"]["slots"], first)
        self.assertIs(bench.results["by_gateway"]["gw-2"]["slots"], second)
        self.assertIs(bench.results["slots"], second, "the last of any, as before")
        again = self.workshop()
        self.assertEqual(again.results["by_gateway"]["gw-1"]["slots"]["gateway"], "gw-1", "kept on the disk")
        self.assertIn("build", workshop.GATEWAY_FREE)

    async def test_a_job_that_blows_up_still_ends(self):
        class Broken(Link):
            async def open(self):
                raise RuntimeError("no adapter")
        bench = self.workshop()
        result = await self.finish(bench, "slots", link=Broken)
        self.assertFalse(result["good"])
        self.assertEqual(result["words"], "no adapter")
        self.assertIsNone(bench.state["job"])


class Building(Bench):
    def builds(self, command, env, cwd, line):
        """Stands in for west: what a successful build leaves behind."""
        self.commands.append([str(part) for part in command])
        if "keygen" in self.commands[-1]:
            (self.private / workshop.KEY_FILE).write_text("key")
        elif "west" in self.commands[-1]:
            line("[10/40] Building C object")
            line('CONFIG_MEMFAULT_NCS_PROJECT_KEY="secret"')
            build = self.data.parent / "build" / "gateway"
            files = [("s2i-gateway/zephyr/zephyr.signed.bin", signed((0, 2, 8))), ("s2i-gateway/zephyr/zephyr.signed.hex", b"hex"),
                     ("mcuboot/zephyr/zephyr.hex", b"boot"), ("hci_ipc/zephyr/zephyr.hex", b"radio"),
                     ("s2i-gateway/zephyr/zephyr.elf", b"elf")]
            if "ENCRYPTION" in (self.private.parent / "build" / "signing.conf").read_text():
                files.append(("s2i-gateway/zephyr/zephyr.signed.encrypted.bin", signed((0, 2, 8), encrypted=True)))
            for name, data in files:
                (build / name).parent.mkdir(parents=True, exist_ok=True)
                (build / name).write_bytes(data)
        return 0

    async def test_with_the_bootloader_key_the_build_is_encrypted_and_that_is_what_travels(self):
        (self.private / workshop.KEY_FILE).write_text("key")
        (self.private / workshop.ENCRYPTION_KEY_FILE).write_text("bootloader key")
        await self.finish(self.workshop(run=self.builds), "build")
        self.assertIn(workshop.ENCRYPTION_KEY_FILE, (self.private.parent / "build" / "signing.conf").read_text())
        self.assertEqual([Path(image["file"]).name for image in self.workshop().usable_images()], ["zephyr.signed.encrypted.bin"])

    async def test_without_it_the_plain_image_travels(self):
        (self.private / workshop.KEY_FILE).write_text("key")
        await self.finish(self.workshop(run=self.builds), "build")
        self.assertNotIn("ENCRYPTION", (self.private.parent / "build" / "signing.conf").read_text())
        self.assertEqual([Path(image["file"]).name for image in self.workshop().usable_images()], ["zephyr.signed.bin"])

    async def test_a_build_lands_where_the_update_list_looks(self):
        (self.private / workshop.KEY_FILE).write_text("key")
        result = await self.finish(self.workshop(run=self.builds), "build")
        self.assertTrue(result["good"], result)
        self.assertIn("Built 0.2.8", result["words"])
        self.assertIn("the team's key", result["words"])
        self.assertEqual([image["version"] for image in self.workshop().usable_images()], ["0.2.8"])

    async def test_it_keeps_what_a_new_board_needs(self):
        (self.private / workshop.KEY_FILE).write_text("key")
        await self.finish(self.workshop(run=self.builds), "build")
        self.assertTrue((self.images / "0.2.8" / "boot.hex").exists())
        self.assertTrue((self.images / "0.2.8" / "radio.hex").exists())
        self.assertTrue(self.workshop().details()["images"][0]["whole"])

    async def test_it_keeps_the_elf_memfault_needs(self):
        (self.private / workshop.KEY_FILE).write_text("key")
        await self.finish(self.workshop(run=self.builds), "build")
        self.assertEqual((self.images / "0.2.8" / "zephyr.elf").read_bytes(), b"elf")

    async def test_a_computer_with_no_key_makes_its_own(self):
        await self.finish(self.workshop(run=self.builds), "build")
        self.assertTrue(any("keygen" in command for command in self.commands))

    async def test_an_existing_key_is_never_replaced(self):
        (self.private / workshop.KEY_FILE).write_text("key")
        await self.finish(self.workshop(run=self.builds), "build")
        self.assertFalse(any("keygen" in command for command in self.commands))
        self.assertEqual((self.private / workshop.KEY_FILE).read_text(), "key")

    async def test_the_key_stays_out_of_the_build_folder(self):
        (self.private / workshop.KEY_FILE).write_text("key")
        await self.finish(self.workshop(run=self.builds), "build")
        copies = [path for path in (self.data.parent / "build").rglob("*") if path.is_file() and path.read_bytes() == b"key"]
        self.assertEqual(copies, [])

    async def test_a_memfault_key_never_reaches_the_page(self):
        (self.private / workshop.KEY_FILE).write_text("key")
        bench = self.workshop(run=self.builds)
        seen = []
        original = bench._heard
        bench._heard = lambda text: (original(text), seen.append(json.dumps(bench.state)))
        await self.finish(bench, "build")
        self.assertTrue(seen)
        self.assertFalse(any("secret" in state for state in seen))

    async def test_a_failed_build_is_reported(self):
        (self.private / workshop.KEY_FILE).write_text("key")
        result = await self.finish(self.workshop(run=lambda command, env, cwd, line: 1), "build")
        self.assertFalse(result["good"])
        self.assertFalse((self.images / "0.2.8").exists())

    async def test_a_failed_build_keeps_its_last_words(self):
        (self.private / workshop.KEY_FILE).write_text("key")

        def fails(command, env, cwd, line):
            line("undefined reference to main")
            return 1
        result = await self.finish(self.workshop(run=fails), "build")
        self.assertEqual(result["log"], ["undefined reference to main"])

    def test_the_command_signs_with_the_file_it_is_given(self):
        tools = FakeTools(self.root)
        command = workshop.build_command(tools, self.root / "stage", self.root / "out", self.root / "signing.conf", self.root / "memfault.conf")
        joined = " ".join(str(part) for part in command)
        self.assertIn("signing.conf", joined)
        self.assertIn("memfault.conf", joined)
        self.assertIn(workshop.BOARD, joined)


class Installing(Bench):
    def setUp(self):
        super().setUp()
        self.gateway = Live()

    def board(self, serials, restarts=True):
        def run(command, env, cwd, line):
            self.commands.append([str(part) for part in command])
            if "list" in self.commands[-1]:
                line(json.dumps({"type": "info", "data": {"devices": [{"serialNumber": serial} for serial in serials]}}))
            if "reset" in self.commands[-1] and restarts:
                self.gateway.boot_id = 2
            return 0
        return run

    async def test_only_the_application_is_written_by_default(self):
        self.image((0, 2, 7))
        with mock.patch.object(workshop, "RETURN_S", .05), mock.patch.object(workshop, "POLL_S", .01):
            result = await self.finish(self.workshop(run=self.board(["1050764645"])), "install", self.gateway, image="0.2.7")
        self.assertTrue(result["good"], result)
        written = [command[command.index("--firmware") + 1] for command in self.commands if "--firmware" in command]
        self.assertEqual([Path(path).name for path in written], ["zephyr.signed.hex"])

    async def test_usb_install_clears_only_the_two_trailers_before_writing(self):
        """Slot 1's, or a pending update started instead (B-119); and slot 0's, or software on trial and not confirmed
        came back instead of what was written (11/26, Gateway 1)."""
        self.image((0, 2, 7), whole=True)
        for whole in (False, True):
            with self.subTest(whole=whole):
                self.commands.clear()
                self.gateway.boot_id = 1
                with mock.patch.object(workshop, "RETURN_S", .05), mock.patch.object(workshop, "POLL_S", .01):
                    result = await self.finish(self.workshop(run=self.board([EXPECT["jlink"]])), "install", self.gateway,
                                               image="0.2.7", whole=whole)
                self.assertTrue(result["good"], result)
                commands = self.commands[1:]
                self.assertEqual([c[2] for c in commands], ["erase", "erase"] + ["program"] * (3 if whole else 1) + ["reset"])
                self.assertEqual(commands[0][3:], ["--serial-number", EXPECT["jlink"], "--core", "application",
                                                   "--pages", "0x100df000-0x100e0000"])
                self.assertEqual(commands[1][3:], ["--serial-number", EXPECT["jlink"], "--core", "application",
                                                   "--pages", "0xef000-0xf0000"])
                self.assertTrue(all(workshop.PROGRAM in c for c in commands[2:-1]))

    async def test_usb_install_does_not_write_or_reset_if_trailer_erase_fails(self):
        self.image((0, 2, 7))
        board = self.board([EXPECT["jlink"]])
        for failing, erased in (("0x100df000-0x100e0000", 1), ("0xef000-0xf0000", 2)):
            with self.subTest(failing=failing):
                self.commands.clear()

                def run(command, env, cwd, line):
                    board(command, env, cwd, line)
                    return int(command[2] == "erase" and command[-1] == failing)

                with mock.patch.object(workshop, "RETURN_S", .05), mock.patch.object(workshop, "POLL_S", .01):
                    result = await self.finish(self.workshop(run=run), "install", self.gateway, image="0.2.7")
                self.assertFalse(result["good"], result)
                self.assertIn("pending update marker", result["words"])
                self.assertEqual([c[2] for c in self.commands], ["list"] + ["erase"] * erased)

    async def test_a_gateway_that_never_restarted_is_not_running_the_new_software(self):
        self.image((0, 2, 7))
        with mock.patch.object(workshop, "RETURN_S", .05), mock.patch.object(workshop, "POLL_S", .01):
            result = await self.finish(self.workshop(run=self.board(["1050764645"], restarts=False)), "install", self.gateway, image="0.2.7")
        self.assertFalse(result["good"])
        self.assertIn("not been seen", result["words"])

    async def test_a_new_board_also_gets_its_bootloader_and_radio_software(self):
        self.image((0, 2, 7), whole=True)
        with mock.patch.object(workshop, "RETURN_S", .05), mock.patch.object(workshop, "POLL_S", .01):
            await self.finish(self.workshop(run=self.board(["1050764645"])), "install", self.gateway, image="0.2.7", whole=True)
        written = [Path(command[command.index("--firmware") + 1]).name for command in self.commands if "--firmware" in command]
        self.assertEqual(written, ["radio.hex", "boot.hex", "zephyr.signed.hex"])

    async def test_software_with_this_computers_own_key_needs_new_board_first(self):
        """Fifth review, 11/21: an own-key image written alone onto a board with the team's bootloader never started."""
        own = "ab" * 32
        (self.private / workshop.KEY_HASH_FILE).write_text(own)
        self.image((0, 2, 7), key=own, whole=True)
        self.image((0, 2, 6))                    # what the board runs: the team's, so its bootloader holds the team's key
        self.gateway.version, self.gateway.build_id = "0.2.6", "0.2.6-build"
        bench = self.workshop(run=self.board(["1050764645"]))
        refused = bench.begin("install", self.gateway, ota.Updater(), Link, None, image="0.2.7", expect=EXPECT)
        self.assertIn("New board", refused)
        self.gateway.version, self.gateway.build_id = "0.2.7", "0.2.7-build"   # what it will run once written
        with mock.patch.object(workshop, "RETURN_S", .05), mock.patch.object(workshop, "POLL_S", .01):
            self.assertTrue((await self.finish(bench, "install", self.gateway, image="0.2.7", whole=True))["good"])
            self.gateway.boot_id = 1
            self.assertIsNone(bench.begin("install", self.gateway, ota.Updater(), Link, None, image="0.2.7", expect=EXPECT))
            await bench.task

    async def test_a_new_board_needs_software_built_here(self):
        self.image((0, 2, 7))
        refused = self.workshop(run=self.board(["1"])).begin("install", Live(), ota.Updater(), Link, None, image="0.2.7",
                                                             whole=True, expect=EXPECT)
        self.assertIn("no radio.hex or boot.hex", refused)
        self.assertEqual(self.commands, [])

    async def test_no_board_means_no_writing(self):
        self.image((0, 2, 7))
        result = await self.finish(self.workshop(run=self.board([])), "install", image="0.2.7")
        self.assertEqual(result["words"], workshop.NO_USB)

    async def test_two_boards_neither_this_gateways_are_not_written(self):
        self.image((0, 2, 7))
        result = await self.finish(self.workshop(run=self.board(["1", "2"])), "install", image="0.2.7")
        self.assertIn("not among the boards", result["words"])
        self.assertEqual([c[2] for c in self.commands], ["list"])

    def written_to(self):
        """The J-Link every command after the listing went to."""
        return {c[c.index("--serial-number") + 1] for c in self.commands if "--serial-number" in c}

    async def test_this_gateways_board_is_found_among_other_gateways(self):
        """The user, 11/26: a customer with many gateways cannot unplug all but one. By the J-Link the Hub has seen
        this gateway on, the others are left alone."""
        self.image((0, 2, 7))
        with mock.patch.object(workshop, "RETURN_S", .05), mock.patch.object(workshop, "POLL_S", .01):
            result = await self.finish(self.workshop(run=self.board(["1050785123", "1050764645", "1050700001"])),
                                       "install", self.gateway, image="0.2.7")
        self.assertTrue(result["good"], result)
        self.assertEqual(self.written_to(), {"1050764645"})

    def asking(self, bench, answers, broken=()):
        def ask(board):
            if board in broken:
                raise ValueError("The Hub could not ask the board who it is: COM5 is busy")
            return answers.get(board)
        bench._ask_board = ask
        bench.known_jlinks = lambda: [{"id": "gateway:F4CE360016BC", "usb": "1050785123", "kind": "gateway"}]
        return bench

    async def test_a_gateway_never_seen_on_usb_is_the_board_that_says_it_is(self):
        self.image((0, 2, 7))
        bench = self.asking(self.workshop(run=self.board(["1050785123", "1050700001", "1050764645"])),
                            {"1050700001": {"serial": "F4CE36009999", "jlink": "1050700001"},
                             "1050764645": {"serial": "F4CE36001658", "jlink": "1050764645"}})
        with mock.patch.object(workshop, "RETURN_S", .05), mock.patch.object(workshop, "POLL_S", .01):
            result = await self.finish(bench, "install", self.gateway, image="0.2.7",
                                       expect={"board": "gateway:F4CE36001658", "serial": "F4CE36001658", "jlink": None})
        self.assertTrue(result["good"], result)
        self.assertEqual(self.written_to(), {"1050764645"})

    async def test_no_board_saying_it_is_this_gateway_is_written(self):
        self.image((0, 2, 7))
        for answers, broken, words in (({"1050700001": {"serial": "F4CE36009999"}}, (), "None of the boards"),
                                       ({"1050700001": {"serial": "F4CE36009999"}}, ("1050764645",), "could not ask")):
            with self.subTest(broken=broken):
                self.commands.clear()
                bench = self.asking(self.workshop(run=self.board(["1050700001", "1050764645"])), answers, broken)
                result = await self.finish(bench, "install", self.gateway, image="0.2.7",
                                           expect={"board": "gateway:F4CE36001658", "serial": "F4CE36001658", "jlink": None})
                self.assertFalse(result["good"])
                self.assertIn(words, result["words"])
                self.assertEqual([c[2] for c in self.commands], ["list"])

    async def test_a_new_board_beside_gateways_is_the_one_the_person_chose(self):
        """Review of P3BV: a board that says nothing may be a new board or a gateway not running now, and which is new is
        the person's to say. Not chosen, nothing is written; chosen, only that board is."""
        self.image((0, 2, 7), whole=True)
        boards = ["1050785123", "1050764645", "1050700002"]
        answers = {"1050764645": {"serial": "F4CE36001658", "jlink": "1050764645"}}   # 1050700002 says nothing
        expect = {"board": "gateway:F4CE36001658", "serial": "F4CE36001658", "jlink": None}
        result = await self.finish(self.asking(self.workshop(run=self.board(boards)), answers), "install", self.gateway,
                                   image="0.2.7", whole=True, expect=expect)
        self.assertFalse(result["good"])
        self.assertIn("Choose which one is the new board", result["words"])
        self.assertEqual([c[2] for c in self.commands], ["list"])
        for chosen in ("1050700002", "1050764645"):
            with self.subTest(chosen=chosen):
                self.commands.clear()
                self.gateway.boot_id = 1
                with mock.patch.object(workshop, "RETURN_S", .05), mock.patch.object(workshop, "POLL_S", .01):
                    result = await self.finish(self.asking(self.workshop(run=self.board(boards)), answers), "install",
                                               self.gateway, image="0.2.7", whole=True, expect={**expect, "chosen": chosen})
                self.assertTrue(result["good"], result)
                self.assertEqual(self.written_to(), {chosen})

    async def test_a_new_board_is_never_written_unless_chosen(self):
        """Review of P3BW: no board chosen, the room's own J-Link was taken and a gateway in use was rewritten whole;
        with the cable changed while the person confirmed, the one board left was."""
        self.image((0, 2, 7), whole=True)
        for boards in ([EXPECT["jlink"]], [EXPECT["jlink"], "1050700002"], ["1050700002"]):
            with self.subTest(boards=boards):
                self.commands.clear()
                result = await self.finish(self.workshop(run=self.board(boards)), "install", self.gateway, image="0.2.7",
                                           whole=True, expect=EXPECT)
                self.assertFalse(result["good"])
                self.assertIn("Choose which one is the new board", result["words"])
                self.assertEqual([c[2] for c in self.commands], ["list"])

    async def test_a_new_board_chosen_is_never_another_gateway(self):
        self.image((0, 2, 7), whole=True)
        boards = ["1050785123", "1050700001", "1050700002"]
        answers = {"1050700001": {"serial": "F4CE36009999", "jlink": "1050700001"}}
        expect = {"board": "gateway:F4CE36001658", "serial": "F4CE36001658", "jlink": None}
        for chosen, words in (("1050785123", "another gateway"), ("1050700001", "running this project's gateway firmware as another gateway"),
                              ("1050799999", "not plugged in")):
            with self.subTest(chosen=chosen):
                self.commands.clear()
                result = await self.finish(self.asking(self.workshop(run=self.board(boards)), answers), "install",
                                           self.gateway, image="0.2.7", whole=True, expect={**expect, "chosen": chosen})
                self.assertFalse(result["good"])
                self.assertIn(words, result["words"])
                self.assertEqual([c[2] for c in self.commands], ["list"])

    async def test_a_new_board_alone_that_says_nothing_is_written(self):
        """Review of P3BV: a new board's J-Link port opens and nothing answers; that was taken for a port that could not
        be asked, and a new board was never written."""
        self.image((0, 2, 7), whole=True)
        no_answer = getattr(gateway_wifi, "NoAnswer", gateway_wifi.WifiError)

        def silent(port=None):
            raise no_answer("The gateway is plugged in but did not answer. Try again in a moment")
        with mock.patch.object(gateway_wifi, "jlink_ports", lambda serial=None: ["COM10", "COM9"]), \
                mock.patch.object(gateway_wifi, "usb_shell", silent), \
                mock.patch.object(workshop, "RETURN_S", .05), mock.patch.object(workshop, "POLL_S", .01):
            result = await self.finish(self.workshop(run=self.board(["1050700002"])), "install", self.gateway, image="0.2.7",
                                       whole=True, expect={"board": None, "serial": None, "jlink": None, "chosen": "1050700002"})
        self.assertTrue(result["good"], result)
        self.assertEqual(self.written_to(), {"1050700002"})

    def test_a_board_held_by_another_program_is_not_taken_for_one_saying_nothing(self):
        bench = self.workshop()

        def held(port=None):
            raise gateway_wifi.WifiError("Another program has the gateway's USB port open. Close it and try again")
        with mock.patch.object(gateway_wifi, "jlink_ports", lambda serial=None: ["COM10", "COM9"]), \
                mock.patch.object(gateway_wifi, "usb_shell", held):
            with self.assertRaises(ValueError):
                bench._ask_board("1050700002")

    async def test_a_crash_or_report_for_a_gateway_the_hub_cannot_name_is_refused(self):
        """Review of P3BV: with the board on the cable another gateway's, its crash test went to that one."""
        for job in ("report", "crash"):
            with self.subTest(job=job):
                bench = self.workshop()
                refused = bench.begin(job, self.gateway, ota.Updater(), Link, None, expect={})
                if refused is None:
                    await bench.task
                self.assertIn("does not know which board", refused or "")

    async def test_another_build_of_the_version_coming_back_is_not_the_one_written(self):
        """Review of P3BV: 0.3.22 e40f3eeb on trial came back after 3d216da0 was written (11/26); by its version alone
        that was a success."""
        self.image((0, 2, 7))
        made = self.images / "0.2.7" / workshop.MANIFEST_FILE   # a build id as the Hub's builds have, long enough to count
        listed = json.loads(made.read_text(encoding="utf-8"))
        made.write_text(json.dumps({**listed, "build_id": "3d216da0148aaceebf1f51dcfe4d2180069ffeb3"}), encoding="utf-8")
        for after, good in (("e40f3eebe77f3261", False), ("3d216da0148aacee", True)):
            with self.subTest(after=after):
                self.commands.clear()
                self.gateway.boot_id = 1
                board = self.board([EXPECT["jlink"]])

                def run(command, env, cwd, line):
                    code = board(command, env, cwd, line)
                    if "reset" in [str(part) for part in command]:
                        self.gateway.build_id = after
                    return code
                with mock.patch.object(workshop, "RETURN_S", .05), mock.patch.object(workshop, "POLL_S", .01):
                    result = await self.finish(self.workshop(run=run), "install", self.gateway, image="0.2.7")
                self.assertEqual(result["good"], good, result)

    async def test_another_gateways_board_is_not_written(self):
        """Review of 11/23 (B-029): Gateway 1 chosen, Gateway 2 on the cable, and Gateway 2 was written."""
        self.image((0, 2, 7))
        result = await self.finish(self.workshop(run=self.board(["1050785123"])), "install", self.gateway, image="0.2.7")
        self.assertFalse(result["good"])
        self.assertIn("not this gateway", result["words"])
        self.assertEqual([c[2] for c in self.commands], ["list"])

    def test_a_gateway_the_hub_cannot_name_is_not_written(self):
        self.image((0, 2, 7))
        refused = self.workshop().begin("install", self.gateway, ota.Updater(), Link, None, image="0.2.7", expect={})
        self.assertIn("does not know which board", refused)

    def test_practice_writes_no_real_board(self):
        self.image((0, 2, 7))
        practice = Live()
        practice.kind = "simulator"
        for job in ("install", "recover"):
            self.assertEqual(self.workshop().begin(job, practice, ota.Updater(), Link, None, image="0.2.7", expect=EXPECT), workshop.NOT_LIVE)


class RadarNode(Bench):
    def setUp(self):
        super().setUp()
        (self.private / workshop.XIAO_FOLDER).mkdir()
        (self.private / workshop.XIAO_FOLDER / "radar.uf2").write_bytes(b"uf2 file")
        self.drive = self.root / "drive"
        self.drive.mkdir()
        self.touched = []
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(workshop, "TOUCH_S", .001).start()
        mock.patch.object(workshop, "UF2_WAIT_S", .05).start()
        mock.patch.object(workshop, "touch", self.touched.append).start()

    def radar_serial(self):
        """The radar's board and its drive by the same USB serial number, as Windows says (never this computer's own)."""
        mock.patch.object(workshop, "port_serial", lambda port: "SERIAL-COM8").start()
        mock.patch.object(workshop, "usb_drive_serials", lambda timeout=30: {workshop.drive_letter(self.drive): "SERIAL-COM8"}).start()

    def plugged(self, ports, drives=None, radars=None, audio=(), gone=(), drive_owner=None):
        """drives: what is there before any touch; by default the touched board's port goes, its drive appears, and the
        port comes back once a file is on the drive. radars: the ports whose log says radar (by default the first).
        audio: the speaker node's ports, XIAO ports not offered as a radar's. gone: ports that go once a board is touched."""
        radars = ports[:1] if radars is None else radars
        written = lambda: any(self.drive.iterdir())
        here = lambda listed: [p for p in listed if (p not in self.touched or written()) and not (self.touched and p in gone)]
        mock.patch.object(workshop, "says_radar", lambda port: port in radars).start()
        mock.patch.object(workshop, "xiao_boards", lambda: set(ports) | set(audio)).start()
        mock.patch.object(workshop, "xiao_ports", lambda: here(ports)).start()
        mock.patch.object(workshop, "xiao_app_ports", lambda: here([*ports, *audio])).start()
        # the drive's USB serial number, as Windows says it: the radar's board's by default
        mock.patch.object(workshop, "port_serial", lambda port: f"SERIAL-{port}").start()
        owner = drive_owner if drive_owner is not None else (f"SERIAL-{radars[0]}" if radars else "")
        mock.patch.object(workshop, "usb_drive_serials",
                          lambda timeout=30: {} if owner == "" else None if owner == "NONE" else {workshop.drive_letter(self.drive): owner}).start()
        mock.patch.object(workshop, "uf2_drives", lambda: list(drives) if drives is not None else
                          ([self.drive] if self.touched and not written() else [])).start()

    async def test_the_file_goes_onto_the_board(self):
        self.plugged(["COM8"])
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertTrue(result["good"], result)
        self.assertEqual(self.touched, ["COM8"])
        self.assertEqual((self.drive / "radar.uf2").read_bytes(), b"uf2 file")

    async def test_a_board_already_in_its_bootloader_is_not_guessed_at(self):
        """Review of 11/23 (B-071): the speaker node's XIAO looks the same in its bootloader; the radar's file went onto
        whichever drive was there."""
        self.plugged(["COM8"], [self.drive])
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertFalse(result["good"])
        self.assertIn("cannot tell", result["words"])
        self.assertEqual(self.touched, [])
        self.assertFalse((self.drive / "radar.uf2").exists())

    def test_the_speaker_nodes_ports_are_not_the_radars(self):
        from types import SimpleNamespace
        ports = [SimpleNamespace(device="COM8", vid=0x2FE3, pid=0x0004, product="XIAO", description="USB Serial", interface=None),
                 SimpleNamespace(device="COM30", vid=0x2FE3, pid=0x0004, product="S2I Audio Node", description="S2I Audio Log", interface=None)]
        with mock.patch("serial.tools.list_ports.comports", return_value=ports):
            mock.patch.stopall()
            self.assertEqual(workshop.xiao_ports(), ["COM8"])

    async def test_no_board_means_no_writing(self):
        self.plugged([], [])
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertEqual(result["words"], workshop.NO_XIAO)

    async def test_two_radars_are_not_guessed_between(self):
        self.plugged(["COM8", "COM11"], radars=["COM8", "COM11"])
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertIn("More than one", result["words"])
        self.assertEqual(self.touched, [])

    async def test_the_radar_beside_the_light_and_speaker_nodes_is_written(self):
        """The user, 11/25: no unplugging the other nodes. Their own ports stayed while the radar's went: the drive that
        appeared was the radar's (review of 34a9450: what ties it to one XIAO among several)."""
        self.plugged(["COM23", "COM8"], radars=["COM8"], audio=["COM29", "COM30"])
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertTrue(result["good"], result)
        self.assertEqual(self.touched, ["COM8"])
        self.assertEqual((self.drive / "radar.uf2").read_bytes(), b"uf2 file")

    async def test_a_drive_whose_serial_is_not_the_radars_is_not_written(self):
        """Review of P3AR: a new drive with the radar's port gone and the others' there was taken for the radar's."""
        self.plugged(["COM23", "COM8"], radars=["COM8"], audio=["COM29", "COM30"], drive_owner="SERIAL-OF-ANOTHER")
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertIn("not the radar's XIAO", result["words"])
        self.assertFalse(any(self.drive.iterdir()))

    async def test_beside_others_a_drive_windows_says_nothing_of_is_not_written(self):
        self.plugged(["COM23", "COM8"], radars=["COM8"], drive_owner="")
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertIn("Windows did not say", result["words"])
        self.assertFalse(any(self.drive.iterdir()))

    async def test_alone_a_drive_windows_says_nothing_of_is_not_written_either(self):
        """Review of P3AS: alone, a drive with no owner said was written; another board's could have come first."""
        self.plugged(["COM8"], drive_owner="")
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertIn("Windows did not say", result["words"])
        self.assertIn("copy radar.uf2 onto it", result["words"])
        self.assertFalse(any(self.drive.iterdir()))

    async def test_finding_the_drives_owner_never_takes_past_its_time(self):
        """Review of P3AT: up to 66 looks of up to 30 s each, the radar left in its bootloader all that while."""
        self.plugged(["COM8"], drive_owner="")
        asked = []
        real = workshop.usb_drive_serials

        def slow(timeout=30):
            asked.append(timeout)
            return {}
        mock.patch.object(workshop, "usb_drive_serials", slow).start()
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertIn("Windows did not say", result["words"])
        self.assertTrue(asked and max(asked[1:] or [0]) <= max(1.0, workshop.UF2_WAIT_S), asked)

    async def test_finding_the_drives_owner_ends_at_its_time_to_the_last_look(self):
        """Review of P3AU: the last look was given at least 0.1 s (1 s before), and a whole pause after it, past
        UF2_WAIT_S. Each look here takes all the time it is given, on a clock of the test's own (Windows' monotonic
        clock moves in steps of about 16 ms)."""
        import time
        self.plugged(["COM8"], drive_owner="")
        clock = [100.0]
        looks = []   # (when, timeout) of each look after the touch

        class Clock:
            def __getattr__(self, name):
                return getattr(time, name)

            @staticmethod
            def monotonic():
                return clock[0]

            @staticmethod
            def sleep(seconds):
                clock[0] += max(0.0, seconds)

        def slow(timeout=30):
            if self.touched:   # the look before the touch, whether Windows says at all, is not this wait's
                looks.append((clock[0], timeout))
                clock[0] += max(0.0, timeout)
            return {}
        mock.patch.object(workshop, "time", Clock()).start()
        mock.patch.object(workshop, "usb_drive_serials", slow).start()
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertIn("Windows did not say", result["words"])
        self.assertTrue(looks, "looked at least once")
        self.assertLessEqual(clock[0] - looks[0][0], workshop.UF2_WAIT_S + 1e-9, looks)

    async def test_where_windows_cannot_say_the_radar_is_not_restarted(self):
        self.plugged(["COM8"], drive_owner="NONE")
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertIn("not written automatically", result["words"])
        self.assertEqual(self.touched, [], "left running, not in its bootloader")

    async def test_a_drive_that_comes_while_the_radar_is_looked_for_stops_the_write(self):
        """Review of P3AR: looked at again just before the restart."""
        self.plugged(["COM23", "COM8"], radars=["COM8"])
        looked = []
        mock.patch.object(workshop, "uf2_drives", lambda: looked.append(1) or ([self.drive] if len(looked) > 1 else [])).start()
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertIn("started its bootloader meanwhile", result["words"])
        self.assertEqual(self.touched, [])

    async def test_another_node_gone_as_the_drive_appears_is_not_guessed_at(self):
        """The speaker node's port went too: the drive may be its, and nothing is written."""
        for gone in (["COM30"], ["COM23"]):
            with self.subTest(gone=gone):
                self.touched.clear()
                self.plugged(["COM23", "COM8"], radars=["COM8"], audio=["COM29", "COM30"], gone=gone)
                result = await self.finish(self.workshop(), "radar", image="radar.uf2")
                self.assertIn("may not be the radar's", result["words"])
                self.assertFalse(any(self.drive.iterdir()))

    async def test_a_radar_that_comes_back_saying_otherwise_is_reported(self):
        self.plugged(["COM8"])
        saying = iter((True, False))
        mock.patch.object(workshop, "says_radar", lambda port: next(saying)).start()
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertFalse(result["good"])
        self.assertIn("does not say it is a radar node", result["words"])

    async def test_a_xiao_that_does_not_say_it_is_a_radar_is_not_written(self):
        """Review of 3009a88: a XIAO with the right USB IDs and no description was taken for the radar."""
        self.plugged(["COM23"], radars=[])
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertIn("says it is a radar node", result["words"])
        self.assertEqual(self.touched, [])
        self.assertFalse(any(self.drive.iterdir()))

    async def test_a_drive_that_is_not_the_radars_is_not_written(self):
        """The radar's port is still there when a drive appears: it is some other XIAO's."""
        mock.patch.object(workshop, "says_radar", lambda port: True).start()
        mock.patch.object(workshop, "xiao_boards", lambda: {"COM8"}).start()
        mock.patch.object(workshop, "xiao_ports", lambda: ["COM8"]).start()
        mock.patch.object(workshop, "xiao_app_ports", lambda: ["COM8"]).start()
        self.radar_serial()
        mock.patch.object(workshop, "uf2_drives", lambda: [self.drive] if self.touched else []).start()
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertIn("may not be the radar's", result["words"])
        self.assertFalse(any(self.drive.iterdir()))

    async def test_a_board_that_does_not_come_back_is_reported(self):
        mock.patch.object(workshop, "says_radar", lambda port: True).start()
        mock.patch.object(workshop, "xiao_boards", lambda: {"COM8"}).start()
        mock.patch.object(workshop, "xiao_ports", lambda: [] if self.touched else ["COM8"]).start()
        mock.patch.object(workshop, "xiao_app_ports", lambda: [] if self.touched else ["COM8"]).start()
        self.radar_serial()
        mock.patch.object(workshop, "uf2_drives", lambda: [self.drive] if self.touched and not any(self.drive.iterdir()) else []).start()
        result = await self.finish(self.workshop(), "radar", image="radar.uf2")
        self.assertFalse(result["good"])
        self.assertIn("did not come back", result["words"])

    def test_practice_writes_no_radar(self):
        practice = Live()
        practice.kind = "simulator"
        self.plugged(["COM8"])
        self.assertEqual(self.workshop().begin("radar", practice, ota.Updater(), Link, None, image="radar.uf2"), workshop.NOT_LIVE)
        self.assertEqual(self.touched, [])

    def test_the_files_are_offered(self):
        self.assertEqual(self.workshop().details()["radar_images"], ["radar.uf2"])

    def test_an_installed_hub_offers_its_own_and_not_the_private_folders(self):
        """Review P2S: an installed Hub looked for the radar's builds in the developers' private folder."""
        own = self.root / "installed" / "firmware" / "radar"
        own.mkdir(parents=True)
        (own / "radar-node-2026-11-23.uf2").write_bytes(b"uf2")
        (own / "light-node-2026-11-23.uf2").write_bytes(b"light")
        made = workshop.Workshop([self.images], None, self.private, self.data, self.tree, tools=lambda: None,
                                 run=self.ran, radar_images=own)
        self.assertEqual(made.details()["radar_images"], ["radar-node-2026-11-23.uf2"])

    async def test_another_boards_software_is_neither_offered_nor_written(self):
        (self.private / workshop.XIAO_FOLDER / "light-node-1c03841-2026-11-16.uf2").write_bytes(b"light")
        (self.private / workshop.XIAO_FOLDER / "zephyr.uf2").write_bytes(b"whose?")   # a west build, any board
        self.assertEqual(self.workshop().details()["radar_images"], ["radar.uf2"])
        self.plugged(["COM8"])
        result = await self.finish(self.workshop(), "radar", image="light-node-1c03841-2026-11-16.uf2")
        self.assertFalse(result["good"])
        self.assertEqual(self.touched, [])


class Recovery(Bench):
    async def test_the_image_goes_through_the_bootloader(self):
        self.image((0, 2, 7))
        gateway = Live()

        async def restarted():
            gateway.boot_id = 2
        link = mock.Mock(send=mock.AsyncMock(), restart=restarted, close=mock.AsyncMock())
        with mock.patch.object(ota.SerialLink, "find", mock.AsyncMock(return_value=link)), mock.patch.object(gateway_wifi, "jlink_ports", lambda serial=None: ["COM9"]), \
                mock.patch.object(workshop, "POLL_S", .01), mock.patch.object(workshop, "RETURN_S", .05):
            result = await self.finish(self.workshop(), "recover", gateway, image="0.2.7")
        self.assertTrue(result["good"], result)
        self.assertIn("Restored 0.2.7", result["words"])
        self.assertEqual(gateway.boot_id, 2)

    async def recover(self, folder):
        gateway, sent = Live(), []

        async def restarted():
            gateway.boot_id = 2

        async def send(data, progress):
            sent.append(data)
        link = mock.Mock(send=send, restart=restarted, close=mock.AsyncMock())
        with mock.patch.object(ota.SerialLink, "find", mock.AsyncMock(return_value=link)), mock.patch.object(gateway_wifi, "jlink_ports", lambda serial=None: ["COM9"]), \
                mock.patch.object(workshop, "POLL_S", .01), mock.patch.object(workshop, "RETURN_S", .05):
            result = await self.finish(self.workshop(), "recover", gateway, image=folder.name)
        return result, sent

    async def test_the_bootloader_gets_the_plain_image_of_an_encrypted_build(self):
        folder = self.images / "0.2.7"
        folder.mkdir()
        (folder / "zephyr.signed.bin").write_bytes(signed((0, 2, 7)))
        (folder / "zephyr.signed.encrypted.bin").write_bytes(signed((0, 2, 7), encrypted=True))
        manifest(folder, (0, 2, 7))
        result, sent = await self.recover(folder)
        self.assertTrue(result["good"], result)
        self.assertEqual(sent, [signed((0, 2, 7))])

    async def test_an_encrypted_image_alone_is_not_written_through_the_bootloader(self):
        self.image((0, 2, 7), plain=False, encrypted=True)
        refused = self.workshop().begin("recover", Live(), ota.Updater(), Link, None, image="0.2.7", expect=EXPECT)
        self.assertIn("no zephyr.signed.bin", refused)


if __name__ == "__main__":
    unittest.main()
