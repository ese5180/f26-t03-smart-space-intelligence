"""S2I LAN envelope v1 and the agreed BLE v1 payload (no external packages)."""
import struct

MAGIC = b"S2IG"
VERSION = 1
HEADER = struct.Struct("!4sBBIIIH")
TARGET_HEADER = struct.Struct("<BBHIB")
TARGET = struct.Struct("<Bhhhhhh")
STATUS = struct.Struct("<BB9I")
HELLO, TARGETS, NODE_STATUS, GATEWAY_STATUS = 0, 1, 2, 3
BLE_DIAGNOSTICS, LIGHT_ACK = 4, 5
BLE_DIAG = struct.Struct("!4BHH8I")
TEST_INPUT = 129
SOURCES = {0: "live_radar", 1: "replay", 2: "synthetic"}
MAX_TARGETS = 12
MOTION_ID = 254          # a reserved entry from newer radar nodes, not a track


class StreamDecoder:
    """Frame the same LAN envelopes across split or combined TCP reads."""
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        messages = []
        while len(self.buffer) >= HEADER.size:
            magic, version, _, _, _, _, size = HEADER.unpack_from(self.buffer)
            if magic != MAGIC or version != VERSION or size > 512:
                raise ValueError("Invalid TCP envelope header")
            length = HEADER.size + size
            if len(self.buffer) < length:
                break
            messages.append(decode(bytes(self.buffer[:length])))
            del self.buffer[:length]
        return messages


def envelope(kind, payload=b"", boot_id=0, seq=0, uptime_ms=0):
    if len(payload) > 512:
        raise ValueError("Payload exceeds the LAN v1 bound")
    return HEADER.pack(MAGIC, VERSION, kind, boot_id, seq, uptime_ms, len(payload)) + payload


def decode_targets(data):
    if len(data) < TARGET_HEADER.size:
        raise ValueError("Short targets header")
    version, source, seq, frame, count = TARGET_HEADER.unpack_from(data)
    if version != 1 or source not in SOURCES or count > MAX_TARGETS:
        raise ValueError("Invalid targets version, source, or count")
    if len(data) != TARGET_HEADER.size + count * TARGET.size:
        raise ValueError("Targets length does not match count")
    targets = []
    ids = set()
    names = ("id", "x_mm", "y_mm", "z_mm", "vx_mm_s", "vy_mm_s", "vz_mm_s")
    for i in range(count):
        target = dict(zip(names, TARGET.unpack_from(data, TARGET_HEADER.size + i * TARGET.size)))
        if target["id"] in ids:
            raise ValueError("Duplicate track ID in one frame")
        ids.add(target["id"])
        if target["id"] != MOTION_ID:
            targets.append(target)
    return {"source": SOURCES[source], "source_code": source, "seq": seq, "frame": frame, "targets": targets}


def encode_targets(frame, *, seq, source=1):
    targets = frame["targets"]
    if source not in SOURCES or not 0 <= len(targets) <= MAX_TARGETS:
        raise ValueError("Invalid source or target count")
    data = bytearray(TARGET_HEADER.pack(1, source, seq, frame["frame"], len(targets)))
    names = ("id", "x_mm", "y_mm", "z_mm", "vx_mm_s", "vy_mm_s", "vz_mm_s")
    for target in targets:
        data += TARGET.pack(*(target.get(k, 0) for k in names))
    decode_targets(data)
    return bytes(data)


def decode(data):
    if len(data) < HEADER.size:
        raise ValueError("Short LAN header")
    magic, version, kind, boot, seq, uptime, size = HEADER.unpack_from(data)
    payload = data[HEADER.size:]
    if magic != MAGIC or version != VERSION or size != len(payload) or size > 512:
        raise ValueError("Invalid LAN envelope")
    result = {"kind": kind, "gateway_boot_id": boot, "gateway_seq": seq, "gateway_uptime_ms": uptime}
    if kind in (TARGETS, TEST_INPUT):
        result.update(decode_targets(payload))
    elif kind == NODE_STATUS:
        if len(payload) != STATUS.size:
            raise ValueError("Invalid 38-byte node status")
        values = STATUS.unpack(payload)
        if values[0] != 1 or values[1] not in SOURCES:
            raise ValueError("Invalid node status version/source")
        names = ("node_boot_id", "node_uptime_ms", "rx_frames", "parse_errors", "uart_errors", "ble_drops", "baud", "range_errors", "resync_bytes")
        result.update(source=SOURCES[values[1]], **dict(zip(names, values[2:])))
    elif kind == GATEWAY_STATUS:
        if len(payload) != 20:
            raise ValueError("Invalid gateway status")
        names = ("frames_rx", "frames_rejected", "queue_drops", "wifi_sends", "wifi_errors")
        result.update(zip(names, struct.unpack("!5I", payload)))
    elif kind == BLE_DIAGNOSTICS:
        if len(payload) != BLE_DIAG.size:
            raise ValueError("Invalid BLE diagnostics size")
        version, role, link, source, mtu, reserved, *values = BLE_DIAG.unpack(payload)
        if version != 1 or role > 1 or link > 2 or source not in (*SOURCES, 255) or reserved:
            raise ValueError("Invalid BLE diagnostics fields")
        names = ("node_boot_id", "link_epoch", "packets_rx", "node_seq_gaps", "node_duplicates",
                 "node_out_of_order", "malformed", "queue_drops")
        result.update(role=("radar", "light")[role], link=("disconnected", "connecting", "subscribed")[link],
                      source=SOURCES.get(source, "unknown"), mtu=mtu, **dict(zip(names, values)))
    elif kind == LIGHT_ACK:
        if len(payload) != 3 or payload[2] > 3:
            raise ValueError("Invalid light ACK")
        seq, code = struct.unpack("<HB", payload)
        result.update(command_seq=seq, result=code)
    elif kind == HELLO:
        if payload:
            raise ValueError("HELLO must have no payload")
    else:
        raise ValueError("Unknown LAN message kind")
    return result
