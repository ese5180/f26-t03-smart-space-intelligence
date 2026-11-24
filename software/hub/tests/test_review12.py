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

    def test_an_early_recording_replayed_does_not_show_anyone_in_an_area_not_agreed_to(self):
        """B-157: recordings from before 4a2e354 were written raw, and replay showed whoever was in the bed with nights not
        agreed. The user, 11/24: filtered, the files kept for training, and the room live never filtered."""
        with tempfile.TemporaryDirectory() as folder:
            hub = hub_in(folder)
            bed = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -1, "y0": 2, "x1": 1, "y1": 4}
            hub.settings.values["routines"]["night_on"] = False
            frame = {"kind": protocol.TARGETS, "targets": [{"id": 1, "x_mm": 0, "y_mm": 3000}, {"id": 2, "x_mm": 2500, "y_mm": 1000}],
                     "motions": [{"track": 1}, {"track": 2}]}
            seen = {}
            for kind in ("replay", "gateway"):
                state = GatewayState(kind if kind == "replay" else "gw-1", kind, "x", [bed], hub.settings.values,
                                     {**DEFAULT_RADAR, "height": 1.63})
                hub.states[state.id] = state
                given = mock.Mock(return_value=[])
                with mock.patch.object(state, "packet", given), mock.patch.object(hub, "node_ok", lambda *a: True), \
                        mock.patch.object(hub, "_keep_packet", mock.Mock()):
                    hub.on_packet(state.id, json.loads(json.dumps(frame)), t_ms=1_000)
                seen[kind] = [t["id"] for t in given.call_args.args[0]["targets"]]
            self.assertEqual(seen, {"replay": [2], "gateway": [1, 2]}, "replayed without them; live, everyone")
            hub.settings.values["routines"]["night_on"] = True   # agreed: replayed as it was recorded
            given = mock.Mock(return_value=[])
            with mock.patch.object(hub.states["replay"], "packet", given):
                hub.on_packet("replay", json.loads(json.dumps(frame)), t_ms=2_000)
            self.assertEqual([t["id"] for t in given.call_args.args[0]["targets"]], [1, 2])


if __name__ == "__main__":
    unittest.main()
