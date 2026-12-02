"""End to end over real TCP: fake gateway -> gateway source -> Hub -> REST and WebSocket."""
import asyncio
from datetime import datetime
import json
import sys
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.api import create_app
from s2i_hub.hub import Config, Hub
from s2i_hub.sources.fake_gateway import FakeGateway
from s2i_hub.sources.gateway import GatewaySource
from s2i_hub.rooms import DEFAULT_RADAR
from s2i_hub.settings import DEFAULTS, merged
from s2i_hub.state import GatewayState


async def wait_for(condition, timeout=8):
    for _ in range(int(timeout / .05)):
        if condition():
            return
        await asyncio.sleep(.05)
    raise AssertionError("Condition not reached in time")


class GatewayEndToEnd(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.fake = FakeGateway(version=(0, 2, 0), hz=20)
        await self.fake.start()

    async def asyncTearDown(self):
        await self.hub.stop()
        await self.fake.stop()
        self.folder.cleanup()

    async def start_hub(self):
        self.hub = Hub(Config(Path(self.folder.name), [f"127.0.0.1:{self.fake.port}"]))
        await self.hub.start()
        self.state = self.hub.states["gw-1"]

    def kinds(self):
        return [e["kind"] for e in self.hub.timeline.list("gw-1")]

    async def test_frames_version_and_records_arrive(self):
        await self.start_hub()
        await wait_for(lambda: self.state.frame and self.state.version)
        self.assertEqual(self.state.version, "0.2.0")
        self.assertEqual(self.state.source, "synthetic")
        self.assertIn("link.connected", self.kinds())
        await wait_for(lambda: self.state.radar.link == "subscribed")
        self.assertTrue(self.hub.recorder.drain())   # written by the recording thread (review P3B)
        line = next(Path(self.folder.name, "records").glob("gw-1-*.jsonl")).read_text(encoding="utf-8").splitlines()[0]
        self.assertIn("received_unix_ms", json.loads(line))

    async def test_a_light_command_reaches_the_gateway_and_its_ack_comes_back(self):
        await self.start_hub()
        await wait_for(lambda: self.state.connected and self.fake.registered)
        seq = self.hub.light("gw-1", 0b0011, 40, (255, 160, 60))
        await wait_for(lambda: self.state.light_ack and self.state.light_ack["seq"] == seq)
        sent = self.fake.lights[-1]
        self.assertEqual((sent["command_seq"], sent["mask"], sent["brightness"], sent["red"], sent["green"], sent["blue"]),
                         (seq, 0b0011, 40, 255, 160, 60))
        self.assertEqual(self.state.light_ack["result"], 0)

    async def test_the_scene_reaches_the_light_node_and_the_alarm_takes_over(self):
        await self.start_hub()
        director = self.hub.directors["gw-1"]
        await wait_for(lambda: director.online and self.fake.lights)
        self.assertEqual(self.fake.lights[-1]["brightness"], 0)   # the Hub starts the strip off
        scene = {"on": True, "effect": "wave", "color": [10, 20, 30], "color2": [0, 0, 0], "brightness": 45, "speed": 99,
                 "segments": [2, 3], "reverse": True}
        self.hub.update_settings({"lights": {"scene": scene}})
        await wait_for(lambda: self.fake.lights[-1].get("effect") == "wave")
        sent = self.fake.lights[-1]
        self.assertEqual((sent["mask"], sent["brightness"], sent["speed"], sent["param"]), (0b0110, 45, 99, 1))
        await wait_for(lambda: director.pending is None)
        self.hub._notes(self.state, [("care.alert", {"track": 7, "floor": True, "still_s": 60})], 0)
        await wait_for(lambda: self.fake.lights[-1].get("effect") == "blink")
        self.assertEqual((self.fake.lights[-1]["red"], self.fake.lights[-1]["green"]), (255, 0))
        self.assertEqual(self.hub.snapshot()["gateways"][0]["lights"]["wanted"], "alarm")

    async def test_closing_down_turns_the_strip_off_even_over_the_alarm(self):
        await self.start_hub()
        director = self.hub.directors["gw-1"]
        await wait_for(lambda: director.online and self.fake.lights)
        self.hub._notes(self.state, [("care.alert", {"track": 7, "floor": True, "still_s": 60})], 0)
        await wait_for(lambda: self.fake.lights[-1].get("effect") == "blink")
        done = await self.hub.close_down()
        self.assertEqual(self.fake.lights[-1]["brightness"], 0)
        self.assertEqual(done, {"lights_off": ["gw-1"], "lights_not_answering": [], "model_released": False,
                                "model_unsure": False})

    async def test_closing_down_tells_staff_nobody_is_watching_the_room(self):
        """Fifth review, 11/21: closed, the Hub stopped looking for falls without a word to anyone."""
        await self.start_hub()
        told = []

        async def send(notify_settings, title, message, urgent=False):
            told.append((title, urgent))
            return [("ntfy", None)]

        with mock.patch("s2i_hub.hub.notify.send", send):
            await self.hub.close_down()
            self.assertEqual(told, [], "nothing set up, nobody told")
            self.hub.settings.update({"notify": {"ntfy_url": "https://ntfy.example/room"}})
            await self.hub.close_down()
        self.assertEqual(told, [("FallSentry stopped watching Demo room", False)])

    async def test_checks_and_alerts_go_to_the_gateway_for_memfault(self):
        await self.start_hub()
        await wait_for(lambda: self.state.connected and self.fake.registered)
        self.hub._notes(self.state, [("care.check", {"track": 7, "floor": False, "abrupt": False, "x": 1.2, "y": 2.5, "still_s": 900}),
                                     ("care.alert", {"track": 7, "floor": True, "abrupt": True, "x": 1.2, "y": 2.5, "still_s": 60}),
                                     ("care.check", {"rule": "sleep", "place": "bed", "zone": "z1", "name": "Bed", "track": 3, "still_s": 4000}),
                                     ("care.cleared", {"track": 7, "reason": "moving"})], 0)
        await wait_for(lambda: len(self.fake.care) == 3)
        self.assertEqual([(m["event"], m["cause"], m["sudden"]) for m in self.fake.care],
                         [("check", "still", False), ("alert", "floor", True), ("check", "rest", False)])

    async def test_a_replay_tells_memfault_nothing(self):
        await self.start_hub()
        await wait_for(lambda: self.state.connected and self.fake.registered)
        self.state.kind = "replay"
        self.hub._notes(self.state, [("care.alert", {"track": 7, "floor": True, "still_s": 60})], 0)
        self.state.kind = "gateway"
        self.hub.directors["gw-1"].concerns.clear()   # the strip took the alarm; a command by hand is refused over it
        self.hub.light("gw-1", 1, 10, (1, 1, 1))   # sent after it, so once it is in, the alert would have been too
        await wait_for(lambda: any(m.get("brightness") == 10 for m in self.fake.lights))
        self.assertEqual(self.fake.care, [])

    async def test_no_light_command_by_hand_over_a_check_in_or_an_alarm(self):
        """Backend review, 11/21: brightness 0 by hand under the alarm left the strip dark, and the red never came back."""
        await self.start_hub()
        director = self.hub.directors["gw-1"]
        await wait_for(lambda: director.online and self.fake.lights)
        open_ = {}   # what the room has open, as the care watch would say: the once-a-second sync follows it
        with mock.patch.object(self.state, "open_concerns", lambda: dict(open_)):
            open_[(None, 7, None)] = "alert"
            self.hub._notes(self.state, [("care.alert", {"track": 7, "floor": True, "still_s": 60})], 0)
            await wait_for(lambda: self.fake.lights[-1].get("effect") == "blink")
            with self.assertRaisesRegex(ValueError, "alarm"):
                self.hub.light("gw-1", 0b1111, 0, (0, 0, 0))
            open_.clear()
            self.hub._notes(self.state, [("care.cleared", {"track": 7, "reason": "moving"})], 0)
            self.hub.light("gw-1", 1, 10, (1, 1, 1))

    async def test_no_light_command_without_a_gateway(self):
        await self.start_hub()
        with self.assertRaises(ValueError):
            self.hub.light("gw-9", 1, 10, (1, 1, 1))
        await self.fake.stop()
        await wait_for(lambda: not self.state.connected)
        with self.assertRaisesRegex(ValueError, "not connected"):
            self.hub.light("gw-1", 1, 10, (1, 1, 1))

    async def test_update_is_followed_from_loss_to_first_frame(self):
        await self.start_hub()
        await wait_for(lambda: self.state.frame and self.state.version)
        await self.fake.restart(swap_s=.2, wifi_s=.2, version=(0, 2, 1), confirm_after_s=1.5)
        await wait_for(lambda: self.state.restart and self.state.restart["frame_ms"])
        await wait_for(lambda: self.state.confirmed)
        record = self.state.restart
        self.assertTrue(record["updated"])
        self.assertEqual((record["version_before"], record["version_after"]), ("0.2.0", "0.2.1"))
        self.assertGreater(record["booted_ms"], record["lost_ms"])
        for kind in ("gateway.rebooted", "gateway.version", "radar.first_frame", "gateway.updated", "gateway.confirmed"):
            self.assertIn(kind, self.kinds())

    async def test_gateway_that_does_not_know_the_request_keeps_streaming(self):
        self.fake.answers_info = False
        await self.start_hub()
        await wait_for(lambda: self.state.frame, timeout=15)   # no word of its software: the 10 s wait (B-154)
        await wait_for(lambda: self.state.info_silent)
        self.assertEqual(self.fake.rejected, 1)
        self.assertEqual(self.state.snapshot(0)["gateway"]["version_state"], "unreported")

    async def test_dropped_session_reconnects(self):
        await self.start_hub()
        await wait_for(lambda: self.state.frame)
        self.fake.drop_client()
        await wait_for(lambda: "link.lost" in self.kinds())
        await wait_for(lambda: self.kinds().count("link.connected") == 2)
        self.assertEqual(self.state.restarts, 0)

    async def test_the_light_strip_is_driven_again_after_the_gateway_reconnects(self):
        await self.start_hub()
        director = self.hub.directors["gw-1"]
        await wait_for(lambda: director.online and self.fake.lights)
        self.fake.drop_client()   # the strip stays connected to the gateway all the while
        await wait_for(lambda: "link.lost" in self.kinds())
        await wait_for(lambda: self.kinds().count("link.connected") == 2)
        await wait_for(lambda: director.online)
        self.hub._notes(self.state, [("care.alert", {"track": 7, "floor": True, "still_s": 60})], 0)
        await wait_for(lambda: self.fake.lights[-1].get("effect") == "blink")

    async def test_second_receiver_is_told_the_gateway_is_busy(self):
        await self.start_hub()
        await wait_for(lambda: self.state.frame)
        other = Hub(Config(Path(self.folder.name, "other"), [f"127.0.0.1:{self.fake.port}"]))
        await other.start()
        await wait_for(lambda: "another receiver" in other.states["gw-1"].error)
        self.assertFalse(other.states["gw-1"].connected)
        await other.stop()

    async def test_timeline_survives_a_restart_of_the_hub(self):
        await self.start_hub()
        await wait_for(lambda: self.kinds())
        before = self.kinds()
        await self.hub.stop()
        await self.start_hub()
        self.assertEqual(self.kinds()[:len(before)], before)


class ReplayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.records = Path(self.folder.name, "rec")
        self.records.mkdir()
        self.hub = Hub(Config(Path(self.folder.name, "data"), recordings=[self.records]))
        await self.hub.start()

    async def asyncTearDown(self):
        await self.hub.stop()
        self.folder.cleanup()

    def write(self, name, lines):
        (self.records / name).write_text("\n".join(json.dumps(line) for line in lines), encoding="utf-8")

    async def test_live_recording_is_relabelled_and_keeps_its_time(self):
        base = {"gateway_boot_id": 5, "gateway_uptime_ms": 900}
        target = {**base, "kind": p.TARGETS, "source": "live_radar", "seq": 0, "frame": 1, "targets": [{"id": 1}]}
        self.write("a.jsonl", [{**target, "gateway_seq": 0, "received_unix_ms": 1000},
                               {**target, "gateway_seq": 1, "frame": 2, "received_unix_ms": 1100}])
        self.hub.start_replay("a.jsonl", 20)
        await self.hub.replay_task
        state = self.hub.states["replay"]
        self.assertEqual(state.source, "replay")
        self.assertEqual(state.frame["frame"], 2)
        self.assertEqual(state.frame["t_ms"], 1100)
        self.assertFalse(state.connected)

    async def test_frame_only_lines_work(self):
        self.write("b.jsonl", [{"frame": i, "targets": []} for i in range(3)])
        self.hub.start_replay("b.jsonl", 20)
        await self.hub.replay_task
        self.assertEqual(self.hub.states["replay"].frame["frame"], 2)

    async def test_recorded_silence_shows_as_a_lost_link(self):
        base = {"kind": p.HELLO, "gateway_boot_id": 5, "gateway_uptime_ms": 1}
        self.write("c.jsonl", [{**base, "gateway_seq": 0, "received_unix_ms": 1000},
                               {**base, "gateway_seq": 1, "received_unix_ms": 7000}])
        self.hub.start_replay("c.jsonl", 20)
        await self.hub.replay_task
        kinds = [e["kind"] for e in self.hub.timeline.list("replay")]
        self.assertEqual(kinds, ["link.connected", "link.lost", "link.connected", "link.lost"])

    async def test_a_replay_replaced_before_its_end_says_nothing_to_the_next(self):
        """Review C1-16, B-108: another recording started while one played: the old one's end, "Replay finished", went
        to the new one's state."""
        target = {"kind": p.TARGETS, "gateway_boot_id": 5, "gateway_uptime_ms": 900, "source": "live_radar", "seq": 0,
                  "targets": []}
        lines = [{**target, "gateway_seq": i, "frame": i, "received_unix_ms": 1000 + i * 100} for i in range(100)]
        self.write("e.jsonl", lines)
        self.write("f.jsonl", lines)
        said = []
        heard = self.hub.on_connection
        self.hub.on_connection = lambda gateway_id, connected, detail="", t_ms=None: (
            said.append((detail, self.hub.replay_name)), heard(gateway_id, connected, detail, t_ms))
        self.hub.start_replay("e.jsonl", 1)
        await asyncio.sleep(.05)
        self.hub.start_replay("f.jsonl", 1)
        for _ in range(5):
            await asyncio.sleep(0)
        self.assertNotIn("Replay finished", [detail for detail, _ in said])
        self.hub.stop_replay()
        await asyncio.gather(self.hub.replay_task, return_exceptions=True)
        self.assertEqual([name for detail, name in said if detail == "Replay finished"], ["f.jsonl"], "its own end")

    async def test_replay_does_not_touch_the_persistent_timeline(self):
        self.write("d.jsonl", [{"frame": 1, "targets": []}])
        self.hub.start_replay("d.jsonl", 20)
        await self.hub.replay_task
        # only the Hub's own start (hub.started, review of 11/23) is kept
        self.assertEqual(self.hub.timeline.db.execute("SELECT COUNT(*) FROM timeline WHERE gateway != 'hub'").fetchone()[0], 0)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.folder.name), simulate=True))
        self.client = TestClient(create_app(self.hub), base_url="http://127.0.0.1")
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.folder.cleanup()

    def test_quit_closes_down_then_stops_the_hub_and_no_other_site_can_ask(self):
        stopped = []
        self.hub.on_quit = lambda: stopped.append(True)
        self.assertEqual(self.client.post("/api/quit", headers={"Origin": "http://example.com"}).status_code, 403)
        self.assertEqual(stopped, [])
        done = self.client.post("/api/quit")
        self.assertEqual(done.status_code, 202)
        self.assertEqual(stopped, [True])
        self.assertEqual(set(done.json()), {"lights_off", "lights_not_answering", "model_released", "model_unsure"})

    def test_staff_are_told_again_until_someone_says_they_looked(self):
        """SRS-05: an alert repeats until someone acknowledges it; one message was all there was (UI review, 11/21)."""
        from s2i_hub.hub import TELL_AGAIN_MS
        sim = self.hub.states["sim"]
        sent = []
        tell = self.hub._tell_again   # called by hand here; the Hub's own ticks are kept out (_no_reminders)
        self._no_reminders()
        self.hub._deliver = lambda state, title, message, urgent, **kwargs: sent.append(title)
        with mock.patch.object(sim, "concern", return_value={"stage": "alert"}):
            self.hub._notes(sim, [("care.alert", {"track": 2, "floor": True, "still_s": 60})], 0)
            tell(sim, TELL_AGAIN_MS - 1)
            self.assertEqual(len(sent), 1)
            tell(sim, TELL_AGAIN_MS)
            self.assertEqual(sent[-1], "Practice: Still needs help: Demo room")
            self.assertEqual(self.client.get("/api/state").json()["gateways"][0]["told"]["times"], 2)
        again = [e["detail"] for e in self.hub.timeline.list("sim") if e["kind"] == "alert.told_again"]
        self.assertEqual(again, [{"times": 2, "open_min": 5, "alert": 1}], "whose reminder it is too (review of P3AI)")
        with mock.patch.object(sim, "concern", return_value=None):
            tell(sim, 2 * TELL_AGAIN_MS)
        self.assertNotIn("sim", self.hub.told)
        self.assertEqual(len(sent), 2)

    def test_alerts_lists_each_concern_with_how_fast_it_was_answered(self):
        sim = self.hub.states["sim"]
        # after this Hub started: a concern open at a start is ended by it (review of 11/23, B-020)
        now = next(e["t_ms"] for e in self.hub.timeline.entries if e["kind"] == "hub.started") + 60_000
        self.hub._deliver = lambda *args, **kwargs: None
        self.hub._notes(sim, [("care.check", {"track": 2, "floor": True, "still_s": 20})], now - 60_000)
        self.hub._notes(sim, [("care.alert", {"track": 2, "floor": True, "still_s": 60})], now - 20_000)
        self.hub._notes(sim, [("care.cleared", {"track": 2, "floor": True, "reason": "acknowledged", "by": "Li"})], now)
        rows = self.client.get("/api/incidents?gateway=sim&days=1").json()
        self.assertEqual([(r["rule"], r["by"], r["end_ms"] - r["alarm_ms"]) for r in rows], [("care", "Li", 20_000)])
        self.assertEqual(self.client.get("/api/incidents?gateway=nope").status_code, 404)

    def test_a_call_for_help_told_again_on_its_own_is_a_row_in_alerts(self):
        """Review of P3AG: told again with only the rehearsal's alarm open, a real alarm of its own, looked at by Night
        staff; Alerts showed only the fall's row, ended upright."""
        sim = self.hub.states["sim"]
        now = next(e["t_ms"] for e in self.hub.timeline.entries if e["kind"] == "hub.started") + 200_000
        self.hub._deliver = lambda *args, **kwargs: None
        with mock.patch.object(sim, "kind", "gateway"):
            with mock.patch.object(self.hub, "_judge_rehearsal", side_effect=[True, False, False]):
                self.hub._notes(sim, [("care.alert", {"track": 2, "floor": True, "still_s": 120})], now - 46_600)
                self.hub._notes(sim, [("care.called_again", {"track": None})], now - 45_000)
                self.hub._notes(sim, [("care.cleared", {"track": 2, "floor": True, "reason": "upright"})], now - 32_000)
            self.hub.help_open.add("sim")
            self.hub.acknowledge_care("sim", by="Night staff")
            self.hub.acknowledge_care("sim", by="Someone else")   # pressed again: kept once
        rows = self.client.get("/api/incidents?gateway=sim&days=1").json()
        voice = [r for r in rows if r["voice"]]
        self.assertEqual([(r["by"], r["reason"]) for r in voice], [("Night staff", "acknowledged")], rows)
        self.assertEqual([r["reason"] for r in rows if not r["voice"]], ["upright"])

    def test_a_raised_call_stays_open_in_alerts_until_its_own_answer(self):
        """Review of P3AH: another call for help, then care switched off, ended the raised call's row as "off"."""
        sim = self.hub.states["sim"]
        now = next(e["t_ms"] for e in self.hub.timeline.entries if e["kind"] == "hub.started") + 600_000
        self.hub._deliver = lambda *args, **kwargs: None
        with mock.patch.object(sim, "kind", "gateway"):
            with mock.patch.object(self.hub, "_judge_rehearsal", side_effect=[True, False, False, False, False]):
                self.hub._notes(sim, [("care.alert", {"track": 2, "floor": True, "still_s": 120})], now - 343_600)
                self.hub._notes(sim, [("care.called_again", {"track": None})], now - 342_000)
                self.hub._notes(sim, [("care.cleared", {"track": 2, "floor": True, "reason": "upright"})], now - 324_500)
                self.hub._notes(sim, [("care.alert", {"track": None, "voice": "help", "still_s": 0})], now - 301_000)
                self.hub._notes(sim, [("care.cleared", {"track": None, "reason": "off"})], now - 300_000)
            rows = self.client.get("/api/incidents?gateway=sim&days=1").json()
            raised = [r for r in rows if r["voice"] and r["end_ms"] is None]
            self.assertEqual(len(raised), 1, rows)
            self.hub.help_open.add("sim")
            self.hub.acknowledge_care("sim", by="Night staff")
        rows = self.client.get("/api/incidents?gateway=sim&days=1").json()
        voice = sorted((r["reason"], r["by"]) for r in rows if r["voice"])
        self.assertEqual(voice, [("acknowledged", "Night staff"), ("off", None)], rows)

    def test_each_alarms_row_counts_its_own_reminders(self):
        """Review of P3AI: a later fall's reminder was counted to the raised call's row too."""
        sim = self.hub.states["sim"]
        now = next(e["t_ms"] for e in self.hub.timeline.entries if e["kind"] == "hub.started") + 900_000
        self.hub._deliver = lambda *args, **kwargs: None
        with mock.patch.object(sim, "kind", "gateway"):
            with mock.patch.object(self.hub, "_judge_rehearsal", side_effect=[True, False, False, False]):
                self.hub._notes(sim, [("care.alert", {"track": 2, "floor": True, "still_s": 120})], now - 486_600)
                self.hub._notes(sim, [("care.called_again", {"track": None})], now - 485_000)
                self.hub._notes(sim, [("care.cleared", {"track": 2, "floor": True, "reason": "upright"})], now - 467_500)
                self.hub._notes(sim, [("care.alert", {"track": 5, "floor": True, "still_s": 120, "lineage": 50,
                                                      "began_ms": now - 420_000})], now - 299_600)
            fall = self.hub.told["sim"]["alert"]
            self.hub._notes(sim, [("alert.told_again", {"times": 3, "open_min": 5, "alert": fall})], now)
        rows = self.client.get("/api/incidents?gateway=sim&days=1").json()
        told = sorted((r["voice"], r["told"]) for r in rows if r["end_ms"] is None)
        self.assertEqual(told, [(False, 2), (True, 1)], rows)

    def test_reminders_go_back_to_the_call_when_the_fall_that_took_them_ends(self):
        """Review of P3AJ: a later fall took the reminders and got up; the next reminder went under the fall's ended id,
        counted to no row."""
        from s2i_hub.hub import TELL_AGAIN_MS
        sim = self.hub.states["sim"]
        now = next(e["t_ms"] for e in self.hub.timeline.entries if e["kind"] == "hub.started") + 1_200_000
        delivered = []
        self.hub._deliver = lambda st, title, message, urgent, care=False, alert=None, **rest: delivered.append((title, alert))
        with mock.patch.object(sim, "kind", "gateway"):
            with mock.patch.object(self.hub, "_judge_rehearsal", side_effect=[True, False, False, False, False]):
                self.hub._notes(sim, [("care.alert", {"track": 2, "floor": True, "still_s": 120})], now - 486_600)
                self.hub._notes(sim, [("care.called_again", {"track": None})], now - 485_000)
                call = self.hub.told["sim"]["alert"]
                self.hub.help_open.add("sim")   # heard and unanswered (as _judge_rehearsal keeps it)
                self.hub._notes(sim, [("care.cleared", {"track": 2, "floor": True, "reason": "upright"})], now - 467_500)
                fall = {"track": 5, "floor": True, "still_s": 120, "lineage": 50, "began_ms": now - 420_000}
                self.hub._notes(sim, [("care.alert", dict(fall))], now - 299_600)
                self.hub._notes(sim, [("care.cleared", {**fall, "reason": "upright"})], now - 275_500)
            self.assertEqual(self.hub.told["sim"]["alert"], call)
            with mock.patch.object(sim, "concern", return_value=None):
                self.hub._tell_again(sim, self.hub.told["sim"]["last_ms"] + TELL_AGAIN_MS)
        self.assertEqual(delivered[-1][1], call, delivered)
        again = [e["detail"].get("alert") for e in self.hub.timeline.entries
                 if e["kind"] == "alert.told_again" and e.get("gateway") == "sim"]
        self.assertEqual(again[-1:], [call], "kept under the call's id")
        rows = self.client.get("/api/incidents?gateway=sim&days=1").json()
        self.assertEqual([(r["told"], r["end_ms"]) for r in rows if r["voice"]], [(2, None)], rows)

    def test_back_to_a_rehearsals_alarm_the_page_and_the_voice_read_the_same(self):
        """Review of P3AL: back to the rehearsal's alarm (1), the page read the ended real one's (2) messages."""
        self._back_to_rehearsal(practice_went=True)

    def test_back_to_a_rehearsals_alarm_that_failed_the_page_says_it_failed(self):
        self._back_to_rehearsal(practice_went=False)

    def test_back_to_a_rehearsals_alarm_with_no_answer_yet_the_page_shows_none(self):
        self._back_to_rehearsal(practice_went=None)

    def test_back_to_an_alarm_still_waiting_for_its_answer_the_page_says_it_is_trying(self):
        """Review of P3AM: gone back to an alarm (rehearsal's or real) whose first message had no answer yet, the API
        said nothing of it and the page said staff had been told, while the voice said it was trying."""
        self.client.put("/api/settings", json={"notify": {"ntfy_url": "https://ntfy.sh/s2i-test"}})
        for first_rehearsal in (True, False):
            with self.subTest(first_rehearsal=first_rehearsal):
                self.hub.told.pop("sim", None)
                self.hub.alert_of.pop("sim", None)
                self._back_to_rehearsal(practice_went=None, first_rehearsal=first_rehearsal)
                shown = self.client.get("/api/state").json()["gateways"][0]
                self.assertEqual((shown["alert_state"], shown["staff_last"]), ("trying", None))

    def test_ways_set_up_or_taken_away_during_an_alarm_leave_what_became_of_its_message(self):
        """Review of P3AN: the page took the ways set up now for what became of the alarm's message. The API keeps the
        two apart: the alarm's state and last result stay as they were, the ways are as set up now."""
        sim = self.hub.states["sim"]
        now = next(e["t_ms"] for e in self.hub.timeline.entries if e["kind"] == "hub.started") + 600_000
        self.hub._deliver = lambda *args, **kwargs: None
        self._no_reminders()
        went = {"t_ms": now - 50_000, "failed": [], "all_failed": False}
        for set_first, then in ((True, ""), (False, "https://ntfy.sh/s2i-test")):
            with self.subTest(set_first=set_first):
                self.client.put("/api/settings", json={"notify": {"ntfy_url": "https://ntfy.sh/s2i-test" if set_first else ""}})
                self.hub.told.pop("sim", None)
                with mock.patch.object(sim, "kind", "gateway"), \
                        mock.patch.object(self.hub, "_judge_rehearsal", return_value=False):
                    self.hub._notes(sim, [("care.alert", {"track": 2, "floor": True, "still_s": 120, "lineage": 20,
                                                          "began_ms": now - 300_000})], now - 60_000)
                alert = self.hub.told["sim"]["alert"]
                if set_first:
                    self.hub.alert_by_id[alert].update(state="sent", staff_last=went)
                    self.hub.staff_last["sim"] = went
                self.client.put("/api/settings", json={"notify": {"ntfy_url": then}})
                state = self.client.get("/api/state").json()
                shown = state["gateways"][0]
                if set_first:
                    self.assertEqual((shown["alert_state"], shown["staff_last"], state["staff"]["ways"]), ("sent", went, []))
                else:
                    self.assertEqual((shown["alert_state"], shown["staff_last"], state["staff"]["ways"]), ("none", None, ["ntfy"]))
                self.assertEqual(self.hub.alert_state("sim"), shown["alert_state"], "what the voice reads")

    def _no_reminders(self):
        """The alarms these tests note straight in have no concern in the care rules behind them, so the Hub's own
        once-a-second reminder check, landing mid-test, took them away as over: a full run on a busy computer failed one
        of them now and then (12/2). It is kept out for the rest of the test; the reminders have tests of their own."""
        if not isinstance(self.hub._tell_again, mock.Mock):
            self.enterContext(mock.patch.object(self.hub, "_tell_again"))

    def _back_to_rehearsal(self, practice_went, first_rehearsal=True):
        sim = self.hub.states["sim"]
        now = next(e["t_ms"] for e in self.hub.timeline.entries if e["kind"] == "hub.started") + 600_000
        self.hub._deliver = lambda *args, **kwargs: None
        self._no_reminders()
        with mock.patch.object(sim, "kind", "gateway"):
            with mock.patch.object(self.hub, "_judge_rehearsal", side_effect=[first_rehearsal, False, False]):
                self.hub._notes(sim, [("care.alert", {"track": 2, "floor": True, "still_s": 120, "lineage": 20,
                                                      "began_ms": now - 300_000})], now - 180_000)
                practice = self.hub.told["sim"]["alert"]
                fall = {"track": 5, "floor": True, "still_s": 120, "lineage": 50, "began_ms": now - 240_000}
                self.hub._notes(sim, [("care.alert", dict(fall))], now - 120_000)
                real = self.hub.told["sim"]["alert"]
                went = {"t_ms": now - 179_000, "failed": [], "all_failed": False}
                lost = {"t_ms": now - 119_000, "failed": ["ntfy"], "all_failed": True}
                if practice_went is None:
                    mine, theirs, voice = None, (went, "sent"), self.hub.alert_by_id[practice]["state"]
                elif practice_went:
                    mine, theirs, voice = went, (lost, "failed"), "sent"
                else:
                    mine, theirs, voice = lost, (went, "sent"), "failed"
                if mine is not None:
                    self.hub.alert_by_id[practice].update(state=voice, staff_last=mine)
                self.hub.alert_by_id[real].update(state=theirs[1], staff_last=theirs[0])
                self.hub.staff_last["sim"] = theirs[0]
                self.hub._notes(sim, [("care.cleared", {**fall, "reason": "upright"})], now)
        shown = self.client.get("/api/state").json()["gateways"][0]
        self.assertEqual(self.hub.told["sim"]["alert"], practice)
        self.assertEqual(shown.get("staff_last"), mine, "the rehearsal's own messages, or none yet")
        self.assertEqual(self.hub.alert_state("sim"), voice, "what the voice reads, the same alarm's")
        self.assertEqual(shown["alert_state"], voice, "the page reads it too (review of P3AM)")

    def test_the_page_hears_how_many_concerns_are_open(self):
        sim = self.hub.states["sim"]
        self.assertEqual(self.client.get("/api/state").json()["gateways"][0]["open"], 0)
        sim.care.called_ms = 0
        with mock.patch.object(sim, "open_concerns", return_value={(None, 1, None): "check", (None, None, None): "alert"}):
            self.assertEqual(self.client.get("/api/state").json()["gateways"][0]["open"], 2)

    def test_rehearsed_falls_come_back_with_their_times(self):
        sim = self.hub.states["sim"]
        self.hub._notes(sim, [("drill.fall", {"floor_after_s": 5.4, "asked_after_s": 25.2, "alerted_after_s": 65.2, "spot": [0, 2]})], 0)
        self.hub._notes(sim, [("drill.wave", {"seen": 3})], 1)
        rows = self.client.get("/api/drills/falls?gateway=sim").json()
        self.assertEqual([(r["kind"], r["floor_after_s"], r["alerted_after_s"], r["cleared_after_s"]) for r in rows], [("fall", 5.4, 65.2, None)])
        self.assertEqual(self.client.get("/api/drills/falls?gateway=nope").status_code, 404)

    def test_they_are_ok_keeps_who_said_so(self):
        sim = self.hub.states["sim"]
        sim.care.called_ms = 0   # a call for help out loud, open
        self.assertEqual(self.client.post("/api/care/ack", json={"gateway": "sim", "by": " Nurse Li "}).status_code, 202)
        cleared = [e["detail"] for e in self.hub.timeline.list("sim") if e["kind"] == "care.cleared"]
        self.assertEqual(cleared[-1]["by"], "Nurse Li")
        self.assertEqual(self.client.post("/api/care/ack", json={"gateway": "sim", "by": "x" * 41}).status_code, 422)

    def test_turning_a_protection_off_shows_on_every_page_and_goes_in_history(self):
        """UI review, 11/21: one click turned fall alerts off, nothing on Home showed it, and nothing recorded it."""
        self.assertEqual(self.client.get("/api/state").json()["safety"],
                         {"system": True, "care": True, "rest": True, "sensing": True, "alarm_light": True, "siren": True, "voice": None,
                          "night_from": "21:00"})
        self.client.put("/api/settings", json={"care": {"enabled": False}, "privacy": {"paused": True}, "room_name": "Room 9"})
        safety = self.client.get("/api/state").json()["safety"]
        self.assertEqual((safety["care"], safety["sensing"], safety["rest"]), (False, False, True))
        self.client.put("/api/settings", json={"care": {"enabled": True}})
        changes = [e["detail"] for e in self.hub.timeline.list("sim") if e["kind"] == "settings.safety"]
        self.assertEqual(changes, [{"what": "care", "on": False}, {"what": "sensing", "on": False}, {"what": "care", "on": True}])

    def test_turning_the_assistant_off_lets_the_language_model_go(self):
        """Review of P3AU: with the assistant turned off and none after it, nothing let the model go."""
        import asyncio as aio
        backend = mock.Mock()
        self.hub.llm = backend
        old = mock.Mock(shut_down=mock.AsyncMock())
        self.hub.voice = old
        self.hub.settings["voice"]["enabled"] = False

        async def turn_off():
            self.hub.voice_wanted += 1
            await self.hub._restart_voice(self.hub.voice_wanted)
            for _ in range(100):
                if backend.release.called:
                    break
                await aio.sleep(.01)
        aio.run(turn_off())
        old.shut_down.assert_awaited_once()
        self.assertIsNone(self.hub.voice)
        backend.release.assert_called_once()

    def test_performance_mode_is_a_setting_of_its_own(self):
        """The user, 11/25: a switch for performance (the models kept on the graphics card) or energy saving."""
        self.assertFalse(self.client.get("/api/settings").json()["voice"]["keep_loaded"], "energy saving at first")
        self.assertEqual(self.client.put("/api/settings", json={"voice": {"keep_loaded": True}}).status_code, 200)
        voice = self.client.get("/api/settings").json()["voice"]
        self.assertEqual((voice["keep_loaded"], voice["gpu"]), (True, True))
        self.assertEqual(self.client.put("/api/settings", json={"voice": {"keep_loaded": "maybe"}}).status_code, 422)

    def test_the_page_knows_who_hears_when_staff_are_told(self):
        """UI review, 11/21: the card said "Staff have been told" with no way of telling anyone set up."""
        self.assertEqual(self.client.get("/api/state").json()["staff"], {"ways": [], "practice": True})
        self.client.put("/api/settings", json={"notify": {"ntfy_url": "https://ntfy.sh/s2i-test"}, "homeassistant": {"enabled": True}})
        self.assertEqual(self.client.get("/api/state").json()["staff"]["ways"], ["ntfy"], "Home Assistant needs a broker too")

    def test_a_fault_in_one_part_of_the_once_a_second_work_leaves_the_rest_running(self):
        """Backend review, 11/21: one exception in the ticker ended every timed check for the rest of the run."""
        ticked = []
        sim = self.hub.states["sim"]
        broken = mock.Mock(side_effect=TypeError("can't multiply sequence by non-int of type 'str'"))
        lights = mock.Mock()
        with mock.patch.object(sim, "tick", broken), mock.patch.object(self.hub.directors["sim"], "tick", lights), \
                mock.patch("sys.stderr") as stderr:
            self.hub._tick_room(sim, 0)
            self.hub._tick_room(sim, 1000)
            self.hub._guarded("other", lambda: ticked.append(True))
        self.assertEqual(ticked, [True])
        self.assertEqual(broken.call_count, 2)
        self.assertEqual(lights.call_count, 2, "the light strip still follows the alarm (third review)")
        self.assertEqual(sum("sim care failed" in str(call) for call in stderr.write.call_args_list), 1, "logged once a minute")

    def test_a_refused_software_job_leaves_the_running_one_its_gateway(self):
        self.hub.software_gateway = "gw-1"
        with mock.patch.object(self.hub.workshop, "begin", return_value="Something else is running. Wait for it to finish"):
            self.assertIsNotNone(self.hub.start_software("sim", "build", None, False))
        self.assertEqual(self.hub.software_gateway, "gw-1")

    def test_the_last_message_to_staff_says_which_ways_failed(self):
        state = next(iter(self.hub.states.values()))
        sent = [("ntfy", None), ("webhook", "HTTP 500")]

        async def send(*args, **kwargs):
            return sent

        alert = self.hub._alert_state(state.id, "trying")
        with mock.patch("s2i_hub.hub.notify.send", send), mock.patch("s2i_hub.hub.RESEND_S", ()):
            asyncio.run(self.hub._send(state, "t", "m", True, care=True, alert=alert))
            self.assertEqual(self.hub.staff_last[state.id]["failed"], ["webhook"])
            sent[:] = [("ntfy", None), ("webhook", None)]
            asyncio.run(self.hub._send(state, "Worth a look", "m", False))   # not about someone needing help
        self.assertEqual(self.hub.staff_last[state.id]["failed"], ["webhook"], "a routine message says nothing of the alarm")

    def test_an_urgent_message_that_did_not_go_is_tried_again_soon(self):
        """Fifth review, 11/21: a failed alarm message waited for the next reminder, 5 min later."""
        state = next(iter(self.hub.states.values()))
        answers = [[("ntfy", "Could not connect")], [("ntfy", "Could not connect")], [("ntfy", None)]]
        waits = []

        async def send(*args, **kwargs):
            return answers.pop(0)

        async def sleep(seconds):
            waits.append(seconds)

        alert = self.hub._alert_state(state.id, "trying")
        with mock.patch("s2i_hub.hub.notify.send", send), mock.patch("s2i_hub.hub.asyncio.sleep", sleep):
            asyncio.run(self.hub._send(state, "t", "m", True, care=True, alert=alert))
        self.assertEqual((waits, answers), ([10, 30], []))
        self.assertEqual(self.hub.staff_last[state.id]["failed"], [])

    def test_a_resend_goes_only_where_it_failed_and_not_once_someone_looked(self):
        """B-102, and review 10: alert A acknowledged, then alert B in the same room, and A was sent again."""
        state = next(iter(self.hub.states.values()))
        calls = []

        async def send(settings, title, message, urgent=False, only=None):
            calls.append((title, only))
            return [(channel, "refused" if channel == "webhook" else None) for channel in (only or ["ntfy", "webhook"])]

        async def run():
            a = self.hub._alert_state(state.id, "trying")
            waiting = asyncio.Event()
            real_sleep = asyncio.sleep

            async def sleep(seconds):
                waiting.set()
                await real_sleep(0)
                await real_sleep(0)
            with mock.patch("s2i_hub.hub.notify.send", send), mock.patch("s2i_hub.hub.asyncio.sleep", sleep):
                first = asyncio.create_task(self.hub._send(state, "alert A", "m", True, care=True, alert=a))
                await waiting.wait()
                self.hub.acknowledge_care(state.id)      # someone looked at A
                b = self.hub._alert_state(state.id, "trying")   # then B
                await first
                await self.hub._send(state, "alert B", "m", True, care=True, alert=b)
        asyncio.run(run())
        a_calls = [only for title, only in calls if title == "alert A"]
        self.assertEqual(a_calls, [None], "A is not sent again after someone looked")
        b_calls = [only for title, only in calls if title == "alert B"]
        self.assertEqual(b_calls[0], None)
        self.assertTrue(all(only == ["webhook"] for only in b_calls[1:]) and len(b_calls) > 1, "B is resent on the failed way only")

    def test_looking_at_the_room_covers_every_alert_open_then_and_none_after(self):
        """Review 11: A waiting to be resent, then B, then They are OK: only B was taken as looked at."""
        state = next(iter(self.hub.states.values()))
        a = self.hub._alert_state(state.id, "trying")
        b = self.hub._alert_state(state.id, "trying")
        self.hub.acknowledge_care(state.id)
        c = self.hub._alert_state(state.id, "trying")
        self.assertIn(a, self.hub.looked)
        self.assertIn(b, self.hub.looked)
        self.assertNotIn(c, self.hub.looked, "one after is new")

    def test_state_lists_the_simulated_gateway(self):
        body = self.client.get("/api/state").json()
        self.assertTrue(body["simulate"])
        self.assertEqual(body["gateways"][0]["kind"], "simulator")

    def test_practice_wifi_goes_through_without_a_password_coming_back(self):
        added = self.client.post("/api/wifi/sim", json={"ssid": "Phone", "password": "hotspot-pass"})
        self.assertEqual(added.status_code, 200)
        self.assertEqual([n["ssid"] for n in added.json()["networks"]], ["Phone", "Home Wi-Fi"])
        self.assertNotIn("hotspot-pass", added.text + self.client.get("/api/wifi/sim").text + self.client.get("/api/state").text)
        self.assertIn("wifi.chosen", [e["kind"] for e in self.hub.timeline.list("sim")])

    def test_practice_scans_answer_like_the_gateway(self):
        wifi = self.client.post("/api/wifi/sim/scan").json()
        self.assertIn("Home Wi-Fi", [n["ssid"] for n in wifi["networks"]])
        bluetooth = self.client.post("/api/bluetooth/sim/scan").json()
        self.assertTrue(bluetooth["plugged_in"] and bluetooth["supported"])
        self.assertEqual(bluetooth["links"][0]["role"], "radar")

    def test_scanning_a_gateway_that_is_not_there(self):
        self.assertEqual(self.client.post("/api/bluetooth/nobody/scan").status_code, 404)

    def test_wifi_says_why_it_was_refused(self):
        refused = self.client.post("/api/wifi/sim", json={"ssid": "Phone", "password": "short"})
        self.assertEqual(refused.status_code, 409)
        self.assertIn("8 to 64", refused.json()["detail"])

    def test_wifi_on_a_gateway_that_is_not_there(self):
        self.assertEqual(self.client.get("/api/wifi/nobody").status_code, 404)

    def test_page_is_served(self):
        self.assertIn("FallSentry Hub", self.client.get("/").text)

    def test_the_page_is_checked_for_changes_every_time_it_loads(self):
        # nothing kept at all: "no-cache" let a page check its old script by size and time and keep it (review
        # P2B, B-132)
        for path in ("/", "/app.js", "/stage/stage.js"):
            self.assertEqual(self.client.get(path).headers["cache-control"], "no-store")

    def test_websocket_starts_with_a_snapshot(self):
        with self.client.websocket_connect("/ws/live") as socket:
            self.assertEqual(socket.receive_json()["type"], "state")

    def test_open_windows_are_counted_by_their_sockets(self):
        self.assertEqual(self.client.get("/api/windows").json(), {"open": 0})
        with self.client.websocket_connect("/ws/live") as socket:
            socket.receive_json()
            self.assertEqual(self.client.get("/api/windows").json(), {"open": 1})

    def test_unknown_recording_is_refused(self):
        response = self.client.post("/api/replay", json={"recording": "../secret.jsonl"})
        self.assertEqual(response.status_code, 404)

    def test_foreign_origin_cannot_drive_or_read(self):
        response = self.client.post("/api/sim/update", headers={"Origin": "https://example.com"})
        self.assertEqual(response.status_code, 403)
        with self.assertRaises(Exception):
            with self.client.websocket_connect("/ws/live", headers={"Origin": "https://example.com"}) as socket:
                socket.receive_json()

    def test_foreign_host_is_refused(self):
        self.assertEqual(self.client.get("/api/state", headers={"Host": "evil.example"}).status_code, 400)


class FaultsInRules(unittest.IsolatedAsyncioTestCase):
    async def test_one_does_not_end_the_link_for_good(self):
        accepted = []   # closed at the end: left open, the loop closed under them and they were reported (C1-21, B-112)
        server = await asyncio.start_server(lambda reader, writer: accepted.append(writer), "127.0.0.1", 0)
        reasons, sessions = [], []
        source = GatewaySource("g", "127.0.0.1", server.sockets[0].getsockname()[1], SimpleNamespace(on_connection=lambda g, up, why="": reasons.append(why)))

        async def session(reader, writer):
            sessions.append(1)
            if len(sessions) == 1:
                raise RuntimeError("a rule broke")
            await asyncio.sleep(30)

        source._session = session
        task = asyncio.create_task(source.run())
        with self.assertLogs("s2i_hub.sources.gateway", "ERROR"):
            await wait_for(lambda: len(sessions) == 2)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        for writer in accepted:
            writer.close()
        server.close()
        await server.wait_closed()
        self.assertIn("a rule broke", reasons[0])


class PrivateAreas(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.hub = Hub(Config(data_dir=Path(self.folder.name)))
        self.state = GatewayState("g", "gateway")

    def kept(self, note, **detail):
        return self.hub._kept(self.state, note, detail)

    def test_a_bathroom_stays_out_of_the_records_until_someone_agrees(self):
        self.assertFalse(self.kept("zone.entered", kind="bathroom"))
        self.hub.update_settings({"routines": {"bathroom_on": True}})
        self.assertTrue(self.kept("zone.entered", kind="bathroom"))

    def test_so_does_a_bed(self):
        self.assertFalse(self.kept("zone.left", kind="bed"))
        self.assertFalse(self.kept("posture.changed", posture="lie", was="sit"))
        self.hub.update_settings({"routines": {"night_on": True}})
        self.assertTrue(self.kept("zone.left", kind="bed"))
        self.assertTrue(self.kept("posture.changed", posture="lie", was="sit"))

    def test_other_areas_are_kept(self):
        self.assertTrue(self.kept("zone.entered", kind="path"))
        self.assertTrue(self.kept("posture.changed", posture="sit", was="stand"))

    def test_the_time_of_day_in_a_private_area_is_not_counted(self):
        self.state.zones.set_zones([{"id": "bed", "name": "Bed", "kind": "bed", "x0": 0, "y0": 0, "x1": 2, "y1": 2}])
        self.state.frame = {"targets": [{"id": 1, "x_mm": 1000, "y_mm": 1000}, {"id": 2, "x_mm": 3000, "y_mm": 3000}]}
        self.assertEqual([t["id"] for t in self.hub._countable(self.state)], [2])
        self.hub.update_settings({"routines": {"night_on": True}})
        self.assertEqual(len(self.hub._countable(self.state)), 2)

    def test_the_time_spent_in_a_private_area_is_not_kept(self):
        self.state.zones.set_zones([{"id": "bed", "name": "Bed", "kind": "bed", "x0": 0, "y0": 0, "x1": 9, "y1": 9}])
        self.state.connection(True, 0)
        self.state.packet({"kind": p.TARGETS, "gateway_boot_id": 1, "gateway_seq": 1, "gateway_uptime_ms": 1, "source": "live_radar", "seq": 0, "frame": 1,
                           "targets": [{"id": 1, "x_mm": 1000, "y_mm": 1000}]}, 5000)
        self.state.zones.snapshot = lambda: [{"name": "Bed", "kind": "bed", "state": "occupied"}]
        self.hub._tally(self.state, 1_700_000_000_000)
        self.assertEqual(self.hub.insights.report(datetime.fromtimestamp(1_700_000_000).strftime("%Y-%m-%d"))["areas"], {})

    def test_points_stay_out_of_the_records_while_watching_is_paused(self):
        self.assertTrue(self.hub._keeps({"kind": p.POINTS}))
        self.hub.update_settings({"privacy": {"paused": True}})
        self.assertFalse(self.hub._keeps({"kind": p.POINTS}))
        self.assertTrue(self.hub._keeps({"kind": p.NODE_STATUS}))

    def test_a_whole_point_cloud_goes_to_the_page_once(self):
        self.hub.states["g"] = self.state
        self.addCleanup(self.hub.recorder.close)   # before the folder goes: Windows will not delete an open file
        self.state.connection(True, 0)
        queue = self.hub.subscribe()

        def part(seq, index):
            return {"kind": p.POINTS, "gateway_boot_id": 1, "gateway_seq": seq, "gateway_uptime_ms": 1, "frame": 9, "part": index, "parts": 2,
                    "points": [[0, 1000 + index, 0, 0, 8]]}
        for seq, index in ((1, 0), (2, 1)):
            self.hub.on_packet("g", part(seq, index), 5000 + seq)
        sent = []
        while not queue.empty():
            sent.append(queue.get_nowait())
        self.assertEqual([(m["frame"], len(m["points"])) for m in sent if m["type"] == "points"], [(9, 2)])

    def test_a_frame_made_when_its_points_arrive_still_goes_to_the_page(self):
        """tracking.own_fill and own_summaries hold a live tracks packet until its points come, so the frame is made
        while a points packet is handled; on 11/19 the page showed the radar as stopped all day because of it"""
        for i, tracking in enumerate(({}, {"own_fill": True}, {"own_summaries": True})):
            with self.subTest(tracking=tracking):
                hub = Hub(Config(data_dir=Path(self.folder.name, f"hub{i}")))
                self.addCleanup(hub.recorder.close)
                state = hub.states["g"] = GatewayState("g", "gateway", settings=merged(DEFAULTS, {"tracking": tracking}))
                state.connection(True, 0)
                queue = hub.subscribe()
                motion = {"track": 1, "near": 3, "toward": 0, "away": 0, "mean_m_s": 0.0, "height_m": -0.3, "top_m": 0.1, "raised": 0,
                          "raised_moving": 0}   # as the radar node sent it on 11/19
                for k in range(3):
                    hub.on_packet("g", {"kind": p.TARGETS, "gateway_boot_id": 1, "gateway_seq": 1 + 2 * k, "gateway_uptime_ms": 1,
                                        "source": "live_radar", "seq": k, "frame": k, "targets": [{"id": 1, "x_mm": 0, "y_mm": 2000, "z_mm": -300}],
                                        "motions": [motion], "motion": motion}, 5000 + 80 * k)
                    hub.on_packet("g", {"kind": p.POINTS, "gateway_boot_id": 1, "gateway_seq": 2 + 2 * k, "gateway_uptime_ms": 1, "frame": k,
                                        "part": 0, "parts": 1, "points": [[0, 2000, -300, 0, 20]]}, 5005 + 80 * k)
                sent = []
                while not queue.empty():
                    sent.append(queue.get_nowait())
                frames = [m for m in sent if m["type"] == "frame"]
                self.assertEqual([m["frame"] for m in frames], [0, 1, 2])
                self.assertTrue(all(m["source"] == "live_radar" and m["gateway"] == "g" for m in frames))
                self.assertEqual(state.frame_motion["track"], 1)

    def test_turning_on_the_lights_from_a_bed_stays_out_of_the_records(self):
        self.assertFalse(self.kept("service.light", cause="left the bed"))

    def test_a_wave_is_kept_but_not_where_it_was(self):
        detail = {"track": 1, "zone": "bath", "name": "Bathroom", "kind": "bathroom"}
        self.assertTrue(self.hub._kept(self.state, "gesture.wave", detail))
        self.assertIsNone(self.hub._written(self.state, "gesture.wave", detail)["name"])

    def test_a_new_room_reaches_what_is_running(self):
        hub = self.hub
        hub.states["g"] = self.state
        hub._notes = lambda *note: None
        hub.save_shape({"outline": [(0, 0), (4, 0), (4, 4), (0, 4)], "radar": {**DEFAULT_RADAR}, "items": [], "openings": []})
        self.assertEqual(self.state.outline, [(0, 0), (4, 0), (4, 4), (0, 4)])

    def test_practice_shows_everything(self):
        self.assertTrue(self.hub._kept(GatewayState("s", "simulator"), "zone.entered", {"kind": "bathroom"}))


if __name__ == "__main__":
    unittest.main()
