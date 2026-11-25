"""Review 12: a room with its own board takes nothing before that board says it is it (B-028, B-062), Wi-Fi
changes check the board kept for the room (B-064), and the edges of B-038, B-044 and B-099."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import hub as H
from s2i_hub import protocol
from s2i_hub.rooms import DEFAULT_RADAR, Rooms
from s2i_hub.state import GatewayState
from tests.test_notes_isolated import hub_in


def packet(kind, seq, **fields):
    return {"kind": kind, "gateway_boot_id": 7, "gateway_seq": seq, "gateway_uptime_ms": 1000, **fields}


def info(seq, version="0.3.21"):
    return packet(protocol.GATEWAY_INFO, seq, version=version, confirmed=True, build_id="aa" * 8)


def identity(seq, serial):
    return packet(protocol.IDENTITY, seq, serial=serial, nodes={}, ble=None)


class Room(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.hub = hub_in(self.folder.name)
        self.addCleanup(self.hub.recorder.close)
        from s2i_hub.store import Timeline
        self.hub.timeline = Timeline(Path(self.folder.name) / "hub.db")
        self.addCleanup(self.hub.timeline.db.close)
        self.state = GatewayState("gw-1", "gateway", "x", [], self.hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
        self.hub.states["gw-1"] = self.state
        self.sent, self.refused = [], []
        self.hub.sources["gw-1"] = SimpleNamespace(send=lambda kind, payload=b"": self.sent.append(kind) or True,
                                                   refuse=self.refused.append, searching=False, host="192.168.1.20")
        self.hub.on_connection("gw-1", True)

    def own(self, serial):
        board, _ = self.hub.boards.gateway_report(serial, {}, 0)
        self.hub.boards.claim("gw-1", board["id"])

    def kinds(self):
        return [e["kind"] for e in self.hub.timeline.list("gw-1")]


class BoundRoom(Room):
    def test_a_late_identity_of_another_board_leaves_nothing_in_this_room(self):
        """B-028, B-062: GW-B's INFO came, its IDENTITY after 10 s, and its version and History were this room's."""
        self.own("GW-A")
        self.state.connected_ms -= 11_000   # the wait is over
        self.hub.on_packet("gw-1", info(1))
        self.hub.on_packet("gw-1", packet(99, 2, unknown=True))
        self.assertIsNone(self.state.version, "nothing taken while the room's own board has not said it is it")
        self.hub.on_packet("gw-1", identity(3, "GW-B"))
        self.assertTrue(self.refused, "let go")
        self.assertIsNone(self.state.version)
        self.assertNotIn("gateway.version", self.kinds())
        self.assertIn("gateway.skipped", self.kinds())

    def test_its_own_board_is_taken_with_all_it_sent(self):
        self.own("GW-A")
        self.state.connected_ms -= 11_000
        self.hub.on_packet("gw-1", info(1))
        self.hub.on_packet("gw-1", identity(2, "GW-A"))
        self.assertEqual(self.state.version, "0.3.21")
        self.assertFalse(self.refused)


class Handshake(Room):
    def test_its_version_is_not_pushed_out_by_frames(self):
        """Review 12: 64 frames pushed the INFO out of the held packets, and the link never had its version."""
        self.hub.on_packet("gw-1", info(1))
        for seq in range(2, 80):
            self.hub.on_packet("gw-1", packet(99, seq, unknown=True))
        self.hub.on_packet("gw-1", identity(80, "GW-A"))
        self.assertEqual(self.state.version, "0.3.21")

    def test_an_info_that_never_came_is_asked_for_again(self):
        self.hub.on_packet("gw-1", packet(99, 1, unknown=True))
        self.hub.on_packet("gw-1", identity(2, "GW-A"))
        self.assertIn(protocol.INFO_REQUEST, self.sent)


class WifiBoard(Room):
    def test_the_rooms_kept_board_is_checked_with_no_identity_yet(self):
        """B-064: after a restart, with no IDENTITY yet, a Wi-Fi network was taken off whichever board was plugged in."""
        from fastapi import HTTPException
        from s2i_hub import api
        from s2i_hub.gateway_wifi import GatewayWifi, Network, PracticeShell

        class SaysWhich(PracticeShell):
            def run(self, command, answer_s=None, until=None):
                if command == "s2i diagnostics":
                    return "Device=GW-B type=s2i-gateway version=0.3.21\r\nuart:~$ "
                return super().run(command, answer_s, until)
        self.own("GW-A")
        self.hub.on_connection("gw-1", False)
        shell = SaysWhich([Network("Home", "WPA2-PSK", "a-password"), Network("Phone", "WPA2-PSK", "b-password")])
        self.hub.wifi = GatewayWifi(lambda: shell)
        app = api.create_app(self.hub)
        forget = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/api/wifi/{gateway}/forget")
        with mock.patch.object(api.gateway_wifi, "computer_network", lambda: None):
            with self.assertRaises(HTTPException) as refused:
                asyncio.run(forget(gateway="gw-1", choice=api.WifiChoice(ssid="Phone")))
        self.assertEqual(refused.exception.status_code, 409)
        self.assertEqual(len(shell.networks), 2, "nothing written")

    def test_a_link_on_another_board_than_the_rooms_is_refused(self):
        from fastapi import HTTPException
        from s2i_hub import api
        self.own("GW-A")
        self.hub.gateway_boards["gw-1"] = "gateway:GW-B"
        app = api.create_app(self.hub)
        forget = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/api/wifi/{gateway}/forget")
        with self.assertRaises(HTTPException) as refused:
            asyncio.run(forget(gateway="gw-1", choice=api.WifiChoice(ssid="Phone")))
        self.assertIn("not the one this room keeps", str(refused.exception.detail))


class OtherRoomsTrack(Room):
    def test_another_rooms_adoption_does_not_move_the_person_rehearsing(self):
        """B-038: care.adopted (1 to 2) in another room made track 2 the person rehearsing here."""
        other = GatewayState("gw-2", "gateway", "y", [], self.hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
        self.hub.states["gw-2"] = other
        self.hub.drill = mock.Mock(running=True, kind="fall", started_ms=900_000, _spot=lambda: (1.0, 1.0))
        self.hub.drill_gateway, self.hub.drill_spot, self.hub.drill_person = "gw-1", (1.0, 1.0), 1
        with mock.patch.object(self.hub, "_record", lambda *args: None):
            self.hub._notes(other, [("care.adopted", {"track": 2, "was": 1, "floor": True, "x": 3.0, "y": 3.0, "still_s": 5})], 1_000_000)
        self.assertEqual(self.hub.drill_person, 1)


class KeptCopy(unittest.TestCase):
    def test_a_copy_that_cannot_be_moved_is_left_where_it_is(self):
        """B-044: moving the only copy of the -wal as it was failed, and it was then deleted."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "hub.db"
            path.write_bytes(b"SQLite format 3\x00" + bytes(4080))
            wal = Path(folder) / "hub.db-wal"
            wal.write_bytes(b"")                       # as opening left it
            copy = Path(folder) / ("hub.db-wal" + H.BEFORE_OPEN)
            copy.write_bytes(b"what it held" * 100)    # as it was before
            real = os.replace

            def copy_held(source, target):
                if str(source).endswith(H.BEFORE_OPEN):
                    raise PermissionError(13, "in use")
                return real(source, target)
            with mock.patch("s2i_hub.hub.os.replace", copy_held), mock.patch("sys.stderr"):
                H.set_aside(path, {"-wal": copy})
            self.assertEqual(copy.read_bytes(), b"what it held" * 100, "left where it was, not deleted")


class NullStrips(unittest.TestCase):
    def test_lights_null_is_no_strips(self):
        """Review 12: lights written as null stayed None, and the strip drill could not start."""
        with tempfile.TemporaryDirectory() as folder:
            rooms = Rooms(Path(folder))
            rooms.save_shape({"outline": [[0, 0], [4, 0], [4, 3], [0, 3]], "radar": {**DEFAULT_RADAR, "height": 1.7}})
            shape_path = Path(folder) / "default" / "shape.json"
            shape = json.loads(shape_path.read_text(encoding="utf-8"))
            shape["lights"] = None
            shape_path.write_text(json.dumps(shape), encoding="utf-8")
            with mock.patch("sys.stderr"):
                self.assertEqual(Rooms(Path(folder)).shape["lights"], [])


class PrivateAreas(unittest.TestCase):
    def test_someone_in_an_area_not_agreed_to_is_not_recorded(self):
        """B-106: the raw records kept whoever was in the bed area with nights not agreed, 90 days, shown on replay."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            bed = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -1, "y0": 2, "x1": 1, "y1": 4}
            state = GatewayState("gw-1", "gateway", "x", [bed], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
            hub.settings.values["routines"]["night_on"] = False
            frame = {"kind": protocol.TARGETS, "targets": [{"id": 1, "x_mm": 0, "y_mm": 3000}, {"id": 2, "x_mm": 2500, "y_mm": 1000}],
                     "motions": [{"track": 1}, {"track": 2}]}
            kept = hub._recordable(state, frame)
            self.assertEqual([t["id"] for t in kept["targets"]], [2])
            self.assertEqual([m["track"] for m in kept["motions"]], [2])
            points = hub._recordable(state, {"kind": protocol.POINTS, "points": [[0, 3000, 0, 0, 10], [2500, 1000, 0, 0, 10]]})
            self.assertEqual(points["points"], [[2500, 1000, 0, 0, 10]])
            hub.settings.values["routines"]["night_on"] = True   # agreed: kept as it came
            self.assertEqual(len(hub._recordable(state, frame)["targets"]), 2)

    BED = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -1, "y0": 2, "x1": 1, "y1": 4}
    FRAME = {"kind": protocol.TARGETS, "targets": [{"id": 1, "x_mm": 0, "y_mm": 3000}, {"id": 2, "x_mm": 2500, "y_mm": 1000}],
             "motions": [{"track": 1}, {"track": 2}]}

    def given(self, hub, state, packet, t_ms=1_000):
        """The tracks GatewayState is given of one packet, as the Hub hands it on."""
        given = mock.Mock(return_value=[])
        with mock.patch.object(state, "packet", given), mock.patch.object(hub, "node_ok", lambda *a: True), \
                mock.patch.object(hub, "_keep_packet", mock.Mock()):
            hub.on_packet(state.id, json.loads(json.dumps(packet)), t_ms=t_ms)
        return [t["id"] for t in given.call_args.args[0]["targets"]]

    def replaying(self, hub, zones):
        state = GatewayState("replay", "replay", "x", zones, hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
        hub.states[state.id] = state
        return state

    def test_what_is_recorded_now_says_it_kept_to_what_was_agreed(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = GatewayState("gw-1", "gateway", "x", [], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
            self.assertEqual(hub._recordable(state, self.FRAME)[H.KEPT_PRIVATE], 1)
            self.assertNotIn(H.KEPT_PRIVATE, hub._recordable(state, {"kind": protocol.GATEWAY_INFO}))

    def test_a_recording_kept_to_what_was_agreed_is_replayed_by_the_areas_and_agreement_now(self):
        """B-157: a line this Hub wrote, filtered again by the room's areas and what is agreed now."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            hub.settings.values["routines"]["night_on"] = False
            state = self.replaying(hub, [self.BED])
            self.assertEqual(self.given(hub, state, {**self.FRAME, H.KEPT_PRIVATE: 1}), [2])
            hub.settings.values["routines"]["night_on"] = True
            self.assertEqual(self.given(hub, state, {**self.FRAME, H.KEPT_PRIVATE: 1}), [1, 2])
            self.assertFalse(hub.replay_hidden)

    def test_a_raw_recording_is_replayed_without_its_people_whatever_the_room_now(self):
        """Review of P3K: written raw, with areas since taken away: kept to the room's areas now, someone in a bed drawn
        then and gone now was shown. Its people are left out, whatever the room's areas now; the room live, never."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            hub.settings.values["routines"]["night_on"] = False
            for zones in ([], [self.BED]):
                hub.replay_hidden = False
                self.assertEqual(self.given(hub, self.replaying(hub, zones), self.FRAME), [], zones)
                self.assertTrue(hub.replay_hidden)
            live = GatewayState("gw-1", "gateway", "x", [self.BED], hub.settings.values, {**DEFAULT_RADAR, "height": 1.63})
            hub.states[live.id] = live
            self.assertEqual(self.given(hub, live, self.FRAME), [1, 2], "the room live, everyone")
            points = {"kind": protocol.POINTS, "points": [[0, 3000, 0, 0, 10]]}
            with mock.patch.object(hub.states["replay"], "packet", mock.Mock(return_value=[])) as given:
                hub.on_packet("replay", points, t_ms=2_000)
            self.assertEqual(given.call_args.args[0]["points"], [])

    def test_a_raw_recording_is_replayed_whole_only_with_nothing_withheld(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            hub.settings.values["routines"].update(night_on=True, bathroom_on=True)
            self.assertEqual(self.given(hub, self.replaying(hub, []), self.FRAME), [1, 2])
            self.assertFalse(hub.replay_hidden)

    def test_a_rehearsal_concern_moved_over_new_numbers_stays_the_rehearsals(self):
        """Review of P3N: the radar's numbers started again under a rehearsal's question; moved silently to a key no
        track has, it went on to staff as a real alert. Told as care.adopted, whose it is moves with it."""
        from s2i_hub.care import concern_key
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            room.run(55_000, [{"id": 1, **ON_FLOOR}], 0, step=200)
            asked = next(d for _, kind, d in room.notes if kind == "care.check")
            hub.concern_owner[room.state.id] = {concern_key(asked): True}   # the rehearsal's
            room.state._new_tracks()
            moved = room.state.tick(56_000)
            adopted = [d for kind, d in moved if kind == "care.adopted"]
            self.assertEqual([d["was"] for d in adopted], [1])
            for detail in adopted:
                hub._judge_rehearsal(room.state, "care.adopted", detail, 56_000)
            alert = {**asked, "track": adopted[0]["track"]}
            self.assertTrue(hub._judge_rehearsal(room.state, "care.alert", alert, 120_000), "still the rehearsal's")

    def test_a_rehearsal_stopped_before_its_question_after_new_numbers_stays_the_rehearsals(self):
        """Review of P3O: the person rehearsing down 15 s, new numbers, the rehearsal stopped at 16.8 s: the question at
        40 s and the alert went to staff as real. Whose it is, is decided as it moves, by their own track."""
        from types import SimpleNamespace
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            spot = (ON_FLOOR["x_mm"] / 1000, ON_FLOOR["y_mm"] / 1000)
            hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=-1, _spot=lambda: spot)
            hub.drill_gateway, hub.drill_person = room.state.id, 1
            room.run(15_000, [{"id": 1, **ON_FLOOR}], 0, step=200)
            hub.drill_who = getattr(room.state.care.watches[1], "person", None)   # as start_drill knows them
            room.state._new_tracks()
            moved = [d for kind, d in room.state.tick(15_000) if kind == "care.adopted"]
            for detail in moved:
                hub._judge_rehearsal(room.state, "care.adopted", detail, 15_000)
            hub.drill.running = False   # stopped before anything was asked
            hub._forget_owners(room.state)
            asked = {**moved[0]}
            self.assertTrue(hub._judge_rehearsal(room.state, "care.check", asked, 40_000), "still the rehearsal's")
            self.assertTrue(hub._judge_rehearsal(room.state, "care.alert", asked, 120_000))

    def test_down_before_the_rehearsal_began_stays_real_over_new_numbers(self):
        """Review of P3P: down from 0 s, the rehearsal begun at 10 s, new numbers at 15 s, the rehearsal stopped: judged
        by the time it moved, the question and the alert went to staff as the rehearsal's."""
        from types import SimpleNamespace
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            spot = (ON_FLOOR["x_mm"] / 1000, ON_FLOOR["y_mm"] / 1000)
            hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=10_000, _spot=lambda: spot)
            hub.drill_gateway, hub.drill_person = room.state.id, 1
            room.run(15_000, [{"id": 1, **ON_FLOOR}], 0, step=200)
            room.state._new_tracks()
            moved = [d for kind, d in room.state.tick(15_000) if kind == "care.adopted"]
            self.assertTrue(moved, "the concern moved")
            for detail in moved:
                hub._judge_rehearsal(room.state, "care.adopted", detail, 15_000)
            hub.drill.running = False
            hub._forget_owners(room.state)
            asked = {**moved[0]}
            self.assertFalse(hub._judge_rehearsal(room.state, "care.check", asked, 40_000), "real: down before it began")
            self.assertFalse(hub._judge_rehearsal(room.state, "care.alert", asked, 120_000))
            self.assertLess(moved[0]["began_ms"], 10_000, "it says it began before the rehearsal")

    def test_looked_at_and_still_down_stays_real_over_a_rehearsal_and_new_numbers(self):
        """Review of P3Q: down from 1 s, alerted, looked at at 125 s and still down; a rehearsal begun at 129 s, new
        numbers at 135 s: the concern moved said it began at 425 s (when it would be asked about again), and the alarm
        after went out as the rehearsal's."""
        from types import SimpleNamespace
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            t = room.run(125_000, [{"id": 1, **ON_FLOOR}], 0, step=200)
            self.assertIn("care.alert", [kind for _, kind, _ in room.notes])
            room.state.care.acknowledge("acknowledged", t_ms=t)
            t = room.run(129_000, [{"id": 1, **ON_FLOOR}], t, step=200)
            spot = (ON_FLOOR["x_mm"] / 1000, ON_FLOOR["y_mm"] / 1000)
            hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=t, _spot=lambda: spot)
            hub.drill_gateway, hub.drill_person = room.state.id, 1
            t = room.run(135_000, [{"id": 1, **ON_FLOOR}], t, step=200)
            room.state._new_tracks()
            moved = [d for kind, d in room.state.tick(t) if kind == "care.adopted"]
            self.assertTrue(moved, "the concern moved")
            for detail in moved:
                hub._judge_rehearsal(room.state, "care.adopted", detail, t)
            self.assertFalse(hub._judge_rehearsal(room.state, "care.alert", {**moved[0]}, 545_000), "real: down since 1 s")
            self.assertLess(moved[0]["began_ms"], 129_000)

    def test_looked_at_and_still_down_is_real_when_asked_again_in_a_rehearsal(self):
        """The same without new numbers: asked again after someone looked, by how long until that question it began
        after the rehearsal, and went out as the rehearsal's."""
        from types import SimpleNamespace
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            t = room.run(125_000, [{"id": 1, **ON_FLOOR}], 0, step=200)
            room.state.care.acknowledge("acknowledged", t_ms=t)
            spot = (ON_FLOOR["x_mm"] / 1000, ON_FLOOR["y_mm"] / 1000)
            hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=129_000, _spot=lambda: spot)
            hub.drill_gateway, hub.drill_person = room.state.id, 1
            before = len(room.notes)
            room.run(t + 400_000, [{"id": 1, **ON_FLOOR}], t, step=1000)
            again = [(at, kind, d) for at, kind, d in room.notes[before:] if kind in ("care.check", "care.alert")]
            self.assertTrue(again, "asked about again")
            for at, kind, detail in again:
                self.assertFalse(hub._judge_rehearsal(room.state, kind, detail, at), kind)

    def test_found_again_under_a_new_track_before_its_question_it_stays_the_rehearsals(self):
        """Review of P3R: the rehearsal on, the person rehearsing down 15 s, new numbers (1 -> a spare key, judged the
        rehearsal's there), found again as track 3 where they were, nothing yet asked; the rehearsal stopped: the
        question and alert under 3 went to staff as real, the owner left under the spare key."""
        from types import SimpleNamespace
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            spot = (ON_FLOOR["x_mm"] / 1000, ON_FLOOR["y_mm"] / 1000)
            hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=-1, _spot=lambda: spot)
            hub.drill_gateway, hub.drill_person = room.state.id, 1
            room.notes = []
            t = room.run(15_000, [{"id": 1, **ON_FLOOR}], 0, step=200)
            hub.drill_who = getattr(room.state.care.watches[1], "person", None)   # as start_drill knows them
            room.state._new_tracks()
            room.notes += [(t, kind, d) for kind, d in room.state.tick(t)]
            for _, kind, detail in room.notes:
                hub._judge_rehearsal(room.state, kind, detail, t)
            room.notes = []
            t = room.run(t + 1_000, [{"id": 3, **ON_FLOOR}], t, step=200)
            self.assertIn(3, room.state.care.watches, "found again as 3")
            hub.drill.running = False   # stopped before anything was asked
            hub._forget_owners(room.state)
            t = room.run(t + 120_000, [{"id": 3, **ON_FLOOR}], t, step=1000)
            asked = [(at, kind, d) for at, kind, d in room.notes if kind in ("care.check", "care.alert")]
            self.assertEqual([(kind, d["track"]) for _, kind, d in asked], [("care.check", 3), ("care.alert", 3)])
            for at, kind, detail in asked:
                self.assertTrue(hub._judge_rehearsal(room.state, kind, detail, at), f"{kind} still the rehearsal's")

    def test_the_person_rehearsing_lost_and_found_before_the_question_is_still_them(self):
        """The same without new numbers: their track lost while down and found again as another, nothing asked yet
        (no care.adopted then), the question under the new track was taken for someone else's: real."""
        from types import SimpleNamespace
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            standing = {**ON_FLOOR, "z_mm": -170}   # where they will lie, standing, as they begin the rehearsal
            room.run(3_000, [{"id": 1, **standing}], 0, step=200)
            spot = (ON_FLOOR["x_mm"] / 1000, ON_FLOOR["y_mm"] / 1000)
            hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=-1, _spot=lambda: spot)
            hub.drill_gateway, hub.drill_person = room.state.id, 1
            hub.drill_who = getattr(room.state.care.watches[1], "person", None)   # as start_drill keeps it
            t = room.run(13_000, [{"id": 1, **ON_FLOOR}], 3_000, step=200)
            t = room.run(t + 2_000, [], t, step=200)   # lost
            room.notes = []
            t = room.run(t + 60_000, [{"id": 4, **ON_FLOOR}], t, step=1000)
            asked = [(at, kind, d) for at, kind, d in room.notes if kind == "care.check"]
            self.assertTrue(asked and asked[0][2]["track"] == 4, room.notes)
            self.assertTrue(hub._judge_rehearsal(room.state, "care.check", asked[0][2], asked[0][0]), "still them")

    def test_a_watch_made_afresh_for_the_same_track_is_the_same_persons(self):
        from tests.test_care_gaps import ON_FLOOR, Room
        room = Room()
        standing = {**ON_FLOOR, "z_mm": -170}
        room.run(2_000, [{"id": 1, **standing}], 0, step=200)
        first = room.state.care.watches[1]
        room.run(4_000, [{"id": 1, **standing}], 2_000, step=200)
        again = room.state.care.watches[1]
        self.assertIsNot(first, again, "made afresh while up")
        self.assertEqual(getattr(again, "person", None), getattr(first, "person", "x"))
        from s2i_hub.care import Watch
        other = Watch(2.0, 3.5, 6_000)
        self.assertEqual(other.person, other.id, "a new track's watch is another person's")
        self.assertNotEqual(other.person, again.person)

    def test_someone_else_given_their_old_track_number_is_not_the_person_rehearsing(self):
        """Review of P3S: A alone, standing, as the rehearsal began under track 1; the radar's numbers started again with
        nobody in view; B came to the same place as track 1 and stayed down: their question and alarm went to staff as
        the rehearsal's, by the number alone."""
        from types import SimpleNamespace
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            standing = {**ON_FLOOR, "z_mm": -170}
            t = room.run(3_000, [{"id": 1, **standing}], 0, step=200)
            spot = (ON_FLOOR["x_mm"] / 1000, ON_FLOOR["y_mm"] / 1000)
            hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=t, _spot=lambda: spot)
            hub.drill_gateway, hub.drill_person = room.state.id, 1
            hub.drill_who = getattr(room.state.care.watches[1], "person", None)
            room.state._new_tracks()
            t = room.run(11_000, [], t, step=200)
            t = room.run(20_000, [], t, step=200)
            room.notes = []
            t = room.run(t + 60_000, [{"id": 1, **ON_FLOOR}], t, step=1000)   # B, under A's old number
            asked = [(at, kind, d) for at, kind, d in room.notes if kind == "care.check"]
            self.assertTrue(asked and asked[0][2]["track"] == 1, room.notes)
            self.assertFalse(hub._judge_rehearsal(room.state, "care.check", asked[0][2], asked[0][0]), "B's is real")

    def test_found_again_by_a_track_seen_beside_them_it_is_nobody_known(self):
        """Review of P3S: A (1) down, not yet asked about, B (2) standing in view beside them; both lost; 2 back down
        where A was took A's watch, and with it who it was about: B's real fall went to staff as the rehearsal's."""
        from s2i_hub.care import CareWatch
        from s2i_hub.postures import FLOOR, STAND
        from tests.test_care_review import target
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        posture = {1: FLOOR, 2: STAND}
        for t in range(0, 5_000, 200):
            care.frame([target(1.0, 2.0, track=1), target(3.0, 3.5, track=2)], None, lambda _: False, t,
                       posture=lambda track: posture.get(track))
        a = care.watches[1]
        who, began = a.person, a.began_ms
        for t in range(5_000, 6_000, 200):
            care.frame([], None, lambda _: False, t, posture=lambda track: posture.get(track))
        posture[2] = FLOOR
        for t in range(6_000, 8_000, 200):
            care.frame([target(1.0, 2.05, track=2)], None, lambda _: False, t, posture=lambda track: posture.get(track))
        self.assertIs(care.watches.get(2), a, "the concern goes on, timers and all")
        self.assertEqual(a.began_ms, began)
        self.assertNotEqual(getattr(a, "person", who), who, "but who it is about is no longer known")
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            hub.drill_person, hub.drill_who = 1, who
            self.assertFalse(hub._theirs(care._detail(2, a)) if hasattr(hub, "_theirs") else True)

    def test_found_again_by_a_track_never_seen_beside_them_is_still_them(self):
        from s2i_hub.care import CareWatch
        from s2i_hub.postures import FLOOR
        from tests.test_care_review import target
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        for t in range(0, 5_000, 200):
            care.frame([target(1.0, 2.0, track=1)], None, lambda _: False, t, posture=lambda _: FLOOR)
        a = care.watches[1]
        who = getattr(a, "person", None)
        for t in range(5_000, 6_000, 200):
            care.frame([], None, lambda _: False, t, posture=lambda _: FLOOR)
        for t in range(6_000, 8_000, 200):
            care.frame([target(1.0, 2.05, track=2)], None, lambda _: False, t, posture=lambda _: FLOOR)
        self.assertIs(care.watches.get(2), a)
        self.assertEqual(getattr(a, "person", None), who)

    def test_found_again_by_a_track_never_seen_beside_them_stays_theirs(self):
        from types import SimpleNamespace
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            standing = {**ON_FLOOR, "z_mm": -170}
            t = room.run(2_000, [{"id": 1, **standing}], 0, step=200)
            spot = (ON_FLOOR["x_mm"] / 1000, ON_FLOOR["y_mm"] / 1000)
            hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=-1, _spot=lambda: spot)
            hub.drill_gateway, hub.drill_person = room.state.id, 1
            hub.drill_who = getattr(room.state.care.watches[1], "person", None)
            t = room.run(7_000, [{"id": 1, **ON_FLOOR}], t, step=200)
            t = room.run(8_000, [], t, step=200)
            room.notes = []
            t = room.run(t + 60_000, [{"id": 2, **ON_FLOOR}], t, step=1000)
            asked = [(at, kind, d) for at, kind, d in room.notes if kind == "care.check"]
            self.assertTrue(asked and asked[0][2]["track"] == 2, room.notes)
            self.assertTrue(hub._judge_rehearsal(room.state, "care.check", asked[0][2], asked[0][0]), "theirs")

    def test_nobody_known_as_the_rehearsal_began_makes_nothing_the_rehearsals(self):
        """Review of P3T: care off as the rehearsal began, so no watch, no one known; care on, new numbers, B under the
        old number 1, down: by the number, their alarm went to staff as the rehearsal's."""
        from types import SimpleNamespace
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            spot = (ON_FLOOR["x_mm"] / 1000, ON_FLOOR["y_mm"] / 1000)
            hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=-1, _spot=lambda: spot)
            hub.drill_gateway, hub.drill_person, hub.drill_who = room.state.id, 1, None
            t = room.run(60_000, [{"id": 1, **ON_FLOOR}], 0, step=1000)
            asked = [(at, kind, d) for at, kind, d in room.notes if kind == "care.check"]
            self.assertTrue(asked and asked[0][2]["track"] == 1, room.notes)
            self.assertFalse(hub._judge_rehearsal(room.state, "care.check", asked[0][2], asked[0][0]), "real")

    def test_someone_once_beside_them_found_again_however_late_is_nobody_known(self):
        """Review of P3T: A (1) down, B (2) beside them, then B alone a while and gone; B back down where A was 10.8 s
        after they were last seen together took A's watch and who it was about."""
        from s2i_hub.care import CareWatch
        from s2i_hub.postures import FLOOR, STAND
        from tests.test_care_review import target
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        posture = {1: FLOOR, 2: STAND, 3: FLOOR}
        at = lambda track: posture.get(track)
        for t in range(0, 5_000, 200):
            care.frame([target(1.0, 2.0, track=1), target(3.0, 3.5, track=2)], None, lambda _: False, t, posture=at)
        a = care.watches[1]
        who, began = a.person, a.began_ms
        for t in range(5_000, 14_000, 200):
            care.frame([target(3.0, 3.5, track=2)], None, lambda _: False, t, posture=at)   # B alone, A not seen
        for t in range(14_000, 16_000, 200):
            care.frame([], None, lambda _: False, t, posture=at)
        posture[2] = FLOOR
        for t in range(16_000, 18_000, 200):
            care.frame([target(1.0, 2.05, track=2)], None, lambda _: False, t, posture=at)
        self.assertIs(care.watches.get(2), a, "the concern goes on, timers and all")
        self.assertEqual(a.began_ms, began)
        self.assertNotEqual(getattr(a, "person", who), who, "who it is about is no longer known")

    def test_someone_once_beside_them_back_under_their_own_number_is_nobody_known(self):
        """Review of P3U: A (1) down, B (2) beside them; A lost, B alone a while and gone; a track back down where A was
        under A's own number 1 skipped the check, and B's real fall went to staff as the rehearsal's."""
        from s2i_hub.care import CareWatch
        from s2i_hub.postures import FLOOR, STAND
        from tests.test_care_review import target
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        posture = {1: FLOOR, 2: STAND}
        at = lambda track: posture.get(track)
        for t in range(0, 5_000, 200):
            care.frame([target(1.0, 2.0, track=1), target(3.0, 3.5, track=2)], None, lambda _: False, t, posture=at)
        a = care.watches[1]
        who, mine, began = a.person, a.id, a.began_ms
        for t in range(5_000, 9_000, 200):
            care.frame([target(3.0, 3.5, track=2)], None, lambda _: False, t, posture=at)
        for t in range(9_000, 11_000, 200):
            care.frame([], None, lambda _: False, t, posture=at)
        self.assertTrue(a.lost)
        for t in range(11_000, 13_000, 200):
            care.frame([target(1.0, 2.05, track=1)], None, lambda _: False, t, posture=at)
        self.assertIs(care.watches.get(1), a, "the concern goes on, timers and all")
        self.assertEqual(a.began_ms, began)
        self.assertNotEqual(a.person, who, "who it is about is no longer known")
        self.assertNotEqual(a.id, mine, "nor whose it was")

    def test_alone_and_back_under_their_own_number_they_are_still_them(self):
        from s2i_hub.care import CareWatch
        from s2i_hub.postures import FLOOR
        from tests.test_care_review import target
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        for t in range(0, 5_000, 200):
            care.frame([target(1.0, 2.0, track=1)], None, lambda _: False, t, posture=lambda _: FLOOR)
        a = care.watches[1]
        who, mine = a.person, a.id
        for t in range(5_000, 6_000, 200):
            care.frame([], None, lambda _: False, t, posture=lambda _: FLOOR)
        self.assertTrue(a.lost)
        for t in range(6_000, 7_000, 200):
            care.frame([target(1.0, 2.05, track=1)], None, lambda _: False, t, posture=lambda _: FLOOR)
        self.assertIs(care.watches.get(1), a)
        self.assertEqual((a.person, a.id), (who, mine))

    def test_back_after_a_jump_someone_once_beside_them_is_nobody_known(self):
        """The same for a concern left behind with a jump and taken back (_rejoin)."""
        from s2i_hub.care import CareWatch, Watch
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        kept = Watch(1.0, 2.0, 0)
        kept.floor, kept.lost = True, True
        who, mine = kept.person, kept.id
        care.crowded.add(who)
        care.watches[-1001] = kept
        care.spiked[1] = (-1001, 1_000)
        care.watches[1] = Watch(1.0, 2.0, 1_000)
        care._rejoin(1, 1.0, 2.0, 1_200)
        self.assertIs(care.watches.get(1), kept)
        self.assertNotEqual((kept.person, kept.id), (who, mine))
        self.assertFalse(kept.lost)

    def _found_as(self, frames):
        """A (1) down alone 5 s, then lost; the frames given; then a track 1 back where A was. A's watch after."""
        from s2i_hub.care import CareWatch
        from s2i_hub.postures import FLOOR
        from tests.test_care_review import target
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        for t in range(0, 5_000, 200):
            care.frame([target(1.0, 2.0, track=1)], None, lambda _: False, t, posture=lambda _: FLOOR)
        a = care.watches[1]
        who, mine, began = a.person, a.id, a.began_ms
        t = frames(care, 5_000)
        return care, a, who, mine, began

    def test_found_in_a_frame_with_someone_else_in_it_is_nobody_known(self):
        """Review of P3V: A alone and lost; found again in a frame with another track in it: who was in view beside
        whom was told only at the frame's end, and A's person went on."""
        from s2i_hub.postures import FLOOR
        from tests.test_care_review import target

        def frames(care, t):
            for t in range(t, t + 2_000, 200):
                care.frame([], None, lambda _: False, t, posture=lambda _: FLOOR)
            care.frame([target(1.0, 2.05, track=1), target(3.0, 3.5, track=2)], None, lambda _: False, t + 200,
                       posture=lambda _: FLOOR)
            return t + 200
        care, a, who, mine, began = self._found_as(frames)
        self.assertIs(care.watches.get(1), a)
        self.assertEqual(a.began_ms, began)
        self.assertNotEqual((a.person, a.id), (who, mine))

    def test_found_after_someone_else_was_seen_while_lost_is_nobody_known(self):
        from s2i_hub.postures import FLOOR
        from tests.test_care_review import target

        def frames(care, t):
            for t in range(t, t + 3_000, 200):   # someone else alone, far, while A is lost
                care.frame([target(3.0, 3.5, track=2)], None, lambda _: False, t, posture=lambda _: FLOOR)
            for t in range(t, t + 4_000, 200):
                care.frame([], None, lambda _: False, t, posture=lambda _: FLOOR)
            care.frame([target(1.0, 2.05, track=1)], None, lambda _: False, t + 200, posture=lambda _: FLOOR)
            return t + 200
        care, a, who, mine, began = self._found_as(frames)
        self.assertIs(care.watches.get(1), a)
        self.assertNotEqual((a.person, a.id), (who, mine))

    def test_found_after_the_frames_stopped_is_nobody_known(self):
        from s2i_hub.postures import FLOOR
        from tests.test_care_review import target

        def frames(care, t):
            care.no_data()
            care.frame([target(1.0, 2.05, track=1)], None, lambda _: False, t + 11_000, posture=lambda _: FLOOR)
            return t + 11_000
        care, a, who, mine, began = self._found_as(frames)
        self.assertIs(care.watches.get(1), a)
        self.assertNotEqual((a.person, a.id), (who, mine))

    def test_the_frames_stopped_in_a_rehearsal_nothing_new_is_its_own(self):
        """Review of P3V: no packets 29-40 s, the tick told of it; the question after went out as the rehearsal's."""
        from types import SimpleNamespace
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            spot = (ON_FLOOR["x_mm"] / 1000, ON_FLOOR["y_mm"] / 1000)
            room.run(1_000, [{"id": 1, **ON_FLOOR}], 0, step=200)
            hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=-1, _spot=lambda: spot)
            hub.drill_gateway, hub.drill_person = room.state.id, 1
            hub.drill_who = room.state.care.watches[1].person
            hub.drill_broken, hub.drill_gaps = False, room.state.care.gaps
            room.state.care.no_data()
            hub._drill_seen(room.state)
            self.assertTrue(hub.drill_broken)
            t = room.run(60_000, [{"id": 1, **ON_FLOOR}], 1_000, step=1000)
            asked = [(at, kind, d) for at, kind, d in room.notes if kind == "care.check"]
            self.assertTrue(asked, room.notes)
            self.assertFalse(hub._judge_rehearsal(room.state, "care.check", asked[0][2], asked[0][0]), "real")

    def test_someone_else_in_view_in_a_rehearsal_nothing_new_is_its_own(self):
        from types import SimpleNamespace
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            room.run(1_000, [{"id": 1, **ON_FLOOR}], 0, step=200)
            hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=-1, _spot=lambda: (0.1, 2.0))
            hub.drill_gateway, hub.drill_person = room.state.id, 1
            hub.drill_who = room.state.care.watches[1].person
            hub.drill_broken, hub.drill_gaps = False, room.state.care.gaps
            hub._drill_seen(room.state)
            self.assertFalse(hub.drill_broken, "only them")
            room.state.frame = {**room.state.frame, "targets": room.state.frame["targets"] + [{"id": 9, "x_mm": 3000, "y_mm": 3500}]}
            hub._drill_seen(room.state)
            self.assertTrue(hub.drill_broken, "someone else in view")

    def test_an_alarm_sent_as_the_rehearsals_found_again_as_nobody_known_is_sent_as_real_at_once(self):
        """Review of P3V: A's alarm sent as the rehearsal's at 139.8 s; found again as nobody known at 155 s, the first
        urgent word was the reminder at 439.8 s."""
        from types import SimpleNamespace
        from s2i_hub.care import ALERT, CareWatch
        from s2i_hub.hub import owner_key
        from s2i_hub.postures import FLOOR, STAND
        from tests.test_care_review import target
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        posture = {1: FLOOR, 2: STAND}
        at = lambda track: posture.get(track)
        for t in range(0, 130_000, 1000):
            care.frame([target(1.0, 2.0, track=1)], None, lambda _: False, t, posture=at)
            care.tick(t) if hasattr(care, "tick") else None
        a = care.watches[1]
        self.assertEqual(a.stage, ALERT)
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = SimpleNamespace(id="gw-x", care=care, frame=None)
            hub.concern_owner["gw-x"] = {owner_key(care._detail(1, a)): True}
            hub.alerted["gw-x"] = {owner_key(care._detail(1, a)): "rehearsal"}   # sent as the rehearsal's
            for t in range(130_000, 132_000, 200):
                care.frame([target(1.0, 2.0, track=1), target(3.0, 3.5, track=2)], None, lambda _: False, t, posture=at)
            for t in range(132_000, 134_000, 200):
                care.frame([], None, lambda _: False, t, posture=at)
            posture[2] = FLOOR
            care.frame([target(1.0, 2.05, track=1)], None, lambda _: False, 134_200, posture=at)
            self.assertTrue(a.was, "found again as nobody known")
            told = []
            with mock.patch.object(hub, "_notes", lambda st, notes, now: told.extend(notes)):
                hub._whose_lost(state, 134_200)
                hub._whose_lost(state, 135_200)
            self.assertEqual([kind for kind, _ in told], ["care.alert"], "told once, at once")
            self.assertFalse(hub._judge_rehearsal(state, "care.alert", told[0][1], 134_200), "as a real one")

    def _drilling(self, hub, room):
        from types import SimpleNamespace
        spot = (0.1, 2.0)
        hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=-1, _spot=lambda: spot)
        hub.drill_gateway, hub.drill_person = room.state.id, 1
        hub.drill_who = room.state.care.watches[1].person
        hub.drill_broken, hub.drill_gaps = False, room.state.care.gaps
        hub.drill_crowd = getattr(room.state.care, "crowd_frames", 0)
        hub.drill_others, hub.drill_frame = {}, None   # what P3W counted by, for the comparison on its code

    def test_a_second_track_the_people_filter_left_out_ends_the_rehearsals_say(self):
        """Review of P3W: B's track, standing elsewhere, never taken in by the people filter: the rehearsal never knew of
        them, and B's fall where A had lain went out as the rehearsal's."""
        from tests.test_care_gaps import ON_FLOOR, STANDING_FAR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            t = room.run(1_000, [{"id": 1, **ON_FLOOR}], 0, step=100)
            self._drilling(hub, room)
            for _ in range(10):
                t = room.run(t + 100, [{"id": 1, **ON_FLOOR}, {"id": 2, **STANDING_FAR}], t, step=100)
                hub._drill_seen(room.state)
            self.assertEqual([target["id"] for target in room.state.frame["targets"]], [1], "the filter left B out")
            self.assertTrue(hub.drill_broken, "the radar's own second track ends it")

    def test_one_frames_reflection_does_not_end_the_rehearsals_say(self):
        from tests.test_care_gaps import ON_FLOOR, STANDING_FAR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            t = room.run(1_000, [{"id": 1, **ON_FLOOR}], 0, step=100)
            self._drilling(hub, room)
            t = room.run(t + 100, [{"id": 1, **ON_FLOOR}, {"id": 2, **STANDING_FAR}], t, step=100)
            hub._drill_seen(room.state)
            for _ in range(5):
                t = room.run(t + 100, [{"id": 1, **ON_FLOOR}], t, step=100)
                hub._drill_seen(room.state)
            self.assertFalse(hub.drill_broken)

    def test_frames_stopping_seen_in_the_same_batch_as_new_numbers_is_a_break_either_way(self):
        """Review of P3W: the packet that came back after the frames stopped, with new numbers, judged the moved concern
        the rehearsal's; the same seen first by a tick judged it real."""
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            t = room.run(15_000, [{"id": 1, **ON_FLOOR}], 0, step=200)
            self._drilling(hub, room)
            judged = []

            def batch():
                room.state.care.no_data()
                room.state._new_tracks()
                return room.state.tick(t)
            with mock.patch.object(hub, "_notes", lambda st, notes, now: judged.extend(
                    (kind, hub._judge_rehearsal(st, kind, d, now)) for kind, d in notes)):
                hub._care_notes(room.state, batch, t)
            self.assertIn(("care.adopted", False), judged, "real, as when a tick saw it first")

    def test_new_numbers_alone_keep_the_rehearsals_say_for_what_it_had(self):
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            t = room.run(15_000, [{"id": 1, **ON_FLOOR}], 0, step=200)
            self._drilling(hub, room)
            judged = []

            def batch():
                room.state._new_tracks()
                return room.state.tick(t)
            with mock.patch.object(hub, "_notes", lambda st, notes, now: judged.extend(
                    (kind, hub._judge_rehearsal(st, kind, d, now)) for kind, d in notes)):
                hub._care_notes(room.state, batch, t)
            self.assertIn(("care.adopted", True), judged)

    def test_found_as_nobody_known_twice_the_real_alarm_is_sent_once(self):
        """Review of P3W: each new id sent another real alarm for the same concern."""
        from types import SimpleNamespace
        from s2i_hub.care import ALERT, CareWatch
        from s2i_hub.hub import owner_key
        from s2i_hub.postures import FLOOR, STAND
        from tests.test_care_review import target
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        posture = {1: FLOOR, 2: STAND}
        at = lambda track: posture.get(track)
        for t in range(0, 130_000, 1000):
            care.frame([target(1.0, 2.0, track=1)], None, lambda _: False, t, posture=at)
            care.tick(t)
        a = care.watches[1]
        self.assertEqual(a.stage, ALERT)
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = SimpleNamespace(id="gw-x", care=care, frame=None)
            hub.concern_owner["gw-x"] = {owner_key(care._detail(1, a)): True}
            hub.alerted["gw-x"] = {owner_key(care._detail(1, a)): "rehearsal"}
            told = []
            def noted(st, notes, now):
                told.extend(notes)
                for kind, d in notes:   # sent as real, as _notes keeps it
                    hub.alerted["gw-x"][owner_key(d)] = "real"
            with mock.patch.object(hub, "_notes", noted):
                t = 130_000
                for _ in range(2):   # beside someone, lost, found again where they were: twice
                    for t in range(t, t + 2_000, 200):
                        care.frame([target(1.0, 2.0, track=1), target(3.0, 3.5, track=2)], None, lambda _: False, t,
                                   posture=at)
                    for t in range(t, t + 2_000, 200):
                        care.frame([], None, lambda _: False, t, posture=at)
                    care.frame([target(1.0, 2.05, track=1)], None, lambda _: False, t + 200, posture=at)
                    hub._whose_lost(state, t + 200)
                    t += 400
            self.assertEqual(len(a.was), 2, "found again as nobody known twice")
            self.assertEqual([kind for kind, _ in told], ["care.alert"], "the real alarm sent once")

    def test_someone_only_the_radar_saw_beside_them_makes_them_nobody_known_found_again(self):
        """Review of P3X: asked about as the rehearsal's; then B's track only the radar gave, 140 frames, the people
        filter keeping A alone; A lost and a track back under 1: the same watch, id and person, and the alarm went out as
        the rehearsal's."""
        from s2i_hub.care import CareWatch
        from s2i_hub.postures import FLOOR
        from tests.test_care_review import target
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        for t in range(0, 5_000, 200):
            care.frame([target(1.0, 2.0, track=1)], None, lambda _: False, t, posture=lambda _: FLOOR, raw=1)
        a = care.watches[1]
        who, mine, began = a.person, a.id, a.began_ms
        for t in range(5_000, 8_000, 100):   # the radar gives two; we see one
            care.frame([target(1.0, 2.0, track=1)], None, lambda _: False, t, posture=lambda _: FLOOR, raw=2)
        for t in range(8_000, 9_000, 200):
            care.frame([], None, lambda _: False, t, posture=lambda _: FLOOR, raw=0)
        care.frame([target(1.0, 2.05, track=1)], None, lambda _: False, 9_200, posture=lambda _: FLOOR, raw=1)
        self.assertIs(care.watches.get(1), a)
        self.assertEqual(a.began_ms, began)
        self.assertNotEqual((a.person, a.id), (who, mine))

    def test_two_tracks_whose_numbers_keep_changing_end_the_rehearsals_say(self):
        """Review of P3X: a second track at one place, its number new every two frames: counted by number, never three."""
        from tests.test_care_gaps import ON_FLOOR, STANDING_FAR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            t = room.run(1_000, [{"id": 1, **ON_FLOOR}], 0, step=100)
            self._drilling(hub, room)
            for frame in range(12):
                t = room.run(t + 100, [{"id": 1, **ON_FLOOR}, {"id": 2 + frame // 2, **STANDING_FAR}], t, step=100)
                hub._drill_seen(room.state)
            self.assertTrue(hub.drill_broken)

    def test_the_radars_own_count_comes_before_our_own_tracker(self):
        """Review of P3X: with our own tracker on, the chip's tracks were replaced before they were counted."""
        from s2i_hub import protocol as P
        from tests.test_care_gaps import ON_FLOOR, Room
        room = Room()
        seen = []
        real = room.state._one
        room.state._one = lambda p, now: seen.append(p.get("raw_count")) or real(p, now)
        room.state.packet({"kind": P.TARGETS, "gateway_boot_id": 1, "gateway_seq": 1, "gateway_uptime_ms": 1000,
                           "source": "live_radar", "seq": 1, "frame": 1,
                           "targets": [{"id": 7, **ON_FLOOR}, {"id": 8, "x_mm": 1500, "y_mm": 3000, "z_mm": -170}]}, 1000)
        self.assertEqual(seen, [2])
        made = room.state._own_frame({"kind": P.TARGETS, "targets": [], "raw_count": 2, "frame": 1}, [], 1000)
        self.assertEqual(made.get("raw_count"), 2, "our own tracker's frame keeps the chip's count")

    def test_one_frames_reflection_then_lost_and_back_they_are_still_them(self):
        """Review of P3Y: one frame with a reflection, then 1 s with nothing, back under their own number: nobody known,
        and the rehearsal went out as real."""
        from s2i_hub.care import CareWatch
        from s2i_hub.postures import FLOOR
        from tests.test_care_review import target
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        for t in range(0, 3_000, 200):
            care.frame([target(1.0, 2.0, track=1)], None, lambda _: False, t, posture=lambda _: FLOOR, raw=1)
        care.frame([target(1.0, 2.0, track=1)], None, lambda _: False, 3_000, posture=lambda _: FLOOR, raw=2)
        for t in range(3_200, 5_000, 200):
            care.frame([target(1.0, 2.0, track=1)], None, lambda _: False, t, posture=lambda _: FLOOR, raw=1)
        a = care.watches[1]
        who, mine = a.person, a.id
        for t in range(5_000, 6_000, 200):
            care.frame([], None, lambda _: False, t, posture=lambda _: FLOOR, raw=0)
        care.frame([target(1.0, 2.05, track=1)], None, lambda _: False, 6_200, posture=lambda _: FLOOR, raw=1)
        self.assertIs(care.watches.get(1), a)
        self.assertEqual((a.person, a.id), (who, mine), "one reflection is not someone beside them")

    def test_asked_as_the_rehearsals_then_alerted_as_real_it_is_not_told_again(self):
        """Review of P3Y: asked about as the rehearsal's, nobody known, alerted as real by the usual way; nobody known
        once more, and a second real alarm went out."""
        from types import SimpleNamespace
        from s2i_hub.care import ALERT, CareWatch
        from s2i_hub.hub import owner_key
        from s2i_hub.postures import FLOOR
        from tests.test_care_review import target
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        for t in range(0, 130_000, 1000):
            care.frame([target(1.0, 2.0, track=1)], None, lambda _: False, t, posture=lambda _: FLOOR, raw=1)
            care.tick(t)
        a = care.watches[1]
        self.assertEqual(a.stage, ALERT)
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = SimpleNamespace(id="gw-x", care=care, frame=None)
            first = owner_key(care._detail(1, a))
            a.was.append(a.id)   # found as nobody known after the rehearsal's question
            a.id = a.person = 999_001
            hub.concern_owner["gw-x"] = {first: True}   # the question was the rehearsal's
            hub.alerted = {"gw-x": {owner_key(care._detail(1, a)): "real"}}   # the alarm went out as real
            a.was.append(a.id)   # nobody known once more
            a.id = a.person = 999_002
            told = []
            with mock.patch.object(hub, "_notes", lambda st, notes, now: told.extend(notes)):
                hub._whose_lost(state, 140_000)
            self.assertEqual(told, [], "a real alarm went already")

    def test_someone_in_view_with_no_watch_is_a_break_unless_new_numbers_just_came(self):
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            room.run(1_000, [{"id": 1, **ON_FLOOR}], 0, step=100)
            self._drilling(hub, room)
            del room.state.care.watches[1]
            self.assertTrue(hub._drill_seen(room.state), "no watch, no new numbers: nobody known")

    def test_a_call_for_help_after_the_rehearsals_alarm_makes_it_real_to_its_end(self):
        """Review of P3Z: the rehearsal's alarm out at 143.4 s, "help" heard at 145 s (care.called_again, told at once);
        nobody looked, and the reminder at 443.4 s went out as the rehearsal's."""
        from s2i_hub.hub import owner_key
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            t = room.run(125_000, [{"id": 1, **ON_FLOOR}], 0, step=1000)
            watch = room.state.care.watches[1]
            self.assertEqual(watch.stage, "alert")
            hub.concern_owner[room.state.id] = {owner_key(room.state.care._detail(1, watch)): True}   # the rehearsal's
            self.assertTrue(hub._only_rehearsal_alerts(room.state))
            heard = room.state.care.said("help", t)
            self.assertEqual([kind for kind, _ in heard], ["care.called_again"])
            for kind, detail in heard:
                hub._judge_rehearsal(room.state, kind, detail, t)
            self.assertFalse(hub._only_rehearsal_alerts(room.state), "real from the call on: its reminders too")

    def test_real_once_looked_at_and_asked_about_again_it_stays_real(self):
        """Review of P3Z: asked about as the rehearsal's, "help", a real alarm; looked at, still down, asked about again
        under the same watch and start: judged the rehearsal's."""
        from types import SimpleNamespace
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            room.run(1_000, [{"id": 1, **ON_FLOOR}], 0, step=200)
            self._drilling(hub, room)
            t = room.run(45_000, [{"id": 1, **ON_FLOOR}], 1_000, step=200)
            asked = [(at, d) for at, kind, d in room.notes if kind == "care.check"]
            self.assertTrue(asked)
            self.assertTrue(hub._judge_rehearsal(room.state, "care.check", asked[0][1], asked[0][0]), "the rehearsal's")
            for kind, detail in room.state.care.said("help", t):
                self.assertFalse(hub._judge_rehearsal(room.state, kind, detail, t), "help: real")
            for kind, detail in room.state.care.acknowledge("acknowledged", t_ms=t + 1_000):
                hub._judge_rehearsal(room.state, kind, detail, t + 1_000)
            watch = room.state.care.watches[1]
            again = {**room.state.care._detail(1, watch), "still_s": 40}
            self.assertFalse(hub._judge_rehearsal(room.state, "care.check", again, t + 2_000), "still real")

    def test_a_call_for_help_nobody_answered_makes_a_fall_after_it_real(self):
        """Review of P3AA: standing, "help" at 17 s (told at once, nobody looked), down at 20 s: asked about and alerted
        as the rehearsal's."""
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            standing = {**ON_FLOOR, "z_mm": -170}
            t = room.run(2_000, [{"id": 1, **standing}], 0, step=200)
            self._drilling(hub, room)
            for kind, detail in room.state.care.said("help", t):
                self.assertFalse(hub._judge_rehearsal(room.state, kind, detail, t))
            self.assertIsNotNone(room.state.care.called_ms)
            t = room.run(t + 50_000, [{"id": 1, **ON_FLOOR}], t, step=200)
            asked = [(at, d) for at, kind, d in room.notes if kind == "care.check"]
            self.assertTrue(asked)
            self.assertFalse(hub._judge_rehearsal(room.state, "care.check", asked[0][1], asked[0][0]), "real")

    def test_a_call_for_help_looked_at_leaves_a_new_rehearsal_its_own(self):
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            standing = {**ON_FLOOR, "z_mm": -170}
            t = room.run(2_000, [{"id": 1, **standing}], 0, step=200)
            self._drilling(hub, room)
            for kind, detail in room.state.care.said("help", t):
                hub._judge_rehearsal(room.state, kind, detail, t)
            for kind, detail in room.state.care.acknowledge("acknowledged", t_ms=t + 1_000):
                hub._judge_rehearsal(room.state, kind, detail, t + 1_000)
            self.assertIsNone(room.state.care.called_ms)
            t = room.run(t + 50_000, [{"id": 1, **ON_FLOOR}], t + 1_000, step=200)
            asked = [(at, d) for at, kind, d in room.notes if kind == "care.check"]
            self.assertTrue(asked)
            self.assertTrue(hub._judge_rehearsal(room.state, "care.check", asked[0][1], asked[0][0]), "the rehearsal's")

    def test_a_rehearsals_alarm_does_not_put_off_the_reminder_of_a_real_one(self):
        """Review of P3AA: the rehearsal's alarm set the room's last word, and the real call's reminder came minutes late."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            state.care.watches = {}
            hub._kept = lambda *args: False
            hub._send_alert = lambda *args, **kwargs: None
            judged = iter([False, True])
            with mock.patch.object(hub, "_judge_rehearsal", lambda *args: next(judged)):
                hub._notes(state, [("care.alert", {"track": None, "voice": "help"})], 17_000)
                hub._notes(state, [("care.alert", {"track": 1})], 143_400)
            self.assertEqual(hub.told["gw-1"]["last_ms"], 17_000, "the reminder still goes 5 min after the real one")

    def _two_down(self, hub, real):
        """A (1) alarmed, its alarm real or the rehearsal's; B (2), the person rehearsing, down and asked about, alone in
        the frame where the rehearsal is. Returns B's detail as asked."""
        from s2i_hub.care import ALERT, CHECK, Watch
        from s2i_hub.hub import owner_key
        from tests.test_care_gaps import ON_FLOOR, Room
        room = Room()
        t = room.run(125_000, [{"id": 1, **ON_FLOOR}], 0, step=1000)
        a = room.state.care.watches[1]
        self.assertEqual(a.stage, ALERT)
        a.lost = True
        b = Watch(2.0, 3.0, 126_000)
        b.floor, b.stage = True, CHECK
        room.state.care.watches[2] = b
        room.state.frame = {**room.state.frame, "targets": [{"id": 2, "x_mm": 2000, "y_mm": 3000, "z_mm": -1040}]}
        from types import SimpleNamespace
        hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=-1, _spot=lambda: (2.0, 3.0),
                                    care=lambda kind, now: None)
        hub.drill_gateway, hub.drill_person, hub.drill_who = room.state.id, 2, b.person
        hub.drill_broken, hub.drill_gaps = False, room.state.care.gaps
        hub.drill_crowd = getattr(room.state.care, "crowd_frames", 0)
        hub.concern_owner[room.state.id] = {owner_key(room.state.care._detail(1, a)): not real}
        return room, {**room.state.care._detail(2, b), "still_s": 40}, t

    def test_a_real_alarm_open_makes_the_next_fall_in_the_room_real(self):
        """Review of P3AB: A's real alarm open, A out of view; B, the only one in view, rehearsing, down: the rehearsal's."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room, asked, t = self._two_down(hub, real=True)
            self.assertFalse(hub._rehearsals_own(room.state, asked, t + 40_000), "real: a real alarm is open")

    def test_only_the_rehearsals_alarm_open_leaves_the_next_its_own(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room, asked, t = self._two_down(hub, real=False)
            self.assertTrue(hub._rehearsals_own(room.state, asked, t + 40_000))

    def test_a_call_for_help_told_again_holds_until_someone_looks(self):
        """Review of P3AB: "help" with an alarm open was care.called_again, which left no mark: the fall after went out as
        the rehearsal's."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room, asked, t = self._two_down(hub, real=False)
            hub._judge_rehearsal(room.state, "care.called_again", room.state.care._voice_detail(), t)
            hub.concern_owner[room.state.id] = {}   # whatever came of the alarm open then
            room.state.care.watches.pop(1)
            self.assertFalse(hub._rehearsals_own(room.state, asked, t + 40_000), "real while nobody has looked")
            hub.states[room.state.id] = room.state
            hub.acknowledge_care(room.state.id)
            self.assertNotIn(room.state.id, hub.help_open, "answered by someone looking")

    def test_a_rehearsals_message_leaves_a_real_alarms_state_its_own(self):
        """Review of P3AB: the real alarm's messages failed; the rehearsal's went, and the room said staff were told."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            sent = []
            hub._deliver = lambda st, title, message, urgent, care=False, alert=None, **rest: sent.append((title, urgent, alert))
            hub.told["gw-1"] = {"since_ms": 0, "last_ms": 0, "times": 1}
            hub._send_alert(state, {"track": 1, "floor": True, "still_s": 120}, rehearsal=False)
            real = hub.alert_states["gw-1"]["id"]
            hub.alert_states["gw-1"]["state"] = "failed"
            hub._send_alert(state, {"track": 2, "floor": True, "still_s": 120}, rehearsal=True)
            self.assertEqual(hub.alert_states["gw-1"]["id"], real, "the room's alert is still the real one")
            self.assertEqual(hub.alert_states["gw-1"]["state"], "failed")
            self.assertEqual(hub.told["gw-1"]["alert"], real, "the reminders are still the real one's")
            self.assertEqual([alert for _, _, alert in sent], [real, None], "the rehearsal's message settles nothing")

    def test_a_rule_switched_off_does_not_answer_a_call_for_help(self):
        """Review of P3AC: the night rule switched off ended a call for help nobody had looked at."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            state.care.watches = {}
            hub._judge_rehearsal(state, "care.called_again", {"track": None}, 147_000)
            self.assertIn("gw-1", hub.help_open)
            hub._judge_rehearsal(state, "care.cleared", {"rule": "night", "zone": None, "reason": "off"}, 150_000)
            self.assertIn("gw-1", hub.help_open, "still nobody has looked")
            hub._judge_rehearsal(state, "care.cleared", {"track": None, "reason": "acknowledged"}, 151_000)
            self.assertNotIn("gw-1", hub.help_open)

    def test_a_call_for_help_after_only_the_rehearsals_alarm_has_a_state_of_its_own(self):
        """Review of P3AC: the rehearsal's message had gone; "help" told again went out urgent, failed, and the room
        still said staff were told, of the rehearsal's alarm."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            state.care.watches = {}
            sent = []
            hub._deliver = lambda st, title, message, urgent, care=False, alert=None, **rest: sent.append((urgent, alert))
            hub._kept = lambda *args: False
            hub.alert_states["gw-1"] = {"id": 7, "state": "sent", "since_ms": 0}
            hub.alert_real["gw-1"] = False
            hub.told["gw-1"] = {"since_ms": 143_400, "last_ms": 143_400, "times": 1, "alert": 7}
            hub._notes(state, [("care.called_again", {"track": None})], 147_000)
            current = hub.alert_states["gw-1"]
            self.assertNotEqual(current["id"], 7, "a state of its own")
            self.assertEqual(hub.told["gw-1"]["alert"], current["id"], "its reminders too")
            self.assertEqual(sent, [(True, current["id"])], "its message settles its own state")

    def test_looked_at_the_next_rehearsals_alarm_has_a_state_of_its_own(self):
        """Review of P3AC: the real alarm looked at, the next rehearsal's went out settling nothing, the room still on the
        real one's failure."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            sent = []
            hub._deliver = lambda st, title, message, urgent, care=False, alert=None, **rest: sent.append(alert)
            hub.told["gw-1"] = {"since_ms": 0, "last_ms": 0, "times": 1}
            hub._send_alert(state, {"track": 1, "floor": True, "still_s": 120}, rehearsal=False)
            real = hub.alert_states["gw-1"]["id"]
            hub.alert_states["gw-1"]["state"] = "failed"
            hub.looked.append(real)   # someone looked
            hub.told["gw-1"] = {"since_ms": 300_000, "last_ms": 300_000, "times": 1}   # a new rehearsal's, afresh
            hub._send_alert(state, {"track": 2, "floor": True, "still_s": 120}, rehearsal=True)
            self.assertNotEqual(hub.alert_states["gw-1"]["id"], real)
            self.assertEqual(sent[-1], hub.alert_states["gw-1"]["id"], "the rehearsal's message settles its own")

    def test_a_call_for_help_nobody_looked_at_is_told_again_when_its_concern_ends(self):
        """Review of P3AD: "help" told again made the room's real alarm; the person got up and out of their concern,
        nobody looked, and the reminders stopped."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            state.concern = lambda now: None   # up: no concern open
            sent = []
            hub._deliver = lambda st, title, message, urgent, care=False, alert=None, **rest: sent.append((title, urgent, alert))
            hub._kept = lambda *args: False
            hub.alert_states["gw-1"] = {"id": 2, "state": "failed", "since_ms": 145_000}
            hub.alert_real["gw-1"] = True
            hub.told["gw-1"] = {"since_ms": 145_000, "last_ms": 145_000, "times": 1, "alert": 2}
            hub.help_open.add("gw-1")
            hub._tell_again(state, 185_000)
            self.assertIn("gw-1", hub.told, "kept while nobody has looked")
            hub._tell_again(state, 445_000)
            self.assertEqual(len(sent), 1)
            title, urgent, alert = sent[0]
            self.assertTrue(urgent and "Still needs help" in title and not title.startswith("Rehearsal"), sent)
            self.assertEqual(alert, 2, "the call's own alert")
            hub.help_open.discard("gw-1")   # someone looked
            hub._tell_again(state, 745_000)
            self.assertNotIn("gw-1", hub.told)
            self.assertEqual(len(sent), 1)

    def test_a_call_for_help_nobody_looked_at_is_shown_to_answer(self):
        """Review of P3AE: up and out of the concern, the call for help still told again; the room showed care None,
        open 0, and the page had nothing to answer it with."""
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            room.run(2_000, [{"id": 1, **ON_FLOOR, "z_mm": -170}], 0, step=200)
            hub.states[room.state.id] = room.state
            hub.told[room.state.id] = {"since_ms": 145_000, "last_ms": 145_000, "times": 1, "alert": 2}
            # as Hub.snapshot shows a room (before P3AF, the room's own care and its open concerns' count)
            shows = getattr(hub, "_room_snapshot", None) or (
                lambda s, now: {**s.snapshot(now), "open": len(s.open_concerns())})
            self.assertIsNone(shows(room.state, 185_000)["care"], "nothing open, nobody calling")
            hub.help_open = getattr(hub, "help_open", set())
            hub.help_open.add(room.state.id)
            shown = shows(room.state, 185_000)
            self.assertIsNotNone(shown["care"], "the call for help, to answer")
            self.assertEqual((shown["care"]["stage"], shown["care"]["voice"], shown["open"]), ("alert", "help", 1))
            self.assertEqual(shown["care"]["since_ms"], 145_000)
            room.state.care.called_ms = 145_000   # the page's own shape for a call for help, as the care watch gives it
            self.assertEqual(set(shown["care"]), set(room.state.care.snapshot(185_000)))
            room.state.care.called_ms = None
            hub.help_open.discard(room.state.id)   # someone looked
            self.assertIsNone(shows(room.state, 186_000)["care"])

    def test_a_reminder_waiting_its_turn_does_not_go_after_someone_looked(self):
        """Review of P3AE: the reminder queued, "They are OK", and its first try still went."""
        import asyncio as aio
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            tried = []

            async def send(settings, title, message, urgent=False, **kwargs):
                tried.append(title)
                return [("ntfy", None)]

            async def run():
                hub.alert_states["gw-1"] = {"id": 2, "state": "sent", "since_ms": 0}
                with mock.patch("s2i_hub.hub.notify.send", send):
                    hub._deliver(state, "Still needs help: Demo room", "words", urgent=True, care=True, alert=2)
                    hub.looked.append(2)   # someone looked before it had its turn
                    await aio.gather(*list(hub.sending))
            aio.run(run())
            self.assertEqual(tried, [], "looked at: not sent")

    def test_a_call_for_help_comes_before_a_sofa_reminder_on_the_page(self):
        """Review of P3AF: a sofa's "time to move about" took the call for help's place on the page."""
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            room.run(2_000, [{"id": 1, **ON_FLOOR, "z_mm": -170}], 0, step=200)
            hub.told[room.state.id] = {"since_ms": 145_000, "last_ms": 145_000, "times": 1, "alert": 2}
            hub.help_open = getattr(hub, "help_open", set())
            hub.help_open.add(room.state.id)
            shows = getattr(hub, "_room_snapshot", None) or (
                lambda s, now: {**s.snapshot(now), "open": len(s.open_concerns())})
            room.state.concern = lambda now: {"rule": "sofa", "stage": "remind", "track": None}
            shown = shows(room.state, 185_000)
            self.assertEqual((shown["care"].get("voice"), shown["care"]["stage"], shown["open"]), ("help", "alert", 1))
            room.state.concern = lambda now: {"track": 3, "stage": "alert", "floor": True}
            self.assertEqual(shows(room.state, 185_000)["care"]["track"], 3, "an alarm open stays what is shown")

    def test_a_call_told_again_with_a_real_alarm_open_is_not_sent_once_looked_at(self):
        """Review of P3AF: with a real alarm open, "help" told again went out after someone had looked."""
        import asyncio as aio
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            tried = []

            async def send(settings, title, message, urgent=False, **kwargs):
                tried.append(message)
                return [("ntfy", None)]

            async def run():
                hub.alert_states["gw-1"] = {"id": 5, "state": "failed", "since_ms": 0}
                hub.alert_real["gw-1"] = True
                hub.told["gw-1"] = {"since_ms": 0, "last_ms": 0, "times": 1, "alert": 5}
                with mock.patch("s2i_hub.hub.notify.send", send):
                    hub._send_spoken(state, "They are still calling for help.", True, 1_000)
                    hub.looked.append(5)   # someone looked before it had its turn
                    await aio.gather(*list(hub.sending))
                    self.assertEqual(tried, [], "looked at: not sent")
                    hub.looked.clear()
                    hub._send_spoken(state, "They are still calling for help.", True, 2_000)
                    await aio.gather(*list(hub.sending))
                    self.assertEqual(len(tried), 1, "not looked at: sent")
                    self.assertEqual(hub.alert_states["gw-1"]["state"], "failed", "the alarm's own message's state stays")
            aio.run(run())

    def test_looked_at_with_only_a_call_for_help_open_it_is_written_down(self):
        """Review of P3AF: They are OK answered a call for help on its own, and nothing kept who or when."""
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            room.run(2_000, [{"id": 1, **ON_FLOOR, "z_mm": -170}], 0, step=200)
            hub.states[room.state.id] = room.state
            hub.told[room.state.id] = {"since_ms": 145_000, "last_ms": 145_000, "times": 1, "alert": 2}
            hub.help_open = getattr(hub, "help_open", set())
            hub.help_open.add(room.state.id)
            noted = []
            hub._notes = lambda st, notes, now: noted.extend(notes)
            hub.acknowledge_care(room.state.id, by="Ann")
            cleared = [d for kind, d in noted if kind == "care.cleared"]
            self.assertEqual(len(cleared), 1, noted)
            self.assertEqual((cleared[0]["reason"], cleared[0]["by"], cleared[0].get("voice"), cleared[0].get("alert")),
                             ("acknowledged", "Ann", "help", 2))

    def test_a_call_told_again_as_a_real_alarm_of_its_own_is_a_row_in_alerts(self):
        """Review of P3AG: told again with only the rehearsal's alarm open, a real alarm of its own; looked at by Night
        staff; History's Alerts showed only the fall's row."""
        from s2i_hub.incidents import incidents
        entries = [
            {"id": 1, "kind": "care.alert", "t_ms": 143_400, "detail": {"track": 1, "floor": True, "still_s": 120}},
            {"id": 2, "kind": "care.called_again", "t_ms": 145_000, "detail": {"track": None, "raised": True}},
            {"id": 3, "kind": "care.cleared", "t_ms": 158_000, "detail": {"track": 1, "reason": "upright"}},
            {"id": 4, "kind": "care.cleared", "t_ms": 190_000,
             "detail": {"track": None, "voice": "help", "reason": "acknowledged", "alert": 2, "by": "Night staff"}},
        ]
        rows = incidents(entries)
        voice = [row for row in rows if row["voice"]]
        self.assertEqual(len(voice), 1, rows)
        self.assertEqual((voice[0]["alarm_ms"], voice[0]["end_ms"], voice[0]["by"], voice[0]["reason"]),
                         (145_000, 190_000, "Night staff", "acknowledged"))
        plain = incidents([entries[0], {**entries[1], "detail": {"track": None}}, entries[2]])
        self.assertEqual([row["voice"] for row in plain], [False], "told again under a real alarm: no row of its own")

    def test_told_again_with_no_real_alarm_open_it_is_kept_as_raised(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            state.care.watches = {}
            kept = []
            hub._record = lambda st, kind, detail, now: kept.append((kind, detail))
            hub._kept = lambda *args: True
            hub._deliver = lambda *args, **kwargs: None
            hub.alert_states["gw-1"] = {"id": 7, "state": "sent", "since_ms": 0}
            hub.alert_real["gw-1"] = False
            hub.told["gw-1"] = {"since_ms": 143_400, "last_ms": 143_400, "times": 1, "alert": 7}
            hub._notes(state, [("care.called_again", {"track": None})], 145_000)
            self.assertEqual([(kind, d.get("raised")) for kind, d in kept], [("care.called_again", True)])

    def test_looked_at_beside_its_concern_a_raised_call_is_written_down_too(self):
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            room.run(125_000, [{"id": 1, **ON_FLOOR}], 0, step=1000)
            self.assertEqual(room.state.care.watches[1].stage, "alert")
            hub.states[room.state.id] = room.state
            hub.told[room.state.id] = {"since_ms": 145_000, "last_ms": 145_000, "times": 1, "alert": 2}
            hub.help_open = getattr(hub, "help_open", set())
            hub.help_open.add(room.state.id)
            if isinstance(getattr(hub, "help_raised", None), set):   # P3AG kept only that it was
                hub.help_raised.add(room.state.id)
            else:
                hub.help_raised = {room.state.id: 2}
            noted = []
            hub._notes = lambda st, notes, now: noted.extend(notes)
            hub.acknowledge_care(room.state.id, by="Night staff")
            cleared = [(d.get("track"), d.get("voice"), d.get("by")) for kind, d in noted if kind == "care.cleared"]
            self.assertEqual(sorted(cleared, key=str), sorted([(1, None, "Night staff"), (None, "help", "Night staff")], key=str))

    def test_a_raised_call_is_ended_only_by_its_answer_in_alerts(self):
        """Review of P3AH: a raised call (id 2) still told again; another call at 186 s, and care switched off at 187 s
        ended the raised call's row as "off"; its answer at 487 s was nowhere in Alerts."""
        from s2i_hub.incidents import incidents
        entries = [
            {"id": 1, "kind": "care.alert", "t_ms": 143_400, "detail": {"track": 1, "floor": True, "still_s": 120}},
            {"id": 2, "kind": "care.called_again", "t_ms": 145_000, "detail": {"track": None, "raised": True, "alert": 2}},
            {"id": 3, "kind": "care.cleared", "t_ms": 162_500, "detail": {"track": 1, "reason": "upright"}},
            {"id": 4, "kind": "care.alert", "t_ms": 186_000, "detail": {"track": None, "voice": "help", "still_s": 0}},
            {"id": 5, "kind": "care.cleared", "t_ms": 187_000, "detail": {"track": None, "reason": "off"}},
        ]
        raised = [row for row in incidents(entries) if row["voice"] and row["alarm_ms"] == 145_000]
        self.assertEqual((len(raised), raised[0]["end_ms"]), (1, None), "still open at 486 s")
        entries.append({"id": 6, "kind": "care.cleared", "t_ms": 487_000,
                        "detail": {"track": None, "voice": "help", "raised": True, "alert": 2, "reason": "acknowledged",
                                   "by": "Night staff"}})
        rows = incidents(entries)
        raised = [row for row in rows if row["voice"] and row["alarm_ms"] == 145_000]
        self.assertEqual((raised[0]["end_ms"], raised[0]["by"], raised[0]["rule"]), (487_000, "Night staff", "voice"))
        other = [row for row in rows if row["voice"] and row["alarm_ms"] == 186_000]
        self.assertEqual(other[0]["reason"], "off", "the other call's row ended as it did")

    def test_a_raised_calls_answer_keeps_its_own_alert_id(self):
        """Review of P3AH: a later fall took the room's reminders (id 3); the raised call's answer said id 3, not 2."""
        from tests.test_care_gaps import ON_FLOOR, Room
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            room = Room()
            room.run(2_000, [{"id": 1, **ON_FLOOR, "z_mm": -170}], 0, step=200)
            hub.states[room.state.id] = room.state
            hub.told[room.state.id] = {"since_ms": 330_400, "last_ms": 330_400, "times": 1, "alert": 3}
            hub.help_open = getattr(hub, "help_open", set())
            hub.help_open.add(room.state.id)
            if isinstance(getattr(hub, "help_raised", None), set):
                hub.help_raised.add(room.state.id)
            else:
                hub.help_raised = {room.state.id: 2}
            noted = []
            hub._notes = lambda st, notes, now: noted.extend(notes)
            hub.acknowledge_care(room.state.id, by="Night staff")
            voiced = [d for kind, d in noted if kind == "care.cleared" and d.get("voice") == "help"]
            self.assertEqual([d.get("alert") for d in voiced], [2], noted)

    def test_a_raised_call_is_kept_with_its_own_alert_id(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            state.care.watches = {}
            kept, sent = [], []
            hub._record = lambda st, kind, detail, now: kept.append((kind, detail))
            hub._kept = lambda *args: True
            hub._deliver = lambda st, title, message, urgent, care=False, alert=None, **rest: sent.append(alert)
            hub.alert_states["gw-1"] = {"id": 7, "state": "sent", "since_ms": 0}
            hub.alert_real["gw-1"] = False
            hub.told["gw-1"] = {"since_ms": 143_400, "last_ms": 143_400, "times": 1, "alert": 7}
            hub._notes(state, [("care.called_again", {"track": None})], 145_000)
            raised = hub.alert_states["gw-1"]["id"]
            self.assertNotEqual(raised, 7)
            self.assertEqual([(kind, d.get("raised"), d.get("alert")) for kind, d in kept], [("care.called_again", True, raised)])
            self.assertEqual(sent, [raised], "its message under its own id")

    def test_reminders_and_calls_told_again_count_to_their_own_alarms_row(self):
        """Review of P3AI: the raised call (2) and a later fall (3) open, a reminder of 3 at 630.4 s: both rows said
        raised 3 times; a call told again under 2 was counted to no row."""
        from s2i_hub.incidents import incidents
        entries = [
            {"id": 1, "kind": "care.called_again", "t_ms": 145_000, "detail": {"track": None, "raised": True, "alert": 2}},
            {"id": 2, "kind": "care.called_again", "t_ms": 210_000, "detail": {"track": None, "alert": 2}},
            {"id": 3, "kind": "care.alert", "t_ms": 330_400, "detail": {"track": 5, "floor": True, "still_s": 120, "alert": 3}},
            {"id": 4, "kind": "alert.told_again", "t_ms": 630_400, "detail": {"times": 3, "open_min": 5, "alert": 3}},
        ]
        rows = {row["alert"]: row for row in incidents(entries)}
        self.assertEqual((rows[2]["told"], rows[3]["told"]), (1, 2))
        self.assertEqual((rows[2]["called_again"], rows[3]["called_again"]), (1, 0))
        legacy = incidents([entries[2], {**entries[3], "detail": {"times": 3, "open_min": 5}}])
        self.assertEqual(legacy[0]["told"], 3, "a reminder kept before saying whose: as it was")

    def test_a_falls_end_says_which_alert_it_ended(self):
        """Review of P3AI: looked at, the later fall's end had its track, watch and who, but no alert id."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            state.care.watches = {}
            hub._deliver = lambda *args, **kwargs: None
            alarm = {"track": 5, "floor": True, "still_s": 120, "watch_id": 31, "lineage": 30, "began_ms": 210_400}
            hub._send_alert(state, alarm, rehearsal=False)
            sent = hub.alert_states["gw-1"]["id"]
            self.assertEqual(alarm.get("alert"), sent, "the alarm itself says its id where it is kept")
            kept = []
            hub._record = lambda st, kind, detail, now: kept.append((kind, detail))
            hub._kept = lambda *args: True
            hub._notes(state, [("care.cleared", {"track": 5, "watch_id": 33, "lineage": 30, "began_ms": 210_400,
                                                 "reason": "acknowledged", "by": "Night staff"})], 352_000)
            self.assertEqual([(kind, d.get("alert")) for kind, d in kept], [("care.cleared", sent)])

    def test_a_reminder_says_whose_it_is(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            state.concern = lambda now: {"stage": "alert", "track": 5}
            hub._deliver = lambda *args, **kwargs: None
            hub._only_rehearsal_alerts = lambda st: False
            hub.told["gw-1"] = {"since_ms": 330_400, "last_ms": 330_400, "times": 2, "alert": 3}
            noted = []
            hub._notes = lambda st, notes, now: noted.extend(notes)
            hub._tell_again(state, 630_400)
            self.assertEqual([(kind, d.get("alert")) for kind, d in noted], [("alert.told_again", 3)])

    def test_two_people_down_at_once_are_two_rows_in_alerts(self):
        """Review of P3AJ: two falls in one room, alerts 1 and 2: one row, the second's reminder and end nowhere."""
        from s2i_hub.incidents import incidents
        one = {"track": 1, "floor": True, "lineage": 10, "began_ms": 0}
        two = {"track": 4, "floor": True, "lineage": 20, "began_ms": 60_000}
        entries = [
            {"id": 1, "kind": "care.alert", "t_ms": 139_900, "detail": {**one, "still_s": 120, "alert": 1}},
            {"id": 2, "kind": "care.alert", "t_ms": 199_900, "detail": {**two, "still_s": 120, "alert": 2}},
            {"id": 3, "kind": "alert.told_again", "t_ms": 499_900, "detail": {"times": 3, "alert": 2}},
            {"id": 4, "kind": "care.cleared", "t_ms": 520_000, "detail": {**one, "reason": "upright", "alert": 1}},
            {"id": 5, "kind": "care.cleared", "t_ms": 600_000,
             "detail": {**two, "track": 7, "reason": "acknowledged", "by": "Night staff", "alert": 2}},
        ]
        rows = {row["alert"]: row for row in incidents(entries)}
        self.assertEqual(sorted(rows), [1, 2])
        self.assertEqual((rows[1]["told"], rows[1]["reason"]), (1, "upright"))
        self.assertEqual((rows[2]["told"], rows[2]["reason"], rows[2]["by"], rows[2]["rule"]), (2, "acknowledged", "Night staff", "care"))

    def test_the_reminders_go_back_to_the_call_when_a_later_fall_ends(self):
        """Review of P3AJ: the raised call (2) still unanswered, a later fall (3) took the reminders and got up: the next
        reminder went out under 3, which had ended, counted to no row."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            state.care.watches = {}
            hub._record = lambda *args: None
            hub._kept = lambda *args: False
            hub._deliver = lambda *args, **kwargs: None
            call = hub._raise_call(state, 145_000)
            hub.help_open.add("gw-1")
            hub.help_raised["gw-1"] = call
            fall = {"track": 5, "floor": True, "still_s": 120, "watch_id": 31, "lineage": 30, "began_ms": 210_400}
            hub._send_alert(state, fall, rehearsal=False)
            self.assertNotEqual(hub.told["gw-1"]["alert"], call)
            hub._notes(state, [("care.cleared", {"track": 5, "watch_id": 31, "lineage": 30, "began_ms": 210_400,
                                                 "reason": "upright"})], 354_500)
            self.assertEqual(hub.told["gw-1"]["alert"], call, "the reminders are the call's again")
            self.assertEqual(hub.alert_states["gw-1"]["id"], call, "and what the page and the voice say")

    def test_with_only_a_rehearsals_alarm_left_nothing_real_is_open(self):
        """Review of P3AK: the real fall (2) got up, the rehearsal's (1) still open; going back to it made the room's
        alarm real, and a call for help after was told under the rehearsal's."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            state.care.watches = {}
            hub._record = lambda *args: None
            hub._kept = lambda *args: False
            sent = []
            hub._deliver = lambda st, title, message, urgent, care=False, alert=None, **rest: sent.append(alert)
            hub.told["gw-1"] = {"since_ms": 0, "last_ms": 0, "times": 0}
            drill = {"track": 1, "floor": True, "still_s": 120, "watch_id": 11, "lineage": 10, "began_ms": 0}
            hub._send_alert(state, dict(drill), rehearsal=True)
            practice = hub.alert_states["gw-1"]["id"]
            fall = {"track": 5, "floor": True, "still_s": 120, "watch_id": 51, "lineage": 50, "began_ms": 60_000}
            hub._send_alert(state, dict(fall), rehearsal=False)
            hub._notes(state, [("care.cleared", {**fall, "reason": "upright"})], 250_000)
            self.assertFalse(hub._real_open(state), "only the rehearsal's left")
            hub._send_spoken(state, "They are still calling for help.", True, 260_000)
            self.assertNotIn(sent[-1], (practice, None), "the call is a real alarm of its own")

    def test_told_again_as_real_the_row_goes_by_the_new_alert(self):
        """Review of P3AK: the rehearsal's alert 1, then nobody known and told again as real (2): the row kept 1, and
        the call, the reminder under 2 were counted to nothing."""
        from s2i_hub.incidents import incidents
        mine = {"track": 1, "floor": True, "lineage": 10, "began_ms": 0}
        entries = [
            {"id": 1, "kind": "care.alert", "t_ms": 143_400, "detail": {**mine, "still_s": 120, "alert": 1}},
            {"id": 2, "kind": "care.alert", "t_ms": 148_000, "detail": {**mine, "still_s": 125, "again": "who", "alert": 2}},
            {"id": 3, "kind": "care.called_again", "t_ms": 211_000, "detail": {"track": None, "alert": 2}},
            {"id": 4, "kind": "alert.told_again", "t_ms": 448_000, "detail": {"times": 3, "alert": 2}},
            {"id": 5, "kind": "care.cleared", "t_ms": 449_000, "detail": {**mine, "reason": "acknowledged", "alert": 2}},
        ]
        rows = incidents(entries)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["alert"], rows[0]["told"], rows[0]["called_again"]), (2, 3, 1))

    def test_an_earlier_messages_retry_answering_late_leaves_the_latest_messages_ways(self):
        """Review of P3AO: the first message went by webhook, not ntfy, and its ntfy retry was still out; a later
        reminder went both ways; then the retry failed, and the page said the latest had not gone by ntfy."""
        failed, state = self._late_retry(first=[("ntfy", "HTTP 500"), ("webhook", None)], retry=("ntfy", "HTTP 500"),
                                         reminder=[("ntfy", None), ("webhook", None)])
        self.assertEqual((failed, state), ([], "sent"), "the latest message went both ways")

    def test_an_earlier_messages_retry_that_went_late_still_says_staff_were_reached(self):
        failed, state = self._late_retry(first=[("ntfy", "HTTP 500")], retry=("ntfy", None),
                                         reminder=[("ntfy", "HTTP 500")])
        self.assertEqual((failed, state), (["ntfy"], "sent"), "reached by the first; the latest did not go")

    def test_a_later_message_with_no_answer_yet_leaves_the_earlier_ones_ways_known(self):
        """Review of P3AP: the first message (ntfy failed, webhook went) answered while a later reminder had none yet;
        the page knew nothing of its ways until the reminder answered."""
        seen, last, state = self._first_late(reminder=[("ntfy", None), ("webhook", None)])
        self.assertEqual(seen, ["ntfy"], "the only answer known, while the reminder has none")
        self.assertEqual((last, state), ([], "sent"), "the reminder's, once it answered")

    def test_a_later_message_with_nowhere_to_go_leaves_the_earlier_ones_ways_known(self):
        """Review of P3AP: with every way taken away, the reminder went nowhere, and the first's ways stayed unsaid."""
        seen, last, state = self._first_late(reminder=None)
        self.assertEqual((seen, last, state), (["ntfy"], ["ntfy"], "sent"))

    def _first_late(self, reminder):
        """The first message's answer comes after a later reminder has begun. reminder: its answer, None for nowhere to
        go (no way set up). Returns the ways failed as known once the first answered, at the end, and the state."""
        import asyncio as aio
        real_sleep = aio.sleep
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            hub._notes = lambda *args, **kwargs: None
            state = mock.Mock(kind="gateway", id="gw-1")
            alert = hub._alert_state("gw-1", "trying")
            seen = []

            async def run():
                first_gate, reminder_gate, begun = aio.Event(), aio.Event(), aio.Event()

                async def send(settings, title, message, urgent=False, only=None, **kwargs):
                    if title == "Reminder":
                        if reminder is None:
                            return []
                        begun.set()
                        await reminder_gate.wait()
                        return list(reminder)
                    if only is None:
                        await first_gate.wait()
                        return [("ntfy", "HTTP 500"), ("webhook", None)]
                    return [("ntfy", "HTTP 500")]   # its retries

                async def nap(seconds):
                    await real_sleep(0)

                with mock.patch("s2i_hub.hub.notify.send", send), mock.patch("s2i_hub.hub.asyncio.sleep", nap):
                    earlier = aio.create_task(hub._send(state, "Please check", "words", True, care=True, alert=alert))
                    await real_sleep(0)
                    later = aio.create_task(hub._send(state, "Reminder", "words", True, care=True, alert=alert))
                    if reminder is not None:
                        await begun.wait()
                    else:
                        await later
                    first_gate.set()
                    await earlier
                    seen.extend((hub.staff_last.get("gw-1") or {}).get("failed") or ["(nothing known)"])
                    reminder_gate.set()
                    await later
            aio.run(run())
            return seen, (hub.staff_last.get("gw-1") or {}).get("failed"), hub.alert_by_id[alert]["state"]

    def _late_retry(self, first, retry, reminder):
        import asyncio as aio
        real_sleep = aio.sleep
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            hub._notes = lambda *args, **kwargs: None
            state = mock.Mock(kind="gateway", id="gw-1")
            alert = hub._alert_state("gw-1", "trying")
            calls = []

            async def run():
                gate = aio.Event()

                async def send(settings, title, message, urgent=False, only=None, **kwargs):
                    calls.append((title, only))
                    if title == "Reminder":
                        return list(reminder)
                    if only is None:
                        return list(first)
                    await gate.wait()   # the first message's retry, answering after the reminder
                    return [retry]

                async def nap(seconds):
                    await real_sleep(0)

                with mock.patch("s2i_hub.hub.notify.send", send), mock.patch("s2i_hub.hub.asyncio.sleep", nap):
                    earlier = aio.create_task(hub._send(state, "Please check", "words", True, care=True, alert=alert))
                    while not any(only for _, only in calls):
                        await real_sleep(0)
                    await hub._send(state, "Reminder", "words", True, care=True, alert=alert)
                    gate.set()
                    await earlier
            aio.run(run())
            return hub.staff_last["gw-1"]["failed"], hub.alert_by_id[alert]["state"]

    def test_an_alerts_retry_that_went_while_another_was_the_rooms_is_kept(self):
        """Review of P3AK: 1's retry went while 2 was the room's; back to 1, the page still said it had failed."""
        import asyncio as aio
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = mock.Mock(kind="gateway", id="gw-1")
            hub._alert_state("gw-1", "failed")
            first = hub.alert_states["gw-1"]["id"]
            hub._alert_state("gw-1", "trying")   # another is the room's now

            async def send(settings, title, message, urgent=False, **kwargs):
                return [("ntfy", None)]

            async def run():
                with mock.patch("s2i_hub.hub.notify.send", send):
                    await hub._send(state, "Please check", "words", True, care=True, alert=first)
            aio.run(run())
            self.assertEqual(hub.alert_by_id[first]["state"], "sent")
            self.assertFalse(hub.alert_by_id[first]["staff_last"]["all_failed"])
            self.assertNotEqual(hub.alert_states["gw-1"]["id"], first)

    def test_the_cache_keeps_an_alert_a_concern_still_has(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            kept = hub._alert_state("gw-a", "failed")
            hub.alert_of["gw-a"] = {("watch", 1, 0): kept}
            hub.alert_states.pop("gw-a")   # another took the room's place since
            for _ in range(600):
                hub._alert_state("gw-b", "sent")
            self.assertIn(kept, hub.alert_by_id, "a concern still open has it")

    def test_after_new_numbers_who_a_concern_is_about_is_known_no_more(self):
        """Review of P3T: across new numbers, whether a new number met an old one decided who it was."""
        from s2i_hub.care import CareWatch
        from s2i_hub.postures import FLOOR
        from tests.test_care_review import target
        care = CareWatch(check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60)
        for t in range(0, 5_000, 200):
            care.frame([target(1.0, 2.0, track=1)], None, lambda _: False, t, posture=lambda _: FLOOR)
        a = care.watches[1]
        who, mine = a.person, a.id
        moved = care.renumbered()
        self.assertEqual(moved[0][1].get("person"), who, "the note as it moves says who it was")
        self.assertNotEqual(getattr(a, "person", who), who, "after it, nobody known")
        self.assertEqual(a.id, mine, "whose it was judged as it moved goes on with it")

    def test_a_moved_concern_not_saying_when_it_began_is_real(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            state = next(iter(hub.states.values()), None) or SimpleNamespace(id="gw-x", frame=None)
            hub.drill = SimpleNamespace(running=True, kind="fall", started_ms=0, _spot=lambda: (0.0, 3.0))
            hub.drill_gateway, hub.drill_person = state.id, 1
            moved = {"track": -1, "was": 1, "floor": True, "lost": True, "abrupt": False, "x": 0.0, "y": 3.0}
            self.assertFalse(hub._judge_rehearsal(state, "care.adopted", moved, 15_000))
            from s2i_hub.care import concern_key
            self.assertIs(hub.concern_owner[state.id][concern_key(moved)], False)

    def test_no_layout_can_be_named_for_a_raw_recording(self):
        """Review of P3L: a layout named for it still went with the radar's place now and any change to the room
        meanwhile. A raw recording's people stay hidden; the replay request takes no layout."""
        from fastapi.testclient import TestClient
        from s2i_hub.api import create_app
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            Path(folder, "rec").mkdir()
            (Path(folder, "rec") / "r.jsonl").write_text(json.dumps({**self.FRAME, "received_unix_ms": 1_500}) + "\n", encoding="utf-8")
            hub.config.recordings.append(Path(folder, "rec"))
            started = []
            with mock.patch.object(hub, "start_replay", lambda *a: started.append(a)):
                TestClient(create_app(hub)).post("/api/replay", json={"recording": "r.jsonl", "layout": 3})
            self.assertEqual(len(started[-1]), 3, "name, speed and moment only")
            self.assertFalse(hasattr(hub, "replay_layout"))

if __name__ == "__main__":
    unittest.main()
