"""Every board by its own identity, with a name of its own, and only the certified ones used (the user, 11/21: "雷达节点，
只能用我们认证的xiao链接的雷达。灯带节点，只能用我们认证的Xiao。如果之后加更多的灯带也方便区分")."""
import inspect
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
from s2i_hub.boards import BIND_AGAIN_MS, LOOK_MS, Boards
from s2i_hub.gateway_wifi import GatewayWifi, Network, PracticeShell, identify
from s2i_hub.hub import Config, Hub
from s2i_hub.sources.fake_gateway import FakeGateway
from s2i_hub.voice.link import find_port, link_serials, usb_serial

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
        self.assertEqual((packet["serial"], packet["nodes"]), ("ABCDEF01", {"radar": node(R1), "light": None, "speaker": None}))
        two = p.IDENTITY_PAYLOAD_TWO.pack(1, b"ABCDEF01", b"" + p.address_bytes(*R1), bytes(8))
        self.assertEqual(p.decode(p.envelope(p.IDENTITY, two))["nodes"]["speaker"], None, "a 0.3.16 gateway has no speaker node")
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

    def test_a_xiao_nobody_certified_is_named_and_waits(self):
        """The user, 11/21: only our certified XIAOs, even with S²I's own software on another."""
        gateway, notes = self.report("GW-A", R1, L1)
        names = {b["kind"]: (b["name"], b["certified"]) for b in self.boards.snapshot()}
        self.assertEqual(names, {"gateway": ("Gateway 1", False), "radar": ("Radar node 1", False), "light": ("Light node 1", False)})
        self.assertEqual([kind for kind, _ in notes], ["board.new", "board.new", "board.waiting", "board.new", "board.waiting"])
        self.assertFalse(self.boards.certified(gateway["id"], "radar", R1[0]))
        self.assertEqual(self.boards.binding(gateway["id"], "radar", 0), (p.BIND_ANY, []), "it may be found, to be certified")
        _, notes = self.report("GW-A", R1, L1, now=1000)
        self.assertEqual(notes, [], "waiting is noted once, not every report")

    def test_certified_it_is_the_only_one_the_gateway_takes(self):
        gateway, _ = self.report("GW-A", R1, L1)
        self.boards.certify("radar:" + R1[0], gateway["id"], 0)
        self.assertTrue(self.boards.certified(gateway["id"], "radar", R1[0]))
        self.assertEqual(self.boards.binding(gateway["id"], "radar", 0), (p.BIND_ONLY, [R1]))
        self.assertTrue(Boards(self.path).certified(gateway["id"], "radar", R1[0]), "kept across a restart")
        self.boards.uncertify("radar:" + R1[0], 0)
        self.assertFalse(self.boards.certified(gateway["id"], "radar", R1[0]))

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

    def test_more_to_keep_off_than_a_bind_names_names_those_seen_last(self):
        """Review C3-18, B-117: a BIND names 4 at most, and with six radars certified elsewhere the first four, of any
        age, were named: those seen last are the ones near enough to be taken."""
        others, _ = self.report("GW-O", None)
        keys = [(f"AA:00:00:00:00:{n:02X}", 1) for n in range(6)]
        for n, key in enumerate(keys):
            self.boards.seen("radar", key[0], 1000 * n, address_type=1)
            self.boards.certify("radar:" + key[0], others["id"], 1000 * n)
        mine, _ = self.report("GW-M", None)
        mode, named = self.boards.binding(mine["id"], "radar", 10_000)
        self.assertEqual((mode, named), (p.BIND_EXCEPT, list(reversed(keys))[:p.BIND_MAX]))

    def test_another_rooms_certified_node_stays_theirs(self):
        a, _ = self.report("GW-A", R1)
        self.boards.certify("radar:" + R1[0], a["id"], 0)
        b, notes = self.report("GW-B", R1)   # B came up first after a power cut and took A's radar
        self.assertEqual(notes[-1][0], "board.refused")
        self.assertEqual(self.boards.binding(b["id"], "radar", 0), (p.BIND_EXCEPT, [R1]))
        with self.assertRaisesRegex(ValueError, "certified for Gateway 1"):
            self.boards.certify("radar:" + R1[0], b["id"], 0)

    def test_adding_a_node_looks_for_a_while_and_the_new_one_waits(self):
        a, _ = self.report("GW-A", R1, now=0)
        self.boards.certify("radar:" + R1[0], a["id"], 0)
        self.boards.look(a["id"], "radar", 1000)
        self.assertEqual(self.boards.binding(a["id"], "radar", 2000), (p.BIND_EXCEPT, [R1]), "its own lets go while it looks")
        _, notes = self.report("GW-A", R2, now=3000)
        self.assertEqual(notes[-1][0], "board.waiting")
        self.assertFalse(self.boards.certified(a["id"], "radar", R2[0]), "found is not certified")
        self.assertEqual(self.boards.binding(a["id"], "radar", 1000 + LOOK_MS), (p.BIND_ONLY, [R1]), "and it stops looking")
        self.boards.look(a["id"], "radar", 4000)
        self.boards.certify("radar:" + R2[0], a["id"], 5000)
        self.assertEqual(self.boards.binding(a["id"], "radar", 5000), (p.BIND_ONLY, [R1, R2]), "certifying ends the look")
        with self.assertRaises(ValueError):
            self.boards.look(a["id"], "toaster", 0)

    def test_each_link_keeps_its_own_gateway(self):
        a, _ = self.report("GW-A")
        b, _ = self.report("GW-B")
        self.assertTrue(self.boards.claim("gw-1", a["id"]), "the first gateway heard on a link is its own")
        self.assertTrue(self.boards.claim("gw-1", a["id"]))
        self.assertFalse(self.boards.claim("gw-1", b["id"]), "another gateway found on that link is not taken")
        self.assertFalse(self.boards.claim("gw-2", a["id"]), "nor is one link's gateway taken by another link")
        self.assertTrue(self.boards.claim("gw-2", b["id"]))
        self.assertEqual(Boards(self.path).slot_of("gw-1"), a["id"], "kept across a restart")
        self.boards.forget(a["id"])
        self.assertIsNone(self.boards.slot_of("gw-1"), "forgetting a gateway frees its link")

    def test_forgetting_a_gateway_takes_its_certificates(self):
        a, _ = self.report("GW-A", R1)
        self.boards.certify("radar:" + R1[0], a["id"], 0)
        self.boards.forget("gateway:GW-A")
        self.assertIsNone(self.boards.boards["radar:" + R1[0]]["owner"])

    def test_a_damaged_file_starts_again(self):
        self.path.write_text("{ cut", encoding="utf-8")
        self.assertEqual(Boards(self.path).boards, {})
        self.path.write_text('{"boards": [{"kind": "toaster", "key": "x", "name": "y"}, 5]}', encoding="utf-8")
        self.assertEqual(Boards(self.path).boards, {})

    def test_bindings_go_when_they_change_and_again_now_and_then(self):
        a, _ = self.report("GW-A", R1)
        self.assertEqual(len(self.boards.binds_due("gw-1", a["id"], 0)), 3)
        self.assertEqual(self.boards.binds_due("gw-1", a["id"], 1000), [])
        self.boards.certify("radar:" + R1[0], a["id"], 1000)
        self.assertEqual(len(self.boards.binds_due("gw-1", a["id"], 1001)), 1, "the radar's changed")
        self.assertEqual(len(self.boards.binds_due("gw-1", a["id"], 1001 + BIND_AGAIN_MS)), 3)
        self.boards.forget_sent("gw-1")
        self.assertEqual(len(self.boards.binds_due("gw-1", a["id"], 1002 + BIND_AGAIN_MS)), 3)


class OnTheLink(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.fake = FakeGateway(version=(0, 3, 16), hz=20, serial="GW-A", radar=R1, light=L1)
        await self.fake.start()
        self.hub = Hub(Config(Path(self.folder.name), [f"127.0.0.1:{self.fake.port}"]))
        await self.hub.start()
        self.state = self.hub.states["gw-1"]

    async def asyncTearDown(self):
        await self.hub.stop()
        await self.fake.stop()
        self.folder.cleanup()

    async def test_nothing_from_an_uncertified_xiao_is_used_until_it_is_certified(self):
        await wait_for(lambda: len(self.fake.binds) == 3 and self.hub.gateway_nodes.get("gw-1"))
        await asyncio.sleep(.4)
        self.assertIsNone(self.state.frame, "the radar's frames are dropped")
        self.assertEqual(self.fake.lights, [], "the light node is sent nothing")
        with self.assertRaisesRegex(ValueError, "not certified"):
            self.hub.light("gw-1", 1, 50, (255, 0, 0))
        gateway = self.hub.snapshot()["gateways"][0]
        self.assertEqual(gateway["nodes"]["radar"], {"id": "radar:" + R1[0], "name": "Radar node 1", "certified": False})
        self.hub.certify_board("radar:" + R1[0])
        self.hub.certify_board("light:" + L1[0])
        await wait_for(lambda: self.fake.binds.get("radar") == (p.BIND_ONLY, [R1]) and self.fake.binds.get("light") == (p.BIND_ONLY, [L1]))
        await wait_for(lambda: self.state.frame and self.fake.lights)
        kinds = [e["kind"] for e in self.hub.timeline.list("gw-1")]
        self.assertEqual((kinds.count("board.waiting"), kinds.count("board.certified")), (2, 2))

    async def test_a_gateway_from_before_0_3_16_still_works_unnamed(self):
        """Software before 0.3.16 says its version and never which nodes it has: used at once, on its own link's word,
        on a link given its address in a room with no board yet (review of P3CB: only there)."""
        await wait_for(lambda: self.state.connected and self.hub.boards.slot_of("gw-1"))
        own = self.hub.boards.slot_of("gw-1")
        lost = lambda: [e["kind"] for e in self.hub.timeline.list("gw-1")].count("link.lost")
        before = lost()
        self.fake.serial, self.fake.version = None, (0, 3, 15)
        self.fake.drop_client()   # a new link, with that software
        await wait_for(lambda: lost() > before)   # every packet of the last link taken, its IDENTITY too
        self.hub.forget_board(own)   # and the room with no board of its own again
        await wait_for(lambda: self.state.connected and self.state.version == "0.3.15")
        await wait_for(lambda: self.state.frame)
        self.assertTrue(self.hub.node_ok("gw-1", "radar"))

    async def test_a_room_with_a_board_takes_no_gateway_too_old_to_say_which_it_is(self):
        """Review of P3CB: a room that had Gateway A took a gateway on 0.3.15, which never says which board it is, its
        version and frames as this room's."""
        await wait_for(lambda: self.state.connected and self.hub.boards.slot_of("gw-1"))
        self.fake.serial, self.fake.version = None, (0, 3, 15)
        self.fake.drop_client()
        await wait_for(lambda: "gateway.unnamed" in [e["kind"] for e in self.hub.timeline.list("gw-1")])
        await asyncio.sleep(.5)
        self.assertNotEqual(self.state.version, "0.3.15")
        self.assertFalse(self.hub._link_accepted(self.state))

    async def test_the_last_links_version_does_not_let_the_next_boards_frames_through(self):
        """Review 10: a first link said 0.3.15, and the next board's first frames were used before it said anything."""
        self.state.version, self.state.info_ms = "0.3.15", 0
        self.hub.on_connection("gw-1", False)
        self.hub.on_connection("gw-1", True)
        self.assertFalse(self.hub.node_ok("gw-1", "radar"), "0.3.15 was the last link's word")

    async def test_a_newer_gateway_that_has_not_named_its_nodes_waits_then_is_used(self):
        """B-154: before its IDENTITY a link's nodes were taken as certified. They wait, IDENTITY_WAIT_MS at most."""
        from unittest import mock
        from s2i_hub import hub as H
        self.fake.serial = None
        await asyncio.sleep(.3)
        self.hub.gateway_nodes.clear()
        self.hub.gateway_boards.clear()
        self.assertFalse(self.hub.node_ok("gw-1", "radar"), "0.3.16 says which nodes it has: wait for it")
        with mock.patch.object(H, "IDENTITY_WAIT_MS", 0):
            self.assertTrue(self.hub.node_ok("gw-1", "radar"), "never for good")
            self.hub.node_ok("gw-1", "radar")
        missing = [e for e in self.hub.timeline.list("gw-1") if e["kind"] == "gateway.identity_missing"]
        self.assertEqual(len(missing), 1, "said once: used, not certified")


class Searching(unittest.IsolatedAsyncioTestCase):
    """11/22: with Gateway 1 and Gateway 2 on one hotspot, a link that searches took whichever answered first."""

    async def asyncSetUp(self):
        from unittest import mock
        from s2i_hub import discover
        self.folder = tempfile.TemporaryDirectory()
        Path(self.folder.name).mkdir(exist_ok=True)
        boards = Boards(Path(self.folder.name, "boards.json"))
        own, _ = boards.gateway_report("GW-A", {}, 0)
        boards.claim("gw-1", own["id"])
        self.fake = FakeGateway(version=(0, 3, 18), hz=20, serial="GW-B", radar=R2)
        await self.fake.start()
        self.patches = [mock.patch.object(discover, "local_networks", lambda: ["here"]),
                        mock.patch.object(discover, "hosts_of", lambda networks, first=(): [*first, "127.0.0.1"]),
                        mock.patch.object(discover, "reachable", lambda host, networks=None: True)]

        async def first(hosts, port):
            return "127.0.0.1" if "127.0.0.1" in hosts else None
        self.patches.append(mock.patch.object(discover, "find_first", first))
        for patch in self.patches:
            patch.start()
        self.hub = Hub(Config(Path(self.folder.name), [f"auto:{self.fake.port}"]))
        await self.hub.start()

    async def asyncTearDown(self):
        await self.hub.stop()
        await self.fake.stop()
        for patch in self.patches:
            patch.stop()
        self.folder.cleanup()

    async def test_another_rooms_gateway_is_passed_by(self):
        source = self.hub.sources["gw-1"]
        await wait_for(lambda: "127.0.0.1" in source.avoid)
        self.assertIsNone(self.hub.gateway_boards.get("gw-1"), "the gateway found is not taken as this room's")
        self.assertEqual(self.hub.boards.slot_of("gw-1"), "gateway:GW-A")
        skipped = [e for e in self.hub.timeline.list("gw-1") if e["kind"] == "gateway.skipped"]
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0]["detail"]["own"], "Gateway 1")
        await asyncio.sleep(.5)
        self.assertNotEqual(source.host, "127.0.0.1", "and not tried again for a while")
        self.hub.boards.forget("gateway:GW-A")
        source.avoid.clear()
        await wait_for(lambda: self.hub.gateway_boards.get("gw-1") == "gateway:GW-B")
        self.assertEqual(self.hub.boards.slot_of("gw-1"), "gateway:GW-B", "with its own forgotten, the link takes it")

    async def test_nothing_of_another_rooms_gateway_is_kept_as_this_links(self):
        """B-028: its version and a restart went into this link's state and History before it was let go."""
        source = self.hub.sources["gw-1"]
        await wait_for(lambda: "127.0.0.1" in source.avoid)
        state = self.hub.states["gw-1"]
        self.assertIsNone(state.version, "0.3.18 is the other room's")
        self.assertIsNone(state.boot_id)
        kinds = [e["kind"] for e in self.hub.timeline.list("gw-1")]
        self.assertNotIn("gateway.version", kinds)
        self.assertNotIn("gateway.rebooted", kinds)
        self.assertIsNone(state.frame, "nor its frames")


class FixedAddress(unittest.IsolatedAsyncioTestCase):
    """B-062: a link with its address set took whatever board answered there, after DHCP gave it to another."""

    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        boards = Boards(Path(self.folder.name, "boards.json"))
        own, _ = boards.gateway_report("GW-A", {}, 0)
        boards.claim("gw-1", own["id"])
        self.fake = FakeGateway(version=(0, 3, 18), hz=20, serial="GW-B", radar=R2)
        await self.fake.start()
        self.hub = Hub(Config(Path(self.folder.name), [f"127.0.0.1:{self.fake.port}"]))
        await self.hub.start()

    async def asyncTearDown(self):
        await self.hub.stop()
        await self.fake.stop()
        self.folder.cleanup()

    async def test_another_board_at_the_address_is_let_go_and_said(self):
        await wait_for(lambda: any(e["kind"] == "gateway.skipped" for e in self.hub.timeline.list("gw-1")))
        state = self.hub.states["gw-1"]
        self.assertIsNone(self.hub.gateway_boards.get("gw-1"))
        self.assertEqual(self.hub.boards.slot_of("gw-1"), "gateway:GW-A")
        self.assertIsNone(state.version)
        self.assertIsNone(state.frame)
        await wait_for(lambda: "not this room's gateway" in (state.error or ""))
        self.assertIn("127.0.0.1", state.error)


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

    def test_boards_are_listed_renamed_certified_and_forgotten(self):
        listed = self.client.get("/api/boards").json()
        self.assertEqual([(b["name"], b["certified"]) for b in listed], [("Gateway 1", False), ("Radar node 1", False)])
        self.assertEqual(self.client.put("/api/boards/radar:" + R1[0], json={"name": "Gateway 1"}).status_code, 422)
        renamed = self.client.put("/api/boards/radar:" + R1[0], json={"name": "Bedroom radar"})
        self.assertEqual(renamed.json()[1]["name"], "Bedroom radar")
        self.assertEqual(self.client.put("/api/boards/radar:nope", json={"name": "x"}).status_code, 404)
        self.assertEqual(self.client.post("/api/boards/radar:" + R1[0] + "/certify").status_code, 409, "no gateway has it now")
        self.hub.gateway_boards["gw-1"] = "gateway:GW-A"
        self.hub.gateway_nodes["gw-1"] = {"radar": node(R1), "light": None}
        certified = self.client.post("/api/boards/radar:" + R1[0] + "/certify").json()
        self.assertEqual((certified[1]["certified"], certified[1]["owner_name"]), (True, "Gateway 1"))
        looking = self.client.post("/api/boards/gateway:GW-A/look", json={"kind": "light"}).json()
        self.assertEqual(looking[0]["looking"], ["light"])
        self.assertEqual(self.client.post("/api/boards/gateway:GW-A/look", json={"kind": "toaster"}).status_code, 422)
        self.assertFalse(self.client.post("/api/boards/radar:" + R1[0] + "/uncertify").json()[1]["certified"])
        self.assertEqual(len(self.client.delete("/api/boards/gateway:GW-A").json()), 1)
        self.assertEqual(self.client.delete("/api/boards/gateway:GW-A").status_code, 404)


class Usb(unittest.TestCase):
    def test_only_a_certified_speaker_node_is_opened(self):
        def port(device, serial, location="1-1:x.2"):
            return SimpleNamespace(device=device, vid=0x2FE3, pid=0x0004, location=location, serial_number=serial)

        ports = [port("COM8", "606EDD", "1-1.2:x.0"), port("COM26", "AAA"), port("COM30", "BBB"), port("COM27", "7&126CEECB&0&2")]
        self.assertEqual(find_port("auto", ports), "COM26")
        self.assertEqual(find_port("auto", ports, only={"BBB"}), "COM30")
        self.assertIsNone(find_port("auto", ports, only=set()))
        self.assertIsNone(find_port("COM26", ports, only={"BBB"}), "named in Settings, still certified or not opened")
        self.assertIsNone(usb_serial(ports[3]), "made up by Windows from the socket")
        self.assertEqual(link_serials(ports), ["AAA", "BBB"])

    def test_the_gateway_on_usb_says_which_it_is(self):
        class Shell(PracticeShell):
            def run(self, command, answer_s=None, until=None):
                if command == "s2i diagnostics":
                    return "Device=0123ABCD type=s2i-gateway version=0.3.16\r\nuart:~$ "
                return super().run(command, answer_s, until)

        self.assertEqual(identify(Shell()), {"serial": "0123ABCD", "jlink": None})
        self.assertEqual(identify(PracticeShell()), {"serial": None, "jlink": None})
        wifi = GatewayWifi(lambda: Shell(networks=[Network("Home", "WPA2-PSK", "a password")]))
        if "seen" not in inspect.signature(wifi.list).parameters:
            self.fail("who the board is is not given back with what was read from it")
        seen = {}
        wifi.list(seen=seen)
        self.assertEqual(seen["serial"], "0123ABCD")


if __name__ == "__main__":
    unittest.main()
