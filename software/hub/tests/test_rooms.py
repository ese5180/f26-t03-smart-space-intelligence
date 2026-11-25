"""Room layouts, device history and the whole path from a recording to zone states and alerts."""
import asyncio
import json
import sys
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.api import create_app
from s2i_hub.hub import Config, Hub
from s2i_hub.rooms import DEFAULT_RADAR, Rooms
from s2i_hub.state import placed
from s2i_hub.sources.fake_gateway import FakeGateway

ZONE = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -1, "y0": 2, "x1": 1, "y1": 4}
LAYOUT = "/api/rooms/default/layout"
SHAPE = "/api/rooms/default/shape"
HEIGHT = "/api/rooms/default/radar-height"
L_ROOM = [[0, 0], [5, 0], [5, 3], [3, 3], [3, 5], [0, 5]]


class RoomFiles(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)

    def test_an_entered_radar_height_survives_a_restart_and_a_broken_one_is_passed_over(self):
        Rooms(self.path).set_height(1.5875, "in")
        self.assertEqual(Rooms(self.path).radar()["height"], 1.5875)
        self.assertEqual(Rooms(self.path).height["unit"], "in")
        (self.path / "default" / "radar.json").write_text('{"height": 99, "unit": "in"}', encoding="utf-8")
        self.assertIsNone(Rooms(self.path).height)
        self.assertEqual(Rooms(self.path).radar(), DEFAULT_RADAR)

    def test_a_drawn_room_from_before_counts_as_its_height_entered(self):
        """11/20 review: an install with a drawn room and no radar.json failed the self check."""
        rooms = Rooms(self.path)
        rooms.save_shape({"outline": L_ROOM, "radar": {**DEFAULT_RADAR, "height": 1.7}})
        (self.path / "default" / "radar.json").unlink()
        self.assertEqual(Rooms(self.path).height, {"height": 1.7, "unit": "m"})
        shape = json.loads((self.path / "default" / "shape.json").read_text(encoding="utf-8"))
        shape["radar"]["height"] = .2   # saved by an older Hub with no lower limit
        (self.path / "default" / "shape.json").write_text(json.dumps(shape), encoding="utf-8")
        self.assertIsNone(Rooms(self.path).height, "an impossible height is not taken as entered")

    def test_a_light_strip_written_wrong_is_left_out_and_the_rest_kept(self):
        """B-099: a strip entry with a wall as text, a missing length or a wall the room has not stopped the page."""
        rooms = Rooms(self.path)
        good = {"wall": 1, "at": .5, "length": 2.0, "height": 2.2, "leds": 60}
        rooms.save_shape({"outline": L_ROOM, "radar": {**DEFAULT_RADAR, "height": 1.7}, "lights": [good]})
        shape = json.loads((self.path / "default" / "shape.json").read_text(encoding="utf-8"))
        shape["lights"] = [good, {"wall": "1", "at": 0, "length": 1}, {"wall": 9, "at": 0, "length": 1}, {"wall": 0, "at": 0},
                           "a strip", {"wall": 0, "at": 0, "length": 1, "leds": True}]
        (self.path / "default" / "shape.json").write_text(json.dumps(shape), encoding="utf-8")
        from unittest import mock
        with mock.patch("sys.stderr"):
            again = Rooms(self.path)
        self.assertEqual(again.shape["lights"], [good])
        # Review 11: one strip at NaN or Infinity lost the whole room, walls and radar too
        shape["lights"] = [good, {"wall": 0, "at": 0, "length": float("nan")}, {"wall": 0, "at": float("inf"), "length": 1}]
        (self.path / "default" / "shape.json").write_text(json.dumps(shape), encoding="utf-8")
        with mock.patch("sys.stderr"):
            kept = Rooms(self.path).shape
        self.assertIsNotNone(kept, "the room is kept")
        self.assertEqual((kept["lights"], kept["outline"]), ([good], L_ROOM))
        shape["lights"] = {"wall": 0}   # not even a list
        (self.path / "default" / "shape.json").write_text(json.dumps(shape), encoding="utf-8")
        with mock.patch("sys.stderr"):
            self.assertEqual(Rooms(self.path).shape["lights"], [])

    def test_room_files_are_written_whole(self):
        rooms = Rooms(self.path)
        rooms.set_height(1.6, "m")
        rooms.save_shape({"outline": L_ROOM, "radar": DEFAULT_RADAR})
        self.assertEqual(sorted(p.name for p in (self.path / "default").glob("*.tmp")), [])

    def test_a_new_room_has_no_saved_version(self):
        self.assertEqual(Rooms(self.path).current()["version"], 0)

    def test_saving_keeps_every_earlier_version(self):
        rooms = Rooms(self.path)
        rooms.save([ZONE], 1000)
        rooms.save([], 2000)
        self.assertEqual([v["zones"] for v in rooms.versions()], [1, 0])
        self.assertEqual(rooms.get(1)["zones"], [ZONE])
        self.assertIsNone(rooms.get(9))

    def test_the_latest_version_survives_a_restart(self):
        Rooms(self.path).save([ZONE], 1000)
        self.assertEqual(Rooms(self.path).current()["version"], 1)

    def test_going_back_adds_nothing_and_survives_a_restart(self):
        rooms = Rooms(self.path)
        rooms.save([ZONE], 1000)
        rooms.save([], 2000)
        self.assertEqual(rooms.use(1)["zones"], [ZONE])
        self.assertEqual(len(rooms.versions()), 2)
        self.assertEqual(Rooms(self.path).current()["version"], 1)

    def test_saving_after_going_back_never_overwrites_a_later_layout(self):
        rooms = Rooms(self.path)
        rooms.save([ZONE], 1000)
        rooms.save([], 2000)
        rooms.use(1)
        moved = {**ZONE, "x1": 2}
        self.assertEqual(rooms.save([moved], 3000)["version"], 3)
        self.assertEqual(rooms.get(2)["zones"], [])

    def test_a_layout_that_exists_is_used_again_rather_than_stored_twice(self):
        rooms = Rooms(self.path)
        rooms.save([ZONE], 1000)
        rooms.save([], 2000)
        self.assertEqual(rooms.save([ZONE], 3000)["version"], 1)
        self.assertEqual(len(rooms.versions()), 2)

    def test_copies_left_by_older_versions_are_listed_once(self):
        rooms = Rooms(self.path)
        for version, zones in ((1, [ZONE]), (2, []), (3, [ZONE])):
            layout = {"room": "default", "version": version, "saved_ms": version, "zones": zones}
            Path(rooms.directory, f"v{version:04d}.json").write_text(json.dumps(layout), encoding="utf-8")
        listed = Rooms(self.path).versions()
        self.assertEqual([(v["version"], v["in_use"]) for v in listed], [(1, True), (2, False)])


class RadarPlacement(unittest.TestCase):
    def test_a_radar_at_the_origin_changes_nothing(self):
        target = {"id": 1, "x_mm": 500, "y_mm": 2000, "vx_mm_s": 100, "vy_mm_s": -100}
        self.assertEqual(placed(target, DEFAULT_RADAR), target)

    def test_a_moved_and_turned_radar_puts_tracks_in_the_room(self):
        radar = {**DEFAULT_RADAR, "x": 3, "y": 1, "heading": 90}
        got = placed({"id": 1, "x_mm": 0, "y_mm": 2000, "vx_mm_s": 0, "vy_mm_s": 1000}, radar)
        self.assertEqual((got["x_mm"], got["y_mm"]), (1000, 1000))
        self.assertEqual((got["vx_mm_s"], got["vy_mm_s"]), (-1000, 0))


class Api(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.folder.name), simulate=True))
        self.client = TestClient(create_app(self.hub), base_url="http://127.0.0.1")
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.folder.cleanup()

    def test_saving_a_layout_reaches_the_running_gateway(self):
        response = self.client.put(LAYOUT, json={"zones": [ZONE]})
        self.assertEqual(response.json()["version"], 1)
        state = self.client.get("/api/state").json()
        self.assertEqual(state["room"]["version"], 1)
        self.assertEqual(state["gateways"][0]["zones"][0]["state"], "unknown")

    def test_going_back_changes_the_room_without_adding_a_layout(self):
        self.client.put(LAYOUT, json={"zones": [ZONE]})
        self.client.put(LAYOUT, json={"zones": []})
        restored = self.client.post("/api/rooms/default/restore", json={"version": 1}).json()
        self.assertEqual((restored["version"], len(restored["zones"])), (1, 1))
        listed = self.client.get("/api/rooms/default/versions").json()
        self.assertEqual([(v["version"], v["in_use"]) for v in listed], [(1, True), (2, False)])
        self.assertEqual(self.client.get("/api/state").json()["gateways"][0]["zones"][0]["id"], "bed")
        self.assertEqual(self.hub.timeline.list("sim")[-1]["kind"], "room.restored")

    def test_going_back_to_an_unknown_layout_is_refused(self):
        self.assertEqual(self.client.post("/api/rooms/default/restore", json={"version": 9}).status_code, 404)

    def test_saving_the_layout_in_use_leaves_the_areas_as_they_are(self):
        self.client.put(LAYOUT, json={"zones": [ZONE]})
        engine = self.hub.states["sim"].zones
        engine.state["bed"] = "occupied"
        notes = len(self.hub.timeline.list("sim"))
        self.assertEqual(self.client.put(LAYOUT, json={"zones": [ZONE]}).json()["version"], 1)
        self.assertEqual(engine.state["bed"], "occupied")
        self.assertEqual(len(self.hub.timeline.list("sim")), notes)

    def test_a_new_room_starts_from_the_demo_zones_and_can_return_to_them(self):
        self.assertEqual(self.client.get(LAYOUT).json()["version"], 0)
        self.assertTrue(self.client.get("/api/state").json()["gateways"][0]["zones"])
        self.client.put(LAYOUT, json={"zones": []})
        restored = self.client.post("/api/rooms/default/template").json()
        self.assertEqual(restored["version"], 2)
        self.assertIn("walkway", [zone["id"] for zone in restored["zones"]])

    def test_bad_layouts_are_refused(self):
        for zones in ([{**ZONE, "x1": -.95}], [ZONE, ZONE], [{**ZONE, "kind": "kitchen"}], [{**ZONE, "id": "../x"}]):
            self.assertEqual(self.client.put(LAYOUT, json={"zones": zones}).status_code, 422)

    def test_a_designed_room_is_kept_and_can_be_undone(self):
        shape = {"outline": L_ROOM, "radar": {**DEFAULT_RADAR, "x": 1, "heading": 90}, "items": [{"type": "bed", "x": 1, "y": 1, "turn": 0}],
                 "openings": [{"type": "door", "wall": 1, "at": .5, "width": .9}]}
        self.assertIsNone(self.client.get(SHAPE).json()["shape"])
        self.assertEqual(self.client.put(SHAPE, json=shape).status_code, 200)
        self.assertEqual(self.client.get(SHAPE).json()["shape"]["items"][0]["type"], "bed")
        self.assertEqual(Rooms(Path(self.folder.name, "rooms")).radar()["heading"], 90)
        self.assertEqual(self.hub.states["sim"].radar_pose["heading"], 90)
        self.assertIsNone(self.client.delete(SHAPE).json()["shape"])
        self.assertEqual(self.hub.states["sim"].radar_pose, DEFAULT_RADAR)

    def test_the_radar_height_is_entered_in_any_unit_and_every_source_takes_it(self):
        self.assertEqual(self.client.get(HEIGHT).json(), {"height": DEFAULT_RADAR["height"], "unit": "m", "entered": False})
        answer = self.client.put(HEIGHT, json={"height": 62.5 * .0254, "unit": "in"})
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer.json(), {"height": 1.5875, "unit": "in", "entered": True})
        self.assertEqual(self.hub.states["sim"].radar_pose["height"], 1.5875)
        self.assertEqual(self.client.get(SHAPE).json()["radar"]["height"], 1.5875)
        self.assertIsNone(self.client.get(SHAPE).json()["shape"], "no room is drawn by it")
        check = next(c for c in self.client.get("/api/check").json() if c["name"] == "Radar height is set")
        self.assertTrue(check["good"])

    def test_a_radar_height_out_of_reach_or_in_an_unknown_unit_is_refused(self):
        for body in ({"height": .1}, {"height": 5}, {"height": 1.6, "unit": "yd"}, {"unit": "m"}):
            self.assertEqual(self.client.put(HEIGHT, json=body).status_code, 422, body)
        low = {"outline": L_ROOM, "radar": {**DEFAULT_RADAR, "height": .25}}
        self.assertEqual(self.client.put(SHAPE, json=low).status_code, 422, "a drawn room has the same limits")
        self.assertFalse(self.client.get(HEIGHT).json()["entered"])

    def test_going_back_to_the_sample_room_sets_the_drawn_room_aside(self):
        """Sixth review, 11/21: one click took the drawn room away for good."""
        shape = {"outline": L_ROOM, "radar": DEFAULT_RADAR, "items": [{"type": "bed", "x": 1, "y": 1, "turn": 0}]}
        self.client.put(SHAPE, json=shape)
        self.assertFalse(self.client.get(SHAPE).json()["previous"])
        self.client.delete(SHAPE)
        self.assertTrue(self.client.get(SHAPE).json()["previous"])
        back = self.client.post(SHAPE + "/previous")
        self.assertEqual(back.status_code, 200)
        self.assertEqual(self.client.get(SHAPE).json()["shape"]["items"][0]["type"], "bed")

    def test_a_room_saved_with_the_height_nobody_entered_leaves_it_not_entered(self):
        """Sixth review, 11/21: saving any room turned the default height into one entered, and the warning went."""
        self.assertEqual(self.client.put(SHAPE, json={"outline": L_ROOM, "radar": DEFAULT_RADAR}).status_code, 200)
        self.assertFalse(self.client.get(HEIGHT).json()["entered"])
        check = next(c for c in self.client.get("/api/check").json() if c["name"] == "Radar height is set")
        self.assertFalse(check["good"])
        self.client.put(SHAPE, json={"outline": L_ROOM, "radar": {**DEFAULT_RADAR, "height": 1.7}})
        self.assertTrue(self.client.get(HEIGHT).json()["entered"], "changed in the Room page, it was entered there")

    def test_a_door_off_its_wall_or_at_infinity_is_refused_and_the_room_still_reads(self):
        """Sixth review, 11/21: a door at Infinity was saved, and the Room page could never open again."""
        good = {"outline": L_ROOM, "radar": DEFAULT_RADAR, "openings": [{"type": "window", "wall": 1, "at": .5, "width": 2}]}
        self.assertEqual(self.client.put(SHAPE, json=good).status_code, 200)
        past = {**good, "openings": [{"type": "window", "wall": 1, "at": 2.5, "width": 2}]}   # wall 1 is 3 m long
        self.assertEqual(self.client.put(SHAPE, json=past).status_code, 422)
        far = '{"outline": [[0,0],[5,0],[5,3],[3,3],[3,5],[0,5]], "radar": %s, "openings": [{"type": "door", "wall": 1, "at": Infinity, "width": 1}]}'
        import json
        reply = self.client.put(SHAPE, content=far % json.dumps(DEFAULT_RADAR), headers={"Content-Type": "application/json"})
        self.assertEqual(reply.status_code, 422)
        self.assertEqual(self.client.get(SHAPE).status_code, 200)
        self.assertEqual(self.client.get(SHAPE).json()["shape"]["openings"][0]["at"], .5)

    def test_a_drawn_room_and_the_entered_height_are_one_height(self):
        self.client.put(HEIGHT, json={"height": 2.0, "unit": "ft"})
        self.client.put(SHAPE, json={"outline": L_ROOM, "radar": {**DEFAULT_RADAR, "height": 1.2}})
        self.assertEqual(self.client.get(HEIGHT).json(), {"height": 1.2, "unit": "ft", "entered": True})
        self.client.put(HEIGHT, json={"height": 1.5, "unit": "ft"})
        self.assertEqual(self.client.get(SHAPE).json()["shape"]["radar"]["height"], 1.5)
        self.assertEqual(self.hub.states["sim"].radar_pose["height"], 1.5)
        self.client.delete(SHAPE)
        self.assertEqual(self.hub.states["sim"].radar_pose["height"], 1.5, "the sample room keeps the height entered")

    def test_a_change_of_unit_alone_is_not_news(self):
        self.client.put(HEIGHT, json={"height": 1.6, "unit": "m"})
        self.client.put(HEIGHT, json={"height": 1.6, "unit": "cm"})
        told = [e for e in self.hub.timeline.list("sim") if e["kind"] == "room.radar_height"]
        self.assertEqual(len(told), 1, told)
        self.assertEqual(self.client.get(HEIGHT).json()["unit"], "cm")

    def test_impossible_rooms_are_refused(self):
        radar = DEFAULT_RADAR
        bowtie = [[0, 0], [4, 4], [4, 0], [0, 4]]
        doubled = [[0, 0], [4, 0], [4, 0], [4, 4], [0, 4]]
        for outline in (bowtie, doubled, [[0, 0], [.1, 0], [0, .1]], [[0, 0], [90, 0], [0, 90]], [[0, 0], [1, 0]]):
            self.assertEqual(self.client.put(SHAPE, json={"outline": outline, "radar": radar}).status_code, 422, outline)
        lost = {"outline": L_ROOM, "radar": radar, "openings": [{"type": "door", "wall": 9, "at": 0, "width": 1}]}
        self.assertEqual(self.client.put(SHAPE, json=lost).status_code, 422)

    def test_a_light_strip_is_kept_on_its_wall(self):
        strip = {"wall": 0, "at": 1, "length": 1.5, "height": .3, "leds": 60}
        saved = self.client.put(SHAPE, json={"outline": L_ROOM, "radar": DEFAULT_RADAR, "lights": [strip]})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(self.client.get(SHAPE).json()["shape"]["lights"], [strip])

    def test_a_strip_off_its_wall_is_refused(self):
        for strip in ({"wall": 9, "at": 0, "length": 1}, {"wall": 0, "at": 4, "length": 1.5}, {"wall": 0, "at": 0, "length": .05},
                      {"wall": 0, "at": 0, "length": 1, "leds": 0}):
            response = self.client.put(SHAPE, json={"outline": L_ROOM, "radar": DEFAULT_RADAR, "lights": [strip]})
            self.assertEqual(response.status_code, 422, strip)

    def test_a_room_saved_before_strips_has_none(self):
        self.client.put(SHAPE, json={"outline": L_ROOM, "radar": DEFAULT_RADAR})
        self.assertEqual(self.client.get(SHAPE).json()["shape"]["lights"], [])

    def test_unknown_room_is_refused(self):
        self.assertEqual(self.client.get("/api/rooms/other/layout").status_code, 404)

    def test_foreign_origin_cannot_change_the_room(self):
        response = self.client.put(LAYOUT, json={"zones": [ZONE]}, headers={"Origin": "https://example.com"})
        self.assertEqual(response.status_code, 403)

    def test_devices_lists_gateways_without_replay(self):
        self.hub.states["replay"] = self.hub.states["sim"]
        ids = [device["id"] for device in self.client.get("/api/devices").json()]
        self.assertEqual(ids.count("sim"), 2)
        self.assertEqual(self.client.get("/api/devices/nope/history").status_code, 404)


class History(unittest.IsolatedAsyncioTestCase):
    async def test_versions_and_restarts_come_back_after_the_hub_restarts(self):
        folder = tempfile.TemporaryDirectory()
        fake = FakeGateway(version=(0, 2, 0), hz=20)
        await fake.start()
        hub = Hub(Config(Path(folder.name), [f"127.0.0.1:{fake.port}"]))
        await hub.start()
        state = hub.states["gw-1"]
        for _ in range(100):
            if state.version:
                break
            await asyncio.sleep(.05)
        await fake.restart(swap_s=.2, wifi_s=.2, version=(0, 2, 1), confirm_after_s=.1)
        for _ in range(200):
            if state.restart and state.restart["frame_ms"]:
                break
            await asyncio.sleep(.05)
        await hub.stop()
        await fake.stop()

        hub = Hub(Config(Path(folder.name)))
        await hub.start()
        kinds = [entry["kind"] for entry in hub.timeline.history("gw-1", ("gateway.version", "gateway.updated"))]
        self.assertEqual(kinds[0], "gateway.updated")
        self.assertEqual(kinds.count("gateway.version"), 2)
        await hub.stop()
        folder.cleanup()


class HistoryList(unittest.IsolatedAsyncioTestCase):
    async def test_reconnecting_does_not_repeat_the_version(self):
        folder = tempfile.TemporaryDirectory()
        hub = Hub(Config(Path(folder.name)))
        await hub.start()
        for t_ms, version in enumerate(["0.2.0", "0.2.0", "0.2.1", "0.2.1", "0.2.0"]):
            hub.timeline.add("gw-1", "gateway.version", {"version": version}, t_ms, persist=True)
        listed = [entry["detail"]["version"] for entry in hub.history("gw-1")]
        self.assertEqual(listed, ["0.2.0", "0.2.1", "0.2.0"])
        await hub.stop()
        folder.cleanup()


class ReplayDrivesTheRoom(unittest.IsolatedAsyncioTestCase):
    """A recording runs the same zone and alert logic as a live gateway, on the recording's clock."""

    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        records = Path(self.folder.name, "rec")
        records.mkdir()
        self.records = records
        self.hub = Hub(Config(Path(self.folder.name, "data"), recordings=[records]))
        await self.hub.start()
        self.hub.save_layout([ZONE])
        # beds and bathrooms agreed: these recordings are written here, raw, and a raw recording is replayed with its
        # people only when nothing is withheld (B-157)
        self.hub.settings.update({"routines": {"night_on": True, "bathroom_on": True}})

    async def asyncTearDown(self):
        await self.hub.stop()
        self.folder.cleanup()

    def line(self, number, t_ms, **fields):
        return {"kind": p.HELLO, "gateway_boot_id": 5, "gateway_uptime_ms": t_ms, "gateway_seq": number,
                "received_unix_ms": t_ms, **fields}

    def frame(self, number, t_ms, targets):
        return self.line(number, t_ms, kind=p.TARGETS, source="live_radar", seq=number & 0xFFFF, frame=number,
                         targets=targets)

    async def play(self, lines):
        (self.records / "r.jsonl").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
        self.hub.start_replay("r.jsonl", 20)
        await self.hub.replay_task
        return [entry for entry in self.hub.timeline.list("replay")]

    async def test_a_walk_into_a_zone_shows_up_and_ending_makes_it_unknown(self):
        target = {"id": 1, "x_mm": 0, "y_mm": 3000, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0}
        entries = await self.play([self.frame(i, 1000 + i * 100, [target]) for i in range(10)])
        states = [e["detail"]["state"] for e in entries if e["kind"] == "zone.state"]
        self.assertEqual(states, ["occupied", "unknown"])
        self.assertIn("zone.entered", [e["kind"] for e in entries])

    async def test_agreement_withdrawn_while_paused_takes_the_people_out_at_once(self):
        """Review of P3M: a raw recording played with nights and bathroom visits agreed, paused, then nights withdrawn:
        the page still had the bed occupied and track 1, and nothing said they were hidden."""
        target = {"id": 1, "x_mm": 0, "y_mm": 3000, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0}   # in the bed
        lines = [self.frame(i, 1000 + i * 100, [target]) for i in range(600)]
        (self.records / "r.jsonl").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
        self.hub.start_replay("r.jsonl", 1)
        for _ in range(50):
            await asyncio.sleep(0.1)
            zones = self.hub.states["replay"].snapshot(self.hub.replay_source.at_ms or 0)["zones"]
            if zones and zones[0]["state"] == "occupied":
                break
        self.hub.replay_source.pause(True)
        self.assertEqual(zones[0]["tracks"], [1], "shown while both are agreed")
        self.hub.update_settings({"routines": {"night_on": False}})
        for _ in range(50):
            await asyncio.sleep(0.1)
            if self.hub.replay_hidden:
                break
        at = self.hub.replay_source.at_ms
        zones = self.hub.states["replay"].snapshot(at)["zones"]
        self.assertTrue(self.hub.replay_hidden, "the page is told they are hidden")
        self.assertEqual(zones[0]["tracks"], [], "nobody in the bed any more")
        self.assertNotEqual(zones[0]["state"], "occupied")
        self.assertTrue(self.hub.snapshot()["replay"]["paused"], "still paused")
        self.hub.stop_replay()

    async def test_agreement_withdrawn_after_a_recording_ended_takes_its_events_out(self):
        """Review of P3N: ended, the replay's bed events were still in its History after nights were withdrawn."""
        target = {"id": 1, "x_mm": 0, "y_mm": 3000, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0}
        entries = await self.play([self.frame(i, 1000 + i * 100, [target]) for i in range(10)])
        self.assertIn("zone.entered", [e["kind"] for e in entries])
        self.assertFalse(self.hub.replay_running())
        self.hub.update_settings({"routines": {"night_on": False}})
        self.assertEqual(self.hub.timeline.list("replay"), [])
        self.assertEqual([z["tracks"] for z in self.hub.states["replay"].snapshot(10**12)["zones"]], [[]])
        self.assertFalse(self.hub.replay_running(), "ended, it stays ended")

    async def test_agreement_withdrawn_tells_open_pages_to_let_go_of_the_replay(self):
        """Review of P3O: the Hub cleared the replay, and an open page still showed its bed events in Recent."""
        target = {"id": 1, "x_mm": 0, "y_mm": 3000, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0}
        await self.play([self.frame(i, 1000 + i * 100, [target]) for i in range(10)])
        page = self.hub.subscribe()
        self.hub.update_settings({"routines": {"night_on": False}})
        told = []
        while not page.empty():
            told.append(page.get_nowait().get("type"))
        self.assertIn("replay_reset", told)

    async def test_a_reset_a_slow_page_missed_is_in_the_next_state(self):
        """Review of P3P: the replay run again filled a page's queue, and replay_reset went with the old messages."""
        target = {"id": 1, "x_mm": 0, "y_mm": 3000, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0}
        await self.play([self.frame(i, 1000 + i * 100, [target]) for i in range(10)])
        before = self.hub.snapshot()["replay"].get("version")
        self.assertIsNotNone(before)
        page = self.hub.subscribe()
        self.hub.update_settings({"routines": {"night_on": False}})
        for i in range(300):   # the page reads nothing meanwhile
            self.hub._publish({"type": "frame", "i": i})
        told = []
        while not page.empty():
            told.append(page.get_nowait())
        self.assertNotIn("replay_reset", [message.get("type") for message in told])
        self.assertNotEqual(self.hub.snapshot()["replay"].get("version"), before, "the next state says so")

    async def test_a_hub_started_again_says_another_replay(self):
        """Review of P3Q: a Hub started again counts its resets from 0 again, and a page that knew 0 kept the earlier
        Hub's replay events in History."""
        again = Hub(Config(Path(self.folder.name, "data2"), recordings=[self.records]))
        self.assertTrue(self.hub.snapshot()["replay"].get("version"))
        self.assertNotEqual(again.replay_version, self.hub.snapshot()["replay"].get("version"))

    def test_an_answer_asked_before_the_reset_is_not_shown(self):
        from tests.test_care_words import runtime
        from tests.test_review15 import run_js
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        out = run_js("replay_late.js", "app.js")
        self.assertEqual(out["late"], {"timeline": [], "shown": []}, "the bed events asked for before stay out")
        self.assertEqual(out["same"], {"timeline": ["Someone entered Bed"], "shown": [["Someone entered Bed"]]})
        self.assertEqual(out["alertsLate"], {"rows": [], "table": 0}, "the alarms asked for before stay out")
        self.assertEqual(out["alertsSame"], {"rows": ["Someone entered Bed"], "table": 1})
        self.assertEqual(out["failedFetch"], {"threw": False, "calls": ["cleared", "events", "alerts"]},
                         "Recent not answered: History and its Alerts are still asked for (review of P3R)")
        self.assertEqual(out["failedRead"], {"threw": False, "calls": ["cleared", "events", "alerts"]})
        self.assertEqual(out["histories"], {"history": ["gw-2 board"], "shown": [["gw-2", ["gw-2 board"]]]},
                         "a room's device history answered after another was chosen stays off it (review of P3T)")
        self.assertEqual(out["hanging"], {"threw": False, "calls": ["cleared", "events", "alerts"]},
                         "Recent not answering yet: History and its Alerts are asked for meanwhile (review of P3S)")
        self.assertEqual(out["versions"], [0, 0, 1, 1, 2, 2, 3, 4, 4, 4, 5, 6, 7],
                         "each new one lets go once, told or seen in a state; a Hub before versions once, or when it tells")

    def test_an_open_page_told_of_a_reset_lets_go_of_the_replay(self):
        from tests.test_care_words import runtime
        from tests.test_review15 import run_js
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        self.assertEqual(run_js("replay_reset.js", "app.js"), {"replay": [["replay", None]], "gw-1": []})

    async def test_agreement_withdrawn_with_the_recording_gone_still_takes_the_people_out(self):
        """Review of P3N: paused, its recording no longer to be found, the old replay stayed with the bed occupied."""
        target = {"id": 1, "x_mm": 0, "y_mm": 3000, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0}
        lines = [self.frame(i, 1000 + i * 100, [target]) for i in range(600)]
        (self.records / "r.jsonl").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
        self.hub.start_replay("r.jsonl", 1)
        for _ in range(50):
            await asyncio.sleep(0.1)
            zones = self.hub.states["replay"].snapshot(self.hub.replay_source.at_ms or 0)["zones"]
            if zones and zones[0]["state"] == "occupied":
                break
        self.hub.replay_source.pause(True)
        from unittest import mock
        with mock.patch.object(self.hub, "recordings", lambda: {}):   # no longer to be found
            self.hub.update_settings({"routines": {"night_on": False}})
        await asyncio.sleep(0.2)
        self.assertFalse(self.hub.replay_running(), "stopped")
        self.assertEqual(self.hub.timeline.list("replay"), [])
        self.assertEqual([z["tracks"] for z in self.hub.states["replay"].snapshot(10**12)["zones"]], [[]])

    async def test_silence_mid_recording_never_reads_empty(self):
        lines = [self.frame(i, 1000 + i * 100, []) for i in range(5)]
        lines += [self.line(5 + i, 2000 + i * 1000) for i in range(30)]
        entries = await self.play(lines)
        self.assertNotIn("empty", [e["detail"]["state"] for e in entries if e["kind"] == "zone.state"])

    async def test_a_recorded_wave_reaches_the_curtain_rule_but_moves_nothing_real(self):
        self.hub.settings.update({"curtain_wave": {"anywhere": True}})
        target = {"id": 1, "x_mm": 0, "y_mm": 3000, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0}
        lines = []
        for i, symbol in enumerate("..++...--...++...--...." * 2):
            speed = {"+": 1.6, "-": -1.6, ".": 0}[symbol]
            motion = {"track": 1, "near": 6, "toward": int(speed < 0), "away": int(speed > 0), "mean_m_s": speed, "height_m": 0, "top_m": 0}
            lines.append(self.frame(i, 1000 + i * 100, [target]) | {"motion": motion})
        kinds = [entry["kind"] for entry in await self.play(lines)]
        self.assertIn("gesture.wave", kinds)
        self.assertIn("service.curtain", kinds)
        self.assertFalse(self.hub.snapshot()["gateways"][-1]["services"]["carried_out"])

    async def test_a_recording_of_a_poor_link_raises_the_alert(self):
        diag = {"kind": p.BLE_DIAGNOSTICS, "role": "radar", "link": "subscribed", "source": "live_radar", "mtu": 247,
                "node_boot_id": 1, "link_epoch": 1, "packets_rx": 0, "node_seq_gaps": 0, "node_duplicates": 0,
                "node_out_of_order": 0, "malformed": 0, "queue_drops": 0}
        lines = []
        for second in range(30):
            t_ms = 1000 + second * 1000
            lines.append(self.line(len(lines), t_ms, **diag))
            for step in range(3):
                lines.append(self.frame(len(lines), t_ms + step * 300, []))
        entries = await self.play(lines)
        self.assertIn("frames_low", [e["detail"].get("key") for e in entries if e["kind"] == "alert.raised"])


if __name__ == "__main__":
    unittest.main()
