"""Timeline (SQLite for real gateways, memory for replay and simulation) and raw JSONL records."""
from collections import deque
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

KEEP = 500
# What History's Show list means, by the start of each kind; everything else is devices and software
GROUPS = {"alert": ("alert.", "care."), "zone": ("zone.", "room.", "gesture.", "service.", "posture.")}


def group_of(kind):
    return next((name for name, starts in GROUPS.items() if kind.startswith(starts)), "device")


def _group_sql(group):
    """A WHERE clause for one of GROUPS' names, or for "device"."""
    every = [f"kind LIKE '{start}%'" for starts in GROUPS.values() for start in starts]
    if group == "device":
        return f"NOT ({' OR '.join(every)})"
    return "(" + " OR ".join(f"kind LIKE '{start}%'" for start in GROUPS[group]) + ")"


class Timeline:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS timeline (id INTEGER PRIMARY KEY, t_ms INTEGER, "
                        "gateway TEXT, kind TEXT, detail TEXT)")
        self.entries = deque(maxlen=KEEP)
        rows = self.db.execute("SELECT id, t_ms, gateway, kind, detail FROM timeline ORDER BY id DESC LIMIT ?",
                               (KEEP,)).fetchall()
        for row in reversed(rows):
            self.entries.append({"id": row[0], "t_ms": row[1], "gateway": row[2], "kind": row[3],
                                 "detail": json.loads(row[4])})
        self.next_id = rows[0][0] + 1 if rows else 1
        # the gateways whose events SQLite keeps: History reads theirs there, everyone else's from memory
        self.stored = {row[0] for row in self.db.execute("SELECT DISTINCT gateway FROM timeline")}

    def add(self, gateway, kind, detail, t_ms, persist):
        entry = {"id": self.next_id, "t_ms": t_ms, "gateway": gateway, "kind": kind, "detail": detail}
        self.next_id += 1
        self.entries.append(entry)
        if persist:
            self.stored.add(gateway)
            self.db.execute("INSERT INTO timeline VALUES (?, ?, ?, ?, ?)",
                            (entry["id"], t_ms, gateway, kind, json.dumps(detail)))
            self.db.commit()
        return entry

    def history(self, gateway, kinds, limit=100):
        """Newest first. Real gateways read SQLite, so this reaches past the entries kept in memory."""
        marks = ",".join("?" * len(kinds))
        rows = self.db.execute(f"SELECT id, t_ms, gateway, kind, detail FROM timeline WHERE gateway = ? "
                               f"AND kind IN ({marks}) ORDER BY id DESC LIMIT ?",
                               (gateway, *kinds, limit)).fetchall()
        stored = [{"id": r[0], "t_ms": r[1], "gateway": r[2], "kind": r[3], "detail": json.loads(r[4])} for r in rows]
        return stored or [e for e in reversed(self.entries) if e["gateway"] == gateway and e["kind"] in kinds][:limit]

    def clear(self, gateway):
        self.entries = deque((e for e in self.entries if e["gateway"] != gateway), maxlen=KEEP)

    def list(self, gateway=None, after_id=0, limit=200, before_id=None, group=None, skip=(), only=()):
        """Oldest first, the newest limit of them. A real gateway's come from SQLite: in memory, practice's reminders and
        area changes every minute pushed a real room's alerts out within hours (UI review, 11/21). before_id pages back;
        group is one of GROUPS' names or "device"; skip leaves kinds out."""
        if gateway in self.stored:
            where, values = ["gateway = ?", "id > ?"], [gateway, after_id]
            if before_id is not None:
                where.append("id < ?")
                values.append(before_id)
            if group in (*GROUPS, "device"):
                where.append(_group_sql(group))
            if skip:
                where.append(f"kind NOT IN ({','.join('?' * len(skip))})")
                values += list(skip)
            if only:
                where.append(f"kind IN ({','.join('?' * len(only))})")
                values += list(only)
            rows = self.db.execute(f"SELECT id, t_ms, gateway, kind, detail FROM timeline WHERE {' AND '.join(where)} "
                                   f"ORDER BY id DESC LIMIT ?", (*values, limit)).fetchall()
            return [{"id": r[0], "t_ms": r[1], "gateway": r[2], "kind": r[3], "detail": json.loads(r[4])} for r in reversed(rows)]
        rows = [e for e in self.entries if e["id"] > after_id and gateway in (None, e["gateway"])
                and (before_id is None or e["id"] < before_id) and (group is None or group_of(e["kind"]) == group)
                and e["kind"] not in skip and (not only or e["kind"] in only)]
        return rows[-limit:]

    def close(self):
        self.db.close()


class Recorder:
    """One raw JSONL file per Hub run and gateway, in the format replay reads back."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.files = {}

    def write(self, gateway, packet):
        stream = self.files.get(gateway)
        if stream is None:
            self.directory.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            stream = self.files[gateway] = (self.directory / f"{gateway}-{stamp}.jsonl").open("a", encoding="utf-8")
        stream.write(json.dumps(packet, separators=(",", ":")) + "\n")
        stream.flush()

    def close(self):
        for stream in self.files.values():
            stream.close()
        self.files.clear()
