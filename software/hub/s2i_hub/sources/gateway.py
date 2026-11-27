"""TCP client for one gateway: the Hub is the gateway's single LAN receiver."""
import asyncio
from collections import deque
import logging
import socket
import time

from .. import discover, protocol

PORT = 7402
CONNECT_TIMEOUT_S = 3
IDLE_TIMEOUT_S = 4       # the gateway reports health every second; a reset sends no FIN
RETRY_S = 1
HELLO_PERIOD_S = 10
INFO_PERIOD_S = 2
REQUEST_WAIT_S = .5
OUTBOX = 16              # commands waiting for the link; one that waits longer than a session is dropped with it
AUDIO_OUTBOX = 64        # the speaker node's frames waiting, apart: they filled the commands' places, and a light, a
                         # binding or an alarm's event was refused while it spoke (review of 11/23, B-065)
SEARCH_PAUSE_S = 3
FORGET_AFTER = 3         # failed connections before a found address is searched for again
KNOWN = 8                # addresses a gateway answered at, tried first: a hotspot or router tends to hand one out again
AVOID_S = 120            # a gateway found that is not this room's is not tried again for this long (hub._identity)
BUSY_TRIES = 3           # sessions a gateway closed at once, before a searching link looks elsewhere for a while
BUSY_AVOID_S = 10        # it has a receiver already, another room's link most likely: two searching links that found one
                         # gateway at once kept the second on it for good, and the other gateway was never connected (11/26)
BUSY = "Gateway closed the connection; another receiver may be connected"
log = logging.getLogger(__name__)


class GatewaySource:
    """With no host it searches the local networks, and searches again if the gateway moves."""

    def __init__(self, gateway_id, host, port, sink):
        self.gateway_id = gateway_id
        self.host = host
        self.searching = host is None
        self.port = port
        self.sink = sink
        self.known = []          # newest first
        self.outbox = asyncio.Queue(OUTBOX)
        self.audio = deque()     # the speaker node's frames, in order, sent after the commands
        self.more = asyncio.Event()   # something is waiting to be sent
        self.avoid = {}          # host -> until when it is not tried: another room's gateway
        self.refused = None      # why the gateway on the link now is let go, said by the Hub
        self.busy = 0            # sessions in a row the gateway closed before saying anything
        self.spoke = False       # whether the gateway of the last session sent anything at all

    def refuse(self, reason, avoid_s=AVOID_S):
        """The Hub's word that this is not the gateway for this link: the session ends and the search goes past it, for
        avoid_s."""
        self.refused = reason
        self.refused_for = avoid_s

    def send(self, kind, payload=b""):
        """Queue a message for the gateway, sent at once if a session is up. False if too many are waiting. The speaker
        node's frames wait apart from the commands, which go first."""
        message = protocol.envelope(kind, payload)
        if kind == protocol.AUDIO_COMMAND:
            if len(self.audio) >= AUDIO_OUTBOX:
                return False
            self.audio.append(message)
        else:
            try:
                self.outbox.put_nowait(message)
            except asyncio.QueueFull:
                return False
        self.more.set()
        return True

    def _let_go_if_moved(self, networks=None):
        """A found address on none of this computer's networks cannot answer: after a change of network, three tries at it
        cost about 12 s before the search began."""
        if self.searching and self.host is not None and not discover.reachable(self.host, networks):
            self.host = None

    @staticmethod
    async def _networks():
        """This computer's networks, looked up off the event loop: its host name is looked up too, which can take
        seconds, and every link, the page and the care rules waited on it (review of 11/23, B-063)."""
        return await asyncio.to_thread(discover.local_networks)

    async def _search(self):
        while self.host is None:
            networks = await self._networks()
            where = ", ".join(map(str, networks)) or "no local network"
            self.sink.on_connection(self.gateway_id, False, f"Searching for a gateway on {where}")
            now = time.monotonic()
            self.avoid = {host: until for host, until in self.avoid.items() if until > now}
            hosts = [host for host in discover.hosts_of(networks, first=self.known) if host not in self.avoid]
            found = await discover.find_first(hosts, self.port)
            if found:
                self.host = found
                self.known = [found, *(host for host in self.known if host != found)][:KNOWN]
                self.sink.on_address(self.gateway_id, f"{self.host}:{self.port}")
            else:
                await asyncio.sleep(SEARCH_PAUSE_S)

    async def run(self):
        """Reconnects for as long as the Hub runs. A fault outside a session (the timeline unable to write while the link
        was noted down) ended this loop, unlogged, and the gateway was never connected again (fifth review, 11/21)."""
        while True:
            try:
                await self._connect_forever()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("The link to the gateway failed; starting it again")
                await asyncio.sleep(RETRY_S)

    async def _connect_forever(self):
        failures = 0
        while True:
            if self.searching and self.host is not None:
                self._let_go_if_moved(await self._networks())
            await self._search()
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port), CONNECT_TIMEOUT_S)
            except (OSError, asyncio.TimeoutError) as exc:
                self.sink.on_connection(self.gateway_id, False, str(exc) or "Connection timed out")
                failures += 1
                if self.searching and failures >= FORGET_AFTER:
                    self.host = None
                    failures = 0
                await asyncio.sleep(RETRY_S)
                continue
            failures = 0
            try:
                writer.get_extra_info("socket").setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                reason = await self._session(reader, writer)
            except (OSError, ValueError) as exc:
                reason = str(exc)
            except Exception as exc:  # a fault in a rule must not end the link for good
                log.exception("Reading from the gateway failed")
                reason = f"The Hub hit a fault and reconnected: {exc}"
            finally:
                writer.close()
            if self.refused:
                if self.searching:
                    self.avoid[self.host] = time.monotonic() + getattr(self, "refused_for", AVOID_S)
                    self.known = [host for host in self.known if host != self.host]
                    self.host = None
                self.refused = None
                self.busy = 0
            elif self.searching and not (self.spoke and getattr(self.sink, "accepted", lambda _: True)(self.gateway_id)):
                # closed, reset or silent before a first packet: held by another receiver, or no gateway of ours
                # that will talk; a reset or a silence kept the link on it as long as the closing did (review of P3CB);
                # or ended before the Hub took it as this room's: one that answered HELLO and closed did (review of P3CC)
                self.busy += 1
                if self.busy >= BUSY_TRIES:
                    self.avoid[self.host] = time.monotonic() + BUSY_AVOID_S
                    self.host = None
                    self.busy = 0
            else:
                self.busy = 0
            self.sink.on_connection(self.gateway_id, False, reason)
            await asyncio.sleep(RETRY_S)

    async def _session(self, reader, writer):
        while not self.outbox.empty():   # a light command from before the link went down would only arrive late
            self.outbox.get_nowait()
        self.audio.clear()
        requests = asyncio.create_task(self._requests(writer))
        decoder = protocol.StreamDecoder()
        announced = False
        self.spoke = False
        try:
            while True:
                try:
                    data = await asyncio.wait_for(reader.read(4096), IDLE_TIMEOUT_S)
                except asyncio.TimeoutError:
                    return f"No data for {IDLE_TIMEOUT_S} s"
                if not data:
                    return "Gateway closed the TCP stream" if announced else BUSY
                packets = list(decoder.feed(data))
                # one later in this read is not lost to the wait (review of P3CE), for this read alone (review of P3CF)
                coming = getattr(self.sink, "identity_coming", None)
                if not any(p.get("kind") == protocol.IDENTITY and "invalid" not in p and p.get("serial") for p in packets):
                    coming = None
                try:
                    for packet in packets:
                        if not announced:
                            announced = True
                            self.spoke = True
                            self.sink.on_connection(self.gateway_id, True)
                        if coming:
                            coming(self.gateway_id)
                        self.sink.on_packet(self.gateway_id, packet)
                        if self.refused:
                            return self.refused
                finally:
                    if coming:
                        coming(self.gateway_id, False)
        finally:
            requests.cancel()

    async def _requests(self, writer):
        """HELLO registers this receiver. A first INFO_REQUEST per connection is all an image that
        does not know it ever sees, so it costs one rejected packet on the gateway's counter."""
        next_hello = next_info = 0.0
        asked = False
        try:
            while True:
                now = time.monotonic()
                if now >= next_hello:
                    writer.write(protocol.envelope(protocol.HELLO))
                    next_hello = now + HELLO_PERIOD_S
                if now >= next_info and (not asked or self.sink.wants_info(self.gateway_id)):
                    writer.write(protocol.envelope(protocol.INFO_REQUEST))
                    asked = True
                    next_info = now + INFO_PERIOD_S
                await writer.drain()
                if self.outbox.empty() and not self.audio:
                    self.more.clear()
                    try:
                        await asyncio.wait_for(self.more.wait(), REQUEST_WAIT_S)
                    except asyncio.TimeoutError:
                        pass
                while not self.outbox.empty():   # the commands first: a light, a binding, an alarm's event
                    writer.write(self.outbox.get_nowait())
                while self.audio:
                    writer.write(self.audio.popleft())
        except OSError:
            pass  # The read loop reports the lost session.
