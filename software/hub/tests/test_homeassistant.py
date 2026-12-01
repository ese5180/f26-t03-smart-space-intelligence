"""The Home Assistant link, with a fake client standing in for paho and any broker."""
import asyncio
import json
import sys
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import homeassistant as ha
from s2i_hub import protocol as p
from s2i_hub.api import create_app
from s2i_hub.hub import Config, Hub
from s2i_hub.settings import DEFAULTS, Settings
from s2i_hub.sources.fake_gateway import FakeGateway
from s2i_hub.state import FRAME_EXPIRY_MS, STALE_MS, VACANT_MS, GatewayState
from s2i_hub.zones import EMPTY_MS

ZONES = [{"id": "walkway", "name": "Walkway", "kind": "path", "x0": -1, "y0": 1, "x1": 1, "y1": 3},
         {"id": "bedside", "name": "Bedside", "kind": "bed", "x0": 2, "y0": 1, "x1": 3, "y1": 3},
         {"id": "bathroom-door", "name": "Bathroom door", "kind": "bathroom", "x0": -3, "y0": 1, "x1": -2, "y1": 3}]
SOMEONE = {"id": 1, "x_mm": 100, "y_mm": 2000}
START_MS = 1_800_000_000_000


class FakeClient:
    def __init__(self, client_id):
        self.client_id = client_id
        self.log = []            # (topic, payload, qos, retain), in order
        self.events = []
        self.will = self.login = self.delays = self.address = self.subscribed = None

    def will_set(self, topic, payload, qos, retain):
        self.will = (topic, payload, qos, retain)

    def username_pw_set(self, username, password):
        self.login = (username, password)

    def reconnect_delay_set(self, min_delay, max_delay):
        self.delays = (min_delay, max_delay)

    def connect_async(self, host, port, keepalive):
        self.address = (host, port, keepalive)

    def loop_start(self):
        self.events.append("loop_start")

    def loop_stop(self):
        self.events.append("loop_stop")

    def disconnect(self):
        self.events.append("disconnect")

    def subscribe(self, topics):
        self.subscribed = [topic for topic, _ in topics]

    def publish(self, topic, payload, qos=0, retain=False):
        self.log.append((topic, payload, qos, retain))
        self.events.append(f"publish {topic}")

    def says(self, topic):
        return [payload for logged, payload, _, _ in self.log if logged == topic]

    def discovery(self):
        return {topic: json.loads(payload) for topic, payload, _, _ in self.log if topic.startswith("homeassistant/") and payload}


class Bridge(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.settings = Settings(self.folder / "settings.json")
        self.clients = []
        self.state = GatewayState("gw-1", "gateway", "", ZONES, self.settings)
        self.state.connection(True, START_MS)
        self.states = {"gw-1": self.state}
        self.bridge = ha.HomeAssistant(self.settings, self.states, self.folder / "private" / ha.PASSWORD_FILE, self.make)
        self.now, self.seq = START_MS, 0

    def make(self, client_id):
        self.clients.append(FakeClient(client_id))
        return self.clients[-1]

    def turn_on(self, **change):
        self.settings.update({"homeassistant": {"enabled": True, "host": "broker.test", **change}})

    def frame(self, *targets, advance_ms=100):
        while advance_ms > 1000:  # a real radar keeps sending, and a long gap is the frames stopping
            self.frame(*targets, advance_ms=1000)
            advance_ms -= 1000
        self.seq += 1
        self.now += advance_ms
        self.state.packet({"kind": p.TARGETS, "gateway_boot_id": 1, "gateway_seq": self.seq, "gateway_uptime_ms": self.seq, "source": "live_radar",
                           "seq": 0, "frame": self.seq, "targets": list(targets)}, self.now)

    async def step(self, advance_ms=0):
        self.now += advance_ms
        await self.bridge.step(self.now)

    async def connected(self):
        self.turn_on()
        await self.step()
        client = self.clients[-1]
        client.on_connect(client, None, None, SimpleNamespace(is_failure=False), None)
        return client

    async def occupied(self):
        client = await self.connected()
        for _ in range(5):
            self.frame(SOMEONE)
        await self.step()
        return client

    def topic(self, key):
        return f"{self.bridge.root}/{key}"


class StaysOff(Bridge):
    async def test_nothing_connects_by_default(self):
        self.assertFalse(DEFAULTS["homeassistant"]["enabled"])
        await self.step()
        self.assertEqual(self.clients, [])

    async def test_turning_on_without_an_address_does_not_connect(self):
        self.settings.update({"homeassistant": {"enabled": True}})
        await self.step()
        self.assertEqual(self.clients, [])
        self.assertIn("Add the broker address", self.bridge.status(self.now)["words"])

    async def test_an_address_alone_does_not_connect(self):
        self.settings.update({"homeassistant": {"host": "broker.test"}})
        await self.step()
        self.assertEqual(self.clients, [])
        self.assertTrue(self.bridge.status(self.now)["words"].startswith("Off."))

    async def test_without_the_library_it_says_what_is_missing_and_never_connects(self):
        self.bridge.make_client = None
        self.turn_on()
        await self.step()
        self.assertEqual(self.clients, [])
        status = self.bridge.status(self.now)
        self.assertEqual(status["tone"], "bad")
        self.assertIn("paho-mqtt==2.1.0", status["words"])

    async def test_the_card_says_what_is_missing_before_anyone_turns_it_on(self):
        self.bridge.make_client = None
        status = self.bridge.status(self.now)
        self.assertEqual(status["tone"], "")
        self.assertIn("paho-mqtt", status["words"])


class Connecting(Bridge):
    async def test_the_last_will_says_offline_and_is_retained(self):
        client = await self.connected()
        self.assertEqual(client.will, (self.bridge.available, "offline", 1, True))
        self.assertEqual(client.address, ("broker.test", 1883, ha.KEEPALIVE_S))
        self.assertEqual(client.delays, ha.RETRY_S)
        self.assertGreater(ha.RETRY_S[1], ha.RETRY_S[0])

    async def test_the_saved_password_reaches_the_client_only(self):
        self.bridge.set_password("s3cret")
        self.turn_on(username="hub")
        await self.step()
        self.assertEqual(self.clients[0].login, ("hub", "s3cret"))
        self.assertNotIn("s3cret", json.dumps(self.bridge.status(self.now)))
        self.assertNotIn("s3cret", (self.folder / "settings.json").read_text(encoding="utf-8"))

    async def test_a_password_survives_a_restart(self):
        self.bridge.set_password("s3cret")
        again = ha.HomeAssistant(self.settings, self.states, self.bridge.password_file, self.make)
        self.assertEqual(again.password, "s3cret")
        again.set_password("")
        self.assertFalse(self.bridge.password_file.exists())

    async def test_a_new_password_or_address_starts_again_and_says_goodbye_to_the_old_broker(self):
        client = await self.occupied()
        self.bridge.set_password("new")
        await self.step()
        self.assertEqual(len(self.clients), 2)
        self.assertEqual(client.says(self.bridge.available)[-1], "offline")
        self.assertIn("disconnect", client.events)
        self.assertIn("loop_stop", client.events)

    async def test_turning_off_stops_and_says_goodbye(self):
        client = await self.occupied()
        self.settings.update({"homeassistant": {"enabled": False}})
        await self.step()
        self.assertEqual(client.says(self.bridge.available)[-1], "offline")
        self.assertIn("disconnect", client.events)
        self.assertIsNone(self.bridge.client)

    async def test_goodbye_comes_before_disconnecting(self):
        client = await self.occupied()
        await self.bridge._close()
        self.assertLess(client.events.index(f"publish {self.bridge.available}"), client.events.index("disconnect"))

    async def test_pahos_thread_ending_early_is_not_an_error(self):
        client = await self.occupied()
        client.loop_stop = mock.Mock(side_effect=AttributeError("'NoneType' object has no attribute 'join'"))
        await self.bridge._close()
        self.assertIn("disconnect", client.events)

    async def test_a_closed_client_connecting_late_changes_nothing(self):
        self.turn_on()
        await self.step()
        client = self.clients[0]
        self.settings.update({"homeassistant": {"enabled": False}})
        await self.step()
        client.on_connect(client, None, None, SimpleNamespace(is_failure=False), None)
        await self.step()
        self.assertTrue(self.bridge.status(self.now)["words"].startswith("Off."))
        self.assertIsNone(self.bridge.link)
        self.assertEqual([entry for entry in client.log if entry[1] == "online"], [])

    async def test_an_old_failure_is_not_said_of_a_new_attempt(self):
        client = await self.connected()
        await self.bridge._close()
        client.on_connect_fail(client, None)
        self.settings.update({"homeassistant": {"host": "other.test"}})
        await self.step()
        self.assertEqual(self.bridge.status(self.now)["words"], "Trying to reach other.test.")

    async def test_the_device_stays_when_the_room_is_renamed(self):
        client = await self.occupied()
        device = self.bridge.device
        self.settings.update({"room_name": "Room 12"})
        await self.step()
        self.assertEqual(self.bridge.device, device)
        config = client.discovery()[f"homeassistant/binary_sensor/{device}/occupancy/config"]
        self.assertEqual(config["device"]["name"], "Room 12")

    async def test_two_hubs_do_not_share_a_device(self):
        await self.connected()
        other = Settings(self.folder / "other.json")
        other.update({"homeassistant": {"enabled": True, "host": "broker.test"}})
        bridge = ha.HomeAssistant(other, self.states, self.folder / "other-password", self.make)
        await bridge.step(self.now)
        self.assertNotEqual(bridge.device, self.bridge.device)


class Truth(Bridge):
    """The Hub never claims Empty without fresh frames."""

    async def test_no_frames_means_unavailable_and_no_entity_reads_anything(self):
        client = await self.connected()
        await self.step()
        self.assertEqual(client.says(self.bridge.available), ["offline"])
        self.assertEqual([entry for entry in client.log if entry[0].startswith(f"{self.bridge.root}/") and entry[0] != self.bridge.available], [])

    async def test_frames_stopping_makes_every_entity_unavailable_and_nothing_says_off(self):
        client = await self.occupied()
        self.assertEqual(client.says(self.bridge.available), ["online"])
        before = len(client.log)
        await self.step(FRAME_EXPIRY_MS + 1)
        self.assertEqual(client.log[before:], [(self.bridge.available, "offline", 1, True)])
        self.assertIn("not reporting", self.bridge.status(self.now)["words"])

    async def test_a_lost_gateway_link_is_unavailable_at_once(self):
        client = await self.occupied()
        self.state.connection(False, self.now, "lost")
        await self.step()
        self.assertEqual(client.says(self.bridge.available)[-1], "offline")

    async def test_pausing_sensing_is_unavailable(self):
        client = await self.occupied()
        self.settings.update({"privacy": {"paused": True}})
        self.frame(SOMEONE)
        await self.step()
        self.assertEqual(client.says(self.bridge.available)[-1], "offline")
        self.assertNotIn("OFF", client.says(self.topic("occupancy")))

    async def test_a_gateway_restart_is_unavailable_until_frames_return(self):
        client = await self.occupied()
        self.state._rebooted({"gateway_boot_id": 2, "gateway_uptime_ms": 1}, self.now)
        await self.step()
        self.assertEqual(client.says(self.bridge.available)[-1], "offline")

    async def test_states_go_out_before_saying_online_so_old_ones_are_never_believed(self):
        client = await self.occupied()
        await self.step(FRAME_EXPIRY_MS + 1)
        before = len(client.log)
        self.frame(SOMEONE)
        await self.step()
        fresh = [topic for topic, _, _, _ in client.log[before:]]
        self.assertIn(self.topic("occupancy"), fresh)
        self.assertEqual(fresh[-1], self.bridge.available)
        self.assertEqual(client.says(self.bridge.available)[-1], "online")

    async def test_fresh_frames_with_no_verdict_say_none_never_off(self):
        client = await self.connected()
        self.frame()
        await self.step()
        for key in ("occupancy", "people", "help", "area-walkway"):
            self.assertEqual(client.says(self.topic(key)), ["None"], key)
        self.assertEqual(client.says(self.bridge.available), ["online"])

    async def test_ten_quiet_minutes_read_as_vacant(self):
        client = await self.connected()
        self.frame()
        self.frame(advance_ms=EMPTY_MS)
        await self.step()
        self.assertEqual(client.says(self.topic("area-walkway")), ["OFF"])
        self.assertEqual(client.says(self.topic("occupancy")), ["None"])
        self.frame(advance_ms=VACANT_MS)
        await self.step()
        self.assertEqual(client.says(self.topic("occupancy")), ["None", "OFF"])
        self.assertEqual(client.says(self.topic("people")), ["None", "0"])
        self.assertEqual(client.says(self.topic("help")), ["None", "OFF"])

    async def test_someone_seen_reads_occupied_in_the_room_and_the_area(self):
        client = await self.occupied()
        self.assertEqual(client.says(self.topic("occupancy")), ["ON"])
        self.assertEqual(client.says(self.topic("area-walkway")), ["ON"])
        self.assertEqual(client.says(self.topic("people")), ["1"])
        self.assertEqual(client.says(self.topic("help")), ["OFF"])

    async def test_two_people_are_counted(self):
        client = await self.occupied()
        self.state.people.among = lambda targets, t_ms, motion=None, raw=None: targets
        self.frame(SOMEONE, {"id": 2, "x_mm": -500, "y_mm": 2500})
        await self.step()
        self.assertEqual(client.says(self.topic("people")), ["1", "2"])

    async def test_a_lost_track_does_not_read_as_nobody(self):
        client = await self.occupied()
        self.frame()
        await self.step()
        self.assertEqual(client.says(self.topic("people")), ["1"])
        self.assertEqual(client.says(self.topic("occupancy")), ["ON"])

    async def test_help_is_on_only_once_staff_would_be_told(self):
        client = await self.occupied()
        self.state.care.snapshot = lambda t_ms: {"stage": "check"}
        self.frame(SOMEONE)
        await self.step()
        self.assertEqual(client.says(self.topic("help")), ["OFF"])
        self.state.care.snapshot = lambda t_ms: {"stage": "alert"}
        await self.step()
        self.assertEqual(client.says(self.topic("help")), ["OFF", "ON"])

    async def test_help_does_not_say_off_when_nobody_is_watching_for_it(self):
        client = await self.occupied()
        self.settings.update({"care": {"enabled": False}})
        await self.step()
        self.assertEqual(client.says(self.topic("help")), ["OFF", "None"])

    async def test_a_real_alert_from_care_reaches_the_entity(self):
        client = await self.connected()
        self.settings.update({"care": {"abrupt_check_s": 1, "abrupt_alert_s": 2}})
        self.state.configure_care()
        target = {**SOMEONE, "vx_mm_s": 2000}
        self.frame(target)
        self.frame(SOMEONE)
        for _ in range(30):
            self.frame(SOMEONE)
        await self.step()
        self.assertEqual(client.says(self.topic("help"))[-1], "ON")

    async def test_the_help_entity_makes_no_claim_of_safety(self):
        client = await self.occupied()
        config = client.discovery()[f"homeassistant/binary_sensor/{self.bridge.device}/help/config"]
        self.assertNotIn("device_class", config)
        self.assertEqual(config["name"], "May need help")


class Discovery(Bridge):
    async def test_discovery_is_retained_and_states_are_not(self):
        client = await self.occupied()
        for topic, payload, _, retain in client.log:
            self.assertEqual(retain, topic.startswith("homeassistant/") or topic == self.bridge.available, topic)

    async def test_entities_have_what_home_assistant_requires(self):
        client = await self.occupied()
        device = self.bridge.device
        configs = client.discovery()
        self.assertEqual(set(configs), {f"homeassistant/binary_sensor/{device}/{key}/config" for key in ("occupancy", "help", "area-walkway")}
                         | {f"homeassistant/sensor/{device}/people/config"})
        for config in configs.values():
            self.assertTrue(config["unique_id"].startswith(device))
            self.assertEqual(config["availability_topic"], self.bridge.available)
            self.assertEqual(config["device"]["identifiers"], [device])
            self.assertTrue(config["device"]["name"])
            self.assertTrue(config["origin"]["name"])
            self.assertTrue(client.says(config["state_topic"]), config["state_topic"])
        self.assertEqual(configs[f"homeassistant/binary_sensor/{device}/occupancy/config"]["device_class"], "occupancy")
        self.assertEqual(configs[f"homeassistant/binary_sensor/{device}/area-walkway/config"]["device_class"], "occupancy")
        self.assertEqual(configs[f"homeassistant/sensor/{device}/people/config"]["state_class"], "measurement")

    async def test_home_assistant_starting_gets_everything_again(self):
        client = await self.occupied()
        before = len(client.log)
        client.on_message(client, None, SimpleNamespace(topic=ha.HA_STATUS, payload=b"online", retain=False))
        await self.step()
        topics = [topic for topic, _, _, _ in client.log[before:]]
        self.assertIn(self.topic("occupancy"), topics)
        self.assertTrue(any(topic.endswith("/config") for topic in topics))
        self.assertEqual(topics[-1], self.bridge.available)

    async def test_home_assistant_stopping_changes_nothing(self):
        client = await self.occupied()
        before = len(client.log)
        client.on_message(client, None, SimpleNamespace(topic=ha.HA_STATUS, payload=b"offline", retain=False))
        await self.step()
        self.assertEqual(len(client.log), before)

    async def test_a_removed_area_leaves_no_ghost(self):
        client = await self.occupied()
        topic = f"homeassistant/binary_sensor/{self.bridge.device}/area-walkway/config"
        self.state.zones.set_zones([])
        await self.step()
        self.assertEqual(client.says(topic)[-1], "")
        self.assertEqual([entry for entry in client.log if entry[0] == topic and entry[1] == ""], [(topic, "", 1, True)])

    async def test_a_new_area_appears_without_a_restart(self):
        client = await self.occupied()
        self.state.zones.set_zones([*ZONES, {"id": "chair", "name": "Chair", "kind": "seat", "x0": 0, "y0": 0, "x1": 1, "y1": 1}])
        self.frame(SOMEONE)
        await self.step()
        self.assertIn(f"homeassistant/binary_sensor/{self.bridge.device}/area-chair/config", client.discovery())

    async def test_discovery_left_by_an_earlier_run_is_cleared_when_it_is_for_something_gone(self):
        client = await self.occupied()
        stray = f"homeassistant/binary_sensor/{self.bridge.device}/area-old/config"
        keep = f"homeassistant/binary_sensor/{self.bridge.device}/area-walkway/config"
        client.on_message(client, None, SimpleNamespace(topic=stray, payload=b"{}", retain=True))
        client.on_message(client, None, SimpleNamespace(topic=keep, payload=b"{}", retain=True))
        await self.step()
        self.assertEqual(client.says(stray), [""])
        self.assertNotIn("", client.says(keep))

    async def test_our_own_discovery_coming_back_is_not_a_stray(self):
        client = await self.occupied()
        topic = f"homeassistant/binary_sensor/{self.bridge.device}/area-old/config"
        client.on_message(client, None, SimpleNamespace(topic=topic, payload=b"{}", retain=False))
        await self.step()
        self.assertEqual(client.says(topic), [])


class Privacy(Bridge):
    async def test_bathroom_and_bed_areas_never_leave(self):
        client = await self.occupied()
        self.frame({"id": 1, "x_mm": 2500, "y_mm": 2000})
        await self.step()
        text = json.dumps(client.log).lower()
        for word in ("bath", "bed", "sleep", "night", "toilet"):
            self.assertNotIn(word, text)

    async def test_no_position_is_ever_sent(self):
        client = await self.occupied()
        text = json.dumps(client.log)
        for word in ("x_mm", "y_mm", '"x"', '"y"', "2000", "track"):
            self.assertNotIn(word, text)

    async def test_routines_and_care_details_are_not_sent(self):
        client = await self.occupied()
        self.state.care.snapshot = lambda t_ms: {"stage": "alert", "floor": True, "still_s": 77, "x": 1.25, "y": 3.5}
        await self.step()
        text = json.dumps(client.log)
        for word in ("floor", "still_s", "1.25", "3.5"):
            self.assertNotIn(word, text)

    async def test_posture_stays_home_by_default_even_when_known(self):
        client = await self.occupied()
        self.state.postures.of = lambda track: "floor"
        self.frame(SOMEONE)
        await self.step()
        self.assertNotIn("posture", json.dumps(client.log))

    async def test_posture_needs_the_switch_and_one_to_report(self):
        client = await self.occupied()
        self.settings.update({"homeassistant": {"posture": True}})
        self.frame(SOMEONE)
        await self.step()
        self.assertNotIn("posture", json.dumps(client.log))
        self.state.postures.of = lambda track: "sit"
        self.frame(SOMEONE)
        await self.step()
        config = client.discovery()[f"homeassistant/sensor/{self.bridge.device}/posture/config"]
        self.assertEqual((config["device_class"], config["options"]), ("enum", ["stand", "sit", "floor", "unknown"]))
        self.assertEqual(client.says(self.topic("posture")), ["sit"])

    async def test_posture_says_unknown_for_nobody_or_for_two(self):
        client = await self.occupied()
        self.settings.update({"homeassistant": {"posture": True}})
        self.state.postures.of = lambda track: "sit"
        self.frame(SOMEONE)
        await self.step()
        self.frame()
        await self.step()
        self.assertEqual(client.says(self.topic("posture")), ["sit", "unknown"])

    async def test_a_hub_restart_does_not_delete_a_posture_entity_someone_turned_on(self):
        self.settings.update({"homeassistant": {"posture": True}})
        client = await self.occupied()
        topic = f"homeassistant/sensor/{self.bridge.device}/posture/config"
        client.on_message(client, None, SimpleNamespace(topic=topic, payload=b"{}", retain=True))
        self.frame(SOMEONE)
        await self.step()
        self.assertNotIn("", client.says(topic))
        self.assertEqual(client.says(self.topic("posture")), ["unknown"])

    async def test_turning_posture_off_while_the_hub_was_away_clears_it(self):
        client = await self.occupied()
        topic = f"homeassistant/sensor/{self.bridge.device}/posture/config"
        client.on_message(client, None, SimpleNamespace(topic=topic, payload=b"{}", retain=True))
        await self.step()
        self.assertEqual(client.says(topic), [""])

    async def test_turning_posture_off_takes_the_entity_away(self):
        client = await self.occupied()
        self.settings.update({"homeassistant": {"posture": True}})
        self.state.postures.of = lambda track: "sit"
        self.frame(SOMEONE)
        await self.step()
        self.settings.update({"homeassistant": {"posture": False}})
        await self.step()
        self.assertEqual(client.says(f"homeassistant/sensor/{self.bridge.device}/posture/config")[-1], "")


class Sources(Bridge):
    def add(self, gateway_id, kind):
        self.states[gateway_id] = GatewayState(gateway_id, kind, "", ZONES, self.settings)
        return self.states[gateway_id]

    async def test_a_replay_alone_is_never_published(self):
        self.states.clear()
        self.add("replay", "replay")
        self.turn_on()
        await self.step()
        self.assertEqual(self.clients, [])

    async def test_a_replay_never_stands_in_for_the_room(self):
        client = await self.occupied()
        replay = self.add("replay", "replay")
        replay.connection(True, self.now)
        for number in range(1, 5):
            replay.packet({"kind": p.TARGETS, "gateway_boot_id": 1, "gateway_seq": number, "gateway_uptime_ms": number, "source": "live_radar",
                           "seq": 0, "frame": number, "targets": []}, self.now + number)
        before = len(client.log)
        await self.step(FRAME_EXPIRY_MS + 1)
        self.assertEqual(client.log[before:], [(self.bridge.available, "offline", 1, True)])

    async def test_practice_is_its_own_device_and_says_so(self):
        self.states.clear()
        self.state = self.add("sim", "simulator")
        self.state.connection(True, self.now)
        client = await self.occupied()
        self.assertTrue(self.bridge.device.endswith("_practice"))
        for config in client.discovery().values():
            self.assertEqual(config["device"]["name"], "Demo room (practice)")
            self.assertIn("_practice", config["unique_id"])
        self.assertIn("practice", self.bridge.status(self.now)["words"])

    async def test_the_real_gateway_is_kept_while_it_is_away(self):
        self.add("sim", "simulator")
        self.state.connection(False, self.now, "away")
        client = await self.connected()
        self.assertFalse(self.bridge.device.endswith("_practice"))
        await self.step()
        self.assertEqual(client.says(self.bridge.available), ["offline"])

    async def test_a_real_room_and_practice_share_no_topic(self):
        await self.connected()
        real = self.bridge.root
        self.states.clear()
        self.add("sim", "simulator")
        await self.step()
        self.assertEqual(len(self.clients), 2)
        self.assertNotEqual(self.bridge.root, real)


class AfterDiscovery(Bridge):
    """Home Assistant cannot hear a reading until it has subscribed, and readings are not retained."""

    async def settle(self):
        self.frame(SOMEONE, advance_ms=ha.SETTLE_MS)
        await self.step()

    async def test_what_went_out_with_discovery_goes_again_once(self):
        client = await self.occupied()
        self.assertEqual(client.says(self.topic("help")), ["OFF"])
        await self.settle()
        self.assertEqual(client.says(self.topic("help")), ["OFF", "OFF"])
        self.assertEqual(client.says(self.topic("occupancy")), ["ON", "ON"])
        await self.settle()
        self.assertEqual(client.says(self.topic("help")), ["OFF", "OFF"])

    async def test_discovery_itself_does_not_go_again(self):
        client = await self.occupied()
        before = len(client.discovery())
        await self.settle()
        self.assertEqual(len([entry for entry in client.log if entry[0].endswith("/config")]), before)

    async def test_online_still_comes_last(self):
        client = await self.occupied()
        before = len(client.log)
        await self.settle()
        self.assertEqual(client.log[-1][0], self.bridge.available)
        self.assertGreater(len(client.log), before + 1)

    async def test_a_new_area_gets_its_reading_again_and_the_room_stays_quiet_after(self):
        client = await self.occupied()
        await self.settle()
        self.state.zones.set_zones([*ZONES, {"id": "chair", "name": "Chair", "kind": "seat", "x0": 0, "y0": 0, "x1": 1, "y1": 1}])
        self.frame(SOMEONE)
        await self.step()
        self.assertEqual(len(client.says(self.topic("area-chair"))), 1)
        await self.settle()
        self.assertEqual(len(client.says(self.topic("area-chair"))), 2)

    async def test_with_no_frames_nothing_but_unavailable_goes_again(self):
        client = await self.connected()
        await self.step()
        await self.step(ha.SETTLE_MS)
        self.assertEqual(set(client.says(self.bridge.available)), {"offline"})
        self.assertEqual([entry for entry in client.log if entry[0].startswith(self.bridge.root) and entry[0] != self.bridge.available], [])

    async def test_a_room_that_changed_meanwhile_is_not_told_the_old_reading(self):
        client = await self.occupied()
        self.state.care.snapshot = lambda t_ms: {"stage": "alert"}
        await self.settle()
        self.assertEqual(client.says(self.topic("help")), ["OFF", "ON"])


class OnChangeOnly(Bridge):
    async def test_a_steady_room_is_published_once(self):
        client = await self.occupied()
        self.frame(SOMEONE, advance_ms=ha.SETTLE_MS)
        await self.step()
        before = len(client.log)
        for _ in range(100):
            self.frame(SOMEONE)
            await self.step()
        self.assertEqual(client.log[before:], [])

    async def test_frames_alone_publish_nothing(self):
        client = await self.occupied()
        before = len(client.log)
        for _ in range(100):
            self.frame({**SOMEONE, "x_mm": 100 + len(client.log)})
        self.assertEqual(len(client.log), before)

    async def test_only_what_changed_goes_out(self):
        client = await self.occupied()
        before = len(client.log)
        self.state.care.snapshot = lambda t_ms: {"stage": "alert"}
        await self.step()
        self.assertEqual(client.log[before:], [(self.topic("help"), "ON", 0, False)])

    async def test_the_hub_does_the_same_at_the_radars_rate(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        hub = Hub(Config(Path(folder.name), simulate=True))
        hub.homeassistant.make_client = self.make
        hub.settings.update({"homeassistant": {"enabled": True, "host": "broker.test"}})
        with mock.patch.object(ha, "CHECK_S", .02):
            await hub.start()
            for _ in range(200):
                await asyncio.sleep(.01)
                if self.clients:
                    break
            self.clients[0].on_connect(self.clients[0], None, None, SimpleNamespace(is_failure=False), None)
            await asyncio.sleep(1.5)
            state = hub.states["sim"]
            frames = state.packets
            self.assertGreater(frames, 5)
            states = [entry for entry in self.clients[0].log if not entry[0].startswith("homeassistant/")]
            self.assertLess(len(states), frames)
            await hub.stop()


class FramePath(Bridge):
    async def test_a_slow_broker_does_not_hold_the_event_loop(self):
        client = await self.connected()
        for _ in range(5):
            self.frame(SOMEONE)
        release = threading.Event()
        real = client.publish

        def stuck(*args, **kwargs):
            release.wait(5)
            return real(*args, **kwargs)
        client.publish = stuck
        publishing = asyncio.create_task(self.step())
        # the loop goes on, frames and all, while the broker holds the publish (counted in turns of the loop, not
        # timed: on a busy machine 0.2 s held only 3 turns, and a test of more than 5 in 0.2 s failed)
        for _ in range(20):
            await asyncio.sleep(.01)
            self.frame(SOMEONE)
        self.assertFalse(publishing.done())
        release.set()
        await publishing

    async def test_a_broker_going_away_takes_nothing_with_it(self):
        client = await self.occupied()
        client.on_disconnect(client, None, None, SimpleNamespace(is_failure=True), None)
        before = len(client.log)
        for _ in range(20):
            self.frame(SOMEONE)
            await self.step()
        self.assertEqual(len(client.log), before)
        self.assertEqual(self.state.occupancy(self.now)["state"], "occupied")


class BrokerTrouble(Bridge):
    async def test_a_broker_that_cannot_be_reached_is_said_plainly(self):
        self.turn_on()
        await self.step()
        client = self.clients[0]
        self.assertIn("Trying to reach broker.test", self.bridge.status(self.now)["words"])
        client.on_connect_fail(client, None)
        status = self.bridge.status(self.now)
        self.assertEqual(status["tone"], "bad")
        self.assertEqual(status["words"], "Cannot reach broker.test. FallSentry keeps trying, and the room carries on working here.")
        self.assertEqual(client.log, [])

    async def test_a_port_that_takes_the_connection_and_drops_it_is_said_plainly(self):
        self.turn_on()
        await self.step()
        client = self.clients[0]
        client.on_disconnect(client, None, None, SimpleNamespace(is_failure=True), None)
        self.assertIn("Cannot reach broker.test", self.bridge.status(self.now)["words"])

    async def test_a_refused_login_stays_said_until_the_broker_goes_away(self):
        self.turn_on()
        await self.step()
        client = self.clients[0]
        client.on_connect(client, None, None, SimpleNamespace(is_failure=True), None)
        client.on_connect_fail(client, None)
        self.assertIn("Cannot reach broker.test", self.bridge.status(self.now)["words"])

    async def test_a_lost_broker_is_said_plainly_and_nothing_is_queued_for_it(self):
        client = await self.occupied()
        client.on_disconnect(client, None, None, SimpleNamespace(is_failure=True), None)
        self.assertIn("Cannot reach", self.bridge.status(self.now)["words"])

    async def test_coming_back_sends_everything_again(self):
        client = await self.occupied()
        client.on_disconnect(client, None, None, SimpleNamespace(is_failure=True), None)
        await self.step()
        before = len(client.log)
        client.on_connect(client, None, None, SimpleNamespace(is_failure=False), None)
        await self.step()
        topics = [topic for topic, _, _, _ in client.log[before:]]
        self.assertIn(f"homeassistant/binary_sensor/{self.bridge.device}/occupancy/config", topics)
        self.assertIn(self.topic("occupancy"), topics)
        self.assertEqual(topics[-1], self.bridge.available)
        self.assertIn(ha.HA_STATUS, client.subscribed)

    async def test_a_refused_login_points_at_the_password_and_stays_said(self):
        self.turn_on()
        await self.step()
        client = self.clients[0]
        client.on_connect(client, None, None, SimpleNamespace(is_failure=True), None)
        client.on_disconnect(client, None, None, SimpleNamespace(is_failure=True), None)
        self.assertIn("Check the user name and password", self.bridge.status(self.now)["words"])
        await self.step()
        self.assertEqual(client.log, [])

    async def test_connected_is_said_only_for_the_broker_in_use(self):
        await self.occupied()
        self.assertEqual(self.bridge.status(self.now), {"tone": "good", "words": "Connected to broker.test.", "password": False})
        self.settings.update({"homeassistant": {"host": "other.test"}})
        self.assertEqual(self.bridge.status(self.now)["words"], "Trying to reach other.test.")


class HubLife(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.fake = FakeGateway(hz=20)
        await self.fake.start()
        self.hub = Hub(Config(Path(self.folder.name), [f"127.0.0.1:{self.fake.port}"]))
        self.clients = []

    def make(self, client_id):
        self.clients.append(FakeClient(client_id))
        return self.clients[-1]

    async def test_the_hub_stopping_says_goodbye_and_the_task_does_not_outlive_it(self):
        self.hub.homeassistant.make_client = self.make
        self.hub.settings.update({"homeassistant": {"enabled": True, "host": "broker.test"}})
        with mock.patch.object(ha, "CHECK_S", .02):
            await self.hub.start()
            while not self.clients:
                await asyncio.sleep(.01)
            client = self.clients[0]
            client.on_connect(client, None, None, SimpleNamespace(is_failure=False), None)
            available = self.hub.homeassistant.available
            while "online" not in client.says(available):
                await asyncio.sleep(.01)
            await self.hub.stop()
        await self.fake.stop()
        self.assertEqual(client.says(available)[-1], "offline")
        self.assertIn("disconnect", client.events)

    async def test_the_hub_runs_without_the_library(self):
        self.hub.homeassistant.make_client = None
        self.hub.settings.update({"homeassistant": {"enabled": True, "host": "broker.test"}})
        with mock.patch.object(ha, "CHECK_S", .02):
            await self.hub.start()
            for _ in range(200):
                if self.hub.states["gw-1"].frame:
                    break
                await asyncio.sleep(.02)
            self.assertIsNotNone(self.hub.states["gw-1"].frame)
            self.assertIn("paho-mqtt", self.hub.snapshot()["homeassistant"]["words"])
            await self.hub.stop()
        await self.fake.stop()


class Api(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.folder.name), simulate=True))
        self.client = TestClient(create_app(self.hub), base_url="http://127.0.0.1")
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.folder.cleanup()

    def test_it_is_off_until_asked(self):
        self.assertEqual(self.client.get("/api/settings").json()["homeassistant"], DEFAULTS["homeassistant"])
        self.assertTrue(self.client.get("/api/state").json()["homeassistant"]["words"])

    def test_the_password_is_saved_apart_and_never_comes_back(self):
        secret = "correct horse battery"
        self.assertEqual(self.client.put("/api/homeassistant/password", json={"password": secret}).status_code, 204)
        saved = Path(self.folder.name, "private", ha.PASSWORD_FILE)
        self.assertEqual(saved.read_text(encoding="utf-8"), secret)
        for path in ("/api/settings", "/api/state", "/api/check"):
            self.assertNotIn(secret, self.client.get(path).text, path)
        self.assertNotIn(secret, Path(self.folder.name, "settings.json").read_text(encoding="utf-8") if Path(self.folder.name, "settings.json").exists() else "")
        self.assertTrue(self.client.get("/api/state").json()["homeassistant"]["password"])

    def test_settings_cannot_smuggle_a_password_in_or_out(self):
        self.client.put("/api/settings", json={"homeassistant": {"password": "hidden", "host": "broker.test"}})
        body = self.client.get("/api/settings").text
        self.assertNotIn("hidden", body)
        self.assertNotIn("hidden", Path(self.folder.name, "settings.json").read_text(encoding="utf-8"))

    def test_a_refused_password_is_not_sent_back(self):
        response = self.client.put("/api/homeassistant/password", json={"password": "long-secret" * 40})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("long-secret", response.text)
        self.assertFalse(Path(self.folder.name, "private", ha.PASSWORD_FILE).exists())

    def test_the_password_can_be_forgotten(self):
        self.client.put("/api/homeassistant/password", json={"password": "one"})
        self.client.put("/api/homeassistant/password", json={"password": ""})
        self.assertFalse(Path(self.folder.name, "private", ha.PASSWORD_FILE).exists())
        self.assertFalse(self.client.get("/api/state").json()["homeassistant"]["password"])

    def test_the_password_does_not_show_in_a_repr(self):
        from s2i_hub.api import BrokerPassword
        self.assertNotIn("s3cret", repr(BrokerPassword(password="s3cret")))

    def test_addresses_people_type_are_taken(self):
        for host in ("192.168.1.20", "homeassistant.local", "broker", "core-mosquitto", "::1", "fe80::1", ""):
            self.assertEqual(self.client.put("/api/settings", json={"homeassistant": {"host": host}}).status_code, 200, host)

    def test_addresses_that_would_stop_the_client_are_refused_in_plain_words(self):
        for host in ("mqtt://broker", "a..b", ".local", "a b", "broker/", "x" * 64, "192.168.1.20:1883", "homeassistant.local:1883"):
            response = self.client.put("/api/settings", json={"homeassistant": {"host": host}})
            self.assertEqual(response.status_code, 422, host)
            self.assertIn("Just the address", response.json()["detail"][0]["msg"])

    def test_a_port_out_of_range_is_refused_in_plain_words(self):
        for port in (0, 70000):
            response = self.client.put("/api/settings", json={"homeassistant": {"port": port}})
            self.assertEqual(response.status_code, 422, port)
            self.assertIn("usually 1883", response.json()["detail"][0]["msg"])

    def test_bad_values_are_refused(self):
        for change in ({"port": 0}, {"port": 70000}, {"port": "many"}, {"enabled": "maybe"}, {"device": "a/b"}, {"device": "#"}, {"username": "x" * 129}):
            self.assertEqual(self.client.put("/api/settings", json={"homeassistant": change}).status_code, 422, change)

    def test_a_saved_port_stays(self):
        self.client.put("/api/settings", json={"homeassistant": {"port": 1884}})
        self.assertEqual(self.client.get("/api/settings").json()["homeassistant"]["port"], 1884)


class Page(unittest.TestCase):
    def test_the_card_says_the_technical_name_once(self):
        page = Path(__file__).resolve().parents[1].joinpath("web", "index.html").read_text(encoding="utf-8")
        self.assertEqual(page.count("MQTT discovery"), 1)

    def test_the_library_is_optional_and_pinned(self):
        text = Path(__file__).resolve().parents[1].joinpath("requirements.txt").read_text(encoding="utf-8")
        self.assertIn(f"# {ha.PIN}", text)
        self.assertNotIn(f"\n{ha.PIN}", text)


if __name__ == "__main__":
    unittest.main()
