"""Whether the Hub stopped cleanly last time. A Hub that is running keeps a small file in its data folder, written again
every 30 s, and takes it away when it closes properly. Found at the next start, it says the Hub was ended some other
way, and about when: on 11/23 at 02:05 the Hub was ended from outside, left nothing in its logs, and nobody knew the
room had not been watched since (review of 11/23, B-010, B-018)."""
import json
import os
from pathlib import Path

from .files import write_whole

NAME = "running.json"
BEAT_S = 30


class Running:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.path = self.folder / NAME
        self.port = None
        self.started_ms = None
        self.beat_ms = 0
        self.before = self._read()   # what the last Hub left if it did not stop cleanly, or None

    def _read(self):
        try:
            found = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return found if isinstance(found, dict) else None

    def start(self, now_ms, port=None):
        """port: the one this Hub holds, so stop.ps1 closes a Hub by its port's marker only: one data folder can serve
        a Hub on another port, and that one was stopped (Codex's review 15, B-104)."""
        self.started_ms, self.port = now_ms, port
        self.beat(now_ms, force=True)

    def beat(self, now_ms, force=False):
        if self.started_ms is None or (not force and now_ms - self.beat_ms < BEAT_S * 1000):
            return   # not before start(): the last Hub's marker is kept until this one is the one running
        self.beat_ms = now_ms
        try:
            write_whole(self.path, json.dumps({"pid": os.getpid(), "started_ms": self.started_ms, "beat_ms": now_ms,
                                               "port": self.port, "data_dir": str(self.folder.resolve())}))
        except OSError:
            pass   # a full disk says so elsewhere; this only helps the next start explain itself

    def stopped(self):
        try:
            self.path.unlink()
        except OSError:
            pass
