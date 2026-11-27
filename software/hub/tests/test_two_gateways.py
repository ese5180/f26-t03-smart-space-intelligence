"""Two gateways, each its own room, heard at once (the user, 11/26: "网关1 2要进行切换，之后每个网关可能对应的就是一个
房间，所以hub要能同时收到gw1和2的信息"): the installed Hub searches for two; a searching link that finds a gateway another
link holds looks elsewhere; the Wi-Fi panel chooses which gateway on USB it sets up instead of asking for all but one to
be unplugged."""
import asyncio
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from s2i_hub.rooms import DEFAULT_RADAR  # noqa: E402
from s2i_hub.state import GatewayState  # noqa: E402
from tests.test_notes_isolated import hub_in  # noqa: E402

G1, G2, NEW = "001050764645", "001050785123", "1050700003"


class TwoRoomsSearched(unittest.TestCase):
    def test_the_installed_hub_searches_for_two_gateways(self):
        from s2i_hub.__main__ import arguments
        self.assertEqual(arguments(["--gateway", "auto", "--simulate"]).gateway, ["auto", "auto"])
        self.assertEqual(arguments([]).gateway, ["auto", "auto"])
        try:
            one = arguments(["--gateway", "auto", "--auto-links", "1"]).gateway
        except SystemExit:
            self.fail("how many are searched for cannot be said")
        self.assertEqual(one, ["auto"])

    def test_addresses_given_are_left_as_they_are(self):
        from s2i_hub.__main__ import arguments
        self.assertEqual(arguments(["--gateway", "192.168.1.70"]).gateway, ["192.168.1.70"])
        self.assertEqual(arguments(["--simulate"]).gateway, [])


class Stop(Exception):
    pass


class HeldGateway(unittest.IsolatedAsyncioTestCase):
    async def test_a_gateway_another_link_holds_is_searched_past(self):
        """Two searching links found one gateway at once: the second, closed at once each time (BUSY), tried it for good,
        and the other gateway was never connected."""
        await self.held(reset=False)

    async def test_a_gateway_that_resets_before_its_first_packet_is_searched_past(self):
        await self.held(reset=True)

    async def test_a_gateway_that_closes_before_it_is_taken_is_searched_past(self):
        """Review of P3CC: one that answered HELLO and closed, again and again, kept the searching link on it."""
        await self.held(reset=False, talks=True)

    async def held(self, reset, talks=False):
        from s2i_hub.sources import gateway as g

        class Sink:
            def accepted(self, gateway_id):
                return source.host != "192.168.1.70"

            def on_connection(self, *args):
                pass

            def on_address(self, *args):
                pass

            def on_packet(self, *args):
                pass

            def wants_info(self, gateway_id):
                return False

        source = g.GatewaySource("gw-2", None, g.PORT, Sink())
        tried = []

        async def find_first(hosts, port):
            return hosts[0] if hosts else None

        class Writer:
            def get_extra_info(self, name):
                return SimpleNamespace(setsockopt=lambda *args: None)

            def close(self):
                pass

        async def open_connection(host, port):
            tried.append(host)
            if len(tried) >= 6:
                raise Stop
            return None, Writer()

        async def session(reader, writer):
            if source.host == "192.168.1.70":
                if talks:
                    source.spoke = True   # its HELLO answered, then closed before it said which board it is
                    return "Gateway closed the TCP stream"
                if reset:   # review of P3CB: a reset before the first packet kept the link on it as well
                    raise ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host")
                return g.BUSY
            source.spoke = True
            return "No data for 4 s"

        async def networks():
            return []

        with mock.patch.object(g.discover, "find_first", find_first), \
                mock.patch.object(g.discover, "hosts_of", lambda networks, first=(): ["192.168.1.70", "192.168.1.170"]), \
                mock.patch.object(g.discover, "reachable", lambda host, networks=None: True), \
                mock.patch.object(g.asyncio, "open_connection", open_connection), \
                mock.patch.object(g, "RETRY_S", 0), mock.patch.object(g, "SEARCH_PAUSE_S", 0), \
                mock.patch.object(source, "_session", session), mock.patch.object(source, "_networks", networks):
            with self.assertRaises(Stop):
                await source._connect_forever()
        self.assertEqual(tried[:5], ["192.168.1.70"] * 3 + ["192.168.1.170"] * 2)


def gateways(hub):
    """Gateway 1 is room gw-1's; Gateway 2 has been plugged in by USB but is in no room yet."""
    hub.boards.boards["gateway:F4CE36001658"] = {"id": "gateway:F4CE36001658", "kind": "gateway", "key": "F4CE36001658",
                                                 "name": "Gateway 1", "first_ms": 1, "last_ms": 1, "owner": None,
                                                 "usb": G1, "slot": "gw-1"}
    hub.boards.boards["gateway:F4CE360016BC"] = {"id": "gateway:F4CE360016BC", "kind": "gateway", "key": "F4CE360016BC",
                                                 "name": "Gateway 2", "first_ms": 1, "last_ms": 1, "owner": None,
                                                 "usb": G2}
    for gid in ("gw-1", "gw-2"):
        hub.states[gid] = GatewayState(gid, "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
    hub.gateway_boards["gw-1"] = "gateway:F4CE36001658"


class BoardsOnUsb(unittest.TestCase):
    def test_a_room_with_no_gateway_is_offered_every_board_but_another_rooms(self):
        from s2i_hub import gateway_wifi
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            gateways(hub)
            listed = getattr(hub, "wifi_boards", None)
            if listed is None:
                self.fail("the Hub does not list the gateways on USB")
            with mock.patch.object(gateway_wifi, "usb_jlinks", lambda: [G1, G2, NEW], create=True):
                second, first = listed("gw-2"), listed("gw-1")
        self.assertEqual(second, {"own": False, "boards": [
            {"jlink": G1, "gateway": "Gateway 1", "this": False, "can": False},
            {"jlink": G2, "gateway": "Gateway 2", "this": False, "can": True},
            {"jlink": NEW, "gateway": None, "this": False, "can": True}]})
        self.assertEqual(first, {"own": True, "boards": [
            {"jlink": G1, "gateway": "Gateway 1", "this": True, "can": True},
            {"jlink": G2, "gateway": "Gateway 2", "this": False, "can": False},
            {"jlink": NEW, "gateway": None, "this": False, "can": False}]})

    def test_reads_open_the_board_chosen_and_nothing_else(self):
        from fastapi.testclient import TestClient
        from s2i_hub import gateway_wifi
        from s2i_hub.api import create_app
        calls = []

        def listed(expect=None, seen=None, jlink=None):
            calls.append(("list", expect, jlink))
            seen.update({"serial": "F4CE360016BC", "jlink": G2})
            return [{"ssid": "Fei-House", "open": False, "first": True, "connected": True}]

        def scanned(expect=None, seen=None, jlink=None):
            calls.append(("scan", expect, jlink))
            return []

        def heard(expect=None, jlink=None, seen=None):
            calls.append(("bluetooth", expect, jlink))
            return {"supported": True, "links": [], "heard": []}

        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            gateways(hub)
            hub.wifi_for = lambda gateway: SimpleNamespace(list=listed, scan=scanned, bluetooth=heard)
            with mock.patch.object(gateway_wifi, "computer_network", lambda: None), \
                    mock.patch.object(gateway_wifi, "usb_jlinks", lambda: [G1, G2], create=True):
                client = TestClient(create_app(hub))
                boards = client.get("/api/wifi/gw-2/boards").json()
                answer = client.get(f"/api/wifi/gw-2?jlink={G2}").json()
                client.post(f"/api/wifi/gw-2/scan?jlink={G2}")
                client.post(f"/api/bluetooth/gw-2/scan?jlink={G2}")
                bad = client.get("/api/wifi/gw-2?jlink=G2").status_code
                plain = client.get("/api/wifi/gw-1").status_code
        self.assertEqual([b["can"] for b in boards.get("boards", [])], [False, True])
        self.assertEqual((answer.get("usb") or {}).get("jlink"), G2)
        self.assertEqual(calls, [("list", None, G2), ("scan", None, G2), ("bluetooth", None, G2),
                                 ("list", "F4CE36001658", None)])
        self.assertEqual((bad, plain), (422, 200))


class RoomWithNoGatewayWrites(unittest.TestCase):
    def test_a_room_with_no_gateway_changes_none_of_another_rooms(self):
        """Review of P3CB: a list from a board chosen before came back late, and a Forget on it went to that board,
        though another room had it."""
        from fastapi.testclient import TestClient
        from s2i_hub import gateway_wifi
        from s2i_hub.api import create_app
        calls = []

        def forget(ssid, expect=None, jlink=None, seen=None):
            calls.append((ssid, expect, jlink))
            return []

        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            gateways(hub)
            hub.wifi_for = lambda gateway: SimpleNamespace(forget=forget)
            with mock.patch.object(gateway_wifi, "computer_network", lambda: None):
                client = TestClient(create_app(hub))
                other = client.post("/api/wifi/gw-2/forget", json={"ssid": "Shared", "seen_serial": "F4CE36001658", "seen_jlink": G1})
                by_jlink = client.post("/api/wifi/gw-2/forget", json={"ssid": "Shared", "seen_jlink": G1})
                free = client.post("/api/wifi/gw-2/forget", json={"ssid": "Shared", "seen_serial": "F4CE360016BC", "seen_jlink": G2})
        self.assertEqual((other.status_code, by_jlink.status_code, free.status_code), (409, 409, 200))
        self.assertEqual(calls, [("Shared", "F4CE360016BC", G2)], "the board shown, and only on its own J-Link")


class ShellSaysWhoItIs(unittest.TestCase):
    def test_another_rooms_board_found_on_the_shell_is_changed_nowhere_else(self):
        """Review of P3CC: the Hub knew no J-Link for Gateway A, room gw-1's; chosen by its J-Link in room gw-2, it said on
        the shell who it was, and a Forget went to it all the same."""
        from fastapi.testclient import TestClient
        from s2i_hub import gateway_wifi
        from s2i_hub.api import create_app
        from s2i_hub.gateway_wifi import GatewayWifi, Network, PracticeShell

        class Says(PracticeShell):
            def __init__(self):
                super().__init__([Network("Common", "WPA2-PSK", "p1"), Network("Other", "WPA2-PSK", "p2")])
                self.typed = []

            def run(self, command, answer_s=None, until=None):
                self.typed.append(command)
                if command == "s2i diagnostics":
                    return "Device=AAAA0001 type=s2i-gateway version=0.3.22\r\nuart:~$ "
                return super().run(command, answer_s, until)
        shell = Says()
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            for gid in ("gw-1", "gw-2"):
                hub.states[gid] = GatewayState(gid, "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
            hub.boards.boards["gateway:AAAA0001"] = {"id": "gateway:AAAA0001", "kind": "gateway", "key": "AAAA0001",
                                                      "name": "Gateway A", "first_ms": 1, "last_ms": 1, "owner": None,
                                                      "slot": "gw-1"}   # its J-Link never seen
            hub.wifi = GatewayWifi(lambda: shell)
            with mock.patch.object(gateway_wifi, "computer_network", lambda: None):
                client = TestClient(create_app(hub))
                read = client.get("/api/wifi/gw-2?jlink=101")
                forget = client.post("/api/wifi/gw-2/forget", json={"ssid": "Common", "seen_jlink": "101"})
        self.assertEqual((read.status_code, forget.status_code), (409, 409))
        self.assertIn("another room", forget.json()["detail"])
        self.assertEqual([c for c in shell.typed if c != "s2i diagnostics"], [], "nothing asked of it, nothing written")


class BoardThatDoesNotSay(unittest.TestCase):
    def test_a_board_that_does_not_say_which_it_is_is_read_but_not_changed(self):
        """Review of P3CD: a board whose shell said no serial, by a J-Link the Hub knew for no board, was changed in a room
        with none, though it could have been another room's."""
        from fastapi.testclient import TestClient
        from s2i_hub import gateway_wifi
        from s2i_hub.api import create_app
        from s2i_hub.gateway_wifi import GatewayWifi, Network, PracticeShell

        class Silent(PracticeShell):
            def __init__(self):
                super().__init__([Network("Common", "WPA2-PSK", "p1"), Network("Other", "WPA2-PSK", "p2")])
                self.typed = []

            def run(self, command, answer_s=None, until=None):
                self.typed.append(command)
                if command == "s2i diagnostics":
                    return "uptime_s=1 network_ready=1\r\nuart:~$ "
                return super().run(command, answer_s, until)
        shell = Silent()
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            gateways(hub)
            hub.wifi = GatewayWifi(lambda: shell)
            with mock.patch.object(gateway_wifi, "computer_network", lambda: None):
                client = TestClient(create_app(hub))
                read = client.get("/api/wifi/gw-2?jlink=101")
                forget = client.post("/api/wifi/gw-2/forget", json={"ssid": "Common", "seen_jlink": "101"})
        self.assertEqual((read.status_code, forget.status_code), (200, 409))
        self.assertNotIn('wifi cred delete "Common"', shell.typed)


class AskedUntilNamed(unittest.TestCase):
    def test_a_link_is_asked_which_board_it_is_until_it_says(self):
        """Review of P3CD: at 10 s a status read ahead of the IDENTITY in the same batch had a good gateway passed by. It
        is asked again meanwhile, and has over two of the gateway's own periods."""
        from s2i_hub import hub as H
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            gateways(hub)
            state = hub.states["gw-2"]
            state.version, state.confirmed, state.boot_key, state.key_asks = "0.3.22", True, b"k", 99
            silent = hub.wants_info("gw-2")   # it has not answered: an image that may not know the request
            state.info_held = True              # it has answered, and not said which board it is
            asked = hub.wants_info("gw-2")
            hub.identified["gw-2"] = "gateway:F4CE360016BC"
            after = hub.wants_info("gw-2")
        self.assertEqual((silent, asked, after), (False, True, False))
        self.assertGreaterEqual(getattr(H, "IDENTITY_SEARCH_MS", 0), 2 * 10_000 + 5_000)


class TakenWhileChanged(unittest.TestCase):
    """Review of P3CE: room gw-2 changed, over USB, a board no room had; meanwhile room gw-1 took it by its IDENTITY, and
    the change still went to it."""

    def run_forget(self, taken_first, meanwhile=None, networks=None):
        from fastapi.testclient import TestClient
        from s2i_hub import gateway_wifi
        from s2i_hub.api import create_app
        from s2i_hub.gateway_wifi import GatewayWifi, Network, PracticeShell
        took = []

        class Says(PracticeShell):
            def __init__(self):
                super().__init__(networks or [Network("Common", "WPA2-PSK", "p1"), Network("Other", "WPA2-PSK", "p2")])
                self.typed = []

            def run(self, command, answer_s=None, until=None):
                self.typed.append(command)
                if command == "s2i diagnostics":
                    return "Device=AAAA0001 type=s2i-gateway version=0.3.22\r\nuart:~$ "
                if command == "wifi cred list" and meanwhile and not took:
                    took.append(meanwhile(hub))   # what the event loop does while the shell reads
                return super().run(command, answer_s, until)
        shell = Says()
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            for gid in ("gw-1", "gw-2"):
                hub.states[gid] = GatewayState(gid, "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
            hub.boards.seen("gateway", "AAAA0001", 1)
            if taken_first:
                hub.boards.claim("gw-1", "gateway:AAAA0001")
                took.append(True)
            hub.wifi = GatewayWifi(lambda: shell)
            with mock.patch.object(gateway_wifi, "computer_network", lambda: None):
                answer = TestClient(create_app(hub)).post("/api/wifi/gw-2/forget", json={"ssid": "Common", "seen_serial": "AAAA0001"})
            slot = (hub.boards.boards.get("gateway:AAAA0001") or {}).get("slot")
            self.held_after = dict(getattr(hub.boards, "holds", {}))
        return answer.status_code, took, slot, 'wifi cred delete "Common"' in shell.typed

    def test_the_room_changing_it_takes_it_first_and_the_other_is_refused_it(self):
        self.assertEqual(self.run_forget(taken_first=False, meanwhile=lambda hub: hub.boards.claim("gw-1", "gateway:AAAA0001")),
                         (200, [False], "gw-2", True))   # gw-1 hears its IDENTITY meanwhile

    def test_one_another_room_took_first_is_not_changed(self):
        self.assertEqual(self.run_forget(taken_first=True), (409, [True], "gw-1", False))

    def test_a_board_being_changed_cannot_be_forgotten_and_taken_by_another_room(self):
        """Review of P3CF: forgotten under Devices while gw-2 changed it, gw-1 then took it, and the change went on."""
        def forget_then_take(hub):
            try:
                hub.forget_board("gateway:AAAA0001")
                forgot = True
            except ValueError:
                forgot = False
            hub.boards.seen("gateway", "AAAA0001", 2)   # then heard again, by its IDENTITY on gw-1's link
            return forgot, hub.boards.claim("gw-1", "gateway:AAAA0001")
        status, took, slot, deleted = self.run_forget(taken_first=False, meanwhile=forget_then_take)
        self.assertEqual((status, took, slot, deleted), (200, [(False, False)], "gw-2", True))
        self.assertEqual(self.held_after, {}, "let go once done")

    def test_a_change_that_fails_leaves_the_board_no_rooms(self):
        """Review of P3CF: a Forget refused by the gateway check (its only network) still made the board gw-2's."""
        from s2i_hub.gateway_wifi import Network
        status, took, slot, deleted = self.run_forget(taken_first=False, networks=[Network("Common", "WPA2-PSK", "p1")])
        self.assertEqual((status, slot, deleted), (409, None, False))
        self.assertEqual(self.held_after, {})


class ThisLinksWord(unittest.TestCase):
    def packet(self):
        from s2i_hub import protocol
        return {"kind": protocol.GATEWAY_INFO, "version": "0.3.22", "build_id": "3d216da0148aaceebf1f51dcfe4d2180069ffeb3",
                "confirmed": True, "boot_id": 1, "uptime_s": 5}

    def test_an_identity_in_the_read_in_hand_is_not_lost_to_the_wait(self):
        """Review of P3CE: at the wait's end, a status read ahead of the IDENTITY in the same batch had it passed by."""
        from s2i_hub import hub as H
        refused = []
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            gateways(hub)
            state = hub.states["gw-2"]
            hub.sources["gw-2"] = SimpleNamespace(searching=True, refuse=lambda *a: refused.append(a), send=lambda *a, **k: True)
            state.connected_ms = 0
            late = getattr(H, "IDENTITY_SEARCH_MS", 10_000) + 1
            coming = getattr(hub, "identity_coming", None)
            if coming is None:
                self.fail("the Hub is not told of an IDENTITY in the read in hand")
            coming("gw-2")
            kept = hub._hold(state, self.packet(), late)
            told_first = list(refused)
            hub._connection("gw-2", True, "", late)   # a new link: what the last one had in hand is not this one's
            state.connected_ms = 0
            hub._hold(state, self.packet(), late)
        self.assertIsNone(kept)
        self.assertEqual(told_first, [], "held, not passed by")
        self.assertEqual(len(refused), 1, "a new link with none in hand is passed by at the wait's end")

    def test_an_identity_in_hand_is_so_for_that_read_alone(self):
        """Review of P3CF: kept on after its read, an IDENTITY that failed kept every later read from the wait."""
        from s2i_hub import protocol
        from s2i_hub.sources import gateway as g
        said = []

        class Sink:
            def on_connection(self, *args):
                pass

            def on_packet(self, gateway_id, packet):
                said.append(("packet", packet["kind"]))

            def wants_info(self, gateway_id):
                return False

            def identity_coming(self, gateway_id, coming=True):
                said.append(("coming", coming))

        reads = [b"batch", b""]

        class Reader:
            async def read(self, size):
                return reads.pop(0)

        class Writer:
            def write(self, data):
                pass

            async def drain(self):
                pass

        source = g.GatewaySource("gw-2", None, g.PORT, Sink())
        batch = [{"kind": protocol.RADAR_STATE}, {"kind": protocol.IDENTITY, "serial": "F4CE360016BC", "nodes": {}}]
        with mock.patch.object(g.protocol, "StreamDecoder", lambda: SimpleNamespace(feed=lambda data: list(batch))):
            asyncio.run(source._session(Reader(), Writer()))
        self.assertIn(("coming", True), said)
        self.assertEqual(said[-1], ("coming", False), "let go once that read is done")

    def test_a_new_link_is_asked_again_only_by_its_own_answers(self):
        """Review of P3CE: the last link's answer, or its version, asked a new link that had not answered."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            gateways(hub)
            state = hub.states["gw-2"]
            state.info_held, state.version, state.boot_key, state.key_asks = True, "0.3.22", None, 0
            hub._connection("gw-2", False, "", 1)
            hub._connection("gw-2", True, "", 2)
            asked = hub.wants_info("gw-2")
        self.assertFalse(asked)


class HeldForTheChange(unittest.TestCase):
    """Review of P3CG: the hold for a change over USB lived with the request, not with the shell doing the change."""

    def rooms(self, folder):
        hub = hub_in(folder)
        for gid in ("gw-1", "gw-2"):
            hub.states[gid] = GatewayState(gid, "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
        hub.boards.seen("gateway", "AAAA0001", 1)
        hub.boards.seen("gateway", "BBBB0002", 1)
        return hub

    def test_a_hold_is_its_changes_own_and_keeps_the_rooms_slot(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = self.rooms(folder)
            boards = hub.boards
            first = boards.hold("gw-2", "gateway:AAAA0001")
            second = boards.hold("gw-2", "gateway:AAAA0001")   # another change of the same room, the same board
            other = boards.hold("gw-2", "gateway:BBBB0002")    # the room's slot is kept for A meanwhile
            b_taken = boards.claim("gw-2", "gateway:BBBB0002")  # B's IDENTITY on gw-2's link meanwhile
            stranger = object()
            try:
                boards.let_go(stranger, keep=False)             # another change's word lets go of nothing
            except TypeError:
                self.fail("a hold has no token of its own")
            still = getattr(boards, "being_set_up", lambda board: board in boards.holds)("gateway:AAAA0001")
            taken = boards.let_go(first, keep=True)
            slot = boards.boards["gateway:AAAA0001"].get("slot")
        self.assertIsNotNone(first)
        self.assertEqual((second, other, b_taken, still, taken, slot), (None, None, False, True, True, "gw-2"))

    def test_a_cancelled_request_does_not_let_go_while_the_shell_still_writes(self):
        """Cancelled while the shell read the networks, the request let go of its hold; gw-1 took the board, and the
        shell's thread still sent the change."""
        import threading
        from s2i_hub import gateway_wifi
        from s2i_hub.api import create_app
        from s2i_hub.gateway_wifi import GatewayWifi, Network, PracticeShell
        reading, go, finished = threading.Event(), threading.Event(), threading.Event()

        class Slow(PracticeShell):
            def __init__(self):
                super().__init__([Network("Common", "WPA2-PSK", "p1"), Network("Other", "WPA2-PSK", "p2")])
                self.typed = []

            def run(self, command, answer_s=None, until=None):
                self.typed.append(command)
                if command == "s2i diagnostics":
                    return "Device=AAAA0001 type=s2i-gateway version=0.3.22\r\nuart:~$ "
                if command == "wifi cred list" and not reading.is_set():
                    reading.set()
                    go.wait(5)
                return super().run(command, answer_s, until)

            def close(self):
                super().close()
                finished.set()
        shell = Slow()

        async def run():
            with tempfile.TemporaryDirectory() as folder:
                hub = self.rooms(folder)
                hub.wifi = GatewayWifi(lambda: shell)
                app = create_app(hub)
                forget = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/api/wifi/{gateway}/forget")
                from s2i_hub.api import WifiChoice
                task = asyncio.create_task(forget(gateway="gw-2", choice=WifiChoice(ssid="Common", seen_serial="AAAA0001")))
                await asyncio.to_thread(reading.wait, 5)
                task.cancel()   # the request goes; the shell's thread goes on
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                held_on = "gateway:AAAA0001" in hub.boards.holds
                took = hub.boards.claim("gw-1", "gateway:AAAA0001")   # gw-1 hears it meanwhile
                go.set()
                await asyncio.to_thread(finished.wait, 5)
                return held_on, took, hub.boards.boards["gateway:AAAA0001"].get("slot"), dict(hub.boards.holds)
        with mock.patch.object(gateway_wifi, "computer_network", lambda: None):
            held_on, took, slot, holds = asyncio.run(run())
        self.assertEqual((held_on, took), (True, False), "held until the shell is done, the request cancelled or not")
        self.assertIn('wifi cred delete "Common"', shell.typed)
        self.assertEqual((slot, holds), ("gw-2", {}), "the change done, the board gw-2's, the hold let go by the shell's thread")

    def test_bluetooth_asks_no_other_rooms_board(self):
        """Nearby asked a board room gw-1 had, from gw-2, by a J-Link the Hub knew for no board."""
        from fastapi.testclient import TestClient
        from s2i_hub import gateway_wifi
        from s2i_hub.api import create_app
        from s2i_hub.gateway_wifi import GatewayWifi, PracticeShell

        class Says(PracticeShell):
            def __init__(self):
                super().__init__([])
                self.typed = []

            def run(self, command, answer_s=None, until=None):
                self.typed.append(command)
                if command == "s2i diagnostics":
                    return "Device=AAAA0001 type=s2i-gateway version=0.3.22\r\nuart:~$ "
                return super().run(command, answer_s, until)
        shell = Says()
        with tempfile.TemporaryDirectory() as folder:
            hub = self.rooms(folder)
            hub.boards.claim("gw-1", "gateway:AAAA0001")
            hub.wifi = GatewayWifi(lambda: shell)
            with mock.patch.object(gateway_wifi, "computer_network", lambda: None):
                answer = TestClient(create_app(hub)).post("/api/bluetooth/gw-2/scan?jlink=101")
        self.assertEqual(answer.status_code, 409)
        self.assertNotIn("s2i_ble nearby", shell.typed)

    def test_a_board_being_set_up_is_looked_for_again_soon_by_the_other_room(self):
        """Held for gw-2's change over USB, it was taken by gw-1's search for another room's, and passed by for 120 s."""
        from s2i_hub import hub as H
        refused = []
        with tempfile.TemporaryDirectory() as folder:
            hub = self.rooms(folder)
            token = hub.boards.hold("gw-2", "gateway:AAAA0001")
            hub.sources["gw-1"] = SimpleNamespace(searching=True, refuse=lambda *a: refused.append(a), send=lambda *a, **k: True)
            taken = hub._identity(hub.states["gw-1"], {"serial": "AAAA0001", "nodes": {}}, 1000)
        self.assertFalse(taken)
        self.assertEqual(len(refused), 1)
        self.assertEqual(refused[0][1:], (getattr(H, "UNNAMED_AVOID_S", None),), "tried again soon, not in 120 s")


class SearchedLinksTakeOnlyNamedGateways(unittest.IsolatedAsyncioTestCase):
    """Review of P3CB: with two rooms searching, a gateway that never says which board it is was taken by whichever
    found it, into a room that had another board too."""

    async def start(self, version, serial=None):
        from s2i_hub import discover
        from s2i_hub.hub import Config, Hub
        from tests.test_boards import R2, FakeGateway
        self.folder = tempfile.TemporaryDirectory()
        self.fake = FakeGateway(version=version, hz=20, serial=serial, radar=R2)
        await self.fake.start()

        async def first(hosts, port):
            return "127.0.0.1" if "127.0.0.1" in hosts else None
        self.patches = [mock.patch.object(discover, "local_networks", lambda: ["here"]),
                        mock.patch.object(discover, "hosts_of", lambda networks, first=(): [*first, "127.0.0.1"]),
                        mock.patch.object(discover, "reachable", lambda host, networks=None: True),
                        mock.patch.object(discover, "find_first", first)]
        for patch in self.patches:
            patch.start()
        self.hub = Hub(Config(Path(self.folder.name), [f"auto:{self.fake.port}"]))
        await self.hub.start()
        self.state = self.hub.states["gw-1"]

    async def asyncTearDown(self):
        await self.hub.stop()
        await self.fake.stop()
        for patch in self.patches:
            patch.stop()
        self.folder.cleanup()

    async def test_one_too_old_to_say_is_passed_by(self):
        from tests.test_boards import wait_for
        await self.start((0, 3, 15))
        await wait_for(lambda: "127.0.0.1" in self.hub.sources["gw-1"].avoid)
        self.assertNotEqual(self.state.version, "0.3.15")
        self.assertFalse(self.hub.waived.get("gw-1"))
        self.assertIn("gateway.unnamed", [e["kind"] for e in self.hub.timeline.list("gw-1")])

    async def test_one_that_never_says_is_never_taken_and_is_passed_by(self):
        """Review of P3CC: one that talked and never said who it was held the searching link for good."""
        from s2i_hub import hub as H
        from tests.test_boards import wait_for
        await self.start((0, 3, 18))
        source = self.hub.sources["gw-1"]
        with mock.patch.object(H, "IDENTITY_SEARCH_MS", 300, create=True):
            await wait_for(lambda: "127.0.0.1" in source.avoid)
        import time
        self.assertLessEqual(source.avoid["127.0.0.1"] - time.monotonic(), getattr(H, "UNNAMED_AVOID_S", 0), "tried again soon: it may only be slow")
        self.assertFalse(self.hub.waived.get("gw-1"))
        self.assertIsNone(self.state.frame, "nothing it sends is used")
        unnamed = [e for e in self.hub.timeline.list("gw-1") if e["kind"] == "gateway.unnamed"]
        self.assertEqual([e["detail"].get("old") for e in unnamed], [False])


class PanelChoosesBoard(unittest.TestCase):
    def test_the_panel_asks_which_gateway_and_keeps_to_it(self):
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        from tests.test_review15 import run_js
        out = run_js("wifi_choose_board.js", "wifi-panel.js")
        self.assertEqual(out["unchosen"]["asked"], ["GET /api/wifi/gw-2/boards"], "nothing read before one is chosen")
        self.assertEqual((out["unchosen"]["shown"], out["unchosen"]["jlink"]), (True, None))
        self.assertTrue(out["unchosen"]["said"].startswith("Several gateways are plugged in by USB"))
        self.assertEqual([o[:2] for o in out["unchosen"]["options"]],
                         [["", True], [G1, True], [G2, False], [NEW, False]], "another room's gateway is not offered")
        self.assertEqual(out["chosen"]["asked"], [f"GET /api/wifi/gw-2?jlink={G2}", f"POST /api/wifi/gw-2/scan?jlink={G2} {G2}",
                                                  f"POST /api/wifi/gw-2/forget {G2}"])
        self.assertEqual(out["chosen"]["saved"], ["Fei-House", "Fei_House_No.2"])
        self.assertEqual(out["one_left"], {"asked": ["GET /api/wifi/gw-2/boards", f"GET /api/wifi/gw-2?jlink={G2}"], "jlink": G2})
        self.assertEqual(out["own"], {"asked": ["GET /api/wifi/gw-2/boards", "GET /api/wifi/gw-2"], "jlink": None, "shown": False})

    def test_a_late_answer_for_the_board_chosen_before_is_let_go(self):
        """Review of P3CB: A chosen, then B; A's list came back last and the page, and a Forget, went back to A."""
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        from tests.test_review15 import run_js
        out = run_js("wifi_board_stale.js", "wifi-panel.js")
        self.assertEqual(out["before_choice"], {"asked": ["GET /api/wifi/gw-2/boards"], "choosing": True},
                         "nothing is asked of a gateway before one is chosen")
        self.assertEqual(out["late_answer"]["asked"], ["GET /api/wifi/gw-2?jlink=101", "GET /api/wifi/gw-2?jlink=202",
                                                       "POST /api/wifi/gw-2/forget 202"])
        self.assertEqual((out["late_answer"]["jlink"], out["late_answer"]["saved"], out["late_answer"]["seen"]),
                         ("202", ["B-saved", "Shared"], {"serial": "BBBB0002", "jlink": "202"}))
        self.assertEqual(out["other_rooms_alone"]["asked"], ["GET /api/wifi/gw-2/boards"], "another room's board is not read")
        self.assertTrue(out["other_rooms_alone"]["choosing"])

    def test_a_list_that_changes_the_board_lets_go_of_the_last_ones_answers(self):
        """Review of P3CC: A chosen, its list slow; Devices again had only B to choose; A's list came last and the page,
        and a Forget, went back to A. Before the list of boards came, Look asked a board anyway."""
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        from tests.test_review15 import run_js
        out = run_js("wifi_board_list_changed.js", "wifi-panel.js")
        self.assertEqual(out["list_changed"]["asked"], ["GET /api/wifi/gw-2/boards", "GET /api/wifi/gw-2?jlink=101",
                                                        "GET /api/wifi/gw-2/boards", "GET /api/wifi/gw-2?jlink=202",
                                                        "POST /api/wifi/gw-2/forget 202"])
        self.assertEqual((out["list_changed"]["jlink"], out["list_changed"]["saved"], out["list_changed"]["seen"]),
                         ("202", ["B-saved", "Shared"], {"serial": "BBBB0002", "jlink": "202"}))
        self.assertEqual(out["while_listing"], {"asked": ["GET /api/wifi/gw-2/boards"], "choosing": True})

    def test_the_gateway_on_usb_is_not_changed_while_a_network_is_joined(self):
        """Review of P3CD: while A joined a network the list could be set to B; the page went on acting on A, and a
        Forget after went to A with B shown."""
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        from tests.test_review15 import run_js
        out = run_js("wifi_board_while_joining.js", "wifi-panel.js")
        self.assertEqual(out["while_joining"], {"locked": True, "shown": "101", "jlink": "101"},
                         "locked, and a choice refused shows the gateway set up")
        self.assertEqual(out["after"], {"unlocked": True})
        self.assertEqual(out["forget"], ["POST /api/wifi/gw-2/forget 101"], "to A, the gateway shown")


if __name__ == "__main__":
    unittest.main()
