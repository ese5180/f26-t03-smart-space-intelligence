"""Timeline (SQLite for real gateways, memory for replay and simulation) and raw JSONL records."""
from collections import deque
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

KEEP = 500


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

    def add(self, gateway, kind, detail, t_ms, persist):
        entry = {"id": self.next_id, "t_ms": t_ms, "gateway": gateway, "kind": kind, "detail": detail}
        self.next_id += 1
        self.entries.append(entry)
        if persist:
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

    def list(self, gateway=None, after_id=0, limit=200):
        rows = [e for e in self.entries if e["id"] > after_id and gateway in (None, e["gateway"])]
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
