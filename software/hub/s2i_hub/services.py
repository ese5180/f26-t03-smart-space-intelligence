"""Room services as pure rules: what happened in, what the room's devices should do out. Nothing here touches the network.

Each source has its own copy, so practice and recordings never move the live room. A light decision goes to the strip
through lights.py, which also knows what else the strip may be showing. Curtain commands have no path to a motor yet, so
those are only carried out in practice; on a live gateway they are logged as decisions."""
CURTAIN_TRAVEL_MS = 8000


def in_hours(minute, start, end):
    """minute of the day against a window that may wrap past midnight."""
    return start <= minute < end if start <= end else minute >= start or minute < end


def minutes(text):
    hours, _, mins = text.partition(":")
    return int(hours) * 60 + int(mins)


class RoomServices:
    def __init__(self, settings):
        self.settings = settings
        self.light = {"on": False, "brightness": 0, "since_ms": None, "reason": None}
        self.light_off_ms = None
        # track: the bed it got out of, lighting the night path. Back in that bed it puts the light out early, once
        # all are; anyone else into a bed put it out on someone still on their way (Codex's review 29A), and so did
        # someone else under the same number, into another bed (Codex's review 34A); the time it is held does
        self.light_for = {}
        self.unknown_until = None   # lit for someone no longer known by a number (the radar started again): to then
        self.curtain = {"position": 0.0, "from": 0.0, "target": None, "moved_ms": None}

    def _light_on(self, t_ms, reason):
        path = self.settings["night_path"]
        self.light = {"on": True, "brightness": path["brightness"], "since_ms": t_ms, "reason": reason}
        self.light_off_ms = t_ms + path["hold_s"] * 1000
        return [("service.light", {"on": True, "brightness": path["brightness"], "reason": reason})]

    def forget_tracks(self):
        """The radar's numbers start again: whoever lit the path is no longer known by one. The light stays on to its
        time for them, whoever else lights it and goes back to bed meanwhile (Codex's review 31A)."""
        if self.light["on"] and self.light_for and self.light_off_ms is not None:
            self.unknown_until = max(self.unknown_until or 0, self.light_off_ms)
        self.light_for = {}

    def _light_out(self, t_ms):
        self.light_for = {}
        self.unknown_until = None
        self.light = {"on": False, "brightness": 0, "since_ms": t_ms, "reason": None}
        self.light_off_ms = None
        return [("service.light", {"on": False, "brightness": 0})]

    def _curtain_position(self, t_ms):
        curtain = self.curtain
        if curtain["target"] is None:
            return curtain["position"]
        travelled = max(0, t_ms - curtain["moved_ms"]) / CURTAIN_TRAVEL_MS
        step = curtain["target"] - curtain["from"]
        done = abs(step) <= travelled
        return curtain["target"] if done else curtain["from"] + travelled * (1 if step > 0 else -1)

    def _wave(self, detail, t_ms):
        wave = self.settings["curtain_wave"]
        if not wave["enabled"] or not (wave["anywhere"] or detail.get("kind") == "curtain"):
            return []
        position = self._curtain_position(t_ms)
        moving = self.curtain["target"] is not None and position != self.curtain["target"]
        if moving:  # A wave during travel stops it, which is the safe reading of a change of mind.
            self.curtain = {"position": position, "from": position, "target": None, "moved_ms": None}
            return [("service.curtain", {"action": "stop", "position": round(position, 2)})]
        target = 0.0 if position > .5 else 1.0
        self.curtain = {"position": position, "from": position, "target": target, "moved_ms": t_ms}
        return [("service.curtain", {"action": "open" if target else "close", "position": round(position, 2)})]

    def note(self, kind, detail, t_ms, minute_of_day):
        """Called for each timeline note of this source."""
        if kind == "gesture.wave":
            return self._wave(detail, t_ms)
        path = self.settings["night_path"]
        if kind not in ("zone.entered", "zone.left") or not path["enabled"]:
            return []
        is_bed = detail.get("kind") == "bed"
        if is_bed and kind == "zone.entered":
            track = detail.get("track")
            if not self.light["on"] or self.light_for.get(track, object()) != detail.get("zone"):
                return []   # not one who lit it, or not back in the bed they left
            del self.light_for[track]
            if self.light_for or (self.unknown_until is not None and t_ms < self.unknown_until):
                return []   # someone else is still on their way
            return self._light_out(t_ms)
        if is_bed and kind == "zone.left":
            # A track that ends in the bed is someone asleep and not moving, not someone getting up.
            if not detail.get("lost") and in_hours(minute_of_day, minutes(path["from"]), minutes(path["to"])):
                self.light_for[detail.get("track")] = detail.get("zone")
                return self._light_on(t_ms, "left the bed")
        elif self.light["on"]:
            self.light_off_ms = t_ms + path["hold_s"] * 1000  # still on the way
        return []

    def tick(self, t_ms):
        notes = []
        if self.light["on"] and self.light_off_ms is not None and t_ms >= self.light_off_ms:
            if self.unknown_until is not None and t_ms < self.unknown_until:
                # lit for someone no longer known: to their time, though a later one asked for less (Codex's 32A)
                self.light_off_ms = self.unknown_until
            else:
                notes += self._light_out(t_ms)
        curtain = self.curtain
        if curtain["target"] is not None and self._curtain_position(t_ms) == curtain["target"]:
            self.curtain = {"position": curtain["target"], "from": curtain["target"], "target": None, "moved_ms": None}
            notes.append(("service.curtain", {"action": "arrived", "position": curtain["target"]}))
        return notes

    def snapshot(self, t_ms):
        return {"light": self.light, "curtain": {"position": round(self._curtain_position(t_ms), 3),
                                                  "moving": self.curtain["target"] is not None}}
