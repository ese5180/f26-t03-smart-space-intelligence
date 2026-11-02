"""Find a gateway on the computer's own networks. A hotspot hands out a new address, so a fixed
IP does not survive a change of room. Only a reply in LAN v1 counts as a gateway."""
import asyncio
import ipaddress
import socket

from . import protocol

CONNECT_TIMEOUT_S = .6
REPLY_TIMEOUT_S = 2.5    # the gateway reports its health every second
PARALLEL = 64


def _local_addresses():
    """The address the route out leaves from first: that is the Wi-Fi the gateway is likely on, ahead of a VPN or the
    adapter WSL makes."""
    addresses = []
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))  # Picks the route without sending anything.
        addresses.append(probe.getsockname()[0])
    except OSError:
        pass  # No route yet: the host name still lists the interfaces that are up.
    finally:
        probe.close()
    return addresses + sorted({info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})


def local_networks(addresses=None):
    """The /24 around each private IPv4 address of this computer, in the order the addresses come."""
    networks = []
    for text in addresses if addresses is not None else _local_addresses():
        address = ipaddress.ip_address(text)
        network = ipaddress.ip_network(f"{text}/24", strict=False)
        if address.is_private and not address.is_loopback and not address.is_link_local and network not in networks:
            networks.append(network)
    return networks


def reachable(host, networks=None):
    """Whether an address is on one of this computer's networks: one that is not cannot answer, however long it is tried."""
    address = ipaddress.ip_address(host)
    return any(address in network for network in (local_networks() if networks is None else networks))


async def _is_gateway(host, port):
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), CONNECT_TIMEOUT_S)
    except (OSError, asyncio.TimeoutError):
        return False
    try:
        writer.write(protocol.envelope(protocol.HELLO))
        await writer.drain()
        header = await asyncio.wait_for(reader.readexactly(protocol.HEADER.size), REPLY_TIMEOUT_S)
        return protocol.HEADER.unpack(header)[0] == protocol.MAGIC
    except (OSError, EOFError, asyncio.TimeoutError):
        return False
    finally:
        writer.close()


async def find_gateways(hosts, port):
    slots = asyncio.Semaphore(PARALLEL)

    async def check(host):
        async with slots:
            return host if await _is_gateway(host, port) else None

    return [host for host in await asyncio.gather(*map(check, hosts)) if host]


async def find_first(hosts, port):
    """The first gateway to answer. Hosts are tried in the order given, PARALLEL at a time, and the rest are dropped as soon
    as one answers: waiting for every other address to time out cost seconds for nothing."""
    slots = asyncio.Semaphore(PARALLEL)

    async def check(host):
        async with slots:
            return host if await _is_gateway(host, port) else None

    tasks = [asyncio.ensure_future(check(host)) for host in hosts]
    try:
        for done in asyncio.as_completed(tasks):
            if found := await done:
                return found
        return None
    finally:
        for task in tasks:
            task.cancel()


def hosts_of(networks, first=()):
    """Every host on these networks, with those in first that are on them ahead of the rest."""
    known = [host for host in dict.fromkeys(first) if reachable(host, networks)]
    return known + [str(host) for network in networks for host in network.hosts() if str(host) not in known]
