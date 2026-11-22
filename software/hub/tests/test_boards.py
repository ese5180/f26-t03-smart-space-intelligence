"""Every board by its own identity, with a name of its own (the user, 11/21: "之后板子要给名称 所有板子要一一对应，以方别人
拿不知道的板子刷了我们的固件也能用")."""
import asyncio
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.api import create_app
from s2i_hub.boards import ADOPT_AFTER_MS, BIND_AGAIN_MS, Boards
from s2i_hub.gateway_wifi import GatewayWifi, Network, PracticeShell, identify
from s2i_hub.hub import Config, Hub
from s2i_hub.sources.fake_gateway import FakeGateway
from s2i_hub.voice.link import find_port, usb_serial

R1, R2, L1 = ("D4:3A:01:02:03:04", 1), ("C0:FF:EE:00:00:02", 1), ("E1:E2:E3:E4:E5:E6", 1)


def node(found):
    return found and {"address": found[0], "type": found[1]}


async def wait_for(condition, timeout=8):
    for _ in range(int(timeout / .05)):
        if condition():
            return
        await asyncio.sleep(.05)
    raise AssertionError("Condition not reached in time")


class Packets(unittest.TestCase):
    def test_identity_round_trip_and_bad_ones(self):
        packet = p.decode(p.envelope(p.IDENTITY, p.encode_identity("ABCDEF01", R1, None)))
        self.assertEqual((packet["serial"], packet["nodes"]), ("ABCDEF01", {"radar": node(R1), "light": None}))
        self.assertTrue(p.well_formed(packet))
        self.assertFalse(p.well_formed({**packet, "nodes": {"radar": {"address": "nope", "type": 1}, "light": None}}))
        broken = bytearray(p.encode_identity("ABCDEF01", R1, None))
        broken[0] = 2
        with self.assertRaises(ValueError):
            p.decode(p.envelope(p.IDENTITY, bytes(broken)))
        with self.assertRaises(ValueError):
            p.decode(p.envelope(p.IDENTITY, b"\x01" + bytes(10)))

    def test_bind_is_what_the_firmware_reads(self):
        """ble_receiver.c: the type, then the address with its last byte first, as bt_addr_le_t keeps it."""
        self.assertEqual(p.encode_bind(0, p.BIND_ONLY, [R1]).hex(), "0100010101040302013ad4")
        decoded = p.decode(p.envelope(p.BIND, p.encode_bind(1, p.BIND_EXCEPT, [R1, R2])))
        self.assertEqual((decoded["role"], decoded["mode"], decoded["addresses"]), ("light", p.BIND_EXCEPT, [R1, R2]))
        with self.assertRaises(ValueError):
            p.encode_bind(0, p.BIND_EXCEPT, [R1] * 5)


class Registry(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name, "boards.json")
        self.boards = Boards(self.path)

    def report(self, serial, radar=None, light=None, now=0):
        return self.boards.gateway_report(serial, {"radar": node(radar), "light": node(light)}, now)

    def test_a_board_never_seen_works_and_is_named(self):
        gateway, notes = self.report("GW-A", R1, L1)
        self.assertEqual(gateway["name"], "Gateway 1")
        names = {b["kind"]: b["name"] for b in self.boards.snapshot()}
        self.assertEqual(names, {"gateway": "Gateway 1", "radar": "Radar node 1", "light": "Light node 1"})
        self.assertEqual([kind for kind, _ in notes], ["board.new", "board.new", "board.joined", "board.new", "board.joined"])
        self.assertEqual(self.boards.binding(gateway["id"], "radar", 0), (p.BIND_ONLY, [R1]))
        self.assertEqual(Boards(self.path).snapshot(), self.boards.snapshot(), "kept across a restart")

    def test_names_are_one_to_one(self):
        self.report("GW-A", R1)
        self.report("GW-B", R2)
        with self.assertRaisesRegex(ValueError, "Another board"):
            self.boards.rename("radar:" + R2[0], "radar node 1")
        self.boards.rename("radar:" + R2[0], "  Bedroom   radar ")
        self.assertEqual(Boards(self.path).boards["radar:" + R2[0]]["name"], "Bedroom radar")
        with self.assertRaises(ValueError):
            self.boards.rename("radar:" + R2[0], " ")
        with self.assertRaises(KeyError):
            self.boards.rename("radar:nope", "x")

    def test_another_rooms_node_stays_theirs(self):
        a, _ = self.report("GW-A", R1)
        b, notes = self.report("GW-B", R1)   # B came up first after a power cut and took A's radar
        self.assertEqual(notes[-1][0], "board.refused")
        self.assertEqual(self.boards.boards["radar:" + R1[0]]["owner"], a["id"])
        self.assertEqual(self.boards.binding(b["id"], "radar", 0), (p.BIND_EXCEPT, [R1]))
        _, notes = self.report("GW-B", R2)
        self.assertEqual(self.boards.binding(b["id"], "radar", 0), (p.BIND_ONLY, [R2]))

    def test_a_broken_node_is_replaced_by_a_newly_flashed_one(self):
        a, _ = self.report("GW-A", R1, now=0)
        self.report("GW-A", None, now=1000)   # R1 has gone
        self.assertEqual(self.boards.binding(a["id"], "radar", 1000 + ADOPT_AFTER_MS - 1), (p.BIND_ONLY, [R1]))
        self.assertEqual(self.boards.binding(a["id"], "radar", 1000 + ADOPT_AFTER_MS), (p.BIND_ANY, []))
        _, notes = self.report("GW-A", R2, now=1000 + ADOPT_AFTER_MS + 5000)
        self.assertEqual(notes[-1], ("board.joined", {"board": "radar:" + R2[0], "name": "Radar node 2", "kind": "radar",
                                                      "gateway": "Gateway 1", "instead_of": "Radar node 1"}))
        self.assertIsNone(self.boards.boards["radar:" + R1[0]]["owner"], "the old one is kept, free")
        self.assertEqual(self.boards.binding(a["id"], "radar", 10 ** 7), (p.BIND_ONLY, [R2]))

    def test_a_spare_does_not_push_out_a_node_that_is_only_late(self):
        a, _ = self.report("GW-A", R1, now=0)
        self.boards.boards["radar:" + R1[0]]["owner"] = a["id"]
        self.report("GW-B", R2, now=0)
        self.boards.forget("gateway:GW-B")            # R2 is now nobody's
        _, notes = self.report("GW-A", R2, now=5000)  # A restarted and took R2 before the Hub sent its binding
        self.assertNotIn("board.joined", [kind for kind, _ in notes])
        self.assertEqual(self.boards.binding(a["id"], "radar", 5000), (p.BIND_ONLY, [R1]))

    def test_forgetting_a_gateway_lets_its_nodes_go(self):
        self.report("GW-A", R1)
        self.boards.forget("gateway:GW-A")
        self.assertIsNone(self.boards.boards["radar:" + R1[0]]["owner"])
        gateway, _ = self.report("GW-C", R1)
        self.assertEqual(self.boards.boards["radar:" + R1[0]]["owner"], gateway["id"])

    def test_a_damaged_file_starts_again(self):
        self.path.write_text("{ cut", encoding="utf-8")
        self.assertEqual(Boards(self.path).boards, {})
        self.path.write_text('{"boards": [{"kind": "toaster", "key": "x", "name": "y"}, 5]}', encoding="utf-8")
        self.assertEqual(Boards(self.path).boards, {})

    def test_bindings_go_when_they_change_and_again_now_and_then(self):
        a, _ = self.report("GW-A", R1)
        self.assertEqual(len(self.boards.binds_due("gw-1", a["id"], 0)), 2)
        self.assertEqual(self.boards.binds_due("gw-1", a["id"], 1000), [])
        self.assertEqual(len(self.boards.binds_due("gw-1", a["id"], BIND_AGAIN_MS)), 2)
        self.boards.forget_sent("gw-1")
        self.assertEqual(len(self.boards.binds_due("gw-1", a["id"], BIND_AGAIN_MS + 1)), 2)


class OnTheLink(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.fake = FakeGateway(version=(0, 3, 16), hz=20, serial="GW-A", radar=R1, light=L1)
        await self.fake.start()
        self.hub = Hub(Config(Path(self.folder.name), [f"127.0.0.1:{self.fake.port}"]))
        await self.hub.start()

    async def asyncTearDown(self):
        await self.hub.stop()
        await self.fake.stop()
        self.folder.cleanup()

    async def test_the_gateway_is_named_and_told_which_nodes_are_its_own(self):
        await wait_for(lambda: len(self.fake.binds) == 2)
        self.assertEqual(self.fake.binds, {"radar": (p.BIND_ONLY, [R1]), "light": (p.BIND_ONLY, [L1])})
        gateway = self.hub.snapshot()["gateways"][0]
        self.assertEqual((gateway["board"]["name"], gateway["nodes"]), ("Gateway 1", {"radar": "Radar node 1", "light": "Light node 1"}))
        kinds = [e["kind"] for e in self.hub.timeline.list("gw-1")]
        self.assertEqual(kinds.count("board.new"), 3)

    async def test_a_gateway_from_before_0_3_16_still_works_unnamed(self):
        self.fake.serial = None
        self.hub.boards.boards.clear()
        self.hub.gateway_boards.clear()
        await asyncio.sleep(.3)
        self.assertTrue(self.hub.states["gw-1"].connected)


class Page(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.folder.name), simulate=True))
        self.client = TestClient(create_app(self.hub), base_url="http://127.0.0.1")
        self.client.__enter__()
        self.hub.boards.gateway_report("GW-A", {"radar": node(R1), "light": None}, 0)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.folder.cleanup()

    def test_boards_are_listed_renamed_and_forgotten(self):
        listed = self.client.get("/api/boards").json()
        self.assertEqual([(b["name"], b["owner_name"]) for b in listed], [("Gateway 1", None), ("Radar node 1", "Gateway 1")])
        self.assertEqual(self.client.put("/api/boards/radar:" + R1[0], json={"name": "Gateway 1"}).status_code, 422)
        renamed = self.client.put("/api/boards/radar:" + R1[0], json={"name": "Bedroom radar"})
        self.assertEqual(renamed.json()[1]["name"], "Bedroom radar")
        self.assertEqual(self.client.put("/api/boards/radar:nope", json={"name": "x"}).status_code, 404)
        self.assertEqual(len(self.client.delete("/api/boards/gateway:GW-A").json()), 1)
        self.assertEqual(self.client.delete("/api/boards/gateway:GW-A").status_code, 404)


class Usb(unittest.TestCase):
    def test_the_room_s_own_speaker_first_and_never_another_rooms(self):
        def port(device, serial, location="1-1:x.2"):
            return SimpleNamespace(device=device, vid=0x2FE3, pid=0x0004, location=location, serial_number=serial)

        ports = [port("COM8", "606EDD", "1-1.2:x.0"), port("COM26", "AAA"), port("COM30", "BBB")]
        self.assertEqual(find_port("auto", ports), "COM26")
        self.assertEqual(find_port("auto", ports, prefer="BBB"), "COM30")
        self.assertEqual(find_port("auto", ports, avoid={"AAA"}), "COM30")
        self.assertIsNone(find_port("auto", ports, avoid={"AAA", "BBB"}))
        self.assertEqual(find_port("COM26", ports, avoid={"AAA"}), "COM26", "a port named in Settings is used as named")
        self.assertIsNone(usb_serial(port("COM27", "7&126CEECB&0&2")), "made up by Windows from the socket")

    def test_the_gateway_on_usb_says_which_it_is(self):
        class Shell(PracticeShell):
            def run(self, command, answer_s=None, until=None):
                if command == "s2i diagnostics":
                    return "Device=0123ABCD type=s2i-gateway version=0.3.16\r\nuart:~$ "
                return super().run(command, answer_s, until)

        self.assertEqual(identify(Shell()), {"serial": "0123ABCD", "jlink": None})
        self.assertEqual(identify(PracticeShell()), {"serial": None, "jlink": None})
        wifi = GatewayWifi(lambda: Shell(networks=[Network("Home", "WPA2-PSK", "a password")]))
        wifi.list()
        self.assertEqual(wifi.usb["serial"], "0123ABCD")


if __name__ == "__main__":
    unittest.main()
