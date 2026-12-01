"""Updates and USB writes after the review of 11/23: only the gateway chosen (B-013, B-029), never 0.3.19 (B-027), and
nothing new once closing has begun (B-152)."""
import asyncio
import inspect
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import gateway_wifi, ota, workshop
from s2i_hub.hub import CLOSING
from s2i_hub.rooms import DEFAULT_RADAR
from s2i_hub.settings import DEFAULTS as DEFAULT_SETTINGS
from s2i_hub.state import GatewayState
from tests.test_notes_isolated import hub_in
from tests.test_ota import Link, signed
from tests.test_workshop import EXPECT, Bench, Live, to_hex


class Bluetooth(unittest.IsolatedAsyncioTestCase):
    """B-013: every gateway advertises "S2I-Gateway", and connecting by the name reached whichever answered first. The
    user, 11/24: "蓝牙链接不要按照名字，用别的方式，我们需要确保安全性": only the address the gateway says is used."""

    async def opened(self, found, target=None, running=None):
        """found: (name, address) on the air; running: address -> the version its slot 0 runs."""
        running = running or {}
        link = ota.BleLink(target)
        made = []
        link._make = lambda address: made.append(address) or mock.Mock(connect=mock.AsyncMock())
        link.slots = mock.AsyncMock(side_effect=lambda: [{"slot": 0, "version": running.get(made[-1])}])
        on_air = [SimpleNamespace(name=name, address=address) for name, address in found]
        self.scanned = mock.AsyncMock(return_value=on_air)
        with mock.patch("bleak.BleakScanner.discover", self.scanned):
            try:
                await link.open()
            except (ota.Refused, ota.LinkLost) as error:
                return made, error
        return made, None

    async def test_a_gateway_busy_with_a_cloud_download_is_refused_in_plain_words(self):
        """Review of P3AU: the gateway refuses an upload, erase or mark (EBUSY) while a cloud release downloads into the
        same slot; the person is told why and when to try again, not an error code."""
        from smp import header
        from smp.error import MGMT_ERR
        from smp.image_management import ImageManagementErrorV1
        from smpclient.exceptions import SMPUploadError

        class Answer(ImageManagementErrorV1):
            _OP = header.OP.WRITE_RSP
            _GROUP_ID = header.GroupId.IMAGE_MANAGEMENT
            _COMMAND_ID = header.CommandId.ImageManagement.UPLOAD
        busy = Answer(rc=MGMT_ERR.EBUSY)
        link = ota.BleLink({"address": "AA:01"})

        async def refused(*args, **kwargs):
            raise SMPUploadError(busy)
            yield 0
        link.client = mock.Mock(upload=refused)
        with self.assertRaises(ota.Refused) as caught:
            await link.send(b"x", False, lambda offset: None)
        self.assertIn("downloading a cloud release", str(caught.exception))
        self.assertIn("Try again in a few minutes", str(caught.exception))
        link.client = mock.Mock(request=mock.AsyncMock(return_value=busy))
        with self.assertRaises(ota.Refused) as caught:
            await link.trial("00")
        self.assertIn("downloading a cloud release", str(caught.exception))
        other = Answer(rc=MGMT_ERR.EINVAL)
        link.client = mock.Mock(request=mock.AsyncMock(return_value=other))
        with self.assertRaises(ota.Refused) as caught:
            await link.trial("00")
        self.assertIn("The gateway refused", str(caught.exception))

    async def test_a_gateway_that_does_not_say_its_address_is_never_reached_over_bluetooth(self):
        """Before 11/24, the one gateway on the air running this room's version was used once the person said every
        other was off (alone): its name and version were all that said which it was. Now not at all, whatever is said."""
        for target in ({"version": "0.3.20"}, {"version": "0.3.20", "alone": True}):
            made, error = await self.opened([("Phone", "CC:01"), ("S2I-Gateway", "AA:01")], target, {"AA:01": "0.3.20.0"})
            self.assertIsInstance(error, ota.Refused, target)
            self.assertIn("USB", str(error))
            self.assertEqual(made, [], target)
            self.assertIsNone(target.get("address"))
            self.scanned.assert_not_called()   # nothing on the air is even looked at

    async def test_the_name_does_not_find_the_gateway(self):
        """The address alone: the gateway at it is reached whatever it calls itself, and a device called S2I-Gateway
        at another address is not."""
        made, error = await self.opened([("S2I-Gateway", "BB:02"), ("", "aa:01")], {"address": "AA:01", "version": "0.3.21"})
        self.assertIsNone(error)
        self.assertEqual(made, ["aa:01"])
        made, error = await self.opened([("S2I-Gateway", "BB:02")], {"address": "AA:01", "version": "0.3.21"})
        self.assertIsInstance(error, ota.LinkLost)
        self.assertEqual(made, [])

    async def test_a_gateway_that_says_its_address_is_found_among_others(self):
        made, error = await self.opened([("S2I-Gateway", "BB:02"), ("S2I-Gateway", "aa:01")], {"address": "AA:01", "version": "0.3.21"})
        self.assertIsNone(error)
        self.assertEqual(made, ["aa:01"])

    async def test_this_jobs_gateway_off_the_air_is_waited_for_and_no_other_used(self):
        """Review of 3009a88: the right gateway not advertising for now, or another turning up half way."""
        target = {"address": "AA:01", "version": "0.3.20"}
        made, error = await self.opened([("S2I-Gateway", "BB:02")], target, {"BB:02": "0.3.20"})
        self.assertIsInstance(error, ota.LinkLost)
        self.assertEqual(made, [])

    async def test_no_gateway_on_the_air_is_tried_again_later(self):
        made, error = await self.opened([("Phone", "CC:01")], {"address": "AA:01", "version": "0.3.21"})
        self.assertIsInstance(error, ota.LinkLost)
        self.assertEqual(made, [])

    async def test_nothing_is_sent_or_restarted_on_another_gateway_in_a_whole_update(self):
        """Through Updater: retries and the restart all go to the gateway's address, never one that turns up later."""
        target = {"address": "AA:01", "version": "0.3.20"}
        air = [[("S2I-Gateway", "AA:01")], [("S2I-Gateway", "BB:02")]]
        made, sent = [], []

        def link():
            made_link = ota.BleLink(target)
            made_link._make = lambda address: made.append(address) or mock.Mock(connect=mock.AsyncMock(), disconnect=mock.AsyncMock())
            made_link.slots = mock.AsyncMock(return_value=[{"slot": 0, "version": "0.3.20", "hash": "old", "confirmed": True}])

            async def send(data, allow_older, progress):
                sent.append(made[-1])
                raise ota.LinkLost("dropped")
            made_link.send = send
            made_link.close = mock.AsyncMock()
            return made_link

        scans = iter(air + [air[1]] * 10)
        with mock.patch("bleak.BleakScanner.discover", mock.AsyncMock(side_effect=lambda timeout: [SimpleNamespace(name=n, address=a) for n, a in next(scans)])), \
                mock.patch.object(ota, "RETRY_S", 0):
            updater = ota.Updater()
            await updater._deliver({"hash": "new", "version": "0.3.21"}, b"x", link, False)
        self.assertEqual(sent, ["AA:01"])
        self.assertNotIn("BB:02", made)


class Withdrawn(Bench):
    """B-027: 0.3.19 was taken back in 0.3.20, and nothing kept the Hub from offering it."""

    def problem(self, version, marked=False):
        folder = self.images / ".".join(map(str, version))
        folder.mkdir()
        (folder / "zephyr.signed.bin").write_bytes(signed(version))
        if marked:
            (folder / ota.WITHDRAWN_MARK).write_text("taken back", encoding="utf-8")
        return ota.read_image(folder / "zephyr.signed.bin")["problem"]

    def test_0_3_19_is_refused(self):
        self.assertIn("withdrawn", self.problem((0, 3, 19)))

    def test_a_build_whose_folder_says_withdrawn_is_refused(self):
        self.assertIn("withdrawn", self.problem((0, 3, 18), marked=True))

    def test_the_builds_either_side_are_not(self):
        self.assertIsNone(self.problem((0, 3, 20)))
        self.assertIsNone(self.problem((0, 3, 18)))

    async def test_usb_install_neither_offers_nor_writes_it(self):
        self.problem((0, 3, 19))
        bench = self.workshop()
        self.assertNotIn("0.3.19", [image["name"] for image in bench.usable_images()])
        reason = bench.begin("install", Live(), ota.Updater(), Link, None, image="0.3.19", expect=EXPECT)
        self.assertIsNotNone(reason)
        self.assertEqual(self.commands, [])


class OwnJLink(Bench):
    """B-029: recovery wrote the first bootloader that answered, whichever board it was."""

    async def test_recovery_looks_only_on_this_gateways_jlink(self):
        self.image((0, 2, 7))
        gateway, asked = Live(), []

        async def restarted():
            gateway.boot_id = 2

        def ports(serial=None):
            asked.append(serial)
            return ["COM9"]
        link = mock.Mock(send=mock.AsyncMock(), restart=restarted, close=mock.AsyncMock())
        with mock.patch.object(ota.SerialLink, "find", mock.AsyncMock(return_value=link)), \
                mock.patch.object(gateway_wifi, "jlink_ports", ports), \
                mock.patch.object(workshop, "POLL_S", .01), mock.patch.object(workshop, "RETURN_S", .05):
            result = await self.finish(self.workshop(), "recover", gateway, image="0.2.7")
        self.assertTrue(result["good"], result)
        self.assertEqual(asked, [EXPECT["jlink"]])

    async def test_recovery_of_a_gateway_never_seen_on_usb_is_refused(self):
        self.image((0, 2, 7))
        reason = self.workshop().begin("recover", Live(), ota.Updater(), Link, None, image="0.2.7", expect={"serial": "F4CE36001658"})
        self.assertIn("never seen this gateway on USB", reason)

    def which(self, board, expect, whole=False, said=None, ports=("COM9",)):
        bench = self.workshop()
        # ids as boards.py keeps them (review of P3BV)
        bench.known_jlinks = lambda: [{"id": "gateway:F4CE36001658", "usb": "1050764645", "kind": "gateway"},
                                      {"id": "gateway:AB12CD34EF56", "usb": "1050111111", "kind": "gateway"}]
        asked = []
        shell = mock.Mock()
        with mock.patch.object(gateway_wifi, "jlink_ports", lambda serial=None: list(ports)), \
                mock.patch.object(gateway_wifi, "usb_shell", lambda port=None: asked.append(port) or shell), \
                mock.patch.object(gateway_wifi, "identify", lambda s: said or {}):
            try:
                bench._which(board, expect, whole)
            except ValueError as error:
                self.asked = asked
                return str(error)
        self.asked = asked
        return None

    def test_only_this_gateways_board_is_written(self):
        self.assertIsNone(self.which("001050764645", EXPECT))
        self.assertIn("another gateway", self.which("1050111111", EXPECT))
        self.assertIn("another gateway", self.which("1050111111", EXPECT, whole=True))   # New board too
        self.assertIn("not this gateway", self.which("1050999999", EXPECT))

    def test_a_board_never_seen_on_usb_is_asked_who_it_is_on_its_own_jlink(self):
        expect = {"serial": "F4CE36001658", "jlink": None}
        self.assertIsNone(self.which("1050999999", expect, said={"serial": "F4CE36001658", "jlink": "001050999999"}))
        self.assertEqual(self.asked, ["COM9"])
        self.assertIn("not this gateway", self.which("1050999999", expect, said={"serial": "0000AAAA0000", "jlink": "1050999999"}))
        self.assertIn("did not say which gateway", self.which("1050999999", expect, said={}))

    def test_a_board_whose_jlink_has_no_port_is_not_answered_for_by_another(self):
        """Review of 3009a88: with no port for the board's J-Link, any J-Link's shell was asked, and another
        board answered for the one to be written."""
        self.assertIn("did not say which gateway", self.which("1050999999", {"serial": "F4CE36001658", "jlink": None},
                                                               said={"serial": "F4CE36001658"}, ports=()))
        self.assertEqual(self.asked, [])

    def test_the_board_that_answers_must_be_the_one_written(self):
        self.assertIn("not the one that would be written", self.which("1050999999", {"serial": "F4CE36001658", "jlink": None},
                                                                      said={"serial": "F4CE36001658", "jlink": "1050222222"}))

    def test_new_board_is_not_for_a_board_running_as_another_gateway(self):
        """Review of 3009a88: an unregistered gateway, running, passed as a new board."""
        self.assertIsNone(self.which("1050999999", {"serial": None, "jlink": None}, whole=True))   # nothing answers: new
        self.assertIn("running this project's gateway firmware as another gateway", self.which("1050999999", {"serial": "F4CE36001658", "jlink": None},
                                                                   whole=True, said={"serial": "0000AAAA0000"}))
        self.assertIsNone(self.which("1050999999", {"serial": "F4CE36001658", "jlink": None}, whole=True,
                                     said={"serial": "F4CE36001658"}))

    def test_jlink_ports_by_serial(self):
        found = [SimpleNamespace(device="COM12", vid=gateway_wifi.SEGGER_VID, serial_number="001050111111"),
                 SimpleNamespace(device="COM9", vid=gateway_wifi.SEGGER_VID, serial_number="001050764645"),
                 SimpleNamespace(device="COM3", vid=0x1234, serial_number="001050764645")]
        with mock.patch("serial.tools.list_ports.comports", return_value=found):
            self.assertEqual(gateway_wifi.jlink_ports("1050764645"), ["COM9"])
            self.assertEqual(gateway_wifi.jlink_ports(), ["COM12", "COM9"])


class Files(Bench):
    """Review of 3009a88: the list checked one file of a build, USB wrote another, and a New board install
    found a file missing only after writing the first."""

    def refused(self, job="install", whole=False):
        return self.workshop().begin(job, Live(), ota.Updater(), Link, None, image="0.2.7", whole=whole, expect=EXPECT)

    def test_a_hex_from_another_build_is_refused_before_writing(self):
        self.image((0, 2, 7))
        (self.images / "0.2.7" / "zephyr.signed.hex").write_text(to_hex(signed((0, 2, 6))))
        self.assertIn("zephyr.signed.hex holds 0.2.6", self.refused())
        self.assertEqual(self.commands, [])

    def test_a_hex_of_the_same_version_but_other_code_is_refused(self):
        self.image((0, 2, 7))
        (self.images / "0.2.7" / "zephyr.signed.hex").write_text(to_hex(signed((0, 2, 7), body=bytes(64))))
        self.assertIn("another 0.2.7", self.refused())

    def test_a_hex_cut_short_or_damaged_is_refused(self):
        self.image((0, 2, 7))
        hex_file = self.images / "0.2.7" / "zephyr.signed.hex"
        lines = hex_file.read_text().splitlines()
        hex_file.write_text("\n".join(lines[:len(lines) // 2]) + "\n")
        self.assertIsNotNone(self.refused())
        hex_file.write_text("\n".join(lines[:3] + [lines[3][:-2] + "00"] + lines[4:]) + "\n")
        self.assertIn("zephyr.signed.hex", self.refused())

    def test_a_new_board_install_with_a_file_missing_or_damaged_writes_nothing(self):
        self.image((0, 2, 7), whole=True)
        (self.images / "0.2.7" / "radio.hex").unlink()
        self.assertIn("no radio.hex", self.refused(whole=True))
        (self.images / "0.2.7" / "radio.hex").write_text(":1000000001\n")
        self.assertIn("radio.hex", self.refused(whole=True))
        self.assertEqual(self.commands, [])

    def test_a_file_that_is_not_what_the_build_made_is_refused(self):
        self.image((0, 2, 7))
        folder = self.images / "0.2.7"
        import hashlib
        import json
        files = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.iterdir()}
        (folder / workshop.MANIFEST_FILE).write_text(json.dumps({"version": "0.2.7", "files": files}))
        hex_file = folder / "zephyr.signed.hex"
        hex_file.write_text(hex_file.read_text() + "\n")   # the same image, another file
        self.assertIn("is not the file this build made", self.refused())

    def test_recovery_checks_the_file_the_bootloader_gets(self):
        self.image((0, 2, 7), encrypted=True)
        (self.images / "0.2.7" / "zephyr.signed.bin").write_bytes(signed((0, 2, 6)))
        self.assertIn("zephyr.signed.bin holds 0.2.6", self.refused("recover"))

    def test_a_withdrawn_folder_is_refused_for_recovery_too(self):
        self.image((0, 2, 7))
        (self.images / "0.2.7" / ota.WITHDRAWN_MARK).write_text("x")
        self.assertIsNotNone(self.refused("recover"))


class Keys(Bench):
    """Review of 3009a88: the team's software was let onto a board this Hub had given its own bootloader."""

    def test_the_teams_software_is_refused_on_a_board_with_this_computers_bootloader(self):
        self.image((0, 2, 7))
        bench = self.workshop()
        bench.results["boards"] = {EXPECT["jlink"]: "ab" * 32}
        for job in ("install", "recover"):
            self.assertIn("holds this computer's own key", bench.begin(job, Live(), ota.Updater(), Link, None, image="0.2.7", expect=EXPECT))

    def test_the_same_key_goes_on(self):
        own = "ab" * 32
        (self.private / workshop.KEY_HASH_FILE).write_text(own)
        self.image((0, 2, 7), key=own)
        bench = self.workshop()
        bench.results["boards"] = {EXPECT["jlink"]: own}
        self.assertIsNone(bench._wrong_key("0.2.7", EXPECT["jlink"]))
        self.assertIn("does not know which key", bench._wrong_key("0.2.7", "1050111111"))   # nothing says, of another board
        # the board says its software was started with the team's key: its bootloader holds that, not this computer's
        self.assertIn("own key", bench._wrong_key("0.2.7", "1050111111", ota.TEAM_KEY_HASH))
        self.assertIsNone(bench._wrong_key("0.2.7", "1050111111", own))

    def test_only_the_key_the_board_says_started_it_counts(self):
        """Review 8 (B-029): one build may be signed with either key, so the build a board runs said nothing of
        its bootloader's key. Only the key hash its running software carries, matching exactly one key here, does."""
        own = "ab" * 32
        (self.private / workshop.KEY_HASH_FILE).write_text(own)
        self.image((0, 2, 7), key=own)
        bench = self.workshop()
        self.assertIn("does not know which key", bench._wrong_key("0.2.7", "1050111111", "cd" * 32))   # no key of ours
        # Review 9: three bytes of the hash said only which of this computer's keys it might be
        self.assertIsNone(bench._held_key("1050111111", ota.TEAM_KEY_HASH[:6]))
        self.assertIsNone(bench._held_key("1050111111", own[:6]))


class Identity(unittest.TestCase):
    def test_a_gateway_that_says_its_own_address_is_known_by_it(self):
        from s2i_hub import protocol as p
        packet = p.decode(p.envelope(p.IDENTITY, p.encode_identity("F4CE36001658", own=("D4:3A:2C:11:22:33", 1))))
        self.assertEqual((packet["ble"], packet["serial"]), ("D4:3A:2C:11:22:33", "F4CE36001658"))

    def test_an_older_gateway_says_none(self):
        from s2i_hub import protocol as p
        self.assertIsNone(p.decode(p.envelope(p.IDENTITY, p.encode_identity("F4CE36001658")))["ble"])

    def test_the_hubs_bluetooth_link_for_a_room_is_to_its_gateway(self):
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
                state.version = "0.3.21"
                hub.states[state.id] = state
                hub.gateway_ble[state.id] = "D4:3A:2C:11:22:33"
                with mock.patch.object(ota.BleLink, "__init__", lambda link, target=None: setattr(link, "target", target)):
                    first, second = hub._ble_link("gw-1")(), hub._ble_link("gw-1")()
                return first.target, second.target
        first, second = asyncio.run(run())
        self.assertEqual(first, {"address": "D4:3A:2C:11:22:33", "version": "0.3.21"})
        self.assertIsNot(first, second)   # each job its own; every link of one job shares one


class UsbTarget(unittest.TestCase):
    """Review of P3BV: the Hub passed its own board id, "gateway:F4CE…", where the board's device serial was compared,
    so a board that said which gateway it was never matched, and New board went to the board beside it."""

    def test_the_workshop_is_told_the_board_id_and_its_serial_apart(self):
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
                hub.states[state.id] = state
                hub.boards.seen("gateway", "F4CE36001658", 1, usb="001050764645")
                hub.gateway_boards["gw-1"] = "gateway:F4CE36001658"
                told = []
                with mock.patch.object(hub.workshop, "begin", lambda *a: told.append(a[-1]) or None):
                    hub.start_software("gw-1", "install", "0.3.22", False)
                    if "jlink" in inspect.signature(hub.start_software).parameters:
                        hub.start_software("gw-1", "install", "0.3.22", True, True, "1050700002")
                return told
        told = asyncio.run(run())
        self.assertEqual(told[0], {"board": "gateway:F4CE36001658", "serial": "F4CE36001658", "jlink": "001050764645",
                                   "chosen": None})
        self.assertEqual(len(told), 2, "the board chosen as the new one is passed on")
        self.assertEqual(told[1]["chosen"], "1050700002")

    def hub_with_boards(self, folder, plugged, bound=True):
        hub = hub_in(folder)
        state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
        hub.states[state.id] = state
        hub.boards.seen("gateway", "F4CE36001658", 1, usb="001050764645")
        hub.boards.seen("gateway", "F4CE360016BC", 1, usb="001050785123")
        if bound:
            hub.gateway_boards["gw-1"] = "gateway:F4CE36001658"
        hub.workshop.jlinks = lambda *a, **k: list(plugged)
        return hub

    def test_the_boards_offered_as_new_are_the_ones_the_workshop_takes(self):
        """Review of P3BW: the page offered boards the Hub then refused, and let a choice not made through."""
        plugged = ["001050764645", "001050785123", "1050700002"]
        found = {}
        for bound in (True, False):
            with tempfile.TemporaryDirectory() as folder:
                hub = self.hub_with_boards(folder, plugged, bound)
                if "gateway_id" not in inspect.signature(hub.usb_boards).parameters:
                    self.fail("the boards on USB are not told for a room")
                found[bound] = hub.usb_boards("gw-1")
        self.assertEqual([(b["this"], b["can"]) for b in found[True]], [(True, True), (False, False), (False, False)])
        self.assertEqual([(b["this"], b["can"]) for b in found[False]], [(False, False), (False, False), (False, True)])

    def test_a_new_board_needs_a_board_chosen_and_names_it_in_the_question(self):
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = self.hub_with_boards(folder, ["001050764645"])
                with mock.patch.object(hub.workshop, "begin", lambda *a: None):
                    none = hub.start_software("gw-1", "install", "0.3.22", True)
                    if "jlink" not in inspect.signature(hub.start_software).parameters:
                        return none, "", ""
                    own = hub.start_software("gw-1", "install", "0.3.22", True, False, "001050764645")
                    other = hub.start_software("gw-1", "install", "0.3.22", True, False, "1050700002")
                return none, own, other
        none, own, other = asyncio.run(run())
        self.assertIsNone(getattr(none, "confirm", None), "not asked to confirm with no board chosen")
        self.assertIn("Choose which one is the new board", none)
        self.assertEqual(getattr(own, "confirm", None), "new_board")
        self.assertIn("J-Link 001050764645", own)
        self.assertIn("this room's gateway", own)
        self.assertIn("J-Link 1050700002", other)
        self.assertNotIn("this room's gateway,", other)

    def test_a_wifi_change_for_a_room_with_no_board_goes_to_the_board_shown(self):
        """Review of P3BW: a room with no board known, the panel showed A; with only B plugged in, Forget went to B."""
        from fastapi import HTTPException
        from s2i_hub import api

        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                hub.states["gw-1"] = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
                calls = []
                wifi = SimpleNamespace(usb=None, forget=lambda ssid, expect=None, jlink=None, seen=None: calls.append((ssid, expect, jlink)) or [])
                hub.wifi_for = lambda gateway: wifi
                app = api.create_app(hub)
                forget = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/api/wifi/{gateway}/forget")
                refused = None
                with mock.patch.object(api.gateway_wifi, "computer_network", lambda: None):
                    try:
                        await forget(gateway="gw-1", choice=api.WifiChoice(ssid="Phone"))
                    except HTTPException as error:
                        refused = error.status_code
                    if "seen_jlink" in api.WifiChoice.model_fields:
                        await forget(gateway="gw-1", choice=api.WifiChoice(ssid="Phone", seen_jlink="001050764645"))
                return refused, calls
        refused, calls = asyncio.run(run())
        self.assertEqual(refused, 409, "nothing to go by: refused")
        self.assertEqual(calls, [("Phone", None, "001050764645")])

    def wifi_rooms(self, folder, boards):
        """Two rooms with no board known, sharing one GatewayWifi as every real room does; boards: the shells the
        cable gives, one after another, each saying who it is."""
        from s2i_hub.gateway_wifi import GatewayWifi, Network, PracticeShell

        class Says(PracticeShell):
            def __init__(self, serial, networks):
                super().__init__(networks)
                self.serial, self.deleted = serial, []

            def run(self, command, answer_s=None, until=None):
                if command == "s2i diagnostics":
                    return f"Device={self.serial} type=s2i-gateway version=0.3.22\r\nuart:~$ "
                if command.startswith("wifi cred delete"):
                    self.deleted.append(command)
                return super().run(command, answer_s, until)
        hub = hub_in(folder)
        for gid in ("gw-1", "gw-2"):
            hub.states[gid] = GatewayState(gid, "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
        made = {name: Says(name, [Network("Shared", "WPA2-PSK", "p1"), Network(f"{name}-only", "WPA2-PSK", "p2")])
                for name in boards}
        order = list(boards)
        hub.wifi = GatewayWifi(lambda: made[order.pop(0) if len(order) > 1 else order[0]])
        return hub, made

    def test_a_rooms_networks_go_out_with_the_board_they_came_from(self):
        """Review of P3BX: room 1 read A and waited on the computer's network; room 2 read B meanwhile; room 1's answer
        went out with B, and its Forget went to B."""
        import threading
        from s2i_hub import api
        waiting, release, calls = threading.Event(), threading.Event(), []

        def computer():
            calls.append(1)
            if len(calls) == 1:
                waiting.set()
                release.wait(5)
            return None

        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub, made = self.wifi_rooms(folder, ["AAAA0001", "BBBB0002"])
                app = api.create_app(hub)
                listed = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/api/wifi/{gateway}"
                              and "GET" in getattr(r, "methods", ()))
                with mock.patch.object(api.gateway_wifi, "computer_network", computer):
                    first = asyncio.create_task(listed(gateway="gw-1"))
                    await asyncio.to_thread(waiting.wait, 5)
                    second = await listed(gateway="gw-2")
                    release.set()
                    return await first, second
        first, second = asyncio.run(run())
        self.assertEqual([n["ssid"] for n in first["networks"]], ["Shared", "AAAA0001-only"])
        self.assertEqual((first["usb"] or {}).get("serial"), "AAAA0001")
        self.assertEqual((second["usb"] or {}).get("serial"), "BBBB0002")

    def test_a_change_made_for_the_board_shown_never_goes_to_the_rooms_new_board(self):
        """Review of P3BX: the page showed A for a room with no board; the room took B before the change; the change
        went to B."""
        from fastapi import HTTPException
        from s2i_hub import api

        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                hub.states["gw-1"] = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
                hub.gateway_boards["gw-1"] = "gateway:BBBB0002"   # the room has taken B since the page looked
                calls = []
                wifi = SimpleNamespace(usb=None, forget=lambda ssid, expect=None, jlink=None, seen=None: calls.append((expect, jlink)) or [])
                hub.wifi_for = lambda gateway: wifi
                app = api.create_app(hub)
                forget = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/api/wifi/{gateway}/forget")
                refused = None
                with mock.patch.object(api.gateway_wifi, "computer_network", lambda: None):
                    try:
                        await forget(gateway="gw-1", choice=api.WifiChoice(ssid="Shared", seen_serial="AAAA0001",
                                                                            seen_jlink="1050700001"))
                    except HTTPException as error:
                        refused = error.status_code
                    await forget(gateway="gw-1", choice=api.WifiChoice(ssid="Shared", seen_jlink="1050700001"))
                return refused, calls
        refused, calls = asyncio.run(run())
        self.assertEqual(refused, 409)
        # a J-Link alone said: only that board is opened, and it must say it is the room's B (usb_shell)
        self.assertEqual(calls, [("BBBB0002", "1050700001")])

    def test_a_scan_that_hears_another_board_shows_that_boards_networks_before_any_change(self):
        """Review of P3BZ: a room with no board known showed A; B was plugged in and Look for networks heard B. The
        page took B for its changes while A's saved list and name stood, and Forget on A's "Shared" went to B."""
        from fastapi import HTTPException
        from s2i_hub import api
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        from tests.test_review15 import run_js
        out = run_js("wifi_scan_board_change.js", "wifi-panel.js")
        b = {"serial": "BBBB0002", "jlink": "102"}
        self.assertEqual(out["a_shown"]["rows"], ["A-saved", "Shared"])
        self.assertEqual((out["while_reading"]["rows"], out["while_reading"]["seen"]), ([], None),
                         "nothing to change while B's own list is read")
        self.assertEqual(out["b_read"], {"saved": ["B-saved", "Shared"], "near": ["B-near"],
                                         "rows": ["B-saved", "Shared", "B-near"], "seen": b,
                                         "here": "A gateway FallSentry has not seen on Wi-Fi yet is plugged in by USB (J-Link 102). "})
        self.assertEqual([(w["path"], w["seen_serial"]) for w in out["writes"]],
                         [("/forget", "AAAA0001"), ("/forget", "BBBB0002")], "each row says the board it was drawn for")

        async def run():   # the same two changes given to the Hub, only B on the cable
            with tempfile.TemporaryDirectory() as folder:
                hub, made = self.wifi_rooms(folder, ["BBBB0002"])
                app = api.create_app(hub)
                forget = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/api/wifi/{gateway}/forget")
                held = []
                with mock.patch.object(api.gateway_wifi, "computer_network", lambda: None):
                    for write in out["writes"]:
                        try:
                            await forget(gateway="gw-1", choice=api.WifiChoice(ssid=write["ssid"], seen_serial=write["seen_serial"],
                                                                                seen_jlink=write["seen_jlink"]))
                            answer = "done"
                        except HTTPException as error:
                            answer = error.status_code
                        held.append((answer, [n.ssid for n in made["BBBB0002"].networks]))
                return held
        self.assertEqual(asyncio.run(run()), [(409, ["Shared", "BBBB0002-only"]), ("done", ["BBBB0002-only"])],
                         "A's row changes nothing on B; B's own row is B's to change")

    def test_the_page_can_list_the_boards_on_usb(self):
        from fastapi.testclient import TestClient
        from s2i_hub.api import create_app
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            hub.boards.seen("gateway", "F4CE36001658", 1, usb="001050764645")
            name = hub.boards.boards["gateway:F4CE36001658"]["name"]
            with mock.patch.object(hub.workshop, "jlinks", lambda *a, **k: ["001050764645", "1050700002"], create=True):
                answer = TestClient(create_app(hub)).get("/api/software/boards")
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer.json(), [{"jlink": "001050764645", "gateway": name, "this": False, "can": False},
                                         {"jlink": "1050700002", "gateway": None, "this": False, "can": True}])


class Closing(unittest.TestCase):
    """B-152: once /api/quit or /api/close had checked nothing was writing, an update could still start while it closed."""

    def test_nothing_new_starts_writing_once_closing_has_begun(self):
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = hub_in(folder)
                state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
                hub.states[state.id] = state
                hub.closing = True
                return (hub.start_update("gw-1", "0.3.20", False), hub.start_software("gw-1", "install", "0.3.20", False),
                        hub.start_software("gw-1", "recover", "0.3.20", False))
        self.assertEqual(asyncio.run(run()), (CLOSING, CLOSING, CLOSING))


class Confirmed(unittest.TestCase):
    """Review of 34a9450: what only the person can say is asked on the page before going on."""

    def hub(self, folder, ble=None):
        hub = hub_in(folder)
        state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
        state.version, state.connected, state.info_ms = "0.3.20", True, 0   # said on this link
        hub.states[state.id] = state
        hub.gateway_ble[state.id] = ble
        hub.identified[state.id] = "board-1"   # 0.3.16 on, it has said which board it is
        return hub

    def test_a_gateway_that_does_not_say_its_bluetooth_address_is_sent_to_usb(self):
        """The user, 11/24 (B-013): no Bluetooth update, nor Software job over Bluetooth, for a gateway that does not
        say its address; nothing on the page lifts it (it once asked whether every other gateway was off)."""
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = self.hub(folder)
                image = {"name": "0.3.21", "version": "0.3.21", "problem": None, "file": str(Path(folder) / "x.bin"), "hash": "h"}
                Path(image["file"]).write_bytes(b"x")
                started = mock.Mock()
                with mock.patch.object(hub, "images", lambda gid: [image]), mock.patch.object(ota, "check_signed", lambda *a, **k: None), \
                        mock.patch.object(hub.updater, "start", started):
                    refused = hub.start_update("gw-1", "0.3.21", False)
                    refused_job = hub.start_software("gw-1", "slots", None, False)
                    hub.gateway_ble["gw-1"] = "D4:3A:2C:11:22:33"
                    went = hub.start_update("gw-1", "0.3.21", False)
                return refused, refused_job, went, started.call_count
        refused, refused_job, went, started = asyncio.run(run())
        for answer in (refused, refused_job):
            self.assertIsInstance(answer, str)
            self.assertIn("USB", answer)
        self.assertIsNone(went)
        self.assertEqual(started, 1, "only the one with an address")

    def test_a_new_board_install_asks_first(self):
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                # a board chosen, as the page must (review of P3BW)
                return self.hub(folder, ble="D4:3A:2C:11:22:33").start_software("gw-1", "install", "0.3.21", True, False,
                                                                                 "1050700002")
        asked = asyncio.run(run())
        self.assertEqual(getattr(asked, "confirm", None), "new_board")

    def test_the_page_is_told_what_to_confirm(self):
        from fastapi.testclient import TestClient
        from s2i_hub.api import create_app
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder)
            with mock.patch.object(hub, "start_software", lambda *a, **k: ota.NeedsConfirm("A new board?", "new_board")):
                answer = TestClient(create_app(hub)).post("/api/software", json={"gateway": "gw-1", "job": "install", "whole": True})
        self.assertEqual(answer.status_code, 409)
        self.assertEqual(answer.json()["detail"], {"words": "A new board?", "confirm": "new_board"})

    def test_bluetooth_without_an_address_writes_nothing(self):
        async def run():
            link = ota.BleLink({"version": "0.3.20"})
            link._make = mock.Mock()
            with mock.patch("bleak.BleakScanner.discover", mock.AsyncMock(return_value=[SimpleNamespace(name="S2I-Gateway", address="AA:01")])):
                with self.assertRaises(ota.Refused):
                    await link.open()
            return link._make.call_count
        self.assertEqual(asyncio.run(run()), 0)


class Manifest(Bench):
    def refused(self, job="install"):
        return self.workshop().begin(job, Live(), ota.Updater(), Link, None, image="0.2.7", expect=EXPECT)

    def test_a_build_without_its_list_of_files_writes_nothing(self):
        self.image((0, 2, 7))
        (self.images / "0.2.7" / workshop.MANIFEST_FILE).unlink()
        self.assertIn("no manifest.json", self.refused())

    def test_a_file_the_list_does_not_name_writes_nothing(self):
        import json
        self.image((0, 2, 7))
        path = self.images / "0.2.7" / workshop.MANIFEST_FILE
        made = json.loads(path.read_text())
        del made["files"]["zephyr.signed.hex"]
        path.write_text(json.dumps(made))
        self.assertIn("does not list zephyr.signed.hex", self.refused())

    def test_a_list_for_another_version_writes_nothing(self):
        import json
        self.image((0, 2, 7))
        path = self.images / "0.2.7" / workshop.MANIFEST_FILE
        path.write_text(json.dumps({**json.loads(path.read_text()), "version": "0.2.6"}))
        self.assertIn("for another version", self.refused())

    def test_recovery_with_an_unencrypted_file_signed_by_another_key_writes_nothing(self):
        self.image((0, 2, 7), encrypted=True)
        folder = self.images / "0.2.7"
        (folder / "zephyr.signed.bin").write_bytes(signed((0, 2, 7), key="11" * 32))
        self.assertIsNotNone(self.refused("recover"))


class AskingTheBoard(Bench):
    def test_a_port_that_will_not_open_is_not_a_board_that_said_nothing(self):
        def busy(port=None):
            raise gateway_wifi.WifiError("access denied")
        with mock.patch.object(gateway_wifi, "jlink_ports", lambda serial=None: ["COM9"]),                 mock.patch.object(gateway_wifi, "usb_shell", busy):
            with self.assertRaises(ValueError) as said:
                self.workshop()._which("1050999999", {"serial": None, "jlink": None}, True)
        self.assertIn("could not ask the board", str(said.exception))


BUILD_A = "aaaaaaaaaaaaaaaa" + "11" * 12   # a build's GNU build id, as its manifest keeps it
BUILD_B = "bbbbbbbbbbbbbbbb" + "22" * 12   # another build of the same version


class KeepTrial(unittest.TestCase):
    """B-057: a trial image keeps itself only once the Hub, having read which board it is and its very build, says to
    keep it (review 8: the version alone kept another build of it)."""

    def keep(self, version, build, images, identified=True, target=None, board="board-1", busy=True):
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
            hub.states[state.id] = state
            sent = []
            hub.sources[state.id] = SimpleNamespace(send=lambda kind, payload: sent.append((kind, payload)) or True)
            if identified:
                hub.identified[state.id] = "board-1"
            if target is not None:
                hub.update_target = (state.id, target, board)
                if busy:
                    hub.updater.task = SimpleNamespace(done=lambda: False)   # an update under way
            with mock.patch.object(hub, "images", lambda gid: images):
                hub._keep_image(state, version, build)
            return sent

    def test_the_very_build_is_kept(self):
        from s2i_hub import protocol
        sent = self.keep("0.3.21", BUILD_A[:16], [{"version": "0.3.21", "problem": None, "build_id": BUILD_A}])
        self.assertEqual(sent, [(protocol.KEEP_IMAGE, bytes([1, 0, 3, 21]) + bytes.fromhex(BUILD_A[:16]))])

    def test_another_build_of_the_same_version_is_not(self):
        self.assertEqual(self.keep("0.3.21", BUILD_B[:16], [{"version": "0.3.21", "problem": None, "build_id": BUILD_A}]), [])

    def test_a_build_known_only_by_its_version_is_not(self):
        self.assertEqual(self.keep("0.3.21", BUILD_A[:16], [{"version": "0.3.21", "problem": None, "build_id": None}]), [])

    def test_nothing_is_kept_before_the_link_says_which_board_it_is(self):
        images = [{"version": "0.3.21", "problem": None, "build_id": BUILD_A}]
        self.assertEqual(self.keep("0.3.21", BUILD_A[:16], images, identified=False), [])

    def test_during_an_update_only_the_build_sent_is_kept(self):
        here = [{"version": "0.3.21", "problem": None, "build_id": BUILD_A}, {"version": "0.3.21", "problem": None, "build_id": BUILD_B}]
        sent_b = {"version": "0.3.21", "problem": None, "build_id": BUILD_B}
        self.assertEqual(self.keep("0.3.21", BUILD_A[:16], here, target=sent_b), [])
        self.assertEqual(len(self.keep("0.3.21", BUILD_B[:16], here, target=sent_b)), 1)

    def test_software_the_hub_does_not_know_or_withdrew_is_not(self):
        self.assertEqual(self.keep("0.3.22", BUILD_A[:16], [{"version": "0.3.21", "problem": None, "build_id": BUILD_A}]), [])
        self.assertEqual(self.keep("0.3.19", BUILD_A[:16], [{"version": "0.3.19", "problem": "0.3.19 was withdrawn",
                                                             "build_id": BUILD_A}]), [])

    def test_during_an_update_only_the_board_it_began_on_keeps_it(self):
        """Review 9: another board on the link, trying the very build, was told to keep it."""
        sent = {"version": "0.3.21", "problem": None, "build_id": BUILD_A}
        self.assertEqual(self.keep("0.3.21", BUILD_A[:16], [sent], target=sent, board="board-2"), [])
        self.assertEqual(len(self.keep("0.3.21", BUILD_A[:16], [sent], target=sent, board="board-1")), 1)

    def test_an_update_waits_for_this_link_to_say_its_software(self):
        """Review 11: with no word on this link yet, the last link's version let an update start."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
            state.connection(True, 5_000)
            state.version, state.info_ms = "0.3.21", 1_000   # said before this link
            hub.states[state.id] = state
            hub.gateway_ble[state.id] = "AA:BB:CC:DD:EE:FF"
            hub.on_connection(state.id, True)
            self.assertNotIn(state.id, hub.gateway_ble, "the last link's address goes with it")
            with mock.patch.object(hub, "images", lambda gid: [{"name": "0.3.22", "version": "0.3.22", "problem": None}]):
                self.assertIn("which software", hub.start_update(state.id, "0.3.22", False))

    def test_after_an_update_that_failed_for_another_board_that_board_is_still_not_kept(self):
        """Review 10: once the update had ended, the wrong board was kept by the ordinary path."""
        sent = {"version": "0.3.21", "problem": None, "build_id": BUILD_A}
        self.assertEqual(self.keep("0.3.21", BUILD_A[:16], [sent], target=sent, board="board-2", busy=False), [])

    def test_an_update_waits_for_the_gateway_to_say_which_board_it_is(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
            state.connected, state.version, state.info_ms = True, "0.3.20", 0
            hub.states[state.id] = state
            with mock.patch.object(hub, "images", lambda gid: [{"name": "0.3.21", "version": "0.3.21", "problem": None}]):
                why = hub.start_update(state.id, "0.3.21", False)
            self.assertIn("which board", why)

    def test_the_link_says_again_which_board_it_is_after_every_reconnect(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
            hub.states[state.id] = state
            hub.identified[state.id] = "board-1"
            hub.on_connection(state.id, False)
            self.assertNotIn(state.id, hub.identified)
            hub.identified[state.id] = "board-1"
            hub.on_connection(state.id, True)
            self.assertNotIn(state.id, hub.identified, "a new link starts not knowing")


class BootKeyAskedAgain(unittest.TestCase):
    def test_a_boot_key_that_did_not_come_is_asked_for_a_few_times(self):
        """Review 10: a confirmed 0.3.21 whose BOOT_KEY was lost was never asked again on that link."""
        from s2i_hub import protocol
        state = GatewayState("gw-1", "gateway", "x", [], DEFAULT_SETTINGS, {**DEFAULT_RADAR, "height": 1.63})
        state.connection(True, 1_000)
        state.packet({"kind": protocol.GATEWAY_INFO, "version": "0.3.21", "confirmed": True, "build_id": "aa" * 8,
                      "gateway_boot_id": 1, "gateway_seq": 1, "gateway_uptime_ms": 1000}, 1_100)
        asks = [state.wants_info() for _ in range(7)]
        self.assertEqual(asks, [True] * 5 + [False] * 2, "a few times, not for ever")
        state.packet({"kind": protocol.BOOT_KEY, "boot_key": "ab" * 32, "gateway_boot_id": 1, "gateway_seq": 2,
                      "gateway_uptime_ms": 1100}, 1_200)
        self.assertEqual(state.boot_key, "ab" * 32)
        state.connection(False, 2_000)
        state.connection(True, 3_000)
        self.assertIsNone(state.boot_key, "said again on the next link")


class SameBuild(unittest.TestCase):
    """The one test for keeping a trial image and for an update's success (review 8, B-057)."""

    def test_the_version_and_the_build_where_it_is_known(self):
        image = {"version": "0.3.21", "build_id": BUILD_A}
        self.assertTrue(ota.same_build(image, "0.3.21", BUILD_A[:16]))
        self.assertTrue(ota.same_build(image, "0.3.21.0", BUILD_A[:16]))
        self.assertFalse(ota.same_build(image, "0.3.21", BUILD_B[:16]))
        self.assertFalse(ota.same_build(image, "0.3.21", "0" * 16))
        self.assertFalse(ota.same_build(image, "0.3.21", None))
        self.assertFalse(ota.same_build(image, "0.3.20", BUILD_A[:16]))
        self.assertTrue(ota.same_build({"version": "0.3.5", "build_id": None}, "0.3.5", "0" * 16), "an old build, by version")

    def test_a_manifest_says_the_build_only_of_the_file_it_lists(self):
        import hashlib
        import json
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "zephyr.signed.bin"
            path.write_bytes(b"image")
            digest = hashlib.sha256(b"image").hexdigest()
            (Path(folder) / ota.MANIFEST_FILE).write_text(json.dumps({"files": {"zephyr.signed.bin": digest}, "build_id": BUILD_A}))
            self.assertEqual(ota.manifest_build_id(path, digest), BUILD_A)
            self.assertIsNone(ota.manifest_build_id(path, "0" * 64), "another file of that name")


class UpdateSucceeds(unittest.IsolatedAsyncioTestCase):
    async def test_a_restart_as_the_last_of_it_came_is_seen(self):
        """B-148: the start it was on was taken once sending was over; restarted as the last of it came in, it was on its
        new start already, and the update was said not to have restarted."""
        updater = ota.Updater()
        updater.state = {"stage": ota.SENDING, "before": "0.3.20"}
        gateway = SimpleNamespace(boot_id=1, build_id="cc" * 8, version="0.3.20", confirmed=True, connected=True, board=None)

        async def delivered(*_):
            gateway.boot_id, gateway.version, gateway.build_id = 2, "0.3.21", BUILD_A[:16]   # restarted at once
            return True
        updater._deliver = delivered
        with mock.patch("asyncio.sleep", mock.AsyncMock()):
            await updater._update({"version": "0.3.21", "build_id": BUILD_A}, b"x", gateway, None, False)
        self.assertEqual(updater.state["stage"], ota.DONE, updater.state.get("error"))

    async def test_another_build_of_the_version_sent_is_not_a_success(self):
        updater = ota.Updater()
        updater.state = {"stage": ota.RESTARTING, "before": "0.3.20"}
        gateway = SimpleNamespace(boot_id=1, build_id="cc" * 8, version="0.3.20", confirmed=True, connected=True)

        async def came_back(*_):
            gateway.boot_id, gateway.version, gateway.build_id = 2, "0.3.21", BUILD_B[:16]
        with mock.patch("asyncio.sleep", came_back):
            await updater._await_return({"version": "0.3.21", "build_id": BUILD_A}, gateway, None)
        self.assertEqual(updater.state["stage"], ota.FAILED)
        self.assertIn("not the build sent", updater.state["error"])

    async def test_another_board_coming_back_is_not_the_update_done(self):
        """Review 9: the update was judged by whatever board answered on the link."""
        updater = ota.Updater()
        updater.state = {"stage": ota.RESTARTING, "before": "0.3.20", "board": "board-1"}
        gateway = SimpleNamespace(boot_id=1, build_id="cc" * 8, version="0.3.20", confirmed=True, connected=True, board="board-1")

        async def came_back(*_):
            gateway.boot_id, gateway.version, gateway.build_id, gateway.board = 2, "0.3.21", BUILD_A[:16], "board-2"
        with mock.patch("asyncio.sleep", came_back):
            await updater._await_return({"version": "0.3.21", "build_id": BUILD_A}, gateway, None)
        self.assertEqual(updater.state["stage"], ota.FAILED)
        self.assertIn("Another gateway", updater.state["error"])

    async def test_a_build_known_only_by_its_version_is_done_but_said_unchecked(self):
        updater = ota.Updater()
        updater.state = {"stage": ota.RESTARTING, "before": "0.3.4"}
        gateway = SimpleNamespace(boot_id=1, build_id="cc" * 8, version="0.3.4", confirmed=True, connected=True, board=None)

        async def came_back(*_):
            gateway.boot_id, gateway.version, gateway.build_id = 2, "0.3.5", "dd" * 8
        with mock.patch("asyncio.sleep", came_back):
            await updater._await_return({"version": "0.3.5", "build_id": None}, gateway, None)
        self.assertEqual(updater.state["stage"], ota.DONE)
        self.assertIn("could not be checked", updater.state["unchecked"])


def tiny_elf(build_id):
    """An ELF32 with no code: a null section, its section names, and a GNU build-id note."""
    import struct
    names = b"\0.shstrtab\0.note.gnu.build-id\0"
    note = struct.pack("<III", 4, len(build_id), 3) + b"GNU\0" + build_id
    body_at = 52
    names_at, note_at = body_at, body_at + len(names)
    sections_at = note_at + len(note)
    header = b"\x7fELF" + bytes([1, 1, 1]) + bytes(9) + struct.pack("<HHIIIIIHHHHHH", 2, 40, 1, 0, 0, sections_at, 0, 52, 0, 0, 40, 3, 1)
    sections = (bytes(40) + struct.pack("<10I", 1, 3, 0, 0, names_at, len(names), 0, 0, 1, 0)
                + struct.pack("<10I", 11, 7, 2, 0, note_at, len(note), 0, 0, 4, 0))
    return header + names + note + sections


class BuildId(unittest.TestCase):
    def test_a_builds_elf_says_which_build_it_is(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "zephyr.elf"
            path.write_bytes(tiny_elf(bytes.fromhex("66bebd4dbc74296b103b4a1b513ffb68cf073daa")))
            self.assertEqual(ota.elf_build_id(path), "66bebd4dbc74296b103b4a1b513ffb68cf073daa")
            path.write_bytes(b"not an elf")
            self.assertIsNone(ota.elf_build_id(path))


if __name__ == "__main__":
    unittest.main()
