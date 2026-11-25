"""S2I LAN envelope v1: gateway packets, the BLE v1 payloads and the Hub requests."""
import re
import struct

MAGIC = b"S2IG"
VERSION = 1
MAX_PAYLOAD = 512
HEADER = struct.Struct("!4sBBIIIH")
TARGET_HEADER = struct.Struct("<BBHIB")
TARGET = struct.Struct("<Bhhhhhh")
STATUS = struct.Struct("<BB9I")   # then, from 11/2, profile u8 and points_peak u16, and up to 64 bytes in all
STATUS_TIMING = struct.Struct("<II")   # from 11/3, after those: the radar's own processing and sending time, in us
STATUS_MAX = 64
# range bins of about 20 cm out to 10 m, or 10 cm out to 5 m; the last with heights in 32 steps instead of 16, and from
# 11/4 bins of about 6.5 cm out to 4 m with those heights
PROFILES = {0: "standard", 1: "fine", 2: "fine-tall", 3: "near-tall"}
HEIGHT_GRID = {"fine-tall": 16, "near-tall": 16}   # heights land on lines range / this apart: half the elevation FFT; 8 for the others
FRAME_MS = 100                    # the frame period every radar ran at before 11/3, and every count of frames was tuned at


def frames_at(count, rate):
    """A count of frames, or of points summed over frames, that was tuned at 10 frames a second, at rate times as many:
    the same evidence over the same time."""
    return max(1, round(count * rate))
BLE_DIAG = struct.Struct("!4BHH8I")
HEALTH = struct.Struct("!5I")
GATEWAY_INFO_PAYLOAD = struct.Struct("!5B3x8s")

HELLO, TARGETS, NODE_STATUS, GATEWAY_STATUS = 0, 1, 2, 3
BLE_DIAGNOSTICS, LIGHT_ACK, GATEWAY_INFO, POINTS = 4, 5, 6, 7
TEST_INPUT, INFO_REQUEST, LIGHT_COMMAND = 129, 130, 131
LIGHT_COMMAND_PAYLOAD = struct.Struct("<HBBBBB")   # seq, segment mask, brightness %, red, green, blue: as s2i_ble.h
# From 11/16 the same command can carry an effect, which the light node animates by itself: seq, effect, segment mask,
# brightness %, a colour, a second colour, speed and a value of the effect's own (s2i_ble.h)
LIGHT_EFFECT_PAYLOAD = struct.Struct("<HBBB3B3BBB")
LIGHT_EFFECTS = ("static", "breathe", "blink", "spectrum", "wave", "chase", "twinkle", "spot")
LIGHT_SEGMENTS, LIGHT_MAX_BRIGHTNESS = 4, 100
LIGHT_RESULTS = ("ok", "bad length", "bad value", "busy")
LIGHT_OK, LIGHT_BAD_LENGTH, LIGHT_BAD_VALUE, LIGHT_BUSY = 0, 1, 2, 3
# From gateway 0.3.14 the Hub tells the gateway each time it asks after someone and each time it tells staff, for Memfault:
# format, event, cause and flags. Only the kind of concern goes, never where, who or for how long.
CARE_EVENT = 132
CARE_EVENT_PAYLOAD = struct.Struct("<BBBB")
CARE_EVENTS = (None, "check", "alert")
CARE_CAUSES = (None, "floor", "rest", "still")   # on the floor, a bed, sofa or chair rule, not moving
CARE_SUDDEN = 0x01
# From gateway 0.3.16 each board is known by itself (boards.py): IDENTITY says which gateway this is (its Memfault device
# serial, as `s2i diagnostics` prints over USB) and the Bluetooth address of the radar and light node it has, each as
# connected, address type, address with its last byte first. BIND tells it which node of a role it may take.
IDENTITY = 8
IDENTITY_SERIAL = 20
IDENTITY_PAYLOAD_TWO = struct.Struct(f"<B{IDENTITY_SERIAL}s8s8s")       # 0.3.16: the radar and light node
IDENTITY_PAYLOAD = struct.Struct(f"<B{IDENTITY_SERIAL}s8s8s8s")        # from 0.3.17, the speaker's audio node too
# From 0.3.21, and the gateway's own Bluetooth address (type, address last byte first), so an update over Bluetooth
# goes to this gateway and no other (review of 11/23, B-013)
IDENTITY_PAYLOAD_OWN = struct.Struct(f"<B{IDENTITY_SERIAL}s8s8s8s7s")
BIND = 133
# From gateway 0.3.17 the speaker node is the gateway's third node (11/21: its sound goes through the gateway, and the
# computer is not connected to it). Its frames pass through as they are (voice/gateway_link.py; s2i_ble.h).
AUDIO, AUDIO_COMMAND = 9, 134
RADAR_STATES = {0: "idle", 1: "configuring", 2: "streaming", 3: "error"}   # the radar node's byte 51 (radar_ctrl.h)
# From gateway 0.3.21 the Hub's switch stops the radar itself, not only its reading (B-040): RADAR_POWER is format 1
# and on 1/0; RADAR_STATE comes back on each switch and with every IDENTITY, format 1, what was asked, measuring now.
RADAR_STATE, RADAR_POWER = 10, 135
# From 0.3.21, after each GATEWAY_INFO: format 1 and the whole SHA-256 of the key the running software is signed with,
# from its own TLVs. Its bootloader started it, so holds that key (review 9, B-029).
BOOT_KEY = 11
# From 0.3.21 a trial image keeps itself only once the Hub has read its version and says to keep it (B-057)
KEEP_IMAGE = 136
# From gateway 0.3.22 Memfault installs a newer release by itself only once the Hub allows it (the user, 11/25; B-058):
# CLOUD_UPDATES is format 1 and allow 1/0; CLOUD_STATE comes back on each switch and with every IDENTITY, format 1,
# allowed now and whether that is kept in its flash yet. Off until a Hub turns it on, restarts included.
CLOUD_STATE, CLOUD_UPDATES = 12, 137
AUDIO_FRAME_MAX = 166
BIND_HEADER = struct.Struct("<BBBB")    # format 1, role, mode, count; then count addresses of 7 bytes
BIND_ANY, BIND_ONLY, BIND_EXCEPT, BIND_MAX = 0, 1, 2, 4
ADDRESS = re.compile(r"[0-9A-F]{2}(:[0-9A-F]{2}){5}")

SOURCES = {0: "live_radar", 1: "replay", 2: "synthetic"}
ROLES = ("radar", "light", "speaker")   # the speaker's audio node from gateway 0.3.17
LINKS = ("disconnected", "connecting", "subscribed")
MAX_TARGETS = 12
MOTION_ID = 254          # a reserved entry in the target list: the node's summary of the points near one track
MOTION_IDS = range(MOTION_ID - MAX_TARGETS + 1, MOTION_ID + 1)   # one for each track, the nearest at 254 and the next below
INFO_FORMAT = 1
INFO_CONFIRMED = 0x01

TARGET_FIELDS = ("id", "x_mm", "y_mm", "z_mm", "vx_mm_s", "vy_mm_s", "vz_mm_s")
MOTION = struct.Struct("<BBBBhhhBB")
STATUS_FIELDS = ("node_boot_id", "node_uptime_ms", "rx_frames", "parse_errors", "uart_errors",
                 "ble_drops", "baud", "range_errors", "resync_bytes")
HEALTH_FIELDS = ("frames_rx", "frames_rejected", "queue_drops", "wifi_sends", "wifi_errors")
# A frame's point cloud, from gateway 0.3.2 and nodes from 11/2, in up to 4 parts of up to 29 points. Each point is a
# list in POINT_FIELDS order, which keeps a recording a third the size of one with names.
POINTS_HEADER = struct.Struct("<BIBBB")
POINT = struct.Struct("<hhhbB")
POINT_FIELDS = ("x_mm", "y_mm", "z_mm", "speed_mm_s", "snr_qdb")   # speed along the beam, away positive; SNR in quarter dB
POINT_SPEED_MM_S = 50
POINT_PARTS, PART_POINTS = 4, 29
DIAG_FIELDS = ("node_boot_id", "link_epoch", "packets_rx", "node_seq_gaps", "node_duplicates",
               "node_out_of_order", "malformed", "queue_drops")


class StreamDecoder:
    """Frame LAN envelopes across split or combined TCP reads.

    A bad header loses the framing, so it raises and the caller reconnects. A bad payload
    keeps the framing, so it comes back marked "invalid" and the session continues."""

    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        messages = []
        while len(self.buffer) >= HEADER.size:
            magic, version, _, _, _, _, size = HEADER.unpack_from(self.buffer)
            if magic != MAGIC or version != VERSION or size > MAX_PAYLOAD:
                raise ValueError("Invalid TCP envelope header")
            length = HEADER.size + size
            if len(self.buffer) < length:
                break
            raw = bytes(self.buffer[:length])
            del self.buffer[:length]
            try:
                messages.append(decode(raw))
            except ValueError as exc:
                messages.append({**_header(raw), "invalid": str(exc)})
        return messages


def envelope(kind, payload=b"", boot_id=0, seq=0, uptime_ms=0):
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("Payload exceeds the LAN v1 bound")
    return HEADER.pack(MAGIC, VERSION, kind, boot_id, seq, uptime_ms, len(payload)) + payload


def encode_light_command(seq, mask, brightness, red, green, blue):
    """A command for the light node, which the gateway passes on unchanged. Mask 0 or brightness 0 turns it off."""
    if not 0 <= mask < 1 << LIGHT_SEGMENTS or not 0 <= brightness <= LIGHT_MAX_BRIGHTNESS or \
            not all(0 <= value <= 255 for value in (red, green, blue)):
        raise ValueError("Invalid light command")
    return LIGHT_COMMAND_PAYLOAD.pack(seq & 0xFFFF, mask, brightness, red, green, blue)


def encode_light_effect(seq, effect, mask, brightness, colour, colour2=(0, 0, 0), speed=0, param=0):
    """An effect for the light node, by name from LIGHT_EFFECTS. speed runs 0 to 255 from slow to fast; for spot it is the
    half width and param the centre, both in 255ths of the strip from its DIN end. For wave and chase, param 1 runs
    them towards the DIN end."""
    if effect not in LIGHT_EFFECTS or not 0 <= mask < 1 << LIGHT_SEGMENTS or not 0 <= brightness <= LIGHT_MAX_BRIGHTNESS or \
            not all(0 <= value <= 255 for value in (*colour, *colour2, speed, param)) or len(colour) != 3 or len(colour2) != 3:
        raise ValueError("Invalid light effect")
    return LIGHT_EFFECT_PAYLOAD.pack(seq & 0xFFFF, LIGHT_EFFECTS.index(effect), mask, brightness, *colour, *colour2, speed, param)


def encode_keep_image(version, build_id):
    """Keep this build: the Hub has read it running, on a session that works both ways. The build id is the eight bytes
    the gateway reports (GATEWAY_INFO): the version alone kept another build of it too (review 8, B-057)."""
    major, minor, patch = (int(part) for part in version.split(".")[:3])
    build = bytes.fromhex(build_id)
    if len(build) != 8:
        raise ValueError("A build id is 8 bytes")
    return bytes([1, major, minor, patch]) + build


def encode_radar_power(on):
    """The Hub's switch for the radar (gateway 0.3.21 on): off, the gateway lets go of the radar's targets and the radar
    node stops its radar (B-040)."""
    return bytes([1, 1 if on else 0])


def encode_cloud_updates(allow):
    """The Hub's switch for Memfault installing a newer release by itself (gateway 0.3.22 on)."""
    return bytes([1, 1 if allow else 0])


def encode_care_event(event, cause, sudden=False):
    """event "check" or "alert", cause one of CARE_CAUSES, and whether the person went down suddenly."""
    if event not in CARE_EVENTS[1:] or cause not in CARE_CAUSES[1:]:
        raise ValueError("Invalid care event")
    return CARE_EVENT_PAYLOAD.pack(1, CARE_EVENTS.index(event), CARE_CAUSES.index(cause), CARE_SUDDEN if sudden else 0)


def decode_targets(data):
    if len(data) < TARGET_HEADER.size:
        raise ValueError("Short targets header")
    version, source, seq, frame, count = TARGET_HEADER.unpack_from(data)
    if version != 1 or source not in SOURCES or count > MAX_TARGETS:
        raise ValueError("Invalid targets version, source, or count")
    if len(data) != TARGET_HEADER.size + count * TARGET.size:
        raise ValueError("Targets length does not match count")
    targets = [dict(zip(TARGET_FIELDS, TARGET.unpack_from(data, TARGET_HEADER.size + i * TARGET.size)))
               for i in range(count)]
    if len({t["id"] for t in targets}) != count:
        raise ValueError("Duplicate track ID in one frame")
    result = {"source": SOURCES[source], "seq": seq, "frame": frame, "targets": [t for t in targets if t["id"] not in MOTION_IDS]}
    summaries = sorted((t for t in targets if t["id"] in MOTION_IDS), key=lambda t: -t["id"])
    if summaries:
        result["motions"] = [decode_motion(t) for t in summaries]
        if summaries[0]["id"] == MOTION_ID:
            result["motion"] = result["motions"][0]
    return result


def motions_of(packet):
    """Every track the radar node summed up this frame. Nodes before 11/2 speak of the nearest track only."""
    return packet.get("motions") or ([packet["motion"]] if packet.get("motion") else [])


def by_track(motion):
    """A frame's summaries by track id, from the one summary of an older node, all of a newer one's, or none."""
    return {m["track"]: m for m in (motion if isinstance(motion, list) else [motion] if motion else [])}


def decode_motion(entry):
    """The six i16 fields of a target entry, read as a summary of one track's points."""
    packed = struct.pack("<6h", *(entry[k] for k in TARGET_FIELDS[1:]))
    track, near, toward, away, mean_mm_s, height_mm, top_mm, raised, raised_moving = MOTION.unpack(packed)
    return {"track": track, "near": near, "toward": toward, "away": away, "mean_m_s": mean_mm_s / 1000,
            "height_m": height_mm / 1000, "top_m": top_mm / 1000, "raised": raised, "raised_moving": raised_moving}


def motion_entry(motion, index=0):
    fields = MOTION.pack(motion["track"], motion["near"], motion["toward"], motion["away"],
                         round(motion["mean_m_s"] * 1000), round(motion["height_m"] * 1000),
                         round(motion["top_m"] * 1000), motion.get("raised", 0), motion.get("raised_moving", 0))
    return dict(zip(TARGET_FIELDS, (MOTION_ID - index, *struct.unpack("<6h", fields))))


def encode_targets(frame, *, seq, source=2):
    targets = frame["targets"] + [motion_entry(motion, i) for i, motion in enumerate(motions_of(frame))]
    if source not in SOURCES or len(targets) > MAX_TARGETS:
        raise ValueError("Invalid source or target count")
    data = bytearray(TARGET_HEADER.pack(1, source, seq, frame["frame"], len(targets)))
    for target in targets:
        data += TARGET.pack(*(target.get(k, 0) for k in TARGET_FIELDS))
    decode_targets(data)
    return bytes(data)


def decode_points(data):
    if len(data) < POINTS_HEADER.size:
        raise ValueError("Short point cloud header")
    version, frame, part, parts, count = POINTS_HEADER.unpack_from(data)
    if version != 1 or not part < parts <= POINT_PARTS or count > PART_POINTS:
        raise ValueError("Invalid point cloud version, part or count")
    if len(data) != POINTS_HEADER.size + count * POINT.size:
        raise ValueError("Point cloud length does not match count")
    points = [[x, y, z, speed * POINT_SPEED_MM_S, snr] for x, y, z, speed, snr in POINT.iter_unpack(data[POINTS_HEADER.size:])]
    return {"frame": frame, "part": part, "parts": parts, "points": points}


def encode_points(frame, part, parts, points):
    """A part as the gateway sends it, for tests and the simulator; speed goes down to the 50 mm/s step."""
    return POINTS_HEADER.pack(1, frame, part, parts, len(points)) + b"".join(
        POINT.pack(x, y, z, round(speed / POINT_SPEED_MM_S), snr) for x, y, z, speed, snr in points)


def address_text(raw):
    """Six address bytes, last byte first as Zephyr keeps them, as the gateway's shell prints them: "D4:3A:..."."""
    return ":".join(f"{byte:02X}" for byte in reversed(raw))


def address_bytes(text, kind):
    return bytes([kind]) + bytes(reversed(bytes.fromhex(text.replace(":", ""))))


def encode_identity(serial, radar=None, light=None, speaker=None, own=None):
    """For tests and practice: each node is (address, type) or None; own, the gateway's own (address, type), as 0.3.21
    sends it."""
    def node(found):
        return b"\x01" + address_bytes(*found) if found else bytes(8)

    if own:
        return IDENTITY_PAYLOAD_OWN.pack(1, serial.encode("ascii"), node(radar), node(light), node(speaker), address_bytes(*own))
    return IDENTITY_PAYLOAD.pack(1, serial.encode("ascii"), node(radar), node(light), node(speaker))


def encode_bind(role, mode, addresses=()):
    """role 0 radar, 1 light; mode BIND_ANY, BIND_ONLY (the first address) or BIND_EXCEPT; addresses (text, type)."""
    if not 0 <= role < len(ROLES) or mode not in (BIND_ANY, BIND_ONLY, BIND_EXCEPT) or len(addresses) > BIND_MAX:
        raise ValueError("Invalid binding")
    return BIND_HEADER.pack(1, role, mode, len(addresses)) + b"".join(address_bytes(*found) for found in addresses)


def encode_gateway_info(version, *, confirmed, build_id=bytes(8)):
    major, minor, patch = version
    flags = INFO_CONFIRMED if confirmed else 0
    return GATEWAY_INFO_PAYLOAD.pack(INFO_FORMAT, major, minor, patch, flags, build_id)


def encode_boot_key(key_hash):
    if len(key_hash) != 32:
        raise ValueError("A key hash is 32 bytes")
    return bytes([1]) + key_hash


def _numbers(packet, fields, types=(int,)):
    return all(type(packet.get(field)) in types and abs(packet[field]) < 2 ** 53 for field in fields)


def _good_motion(motion):
    return (isinstance(motion, dict) and _numbers(motion, ("track", "near", "toward", "away"))
            and _numbers(motion, ("mean_m_s", "top_m"), (int, float)))


def _good_targets(packet):
    targets, motion, motions = packet.get("targets"), packet.get("motion"), packet.get("motions")
    return (isinstance(packet.get("source"), str) and isinstance(targets, list)
            and all(isinstance(t, dict) and _numbers(t, ("id",)) and _numbers(t, [k for k in TARGET_FIELDS[1:] if k in t], (int, float)) for t in targets)
            and (motion is None or _good_motion(motion))
            and (motions is None or (isinstance(motions, list) and all(_good_motion(m) for m in motions))))


def well_formed(packet):
    """Could decode have made this? A recording is only JSON, so it can hold anything at all."""
    if not isinstance(packet, dict):
        return False
    if "invalid" in packet:
        return True
    if not _numbers(packet, ("kind", "gateway_boot_id", "gateway_seq", "gateway_uptime_ms")):
        return False
    kind = packet["kind"]
    if kind == TARGETS:
        return _numbers(packet, ("seq", "frame")) and _good_targets(packet)
    if kind == GATEWAY_INFO:
        return isinstance(packet.get("version"), str) and isinstance(packet.get("build_id"), str) and isinstance(packet.get("confirmed"), bool)
    if kind == NODE_STATUS and not isinstance(packet.get("source"), str):
        return False
    if kind == POINTS:
        points = packet.get("points")
        return (_numbers(packet, ("frame", "part", "parts")) and isinstance(points, list) and
                all(isinstance(point, list) and len(point) == len(POINT_FIELDS) and _numbers(dict(zip(POINT_FIELDS, point)), POINT_FIELDS)
                    for point in points))
    if kind == BLE_DIAGNOSTICS and not (packet.get("role") in ROLES and packet.get("link") in LINKS):
        return False
    if kind == IDENTITY:
        nodes = packet.get("nodes")
        return (isinstance(packet.get("serial"), str) and isinstance(nodes, dict) and set(nodes) == set(ROLES) and
                all(node is None or (isinstance(node, dict) and isinstance(node.get("address"), str) and
                                     ADDRESS.fullmatch(node["address"]) and node.get("type") in (0, 1)) for node in nodes.values()))
    return _numbers(packet, {NODE_STATUS: STATUS_FIELDS, GATEWAY_STATUS: HEALTH_FIELDS, BLE_DIAGNOSTICS: ("mtu", *DIAG_FIELDS),
                             LIGHT_ACK: ("command_seq", "result")}.get(kind, ()))


def _header(data):
    _, _, kind, boot, seq, uptime, _ = HEADER.unpack_from(data)
    return {"kind": kind, "gateway_boot_id": boot, "gateway_seq": seq, "gateway_uptime_ms": uptime}


def decode(data):
    if len(data) < HEADER.size:
        raise ValueError("Short LAN header")
    magic, version, _, _, _, _, size = HEADER.unpack_from(data)
    payload = data[HEADER.size:]
    if magic != MAGIC or version != VERSION or size != len(payload) or size > MAX_PAYLOAD:
        raise ValueError("Invalid LAN envelope")
    result = _header(data)
    kind = result["kind"]
    if kind in (TARGETS, TEST_INPUT):
        result.update(decode_targets(payload))
    elif kind == NODE_STATUS:
        if not STATUS.size <= len(payload) <= STATUS_MAX:
            raise ValueError("Invalid node status size")
        values = STATUS.unpack_from(payload)
        if values[0] != 1 or values[1] not in SOURCES:
            raise ValueError("Invalid node status version/source")
        result.update(source=SOURCES[values[1]], **dict(zip(STATUS_FIELDS, values[2:])))
        # Nodes from 11/2 add these. A longer status keeps what is known: a later field must not cut the Hub off
        result.update(profile=PROFILES.get(payload[38], "unknown") if len(payload) > 38 else "standard",
                      points_peak=int.from_bytes(payload[39:41], "little") if len(payload) > 40 else None)
        timing = STATUS_TIMING.unpack_from(payload, 41) if len(payload) >= 41 + STATUS_TIMING.size else (None, None)
        result.update(processing_us=timing[0], sending_us=timing[1])   # 0 from a radar that sends no stats
        result.update(frame_ms=int.from_bytes(payload[49:51], "little") if len(payload) >= 51 else FRAME_MS)
        # From the radar node of 11/23: what its own control thread knows of the radar, "idle" only once the radar's
        # stream has gone quiet (radar_ctrl.c); None from an older node, which cannot say (B-040)
        result.update(radar_state=RADAR_STATES.get(payload[51], "unknown") if len(payload) > 51 else None)
    elif kind == POINTS:
        result.update(decode_points(payload))
    elif kind == LIGHT_COMMAND:
        if len(payload) == LIGHT_EFFECT_PAYLOAD.size:
            fields = LIGHT_EFFECT_PAYLOAD.unpack(payload)
            if fields[1] >= len(LIGHT_EFFECTS):
                raise ValueError("Unknown light effect")
            result.update(zip(("command_seq", "effect", "mask", "brightness", "red", "green", "blue", "red2", "green2", "blue2",
                               "speed", "param"), (fields[0], LIGHT_EFFECTS[fields[1]], *fields[2:])))
        elif len(payload) == LIGHT_COMMAND_PAYLOAD.size:
            result.update(zip(("command_seq", "mask", "brightness", "red", "green", "blue"), LIGHT_COMMAND_PAYLOAD.unpack(payload)),
                          effect="static")
        else:
            raise ValueError("Invalid light command size")
    elif kind == CARE_EVENT:
        if len(payload) != CARE_EVENT_PAYLOAD.size:
            raise ValueError("Invalid care event size")
        fmt, event, cause, flags = CARE_EVENT_PAYLOAD.unpack(payload)
        if fmt != 1 or not 0 < event < len(CARE_EVENTS) or not 0 < cause < len(CARE_CAUSES) or flags & ~CARE_SUDDEN:
            raise ValueError("Invalid care event fields")
        result.update(event=CARE_EVENTS[event], cause=CARE_CAUSES[cause], sudden=bool(flags & CARE_SUDDEN))
    elif kind == GATEWAY_STATUS:
        if len(payload) != HEALTH.size:
            raise ValueError("Invalid gateway status")
        result.update(zip(HEALTH_FIELDS, HEALTH.unpack(payload)))
    elif kind == BLE_DIAGNOSTICS:
        if len(payload) != BLE_DIAG.size:
            raise ValueError("Invalid BLE diagnostics size")
        fmt, role, link, source, mtu, reserved, *values = BLE_DIAG.unpack(payload)
        if fmt != 1 or role >= len(ROLES) or link > 2 or source not in (*SOURCES, 255) or reserved:
            raise ValueError("Invalid BLE diagnostics fields")
        result.update(role=ROLES[role], link=LINKS[link], source=SOURCES.get(source, "unknown"),
                      mtu=mtu, **dict(zip(DIAG_FIELDS, values)))
    elif kind == LIGHT_ACK:
        if len(payload) != 3 or payload[2] > 3:
            raise ValueError("Invalid light ACK")
        command_seq, code = struct.unpack("<HB", payload)
        result.update(command_seq=command_seq, result=code)
    elif kind == GATEWAY_INFO:
        if len(payload) != GATEWAY_INFO_PAYLOAD.size:
            raise ValueError("Invalid gateway info size")
        fmt, major, minor, patch, flags, build_id = GATEWAY_INFO_PAYLOAD.unpack(payload)
        if fmt != INFO_FORMAT:
            raise ValueError("Invalid gateway info format")
        result.update(version=f"{major}.{minor}.{patch}", confirmed=bool(flags & INFO_CONFIRMED),
                      build_id=build_id.hex())
    elif kind == BIND:
        if len(payload) < BIND_HEADER.size:
            raise ValueError("Short binding")
        fmt, role, mode, count = BIND_HEADER.unpack_from(payload)
        if fmt != 1 or role >= len(ROLES) or mode > BIND_EXCEPT or count > BIND_MAX or len(payload) != BIND_HEADER.size + 7 * count:
            raise ValueError("Invalid binding")
        found = [payload[BIND_HEADER.size + 7 * i:BIND_HEADER.size + 7 * (i + 1)] for i in range(count)]
        result.update(role=ROLES[role], mode=mode, addresses=[(address_text(raw[1:]), raw[0]) for raw in found])
    elif kind in (AUDIO, AUDIO_COMMAND):
        if not 0 < len(payload) <= (AUDIO_FRAME_MAX if kind == AUDIO_COMMAND else MAX_PAYLOAD):
            raise ValueError("Invalid audio frame size")
        result["data"] = bytes(payload)
    elif kind == IDENTITY:
        layouts = {layout.size: layout for layout in (IDENTITY_PAYLOAD_TWO, IDENTITY_PAYLOAD, IDENTITY_PAYLOAD_OWN)}
        if len(payload) not in layouts:
            raise ValueError("Invalid identity size")
        fmt, serial, *found = layouts[len(payload)].unpack(payload)
        own = found.pop() if len(payload) == IDENTITY_PAYLOAD_OWN.size else None
        if own is not None and own[0] not in (0, 1):
            raise ValueError("Invalid identity fields")
        # zeros: Bluetooth not started yet, so not known yet
        result["ble"] = address_text(own[1:]) if own is not None and any(own[1:]) else None
        found += [bytes(8)] * (len(ROLES) - len(found))
        serial = serial.rstrip(b"\0")
        if fmt != 1 or not all(raw[0] in (0, 1) and raw[1] in (0, 1) for raw in found) or not all(32 < c < 127 for c in serial):
            raise ValueError("Invalid identity fields")
        result.update(serial=serial.decode("ascii"),
                      nodes={role: {"address": address_text(raw[2:]), "type": raw[1]} if raw[0] else None
                             for role, raw in zip(ROLES, found)})
    elif kind == HELLO:
        if payload:
            raise ValueError("HELLO must have no payload")
    elif kind == BOOT_KEY:
        if len(payload) != 33 or payload[0] != 1:
            raise ValueError("Invalid boot key")
        result.update(boot_key=payload[1:].hex())
    elif kind == RADAR_STATE:
        if len(payload) != 3 or payload[0] != 1 or payload[1] > 1 or payload[2] > 1:
            raise ValueError("Invalid radar state")
        result.update(wanted=bool(payload[1]), measuring=bool(payload[2]))
    elif kind == CLOUD_STATE:
        if len(payload) != 3 or payload[0] != 1 or payload[1] > 1 or payload[2] > 1:
            raise ValueError("Invalid cloud update state")
        result.update(allowed=bool(payload[1]), kept=bool(payload[2]))
    else:
        result["unknown"] = True  # A newer gateway must not break this session.
    return result
