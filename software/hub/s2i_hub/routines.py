"""The day-to-day services of a room, as pure rules: long bathroom visits, nights, mornings, empty rooms and housekeeping.

Care watches for an emergency. These watch for what a carer or a hotel would want to know in the ordinary run of a day,
so they raise a quiet concern, never an alarm, and each has its own switch. Nothing is claimed while the radar is down.

The radar does not see through a bathroom door. Someone going in leaves a track that ends there, and the room then looks
empty. So a visit lasts until somebody is seen again, and until then the room does not count as empty either."""
from .services import in_hours, minutes as clock_minutes


class Routines:
    def __init__(self, settings, shorten=1):
        self.settings = settings
        self.shorten = shorten   # practice is watched by people waiting for it
        self.open = {}           # what -> what the page and the message need
        self.visit = None        # {"name", "since_ms", "left_ms"}: left_ms is None while the track is in the area
        self.up_ms = None
        self.in_bed = False
        self.morning_done = False
        self.away_since_ms = None
        self.away_s = 0
        self.ready_said = False
        self.night_trips = 0

    def _wait_ms(self, key):
        return self.settings["routines"][key] * 1000 / self.shorten

    def _raise(self, what, t_ms, **detail):
        self.open[what] = {"what": what, "since_ms": t_ms, **detail}
        return [("routine.raised", dict(self.open[what]))]

    def _clear(self, what, reason="ok"):
        return [("routine.cleared", {"what": what, "reason": reason})] if self.open.pop(what, None) else []

    def _forget(self):
        """Without frames, nothing is known about who is where."""
        self.visit = None
        self.up_ms = None
        return [note for what in list(self.open) for note in self._clear(what, "unknown")]

    def note(self, kind, detail, t_ms, minute):
        """Called for each timeline note of this source."""
        if kind == "zone.state" and detail.get("state") == "unknown":
            return self._forget()
        if kind not in ("zone.entered", "zone.left"):
            return []
        place, arriving = detail.get("kind"), kind == "zone.entered"
        if place == "bathroom":
            if arriving:
                self.visit = {"name": detail.get("name"), "since_ms": t_ms, "left_ms": None}
            elif self.visit:
                self.visit["left_ms"] = t_ms
        if place != "bed":
            return []
        self.in_bed = arriving
        if arriving:
            self.up_ms = None
            return self._clear("night")
        path = self.settings["night_path"]
        notes = self._clear("morning")
        if in_hours(minute, clock_minutes(path["from"]), clock_minutes(path["to"])):
            self.up_ms = t_ms
            self.night_trips += 1
            notes.append(("routine.night_trip", {}))
        return notes

    def _bathroom(self, t_ms, occupancy):
        visit = self.visit
        if visit is None:
            return []
        if visit["left_ms"] is not None and occupancy["state"] == "occupied" and occupancy["since_ms"] > visit["left_ms"]:
            self.visit = None  # seen after leaving the area, so they came back out
            return self._clear("bathroom")
        settings = self.settings["routines"]
        if settings["bathroom_on"] and "bathroom" not in self.open and t_ms - visit["since_ms"] >= self._wait_ms("bathroom_s"):
            return self._raise("bathroom", t_ms, name=visit["name"], minutes=round((t_ms - visit["since_ms"]) / 60_000))
        return []

    def _night(self, t_ms, minute):
        if self.up_ms is None:
            return []
        path = self.settings["night_path"]
        if not in_hours(minute, clock_minutes(path["from"]), clock_minutes(path["to"])):
            self.up_ms = None
            return self._clear("night")
        settings = self.settings["routines"]
        if settings["night_on"] and "night" not in self.open and t_ms - self.up_ms >= self._wait_ms("night_s"):
            return self._raise("night", t_ms, minutes=round((t_ms - self.up_ms) / 60_000))
        return []

    def _morning(self, t_ms, minute):
        settings = self.settings["routines"]
        by = clock_minutes(settings["morning_by"])
        if minute < by:
            self.morning_done = False
            return []
        if self.morning_done or not settings["morning_on"]:
            return []
        self.morning_done = True
        return self._raise("morning", t_ms) if self.in_bed else []

    def _away(self, t_ms, occupancy):
        settings = self.settings["routines"]
        state, since_ms = occupancy["state"], occupancy["since_ms"]
        if self.away_since_ms is not None and state == "occupied":
            away_s = round((t_ms - self.away_since_ms) / 1000)
            self.away_s += away_s
            self.away_since_ms = None
            return [("routine.back", {"away_s": away_s})]
        if (self.away_since_ms is None and state == "vacant" and settings["away_on"] and self.visit is None
                and t_ms - since_ms >= self._wait_ms("away_s")):
            self.away_since_ms = since_ms
            return [("routine.away", {"since_ms": since_ms})]
        return []

    def _housekeeping(self, t_ms, occupancy):
        guest, settings = self.settings["guest"], self.settings["routines"]
        if occupancy["state"] == "occupied" or not guest["make_up_room"]:
            self.ready_said = False
            return []
        if (occupancy["state"] == "vacant" and settings["housekeeping_on"] and not guest["do_not_disturb"] and not self.ready_said
                and self.visit is None and t_ms - occupancy["since_ms"] >= self._wait_ms("housekeeping_s")):
            self.ready_said = True
            return [("routine.housekeeping", {})]
        return []

    def tick(self, t_ms, minute, occupancy):
        """occupancy is the state's own: occupied, vacant or unknown, and since when."""
        return (self._bathroom(t_ms, occupancy) + self._night(t_ms, minute) + self._morning(t_ms, minute)
                + self._away(t_ms, occupancy) + self._housekeeping(t_ms, occupancy))

    def snapshot(self):
        return {"open": list(self.open.values()), "away": self.away_since_ms is not None, "away_s": self.away_s, "night_trips": self.night_trips}
