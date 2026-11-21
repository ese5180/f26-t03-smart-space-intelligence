"""Play a recording through the same pipeline as a gateway. It stays tagged replay, even if live."""
import asyncio
import json

from .. import protocol

GAP_MS = 4000            # the same silence that ends a live session
MAX_SLEEP_S = 5
FRAME_MS = 100
LATEST_MS = 3e13         # Windows has no local time past the year 3000
# A replay from a moment (History, Alerts, Watch): it plays from LEAD_MS before it at its own speed, and runs the HISTORY_MS
# before that at once, because the rules need them (a still track takes minutes to count; "replays need ten minutes")
LEAD_MS = 30_000
HISTORY_MS = 10 * 60_000
YIELD_EVERY = 200        # packets run at once between letting the rest of the Hub have a turn


def _parsed(line):
    try:
        return json.loads(line)
    except ValueError:
        return None


def span_of(path):
    """(first, last) moment in a Hub recording, read from its first and last lines, or (None, None): for the replay's
    progress bar."""
    def stamp(line):
        packet = _parsed(line)
        value = packet.get("received_unix_ms") if isinstance(packet, dict) else None
        return value if type(value) in (int, float) and 0 <= value < LATEST_MS else None
    try:
        with path.open("rb") as stream:
            first = stamp(stream.readline().decode("utf-8", "replace"))
            stream.seek(0, 2)
            size = stream.tell()
            stream.seek(max(0, size - 64 * 1024))
            tail = stream.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None, None
    last = next((value for value in map(stamp, reversed(tail)) if value is not None), None)
    return first, last


def read_packets(path):
    """Yield (t_ms, packet) from Hub or monitor records, or from {frame, targets} lines. A line that is none of these, as
    one cut short by a power loss, comes back marked invalid like a bad packet from a gateway, and the rest still plays."""
    t_ms = 0
    seq = 0
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if not line.strip():
                continue
            packet = _parsed(line)
            if isinstance(packet, dict) and "kind" not in packet and "frame" in packet and "targets" in packet:
                t_ms += FRAME_MS
                packet = {"kind": protocol.TARGETS, "gateway_boot_id": 1, "gateway_seq": seq,
                          "gateway_uptime_ms": t_ms, "source": "replay", "seq": seq & 0xFFFF, "frame": packet["frame"],
                          "targets": packet["targets"], "received_unix_ms": t_ms}
                seq += 1
            stamp = packet.get("received_unix_ms", t_ms) if isinstance(packet, dict) else None
            if not protocol.well_formed(packet) or type(stamp) not in (int, float) or not 0 <= stamp < LATEST_MS:
                yield t_ms, {"invalid": "Not a packet this Hub recorded"}
                continue
            t_ms = packet.pop("received_unix_ms", t_ms)
            yield t_ms, packet


class ReplaySource:
    gateway_id = "replay"

    def __init__(self, path, speed, sink, from_ms=None):
        self.path = path
        self.speed = speed
        self.sink = sink
        self.play_from = None if from_ms is None else from_ms - LEAD_MS
        self.first_ms, self.last_ms = span_of(path)
        self.at_ms = None                  # the moment of the packet played last
        self.going = asyncio.Event()       # cleared while paused
        self.going.set()

    def pause(self, paused):
        if paused:
            self.going.clear()
        else:
            self.going.set()

    def snapshot(self):
        return {"first_ms": self.first_ms, "last_ms": self.last_ms, "at_ms": self.at_ms, "paused": not self.going.is_set(),
                "speed": self.speed}

    async def run(self):
        previous = None
        fast = 0
        try:
            for t_ms, packet in read_packets(self.path):
                if self.play_from is not None and t_ms < self.play_from - HISTORY_MS:
                    continue
                if previous is not None:
                    gap = t_ms - previous
                    if gap >= GAP_MS:
                        self.sink.on_connection(self.gateway_id, False, "Silence in the recording", t_ms=previous)
                    if self.play_from is not None and t_ms < self.play_from:
                        fast += 1
                        if fast % YIELD_EVERY == 0:
                            await asyncio.sleep(0)
                    else:
                        await asyncio.sleep(min(max(gap, 0) / 1000 / self.speed, MAX_SLEEP_S))
                        await self.going.wait()
                else:
                    gap = GAP_MS
                if gap >= GAP_MS:
                    self.sink.on_connection(self.gateway_id, True, t_ms=t_ms)
                previous = t_ms
                self.at_ms = t_ms
                if "source" in packet:
                    packet["source"] = "replay"
                self.sink.on_packet(self.gateway_id, packet, t_ms=t_ms)
        finally:
            self.sink.on_connection(self.gateway_id, False, "Replay finished", t_ms=previous or 0)
