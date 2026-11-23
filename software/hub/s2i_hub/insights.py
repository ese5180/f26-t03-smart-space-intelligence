"""How the room was used, kept per day as totals only: seconds in each floor cell, each hour and each area, and how well
the link held. No track or moment can be read back from these, but a day's bathroom visits and nights up can: they go
with the guest's limit (keep_days) like History and the recordings, and were kept for good (review of 11/23, B-145)."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys

from .files import write_whole

CELL_M = .25
FRAME_S = .1
EXPECTED_FPS = 10
SAVE_EVERY_S = 60
EMPTY_LONG_MS = 30 * 60_000   # the wait Lutron and Title 24 use, against our 10 minutes
LINK_GAP_S = 5           # a longer silence is the link being down, not a slow radar
STEP_MAX_S = .5          # a frame counts for the time since the one before, up to this; FRAME_S when there is none


def blank_day(day):
    return {"day": day, "cells": {}, "hours": [0.0] * 24, "areas": {}, "watched_s": 0.0, "frames": 0, "due_frames": 0.0, "restarts": 0, "reconnects": 0,
            "night_trips": 0, "bathroom_visits": 0, "floor": 0, "concerns": 0, "waves": 0, "away_s": 0,
            "empty_s": 0, "empty_long_s": 0, "still_s": 0, "expected_fps": float(EXPECTED_FPS)}


def _count(value):
    return type(value) in (int, float) and 0 <= value < 2 ** 53


def _fits(value, blank):
    if isinstance(blank, list):
        return isinstance(value, list) and len(value) == len(blank) and all(map(_count, value))
    if isinstance(blank, dict):
        return isinstance(value, dict) and all(map(_count, value.values()))
    return _count(value)


class Insights:
    def __init__(self, folder: Path):
        self.folder = folder
        self.today = None
        self.dirty_s = 0
        self.problem = None   # why the day could not be written last time
        self.waiting = {}     # earlier days that could not be written when the day changed
        self.last_ms = {}       # each gateway's last frame: one for all, two gateways' frames came between each other's
        self.last_any_ms = None  # and the last of any, for the time something was watched (B-109)

    def _path(self, day):
        return self.folder / f"{day}.json"

    def _load(self, day):
        path = self._path(day)
        blank = blank_day(day)
        if path.is_file():
            try:
                stored = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                return blank  # A file cut short by a power loss costs that day's totals, not the Hub.
            if isinstance(stored, dict):
                day_kept = {**blank, **{key: value for key, value in stored.items() if key in blank and key != "day" and _fits(value, blank[key])}}
                if "due_frames" not in stored:
                    # written before due_frames was: what was due then by the old reckoning, so the frames counted
                    # then are not set against what comes due from now only (Codex's review 19B, B-109)
                    day_kept["due_frames"] = day_kept["watched_s"] * day_kept["expected_fps"]
                return day_kept
        return blank

    def _day(self, t_ms):
        day = datetime.fromtimestamp(t_ms / 1000).strftime("%Y-%m-%d")
        if self.today is None or self.today["day"] != day:
            self.flush()
            if self.problem is not None and self.today is not None:
                # the day before could not be written: it waits to be, rather than being dropped for the new one
                # (Codex's review of aea101d)
                self.waiting[self.today["day"]] = self.today
            # a day still waiting to be written is the one taken up again: loaded from the disk, it was older, and its
            # flush wrote over what waited (Codex's review of 3db1049)
            self.today = self.waiting.pop(day, None) or self._load(day)
        return self.today

    def frame(self, targets, t_ms, expected_fps=None, gateway=None):
        """Each frame counts for the time since the one before from the same gateway: a fixed 0.1 s made a radar
        sending 12.5 a second count 125% of every hour (fourth review, 11/21), and one time for all gateways counted two
        gateways' frames as coming twice as often, and their link as 200% (review of 11/23, B-109). expected_fps: what
        this gateway's radar should send: what was due is summed for each gateway."""
        today = self._day(t_ms)
        today["frames"] += 1
        if expected_fps:
            today["expected_fps"] = float(expected_fps)
        step = FRAME_S
        last = self.last_ms.get(gateway)
        if last is not None:
            elapsed_s = (t_ms - last) / 1000
            if 0 < elapsed_s <= LINK_GAP_S:   # by the clock, or frames that never came could not show
                today["due_frames"] += elapsed_s * float(expected_fps or today["expected_fps"])
            if 0 < elapsed_s <= STEP_MAX_S:
                step = elapsed_s
        if self.last_any_ms is not None and 0 < (t_ms - self.last_any_ms) / 1000 <= LINK_GAP_S:
            today["watched_s"] += (t_ms - self.last_any_ms) / 1000   # watched by any of them, once
        self.last_ms[gateway] = self.last_any_ms = t_ms
        if targets:
            today["hours"][datetime.fromtimestamp(t_ms / 1000).hour] += step
        for target in targets:
            cell = f"{int(target.get('x_mm', 0) // (CELL_M * 1000))},{int(target.get('y_mm', 0) // (CELL_M * 1000))}"
            # summed as they come, rounded only in the report: rounded each frame, 0.08 s a frame counted 0.1 at
            # 12.5 a second and nothing at 20 (review of 11/23, B-093)
            today["cells"][cell] = today["cells"].get(cell, 0) + step
        self.dirty_s += step
        if self.dirty_s >= SAVE_EVERY_S:
            self.flush()

    def area(self, name, seconds, t_ms):
        areas = self._day(t_ms)["areas"]
        areas[name] = round(areas.get(name, 0) + seconds, 1)

    def empty(self, seconds, quiet_ms, t_ms):
        """A rented room looking empty. The shorter and longer waits are both kept, since either could run the heating."""
        today = self._day(t_ms)
        today["empty_s"] += seconds
        today["empty_long_s"] += seconds if quiet_ms >= EMPTY_LONG_MS else 0

    def barely_moving(self, seconds, t_ms):
        self._day(t_ms)["still_s"] += seconds

    def event(self, kind, t_ms, detail=None):
        today = self._day(t_ms)
        detail = detail or {}
        if kind == "gateway.rebooted":
            today["restarts"] += 1
        elif kind == "link.lost":
            today["reconnects"] += 1
        elif kind == "routine.night_trip":
            today["night_trips"] += 1
        elif kind == "routine.bathroom_visit":
            today["bathroom_visits"] += 1
        elif kind == "posture.changed" and detail.get("posture") == "floor":
            today["floor"] += 1
        elif kind in ("care.check", "routine.raised"):
            today["concerns"] += 1
        elif kind == "gesture.wave":
            today["waves"] += 1

    def flush(self):
        """A file that cannot be written (a full disk, or another program holding it as it is replaced) is said once and
        tried again at the next flush, never raised: at midnight that kept the Hub from telling staff of an alert
        (review of 11/23, B-009)."""
        if self.today is None:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            for day, data in list(self.waiting.items()):
                write_whole(self._path(day), json.dumps(data))
                del self.waiting[day]
            write_whole(self._path(self.today["day"]), json.dumps(self.today))
        except OSError as exc:
            if self.problem is None:
                print(f"insights: the day could not be written: {exc!r}", file=sys.stderr, flush=True)
            self.problem = str(exc)
            return
        self.problem = None
        self.dirty_s = 0

    def days(self):
        return sorted(path.stem for path in self.folder.glob("*.json"))

    def prune(self, before_day):
        """Deletes the days before before_day (YYYY-MM-DD), and returns them. A day held in memory (the last one written
        to, or one waiting to be written) that is past the limit goes too, so it is not written back: the last day with
        anything in it was kept for good by a Hub that saw nothing since (Codex's review 11, B-145). Never raises."""
        if self.today is not None and self.today["day"] < before_day:
            self.today = None
        for day in [day for day in self.waiting if day < before_day]:
            del self.waiting[day]
        gone = []
        for day in self.days():
            if day >= before_day:
                continue
            try:
                self._path(day).unlink()
                gone.append(day)
            except OSError:
                pass   # another program holding it: next time
        return gone

    def week(self, day=None):
        """The seven days up to this one, hour by hour, to see a person's own pattern. Nothing is compared or alerted on:
        routine monitoring is not shown to help anyone, and a week is too little to say what is usual."""
        try:
            end = datetime.strptime(day, "%Y-%m-%d") if day else datetime.now()
            days = [(end - timedelta(days=back)).strftime("%Y-%m-%d") for back in range(6, -1, -1)]
        except (ValueError, OverflowError):  # the shape of a date, like 02-31 or the year 1, but no use as one
            return []
        loaded = [self.today if self.today and self.today["day"] == d else self._load(d) for d in days]
        return [{"day": data["day"], "hours": [round(h) for h in data["hours"]], "watched": data["frames"] > 0} for data in loaded]

    def report(self, day=None):
        """One day's totals, with how much of what the radar should have sent arrived."""
        if day is None:
            day = datetime.now().strftime("%Y-%m-%d")
        data = self.today if self.today and self.today["day"] == day else self._load(day)
        rounded = {**data, "hours": [round(h) for h in data["hours"]], "areas": {k: round(v) for k, v in data["areas"].items()},
                   "cells": {k: round(v, 1) for k, v in data["cells"].items()}, "due_frames": round(data["due_frames"])}
        return {**rounded, "occupied_s": round(sum(data["hours"])), "cell_m": CELL_M,
                "expected_fps": data["expected_fps"]}
