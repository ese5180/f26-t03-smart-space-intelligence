"""A LAN v1 gateway on localhost, for tests and --simulate. All its data is tagged synthetic."""
import asyncio
import math
import random
import struct
import time

from .. import protocol as p
from .person import Person

SYNTHETIC = 2
RADAR_DOWN_S, RADAR_CONNECT_S = 1, 1.5   # after Wi-Fi returns: scanning, then connecting


class FakeGateway:
    def __init__(self, version=(0, 2, 0), *, answers_info=True, port=0, hz=10, serial=None, radar=None, light=None,
                 speaker=None):
        """serial: say which board this is (IDENTITY, gateway 0.3.16), with the radar and light node, each (address,
        type) or None. Without it, like a gateway before 0.3.16."""
        self.serial = serial
        self.nodes = {"radar": radar, "light": light, "speaker": speaker}
        self.audio = []          # frames the Hub sent the speaker node (gateway 0.3.17)
        self.binds = {}          # role -> (mode, addresses), as the Hub last said
        self.version = version
        self.answers_info = answers_info
        self.port = port
        self.hz = hz
        self.confirmed = True
        self.boot_id = random.getrandbits(32)
        self.server = None
        self.writer = None
        self.registered = False
        self.seq = 0
        self.node_seq = 0
        self.frame = 0
        self.rejected = 0
        self.lights = []         # light commands the Hub sent, each answered OK as a light node would
        self.care = []           # care events the Hub sent for Memfault
        self.light_link = 2      # practice has a light node, subscribed; 0 takes it away
        self.frames_sent = 0
        self.points_peak = 0
        self.start_time = time.monotonic()
        self.radar_ready_at = self.start_time
        self.task = None
        self.person = Person()

    async def start(self):
        self.server = await asyncio.start_server(self._client, "127.0.0.1", self.port)
        self.port = self.server.sockets[0].getsockname()[1]
        if self.task is None:
            self.task = asyncio.create_task(self._run())

    async def stop(self):
        self._close_listener()
        if self.task:
            self.task.cancel()
            self.task = None

    def drop_client(self):
        if self.writer:
            self.writer.close()
        self.writer = None
        self.registered = False

    def _close_listener(self):
        self.drop_client()
        if self.server:
            self.server.close()
            self.server = None

    async def restart(self, *, swap_s, wifi_s, version=None, confirm_after_s=0):
        """A reset: silence through the MCUboot swap, then a new boot ID and Wi-Fi coming back."""
        self._close_listener()
        await asyncio.sleep(swap_s)
        self.boot_id = random.getrandbits(32)
        self.seq = 0
        self.start_time = time.monotonic()
        self.version = version or self.version
        self.confirmed = confirm_after_s == 0
        await asyncio.sleep(wifi_s)
        self.radar_ready_at = time.monotonic() + RADAR_DOWN_S + RADAR_CONNECT_S
        await self.start()
        if confirm_after_s:
            await asyncio.sleep(confirm_after_s)
            self.confirmed = True

    def uptime_ms(self):
        return int((time.monotonic() - self.start_time) * 1000)

    def send(self, kind, payload=b""):
        if not (self.writer and self.registered):
            return
        self.writer.write(p.envelope(kind, payload, self.boot_id, self.seq, self.uptime_ms() & 0xFFFFFFFF))
        self.seq += 1

    def link(self):
        left = self.radar_ready_at - time.monotonic()
        return 2 if left <= 0 else 1 if left <= RADAR_CONNECT_S else 0

    async def _client(self, reader, writer):
        if self.writer is not None:  # One active receiver, like the firmware.
            writer.close()
            return
        self.writer = writer
        self.registered = False
        decoder = p.StreamDecoder()
        try:
            while data := await reader.read(4096):
                for message in decoder.feed(data):
                    self._input(message)
        except (OSError, ValueError):
            pass
        finally:
            if self.writer is writer:
                self.writer = None
                self.registered = False
            writer.close()

    def _input(self, message):
        if message["kind"] == p.HELLO:
            self.registered = True
            self.send(p.HELLO)
        elif message["kind"] == p.INFO_REQUEST and self.answers_info:
            self.send(p.GATEWAY_INFO, p.encode_gateway_info(self.version, confirmed=self.confirmed))
            self._identity()
        elif message["kind"] == p.AUDIO_COMMAND and self.registered and "invalid" not in message:
            if self.connected_node("speaker"):
                self.audio.append(message["data"])
        elif message["kind"] == p.BIND and self.registered and self.serial and "invalid" not in message:
            self.binds[message["role"]] = (message["mode"], message["addresses"])
            self._identity()
        elif message["kind"] == p.LIGHT_COMMAND and self.registered:
            self.lights.append(message)
            self.send(p.LIGHT_ACK, struct.pack("<HB", message["command_seq"], 0))
        elif message["kind"] == p.CARE_EVENT and self.registered and "invalid" not in message:
            self.care.append(message)
        else:
            self.rejected += 1

    async def _run(self):
        tick = 0
        while True:
            await asyncio.sleep(1 / self.hz)
            tick += 1
            link = self.link()
            if link == 2:
                self.frame += 1
                target, motion = self.person.frame()
                frame = {"frame": self.frame, "targets": [target] if target else [], "motion": motion}
                self.send(p.TARGETS, p.encode_targets(frame, seq=self.node_seq & 0xFFFF, source=SYNTHETIC))
                self._points(target)
                self.node_seq += 1
                self.frames_sent += 1
            if tick % self.hz == 0:
                self._second(link)
            if self.writer:
                try:
                    await self.writer.drain()
                except OSError:
                    self.drop_client()

    def _points(self, target):
        """A body's worth of points round the person, in parts as a node from 11/2 sends them. Most come from the trunk,
        and only the legs and arms move fast. A waving hand puts a point or two over the head, to the person's right as
        they face the radar and a little in front, nearer it, as hands.py found real ones."""
        points = []
        for _ in range(random.randint(8, 18) if target else 0):
            z = round(random.triangular(-1300, 150, -300))
            fast = self.person.walking and z < -500
            points.append([target["x_mm"] + random.randint(-180, 180), target["y_mm"] + random.randint(-120, 120), z,
                           random.choice((400, -400, 50, -50)) if fast else random.choice((0, 0, 50, -50)), random.randint(40, 120)])
        if target and self.person.hand and random.random() < .6:
            away = math.hypot(target["x_mm"], target["y_mm"]) or 1
            right = (-target["y_mm"] / away, target["x_mm"] / away)   # facing the radar, which stands at 0, 0
            ahead = (-target["x_mm"] / away, -target["y_mm"] / away)
            for _ in range(random.randint(1, 2)):
                out, front = random.randint(220, 380), random.randint(100, 300)
                points.append([round(target["x_mm"] + right[0] * out + ahead[0] * front) + random.randint(-80, 80),
                               round(target["y_mm"] + right[1] * out + ahead[1] * front) + random.randint(-80, 80),
                               random.randint(350, 600), round(self.person.hand * random.randint(250, 400) / 50) * 50, random.randint(50, 90)])
        self.points_peak = max(self.points_peak, len(points))
        parts = [points[at:at + p.PART_POINTS] for at in range(0, len(points), p.PART_POINTS)] or [[]]
        for index, part in enumerate(parts):
            self.send(p.POINTS, p.encode_points(self.frame, index, len(parts), part))

    def connected_node(self, role):
        """The node of this role it has, as the firmware would: one the Hub's binding allows."""
        found = self.nodes.get(role)
        if found is None:
            return None
        mode, addresses = self.binds.get(role, (p.BIND_ANY, []))
        listed = found[0] in [address for address, _ in addresses]
        return found if mode == p.BIND_ANY or (listed if mode == p.BIND_ONLY else not listed) else None

    def _identity(self):
        if self.serial:
            self.send(p.IDENTITY, p.encode_identity(self.serial, self.connected_node("radar"), self.connected_node("light"),
                                                    self.connected_node("speaker")))

    def speaker_frame(self, data):
        """A frame from the speaker node, passed on as the gateway does."""
        if self.connected_node("speaker"):
            self.send(p.AUDIO, data)

    def _second(self, link):
        self._identity()
        if self.connected_node("speaker"):   # its status, as the node sends it each second
            self.speaker_frame(bytes([2, 1, 0x40 | 0x80, 0, 70]) + bytes(26))
        self.send(p.GATEWAY_STATUS, p.HEALTH.pack(self.frames_sent, self.rejected, 0, self.seq, 0))
        diag = p.BLE_DIAG.pack(1, 0, link, SYNTHETIC if link else 255, 247 if link else 0, 0, 77, 1,
                               self.frames_sent, 0, 0, 0, 0, 0)
        self.send(p.BLE_DIAGNOSTICS, diag)
        self.send(p.BLE_DIAGNOSTICS, p.BLE_DIAG.pack(1, 1, self.light_link, 255, 23 if self.light_link else 0, 0, 0, 0, len(self.lights), 0, 0, 0, 0, 0))
        if link == 2:
            status = p.STATUS.pack(1, SYNTHETIC, 77, 1000, self.frame, 0, 0, 0, 500000, 0, 0)
            self.send(p.NODE_STATUS, status + bytes([0]) + self.points_peak.to_bytes(2, "little"))
            self.points_peak = 0
