"""The day-to-day services of a room, as pure rules: long bathroom visits, nights, mornings, empty rooms and housekeeping.

Care watches for an emergency. These watch for what a carer or a hotel would want to know in the ordinary run of a day,
so they raise a quiet concern, never an alarm. Nothing is claimed while the radar is down. On a stage nobody can wait
ten minutes, so a demo timer shortens the waits on the live room, and says so wherever it shows.

What people do in their room is theirs. A hotel must not learn how often a guest uses the bathroom, so everything about
a person's body or sleep is off until someone turns it on with that person's agreement, and is not even counted till then.

The radar does not see through a bathroom door. Someone going in leaves a track that ends there, and the room then looks
empty. So a visit lasts until somebody is seen again, and until then the room does not count as empty either.

A track can also end on someone asleep, so a track that ends in the bed area is not someone getting up: they have to be
seen out of it. Bed alarms have been shown not to prevent falls and do disturb sleep, so a night is summed up in the
morning, and only a long absence is mentioned at the time. The waits are reasoned, not measured on real residents.

Housekeeping in the room is not the guest coming back, so someone says when they start and finish. A room marked not
rented with someone in it, or rented and empty for a day, is what a front desk calls a skip or a sleeper. The radar going
quiet is mentioned too: a room that says nothing is not a room that is fine."""
from .services import in_hours, minutes as clock_minutes
from .settings import sensing_off


def up_hours(settings, minute):
    """Whether getting up now is up at night: from the night's start (rest.night_from) to the wake-up time
    (routines.wake_at). Shared with rest.py, whose question about someone up at night ends there too."""
    return in_hours(minute, clock_minutes(settings["rest"]["night_from"]),
                    clock_minutes(settings["routines"].get("wake_at") or settings["rest"]["night_to"]))

MORNING_FROM = 5 * 60    # activity from here on counts as being up
BED_SINCE_MS = 12 * 3600_000   # in bed before the night began counts from then if no longer ago than this
SUMMARY_AFTER_MIN = 30   # the night's summary comes this long after the night ends
SETTLED_MS = 10 * 60_000 # in bed this long before getting up counts as a night trip
TRIP_MS = 60_000         # back within this was not really up
VISIT_MS = 30_000        # in the bathroom area this long is a visit, not walking past
GAP_KEEP_MS = 60_000     # who is up at night, in the bathroom or out of bed is kept through a gap in frames this long
TRACK_KEPT_MS = 2_000    # the one up at night is known by their track only while it is seen with no longer gap than this
# What may be raised, or stay open, with no frames: the guest's own switches, nobody up yet this morning, and the radar
# not reporting. The rest say where someone is, which nothing can say then (B-155).
BLIND_OK = ("dnd", "morning", "silent", "service")
DEMO_SHORTEN = 20        # a minute of a wait is three seconds on the demo timer
SEEN_LATELY_MS = 60_000            # occupied lasts ten minutes after anyone was seen, which is not someone being in
UNRENTED_IN_MS = 10 * 60_000       # someone in a room marked not rented for this long
LONG_SERVICE_MS = 2 * 3_600_000    # housekeeping left on for this long has probably been forgotten
RENTED_EMPTY_MS = 24 * 3_600_000   # a rented room looking empty for this long


class Routines:
    def __init__(self, settings, shorten=1, practice=False):
        self.settings = settings
        self.practice_shorten = shorten   # practice is watched by people waiting for it
        self.practice = practice # and shows every service, whatever is switched on
        self.open = {}           # what -> what the page and the message need
        self.visit = None        # {"name", "since_ms", "left_ms", "counted"}: left_ms is None while the track is in the area
        self.bed_ms = None       # when someone settled in the bed area
        self.in_bed_ms = None    # when someone got into bed at night, until seen getting out, for the night's summary
        self.bed_since = None    # when someone last got into bed, at any hour, until seen getting out (B-094)
        self.bed_area = None     # {"zone", "name"}: the bed the bed times above are of, the last one entered or left
        self.up_lost = False     # who was up at night no longer followed, and not known to be back in bed (rest.py)
        self.up_from = None      # {"zone", "name", "track", "seen_ms"}: the bed someone got up from at night, their track
        # (up_id, t_ms): the one up last seen back in a bed for certain, under their own track: which getting up it ends,
        # and when (rest.py). With only the time, someone else's getting up after it, back for certain, ended the
        # question about the first (review P3J); by its up_ms, one in a replay whose clock went back to the same
        # moment did (review of P3K)
        self.back = None
        self.up_id = None        # the getting up now counted (up_ms), by its own number in this room
        self.ups = 0             # getting ups numbered so far
        self.elsewhere_ms = None  # when someone last came into an area other than a bed, for the morning's next look
        self.out_of_bed = False   # and whether it was getting out of a bed, not only coming into another area
        self.elsewhere_tracks = set()   # the tracks that came into another area: up once one of them is seen outside every bed
        self.up_ms = None        # when someone was seen out of bed at night
        self.up_counted = False
        self.seen_up = False     # someone was up and about this morning
        self.morning_done = False
        self.ticked_ms = None
        self.night_open = False
        self.night = self._new_night()
        self.away_since_ms = None
        self.away_s = 0
        self.ready_said = False
        self.dnd_since_ms = None
        self.in_service = settings["guest"]["in_service"]
        self.service_ms = None
        self.in_since_ms = None  # how long someone other than housekeeping has been in
        self.silent_ms = None
        self.door_ms = None      # when someone was last at the door at night
        self.unknown = {}        # area id, or name ("*" for all) -> {"since", "kind", "name"}: unknown since then (frames stopped, a new layout)
        self.set_aside = {}      # what -> which one (_instance) was raised and told, then set aside in a gap in frames (B-155)

    @property
    def shorten(self):
        return max(self.practice_shorten, DEMO_SHORTEN if self.settings["demo_timer"] else 1)

    @staticmethod
    def _new_night():
        return {"up": 0, "bathroom": 0, "longest_ms": 0, "bed_at": None, "up_at": None, "in_bed_ms": 0, "left_unseen": False}

    def _on(self, key):
        return self.practice or self.settings["routines"][key]

    def _wait_ms(self, key):
        return self.settings["routines"][key] * 1000 / self.shorten

    def _instance(self, what):
        """Which one of its kind a routine is about: this bathroom visit, this time up at night, this time at the door."""
        if what == "bathroom":
            return (self.visit or {}).get("name"), (self.visit or {}).get("since_ms")
        return {"night": self.up_ms, "left": self.door_ms, "away": self.away_since_ms, "mismatch": self.in_since_ms}.get(what)

    def blind(self):
        """The frames have stopped (the link went down, or they came too late): what says where someone is is set aside
        at once, to be picked up as it was when they come back, and nothing new is said or counted meanwhile. Set aside
        only at the next tick, it stayed open with the link down (review 10, B-155)."""
        notes = []
        for what in [what for what in self.open if what not in BLIND_OK]:
            self.set_aside[what] = self._instance(what)
            notes += self._clear(what, "unknown")
        return notes

    def _raise(self, what, t_ms, **detail):
        self.open[what] = {"what": what, "since_ms": t_ms, **detail}
        # the very one staff were told of before the gap in frames is not told again; another (a new visit) is
        # (review 10, B-155)
        if what in self.set_aside and self.set_aside.pop(what) == self._instance(what):
            self.open[what]["resumed"] = True
        return [("routine.raised", dict(self.open[what]))]

    def _clear(self, what, reason="ok"):
        return [("routine.cleared", {"what": what, "reason": reason})] if self.open.pop(what, None) else []

    def _forget(self):
        """Without frames, nothing is known about who is where."""
        self.up_lost = self.up_lost or self.up_ms is not None   # forgotten, not back in bed (review P3E)
        self.bed_area = None
        self.set_aside = {}
        self.visit = None
        self.up_ms = None
        self.bed_ms = None
        self.in_bed_ms = None
        self.bed_since = None
        self.door_ms = None
        return [note for what in list(self.open) if what not in ("dnd", "service") for note in self._clear(what, "unknown")]  # that is the guest's own switch

    def _expire(self, entry):
        """One area unknown for GAP_KEEP_MS, frames coming: what was known in it from before it went unknown is
        forgotten, and only that. A visit seen since, there or anywhere else, stays (review P3D: the hall out of sight
        for a minute forgot a bathroom visit seen half a second before, and its half hour never came)."""
        since, kind, notes = entry["since"], entry["kind"], []
        if self.visit and self._in(entry, self.visit) and self.visit["since_ms"] < since:
            self.visit = None
            self.set_aside.pop("bathroom", None)
            notes += self._clear("bathroom", "unknown")
        if kind == "bed" and (self.bed_area is None or self._in(entry, self.bed_area)):
            # only the bed the times are of: another bed out of sight said nothing of this one (review P3E: Bed B unknown
            # for a minute ended the question about someone up from Bed A, as if they were back in bed)
            if self.bed_ms is not None and self.bed_ms < since:
                self.bed_ms = None
            if self.in_bed_ms is not None and self.in_bed_ms < since:
                self.in_bed_ms = None
            if self.bed_since is not None and self.bed_since[0] < since:
                self.bed_since = None
            if self.up_ms is not None and self.up_ms < since:
                self.up_ms = None
                self.up_lost = True   # forgotten, not seen back in bed: rest.py keeps its question to its alert
                self.set_aside.pop("night", None)
                notes += self._clear("night", "unknown")
        if kind == "door" and self.door_ms is not None and self.door_ms < since:
            self.door_ms = None
            self.set_aside.pop("left", None)
            notes += self._clear("left", "unknown")
        return notes

    @staticmethod
    def _in(entry, visit):
        """Whether a visit is to this area: by id when both have one, by name otherwise."""
        if visit.get("zone") and entry.get("zone"):
            return visit["zone"] == entry["zone"]
        return visit.get("name") == entry.get("name")

    @staticmethod
    def _whole(area, entry):
        """An unknown that does not say which area, or what kind it is: the whole room's."""
        return area == "*" or entry["kind"] is None

    def _unsure(self, kind):
        """Whether an area of this kind, or the whole room, is unknown now and not yet forgotten."""
        return any(self._whole(area, entry) or entry["kind"] == kind for area, entry in self.unknown.items())

    def _bed_unsure(self):
        """Whether the bed the bed times are of is unknown now (any bed, while they are of none)."""
        if self.bed_area is None:
            return self._unsure("bed")
        return any(self._whole(area, entry) or (entry["kind"] == "bed" and self._in(entry, self.bed_area))
                   for area, entry in self.unknown.items())

    def _is_night(self, minute):
        """Night is the beds-and-sofas night (rest.py), 21:00 to 09:00 unless set otherwise, not the night light's."""
        rest = self.settings["rest"]
        return in_hours(minute, clock_minutes(rest["night_from"]), clock_minutes(rest["night_to"]))

    def _up_hours(self, minute):
        """When getting up is up at night: from the night's start to the wake-up time, 07:00 unless set otherwise (the
        user, 11/24, B-039: up at 07:30 was a night trip, the night lasting till 09:00)."""
        return up_hours(self.settings, minute)

    def _back_in_bed(self, t_ms):
        if self.up_ms is not None and self.up_counted:
            self.night["longest_ms"] = max(self.night["longest_ms"], t_ms - self.up_ms)
        if self.up_ms is not None or self.bed_ms is None:
            # Back from being up, or newly in bed. A new track on someone already in bed (the radar lets a still sleeper
            # go and starts a track on them as they get up) keeps when they went to bed: reset, getting up never
            # counted as settled and the night-up rule never asked (fourth review, 11/21).
            self.bed_ms = t_ms
        self.up_ms, self.up_counted = None, False
        self.up_lost = False   # seen back in bed
        self.up_from = None
        return self._clear("night")

    def _out_of_bed(self, t_ms, minute, detail):
        if detail.get("lost"):
            return []  # they may well still be there, asleep and not moving
        settled = self.bed_ms is not None and t_ms - self.bed_ms >= SETTLED_MS / self.shorten
        self.bed_ms = None
        if self._up_hours(minute) and settled and self._on("night_on"):
            self.ups += 1
            self.up_id = self.ups
            self.up_ms = t_ms
            self.up_lost = False
            self.up_from = {"zone": detail.get("zone"), "name": detail.get("name"), "track": detail.get("track"), "seen_ms": t_ms}
        return []

    def layout(self, zones):
        """New areas: a visit to a bathroom, or a night in a bed, that is no longer drawn ends with it, and so does the
        reminder of that visit: kept, "A long time in the bathroom" stayed on Home for good (review of 11/23, B-096).
        Returns the notes."""
        notes = []
        if self.visit and not any(z["kind"] == "bathroom" and z["name"] == self.visit["name"] for z in zones):
            self.visit = None
            notes += self._clear("bathroom", "layout")
        if not any(z["kind"] == "bed" for z in zones):
            self.bed_ms = self.in_bed_ms = self.bed_since = None
        return notes

    def note(self, kind, detail, t_ms, minute, seen=None):
        """Called for each timeline note of this source. Areas going unknown forget who is where only once they have
        been unknown for GAP_KEEP_MS: forgotten at once, a 3 s gap (a BLE drop, the 4 s reconnect, saving the areas)
        lost someone up at night in the bathroom, and nothing ever asked after them (fourth review, 11/21)."""
        # each area unknown on its own: another area known again is not the bathroom known again (review P3C, B-161)
        area = detail.get("zone") or detail.get("name") or "*"   # by id: two areas may share a name
        if kind == "zone.state" and detail.get("state") == "unknown":
            self.unknown.setdefault(area, {"since": t_ms, "kind": detail.get("kind"), "name": detail.get("name"),
                                           "zone": detail.get("zone")})
            return []
        if kind.startswith("zone."):
            self.unknown.pop(area, None)   # known again: its state, or someone seen entering or leaving it
            self.unknown.pop("*", None)    # and frames are coming
            if area == "*":
                self.unknown.clear()
        if kind not in ("zone.entered", "zone.left"):
            return []
        place, arriving = detail.get("kind"), kind == "zone.entered"
        if place == "door" and not arriving and self._is_night(minute) and self._on("left_on"):
            self.door_ms = t_ms
        if place == "bathroom":
            if arriving:
                self.visit = {"name": detail.get("name"), "zone": detail.get("zone"), "since_ms": t_ms, "left_ms": None,
                              "counted": False}
            elif self.visit:
                self.visit["left_ms"] = t_ms
        notes = []
        if (place != "bed" and arriving) or (place == "bed" and not arriving and not detail.get("lost")):
            # up only if nobody is in a bed when the morning next looks: a walkway drawn over the bed took someone lying
            # in it for up, and its note can come before the bed's (review 22A, B-095); and out of one of two
            # beds drawn over each other is still in the other (review 23A). Up in the night is not this morning
            if minute >= MORNING_FROM:
                if self.elsewhere_ms is None:
                    self.elsewhere_tracks = set()
                self.out_of_bed = (self.elsewhere_ms is not None and self.out_of_bed) or place == "bed"
                if place != "bed":
                    self.elsewhere_tracks.add(detail.get("track"))
                self.elsewhere_ms = t_ms
        if place == "bed":
            how = self.back_how(detail, t_ms, seen) if arriving and (self.up_ms is not None or self.up_lost) else "theirs"
            if how is None:
                # someone else into another bed, or into theirs with them seen elsewhere: who is up is not back (review
                # P3F, P3G: it ended the question about them, and staff were never told)
                return notes
            lost = self.up_lost or (self.up_ms is not None and how != "theirs")
            if arriving and how == "theirs" and self.up_ms is not None:
                self.back = (self.up_id, t_ms)   # the one up from then, back for certain
            self.bed_area = {"zone": detail.get("zone"), "name": detail.get("name")}
            self._bed_times(t_ms, minute, arriving, detail.get("lost"))
            notes += self._back_in_bed(t_ms) if arriving else self._out_of_bed(t_ms, minute, detail)
            if arriving:
                # counted back in bed here all the same; not known to be them, the question about them goes on (rest.py)
                self.up_lost = lost
        return notes

    def saw(self, seen, t_ms):
        """Each frame's tracks: the one up at night is known by their track while it is seen with no gap longer than
        TRACK_KEPT_MS; after one, that number may be anyone's (review P3H: the same number after two minutes unseen, and
        after two frames unseen, was taken for them)."""
        up_from = self.up_from
        if self.up_ms is None or not up_from or up_from.get("track") is None or up_from["track"] not in seen:
            return
        if t_ms - up_from["seen_ms"] > TRACK_KEPT_MS:
            self.up_from = {**up_from, "track": None}
        else:
            up_from["seen_ms"] = t_ms

    def back_how(self, detail, t_ms, seen=None):
        """Going into a bed, with someone up at night or no longer followed: "theirs" when it is their own track, seen
        all along, so they are back for certain; "maybe" into the very bed they left under another track, theirs seen
        nowhere now (or after they were lost: not known to be them); None for someone else into another bed, or into
        theirs while they are seen elsewhere (reviews P3F-P3H). Only "theirs" ends the question about them (rest.py)."""
        up_from = self.up_from
        if self.up_ms is None or not up_from:
            return "maybe"
        track = up_from.get("track")
        if (track is not None and detail.get("track") == track and t_ms - up_from["seen_ms"] <= TRACK_KEPT_MS):
            return "theirs"
        if not self._in({"zone": detail.get("zone"), "name": detail.get("name")}, up_from):
            return None
        if track is not None and seen is not None and track in seen:
            return None
        return "maybe"

    def _bed_times(self, t_ms, minute, arriving, lost):
        """When they went to bed at night and got up, for the morning summary (user, 11/10). A track lost in bed is
        them still there."""
        if arriving:
            self.bed_since = (t_ms, minute)   # at night or not: in bed before it began is in bed for it (B-094)
        elif not lost:
            self.bed_since = None
        if not self._on("night_on"):
            return
        if arriving and self.in_bed_ms is None and self._is_night(minute):
            self.in_bed_ms = t_ms
            self.night["left_unseen"] = False
            self.night["bed_at"] = self.night["bed_at"] or f"{minute // 60:02d}:{minute % 60:02d}"
        elif not arriving and not lost and self.in_bed_ms is not None:
            self.night["in_bed_ms"] += max(0, t_ms - self.in_bed_ms)   # a clock put back adds nothing
            self.night["up_at"] = f"{minute // 60:02d}:{minute % 60:02d}"
            self.night["left_unseen"] = False
            self.in_bed_ms = None

    def _bathroom(self, t_ms, minute, occupancy):
        visit = self.visit
        if visit is None:
            return []
        if visit["left_ms"] is not None and occupancy["state"] == "occupied" and occupancy["since_ms"] > visit["left_ms"]:
            self.visit = None  # seen after leaving the area, so they came back out
            return self._clear("bathroom")
        notes = []
        if self._on("bathroom_on"):
            stayed = t_ms - visit["since_ms"] >= VISIT_MS / self.shorten
            if stayed and not visit["counted"]:
                visit["counted"] = True
                self.night["bathroom"] += self._is_night(minute)
                notes.append(("routine.bathroom_visit", {}))
            if "bathroom" not in self.open and t_ms - visit["since_ms"] >= self._wait_ms("bathroom_s"):
                notes += self._raise("bathroom", t_ms, name=visit["name"], minutes=round((t_ms - visit["since_ms"]) / 60_000 * self.shorten))
        return notes

    def _night(self, t_ms, minute, occupancy):
        notes = []
        if not self._up_hours(minute) or not self._on("night_on"):
            self.up_lost, self.up_from = False, None   # the night over: nothing of it goes on
        if self.up_ms is not None:
            if not self._up_hours(minute) or not self._on("night_on"):
                self.up_ms = None
                notes += self._clear("night")
            else:
                if not self.up_counted and t_ms - self.up_ms >= TRIP_MS / self.shorten:
                    self.up_counted = True
                    self.night["up"] += 1
                    notes.append(("routine.night_trip", {}))
                # with beds and sofas on, rest.py asks the person first and tells staff after (user, 11/10)
                if "night" not in self.open and t_ms - self.up_ms >= self._wait_ms("night_s") and not self.settings["rest"]["enabled"]:
                    notes += self._raise("night", t_ms, minutes=round((t_ms - self.up_ms) / 60_000 * self.shorten))
        if occupancy["state"] == "vacant" and self.in_bed_ms is not None:
            # the room known empty: whoever was in bed went unseen, by the time it went quiet at the latest. Counted to
            # then, and when they got up left unknown: counted on, an empty room was in bed till morning (review 23A)
            until = min(t_ms, max(self.in_bed_ms, occupancy.get("since_ms") or t_ms))
            self.night["in_bed_ms"] += max(0, until - self.in_bed_ms)
            self.in_bed_ms = None
            # and when they last got up is not known: a time from before stood for it, and "still there" for none
            # (review 24A)
            self.night["up_at"], self.night["left_unseen"] = None, True
        if occupancy.get("up_out_of_bed") and self.in_bed_ms is not None:
            # seen out of every bed, every bed known empty, with no getting up seen (their track lost in bed): out by
            # now, when unknown. Counted on, it was in bed all night with them up (review 25A)
            self.night["in_bed_ms"] += max(0, t_ms - self.in_bed_ms)
            self.in_bed_ms = None
            self.night["up_at"], self.night["left_unseen"] = None, True
        if occupancy.get("up_out_of_bed") or occupancy["state"] == "vacant":
            # up, or the room known empty, at any hour: a track lost in bed is not them still there. Kept until night,
            # 11:00 in bed and up at 12:00 was in bed from 11:00 at 21:00 (review 19B); and the room known
            # empty at 21:00 and not sure at 21:01 was in bed from 20:00 again (review 22A)
            self.bed_since = None
        if self._is_night(minute):
            self.night_open = self.night_open or occupancy["state"] != "unknown"  # a night nobody watched has nothing to sum up
            since = self.bed_since
            # in bed when the night begins, not only in bed once: a room known empty then has nobody in its bed
            if (since is not None and self.in_bed_ms is None and self._on("night_on") and t_ms - since[0] < BED_SINCE_MS
                    and occupancy["state"] != "vacant"):
                # in bed before the night began (20:50, the night from 21:00): no going to bed came at night, and the
                # whole night had nothing of it; it is counted from when they went to bed (review of 11/23, B-094)
                self.in_bed_ms = since[0]
                self.night["bed_at"] = self.night["bed_at"] or f"{since[1] // 60:02d}:{since[1] % 60:02d}"
        elif self.night_open and (minute - clock_minutes(self.settings["rest"]["night_to"])) % 1440 >= SUMMARY_AFTER_MIN:
            self.night_open = False
            night, self.night = self.night, self._new_night()
            if self.in_bed_ms is not None:   # still in bed: counted up to now, and up_at left for not yet
                night["in_bed_ms"] += max(0, t_ms - self.in_bed_ms)
                night["up_at"], self.in_bed_ms = None, None
            if self._on("night_on") or self._on("bathroom_on"):
                notes.append(("routine.night_summary", {"up": night["up"], "bathroom": night["bathroom"], "longest_min": round(night["longest_ms"] / 60_000),
                                                        "bed_at": night["bed_at"], "up_at": night["up_at"], "in_bed_min": round(night["in_bed_ms"] / 60_000),
                                                        "left_unseen": night["left_unseen"]}))
        return notes

    def _seen_outside(self, occupancy):
        """One of the tracks that came into another area seen outside every bed now; for a note with no track, or
        a room that does not say whose, anyone."""
        tracks = occupancy.get("outside_tracks")
        return any(track in tracks if track is not None and tracks is not None else bool(occupancy.get("outside_beds"))
                   for track in self.elsewhere_tracks)

    def forget_tracks(self):
        """The radar's numbers start again: coming into another area under a number says nothing of whose it is now.
        Getting out of a bed stays; who got up can no longer be told by number (back_from)."""
        if self.elsewhere_ms is not None and not self.out_of_bed:
            self.elsewhere_ms = None
        self.elsewhere_tracks = set()
        if self.up_from:
            self.up_from = {**self.up_from, "track": None}

    def _morning(self, t_ms, minute, occupancy):
        by = clock_minutes(self.settings["routines"]["morning_by"])
        slept = self.ticked_ms is not None and self.ticked_ms < t_ms - minute * 60_000  # a computer can sleep through the small hours
        self.ticked_ms = t_ms
        notes = []
        if minute < MORNING_FROM or slept:
            self.seen_up = self.morning_done = False
            self.elsewhere_ms = None
            self.out_of_bed = False
            notes = self._clear("morning", "a new day")
        # out of bed, or elsewhere, and nobody in a bed: up. Held by a bed, they are not (bed_since, in_bed: the word is
        # let go). Out of a bed, the bed's own word: up unless someone is in a bed's area now, with no bed holding them,
        # and then the next look says which (one frame back in the bed's area took getting up away, review
        # 28A). Into another area only, which can be drawn over a bed's edge: up once someone is seen outside every bed;
        # a frame with nobody in it says nothing (it was taken for up, review 29A). Seen outside: the one that
        # came into it, not anyone, a visitor across the room was taken for the one by the bed (review 30A).
        out = self.elsewhere_ms is not None and self.bed_since is None and not occupancy.get("in_bed")
        in_area = bool(occupancy.get("in_bed_area"))
        elsewhere = out and (not in_area if self.out_of_bed else self._seen_outside(occupancy))
        undecided = out and not elsewhere
        if not undecided:
            self.elsewhere_ms = None
            self.out_of_bed = False
        if minute >= MORNING_FROM and (occupancy.get("up_out_of_bed") or elsewhere) and not self.seen_up:
            # someone seen out of bed, nobody in it: up, whether or not an area said so. Their track lost in bed, they
            # got up where no area is drawn and were said at 10:00 not to be up (review of 11/23, B-095)
            self.seen_up = True
            notes += self._clear("morning")
        if minute < max(MORNING_FROM, by) or self.morning_done or not self._on("morning_on") or (undecided and in_area and not self.seen_up):
            return notes
        self.morning_done = True
        return notes + self._raise("morning", t_ms) if not self.seen_up and occupancy["state"] == "occupied" else notes

    def _service(self, t_ms):
        """Noticed here rather than where the button is pressed, like every other change of the settings."""
        now = self.settings["guest"]["in_service"]
        if now and self.service_ms is None:
            self.service_ms = t_ms
        if now == self.in_service:
            if now and "service" not in self.open and t_ms - self.service_ms >= LONG_SERVICE_MS / self.shorten:
                return self._raise("service", t_ms)
            return []
        self.in_service = now
        if not now:
            self.service_ms = None
        self.away_since_ms = None
        self.ready_said = False
        return [("routine.service", {"started": now}), *self._clear("service")]

    def _mismatch(self, t_ms, occupancy):
        guest, state = self.settings["guest"], occupancy["state"]
        seen = state == "occupied" and (occupancy.get("resting") or t_ms - occupancy["since_ms"] < SEEN_LATELY_MS / self.shorten)
        self.in_since_ms = (self.in_since_ms or t_ms) if seen and not self.in_service else None
        lingering = self.in_since_ms is not None and not guest["rented"] and t_ms - self.in_since_ms >= UNRENTED_IN_MS / self.shorten
        deserted = state == "vacant" and guest["rented"] and t_ms - occupancy["since_ms"] >= RENTED_EMPTY_MS / self.shorten
        if not self._on("mismatch_on") or not (lingering or deserted):
            return self._clear("mismatch")
        return [] if "mismatch" in self.open else self._raise("mismatch", t_ms, empty=deserted)

    def _silent(self, t_ms, reporting):
        if reporting or sensing_off(self.settings):
            self.silent_ms = None
            return self._clear("silent")
        self.silent_ms = self.silent_ms or t_ms
        if self._on("silent_on") and "silent" not in self.open and t_ms - self.silent_ms >= self._wait_ms("silent_s"):
            return self._raise("silent", t_ms, minutes=round((t_ms - self.silent_ms) / 60_000 * self.shorten))
        return []

    def _left(self, t_ms, occupancy):
        if self.door_ms is None:
            return []
        if not self._on("left_on"):
            self.door_ms = None
            return self._clear("left")
        if occupancy["state"] == "occupied" and occupancy["since_ms"] > self.door_ms:
            self.door_ms = None  # seen in the room after the door, so they did not go out
            return self._clear("left")
        if "left" not in self.open and t_ms - self.door_ms >= self._wait_ms("left_s"):
            return self._raise("left", t_ms)
        return []

    def _away(self, t_ms, occupancy):
        if self.in_service:
            return []
        state, since_ms = occupancy["state"], occupancy["since_ms"]
        if self.away_since_ms is not None and state == "occupied":
            away_s = max(0, round((t_ms - self.away_since_ms) / 1000))  # the clock can be put back while they are out
            self.away_s += away_s
            self.away_since_ms = None
            return [("routine.back", {"away_s": away_s})]
        if (self.away_since_ms is None and state == "vacant" and self._on("away_on") and self.visit is None
                and t_ms - since_ms >= self._wait_ms("away_s")):
            self.away_since_ms = since_ms
            return [("routine.away", {"since_ms": since_ms})]
        return []

    def _housekeeping(self, t_ms, occupancy):
        guest = self.settings["guest"]
        if occupancy["state"] == "occupied" or not guest["make_up_room"] or self.in_service:
            self.ready_said = False
            return []
        if (occupancy["state"] == "vacant" and self._on("housekeeping_on") and not guest["do_not_disturb"] and not self.ready_said
                and self.visit is None and t_ms - occupancy["since_ms"] >= self._wait_ms("housekeeping_s")):
            self.ready_said = True
            return [("routine.housekeeping", {})]
        return []

    def _long_dnd(self, t_ms, occupancy):
        if not self.settings["guest"]["do_not_disturb"]:
            self.dnd_since_ms = None
            return self._clear("dnd")
        self.dnd_since_ms = self.dnd_since_ms or t_ms
        if self._on("dnd_on") and "dnd" not in self.open and t_ms - self.dnd_since_ms >= self._wait_ms("dnd_s"):
            return self._raise("dnd", t_ms, hours=round((t_ms - self.dnd_since_ms) / 3_600_000), room=occupancy["state"])
        return []

    def tick(self, t_ms, minute, occupancy, reporting=True):
        """occupancy is the state's own: occupied, vacant or unknown, and since when. reporting is False once frames have
        stopped coming: an unknown room can also be one the radar is watching but has not yet had long enough to call."""
        forgotten = []
        for entry in self.unknown.values():
            if t_ms < entry["since"]:
                # the clock put back since the area went unknown: the gap counts from now, not from a time still to
                # come (property tests, 11/24, B-161: unknown "since" an hour ahead, who was where was kept for an hour)
                entry["since"] = t_ms
        gone = [area for area, entry in self.unknown.items() if t_ms - entry["since"] >= GAP_KEEP_MS]
        if gone and (not reporting or any(self._whole(area, self.unknown[area]) for area in gone)):
            # the whole room unknown, or no frames, for GAP_KEEP_MS: nothing is known of who is where
            self.unknown.clear()
            forgotten = self._forget()
        else:
            for area in gone:   # frames coming, and one area still unknown: only what was in it from before goes
                forgotten += self._expire(self.unknown.pop(area))
        if any(self._whole(area, entry) for area, entry in self.unknown.items()):
            # the whole room unknown and who is where not yet forgotten: kept, so that a short gap picks up the same
            # visit, but nothing new is said of where anyone is meanwhile (B-161)
            return (forgotten + self._service(t_ms) + self._morning(t_ms, minute, occupancy) + self._long_dnd(t_ms, occupancy)
                    + self._silent(t_ms, reporting))
        if not reporting:
            # Without frames nothing is said or counted of where anyone is: the guest's own switches, the morning and
            # the radar's silence only (B-155). Who is where is kept meanwhile, so the same visit picks up again.
            return (forgotten + self.blind() + self._service(t_ms) + self._morning(t_ms, minute, occupancy)
                    + self._long_dnd(t_ms, occupancy) + self._silent(t_ms, reporting))
        # Each by its own areas: the bathroom's visit not while that bathroom is unknown, getting up at night not while
        # a bed is, the door not while a door is (review P3C: the hall seen again first was taken for the bathroom seen
        # again; P3D: and a hall still unknown held back a bathroom that was seen)
        bathroom = [] if self.visit and any(self._in(entry, self.visit) for entry in self.unknown.values()) \
            else self._bathroom(t_ms, minute, occupancy)
        night = [] if self._bed_unsure() else self._night(t_ms, minute, occupancy)
        left = [] if self._unsure("door") else self._left(t_ms, occupancy)
        return forgotten + (self._service(t_ms) + bathroom + night + self._morning(t_ms, minute, occupancy)
                            + self._away(t_ms, occupancy) + self._housekeeping(t_ms, occupancy) + self._long_dnd(t_ms, occupancy)
                            + self._mismatch(t_ms, occupancy) + self._silent(t_ms, reporting) + left)

    def snapshot(self):
        return {"open": list(self.open.values()), "away": self.away_since_ms is not None, "away_s": self.away_s, "night": self.night}
