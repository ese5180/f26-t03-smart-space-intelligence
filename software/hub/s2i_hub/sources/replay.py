"""Play a recording through the same pipeline as a gateway. It stays tagged replay, even if live."""
import asyncio
import json

from .. import protocol

GAP_MS = 4000            # the same silence that ends a live session
MAX_SLEEP_S = 5
FRAME_MS = 100


def read_packets(path):
    """Yield (t_ms, packet) from Hub or monitor records, or from {frame, targets} lines."""
    t_ms = 0
    seq = 0
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            packet = json.loads(line)
            if "kind" not in packet:
                t_ms += FRAME_MS
                packet = {"kind": protocol.TARGETS, "gateway_boot_id": 1, "gateway_seq": seq,
                          "gateway_uptime_ms": t_ms, "source": "replay", "seq": seq & 0xFFFF, "frame": packet["frame"],
                          "targets": packet["targets"], "received_unix_ms": t_ms}
                seq += 1
            yield packet.pop("received_unix_ms", t_ms), packet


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
