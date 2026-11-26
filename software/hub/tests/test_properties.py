"""What the product promises, tried on inputs nobody would write by hand. Needs hypothesis, and skips without it.

S2I_EXAMPLES sets how many cases each property tries. The default keeps the normal suite quick and repeatable. A larger
number is a deep run, which also picks new cases each time. The plain cases these properties found are in test_found.py."""
import asyncio
from datetime import datetime
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ.setdefault("HYPOTHESIS_STORAGE_DIRECTORY", str(Path(tempfile.gettempdir(), "s2i-hypothesis")))
try:
    from hypothesis import HealthCheck, assume, given, settings, strategies as st
    from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, precondition, rule
except ImportError:
    raise unittest.SkipTest("hypothesis is not installed")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.care import ACK_HOLD_MS, ALERT, CHECK, OK, RETURN_MS as KEPT_MS, RISE_MS, STILL_M, CareWatch, Watch
from s2i_hub.gestures import BURSTS, COOLDOWN_MS, SETTLE_MS, WALK_M_S, WaveDetector
from s2i_hub.hub import Config, Hub
from s2i_hub.insights import Insights, blank_day
from s2i_hub.people import FORGET_MS as TRACK_FORGET_MS, RETURN_MM, RETURN_MS, People
from s2i_hub.postures import FLOOR, FORGET_MS, SIT, STAND, UPRIGHT, Postures
from s2i_hub.rooms import Rooms, floor_area, in_room, shortest_wall, tangled
from s2i_hub.routines import Routines
from s2i_hub.services import RoomServices, in_hours, minutes
from s2i_hub.settings import DEFAULTS, Settings, merged
from s2i_hub.sources.replay import ReplaySource
from s2i_hub.state import FRAME_EXPIRY_MS, VACANT_MS, GatewayState, placed
from s2i_hub.store import Timeline
from s2i_hub.zones import EMPTY, EMPTY_MS, OCCUPIED, UNKNOWN, ZoneEngine, contains

EXAMPLES = int(os.environ.get("S2I_EXAMPLES", 40))
RUNS = max(EXAMPLES // 2, 10)    # a state machine run is many cases in one
settings.register_profile("hub", max_examples=EXAMPLES, stateful_step_count=40, deadline=None, database=None, print_blob=False,
                          derandomize=EXAMPLES <= 100, suppress_health_check=list(HealthCheck))
settings.load_profile("hub")
RUN_SETTINGS = settings(settings.get_profile("hub"), max_examples=RUNS)

START_MS = int(datetime(2026, 11, 2, 12, 0).timestamp() * 1000)
RADAR_M = 1.46


def kinds(notes):
    return [kind for kind, _ in notes]


def area(name, x0, y0, x1, y1, kind="other"):
    return {"id": name, "name": name.title(), "kind": kind, "x0": x0, "y0": y0, "x1": x1, "y1": y1}


ROOM = [area("bed", -1, 2, 1, 4, "bed"), area("bath", 1.75, 3, 3.1, 3.75, "bathroom"), area("door", 2.8, .7, 3.9, 2.2, "door"), area("walk", -2, .5, 1.5, 1.9, "path")]
LAYOUTS = (ROOM, ROOM[:1], [], [area("bed", -1, 2, .5, 4, "bed")], [area("point", 0, 3, 0, 3), area("inside-out", 1, 4, -1, 2)])
SPOTS = ((0, 3), (.9, 3), (1.1, 3), (2, 3), (2.5, 3.4), (3.3, 1.5), (0, 1), (0, 1.4), (-3, 5))


def at(track, spot, vx=0, vy=0, z=0):
    return {"id": track, "x_mm": int(spot[0] * 1000), "y_mm": int(spot[1] * 1000), "z_mm": z, "vx_mm_s": vx, "vy_mm_s": vy, "vz_mm_s": 0}


# Anything off the wire. A kind's own size half the time, or decoding never gets past the first check.

U32 = st.integers(0, 0xFFFFFFFF)
I16 = st.integers(-32768, 32767)
METRES = I16.map(lambda value: value / 1000)
KINDS = (p.HELLO, p.TARGETS, p.NODE_STATUS, p.GATEWAY_STATUS, p.BLE_DIAGNOSTICS, p.LIGHT_ACK, p.GATEWAY_INFO, p.POINTS, p.TEST_INPUT, p.INFO_REQUEST, 77)


@st.composite
def target_payloads(draw):
    count = draw(st.integers(0, 13))
    head = p.TARGET_HEADER.pack(draw(st.sampled_from((1, 1, 1, 2))), draw(st.integers(0, 3)), draw(st.integers(0, 65535)), draw(U32), count)
    size = count * p.TARGET.size + draw(st.sampled_from((0, 0, 0, 1)))
    return head + draw(st.binary(min_size=size, max_size=size))


@st.composite
def point_payloads(draw):
    count = draw(st.integers(0, 30))
    head = p.POINTS_HEADER.pack(draw(st.sampled_from((1, 1, 1, 2))), draw(U32), draw(st.integers(0, 5)), draw(st.integers(0, 5)), count)
    size = count * p.POINT.size + draw(st.sampled_from((0, 0, 0, 1)))
    return head + draw(st.binary(min_size=size, max_size=size))


def sized(size, *first):
    """Bytes of this size, the leading ones drawn from values the decoder accepts, so it gets to the rest."""
    rest = size - len(first)
    return st.tuples(*(st.sampled_from(byte) for byte in first), st.binary(min_size=rest, max_size=rest)).map(lambda parts: bytes(parts[:-1]) + parts[-1])


PAYLOADS = st.one_of(st.binary(max_size=40), target_payloads(), point_payloads(), sized(p.STATUS.size, (1, 2), (0, 1, 2, 3)),
                     sized(p.STATUS.size + 3, (1, 2), (0, 1, 2, 3)), sized(p.STATUS_MAX, (1,), (0,)), sized(p.HEALTH.size),
                     sized(p.BLE_DIAG.size, (1, 2), (0, 1, 2), (0, 1, 2, 3), (0, 1, 2, 255)), sized(3), sized(p.GATEWAY_INFO_PAYLOAD.size, (1, 2)))
ENVELOPES = st.builds(lambda kind, payload, boot, seq, uptime: p.envelope(kind, payload, boot, seq, uptime),
                      st.sampled_from(KINDS), PAYLOADS, st.sampled_from((1, 2, 0xFFFFFFFF)), st.integers(0, 40) | U32, U32)
WIRE = st.lists(ENVELOPES, max_size=8).map(b"".join)
TARGETS = st.lists(st.fixed_dictionaries({"id": st.integers(0, p.MOTION_IDS.start - 1), "x_mm": I16, "y_mm": I16, "z_mm": I16, "vx_mm_s": I16, "vy_mm_s": I16, "vz_mm_s": I16}),
                   max_size=11, unique_by=lambda target: target["id"])
MOTIONS = st.fixed_dictionaries({"track": st.integers(0, 255), "near": st.integers(0, 255), "toward": st.integers(0, 255), "away": st.integers(0, 255),
                                 "mean_m_s": METRES, "height_m": METRES, "top_m": METRES, "raised": st.integers(0, 255), "raised_moving": st.integers(0, 255)})


def split(data, cuts):
    points = sorted({cut % (len(data) + 1) for cut in cuts})
    return [data[a:b] for a, b in zip([0, *points], [*points, len(data)])]


class Bytes(unittest.TestCase):
    @given(st.lists(st.binary(max_size=64), max_size=8))
    def test_any_bytes_are_framed_or_refused_and_nothing_else(self, reads):
        decoder = p.StreamDecoder()
        try:
            for read in reads:
                for message in decoder.feed(read):
                    self.assertIn("gateway_seq", message)
        except ValueError:
            return
        self.assertLess(len(decoder.buffer), p.HEADER.size + p.MAX_PAYLOAD)

    @given(WIRE, st.lists(st.integers(0, 4000), max_size=8))
    def test_how_the_reads_fall_changes_nothing(self, wire, cuts):
        whole, pieces = p.StreamDecoder(), p.StreamDecoder()
        got = [message for piece in split(wire, cuts) for message in pieces.feed(piece)]
        self.assertEqual(got, whole.feed(wire))
        self.assertFalse(pieces.buffer)

    @given(st.integers(0, 255), PAYLOADS)
    def test_a_payload_either_decodes_or_is_called_invalid(self, kind, payload):
        try:
            self.assertEqual(p.decode(p.envelope(kind, payload))["kind"], kind)
        except ValueError:
            pass

    @given(WIRE)
    def test_whatever_gets_through_is_counted_once_and_leaves_the_state_whole(self, wire):
        state = GatewayState("gw", "gateway", zones=[area("bed", -3, 0, 3, 6, "bed")], settings=merged(DEFAULTS, {}))
        state.connection(True, START_MS)
        messages = p.StreamDecoder().feed(wire)
        for i, message in enumerate(messages):
            now = START_MS + i * 100
            state.packet(message, now)
            state.tick(now)
        self.assertEqual(state.packets + state.duplicates + state.out_of_order + state.invalid, len(messages))
        json.dumps(state.snapshot(START_MS + len(messages) * 100))

    @given(TARGETS, st.one_of(st.none(), MOTIONS), st.integers(0, 65535), U32)
    def test_targets_survive_the_trip(self, targets, motion, seq, frame):
        got = p.decode(p.envelope(p.TARGETS, p.encode_targets({"frame": frame, "targets": targets, "motion": motion}, seq=seq)))
        self.assertEqual((got["targets"], got["seq"], got["frame"], got.get("motion")), (targets, seq, frame, motion))


class Sequence(unittest.TestCase):
    """Duplicates, packets from the past and gateway reboots, against a plain count."""
    STEPS = st.one_of(st.integers(1, 3), st.sampled_from((0, -1, -5, 0x7FFFFFFF, 0x80000000, 0x80000001)), st.just("reboot"))

    @given(U32, st.lists(STEPS, max_size=40))
    def test_every_packet_is_accepted_or_counted_as_what_it_was(self, first, steps):
        state = GatewayState("gw", "gateway", settings=merged(DEFAULTS, {}))
        state.connection(True, START_MS)
        boot, seq, accepted, duplicates, late, gaps, reboots = 1, first, 1, 0, 0, 0, 0
        state.packet({"kind": p.HELLO, "gateway_boot_id": boot, "gateway_seq": seq, "gateway_uptime_ms": 0}, START_MS)
        for i, step in enumerate(steps, 1):
            if step == "reboot":
                boot, sent, reboots, accepted = boot + 1, 0, reboots + 1, accepted + 1
                good = True
            else:
                sent = (seq + step) & 0xFFFFFFFF
                good = step != 0 and (step & 0xFFFFFFFF) < 0x80000000
                duplicates += step == 0
                late += (step & 0xFFFFFFFF) >= 0x80000000
                accepted += good
                gaps += step - 1 if good else 0
            state.packet({"kind": p.HELLO, "gateway_boot_id": boot, "gateway_seq": sent, "gateway_uptime_ms": i}, START_MS + i)
            seq = sent if good else seq
        self.assertEqual((state.packets, state.duplicates, state.out_of_order, state.gaps, state.restarts), (accepted, duplicates, late, gaps, reboots))
        self.assertEqual((state.boot_id, state.seq), (boot, seq))


# Recordings are JSON on disk, so they can be anything: cut short, edited, or from an older Hub.

JSON = st.recursive(st.none() | st.booleans() | st.integers(-10**20, 10**20) | st.floats() | st.text(max_size=4),
                    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=4), inner, max_size=3), max_leaves=6)
GOOD = {"kind": p.TARGETS, "gateway_boot_id": 1, "gateway_seq": 1, "gateway_uptime_ms": 5, "source": "replay", "seq": 1, "frame": 7,
        "targets": [at(1, (0, 3))], "received_unix_ms": START_MS}


class Listener:
    """Stands in for the Hub, for a recording played through the state on its own."""

    def __init__(self):
        self.state = GatewayState("replay", "replay", zones=ROOM, settings=merged(DEFAULTS, {}))

    def on_connection(self, _, connected, detail="", t_ms=None):
        self.state.connection(connected, t_ms or START_MS, detail)

    def on_packet(self, _, packet, t_ms=None):
        self.state.packet(packet, t_ms)


def spoiled():
    """A good packet with one field missing or replaced by anything at all."""
    def spoil(key, value, gone):
        packet = dict(GOOD)
        del packet[key]
        return packet if gone else {**packet, key: value}
    return st.builds(spoil, st.sampled_from(sorted(GOOD)), JSON, st.booleans())


def spoiled_kinds():
    """Other kinds of packet, with fields they should have, more often than not."""
    fields = st.fixed_dictionaries({}, optional={key: JSON for key in ("command_seq", "result", "version", "confirmed", "build_id", "role", "link", "mtu", "source",
                                                                       "motion", "node_boot_id", "ble_drops", *p.DIAG_FIELDS, *p.HEALTH_FIELDS)})
    return st.builds(lambda kind, rest: {"kind": kind, "gateway_boot_id": 1, "gateway_seq": 1, "gateway_uptime_ms": 5, **rest}, st.sampled_from(KINDS), fields)


LINES = st.one_of(JSON.map(json.dumps), spoiled().map(json.dumps), spoiled_kinds().map(json.dumps), st.text(max_size=8).filter(lambda text: "\n" not in text and "\r" not in text),
                  st.integers(1, 30).map(lambda cut: json.dumps(GOOD)[:cut]))


class Recordings(unittest.TestCase):
    @given(st.lists(LINES, max_size=6))
    def test_a_bad_line_is_passed_over_and_the_rest_still_plays(self, lines):
        last = {**GOOD, "gateway_boot_id": 987654, "gateway_seq": 2, "frame": 99, "received_unix_ms": START_MS + 1000}
        listener = Listener()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "take.jsonl")
            path.write_text("\n".join([*lines, json.dumps(last)]) + "\n", encoding="utf-8")
            asyncio.run(ReplaySource(path, 1e12, listener).run())
        self.assertEqual(listener.state.frame["frame"], 99)


# Zones

NUMBERS = st.floats()
GRID = st.integers(-5, 5).map(float)
ROOMY = st.floats(-12, 12, allow_nan=False)
OUTLINE = st.lists(st.tuples(GRID | ROOMY, GRID | ROOMY), max_size=10)
ON_GRID = st.lists(st.tuples(GRID, GRID), min_size=3, max_size=8)
OFF_GRID = st.tuples(st.integers(-6, 6), st.integers(-6, 6)).map(lambda spot: (spot[0] + .31415926, spot[1] + .27182818))


def crossings_upward(outline, x, y):
    """Odd if the point is inside, counted along a line going up rather than the one in_room uses."""
    count = 0
    for (ax, ay), (bx, by) in zip(outline, outline[1:] + outline[:1]):
        if (ax > x) != (bx > x) and y < (by - ay) * (x - ax) / (bx - ax) + ay:
            count += 1
    return count % 2 == 1


class Geometry(unittest.TestCase):
    @given(st.fixed_dictionaries({key: NUMBERS for key in ("x0", "y0", "x1", "y1")}), NUMBERS, NUMBERS, st.floats(0, 5))
    def test_contains_takes_any_zone_and_a_margin_only_widens_it(self, zone, x, y, margin):
        if contains(zone, x, y):
            self.assertTrue(contains(zone, x, y, margin))

    @given(OUTLINE, ROOMY, ROOMY, st.floats(0, 5))
    def test_in_room_takes_any_outline_and_a_margin_only_widens_it(self, outline, x, y, margin):
        if in_room(outline, x, y):
            self.assertTrue(in_room(outline, x, y, margin))
        self.assertIsInstance(in_room(outline, x, y, margin), bool)

    @given(st.lists(st.tuples(NUMBERS, NUMBERS), max_size=6), NUMBERS, NUMBERS, st.floats(0, 5))
    def test_in_room_takes_any_numbers_at_all(self, outline, x, y, margin):
        in_room(outline, x, y, margin)

    @given(ON_GRID, st.floats(0, 5))
    def test_a_corner_is_always_in_the_room(self, outline, margin):
        for x, y in outline:
            self.assertTrue(in_room(outline, x, y, margin))

    @given(ON_GRID, OFF_GRID)
    def test_where_the_outline_starts_and_which_way_it_runs_do_not_matter(self, outline, spot):
        answer = in_room(outline, *spot)
        self.assertEqual(in_room(outline[::-1], *spot), answer)
        self.assertEqual(in_room(outline[1:] + outline[:1], *spot), answer)

    @given(ON_GRID, OFF_GRID)
    def test_inside_does_not_depend_on_which_way_it_is_counted(self, outline, spot):
        self.assertEqual(in_room(outline, *spot), crossings_upward(outline, *spot))

    @given(st.integers(-6000, 0), st.integers(500, 6000), st.integers(-6000, 0), st.integers(500, 6000), st.integers(-8000, 8000), st.integers(-8000, 8000))
    def test_a_plain_box_is_the_box(self, x0, x1, y0, y1, x, y):
        outline = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if x0 < x < x1 and y0 < y < y1:
            self.assertTrue(in_room(outline, x, y))
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            self.assertFalse(in_room(outline, x, y))

    @given(st.lists(st.tuples(GRID, GRID), min_size=1, max_size=8))
    def test_the_checks_on_a_drawn_room_take_any_outline(self, outline):
        self.assertGreaterEqual(floor_area(outline), 0)
        self.assertGreaterEqual(shortest_wall(outline), 0)
        self.assertIsInstance(tangled(outline), bool)


class ZoneMachine(RuleBasedStateMachine):
    """Tracks coming and going, frames stopping and the layout changing underneath, in any order."""

    def __init__(self):
        super().__init__()
        self.engine = ZoneEngine(ROOM)
        self.now = START_MS
        self.held = set()        # (zone, track) entered and not left
        self.watched = None      # when the engine last started looking
        self.inside = {}         # zone -> when someone was last confirmed in it

    def take(self, notes):
        for kind, detail in notes:
            key = detail["zone"], detail.get("track")
            if kind == "zone.entered":
                assert key not in self.held, "entered twice without leaving"
                self.held.add(key)
            elif kind == "zone.left":
                assert key in self.held, "left without entering"
                self.held.remove(key)
            else:
                assert detail["state"] != detail["was"], "a change of state to the same state"

    @rule(where=st.dictionaries(st.integers(0, 3), st.sampled_from(SPOTS), max_size=3), frames=st.integers(1, 40), step=st.sampled_from((100, 100, 300, 1000)))
    def frames(self, where, frames, step):
        for _ in range(frames):
            self.now += step
            self.take(self.engine.frame([at(track, spot) for track, spot in where.items()], self.now))
            self.watched = self.watched or self.now
            for zone, _ in self.held:
                self.inside[zone] = self.now

    @rule(step=st.integers(0, 60_000))
    def frames_stop(self, step):
        self.now += step
        self.take(self.engine.no_data(self.now))
        self.held.clear()
        self.inside.clear()
        self.watched = None

    @rule(layout=st.sampled_from(LAYOUTS))
    def new_layout(self, layout):
        self.engine.set_zones(layout)
        self.held.clear()
        self.inside.clear()
        self.watched = None

    @invariant()
    def what_it_says_is_what_happened(self):
        confirmed = {(zone["id"], track) for zone in self.engine.snapshot() for track in zone["tracks"]}
        assert confirmed == self.held, (confirmed, self.held)
        for zone in self.engine.snapshot():
            assert zone["state"] in (UNKNOWN, OCCUPIED, EMPTY)
            assert zone["tracks"] == sorted(set(zone["tracks"]))
            assert zone["since_ms"] is None or zone["since_ms"] <= self.now, "a state that began in the future"
            if zone["tracks"]:
                assert zone["state"] == OCCUPIED
            if zone["state"] == UNKNOWN:
                assert not zone["tracks"]
            if zone["state"] == EMPTY:
                assert self.watched is not None and self.now - self.watched >= EMPTY_MS, "empty without looking for long enough"
                assert self.now - self.inside.get(zone["id"], self.watched) >= EMPTY_MS


ZoneMachine.TestCase.settings = RUN_SETTINGS
ZoneRuns = ZoneMachine.TestCase


# People

COORDS = st.integers(-40000, 40000) | st.integers(-10**12, 10**12)


class Placing(unittest.TestCase):
    @given(I16, I16, st.floats(-12, 12), st.floats(-12, 12), st.floats(-360, 360))
    def test_placing_a_track_in_the_room_keeps_its_distance_from_the_radar(self, x, y, radar_x, radar_y, heading):
        spot = placed({"x_mm": x, "y_mm": y}, {"x": radar_x, "y": radar_y, "heading": heading})
        self.assertAlmostEqual(math.hypot(spot["x_mm"] - radar_x * 1000, spot["y_mm"] - radar_y * 1000), math.hypot(x, y), delta=2)


class Tracks(unittest.TestCase):
    TARGET = st.fixed_dictionaries({"id": st.integers(0, 5)}, optional={"x_mm": COORDS, "y_mm": COORDS})
    FRAMES = st.lists(st.tuples(st.integers(0, 3000), st.lists(TARGET, max_size=4, unique_by=lambda target: target["id"])), max_size=30)

    @given(FRAMES)
    def test_people_are_some_of_the_tracks_in_the_same_order(self, frames):
        people, now = People(), START_MS
        for step, targets in frames:
            now += step
            found = people.among(targets, now)
            rest = iter(targets)
            self.assertTrue(all(any(target is other for other in rest) for target in found), "not a subset in order")

    @given(st.lists(TARGET, min_size=1, max_size=5, unique_by=lambda target: target["id"]))
    def test_the_first_track_in_an_empty_room_counts_at_once(self, targets):
        self.assertTrue(People().among(targets, START_MS))

    def beside(self, dx, dy, frames, new_id_is_lower):
        person, ghost = (2, 1) if new_id_is_lower else (1, 2)
        people = People()
        people.among([at(person, (0, 3))], START_MS)
        for i in range(1, frames):
            targets = [at(person, (0, 3)), {"id": ghost, "x_mm": dx, "y_mm": 3000 + dy}]
            self.assertEqual([t["id"] for t in people.among(targets, START_MS + i * 100)], [person])

    @given(st.integers(-3000, 3000), st.integers(-2500, 2500), st.integers(2, 50), st.booleans())
    def test_a_track_that_begins_over_a_metre_from_someone_has_to_walk_too(self, dx, dy, frames, new_id_is_lower):
        assume(math.hypot(dx, dy) > RETURN_MM)
        self.beside(dx, dy, frames, new_id_is_lower)

    @given(st.integers(-1000, 1000), st.integers(-1000, 1000), st.integers(2, 50), st.booleans())
    def test_a_track_that_begins_within_a_metre_of_someone_has_to_walk_too(self, dx, dy, frames, new_id_is_lower):
        """The docstring of people.py says so; see test_found.py. Holds since the one-body rule of 11/4."""
        assume(1 <= math.hypot(dx, dy) <= RETURN_MM)
        self.beside(dx, dy, frames, new_id_is_lower)

    @given(st.integers(0, 40), st.integers(-3000, 3000), st.integers(-3000, 3000))
    def test_a_person_who_walked_in_stays_a_person_while_tracked(self, frames, x, y):
        # in front of the radar, where it sees: walking from behind it, y = -1001, ended at the radar, hidden there
        # while someone else is in the room (_off_the_radar)
        assume(y > 0 and math.hypot(x, y) > 1000 and math.hypot(x, y - 1000) > RETURN_MM)
        people = People()
        walker = lambda y_mm: {"id": 2, "x_mm": x, "y_mm": y_mm}
        people.among([at(1, (0, 1)), walker(y)], START_MS)
        people.among([at(1, (0, 1)), walker(y + 900)], START_MS + 100)
        for i in range(frames):
            found = people.among([at(1, (0, 1)), walker(y + 900)], START_MS + 200 + i * 100)
            self.assertEqual(len(found), 2)

    @given(st.integers(TRACK_FORGET_MS + 1, 3 * TRACK_FORGET_MS))
    def test_a_track_id_handed_on_after_a_gap_starts_again(self, gap):
        people = People()
        people.among([at(1, (0, 1)), at(2, (-3, 3))], START_MS)
        people.among([at(1, (0, 1)), at(2, (-3, 2))], START_MS + 100)
        for now in range(START_MS + 200, START_MS + 100 + gap, 500):
            people.among([at(1, (0, 1))], now)
        now = START_MS + 200 + gap + RETURN_MS
        people.among([at(1, (0, 1))], now - 100)
        self.assertEqual(len(people.among([at(1, (0, 1)), at(2, (3, 3))], now)), 1)


# Postures

HEIGHTS = st.sampled_from((-1040, -1000, -860, -700, -420, -360, -300, -170, 0, 300))


def posture_motion(track):
    return st.one_of(st.none(), st.fixed_dictionaries({"track": st.sampled_from((track, 9)), "near": st.integers(0, 8), "toward": st.integers(0, 12), "away": st.integers(0, 12),
                                                       "mean_m_s": st.floats(-2, 2), "height_m": st.just(0.0), "top_m": st.floats(-1.2, 1.5)}))


class PostureMachine(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.postures = Postures()
        self.now = START_MS
        self.seen = {}           # track -> when last in a frame
        self.known = {}          # track -> posture

    @rule(where=st.dictionaries(st.integers(0, 3), st.tuples(st.sampled_from(SPOTS), HEIGHTS), max_size=3), motion=posture_motion(1), frames=st.integers(1, 40),
          step=st.sampled_from((100, 100, 500, 3000, 31_000)))
    def frames(self, where, motion, frames, step):
        for _ in range(frames):
            self.now += step
            changes = self.postures.frame([at(track, spot, z=z) for track, (spot, z) in where.items()], RADAR_M, self.now, motion)
            self.seen.update(dict.fromkeys(where, self.now))
            for kind, detail in changes:
                assert kind == "posture.changed"
                assert detail["posture"] != detail["was"]
                assert {detail["posture"], detail["was"]} <= {STAND, SIT, FLOOR}
                assert self.postures.of(detail["track"]) == detail["posture"]

    @rule(back=st.integers(1, 100_000))
    def the_clock_goes_back(self, back):
        self.now -= back

    @invariant()
    def only_known_postures_and_only_of_tracks_seen(self):
        for track in range(5):
            posture = self.postures.of(track)
            assert posture in (None, STAND, SIT, FLOOR)
            if track not in self.seen:
                assert posture is None, "a posture for a track never seen"
                assert not self.postures.below(track, 2)


PostureMachine.TestCase.settings = RUN_SETTINGS
PostureRuns = PostureMachine.TestCase


class Heights(unittest.TestCase):
    @given(st.lists(st.tuples(st.sampled_from(SPOTS), st.integers(1, 2000)), max_size=30))
    def test_software_without_elevation_never_claims_a_posture(self, frames):
        postures, now = Postures(), START_MS
        for spot, step in frames:
            now += step
            postures.frame([at(1, spot)], RADAR_M, now)
            self.assertIsNone(postures.of(1))

    @given(HEIGHTS, st.integers(FORGET_MS + 1, 10 * FORGET_MS))
    def test_a_track_not_seen_for_a_while_has_no_posture(self, z, gap):
        postures = Postures()
        for i in range(40):
            postures.frame([at(1, (0, 1), z=z)], RADAR_M, START_MS + i * 100)
        postures.frame([], RADAR_M, START_MS + 3900 + gap)
        self.assertIsNone(postures.of(1))

    @given(st.sampled_from((-1040, -420, -170)), st.floats(-.9, .9), st.floats(-.4, .4), st.booleans())
    def test_a_new_track_beside_someone_takes_nothing_from_them(self, z, dx, dy, first):
        postures = Postures()
        for i in range(40):
            postures.frame([at(5, (0, 2), z=z)], RADAR_M, START_MS + i * 100)
        before = postures.of(5)
        self.assertIsNotNone(before)
        them, newcomer = at(5, (0, 2), z=z), at(1, (dx, 2 + dy), z=z)
        postures.frame([newcomer, them] if first else [them, newcomer], RADAR_M, START_MS + 4000)
        self.assertEqual(postures.of(5), before)

    @given(st.integers(5000, 3_600_000))
    def test_the_clock_going_back_does_not_hold_up_someone_reaching_the_floor(self, back):
        postures = Postures()
        for i in range(40):
            postures.frame([at(1, (0, 1), z=-170)], RADAR_M, START_MS + i * 100)
        then = START_MS + 4000 - back
        for i in range(60):
            postures.frame([at(1, (0, 1), z=-1040)], RADAR_M, then + i * 100)
        self.assertEqual(postures.of(1), FLOOR)


# Gestures

GESTURE_FRAMES = st.lists(st.tuples(st.one_of(st.none(), st.fixed_dictionaries({"track": st.integers(1, 2), "near": st.integers(0, 6), "toward": st.integers(0, 8), "away": st.integers(0, 8),
                                                                                "mean_m_s": st.sampled_from((0, .35, -.35, .8, -.8, 1.5, -1.5)), "height_m": st.just(0), "top_m": st.sampled_from((0, .1, .6, 1.2, 2))})),
                                    st.sampled_from((0, 0, 0, .5, 1, 1.5)), st.sampled_from((100, 100, 100, 50, 300, 900, 3000)),
                                    st.sampled_from((-.3, -.28, 0)), st.sampled_from(((0, 1), (0, 2.4), (.1, 2.5), (1, 3)))), max_size=80)


class Gestures(unittest.TestCase):
    @given(GESTURE_FRAMES)
    def test_one_wave_a_cooldown_and_the_page_stays_in_bounds(self, frames):
        detector, now, waves, walked = WaveDetector(), START_MS, [], None
        for motion, speed, step, z, where in frames:
            now += step
            waved = detector.frame(motion, speed, now, z, where)
            self.assertIn(waved, (True, False))
            self.assertTrue(0 <= detector.building <= BURSTS, detector.building)
            if motion and speed > WALK_M_S:
                walked = now
            if waved:
                self.assertTrue(motion and speed <= WALK_M_S)
                self.assertTrue(walked is None or now - walked >= SETTLE_MS, "a wave while settling after a walk")
                self.assertTrue(not waves or now - waves[-1] >= COOLDOWN_MS, "two waves in a cooldown")
                self.assertEqual(detector.building, 0)
                waves.append(now)

    @given(GESTURE_FRAMES, st.lists(st.integers(0, 79), max_size=4), st.integers(1000, 10_000_000))
    def test_the_clock_going_back_breaks_nothing(self, frames, jumps, back):
        detector, now = WaveDetector(), START_MS
        for i, (motion, speed, step, z, where) in enumerate(frames):
            now += step - (back if i in jumps else 0)
            detector.frame(motion, speed, now, z, where)
            self.assertTrue(0 <= detector.building <= BURSTS)


# Care

UP_THERE_M = 1.0   # someone down seen upright this near where they were...
RISING_GAP_MS = 500   # ...frame after frame, none further apart than this, has got up: at once, when nobody was asked
                      # about them yet, and after RISE_MS (care.py) once they were (review P2P)


class CareMachine(RuleBasedStateMachine):
    """Every concern has to be told: raised, raised further or ended, with the reason in a note."""
    TRACKS = st.integers(0, 3)
    PLACES = ((1, 2), (1.3, 2), (1.3, 2.6), (3, 3), (4, 1))

    def __init__(self):
        super().__init__()
        self.care = CareWatch(check_s=10, alert_s=30, abrupt_check_s=2, abrupt_alert_s=5)
        self.now = START_MS
        self.stages = {}         # the concerns as the notes told them
        self.quiet = {}          # acknowledged tracks: where they were, when last seen, why, and until when (or None)
        self.told = set()        # tracks whose wave for help has been passed on, this concern
        self.steady = True       # the clock has not gone back
        self.in_view = set()
        self.renamed = []        # a new track taking over from a lost one keeps its concern
        self.rising = {}         # tracks read upright frame after frame: since when, their last such frame, whose watch
        adopt = self.care._adopt

        def adopting(track, x, y, t_ms):
            before = dict(self.care.watches)
            notes = adopt(track, x, y, t_ms)
            self.renamed += [(old, track) for old in before if old not in self.care.watches]
            return notes
        self.care._adopt = adopting

    def take(self, notes):
        told = {(detail["was"], detail["track"]) for kind, detail in notes if kind == "care.adopted"}
        for old, new in self.renamed:
            assert old not in self.stages or (old, new) in told, "a concern carried to a new track with no note"
            if (old, new) in told:
                continue   # its note moves it, in turn with the others (a number moved aside first held the new key)
            if old in self.stages:
                self.stages[new] = self.stages.pop(old)
            if old in self.quiet:
                self.quiet[new] = self.quiet.pop(old)
            if old in self.told:
                self.told.discard(old)
                self.told.add(new)
        self.renamed.clear()
        for kind, detail in notes:
            track = detail["track"]
            if kind == "care.check":
                assert track not in self.stages, "asked twice about one concern"
                waved_then_down = (track in self.quiet and self.quiet[track][3] == "wave" and track in self.care.watches
                                   and self.care.watches[track].floor)   # B-021, also for a track that took the watch over
                # still on the floor after someone looked, they are asked about again ACK_HOLD_MS on (B-050)
                held_over = track in self.quiet and self.quiet[track][4] is not None and self.now >= self.quiet[track][4]
                assert track not in self.quiet or waved_then_down or held_over, "asked about someone acknowledged who has not moved"
                self.quiet.pop(track, None)
                self.stages[track] = CHECK
                self.told.discard(track)
            elif kind == "care.alert":
                assert self.stages.get(track) == CHECK, "an alert that did not come after a question"
                self.stages[track] = ALERT
            elif kind in ("care.cleared", "care.unknown"):
                assert track in self.stages, "ended a concern nobody was told of"
                del self.stages[track]
            elif kind == "care.adopted":
                was = detail["was"]
                if was in self.stages and track not in self.stages:
                    # A lost watch whose track number came back elsewhere keeps its concern under a key of its own
                    # (care.py, 11/21): the note is the move
                    self.stages[track] = self.stages.pop(was)
                    if was in self.quiet:
                        self.quiet[track] = self.quiet.pop(was)
                    if was in self.told:
                        self.told.discard(was)
                        self.told.add(track)
                assert track in self.stages and was not in self.stages, "a concern carried over without a note"
            else:
                assert kind == "care.waved" and track in self.stages
                self.told.add(track)
        actual = {track: watch.stage for track, watch in self.care.watches.items() if watch.stage != OK}
        assert self.stages == actual, f"a concern changed with no note: {self.stages} {actual}"

    @rule(where=st.dictionaries(TRACKS, st.sampled_from(PLACES), max_size=3), speed=st.sampled_from((0, 0, 500, 1000, 2000)), posture=st.sampled_from((None, None, FLOOR, SIT, STAND)),
          resting=st.booleans(), frames=st.integers(1, 40), step=st.sampled_from((100, 100, 500, 2000)), hand=st.booleans())
    def frames(self, where, speed, posture, resting, frames, step, hand):
        for _ in range(frames):
            self.now += step
            targets = [{"id": track, "x_mm": int(spot[0] * 1000), "y_mm": int(spot[1] * 1000), "vx_mm_s": speed} for track, spot in where.items()]
            motion = {"track": next(iter(where), 0), "mean_m_s": 2.0} if hand else None
            for track, spot in where.items():
                held = self.quiet.get(track)
                watch = self.care.watches.get(track)
                waved_then_down = (held and held[3] == "wave" and posture == FLOOR and watch is not None and not watch.floor)
                if held and (math.hypot(spot[0] - held[0], spot[1] - held[1]) > STILL_M or posture in UPRIGHT or waved_then_down):
                    # a wave while up stops saying they are fine once they are on the floor (review of 11/23, B-021)
                    del self.quiet[track]
                elif held:
                    self.quiet[track] = (*held[:2], self.now, *held[3:])
            for track in [track for track, held in self.quiet.items() if track not in where and self.now - held[2] > KEPT_MS]:
                del self.quiet[track]  # long enough gone not to be the same person
            # someone down stays watched through any frame: lost from sight, carried to another track or key, reset
            # where they moved, but never dropped, unless seen getting up where they were (review C2-24, B-114: B-002
            # to B-006 all passed the tests before)
            down = [(track, watch, watch.stage) for track, watch in self.care.watches.items()
                    if self.care._down(watch) and not watch.waved_off]
            # up frame after frame where they lay: a frame up elsewhere, or a gap, starts it again (review P2Q:
            # frames up 2 m off counted to getting up where they lay)
            lying = {track: watch for track, watch, _ in down}
            for track in list(self.rising):
                watch = lying.get(track)
                if (track not in where or posture not in UPRIGHT or self.now - self.rising[track][1] > RISING_GAP_MS
                        or watch is None or self.rising[track][2] != id(watch)   # the time is that watch's
                        or math.hypot(where[track][0] - watch.x, where[track][1] - watch.y) > UP_THERE_M):
                    del self.rising[track]
            for track, watch in lying.items():
                if (track in where and posture in UPRIGHT
                        and math.hypot(where[track][0] - watch.x, where[track][1] - watch.y) <= UP_THERE_M):
                    since = self.rising.get(track, (self.now, self.now, id(watch)))[0]
                    self.rising[track] = (min(since, self.now), self.now, id(watch))
            self.take(self.care.frame(targets, motion, lambda track: resting, self.now, lambda x, y: x > 3, lambda track: posture))
            kept = {id(watch) for watch in self.care.watches.values()}
            for track, watch, stage in down:
                up_there = (track in where and posture in UPRIGHT
                            and math.hypot(where[track][0] - watch.x, where[track][1] - watch.y) <= UP_THERE_M
                            and (stage == OK or (track in self.rising and self.now - self.rising[track][0] >= RISE_MS)))
                # an abrupt stop, not read on the floor: in view, they moved on; not yet asked about, by a way out with
                # the track gone, they went out (care.py: only someone read on the floor is kept until seen getting up
                # where they were)
                seen_there = any(math.hypot(x - watch.x, y - watch.y) <= UP_THERE_M for x, y in where.values())
                moved_on = not watch.floor and (track in where or seen_there or (watch.x > 3 and stage == OK))
                assert id(watch) in kept or up_there or moved_on, "someone down dropped from the watches"
            for track in where:
                assert not self.care.watches[track].lost, "a track in view called lost"
            self.in_view = set(where)

    @rule()
    def someone_looks(self):
        # Only what was being asked about or told of: someone else on the floor not yet asked about is not silenced, and
        # someone still on the floor is asked about again ACK_HOLD_MS on (B-050). With more than one concern open the
        # look is for the room: one asked about only on a clock brought back to a place, before its own clock came to
        # it, may be someone else than whoever was looked at, and goes back to its own clock as before B-017, not quiet
        # (review of P3BJ)
        active = [watch for watch in self.care.watches.values() if watch.stage != OK]
        crowded = len(active) > 1 or self.care.called_ms is not None
        early = {track for track, watch in self.care.watches.items()
                 if crowded and watch.stage != OK and self.care._asked_early(watch, self.now)}
        self.quiet = {**{track: held for track, held in self.quiet.items() if track in self.care.watches},
                      **{track: (watch.x, watch.y, self.now, "ack", self.now + ACK_HOLD_MS if watch.floor else None)
                         for track, watch in self.care.watches.items()
                         if not watch.lost and watch.stage != OK and track not in early}}
        self.take(self.care.acknowledge(t_ms=self.now))

    @precondition(lambda self: self.in_view)
    @rule(data=st.data())
    def someone_waves(self, data):
        track = data.draw(st.sampled_from(sorted(self.in_view)))   # a wave comes from a track in the frame
        watch = self.care.watches.get(track)
        if watch and not watch.lost and not watch.floor and watch.stage != ALERT:
            source = "ack" if watch.acked else "wave"   # acknowledged is kept until they move, waving or not
            self.quiet[track] = watch.x, watch.y, self.now, source, None
        held = self.quiet.get(track)
        if held and held[4] is not None and watch is not None and watch.floor and watch.stage == OK:
            # a wave from the floor ends the wait after someone looked (B-050): ended, whatever the clock does after
            self.quiet[track] = (*held[:4], -math.inf)
        calling = watch is not None and watch.stage != OK and (watch.floor or watch.stage == ALERT) and track not in self.told
        notes = self.care.waved(track)
        assert not calling or kinds(notes) == ["care.waved"], "a wave for help went unheard"
        self.take(notes)

    @rule()
    def frames_stop(self):
        # Kept through a gap: what staff were told of, and a question about someone on the floor (care.py, 11/21: a 3 s
        # gap ended one, and staff were never told)
        # and since the review of 11/23 (B-003) any concern about someone down, asked about yet or not
        kept = {track for track, stage in self.stages.items()
                if stage == ALERT or self.care._down(self.care.watches[track])}
        notes = self.care.no_data()
        assert kinds(notes) == ["care.unknown"] * (len(self.stages) - len(kept)), "a concern ended without a word"
        self.take(notes)
        self.quiet.clear()
        self.rising.clear()   # getting up is read without a break: a gap starts it again (review P2R)
        assert set(self.stages) == kept, "a concern staff were told of, or a floor question, ended with the frames"
        assert (self.care.snapshot(self.now) is None) == (not kept)

    @rule(check=st.integers(1, 20), more=st.integers(1, 40), quick=st.integers(1, 5), quick_more=st.integers(1, 10))
    def settings_change(self, check, more, quick, quick_more):
        self.care.configure(check, check + more, quick, quick + quick_more)

    @rule(back=st.integers(1, 100_000))
    def the_clock_goes_back(self, back):
        self.now -= back
        self.steady = False

    @invariant()
    def the_card_matches_the_watches(self):
        concerns = [watch for watch in self.care.watches.values() if watch.stage != OK]
        card = self.care.snapshot(self.now)
        assert (card is None) == (not concerns)
        if card:
            assert card["stage"] == (ALERT if any(watch.stage == ALERT for watch in concerns) else CHECK)
            assert self.care.watches[card["track"]].stage == card["stage"]
            assert card["still_s"] >= 0 or not self.steady


CareMachine.TestCase.settings = RUN_SETTINGS
CareRuns = CareMachine.TestCase


class CareMachineCatches(unittest.TestCase):
    """The invariant above, on a CareWatch that ends an alert about someone on the floor at once, in a frame of its
    own: one frame read standing where they lay may not end it; standing there for RISE_MS may (review P2P,
    B-114: the first form of the invariant let it through)."""

    def ends_at_once(self, machine):
        def frame(*args, **kwargs):
            notes = []
            for track, watch in list(machine.care.watches.items()):
                if watch.stage != OK:   # ended, and a new watch begun for the track, as the real rules do
                    notes.append(("care.cleared", {**machine.care._detail(track, watch), "reason": "upright"}))
                    machine.care.watches[track] = Watch(watch.x, watch.y, machine.now)
            return notes
        machine.care.frame = frame

    def down_until_the_alert(self):
        machine = CareMachine()
        machine.frames(where={0: (1, 2)}, speed=0, posture=FLOOR, resting=False, frames=40, step=2000, hand=False)
        self.assertEqual(machine.stages, {0: ALERT})
        return machine

    def test_one_frame_up_where_they_lay_may_not_end_it(self):
        machine = self.down_until_the_alert()
        self.ends_at_once(machine)
        with self.assertRaisesRegex(AssertionError, "someone down dropped"):
            machine.frames(where={0: (1, 2)}, speed=0, posture=STAND, resting=False, frames=1, step=100, hand=False)

    def test_frames_up_elsewhere_do_not_count_to_getting_up_where_they_lay(self):
        """Review P2Q: two frames up 2 m off, then 1.3 s up where they lay, passed for RISE_MS."""
        machine = self.down_until_the_alert()
        machine.frames(where={0: (3, 3)}, speed=0, posture=STAND, resting=False, frames=2, step=100, hand=False)
        machine.frames(where={0: (1, 2)}, speed=0, posture=STAND, resting=False, frames=13, step=100, hand=False)
        self.ends_at_once(machine)
        with self.assertRaisesRegex(AssertionError, "someone down dropped"):
            machine.frames(where={0: (1, 2)}, speed=0, posture=STAND, resting=False, frames=1, step=100, hand=False)

    def test_getting_up_is_timed_again_after_the_frames_stopped(self):
        """Review P2R: 1.4 s up where they lay, the frames stopped, and one frame after: the time before the
        gap counted to RISE_MS."""
        machine = self.down_until_the_alert()
        machine.frames(where={0: (1, 2)}, speed=0, posture=STAND, resting=False, frames=15, step=100, hand=False)
        machine.frames_stop()
        self.ends_at_once(machine)
        with self.assertRaisesRegex(AssertionError, "someone down dropped"):
            machine.frames(where={0: (1, 2)}, speed=0, posture=STAND, resting=False, frames=1, step=100, hand=False)

    def test_up_where_they_lay_for_long_enough_may(self):
        machine = self.down_until_the_alert()
        frames = RISE_MS // 100 + 1
        machine.frames(where={0: (1, 2)}, speed=0, posture=STAND, resting=False, frames=frames, step=100, hand=False)
        if machine.stages:   # the real rules may still wait: then they end it now
            self.ends_at_once(machine)
            machine.frames(where={0: (1, 2)}, speed=0, posture=STAND, resting=False, frames=1, step=100, hand=False)
        self.assertEqual(machine.stages, {})


class CareTiming(unittest.TestCase):
    @given(st.sets(st.integers(30, 299), max_size=4))
    def test_someone_who_keeps_still_reaches_staff_however_the_track_blinks(self, blinks):
        care, notes = CareWatch(check_s=10, alert_s=30), []
        for i in range(320):
            targets = [] if i in blinks else [{"id": 1, "x_mm": 1000, "y_mm": 2000}]
            notes += care.frame(targets, None, lambda track: False, START_MS + i * 100)
        self.assertEqual(kinds(notes), ["care.check", "care.alert"])

    @given(st.sets(st.integers(0, 299), max_size=4), st.sampled_from(("floor", None)))
    def test_after_someone_has_looked_a_blink_of_the_track_is_no_reason_to_ask_again(self, blinks, posture):
        care = CareWatch(check_s=2, alert_s=5, abrupt_check_s=1, abrupt_alert_s=2)
        for i in range(40):
            care.frame([{"id": 1, "x_mm": 1000, "y_mm": 2000}], None, lambda track: False, START_MS + i * 100, posture=lambda track: posture)
        care.acknowledge()
        notes = []
        for i in range(300):
            targets = [] if i in blinks else [{"id": 1, "x_mm": 1000, "y_mm": 2000}]
            notes += care.frame(targets, None, lambda track: False, START_MS + 4000 + i * 100, posture=lambda track: posture)
        self.assertEqual(notes, [])


# Routines

class RoutineMachine(RuleBasedStateMachine):
    PLACES = st.sampled_from(("bed", "bathroom", "path", "door"))

    def __init__(self):
        super().__init__()
        self.values = merged(DEFAULTS, {"routines": {"bathroom_on": True, "bathroom_s": 600, "night_on": True, "night_s": 600, "morning_on": True, "away_s": 600,
                                                     "dnd_on": True, "dnd_s": 3600, "housekeeping_s": 300}, "guest": {"make_up_room": True}})
        self.routines = Routines(self.values)
        self.now = START_MS
        self.minute = 20 * 60
        self.room = {"state": "unknown", "since_ms": None}
        self.open = set()
        self.blind = True        # nothing is known since the radar went down
        self.told_dnd = False
        self.trips = self.bathroom = 0
        self.switched = False    # a service was switched, so the night's count no longer has to match
        self.watched_night = False

    def take(self, notes):
        routines = self.values["routines"]
        for kind, detail in notes:
            if kind == "routine.raised":
                what = detail["what"]
                assert what not in self.open, f"{what} raised while open"
                assert routines[f"{what}_on"], f"{what} raised while switched off"
                assert what == "dnd" or self.room["state"] != "unknown" or not self.blind, f"{what} claimed with nothing known"
                self.open.add(what)
                if what == "dnd":
                    assert not self.told_dnd, "one long do not disturb mentioned twice"
                    self.told_dnd = True
            elif kind == "routine.cleared":
                assert detail["what"] in self.open, "cleared what was not open"
                self.open.remove(detail["what"])
            elif kind == "routine.night_trip":
                assert routines["night_on"], "counted a night trip while switched off"
                self.trips += 1
            elif kind == "routine.bathroom_visit":
                assert routines["bathroom_on"], "counted a visit while switched off"
                self.bathroom += self.routines._is_night(self.minute)
            elif kind == "routine.back":
                assert detail["away_s"] >= 0
            elif kind == "routine.night_summary":
                assert self.switched or (detail["up"], detail["bathroom"]) == (self.trips, self.bathroom), (detail, self.trips, self.bathroom)
                assert self.watched_night, "summed up a night nobody watched"
                self.trips = self.bathroom = 0
                self.watched_night = False
        assert self.open == set(self.routines.open), (self.open, self.routines.open)

    @rule(count=st.integers(1, 40), step=st.sampled_from((1, 1, 5, 30)), room=st.sampled_from(("occupied", "vacant", "unknown")))
    def time_passes(self, count, step, room):
        for _ in range(count):
            self.now += step * 60_000
            self.minute = (self.minute + step) % 1440
            if room == "occupied":
                self.room = {"state": room, "since_ms": self.now}
            elif room == "vacant" and self.room["state"] != "vacant":
                self.room = {"state": room, "since_ms": self.now}
            elif room == "unknown":
                self.room = {"state": room, "since_ms": None}
            self.blind = self.blind and room == "unknown"
            self.watched_night = self.watched_night or (room != "unknown" and self.routines._is_night(self.minute))
            self.take(self.routines.tick(self.now, self.minute, self.room))

    @rule(place=PLACES, arriving=st.booleans(), lost=st.booleans())
    def someone_moves(self, place, arriving, lost):
        kind, detail = ("zone.entered", {"kind": place, "name": place}) if arriving else ("zone.left", {"kind": place, "name": place, "lost": lost})
        self.blind = False
        self.take(self.routines.note(kind, detail, self.now, self.minute))

    @rule(awake=st.integers(1, 30), minute=st.integers(0, 1439))
    def a_night_up(self, awake, minute):
        self.now += 60 * 60_000
        self.minute = minute
        self.blind = False
        self.take(self.routines.note("zone.entered", {"kind": "bed", "name": "Bed"}, self.now, minute))
        self.now += 20 * 60_000
        self.take(self.routines.note("zone.left", {"kind": "bed", "name": "Bed", "lost": False}, self.now, minute))
        self.room = {"state": "occupied", "since_ms": self.now}
        for _ in range(awake):
            self.now += 60_000
            self.watched_night = self.watched_night or self.routines._is_night(minute)
            self.take(self.routines.tick(self.now, minute, self.room))

    @rule()
    def the_radar_goes_down(self):
        self.room = {"state": "unknown", "since_ms": None}
        self.blind = True
        self.take(self.routines.note("zone.state", {"state": "unknown"}, self.now, self.minute))

    @rule(key=st.sampled_from(("bathroom_on", "night_on", "morning_on", "away_on", "housekeeping_on", "dnd_on")), on=st.booleans())
    def a_service_is_switched(self, key, on):
        self.values["routines"][key] = on
        self.switched = True

    @rule(flag=st.sampled_from(("do_not_disturb", "make_up_room")), on=st.booleans())
    def the_guest_says(self, flag, on):
        self.values["guest"][flag] = on
        self.told_dnd = self.told_dnd and self.values["guest"]["do_not_disturb"]

    @rule(hours=st.integers(-8, 8))
    def the_clock_jumps(self, hours):
        self.now += hours * 3_600_000
        self.minute = (self.minute + hours * 60) % 1440

    @invariant()
    def nothing_counts_below_zero(self):
        summary = self.routines.snapshot()
        assert summary["away_s"] >= 0
        assert min(value for value in summary["night"].values() if isinstance(value, int)) >= 0   # bed_at and up_at are times of day


RoutineMachine.TestCase.settings = RUN_SETTINGS
RoutineRuns = RoutineMachine.TestCase


class Days(unittest.TestCase):
    CLOCKS = st.integers(0, 1439)

    @given(CLOCKS, CLOCKS, CLOCKS)
    def test_a_window_and_the_rest_of_the_day_never_overlap(self, minute, start, end):
        assume(start != end)
        self.assertNotEqual(in_hours(minute, start, end), in_hours(minute, end, start))

    @given(st.integers(0, 23), st.integers(0, 59))
    def test_a_clock_reads_back(self, hours, mins):
        self.assertEqual(minutes(f"{hours:02}:{mins:02}"), hours * 60 + mins)

    @given(st.integers(0, 1439), st.integers(0, 1439))
    def test_a_night_is_summed_up_once_whatever_its_hours(self, start, end):
        assume((end - start) % 1440 >= 60 and (start - end) % 1440 >= 60)   # a night and a day, of an hour at least
        clock = lambda minute: f"{minute // 60:02}:{minute % 60:02}"
        routines = Routines(merged(DEFAULTS, {"routines": {"night_on": True}, "night_path": {"from": clock(start), "to": clock(end)}}))
        room = {"state": "occupied", "since_ms": START_MS}
        count = sum(kinds(routines.tick(START_MS + minute * 60_000, minute % 1440, room)).count("routine.night_summary") for minute in range(0, 4 * 1440, 15))
        self.assertIn(count, (3, 4), f"{count} summaries in 4 days")

    @given(st.sets(st.integers(0, 4)))
    def test_the_morning_is_asked_about_each_day_though_the_computer_slept_through_the_small_hours(self, asleep):
        routines = Routines(merged(DEFAULTS, {"routines": {"morning_on": True, "morning_by": "10:00"}}))
        asked = []
        for day in range(5):
            for minute in range(0, 1440, 15):
                if minute < 8 * 60 and day in asleep:
                    continue
                for kind, _ in routines.tick(START_MS + (day * 1440 + minute) * 60_000, minute, {"state": "occupied", "since_ms": START_MS}):
                    asked.append(day)
                    routines.open.clear()
        self.assertEqual(asked, list(range(5)))

    @given(st.integers(0, 1439))
    def test_someone_up_late_ends_the_morning_concern(self, later):
        assume(later > 10 * 60)
        routines = Routines(merged(DEFAULTS, {"routines": {"morning_on": True, "morning_by": "10:00"}}))
        self.assertEqual(kinds(routines.tick(START_MS, 10 * 60, {"state": "occupied", "since_ms": START_MS})), ["routine.raised"])
        at = START_MS + (later - 10 * 60) * 60_000
        notes = routines.note("zone.entered", {"kind": "path", "name": "Walkway"}, at, later)
        # up at the next look, seen there outside every bed (B-095; a frame with nobody in it says nothing, review 29A)
        notes += routines.tick(at + 1000, later, {"state": "occupied", "since_ms": START_MS, "outside_beds": True})
        self.assertEqual(kinds(notes), ["routine.cleared"])
        self.assertEqual(routines.open, {})


# Services

class ServiceMachine(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.values = merged(DEFAULTS, {"curtain_wave": {"anywhere": True}})
        self.services = RoomServices(self.values)
        self.now = START_MS
        self.travelling = False

    def take(self, notes):
        for kind, detail in notes:
            if kind == "service.curtain":
                if detail["action"] in ("open", "close"):
                    self.travelling = True
                else:
                    assert self.travelling, "stopped or arrived without going anywhere"
                    self.travelling = False

    @rule(where=st.sampled_from(("curtain", "bed", None)))
    def a_wave(self, where):
        self.take(self.services.note("gesture.wave", {"kind": where}, self.now, 12 * 60))

    @rule(step=st.integers(0, 12_000))
    def time_passes(self, step):
        self.now += step
        self.take(self.services.tick(self.now))

    @rule(kind=st.sampled_from(("zone.entered", "zone.left")), place=st.sampled_from(("bed", "path")), lost=st.booleans(), minute=st.integers(0, 1439))
    def someone_moves(self, kind, place, lost, minute):
        self.take(self.services.note(kind, {"kind": place, "lost": lost}, self.now, minute))

    @rule(back=st.integers(1, 100_000))
    def the_clock_goes_back(self, back):
        self.now -= back

    @invariant()
    def the_curtain_stays_on_its_rail(self):
        curtain = self.services.snapshot(self.now)["curtain"]
        assert 0 <= curtain["position"] <= 1, curtain
        assert curtain["moving"] == self.travelling

    @invariant()
    def a_light_that_is_on_has_a_time_to_go_off(self):
        light = self.services.light
        assert light["on"] == (self.services.light_off_ms is not None)
        assert light["brightness"] == (self.values["night_path"]["brightness"] if light["on"] else 0)


ServiceMachine.TestCase.settings = RUN_SETTINGS
ServiceRuns = ServiceMachine.TestCase


# Insights and everything else kept on disk

COUNTERS = ("frames", "restarts", "reconnects", "night_trips", "bathroom_visits", "floor", "concerns", "waves", "away_s", "watched_s")
EVENTS = st.tuples(st.sampled_from(("gateway.rebooted", "link.lost", "routine.night_trip", "routine.bathroom_visit", "posture.changed", "care.check", "routine.raised", "gesture.wave", "routine.back", "zone.left")),
                   st.fixed_dictionaries({}, optional={"posture": st.sampled_from((FLOOR, SIT)), "away_s": st.integers(0, 90_000)}))
INSIGHT_STEPS = st.lists(st.one_of(st.tuples(st.just("frame"), st.integers(-7_200_000, 7_200_000), st.lists(st.fixed_dictionaries({"x_mm": COORDS, "y_mm": COORDS}), max_size=2)),
                                   st.tuples(st.just("event"), st.integers(0, 5000), EVENTS),
                                   st.tuples(st.just("area"), st.integers(0, 5000), st.sampled_from(("Bed", "Desk")))), max_size=25)


def spoiled_day():
    return st.fixed_dictionaries({}, optional={key: JSON for key in blank_day("x")})


class StoredFiles(unittest.TestCase):
    DAY = datetime.fromtimestamp(START_MS / 1000).strftime("%Y-%m-%d")

    def check_day(self, report):
        for key in COUNTERS:
            self.assertGreaterEqual(report[key], 0, key)
        self.assertEqual(len(report["hours"]), 24)
        self.assertTrue(all(hour >= 0 for hour in report["hours"]))
        self.assertTrue(all(value >= 0 for value in report["cells"].values()))

    @given(INSIGHT_STEPS)
    def test_counters_never_go_negative(self, steps):
        with tempfile.TemporaryDirectory() as folder:
            insights, now = Insights(Path(folder)), START_MS
            for step in steps:
                if step[0] == "frame":
                    now += step[1]
                    insights.frame(step[2], now)
                elif step[0] == "event":
                    now += step[1]
                    insights.event(step[2][0], now, step[2][1])
                else:
                    now += step[1]
                    insights.area(step[2], 1, now)
                self.check_day(insights.report(datetime.fromtimestamp(now / 1000).strftime("%Y-%m-%d")))

    @given(st.one_of(st.binary(max_size=30), JSON.map(lambda value: json.dumps(value).encode()), spoiled_day().map(lambda value: json.dumps(value).encode())))
    def test_a_bad_day_file_costs_that_day_and_not_the_hub(self, stored):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, f"{self.DAY}.json").write_bytes(stored)
            insights = Insights(Path(folder))
            insights.frame([{"x_mm": 100, "y_mm": 100}], START_MS)
            insights.area("Bed", 1, START_MS)
            for kind, detail in (("gateway.rebooted", {}), ("link.lost", {}), ("routine.night_trip", {}), ("routine.bathroom_visit", {}), ("posture.changed", {"posture": FLOOR}),
                                 ("care.check", {}), ("gesture.wave", {}), ("routine.back", {"away_s": 5})):
                insights.event(kind, START_MS, detail)
            insights.flush()
            self.check_day(insights.report(self.DAY))
            self.check_day(Insights(Path(folder)).report(self.DAY))
            self.assertEqual(insights.days(), [self.DAY])

    def leaves(self, base, values):
        for key, default in base.items():
            if isinstance(default, dict):
                self.leaves(default, values[key])
            else:
                self.assertIs(type(values[key]), type(default), key)

    @given(st.one_of(st.binary(max_size=30), JSON, st.fixed_dictionaries({}, optional={key: JSON for key in DEFAULTS}),
                     st.fixed_dictionaries({}, optional={section: st.fixed_dictionaries({}, optional={key: JSON for key in DEFAULTS[section]}) for section in DEFAULTS if isinstance(DEFAULTS[section], dict)})))
    def test_a_bad_settings_file_leaves_settings_that_work(self, stored):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "settings.json")
            path.write_bytes(stored if isinstance(stored, bytes) else json.dumps(stored).encode())
            values = Settings(path)
            self.leaves(DEFAULTS, values.values)
            state = GatewayState("gw", "gateway", zones=ROOM, settings=values)
            state.connection(True, START_MS)
            state.packet({**GOOD}, START_MS)
            state.tick(START_MS)

    @given(st.sampled_from(("v0001.json", "v0002.json", "current.txt", "shape.json")), st.one_of(st.binary(max_size=30), JSON.map(lambda value: json.dumps(value).encode())))
    def test_a_bad_room_file_leaves_a_room_that_works(self, name, stored):
        with tempfile.TemporaryDirectory() as folder:
            rooms = Rooms(Path(folder))
            rooms.save(ROOM[:1], START_MS)
            rooms.save(ROOM[:2], START_MS)
            rooms.save_shape({"outline": [[0, 0], [4, 0], [4, 4]], "radar": {"x": 0, "y": 0, "heading": 0, "range": 6, "fov": 140, "height": 1.46}, "items": [], "openings": []})
            Path(folder, "default", name).write_bytes(stored)
            again = Rooms(Path(folder))
            zones = again.current()["zones"]
            state = GatewayState("gw", "gateway", zones=zones, settings=merged(DEFAULTS, {}), radar=again.radar(), outline=again.walls())
            state.connection(True, START_MS)
            state.packet({**GOOD}, START_MS)
            json.dumps(state.snapshot(START_MS))
            again.versions()
            again.save(ROOM, START_MS + 1)
            self.assertEqual(Rooms(Path(folder)).current()["zones"], ROOM)


class RoomMachine(RuleBasedStateMachine):
    """Layouts saved and gone back to, across restarts."""

    def __init__(self):
        super().__init__()
        self.folder = tempfile.TemporaryDirectory()
        self.rooms = Rooms(Path(self.folder.name))
        self.saved = {}          # version -> zones
        self.now = 0

    def teardown(self):
        self.folder.cleanup()

    @rule(zones=st.sampled_from(LAYOUTS))
    def save(self, zones):
        self.now += 1
        version = self.rooms.save(zones, self.now)["version"]
        same = [number for number, known in self.saved.items() if known == zones]
        if same:
            assert version in same, "a layout that exists was written again"
        self.saved[version] = zones

    @precondition(lambda self: self.saved)
    @rule(data=st.data())
    def go_back(self, data):
        version = data.draw(st.sampled_from(sorted(self.saved)))
        self.rooms.use(version)

    @rule()
    def restart(self):
        before = self.rooms.current()
        self.rooms = Rooms(Path(self.folder.name))
        assert self.rooms.current() == before, "a restart changed the room"

    @invariant()
    def one_layout_in_use(self):
        versions = self.rooms.versions()
        assert len(versions) == len({json.dumps(zones, sort_keys=True) for zones in self.saved.values()})
        assert sum(row["in_use"] for row in versions) == (1 if self.saved else 0)


RoomMachine.TestCase.settings = settings(RUN_SETTINGS, max_examples=max(RUNS // 10, 5))   # these touch the disk
RoomRuns = RoomMachine.TestCase


# The whole state for one gateway: everything a connection can do, in any order, against what the page may say.

MOVES = st.sampled_from(({}, {1: (0, 3)}, {1: (2.5, 3.4)}, {1: (3.3, 1.5)}, {1: (0, 1), 2: (0, 3)}, {3: (-3, 5)}, {1: (2, 3)}))
HEIGHT_NOW = st.sampled_from((0, -1040, -420, -170))
STEPS = st.sampled_from((100, 100, 100, 1000, 1900, 2100, 3000, 15_000))


class Pipeline(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.values = merged(DEFAULTS, {"care": {"check_s": 5, "alert_s": 15, "abrupt_check_s": 2, "abrupt_alert_s": 6},
                                        "routines": {"bathroom_on": True, "bathroom_s": 20, "night_on": True, "night_s": 20, "morning_on": True, "away_s": 60, "housekeeping_s": 60,
                                                     "dnd_on": True, "dnd_s": 60}, "guest": {"make_up_room": True}})
        self.state = None
        self.boot, self.seq, self.sent = 1, 0, 0
        self.last = None         # the last frame the Hub looked at
        self.run = None          # when the unbroken run of frames up to it began
        self.zone_run = None     # the same, since the areas last changed
        self.drowsy = False      # the computer slept, so the time has jumped and nothing has noticed yet

    @initialize(hour=st.sampled_from((1, 4, 9, 12, 21)))
    def begin(self, hour):
        self.now = int(datetime(2026, 11, 2, hour, 58).timestamp() * 1000)
        self.state = GatewayState("gw", "gateway", zones=ROOM, settings=self.values)
        self.state.connection(True, self.now)

    @property
    def fresh(self):
        return self.last is not None and abs(self.now - self.last) <= FRAME_EXPIRY_MS

    def take(self, notes):
        for kind, detail in notes:
            if kind == "routine.raised":
                assert detail["what"] in ("dnd", "silent", "service") or self.fresh, f"claimed {detail['what']} with no frames"
            if kind == "gateway.updated":
                assert detail["version_after"] is not None, "an update to no known version"

    def send(self, packet):
        self.sent += 1
        self.take(self.state.packet({"gateway_boot_id": self.boot, "gateway_seq": self.seq, "gateway_uptime_ms": 1000, **packet}, self.now))

    def frame(self, where, z, boot=None):
        self.seq += 1
        if self.values["privacy"]["paused"]:
            self.run = self.zone_run = self.last = None
        else:
            if not self.fresh:
                self.run = self.zone_run = self.now
            self.zone_run = self.zone_run or self.now
            self.last = self.now
        targets = [at(track, spot, z=z) for track, spot in where.items()]
        self.send({"kind": p.TARGETS, "source": "live_radar", "seq": self.seq & 0xFFFF, "frame": self.seq, "targets": targets})

    @precondition(lambda self: self.state.connected)
    @rule(where=MOVES, z=HEIGHT_NOW, count=st.integers(1, 60), step=STEPS)
    def frames(self, where, z, count, step):
        for _ in range(count):
            self.now += step
            self.frame(where, z)
        self.drowsy = False

    @precondition(lambda self: self.state.connected)
    @rule(where=MOVES, z=HEIGHT_NOW)
    def a_long_steady_look(self, where, z):
        for _ in range(350):
            self.now += 1900
            self.frame(where, z)
        self.drowsy = False

    @precondition(lambda self: self.state.connected)
    @rule(minutes=st.integers(1, 3))
    def up_in_the_night(self, minutes):
        for _ in range(350):
            self.now += 1900
            self.frame({1: (0, 3)}, 0)
        for _ in range(minutes * 30):
            self.now += 1900
            self.frame({1: (-3, 5)}, 0)
        self.take(self.state.tick(self.now))
        self.drowsy = False

    @rule(seconds=st.integers(1, 40))
    def silence(self, seconds):
        for _ in range(seconds):
            self.now += 1000
            self.take(self.state.tick(self.now))
        self.drowsy = False

    @rule(ms=st.integers(3000, 7_200_000))
    def the_computer_sleeps(self, ms):
        self.now += ms
        self.drowsy = True

    @rule(ms=st.integers(FRAME_EXPIRY_MS + 1, 7_200_000))
    def the_clock_is_put_back(self, ms):
        self.now -= ms
        self.drowsy = True

    @rule()
    def tick(self):
        self.take(self.state.tick(self.now))
        self.drowsy = False

    @rule()
    def the_link_drops(self):
        self.take(self.state.connection(False, self.now, "No data for 4 s"))
        self.run = self.zone_run = self.last = None
        self.drowsy = False

    @precondition(lambda self: not self.state.connected)
    @rule()
    def the_link_returns(self):
        self.take(self.state.connection(True, self.now))

    @precondition(lambda self: self.state.connected)
    @rule(first=st.sampled_from(("hello", "frame")), where=MOVES)
    def the_gateway_restarts(self, first, where):
        self.boot += 1
        self.seq = 0
        self.run = self.zone_run = self.last = None
        if first == "frame":
            self.frame(where, 0)
        else:
            self.send({"kind": p.HELLO})
        self.drowsy = False

    @precondition(lambda self: self.state.connected and self.seq)
    @rule(behind=st.integers(0, 3))
    def an_old_packet(self, behind):
        self.send({"kind": p.TARGETS, "gateway_seq": self.seq - behind, "source": "live_radar", "seq": 0, "frame": 0, "targets": [at(1, (0, 3))]})

    @precondition(lambda self: self.state.connected)
    @rule()
    def a_bad_packet(self):
        self.send({"kind": p.TARGETS, "invalid": "Short targets header"})

    @precondition(lambda self: self.state.connected)
    @rule(packet=st.sampled_from((p.envelope(p.GATEWAY_STATUS, p.HEALTH.pack(1, 2, 3, 4, 5)), p.envelope(p.LIGHT_ACK, b"\x01\x00\x01"), p.envelope(77, b"new"),
                                  p.envelope(p.BLE_DIAGNOSTICS, p.BLE_DIAG.pack(1, 0, 2, 0, 247, 0, 1, 1, 9, 0, 0, 0, 0, 0)),
                                  p.envelope(p.BLE_DIAGNOSTICS, p.BLE_DIAG.pack(1, 0, 1, 0, 247, 0, 1, 2, 9, 0, 0, 0, 0, 0)),
                                  p.envelope(p.NODE_STATUS, p.STATUS.pack(1, 0, 17, 1000, 294, 0, 0, 2, 500000, 0, 16)),
                                  p.envelope(p.GATEWAY_INFO, p.encode_gateway_info((0, 2, 1), confirmed=True)), p.envelope(p.GATEWAY_INFO, p.encode_gateway_info((0, 2, 2), confirmed=False)))))
    def another_packet(self, packet):
        self.seq += 1
        self.send({**p.decode(packet), "gateway_boot_id": self.boot, "gateway_seq": self.seq})

    @rule(layout=st.sampled_from(LAYOUTS))
    def the_layout_changes(self, layout):
        self.take(self.state.new_layout(layout, self.now))
        self.zone_run = None

    @rule(paused=st.booleans())
    def sensing_is_paused(self, paused):
        self.values["privacy"]["paused"] = paused

    @rule(on=st.booleans())
    def do_not_disturb(self, on):
        self.values["guest"]["do_not_disturb"] = on

    @invariant()
    def the_truth(self):
        if self.state is None:
            return
        snapshot = self.state.snapshot(self.now)
        json.dumps(snapshot)
        room = snapshot["occupancy"]["state"]
        for zone in snapshot["zones"]:
            assert zone["state"] in (UNKNOWN, OCCUPIED, EMPTY)
            if not self.fresh:
                assert zone["state"] == UNKNOWN, f"{zone['id']} {zone['state']} without fresh frames"
            if zone["state"] == EMPTY:
                assert self.zone_run is not None and self.now - self.zone_run >= EMPTY_MS, f"{zone['id']} empty after {self.now - (self.zone_run or self.now)} ms of looking"
        if not self.fresh:
            assert room == "unknown", f"{room} without fresh frames"
        if self.drowsy:
            return
        if not self.fresh:
            # Only a concern staff were already told of outlasts a gap in frames (sixth review: a Wi-Fi blip ended the
            # siren with someone still on the floor); nothing new is raised without frames
            # a concern about someone down is kept, and comes to its alert, without frames (review of 11/23, B-003, B-004)
            # a rest-rule concern (the night rule) has no floor or abrupt in its snapshot (review of 3db1049)
            # and a question about someone who went down suddenly in a bed or sofa area (B-022)
            assert (snapshot["care"] is None or snapshot["care"]["stage"] == "alert" or snapshot["care"].get("floor")
                    or snapshot["care"].get("abrupt") or snapshot["care"].get("rule") in ("sudden", "night")), "a concern without fresh frames"
            assert not self.state.routines.open.keys() - {"dnd", "morning", "silent", "service"}, "a routine open without fresh frames"
        if room == "vacant":
            assert self.run is not None and self.now - self.run >= VACANT_MS, f"vacant after {self.now - (self.run or self.now)} ms of looking"

    @invariant()
    def every_packet_is_counted(self):
        if self.state is not None:
            state = self.state
            assert state.packets + state.duplicates + state.out_of_order + state.invalid == self.sent


Pipeline.TestCase.settings = settings(RUN_SETTINGS, stateful_step_count=30)


class PipelineFound(unittest.TestCase):
    """The two shortest cases review 10 found (B-155), run as they were: frames in the bathroom at 01:58, then
    the link down with a second either side."""

    def run_steps(self, steps):
        machine = Pipeline()
        machine.begin(hour=1)
        for step in steps:
            step(machine)
            machine.every_packet_is_counted()
            machine.the_truth()

    def test_quiet_for_a_second_then_the_link_drops(self):
        self.run_steps([lambda m: m.a_long_steady_look(where={1: (2.5, 3.4)}, z=0), lambda m: m.silence(seconds=1),
                        lambda m: m.the_link_drops()])

    def test_a_question_about_someone_up_at_night_is_kept_through_the_gap(self):
        """The night question kept through a gap by design (rest.py, ninth review): the property had left it out."""
        self.run_steps([lambda m: m.up_in_the_night(minutes=1), lambda m: m.a_long_steady_look(where={1: (0, 3)}, z=0),
                        lambda m: m.the_link_drops()])

    def test_the_link_drops_then_a_second_passes(self):
        self.run_steps([lambda m: m.a_long_steady_look(where={1: (2.5, 3.4)}, z=0), lambda m: m.the_link_drops(),
                        lambda m: m.silence(seconds=1)])
PipelineRuns = Pipeline.TestCase


class HubCounts(unittest.TestCase):
    """A packet that was dropped must not be counted as a frame anywhere else."""

    @staticmethod
    def hub(folder):
        hub = Hub(Config(Path(folder)))
        hub.timeline = Timeline(Path(folder, "hub.db"))
        hub.states["gw"] = GatewayState("gw", "gateway", zones=ROOM, settings=hub.settings)
        hub.on_connection("gw", True, t_ms=START_MS)
        return hub

    @given(WIRE)
    def test_whatever_gets_through_is_kept_and_shown_without_trouble(self, wire):
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder)
            for i, message in enumerate(p.StreamDecoder().feed(wire)):
                hub.on_packet("gw", message, t_ms=START_MS + i * 100)
            json.dumps(hub.snapshot())
            hub.insights.flush()
            hub.timeline.close()
            hub.recorder.close()

    @given(st.lists(st.sampled_from(("good", "duplicate", "late", "invalid")), max_size=25))
    def test_only_frames_taken_in_reach_the_days_totals(self, sends):
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder)
            seq, taken = 10, 0
            for i, send in enumerate(["good", *sends]):
                base = {"kind": p.TARGETS, "gateway_boot_id": 1, "gateway_uptime_ms": 1, "source": "live_radar", "seq": 0, "frame": i, "targets": [at(1, (0, 3))]}
                if send == "good":
                    seq += 1
                    taken += 1
                packet = {"good": {**base, "gateway_seq": seq}, "duplicate": {**base, "gateway_seq": seq}, "late": {**base, "gateway_seq": seq - 2},
                          "invalid": {k: base[k] for k in ("kind", "gateway_boot_id", "gateway_uptime_ms")} | {"gateway_seq": seq, "invalid": "Short targets header"}}[send]
                hub.on_packet("gw", packet, t_ms=START_MS + i * 100)
            hub.timeline.close()
            hub.recorder.close()
            frames = hub.insights.today["frames"] if hub.insights.today else 0
            self.assertEqual(frames, taken)


if __name__ == "__main__":
    unittest.main()
