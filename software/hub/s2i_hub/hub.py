"""The Hub: every source feeds one pipeline, and every consumer reads from it."""
import asyncio
from dataclasses import dataclass, field
from pathlib import Path
import time

from . import protocol
from .rooms import Rooms
from .sources.fake_gateway import FakeGateway
from .sources.gateway import PORT, GatewaySource
from .sources.replay import ReplaySource
from .state import GatewayState
from .store import Recorder, Timeline

TICK_S = 1
SUBSCRIBER_QUEUE = 128
SIM_SWAP_S, SIM_WIFI_S, SIM_CONFIRM_S = 5, 2, 8
AUTO = "auto"
HISTORY_KINDS = ("gateway.version", "gateway.confirmed", "gateway.updated", "gateway.restart_done")


def wall_ms():
    return int(time.time() * 1000)


@dataclass
class Config:
    data_dir: Path
    gateways: list = field(default_factory=list)   # host or host:port
    recordings: list = field(default_factory=list)  # extra folders of JSONL recordings
    simulate: bool = False


class Hub:
    def __init__(self, config):
        self.config = config
        self.states = {}
        self.tasks = []
        self.subscribers = set()
        self.replay_task = None
        self.replay_name = None
        self.fake = None
        self.update_task = None
        self.timeline = None
        self.recorder = Recorder(config.data_dir / "records")
        self.rooms = Rooms(config.data_dir / "rooms")

    # Sources call these. t_ms is the recorded time during replay.

    def on_connection(self, gateway_id, connected, detail="", t_ms=None):
        state = self.states[gateway_id]
        now = wall_ms() if t_ms is None else t_ms
        self._notes(state, state.connection(connected, now, detail), now)

    def on_packet(self, gateway_id, packet, t_ms=None):
        state = self.states[gateway_id]
        now = wall_ms() if t_ms is None else t_ms
        if state.kind == "gateway":
            self.recorder.write(gateway_id, {**packet, "received_unix_ms": now})
        accepted = state.packets
        self._notes(state, state.packet(packet, now), now)
        if packet.get("kind") == protocol.TARGETS and state.packets != accepted:
            self._publish({"type": "frame", "gateway": gateway_id, "source": packet["source"],
                           **state.frame, "motion": packet.get("motion")})

    def on_address(self, gateway_id, address):
        self.states[gateway_id].address = address

    def wants_info(self, gateway_id):
        return self.states[gateway_id].wants_info()

    def _notes(self, state, notes, now):
        for kind, detail in notes:
            entry = self.timeline.add(state.id, kind, detail, now, persist=state.kind == "gateway")
            self._publish({"type": "timeline", "entry": entry})

    def _publish(self, message):
        for queue in self.subscribers:
            if queue.full():
                queue.get_nowait()  # A slow page loses old messages; the Hub never waits for it.
            queue.put_nowait(message)

    def subscribe(self):
        queue = asyncio.Queue(SUBSCRIBER_QUEUE)
        self.subscribers.add(queue)
        return queue

    def unsubscribe(self, queue):
        self.subscribers.discard(queue)

    def snapshot(self):
        now = wall_ms()
        return {"t_ms": now, "gateways": [s.snapshot(self._clock(s, now)) for s in self.states.values()],
                "replay": {"running": self.replay_running(), "recording": self.replay_name},
                "room": {key: layout for key, layout in self.rooms.current().items() if key != "zones"},
                "simulate": self.fake is not None}

    def devices(self):
        now = wall_ms()
        return [{"id": s.id, "kind": s.kind, "address": s.address, "connected": s.connected,
                 "version": s.version, "confirmed": s.confirmed, "build_id": s.build_id, "restarts": s.restarts,
                 "radar": s.radar.snapshot(s.connected)["state"], "light": s.light.snapshot(s.connected)["state"],
                 "link": s.link_health.summary(now), "alerts": s.link_health.active()}
                for s in self.states.values() if s.kind != "replay"]

    def history(self, gateway_id):
        """Newest first. A version appears when it changes, not each time the Hub reconnects."""
        shown, last = [], None
        for entry in reversed(self.timeline.history(gateway_id, HISTORY_KINDS)):
            version = entry["detail"].get("version")
            if entry["kind"] != "gateway.version" or version != last:
                shown.append(entry)
            last = version or last
        return shown[::-1]

    def save_layout(self, zones):
        before = self.rooms.current()["zones"]
        return self._apply_layout(before, self.rooms.save(zones, wall_ms()), "room.saved")

    def restore_layout(self, version):
        before = self.rooms.current()["zones"]
        return self._apply_layout(before, self.rooms.use(version), "room.restored")

    def _apply_layout(self, before, layout, kind):
        """The same layout again changes nothing, so the areas keep what they have observed."""
        zones = layout["zones"]
        if zones != before:
            now = wall_ms()
            for state in self.states.values():
                state.zones.set_zones(zones)
                self._notes(state, [(kind, {"version": layout["version"], "zones": len(zones)})], now)
            self._publish({"type": "layout", "version": layout["version"]})
        return layout

    @staticmethod
    def _clock(state, now):
        return state.last_packet_ms if state.kind == "replay" else now

    async def _ticker(self):
        while True:
            await asyncio.sleep(TICK_S)
            now = wall_ms()
            for state in list(self.states.values()):
                if state.kind != "replay":
                    self._notes(state, state.tick(now), now)
            self._publish({"type": "state", **self.snapshot()})

    def recordings(self):
        folders = [self.recorder.directory, *self.config.recordings]
        found = [path for folder in folders if folder.is_dir() for path in folder.glob("*.jsonl")]
        files = sorted(found, key=lambda path: path.stat().st_mtime, reverse=True)
        return {path.name: path for path in files}

    def replay_running(self):
        return self.replay_task is not None and not self.replay_task.done()

    def start_replay(self, name, speed):
        path = self.recordings()[name]
        self.stop_replay()
        self.timeline.clear("replay")
        self.states["replay"] = GatewayState("replay", "replay", name, self.rooms.current()["zones"])
        self.replay_name = name
        self.replay_task = asyncio.create_task(ReplaySource(path, speed, self).run())

    def stop_replay(self):
        if self.replay_running():
            self.replay_task.cancel()

    def simulate_update(self):
        """Rehearse the timeline: a shortened swap, then the next patch version as a test image."""
        if self.update_task is None or self.update_task.done():
            major, minor, patch = self.fake.version
            self.update_task = asyncio.create_task(self.fake.restart(
                swap_s=SIM_SWAP_S, wifi_s=SIM_WIFI_S, version=(major, minor, patch + 1),
                confirm_after_s=SIM_CONFIRM_S))

    async def start(self):
        self.timeline = Timeline(self.config.data_dir / "hub.db")  # SQLite stays on this thread.
        for number, gateway in enumerate(self.config.gateways, 1):
            host, _, port = gateway.partition(":")
            self._add_gateway(f"gw-{number}", "gateway", None if host == AUTO else host, int(port or PORT))
        if self.config.simulate:
            self.fake = FakeGateway()
            await self.fake.start()
            self._add_gateway("sim", "simulator", "127.0.0.1", self.fake.port)
        self.tasks.append(asyncio.create_task(self._ticker()))

    def _add_gateway(self, gateway_id, kind, host, port):
        address = f"{host}:{port}" if host else ""
        self.states[gateway_id] = GatewayState(gateway_id, kind, address, self.rooms.current()["zones"])
        self.tasks.append(asyncio.create_task(GatewaySource(gateway_id, host, port, self).run()))

    async def stop(self):
        pending = [*self.tasks, *(t for t in (self.replay_task, self.update_task) if t)]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        if self.fake:
            await self.fake.stop()
        self.recorder.close()
        self.timeline.close()
