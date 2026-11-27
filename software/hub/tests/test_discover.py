import asyncio
import ipaddress
import sys
from pathlib import Path
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import discover
from s2i_hub.hub import Config, Hub
from s2i_hub.sources.fake_gateway import FakeGateway
from s2i_hub.sources.gateway import GatewaySource


class Networks(unittest.TestCase):
    def test_keeps_private_networks_only(self):
        found = discover.local_networks(["192.168.1.161", "127.0.0.1", "169.254.3.4", "8.8.8.8"])
        self.assertEqual(found, [ipaddress.ip_network("192.168.1.0/24")])

    def test_phone_hotspot_ranges_are_covered(self):
        self.assertEqual(len(discover.local_networks(["172.20.10.3", "192.168.43.17", "192.168.137.1"])), 3)

    def test_hosts_leave_out_network_and_broadcast(self):
        hosts = discover.hosts_of([ipaddress.ip_network("10.0.0.0/24")])
        self.assertEqual((len(hosts), hosts[0], hosts[-1]), (254, "10.0.0.1", "10.0.0.254"))

    def test_the_network_with_the_route_out_comes_first(self):
        """A VPN or a virtual adapter for WSL is searched after the Wi-Fi the gateway is likely on."""
        found = discover.local_networks(["192.168.1.161", "172.29.80.1", "10.0.0.5"])
        self.assertEqual(found[0], ipaddress.ip_network("192.168.1.0/24"))
        self.assertEqual(len(found), 3)

    def test_where_a_gateway_was_found_before_is_tried_first(self):
        hosts = discover.hosts_of([ipaddress.ip_network("10.0.0.0/24")], first=["10.0.0.77", "192.168.1.5"])
        self.assertEqual(hosts[:2], ["10.0.0.77", "10.0.0.1"])   # one on a network this computer is not on is left out
        self.assertEqual((len(hosts), hosts.count("10.0.0.77")), (254, 1))

    def test_an_address_is_reachable_only_on_a_network_this_computer_is_on(self):
        networks = [ipaddress.ip_network("172.20.10.0/24")]
        self.assertTrue(discover.reachable("172.20.10.4", networks))
        self.assertFalse(discover.reachable("192.168.1.70", networks))


class Probe(unittest.IsolatedAsyncioTestCase):
    async def test_a_gateway_is_recognised(self):
        fake = FakeGateway(hz=20)
        await fake.start()
        self.assertEqual(await discover.find_gateways(["127.0.0.1"], fake.port), ["127.0.0.1"])
        await fake.stop()

    async def test_another_service_on_the_port_is_not_a_gateway(self):
        async def web_server(reader, writer):
            await reader.read(64)
            writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n" + bytes(32))
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(web_server, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        self.assertEqual(await discover.find_gateways(["127.0.0.1"], port), [])
        server.close()

    async def test_the_first_gateway_to_answer_ends_the_search(self):
        answered = []

        async def probe(host, port):
            await asyncio.sleep(.05 if host == "10.0.0.9" else 5)
            answered.append(host)
            return host == "10.0.0.9"
        with mock.patch.object(discover, "_is_gateway", probe):
            found = await discover.find_first(["10.0.0.9", *(f"10.0.0.{n}" for n in range(10, 200))], 7402)
        self.assertEqual(found, "10.0.0.9")
        # none of the slow ones was waited for. (Not timed: on a busy machine, starting and stopping 191 probes took
        # 1.66 s, and a 1 s limit failed.)
        self.assertEqual(answered, ["10.0.0.9"])

    async def test_no_answer_finds_nothing(self):
        async def probe(host, port):
            return False
        with mock.patch.object(discover, "_is_gateway", probe):
            self.assertIsNone(await discover.find_first(["10.0.0.1", "10.0.0.2"], 7402))

    async def test_nothing_listening_is_not_a_gateway(self):
        server = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        server.close()
        await server.wait_closed()
        self.assertEqual(await discover.find_gateways(["127.0.0.1"], port), [])


class Search(unittest.IsolatedAsyncioTestCase):
    async def test_source_finds_the_gateway_and_reports_its_address(self):
        # one that says which board it is: a searching link takes no other (review of P3CB)
        fake = FakeGateway(version=(0, 3, 16), hz=20, serial="GW-A")
        await fake.start()
        folder = tempfile.TemporaryDirectory()
        hub = Hub(Config(Path(folder.name)))
        original = discover.local_networks, discover.hosts_of
        discover.local_networks = lambda: [ipaddress.ip_network("127.0.0.0/30")]
        discover.hosts_of = lambda networks, first=(): ["127.0.0.1"]
        try:
            await hub.start()
            hub._add_gateway("gw-1", "gateway", None, fake.port)
            state = hub.states["gw-1"]
            self.assertEqual(state.address, "")
            for _ in range(160):
                if state.frame:
                    break
                await asyncio.sleep(.05)
            self.assertEqual(state.address, f"127.0.0.1:{fake.port}")
            self.assertTrue(state.frame)
        finally:
            discover.local_networks, discover.hosts_of = original
            await hub.stop()
            await fake.stop()
            folder.cleanup()

    def test_fixed_address_never_searches(self):
        source = GatewaySource("gw-1", "192.168.1.70", 7402, None)
        self.assertFalse(source.searching)

    def test_an_address_left_behind_on_another_network_is_let_go_at_once(self):
        """The computer joined another network: three tries at the old address cost about 12 s for nothing."""
        source = GatewaySource("gw-1", None, 7402, None)
        source.host = "192.168.1.70"
        with mock.patch.object(discover, "local_networks", lambda: [ipaddress.ip_network("172.20.10.0/24")]):
            source._let_go_if_moved()
        self.assertIsNone(source.host)

    def test_a_fixed_address_is_kept_whatever_the_network(self):
        source = GatewaySource("gw-1", "192.168.1.70", 7402, None)
        with mock.patch.object(discover, "local_networks", lambda: [ipaddress.ip_network("172.20.10.0/24")]):
            source._let_go_if_moved()
        self.assertEqual(source.host, "192.168.1.70")

    async def test_a_search_tries_where_the_gateway_was_before(self):
        asked = []

        async def first(hosts, port):
            asked.append(hosts)
            return hosts[0]
        source = GatewaySource("gw-1", None, 7402, mock.Mock())
        source.known = ["172.20.10.4"]
        with mock.patch.object(discover, "local_networks", lambda: [ipaddress.ip_network("172.20.10.0/24")]), \
                mock.patch.object(discover, "find_first", first):
            await source._search()
        self.assertEqual((asked[0][0], source.host), ("172.20.10.4", "172.20.10.4"))


if __name__ == "__main__":
    unittest.main()
