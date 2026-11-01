"""What the guest or the installer has chosen, kept in one JSON file. A missing or older file gets the defaults."""
import copy
import json
from pathlib import Path

DEFAULTS = {
    "room_name": "Demo room",
    "night_path": {"enabled": True, "from": "22:00", "to": "07:00", "brightness": 20, "hold_s": 60},
    "curtain_wave": {"enabled": True, "anywhere": False},
    "care": {"enabled": True, "check_s": 900, "alert_s": 1800, "abrupt_check_s": 20, "abrupt_alert_s": 60},
    "routines": {"bathroom_on": False, "bathroom_s": 1800, "night_on": False, "night_s": 1800, "morning_on": False, "morning_by": "10:00",
                 "away_on": True, "away_s": 1800, "housekeeping_on": True, "housekeeping_s": 300, "dnd_on": False, "dnd_s": 86400,
                 "silent_on": True, "silent_s": 300, "mismatch_on": True, "left_on": False, "left_s": 180},
    "notify": {"ntfy_url": "", "webhook_url": "", "practice": True},
    "privacy": {"paused": False, "record": True, "keep_days": 0},
    "demo_timer": False,
    "guest": {"do_not_disturb": False, "make_up_room": False, "in_service": False, "rented": True},
}


def merged(base, change):
    result = copy.deepcopy(base)
    for key, value in change.items():
        if key not in base:
            continue
        result[key] = merged(base[key], value) if isinstance(base[key], dict) and isinstance(value, dict) else value
    return result


class Settings:
    def __init__(self, path: Path):
        self.path = path
        self.values = copy.deepcopy(DEFAULTS)
        if path.is_file():
            try:
                self.values = merged(DEFAULTS, json.loads(path.read_text(encoding="utf-8")))
            except ValueError:
                pass  # A damaged file must not stop the Hub; the next save replaces it.

    def __getitem__(self, key):
        return self.values[key]

    def update(self, change):
        self.values = merged(self.values, change)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.values, indent=1), encoding="utf-8")
        return self.values
