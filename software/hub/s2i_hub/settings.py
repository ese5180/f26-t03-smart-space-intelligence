"""What the guest or the installer has chosen, kept in one JSON file. A missing or older file gets the defaults."""
import copy
import json
import os
from pathlib import Path
import re
import shutil
import sys

CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
DEFAULTS = {
    # The Hub's own on/off switch (the user, 11/21: "在hub里加一个开关，启动雷达灯带和语音助手的"). Off, the radar is
    # not read, the light strip goes dark and the voice assistant stops, each keeping its own setting for when S²I is
    # turned on again. The Hub itself keeps running, so the switch can always turn it back on.
    "system": {"on": True},
    "room_name": "Demo room",
    "night_path": {"enabled": True, "from": "22:00", "to": "07:00", "brightness": 20, "hold_s": 60},
    "curtain_wave": {"enabled": True, "anywhere": False},
    # the light strip (lights.py): the scene chosen on the Lights page, and what the room may do with the strip
    # dim: the scene no brighter than dim_brightness from dim_from to dim_to (SRS-06, a brightness schedule by time of day)
    "lights": {"alarm": True, "follow_path": True, "din_at_start": True,
               "dim": False, "dim_from": "22:00", "dim_to": "07:00", "dim_brightness": 15,
               "scene": {"on": False, "effect": "static", "color": [255, 170, 90], "color2": [0, 0, 0], "brightness": 60,
                         "speed": 128, "segments": [1, 2, 3, 4], "reverse": False}},
    # fall_within_s: read standing, then on the floor within this, is a fall, asked and told about at abrupt_*; 0 is off
    "care": {"enabled": True, "check_s": 900, "alert_s": 1800, "abrupt_check_s": 20, "abrupt_alert_s": 60, "fall_within_s": 0},
    # beds and sofas (rest.py): asked about after too long or too still there. The user's rules of 11/10. Each wait that is
    # learned stays between its _low_s and _high_s
    "rest": {"enabled": True, "night_from": "21:00", "night_to": "09:00",
             "sleep_s": 30_600, "sleep_low_s": 28_800, "sleep_high_s": 32_400, "sleep_tell_s": 600,
             "night_tell_s": 600,
             "sofa_s": 5400, "sofa_low_s": 5400, "sofa_high_s": 7200, "sofa_again_s": 1800,
             "still_s": 1800, "still_low_s": 1800, "still_high_s": 3600, "still_tell_s": 300,
             "sudden_check_s": 20, "sudden_tell_s": 300,
             "learn": True, "learn_after": 7},
    # wake_at: getting up from then on is the morning, not up at night (the user, 11/24, B-039: 07:30 was taken for a night
    # trip with the night till 09:00)
    "routines": {"bathroom_on": False, "bathroom_s": 1800, "night_on": False, "night_s": 1800, "wake_at": "07:00",
                 "morning_on": False, "morning_by": "10:00",
                 "away_on": True, "away_s": 1800, "housekeeping_on": True, "housekeeping_s": 300, "dnd_on": False, "dnd_s": 86400,
                 "silent_on": True, "silent_s": 300, "mismatch_on": True, "left_on": False, "left_s": 180},
    "notify": {"ntfy_url": "", "webhook_url": "", "practice": True},
    "homeassistant": {"enabled": False, "host": "", "port": 1883, "username": "", "posture": False, "device": ""},
    # keep_days: History and the recordings are deleted after this many days, 0 sets no limit by days (the user, 11/21:
    # 90 days).
    # max_gb: the recordings take at most this much, the oldest going first; 0 is a share of the disk (hub.py), with
    # keep_days 0 up to 90% of it (the user, 11/25). ask_before_delete: recordings past the days go only once the user
    # agrees on the page (the user, 11/25: "删除前询问hub是否要删除")
    "privacy": {"paused": False, "record": True, "keep_days": 90, "max_gb": 0, "ask_before_delete": True},
    "demo_timer": False,
    # cloud_updates: the gateways' Memfault may install a newer release by itself (gateway 0.3.22 on). Off: releases go
    # in through the Hub, which checks them first (B-058; the user, 11/25)
    "cloud_updates": False,
    "guest": {"do_not_disturb": False, "make_up_room": False, "in_service": False, "rented": True},
    "person": {"height_m": 1.7},   # how tall whoever lives here is, for drawing them at their height
    # learned: s2i_hub/presence.py, the trained check on which tracks are people. heard_down: someone heard going down to
    # the floor is kept shown and may read on the floor with no points on them (people.py, postures.py); off until the
    # user says. own_tracker: the tracks made on the Hub from the point cloud (tracker.py) instead of the chip's; off
    # until the evidence says and the user agrees. own_summaries: each chip track's summary made on the Hub from the points
    # nearest it, for the wave detector (state.py); off until the evidence says. own_fill: when the chip has had no track
    # for a second, our own tracker's confirmed one is shown (state.py); off until the evidence says. found_down: someone
    # down on the floor whose track went off with another person's body is found again in a new track there (people.py);
    # off until the evidence says
    # heard_down and found_down on from the start (review of 11/23, B-008): off, a new install missed the two kinds of
    # someone on the floor they were made for (11/11 beside someone, 11/21 their track taken by someone walking past);
    # replayed, heard_down read 11/11 on the floor 80% and 84% of the time instead of 0% and 40%, showing one more
    # person for about 30 s twice, and found_down changed no check, alert or floor reading in 69 other recordings
    # (11-模型与跟踪, 汇报/总结_2026-11-19.md and 工作日志 11/21)
    "tracking": {"learned": False, "heard_down": True, "own_tracker": False, "own_summaries": False,
                 "own_fill": False, "found_down": True},
    # the voice assistant on the speaker node (s2i_hub/voice): woken by name or the page; answers when the Hub asks after
    # someone; turns the light strip; tells staff when asked for help. keep_text: write what was said into the timeline,
    # not only what it meant. language "auto" answers in the language heard. gpu off is Save graphics memory: recognition
    # on the CPU, no language model, only speech already made. tts: the voice, "0.6B" (2.4 GB while speaking) or "1.7B"
    # (4.4 GB, more natural, and follows style, a way of speaking in words). keep_loaded: performance, the language
    # model and the voice stay on the graphics card; off, energy saving, they are put there when it is woken and leave
    # a minute after (the user, 11/25)
    "voice": {"enabled": True, "gpu": True, "keep_loaded": False, "tts": "0.6B", "style": "", "speaker": "serena", "port": "auto", "gateway": "auto", "wake_words": ["hi S2I", "hi S square I", "你好小i"],
              "awake_s": 12, "language": "auto", "volume": 70, "speed": 1.0, "ask_on_check": True, "max_asks": 2,
              "alarm_sound": True, "help_anytime": True, "light_control": True, "understand_with_llm": True,
              "only_waker": True, "same_voice_min": .12, "listen_after": "always", "stay_s": 120, "near_db": -100.0,
              "llm_url": "http://127.0.0.1:1234/v1", "llm_model": "qwen3.5-4b", "keep_text": False},
}


def system_on(settings):
    """Whether S²I is switched on. Settings from before the switch are on."""
    try:
        return bool(settings["system"]["on"])
    except (KeyError, TypeError):
        return True


def sensing_off(settings):
    """The radar is not read: sensing is paused in Settings, or S²I is switched off."""
    return bool(settings["privacy"]["paused"]) or not system_on(settings)


def merged(base, change):
    result = copy.deepcopy(base)
    for key, value in change.items():
        if key not in base:
            continue
        result[key] = merged(base[key], value) if isinstance(base[key], dict) and isinstance(value, dict) else value
    return result


def fitted(base, stored):
    """Like merged, for a file, which can hold anything: a value of the wrong kind leaves the default."""
    result = copy.deepcopy(base)
    for key, value in stored.items() if isinstance(stored, dict) else ():
        if key not in base:
            continue
        if isinstance(base[key], dict):
            result[key] = fitted(base[key], value)
        elif type(value) is type(base[key]) and (not CLOCK.fullmatch(str(base[key])) or CLOCK.fullmatch(value)):
            result[key] = value
    return result


def within(change, full):
    """The change, each value as full has it: what the page sent, as the settings models read it ("900" kept as 900,
    "false" as False). A value of the right kind but the wrong type stopped every timed check (backend review, 11/21)."""
    return {key: within(value, full[key]) if isinstance(value, dict) and isinstance(full[key], dict) else full[key]
            for key, value in change.items() if key in full}


# After a sudden drop or stop (and twice these on the floor with none seen): the floor rules are never to be eased far.
# Settable to 24 h, a slip of the keyboard left someone on the floor unreported for a day (review of 11/23, B-053)
MAX_FAST_CHECK_S = 120
MAX_FAST_ALERT_S = 300


def care_fitted(care):
    """A care section an earlier Hub let be, fitted to this one's limits on its own: each wait after a sudden stop
    brought within its limit, and a pair whose question came no earlier than its alert put back to the defaults as a
    pair. Nothing else is touched: left to the general repair, the whole section went back to its defaults, and care a
    user had switched off came back on (review 18A, B-053)."""
    if not isinstance(care, dict):
        return care
    care = dict(care)
    for key, low, high in (("abrupt_check_s", 5, MAX_FAST_CHECK_S), ("abrupt_alert_s", 5, MAX_FAST_ALERT_S)):
        value = care.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            care[key] = int(min(max(value, low), high))
    for check, alert in (("check_s", "alert_s"), ("abrupt_check_s", "abrupt_alert_s")):
        first, then = care.get(check), care.get(alert)
        if (isinstance(first, (int, float)) and isinstance(then, (int, float)) and not isinstance(first, bool)
                and not isinstance(then, bool) and first >= then):
            care[check], care[alert] = DEFAULTS["care"][check], DEFAULTS["care"][alert]
    return care


def repaired(values, check, defaults=DEFAULTS):
    """values as check reads them, with each value it refuses put back to its default: a file of the right kinds can
    still hold a colour of fractions, a brightness of 500 or no wake words, which broke the light strip and the care
    checks at every start (backend review, 11/21). check(values) returns them read, or raises ValueError (pydantic's
    ValidationError is one) with errors() saying where."""
    values = copy.deepcopy(values)
    for _ in range(100):
        try:
            return check(values)
        except ValueError as error:
            places = [item["loc"] for item in error.errors()] if hasattr(error, "errors") else []
            if not places:
                break
            for place in places:
                node, path = defaults, []
                for part in place:
                    if not (isinstance(node, dict) and part in node):
                        break
                    path.append(part)
                    node = node[part]
                if not path:
                    return check(copy.deepcopy(defaults))
                target = values
                for part in path[:-1]:
                    target = target[part]
                target[path[-1]] = copy.deepcopy(node)
    return check(copy.deepcopy(defaults))


class Settings:
    """check: reads a whole set of settings as the page's models do (api.checked_settings); the file is read through it."""

    def __init__(self, path: Path, check=None):
        self.path = path
        self.backup = path.with_name(path.name + ".bak")
        self.values = copy.deepcopy(DEFAULTS)
        for source in (path, self.backup):   # a file cut short by a power cut: the copy kept before the last save
            if not source.is_file():
                continue
            try:
                self.values = fitted(DEFAULTS, json.loads(source.read_text(encoding="utf-8")))
            except (ValueError, OSError) as error:
                # a file that cannot be opened (another program holding it, no right to it) is as one cut short: the
                # copy, or the defaults, rather than no Hub at all (review of 11/23, B-042)
                print(f"settings: {source.name} could not be read: {error!r}", file=sys.stderr, flush=True)
                continue
            break
        if check is not None:
            self.values["care"] = care_fitted(self.values.get("care"))
            read = repaired(self.values, check)
            if read != self.values:
                print("settings: values the Hub could not use went back to their defaults", file=sys.stderr, flush=True)
            self.values = fitted(DEFAULTS, read)

    def __getitem__(self, key):
        return self.values[key]

    def update(self, change):
        """The new values are written first and only then used: used first, a write that failed left S²I switched off
        in memory but not on disk, with nothing told and the old values back after a restart (review of 11/23, B-042).
        Raises OSError with nothing changed."""
        values = merged(self.values, change)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Whole or not at all, with the last good settings kept: a cut-short file read as all defaults and lost the
        # staff message address (backend review, 11/21). The copy is of the values in use, which were read and checked,
        # never of the file: a damaged file copied over a good copy, and a failed save, lost both (review 9).
        self._write(self.backup, self.values)
        self._write(self.path, values)
        self.values = values
        return self.values

    @staticmethod
    def _write(path, values):
        """All of it or none: the old file stays until the new one is whole on disk."""
        temp = path.with_name(path.name + ".tmp")
        with temp.open("w", encoding="utf-8") as stream:
            stream.write(json.dumps(values, indent=1))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
