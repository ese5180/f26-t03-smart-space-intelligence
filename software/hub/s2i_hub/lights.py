"""What the light strip shows, decided in one place for each gateway.

The strip shows the scene chosen on the Lights page, unless the room needs it. While the Hub is asking someone whether
they are all right it breathes amber, and while it is calling for help it blinks red, until that ends. With no scene on,
the night path lights the way when someone gets up: a warm glow that follows them along the strip if the strip is drawn
on a wall, or the whole strip if it is not.

The light node animates every effect by itself, so a change is one command. Only a spot that follows someone sends more,
and those wait for the last one's answer and come no faster than five a second. A command the gateway could not pass on
is sent again, sooner while the light node is there and only once it is back when it is not."""
from datetime import datetime
import math

from . import protocol
from .care import concern_key
from .services import in_hours, minutes as clock_minutes
from .settings import system_on


def local_minute():
    now = datetime.now()
    return now.hour * 60 + now.minute

ALL_SEGMENTS = (1 << protocol.LIGHT_SEGMENTS) - 1
OFF = {"effect": "static", "mask": 0, "brightness": 0, "color": (0, 0, 0), "color2": (0, 0, 0), "speed": 0, "param": 0}
ASKING = {"effect": "breathe", "mask": ALL_SEGMENTS, "brightness": 70, "color": (255, 110, 0), "color2": (0, 0, 0), "speed": 150, "param": 0}
ALARM = {"effect": "blink", "mask": ALL_SEGMENTS, "brightness": 100, "color": (255, 0, 0), "color2": (0, 0, 0), "speed": 215, "param": 0}
WARM = (255, 150, 60)       # about the colour of a 2200 K night light
PATH_HALF = 50              # the night path's glow reaches a fifth of the strip either side of whoever it follows
FOLLOW_WIDEST = 85          # Follow me's width at the top of its slider: a third of the strip either side
FOLLOW_NARROWEST = 4
# A scene's effects by the names the Lights page uses: each is one of the node's, and follow is its spot moved by the Hub
SCENE_EFFECTS = ("static", "breathe", "blink", "spectrum", "wave", "chase", "twinkle", "follow")
FOLLOW_EVERY_MS = 200
STRIP_LEDS = 30             # the strip in use, 1 m of 30 (firmware/light_node/app.overlay, chain-length)
ANSWER_WAIT_MS = 2000       # a command with no answer by then is taken as lost
RETRY_FIRST_MS, RETRY_MOST_MS = 500, 8000


def along_strip(shape, x, y, din_at_start=True):
    """Where someone is along the first strip drawn, in 255ths of it from its DIN end, or None with no strip. Someone
    past an end is at that end."""
    if not shape or not shape.get("lights") or not shape.get("outline"):
        return None
    strip, outline = shape["lights"][0], shape["outline"]
    if strip["wall"] >= len(outline):
        return None
    a, b = outline[strip["wall"]], outline[(strip["wall"] + 1) % len(outline)]
    length = math.dist(a, b) or 1
    along = ((x - a[0]) * (b[0] - a[0]) + (y - a[1]) * (b[1] - a[1])) / length
    share = min(1.0, max(0.0, (along - strip["at"]) / strip["length"]))
    return round(255 * (share if din_at_start else 1 - share))


def follow_step(shape):
    """In 255ths of the first strip drawn, just under one of its LEDs, so the glow moves as soon as it can show it.
    Fixed for a 60-LED strip, it was a third of an LED of the 30 in use, and Follow me sent three commands for every LED
    the glow moved (review C7-17, B-146). A strip drawn with no count is taken for the one in use."""
    lights = (shape or {}).get("lights") or [{}]
    leds = lights[0].get("leds") or STRIP_LEDS
    return max(1, 255 // leds)


class LightDirector:
    def __init__(self, settings, shape, send):
        self.settings = settings     # all settings; the Lights page's are under "lights"
        self.shape = shape           # () -> the room as drawn, or None
        self.send = send             # (command) -> its seq, or None if it could not be queued
        self.online = False          # the gateway has the light node, subscribed
        self.concerns = {}           # (rule, track, zone) -> "check" or "alert", while the Hub asks or calls for someone
        self.path = None             # the night path's brightness while it is on
        self.person = None           # (x, y) in metres of whoever a spot follows
        self.shown = None            # (layer, command) last sent, the spot's place left out
        self.spot = None             # where the last spot sent was
        self.pending = None          # (seq, sent at) of the command waiting for its answer
        self.pending_layer = None    # what that command shows
        self.confirmed = None        # (layer, effect) the light node last said it shows, None when that is not known
        self.sent_ms = None
        self.retry_at = None
        self.retry_wait = RETRY_FIRST_MS
        self.result = None           # what the light node said of the last command answered
        self.closing = False         # the Hub is closing: the strip goes dark and stays so
        self.plain = False           # this light node takes only steady colours (it said "bad length" to an effect)
        self.minute = local_minute   # () -> minute of the local day, for the night dimming

    # What the room says

    def note(self, kind, detail, now):
        key = concern_key(detail)
        if kind == "care.check":
            self.concerns[key] = "check"
        elif kind == "care.alert":
            self.concerns[key] = "alert"
        elif kind == "care.adopted":   # the same person under a new track: the concern goes with them
            old = concern_key({**detail, "track": detail.get("was")})
            if old in self.concerns:
                self.concerns[key] = self.concerns.pop(old)
        elif kind in ("care.cleared", "care.unknown"):
            self.concerns.pop(key, None)
        elif kind == "service.light":
            self.path = detail["brightness"] if detail["on"] else None
        elif kind == "light.link":
            if detail.get("again"):
                self.link(False, now)   # connected again with no change seen: as gone and back (B-098)
            self.link(detail.get("link") == "subscribed", now)
            return
        elif kind == "link.lost":
            self.link(False, now)
            return
        else:
            return
        self.update(now)

    def link(self, online, now):
        came_back = online and not self.online
        self.online = online
        if came_back:
            self.shown, self.pending, self.retry_at, self.retry_wait = None, None, None, RETRY_FIRST_MS   # it may have restarted dark
            self.confirmed = None
            self.plain = False   # and may be another light node, newer
            self.update(now)

    def frame(self, targets, now):
        if not targets:
            return
        if self.person is None:
            chosen = targets[0]
        else:
            chosen = min(targets, key=lambda t: math.dist(self.person, (t["x_mm"] / 1000, t["y_mm"] / 1000)))
        self.person = (chosen["x_mm"] / 1000, chosen["y_mm"] / 1000)
        layer, command = self.wanted()
        if command["effect"] != "spot" or self.shown != (layer, self._steady(command)):
            return
        if self.pending or (self.spot is not None and abs(command["param"] - self.spot) < follow_step(self.shape())):
            return
        if self.sent_ms is not None and now - self.sent_ms < FOLLOW_EVERY_MS:
            return
        self._send(layer, command, now)

    def acked(self, seq, result, now):
        if self.pending is None or seq != self.pending[0]:
            return
        self.pending = None
        self.result = protocol.LIGHT_RESULTS[result] if result < len(protocol.LIGHT_RESULTS) else "unknown"
        # what the page says the strip shows is only what the light node took, as it took it (review 11, B-092)
        self.confirmed = self.pending_layer if result == protocol.LIGHT_OK else None
        if result == protocol.LIGHT_BAD_LENGTH and not self.plain:
            # a light node from before effects: steady colours from now on, so the alarm shows red rather than
            # nothing, while the page said it was showing (review of 11/23, B-092)
            self.plain = True
            self.shown = None
            self.update(now)
        elif result != protocol.LIGHT_OK:
            # not shown: busy, or a value or length it would not take, tried again later and never called shown
            self.shown = None
            self.retry_at = now + self.retry_wait
            self.retry_wait = min(RETRY_MOST_MS, self.retry_wait * 2)
        else:
            self.retry_wait = RETRY_FIRST_MS
            self.update(now)   # something may have changed while it was on its way

    def sync(self, open_now, now):
        """The Hub's open concerns, every second: one held here that the Hub has ended goes, and the strip follows."""
        if open_now != self.concerns:
            self.concerns = dict(open_now)
            self.update(now)

    def tick(self, now):
        if self.pending and now - self.pending[1] >= ANSWER_WAIT_MS:
            self.pending, self.shown, self.confirmed = None, None, None
        self.update(now)

    # What the strip should show

    def close(self, now):
        """The Hub is closing: the strip goes dark at once, whatever it was showing or still waiting on, and nothing
        lights it again. A strip left blinking or lit has no Hub behind it to turn it off."""
        self.closing = True
        self.shown, self.pending, self.retry_at = None, None, None
        self.update(now)

    def closed(self):
        """Whether the light node has said the strip is dark, or there is no light node to tell."""
        if not self.online:
            return True
        return self.closing and self.pending is None and self.shown is not None and self.shown[0] == "off" and self.result == "ok"

    def wanted(self):
        if self.closing or not system_on(self.settings):   # switched off, the strip stays dark whatever is asked of it
            return "off", OFF
        lights = self.settings["lights"]
        if lights["alarm"] and "alert" in self.concerns.values():
            return "alarm", ALARM
        if lights["alarm"] and self.concerns:
            return "asking", ASKING
        scene = lights["scene"]
        if scene["on"]:
            return "scene", self._scene(scene)
        if self.path is not None:
            return "path", self._path(self.path, lights)
        return "off", OFF

    def _scene(self, scene):
        mask = sum(1 << (segment - 1) for segment in set(scene["segments"]))
        lights, brightness = self.settings["lights"], scene["brightness"]
        if lights.get("dim") and in_hours(self.minute(), clock_minutes(lights["dim_from"]), clock_minutes(lights["dim_to"])):
            brightness = min(brightness, lights["dim_brightness"])   # checked every second, so it changes on the hour
        command = {"effect": scene["effect"], "mask": mask, "brightness": brightness, "color": tuple(scene["color"]),
                   "color2": tuple(scene["color2"]), "speed": scene["speed"], "param": int(scene["reverse"])}
        if scene["effect"] == "follow":
            where = self._where()
            command.update(effect="spot", param=128 if where is None else where,
                           speed=max(FOLLOW_NARROWEST, scene["speed"] * FOLLOW_WIDEST // 255))
        return command

    def _path(self, brightness, lights):
        where = self._where() if lights["follow_path"] else None
        if where is None:
            return {**OFF, "mask": ALL_SEGMENTS, "brightness": brightness, "color": WARM}
        return {**OFF, "effect": "spot", "mask": ALL_SEGMENTS, "brightness": brightness, "color": WARM, "speed": PATH_HALF, "param": where}

    def _where(self):
        if self.person is None:
            return self.spot
        found = along_strip(self.shape(), *self.person, self.settings["lights"]["din_at_start"])
        return self.spot if found is None else found

    @staticmethod
    def _steady(command):
        """The command with a spot's place left out, so that following someone is not a change of scene."""
        return {**command, "param": None} if command["effect"] == "spot" else command

    def update(self, now):
        if not self.online or self.pending or (self.retry_at is not None and now < self.retry_at):
            return
        layer, command = self.wanted()
        if self.shown == (layer, self._steady(command)):
            return
        self._send(layer, command, now)

    def _send(self, layer, command, now):
        seq = self.send({**command, "plain": True} if self.plain else command)
        if seq is None:
            self.retry_at = now + self.retry_wait
            return
        self.retry_at = None
        self.pending_layer = (layer, "static" if self.plain else command["effect"])
        self.shown = (layer, self._steady(command))
        self.spot = command["param"] if command["effect"] == "spot" else self.spot
        self.pending, self.sent_ms = (seq, now), now

    def follows(self):
        """Whether a spot can follow someone here: a strip is drawn on a wall."""
        return along_strip(self.shape(), 0, 0) is not None

    def snapshot(self):
        """wanted: what the rules ask of the strip; showing and effect: what the light node last said it shows, None
        while that is not known (sent and not answered, refused, or no answer); plain: it takes steady colours only.
        The page said the wanted, a blinking red the node had refused or showed steady (review 11, B-092)."""
        layer, command = self.wanted()
        shown = self.confirmed if self.online else None
        return {"wanted": layer, "showing": shown and shown[0], "effect": shown and shown[1], "waiting": self.pending is not None,
                "plain": self.plain,
                "command": {**command, "color": list(command["color"]), "color2": list(command["color2"])},
                "online": self.online, "result": self.result, "follows": self.follows(), "asking": len(self.concerns)}
