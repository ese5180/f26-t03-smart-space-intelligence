import asyncio
import ipaddress
import sys
from pathlib import Path
import tempfile
import unittest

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

    async def test_nothing_listening_is_not_a_gateway(self):
        server = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        server.close()
        await server.wait_closed()
        self.assertEqual(await discover.find_gateways(["127.0.0.1"], port), [])


class Search(unittest.IsolatedAsyncioTestCase):
    async def test_source_finds_the_gateway_and_reports_its_address(self):
        fake = FakeGateway(hz=20)
        await fake.start()
        folder = tempfile.TemporaryDirectory()
        hub = Hub(Config(Path(folder.name)))
        original = discover.local_networks, discover.hosts_of
        discover.local_networks = lambda: [ipaddress.ip_network("127.0.0.0/30")]
        discover.hosts_of = lambda networks: ["127.0.0.1"]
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


if __name__ == "__main__":
    unittest.main()
