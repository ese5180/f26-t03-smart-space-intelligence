"""Updates and USB writes after the review of 11/23: only the gateway chosen (B-013, B-029), never 0.3.19 (B-027), and
nothing new once closing has begun (B-152)."""
import asyncio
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
from s2i_hub.state import GatewayState
from tests.test_notes_isolated import hub_in
from tests.test_ota import Link, signed
from tests.test_workshop import EXPECT, Bench, Live


class Bluetooth(unittest.IsolatedAsyncioTestCase):
    """B-013: every gateway advertises "S2I-Gateway", and connecting by the name reached whichever answered first."""

    async def opened(self, found):
        link = ota.BleLink()
        made = []
        link._make = lambda address: made.append(address) or mock.Mock(connect=mock.AsyncMock())
        on_air = [SimpleNamespace(name=name, address=address) for name, address in found]
        with mock.patch("bleak.BleakScanner.discover", mock.AsyncMock(return_value=on_air)):
            try:
                await link.open()
            except (ota.Refused, ota.LinkLost) as error:
                return made, error
        return made, None

    async def test_two_gateways_on_the_air_are_not_guessed_between(self):
        made, error = await self.opened([("S2I-Gateway", "AA:01"), ("S2I-Gateway", "AA:02"), ("Phone", "CC:01")])
        self.assertIsInstance(error, ota.Refused)
        self.assertEqual(made, [])

    async def test_the_one_gateway_on_the_air_is_reached_by_its_address(self):
        made, error = await self.opened([("Phone", "CC:01"), ("S2I-Gateway", "AA:01")])
        self.assertIsNone(error)
        self.assertEqual(made, ["AA:01"])

    async def test_no_gateway_on_the_air_is_tried_again_later(self):
        made, error = await self.opened([("Phone", "CC:01")])
        self.assertIsInstance(error, ota.LinkLost)
        self.assertEqual(made, [])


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

    def which(self, board, expect, whole=False, said=None):
        bench = self.workshop()
        bench.known_jlinks = lambda: [{"id": "F4CE36001658", "usb": "1050764645", "kind": "gateway"},
                                      {"id": "AB12CD34EF56", "usb": "1050111111", "kind": "gateway"}]
        shell = mock.Mock()
        with mock.patch.object(gateway_wifi, "jlink_ports", lambda serial=None: ["COM9"]), \
                mock.patch.object(gateway_wifi, "usb_shell", lambda port=None: shell), \
                mock.patch.object(gateway_wifi, "identify", lambda s: said or {}):
            try:
                bench._which(board, expect, whole)
            except ValueError as error:
                return str(error)
        return None

    def test_only_this_gateways_board_is_written(self):
        self.assertIsNone(self.which("001050764645", EXPECT))
        self.assertIn("another gateway", self.which("1050111111", EXPECT))
        self.assertIn("another gateway", self.which("1050111111", EXPECT, whole=True))   # New board too
        self.assertIn("not this gateway", self.which("1050999999", EXPECT))

    def test_a_board_never_seen_on_usb_is_asked_who_it_is(self):
        expect = {"serial": "F4CE36001658", "jlink": None}
        self.assertIsNone(self.which("1050999999", expect, said={"serial": "F4CE36001658"}))
        self.assertIn("not this gateway", self.which("1050999999", expect, said={"serial": "0000AAAA0000"}))
        self.assertIn("not this gateway", self.which("1050999999", expect, said={}))
        self.assertIsNone(self.which("1050999999", {"serial": None, "jlink": None}, whole=True))   # a new board

    def test_jlink_ports_by_serial(self):
        found = [SimpleNamespace(device="COM12", vid=gateway_wifi.SEGGER_VID, serial_number="001050111111"),
                 SimpleNamespace(device="COM9", vid=gateway_wifi.SEGGER_VID, serial_number="001050764645"),
                 SimpleNamespace(device="COM3", vid=0x1234, serial_number="001050764645")]
        with mock.patch("serial.tools.list_ports.comports", return_value=found):
            self.assertEqual(gateway_wifi.jlink_ports("1050764645"), ["COM9"])
            self.assertEqual(gateway_wifi.jlink_ports(), ["COM12", "COM9"])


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


if __name__ == "__main__":
    unittest.main()
