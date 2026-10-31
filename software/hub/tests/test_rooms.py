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
from s2i_hub.rooms import Rooms
from s2i_hub.sources.fake_gateway import FakeGateway

ZONE = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -1, "y0": 2, "x1": 1, "y1": 4}
LAYOUT = "/api/rooms/default/layout"


class RoomFiles(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)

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

    async def test_silence_mid_recording_never_reads_empty(self):
        lines = [self.frame(i, 1000 + i * 100, []) for i in range(5)]
        lines += [self.line(5 + i, 2000 + i * 1000) for i in range(30)]
        entries = await self.play(lines)
        self.assertNotIn("empty", [e["detail"]["state"] for e in entries if e["kind"] == "zone.state"])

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
