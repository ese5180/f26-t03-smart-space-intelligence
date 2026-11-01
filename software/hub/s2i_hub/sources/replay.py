"""Play a recording through the same pipeline as a gateway. It stays tagged replay, even if live."""
import asyncio
import json

from .. import protocol

GAP_MS = 4000            # the same silence that ends a live session
MAX_SLEEP_S = 5
FRAME_MS = 100
LATEST_MS = 3e13         # Windows has no local time past the year 3000


def _parsed(line):
    try:
        return json.loads(line)
    except ValueError:
        return None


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

    def __init__(self, path, speed, sink):
        self.path = path
        self.speed = speed
        self.sink = sink

    async def run(self):
        previous = None
        try:
            for t_ms, packet in read_packets(self.path):
                if previous is not None:
                    gap = t_ms - previous
                    if gap >= GAP_MS:
                        self.sink.on_connection(self.gateway_id, False, "Silence in the recording", t_ms=previous)
                    await asyncio.sleep(min(max(gap, 0) / 1000 / self.speed, MAX_SLEEP_S))
                else:
                    gap = GAP_MS
                if gap >= GAP_MS:
                    self.sink.on_connection(self.gateway_id, True, t_ms=t_ms)
                previous = t_ms
                if "source" in packet:
                    packet["source"] = "replay"
                self.sink.on_packet(self.gateway_id, packet, t_ms=t_ms)
        finally:
            self.sink.on_connection(self.gateway_id, False, "Replay finished", t_ms=previous or 0)
