"""Show the room in Home Assistant, through a broker the person chose. Nothing connects until Settings names one.

The frame path never comes here. GatewayState keeps the latest values, a task reads them once a second and publishes what
changed, off the event loop, and paho's thread does the network with its own back-off. A dead broker costs the radar nothing.

Without fresh frames every entity is unavailable, never off (SRS-03). One availability topic says so and also carries the
last-will message, so a Hub that died and a radar gone quiet read the same. With fresh frames but no verdict yet an entity
says None, which Home Assistant shows as unknown. States are not retained, so nothing about the room outlives the Hub.

A replay is never published, so a recording cannot set off an automation, and practice is a device of its own for the same
reason. Bathroom and bed areas stay home, because their occupancy is a bathroom visit or a night's sleep. Posture has its
own switch: 72 changes in 3.5 hours would write someone's routine into another system's history. No position is ever sent."""
import asyncio
import json
import secrets
import time

from .clock import wall_ms
from .care import ALERT
from .files import write_whole

try:
    from paho.mqtt.client import CallbackAPIVersion, Client
except ImportError:  # optional, see requirements.txt
    Client = None

PIN = "paho-mqtt==2.1.0"
PASSWORD_FILE = "homeassistant-broker-password.txt"
DISCOVERY = "homeassistant/"
HA_STATUS = "homeassistant/status"  # says online when Home Assistant starts, and by then it has forgotten every state
CHECK_S = 1
KEEPALIVE_S = 30         # a Hub that loses power reads unavailable after about 1.5 times this
RETRY_S = (1, 60)        # the first and the longest wait between attempts; paho doubles it each time
SETTLE_MS = 5000         # readings go again this long after discovery: a real Home Assistant missed those sent with it
ONLINE, OFFLINE = "online", "offline"
ON, OFF, NOT_SURE = "ON", "OFF", "None"
READS = {"occupied": ON, "vacant": OFF, "empty": OFF}
KEPT_HOME = ("bathroom", "bed")
CONNECTED, REFUSED, UNREACHABLE = "connected", "refused", "unreachable"


def paho_client(client_id):
    return Client(CallbackAPIVersion.VERSION2, client_id=client_id)


class HomeAssistant:
    def __init__(self, settings, states, password_file, make_client=paho_client if Client else None):
        self.settings, self.states, self.password_file, self.make_client = settings, states, password_file, make_client
        self.rehearsing = lambda state_id: False   # set by the Hub: a rehearsal's alert in that room (B-038)
        self.password = password_file.read_text(encoding="utf-8") if password_file.is_file() else ""
        self.client = self.using = None  # using is what the client was made with
        self.device = self.root = self.available = None
        self.sent = {}           # topic: payload, what the broker has been told
        self.again_ms = None     # when readings go again, because Home Assistant was just told something new
        self.posture_seen = False
        self.link = None         # these three are written on paho's thread
        self.fresh = False       # everything must go out again
        self.strays = set()      # discovery left on the broker for something that has since gone

    def set_password(self, password):
        """Kept with this computer's other secrets, not in settings.json, which the page reads back."""
        self.password_file.parent.mkdir(parents=True, exist_ok=True)
        if password:
            write_whole(self.password_file, password)
        else:
            self.password_file.unlink(missing_ok=True)
        self.password = password

    def _source(self):
        """The real gateway whenever there is one, even while it is away; a connected one first, when the same gateway
        is named twice (backend review, 11/21). Practice only if there is not."""
        real = [state for state in self.states.values() if state.kind == "gateway"]
        if real:
            return next((state for state in real if state.connected), real[0])
        return next((state for state in self.states.values() if state.kind == "simulator"), None)

    def _wanted(self):
        ha, state = self.settings["homeassistant"], self._source()
        if not (self.make_client and ha["enabled"] and ha["host"] and state):
            return None
        return state.kind, ha["host"], ha["port"], ha["username"], self.password

    def _open(self, wanted):
        kind, host, port, username, password = wanted
        if not self.settings["homeassistant"]["device"]:
            self.settings.update({"homeassistant": {"device": secrets.token_hex(3)}})  # stays when the room is renamed
        self.device = f"s2i_{self.settings['homeassistant']['device']}{'_practice' if kind == 'simulator' else ''}"
        self.root, self.available = f"s2i/{self.device}", f"s2i/{self.device}/availability"
        client = self.make_client(self.device)
        client.on_connect, client.on_disconnect, client.on_connect_fail = self._connected, self._disconnected, self._failed
        client.on_message = self._heard
        client.will_set(self.available, OFFLINE, qos=1, retain=True)
        if username:
            client.username_pw_set(username, password or None)
        client.reconnect_delay_set(*RETRY_S)
        client.connect_async(host, port, KEEPALIVE_S)
        self.client, self.using, self.link = client, wanted, None
        client.loop_start()

    async def _close(self):
        client, self.client, self.using, self.link = self.client, None, None, None
        self.sent.clear()
        if client:
            await asyncio.to_thread(self._farewell, client)

    def _farewell(self, client):
        """A clean disconnect does not set off the last-will message, so the broker is told first."""
        client.publish(self.available, OFFLINE, retain=True)
        client.disconnect()
        try:
            client.loop_stop()
        except AttributeError:
            pass  # paho's thread ended between two lines of loop_stop.

    # paho calls these on its own thread.

    def _connected(self, client, _, flags, reason, properties=None):
        if client is not self.client:
            return  # one being closed
        if reason.is_failure:
            self.link = REFUSED
            return
        client.subscribe([(HA_STATUS, 0), (f"{DISCOVERY}+/{self.device}/+/config", 0)])
        self.fresh = True
        self.link = CONNECTED

    def _disconnected(self, client, _, flags, reason, properties=None):
        if self.link != REFUSED:  # also what a port that takes the connection and drops it does, like a TLS one
            self.link = UNREACHABLE

    def _failed(self, client, _):
        self.link = UNREACHABLE

    def _heard(self, client, _, message):
        if message.topic == HA_STATUS:
            self.fresh = self.fresh or message.payload == ONLINE.encode()
        elif message.retain and message.payload:
            self.posture_seen = self.posture_seen or message.topic.endswith("/posture/config")
            self.strays.add(message.topic)

    def _areas(self, state):
        return [zone for zone in state.zones.snapshot() if zone["kind"] not in KEPT_HOME]

    def _entities(self, state):
        """key: (platform, what Home Assistant needs to know)."""
        found = {"occupancy": ("binary_sensor", {"name": "Occupancy", "device_class": "occupancy"}),
                 "people": ("sensor", {"name": "People seen", "state_class": "measurement"}),
                 # No device class: the safety class would show off as Safe, which a radar cannot promise.
                 "help": ("binary_sensor", {"name": "May need help"})}
        if self.settings["homeassistant"]["posture"] and self.posture_seen:
            found["posture"] = ("sensor", {"name": "Posture", "device_class": "enum", "options": ["stand", "sit", "floor", "unknown"]})
        for zone in self._areas(state):
            found[f"area-{zone['id']}"] = ("binary_sensor", {"name": zone["name"], "device_class": "occupancy"})
        return found

    def _readings(self, state, now_ms):
        """What each entity says. Asked only with fresh frames, so None here means not sure, not no data."""
        room = state.occupancy(now_ms)["state"]
        people = state.frame["targets"]
        care = state.concern(now_ms)
        return {"occupancy": READS.get(room, NOT_SURE),
                # A still person loses their track, so an occupied room with nobody in view still has someone in it.
                "people": str(max(len(people), 1)) if room == "occupied" else "0" if room == "vacant" else NOT_SURE,
                # Off says something was watching. With care turned off, or the room not yet read, nothing was.
                # a rehearsal's alert is no one needing help (B-038)
                "help": ON if care and care["stage"] == ALERT and not self.rehearsing(state.id) else NOT_SURE if room == "unknown" or not self.settings["care"]["enabled"] else OFF,
                "posture": people[0]["posture"] if len(people) == 1 and people[0]["posture"] in ("stand", "sit", "floor") else "unknown",
                **{f"area-{zone['id']}": READS.get(zone["state"], NOT_SURE) for zone in self._areas(state)}}

    def _messages(self, state, now_ms):
        """All the broker should hold, in order: what exists, what it reads, then whether to believe it."""
        reporting = state.reporting(now_ms)
        self.posture_seen = self.posture_seen or (reporting and any(target["posture"] for target in state.frame["targets"]))
        entities = self._entities(state)
        shared = {"availability_topic": self.available, "origin": {"name": "FallSentry Hub"},
                  "device": {"identifiers": [self.device], "name": f"{self.settings['room_name']}{' (practice)' if state.kind == 'simulator' else ''}",
                             "manufacturer": "T03 Velo", "model": "FallSentry Hub"}}
        messages = {f"{DISCOVERY}{platform}/{self.device}/{key}/config":
                    json.dumps({**fields, **shared, "unique_id": f"{self.device}_{key}", "state_topic": f"{self.root}/{key}"}, sort_keys=True)
                    for key, (platform, fields) in entities.items()}
        if reporting:
            readings = self._readings(state, now_ms)
            messages.update({f"{self.root}/{key}": readings[key] for key in entities})
        messages[self.available] = ONLINE if reporting else OFFLINE
        return messages

    def _changes(self, messages, now_ms):
        """What the broker has not been told. Discovery for something gone is cleared, or it comes back as a ghost."""
        if self.fresh:
            self.fresh = False
            self.sent.clear()
        if self.again_ms and now_ms >= self.again_ms:
            self.again_ms = None
            self.sent = {topic: payload for topic, payload in self.sent.items() if topic.startswith(DISCOVERY)}
        while self.strays:
            self.sent.setdefault(self.strays.pop(), "")
        changes = [(topic, "", True) for topic in self.sent if topic not in messages and topic.startswith(DISCOVERY)]
        self.sent = {topic: payload for topic, payload in self.sent.items() if topic in messages}
        for topic, payload in messages.items():
            if self.sent.get(topic) != payload:
                self.sent[topic] = payload
                changes.append((topic, payload, topic.startswith(DISCOVERY) or topic == self.available))
                self.again_ms = now_ms + SETTLE_MS if topic.startswith(DISCOVERY) else self.again_ms
        return changes

    @staticmethod
    def _send(client, changes):
        for topic, payload, retain in changes:
            client.publish(topic, payload, qos=1 if retain else 0, retain=retain)

    async def step(self, now_ms):
        wanted = self._wanted()
        if wanted != self.using:
            await self._close()
            if wanted:
                self._open(wanted)
        if self.link == CONNECTED:
            changes = self._changes(self._messages(self._source(), now_ms), now_ms)
            if changes:
                await asyncio.to_thread(self._send, self.client, changes)

    async def run(self):
        """However this ends, the broker is told. A crash is what the last-will message is for."""
        try:
            while True:
                await asyncio.sleep(CHECK_S)
                await self.step(int(wall_ms()))   # the clock frames are stamped with: online or not by it (B-054)
        finally:
            await self._close()

    def _words(self, now_ms):
        ha, state, host = self.settings["homeassistant"], self._source(), self.settings["homeassistant"]["host"]
        if not self.make_client:
            return "bad" if ha["enabled"] else "", f"One piece is missing on this computer: paho-mqtt. Whoever set up FallSentry can add it with pip install {PIN}, then start FallSentry again."
        if not ha["enabled"]:
            return "", "Off. Nothing is shared with Home Assistant."
        if not host:
            return "", "Add the broker address to connect."
        if self.using != self._wanted() or self.link is None:
            return "", f"Trying to reach {host}."
        if self.link == REFUSED:
            return "bad", f"{host} would not let FallSentry in. Check the user name and password."
        if self.link == UNREACHABLE:
            return "bad", f"Cannot reach {host}. FallSentry keeps trying, and the room carries on working here."
        practice = " This is practice, so it appears as a device of its own." if state.kind == "simulator" else ""
        if not state.reporting(now_ms):
            return "", f"Connected to {host}. The radar is not reporting, so this room is marked unavailable.{practice}"
        return "good", f"Connected to {host}.{practice}"

    def status(self, now_ms):
        """For the page. It says whether a password is kept, and never what it is."""
        tone, words = self._words(now_ms)
        return {"tone": tone, "words": words, "password": bool(self.password)}
