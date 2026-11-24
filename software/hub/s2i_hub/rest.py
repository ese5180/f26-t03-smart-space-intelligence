"""Beds and sofas: someone there too long, or too still. Pure logic on the frame's own time.

These are the user's rules of 11/10 (01-Project-Plan/床沙发与长时间不动规则_2026-11-10.md), on what the radar can and
cannot tell. It measures no breathing, so asleep and fainted look alike. Someone on a bed reads as sitting, so a bed or a
sofa is known only from an area drawn there. And a track can end on someone lying still, so a track that ends in a bed or
on a sofa is them still there until they are seen leaving, or until the area has had not one radar point in it for
EMPTY_MS: a body there, however still, still gives the radar a point now and then. On 11/21 the user walked out at
16:53 past the sofa, the radar's last sight of them was inside the area drawn for it, and they were asked about and
staff told 30 minutes later, with no point in the area from 16:53:20 on. Being on the floor is Care's, anywhere, and
comes first.

- A stay in bed that goes into the night (21:00 to 09:00) is asked about 8.5 hours after it began, and staff are told 10 minutes later if
  nobody answers. Up at night and not back in bed after routines.night_s: asked, and staff told 10 minutes later. Both
  are about sleep, so they wait for the person's agreement (routines.night_on), as the night summary does.
- On a sofa, at any time: after 90 minutes a reminder to get up, and every 30 minutes after that, for the person only.
- By day, lying or sitting down in a bed or on a sofa with the points seen dropping fast, then not moving for 20 s: asked,
  and staff told 5 minutes after that. On mm-ADL the drop also fires on 11% of sitting down and 16% of getting into bed,
  and someone in bed cannot see the Hub's question, so staff hear in minutes, not seconds (user, 11/10).
- By day, in a bed or on a sofa without moving for 30 minutes: asked, and staff told 5 minutes after that. A nap is asked
  about too; the user took that.

Moving is MOVE_POINTS fast points on the track in a frame, or the track going STILL_M from where it was. Lying still on the
floor for 90 s on 11/4 had no fast point in 1063 frames, and in 420 more that evening; sitting at a desk on 11/10 had two
or more in 4.4% of frames, and walking in 32%. An answer is getting up and out of the area, moving, a wave, or "They are
OK" on the Hub. Sitting up in bed is not one: in bed that reads the same as lying.

What is usual for whoever lives here is learned (RestProfile): how long their nights in bed, their still spells by day and
their sittings on the sofa last. Once there are learn_after of a kind, its wait is the 90th percentile of them and a
margin, kept between the shortest and longest the settings allow (user, 11/10)."""
import json
import os
import math
from pathlib import Path
import sys

from .routines import Routines
from .services import in_hours, minutes as clock_minutes

PLACES = ("bed", "sofa")
STILL_M = .45            # a resting track wanders about this much (care.py)
MOVE_POINTS = 2          # fast points on the track in one frame that say someone moved
LEFT_GRACE_MS = 120_000  # a track sliding off the edge of a bed is not someone getting up: back within this, the stay goes on
EMPTY_MS = 120_000       # every track there lost and no radar point in the area this long: the area is empty
SUDDEN_WITHIN_MS = 5000  # the drop seen this soon before arriving, or any time after, until they move
NIGHT_LEARNED_MS = 3 * 3_600_000   # a night in bed this long is a night's sleep, worth learning from
SPELL_LEARNED_MS = 10 * 60_000     # a still spell, or a sitting on the sofa, this long is worth learning from
KEEP = 30                # samples kept of each kind
PERCENTILE = .9
MARGIN_S = {"sleep": 1800, "still": 600, "sofa": 900}
OK, REMIND, CHECK, ALERT = "ok", "remind", "check", "alert"
RANK = {OK: 0, REMIND: 1, CHECK: 2, ALERT: 3}
TELL = {"sleep": "sleep_tell_s", "still": "still_tell_s", "sudden": "sudden_tell_s", "night": "night_tell_s"}


def percentile(values, share):
    ordered = sorted(values)
    at = (len(ordered) - 1) * share
    low = math.floor(at)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (at - low)


class RestProfile:
    """What is usual for whoever lives here, in seconds. Kept across restarts when given a file; a replay or practice
    learns into one of its own that goes with it."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.samples = {"sleep": [], "still": [], "sofa": []}
        if self.path and self.path.is_file():
            try:
                stored = json.loads(self.path.read_text(encoding="utf-8"))
                for what in self.samples:
                    self.samples[what] = [int(v) for v in stored.get(what, []) if isinstance(v, (int, float)) and v > 0][-KEEP:]
            except Exception:   # a number where a list belongs, or Infinity, stopped the Hub starting (backend review, 11/21)
                self.samples = {"sleep": [], "still": [], "sofa": []}   # a damaged file must not stop the Hub

    def add(self, what, ms):
        """Never raises: a file that cannot be written keeps what was learned in memory, said once, and is written with
        the next sample. Raised, it stopped an acknowledgement half way (review of 11/23, B-113)."""
        self.samples[what] = [*self.samples[what], round(ms / 1000)][-KEEP:]
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_name(self.path.name + ".tmp")   # whole or not at all
            temp.write_text(json.dumps(self.samples), encoding="utf-8")
            os.replace(temp, self.path)
            self.unsaved = False
        except OSError as error:
            if not getattr(self, "unsaved", False):
                print(f"rest: what was learned could not be written: {error!r}", file=sys.stderr, flush=True)
            self.unsaved = True


class Stay:
    def __init__(self, zone, t_ms, night):
        self.zone = zone           # the zone note's detail: zone id, name and kind
        self.tracks = {}           # track id seen in there: where it has stayed, or None until it is seen
        self.since_ms = t_ms
        self.night = night         # there at night
        self.still_ms = t_ms       # when they last moved, or answered
        self.left_ms = None        # the last track seen leaving; the stay ends LEFT_GRACE_MS later unless one comes back
        self.sudden_ms = None      # when the points were seen dropping fast, until they move
        self.drop_used = None      # a drop already taken, which says nothing more
        self.rule = None           # what is being asked or reminded about: sleep, still, sudden or sofa
        self.stage = OK
        self.asked_ms = None
        self.slept_asked = False   # this night's length has been asked about and answered
        self.reminded_ms = None
        self.said_fine = False     # said out loud they were fine after staff were told
        self.empty_ms = None       # since when, with no track of theirs seen, the area has had no radar point in it

    @property
    def track(self):
        return next(iter(self.tracks), None)


class RestWatch:
    def __init__(self, settings, profile=None, shorten=1):
        self.settings = settings
        self.profile = profile or RestProfile()
        self.practice_shorten = shorten
        self.stays = {}            # zone id: Stay
        self.up = None             # up at night: {"since_ms", "stage", "asked_ms"}

    @property
    def shorten(self):
        """Practice is watched by people waiting for it. The demo timer leaves these alone, as it does Care's waits."""
        return self.practice_shorten

    @property
    def on(self):
        return self.settings["rest"]["enabled"] and self.settings["care"]["enabled"]

    def _ms(self, key):
        return self.settings["rest"][key] * 1000 / self.shorten

    def _night(self, minute):
        rest = self.settings["rest"]
        return in_hours(minute, clock_minutes(rest["night_from"]), clock_minutes(rest["night_to"]))

    def _day_began_ms(self, t_ms, minute):
        """When this day began, at night_to, to the minute."""
        since = (minute - clock_minutes(self.settings["rest"]["night_to"])) % 1440
        return t_ms - since * 60_000 - t_ms % 60_000

    def _sleep_agreed(self):
        return self.practice_shorten > 1 or self.settings["routines"]["night_on"]

    def limit_s(self, what):
        """The wait now used for sleep, still or sofa, in seconds, and whether it was learned."""
        rest = self.settings["rest"]
        low, value, high = rest[f"{what}_low_s"], rest[f"{what}_s"], rest[f"{what}_high_s"]
        samples = self.profile.samples[what]
        learned = rest["learn"] and len(samples) >= rest["learn_after"]
        if learned:
            value = round(percentile(samples, PERCENTILE)) + MARGIN_S[what]
        return min(max(value, low), high), learned

    def _wait_ms(self, what):
        return self.limit_s(what)[0] * 1000 / self.shorten

    def _learn(self, what, ms):
        """Practice is nobody's habits."""
        if not self.settings["rest"]["learn"] or self.shorten > 1:
            return []
        was, _ = self.limit_s(what)
        self.profile.add(what, ms)
        now, learned = self.limit_s(what)
        if now == was:
            return []
        return [("rest.learned", {"what": what, "value_s": now, "was_s": was, "samples": len(self.profile.samples[what]), "learned": learned})]

    @staticmethod
    def _detail(stay, t_ms):
        if stay.rule in ("sleep", "sofa"):
            from_ms = stay.since_ms
        elif stay.rule == "sudden" and stay.sudden_ms is not None:
            from_ms = max(stay.sudden_ms, stay.still_ms)
        else:
            from_ms = stay.still_ms
        return {"rule": stay.rule, "place": stay.zone["kind"], "zone": stay.zone["zone"], "name": stay.zone.get("name"),
                "track": stay.track, "still_s": max(0, round((t_ms - from_ms) / 1000))}

    # Frames

    def frame(self, targets, motions, notes, t_ms, minute, dropped_at=lambda track: None, points_in=lambda zone: None):
        """targets are this frame's people, motions the node's summaries by track id, notes this frame's zone notes,
        dropped_at(track id) when that track's points last fell fast, and points_in(zone id) how many of the radar's
        points this frame are in that area, or None when there is no point cloud to tell."""
        if not self.on:
            # Off, nothing follows who comes and goes: a stay kept from before came back, when turned on again an hour
            # later, as someone still there, asked about at once and staff told (fourth review, 11/21)
            self.stays.clear()
            return []
        out = []
        for kind, detail in notes:
            if detail.get("kind") not in PLACES:
                continue
            if kind == "zone.entered":
                if (detail.get("kind") == "bed" and self.up and self.up.get("kept")
                        and Routines.back_from(self.up.get("from"), detail, {target["id"] for target in targets})):
                    # someone up at night, kept through a gap, is in bed again: they, not someone else into another bed
                    # (review P3F: anyone into any bed ended it, and staff were never told)
                    out += self._up_ended("back_in_bed")
                self._entered(detail, t_ms, minute)
            elif kind == "zone.left":
                self._left(detail, t_ms)
        by_id = {target["id"]: target for target in targets}
        night = self._night(minute)
        for stay in list(self.stays.values()):
            if stay.left_ms is not None:
                if t_ms - stay.left_ms >= LEFT_GRACE_MS:
                    out += self._end(stay, minute)
                continue
            stay.night = stay.night or night   # in bed at 20:30 and still there at night is a night, from 20:30
            if any(track in by_id for track in stay.tracks):
                stay.empty_ms = None
            else:
                count = points_in(stay.zone["zone"])
                if count:
                    stay.empty_ms = None
                elif count is not None:
                    stay.empty_ms = stay.empty_ms or t_ms
                    # Asked about or told of, an area that looks empty does not end it: someone still under a duvet gives
                    # no point for minutes, and the alert went by itself (review of 11/23, B-026). Seen leaving, moving
                    # or someone looking ends it.
                    if t_ms - stay.empty_ms >= EMPTY_MS and stay.stage in (OK, REMIND):
                        stay.left_ms = stay.empty_ms   # they went unseen when the points did
                        out += self._end(stay, minute, "left_unseen")
                        continue
            moved = False
            for track in list(stay.tracks):
                target = by_id.get(track)
                if target is None:
                    continue
                drop = dropped_at(track)
                if (not night and drop is not None and drop != stay.drop_used and drop >= stay.since_ms - SUDDEN_WITHIN_MS
                        and (stay.sudden_ms is None or drop > stay.sudden_ms)):
                    stay.sudden_ms = drop
                moved = self._moved(stay, track, target, motions.get(track)) or moved
            if moved:
                out += self._moving(stay, t_ms, minute)
            out += self._escalate(stay, t_ms, minute)
        return out

    def layout(self, zones, t_ms):
        """New areas: a stay in a bed or sofa that is no longer drawn as one ends. Kept, someone who had sat on a sofa
        since redrawn as a chair was asked about "not moving on the sofa" 30 min after they had left (fourth review)."""
        drawn = {zone["id"]: zone["kind"] for zone in zones}
        notes = []
        for zone_id, stay in list(self.stays.items()):
            if drawn.get(zone_id) == stay.zone.get("kind"):
                continue
            del self.stays[zone_id]
            if stay.stage not in (OK, REMIND):
                notes.append(("care.cleared", {**self._detail(stay, t_ms), "reason": "area_gone"}))
        return notes

    def _entered(self, detail, t_ms, minute):
        stay = self.stays.get(detail["zone"])
        if stay is None:
            stay = self.stays[detail["zone"]] = Stay(detail, t_ms, self._night(minute))
        stay.tracks[detail.get("track")] = None
        stay.left_ms = None   # them again, on a new track, or back from the edge

    def _left(self, detail, t_ms):
        """A track lost in there is someone still there, unseen. The last one seen walking out is someone getting up."""
        stay = self.stays.get(detail["zone"])
        if stay is None or detail.get("track") not in stay.tracks:
            return
        del stay.tracks[detail["track"]]
        if not detail.get("lost") and not stay.tracks:
            stay.left_ms = t_ms

    @staticmethod
    def _moved(stay, track, target, motion):
        x, y = target.get("x_mm", 0) / 1000, target.get("y_mm", 0) / 1000
        anchor = stay.tracks[track]
        if anchor is None or math.hypot(x - anchor[0], y - anchor[1]) > STILL_M:
            stay.tracks[track] = (x, y)
            return anchor is not None
        return bool(motion) and motion.get("toward", 0) + motion.get("away", 0) >= MOVE_POINTS

    def _moving(self, stay, t_ms, minute):
        notes = []
        if stay.stage in (OK, CHECK) and not self._night(minute) and t_ms - stay.still_ms >= SPELL_LEARNED_MS:
            notes += self._learn("still", t_ms - stay.still_ms)
        if stay.stage in (CHECK, ALERT) and stay.rule != "sofa":
            notes = self._clear(stay, "moving") + notes
        stay.still_ms = t_ms
        if stay.sudden_ms is not None:
            stay.drop_used, stay.sudden_ms = stay.sudden_ms, None
        return notes

    def _clear(self, stay, reason):
        notes = [("care.cleared", {**self._detail(stay, stay.asked_ms or stay.reminded_ms or stay.since_ms), "reason": reason})] if stay.stage != OK else []
        if stay.rule == "sleep":
            stay.slept_asked = True
        stay.rule, stay.stage, stay.asked_ms, stay.said_fine = None, OK, None, False
        return notes

    def _escalate(self, stay, t_ms, minute):
        notes = []
        if stay.stage in (CHECK, ALERT):
            if stay.stage == CHECK and t_ms - stay.asked_ms >= self._ms(TELL[stay.rule]):
                stay.stage = ALERT
                notes.append(("care.alert", self._detail(stay, t_ms)))
            return notes
        night = self._night(minute)
        place = stay.zone["kind"]
        rule = None
        if stay.sudden_ms is not None and not night and t_ms - max(stay.sudden_ms, stay.still_ms) >= self._ms("sudden_check_s"):
            rule = "sudden"
        elif place == "bed" and stay.night and not stay.slept_asked and self._sleep_agreed() and t_ms - stay.since_ms >= self._wait_ms("sleep"):
            rule = "sleep"
        elif not night and t_ms - max(stay.still_ms, self._day_began_ms(t_ms, minute)) >= self._wait_ms("still"):
            rule = "still"
        if rule:
            stay.rule, stay.stage, stay.asked_ms = rule, CHECK, t_ms
            notes.append(("care.check", self._detail(stay, t_ms)))
            return notes
        if place == "sofa" and t_ms - stay.since_ms >= self._wait_ms("sofa") and (
                stay.reminded_ms is None or t_ms - stay.reminded_ms >= self._ms("sofa_again_s")):
            stay.rule, stay.stage, stay.reminded_ms = "sofa", REMIND, t_ms
            notes.append(("care.remind", self._detail(stay, t_ms)))
        return notes

    def _end(self, stay, minute, reason="got_up"):
        """Seen leaving and not back, or the area empty: they got up. What it was like is worth learning, if it was
        ordinary."""
        del self.stays[stay.zone["zone"]]
        left_ms = stay.left_ms
        notes = []
        if stay.stage in (OK, CHECK) and not self._night(minute) and left_ms - stay.still_ms >= SPELL_LEARNED_MS:
            notes += self._learn("still", left_ms - stay.still_ms)
        if stay.zone["kind"] == "bed" and stay.night and self._sleep_agreed() and left_ms - stay.since_ms >= NIGHT_LEARNED_MS:
            notes += self._learn("sleep", left_ms - stay.since_ms)
        if stay.zone["kind"] == "sofa" and left_ms - stay.since_ms >= SPELL_LEARNED_MS:
            notes += self._learn("sofa", left_ms - stay.since_ms)
        return self._clear(stay, reason) + notes

    # Up at night, from Routines' record of it

    def tick(self, t_ms, minute, up_ms, reporting=True, up_lost=False, up_from=None):
        """up_lost: who was up was forgotten with an area out of sight (Routines.up_lost), not seen back in bed. up_from:
        the bed they got up from and their track (Routines.up_from), which only their own going back to bed ends."""
        return self._tick_stays(t_ms, reporting) + self._tick_up(t_ms, minute, up_ms, reporting, up_lost, up_from)

    def _tick_stays(self, t_ms, reporting):
        """While frames are away, a question kept through the gap (no_data) still comes to its alert on time."""
        notes = []
        if reporting or not self.on:
            return notes
        for stay in self.stays.values():
            if stay.stage == CHECK and t_ms - stay.asked_ms >= self._ms(TELL[stay.rule]):
                stay.stage = ALERT
                notes.append(("care.alert", self._detail(stay, t_ms)))
        return notes

    def _tick_up(self, t_ms, minute, up_ms, reporting=True, up_lost=False, up_from=None):
        """up_ms is when someone settled in bed got up at night, while they are not back, or None. reporting is False
        while frames are missing: Routines then forgets who is up, and staff told of someone up at night were told it
        had ended ("back_in_bed") after 2 s of Wi-Fi trouble (eighth review). Such an alert stays until someone says they
        are OK, morning comes, or someone is seen in bed."""
        # forgotten with an area out of sight, frames or not, is not back in bed either (review P3E: the bed unknown for a
        # minute, frames coming, ended the question as "back_in_bed", and the alert never came)
        if (up_ms is None and self.up and self.up["stage"] in (CHECK, ALERT) and (not reporting or up_lost or self.up.get("kept"))
                and self.on and self._sleep_agreed() and self._night(minute)):
            # The question too: Routines would never raise it again, and staff were never told (ninth review)
            self.up["kept"] = True
            if self.up["stage"] == CHECK and t_ms - self.up["asked_ms"] >= self._ms("night_tell_s"):
                self.up["stage"] = ALERT
                return [("care.alert", self._up_detail(t_ms))]
            return []
        if not self.on or not self._sleep_agreed() or up_ms is None:
            return self._up_ended("back_in_bed" if self._night(minute) else "morning")
        if self.up is None or self.up["since_ms"] != up_ms:
            self.up = {"since_ms": up_ms, "stage": OK, "asked_ms": None, "from": up_from}
        notes = []
        if self.up["stage"] == OK and t_ms - up_ms >= self.settings["routines"]["night_s"] * 1000 / self.shorten:
            self.up.update(stage=CHECK, asked_ms=t_ms)
            notes.append(("care.check", self._up_detail(t_ms)))
        elif self.up["stage"] == CHECK and t_ms - self.up["asked_ms"] >= self._ms("night_tell_s"):
            self.up["stage"] = ALERT
            notes.append(("care.alert", self._up_detail(t_ms)))
        return notes

    def forget_tracks(self):
        """The radar's numbers start again: the one up at night can no longer be told by number (Routines.back_from)."""
        if self.up and self.up.get("from"):
            self.up["from"] = {**self.up["from"], "track": None, "renumbered": True}

    def _up_detail(self, t_ms):
        return {"rule": "night", "place": "bed", "zone": None, "name": None, "track": None, "still_s": round((t_ms - self.up["since_ms"]) / 1000)}

    def _up_ended(self, reason):
        up, self.up = self.up, None
        if up is None or up["stage"] not in (CHECK, ALERT):
            return []
        return [("care.cleared", {"rule": "night", "place": "bed", "zone": None, "name": None, "track": None, "still_s": None, "reason": reason})]

    # Answers

    def waved(self, track, t_ms):
        """A wave from whoever is in the bed or on the sofa answers for them. Once staff have been told, it is passed on
        and the concern stays until someone has looked. A wave from anyone answers the question about being up at night."""
        notes = []
        for stay in self.stays.values():
            if track not in stay.tracks or stay.stage == OK:
                continue
            if stay.stage == ALERT:
                notes.append(("care.waved", self._detail(stay, t_ms)))
                continue
            notes += self._answered(stay, "waved", t_ms)
        if self.up and self.up["stage"] == CHECK:
            notes.append(("care.cleared", {**self._up_detail(t_ms), "reason": "waved"}))
            self.up["stage"] = "answered"
        return notes

    def said_fine(self, t_ms):
        """Someone said out loud they are fine. The speaker node cannot tell who, but nobody here is on the floor, so it
        answers every question being asked, as a wave from each of them would. Once staff have been told it is passed on
        and the concern stays until someone has looked."""
        notes = []
        for stay in self.stays.values():
            if stay.stage == ALERT and not stay.said_fine:
                stay.said_fine = True
                notes.append(("care.said_fine", {**self._detail(stay, t_ms), "stage": ALERT}))
            elif stay.stage == CHECK:
                notes += self._answered(stay, "said_fine", t_ms)
        if self.up and self.up["stage"] == CHECK:
            notes.append(("care.cleared", {**self._up_detail(t_ms), "reason": "said_fine"}))
            self.up["stage"] = "answered"
        return notes

    def acknowledge(self, t_ms, reason="acknowledged"):
        """Someone has looked, or said they are fine. Each wait starts again from now."""
        notes = []
        for stay in self.stays.values():
            if stay.stage != OK:
                notes += self._answered(stay, reason, t_ms)
        if self.up and self.up["stage"] in (CHECK, ALERT):
            notes.append(("care.cleared", {**self._up_detail(t_ms), "reason": reason}))
            self.up["stage"] = "answered"
        return notes

    def _answered(self, stay, reason, t_ms):
        notes = []
        learn = stay.rule == "still" and stay.stage == CHECK and reason in ("acknowledged", "waved", "said_fine")
        notes = self._clear(stay, reason)   # the concern first: learning comes after, and never stops it (B-113)
        if learn:
            notes += self._learn("still", t_ms - stay.still_ms)   # they were fine, so this much stillness is theirs
        stay.still_ms = max(stay.still_ms, t_ms)
        if stay.reminded_ms is not None:
            stay.reminded_ms = t_ms
        if stay.sudden_ms is not None:
            stay.drop_used, stay.sudden_ms = stay.sudden_ms, None
        return notes

    def no_data(self):
        """Frames stopped: who is where is no longer known, so a question ends without a verdict. A stay staff have been
        told of stays, without its tracks (they are new once frames come back), until someone acknowledges it, the
        person moves, or is seen leaving: a Wi-Fi blip ended the siren and the red light with someone still in bed
        (seventh review, as for Care in the sixth)."""
        notes = []
        for zone, stay in list(self.stays.items()):
            if stay.stage == ALERT or (stay.stage == CHECK and stay.rule == "sudden"):
                # A question about someone who went down suddenly in a bed or sofa area is kept too, with its time, and
                # told on time while frames are away (tick): deleted, it came back as a fresh 30 min of stillness, and
                # the 5 min alert became 35 (review of 11/23, B-022)
                stay.tracks.clear()
                stay.left_ms = stay.empty_ms = None
                continue
            if stay.stage != OK:
                notes.append(("care.unknown", self._detail(stay, stay.asked_ms or stay.reminded_ms or stay.since_ms)))
            del self.stays[zone]
        if self.up and self.up["stage"] in (CHECK, ALERT):
            self.up["kept"] = True   # see tick: Routines forgets who is up, and would never ask again (ninth review)
            return notes
        self.up = None
        return notes

    # What the page shows

    def snapshot(self, t_ms):
        """The concern that most needs seeing, or None."""
        worst = None
        for stay in self.stays.values():
            if stay.stage != OK and (worst is None or RANK[stay.stage] > RANK[worst["stage"]]):
                worst = {**self._detail(stay, t_ms), "stage": stay.stage}
        if self.up and self.up["stage"] in (CHECK, ALERT) and (worst is None or RANK[self.up["stage"]] > RANK[worst["stage"]]):
            worst = {**self._up_detail(t_ms), "stage": self.up["stage"]}
        return worst

    def status(self):
        """The waits in use and how many of each have been learned from, for Settings."""
        rest = self.settings["rest"]
        waits = {}
        for what in ("sleep", "still", "sofa"):
            value, learned = self.limit_s(what)
            waits[what] = {"value_s": value, "learned": learned, "samples": len(self.profile.samples[what]), "needed": rest["learn_after"]}
        return {"waits": waits, "in": [{"place": stay.zone["kind"], "name": stay.zone.get("name"), "since_ms": stay.since_ms,
                                        "seen": stay.track is not None} for stay in self.stays.values() if stay.left_ms is None]}
