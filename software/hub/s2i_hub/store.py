"""Timeline (SQLite for real gateways, memory for replay and simulation) and raw JSONL records."""
from collections import deque
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time

log = logging.getLogger(__name__)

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


def stored_detail(text):
    """A row's detail as written, or {"unreadable": True} for one that is not JSON: one row cut short kept the
    Hub from starting, and then History and the incident list from opening (review 9, B-044)."""
    try:
        detail = json.loads(text)
    except (TypeError, ValueError):
        return {"unreadable": True}
    return detail if isinstance(detail, dict) else {"unreadable": True}


class Timeline:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        # A second at most for a lock held by anything else, not the 5 s default on the Hub's only thread; WAL lets a
        # reader (a database viewer, a backup) not hold writes up at all (fifth review, 11/21)
        self.db = sqlite3.connect(path, timeout=1)
        try:
            rows = self._open()
        except BaseException:
            self.db.close()   # left open, Windows would not let the damaged file be moved aside (B-044)
            raise
        for row in reversed(rows):
            self.entries.append({"id": row[0], "t_ms": row[1], "gateway": row[2], "kind": row[3], "detail": stored_detail(row[4])})
        self.next_id = rows[0][0] + 1 if rows else 1

    def _open(self):
        """The table, its indexes, the gateways it keeps events of, and its last KEEP rows. Raises sqlite3.DatabaseError
        for a file that is not a database or is damaged."""
        try:
            self.db.execute("PRAGMA journal_mode=WAL")
            # written through to the disk at each checkpoint, not at each note: an fsync for every note, on the Hub's own
            # loop, held everything up for seconds while the disk was busy (review of 11/23, B-107). In WAL this keeps
            # the file whole; a power cut can lose the last notes before a checkpoint
            self.db.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:
            pass
        self.db.execute("CREATE TABLE IF NOT EXISTS timeline (id INTEGER PRIMARY KEY, t_ms INTEGER, "
                        "gateway TEXT, kind TEXT, detail TEXT)")
        self.db.execute("CREATE INDEX IF NOT EXISTS timeline_gateway_kind ON timeline (gateway, kind, id)")
        self.db.execute("CREATE INDEX IF NOT EXISTS timeline_time ON timeline (t_ms)")
        self.unsaved = deque(maxlen=KEEP)   # entries a write failed for, tried again with the next one
        self.prune_waiting = None           # a delete of old History the database refused, tried again after a write
        self.entries = deque(maxlen=KEEP)
        # the gateways whose events SQLite keeps: History reads theirs there, everyone else's from memory
        self.stored = {row[0] for row in self.db.execute("SELECT DISTINCT gateway FROM timeline")}
        return self.db.execute("SELECT id, t_ms, gateway, kind, detail FROM timeline ORDER BY id DESC LIMIT ?",
                               (KEEP,)).fetchall()

    def add(self, gateway, kind, detail, t_ms, persist):
        """The detail is made JSON here, anything JSON has no form for as text: one that could not be (a set) waited in
        the unsaved entries and made every later write fail, so the alerts after it never reached staff (review of
        11/23, B-019)."""
        try:
            text = json.dumps(detail)
        except (TypeError, ValueError):
            text = json.dumps(detail, default=str)
            detail = json.loads(text)
        entry = {"id": self.next_id, "t_ms": t_ms, "gateway": gateway, "kind": kind, "detail": detail}
        self.next_id += 1
        self.entries.append(entry)
        if persist:
            self.stored.add(gateway)
            self.unsaved.append((entry, text))
            self._write()
        return entry

    def _write(self):
        """Never raises: a write that failed (the database locked, the disk full) took the care alert it was writing
        down with it, and the message to staff with it (fifth review, 11/21). What did not go in waits for the next."""
        try:
            self.db.executemany("INSERT OR IGNORE INTO timeline VALUES (?, ?, ?, ?, ?)",
                                [(e["id"], e["t_ms"], e["gateway"], e["kind"], text) for e, text in self.unsaved])
            self.db.commit()
            self.unsaved.clear()
            if self.prune_waiting is not None:
                self.prune(self.prune_waiting)
        except Exception as exc:
            try:
                self.db.rollback()
            except sqlite3.Error:
                pass
            if len(self.unsaved) == 1 or len(self.unsaved) % 100 == 0:
                log.warning("The timeline could not be written (%s); %d entries wait", exc, len(self.unsaved))

    def history(self, gateway, kinds, limit=100):
        """Newest first. Real gateways read SQLite, so this reaches past the entries kept in memory."""
        marks = ",".join("?" * len(kinds))
        rows = self.db.execute(f"SELECT id, t_ms, gateway, kind, detail FROM timeline WHERE gateway = ? "
                               f"AND kind IN ({marks}) ORDER BY id DESC LIMIT ?",
                               (gateway, *kinds, limit)).fetchall()
        stored = [{"id": r[0], "t_ms": r[1], "gateway": r[2], "kind": r[3], "detail": stored_detail(r[4])} for r in rows]
        return stored or [e for e in reversed(self.entries) if e["gateway"] == gateway and e["kind"] in kinds][:limit]

    def read_apart(self, gateway, kinds, limit, since_ms=0):
        """history's rows from SQLite, from since_ms on, through a connection of its own, for another thread: reading a
        room's events of the last days on the Hub's loop, up to 20 000 of them, held the frames up meanwhile (review of
        11/23, B-107). WAL lets it read while the loop writes. Newest first; no fallback to the entries in memory, which
        are the loop's."""
        marks = ",".join("?" * len(kinds))
        db = sqlite3.connect(self.path, timeout=1)
        try:
            rows = db.execute(f"SELECT id, t_ms, gateway, kind, detail FROM timeline WHERE gateway = ? "
                              f"AND kind IN ({marks}) AND t_ms >= ? ORDER BY id DESC LIMIT ?",
                              (gateway, *kinds, since_ms, limit)).fetchall()
        finally:
            db.close()
        return [{"id": r[0], "t_ms": r[1], "gateway": r[2], "kind": r[3], "detail": stored_detail(r[4])} for r in rows]

    def in_memory(self, gateway, kinds, limit, since_ms=0):
        """The entries kept in memory, those still waiting to be written included, newest first, for the loop:
        read_apart's other half."""
        found = {e["id"]: e for e in (*self.entries, *(e for e, _ in self.unsaved))
                 if e["gateway"] == gateway and e["kind"] in kinds and e["t_ms"] >= since_ms}
        return sorted(found.values(), key=lambda e: e["id"], reverse=True)[:limit]

    @staticmethod
    def together(stored, kept, limit):
        """What SQLite has and what memory has, each once by its id, newest first: a room with History on the disk had
        its events still waiting to be written left out, an alarm's end among them (review 19B, B-107)."""
        found = {e["id"]: e for e in stored}
        found.update((e["id"], e) for e in kept if e["id"] not in found)
        return sorted(found.values(), key=lambda e: e["id"], reverse=True)[:limit]

    def prune(self, before_ms):
        """Deletes the real rooms' events from before before_ms, and says how many went: History was kept for good while
        the recordings had a limit (the user, 11/21: "记录期限改成90天"). Practice and replays keep theirs, which carry a
        recording's own times. Never raises, like _write. Those still waiting to be written go too, whether or not the
        database could be changed now (one past the limit came back with the next write, B-150); a delete the database
        refused is tried again after the next write that goes in (review of aea101d)."""
        self.unsaved = deque(((e, text) for e, text in self.unsaved if e["t_ms"] >= before_ms), maxlen=KEEP)
        self.entries = deque((e for e in self.entries if e["gateway"] not in self.stored or e["t_ms"] >= before_ms),
                             maxlen=KEEP)
        try:
            gone = self.db.execute("DELETE FROM timeline WHERE t_ms < ?", (before_ms,)).rowcount
            self.db.commit()
        except sqlite3.Error as exc:
            try:
                self.db.rollback()
            except sqlite3.Error:
                pass
            log.warning("Old History could not be deleted (%s)", exc)
            self.prune_waiting = max(self.prune_waiting or 0, before_ms)
            return 0
        self.prune_waiting = None
        return gone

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
            return [{"id": r[0], "t_ms": r[1], "gateway": r[2], "kind": r[3], "detail": stored_detail(r[4])} for r in reversed(rows)]
        rows = [e for e in self.entries if e["id"] > after_id and gateway in (None, e["gateway"])
                and (before_id is None or e["id"] < before_id) and (group is None or group_of(e["kind"]) == group)
                and e["kind"] not in skip and (not only or e["kind"] in only)]
        return rows[-limit:]

    def close(self):
        self.db.close()


FREE_FLOOR_BYTES = 1024 ** 3   # recording stops before the disk is this full
FREE_CHECK_EVERY = 1000         # packets between looks at the free space, about 80 s of frames
PAUSE_S = 60                    # after a write fails, recording is tried again this much later
# A file being written is closed at this share of the recordings' room, and never past SEGMENT_MAX_BYTES: one file a day
# grew past the room before anything could be tidied (review P2V, B-111)
SEGMENT_SHARE = 1 / 16
SEGMENT_MAX_BYTES = 256 * 1024 ** 2
LINE_END_EXTRA = len(os.linesep) - 1   # a text file's line ends as the system writes them: two bytes on Windows
# How this Hub names its recordings (gateway, UTC time, a number when two begin in one second)
OWN_RECORDING = re.compile(r"^.+-\d{8}T\d{6}Z(?:-\d+)?\.jsonl$")
# The recordings this Hub made, by name, kept beside them: only these are ever deleted, by age or by room. By their names
# alone, another Hub's recordings copied in as they were named were taken for its own and deleted (review P2W, B-111).
# Those there when it first runs with this list were made by an earlier Hub here, and are entered once, as migrated.
REGISTRY = "hub-recordings.json"


def read_registry(directory):
    """The names on the list, or None when there is no list. One that cannot be read lists nothing: nothing is then
    taken for the Hub's."""
    try:
        data = json.loads((Path(directory) / REGISTRY).read_text(encoding="utf-8"))
        return {str(name) for name in data["files"]}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def write_registry(directory, names, migrated=None):
    """The list written whole. One there that cannot be read is set aside, not written over: what it said stays to be
    looked at, and the recordings it named are kept as anybody's."""
    path = Path(directory) / REGISTRY
    data = {"version": 1, "files": sorted(names)}
    try:
        before = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(before, dict) or not isinstance(before.get("files"), list):
            raise ValueError("not a list of recordings")
        if "migrated" in before:
            data["migrated"] = before["migrated"]
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        aside = path.with_name(f"{REGISTRY}.unreadable-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}")
        try:
            os.replace(path, aside)
            print(f"hub: the list of this Hub's recordings could not be read: kept as {aside.name}, and a new one begun",
                  file=sys.stderr, flush=True)
        except OSError:
            pass
    if migrated is not None:
        data["migrated"] = migrated
    tmp = path.with_name(REGISTRY + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def migrate_registry(directory):
    """The list begun, once, with the recordings an earlier Hub made here (named as it named them). Only when the Hub
    starts: what is put in the folder after that is not an earlier Hub's."""
    directory = Path(directory)
    if not directory.is_dir() or read_registry(directory) is not None:
        return
    found = sorted(path.name for path in directory.iterdir() if path.is_file() and OWN_RECORDING.match(path.name))
    write_registry(directory, found, migrated={"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": found})


def forget_recordings(directory, names):
    listed = read_registry(directory)
    if listed:
        write_registry(directory, listed - set(names))


def own_recordings(directory):
    """The recordings in directory that this Hub made, by its list, and the bytes the other files there take."""
    directory = Path(directory)
    listed = read_registry(directory) or set()
    own, others = [], 0
    try:
        entries = list(directory.iterdir())
    except OSError:
        return own, others
    for path in entries:
        try:
            if not path.is_file() or path.name in (REGISTRY, REGISTRY + ".tmp"):
                continue
            size = path.stat().st_size
        except OSError:
            continue
        if path.name in listed:
            own.append(path)
        else:
            others += size
    return own, others


class Recorder:
    """Raw JSONL files in the format replay reads back, one per gateway and day (UTC) and per Hub run. A new file each
    day lets the privacy limit (keep_days) reach a Hub that runs for weeks: one file per run was never finished, never
    tidied, and grew by up to 1.4 GB a day (fifth review, 11/21).

    Recording never stops the room being watched. A full disk, or a file that cannot be written, pauses recording for
    PAUSE_S and says why in problem; before, the write raised before the frame reached the care rules."""

    def __init__(self, directory: Path, free_floor=FREE_FLOOR_BYTES, disk_usage=shutil.disk_usage):
        self.directory = directory
        self.files = {}
        self.days = {}
        self.sizes = {}        # gateway -> the bytes in its file being written
        self.total = None      # the bytes of this Hub's recordings, looked at again every FREE_CHECK_EVERY packets
        self.room = None       # () -> the bytes the recordings may take, or None for no limit (hub.py)
        self.tidy = None       # (bytes) -> deletes the oldest closed recordings till they take no more (hub.py)
        migrate_registry(directory)   # with no folder yet there is nothing of an earlier Hub's: the list begins empty
        self.last_write = {}   # gateway -> when its file was last written (time.monotonic)
        self.free_floor = free_floor
        self.disk_usage = disk_usage
        self.problem = None
        self.written = 0
        self.paused_until = 0.0

    def write(self, gateway, packet):
        """Whether it was written."""
        if time.monotonic() < self.paused_until:
            return False
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            if self.written % FREE_CHECK_EVERY == 0 and self.disk_usage(self.directory).free < self.free_floor:
                raise OSError("The disk is nearly full, so recording has paused")
            line = json.dumps(packet, separators=(",", ":")) + "\n"
            room = self.room() if self.room else None
            size = len(line.encode("utf-8")) + LINE_END_EXTRA
            segment = None if room is None else max(1, min(SEGMENT_MAX_BYTES, int(room * SEGMENT_SHARE)))
            if room is not None:
                self._keep_to(room, segment, size)
            day = datetime.now(timezone.utc).strftime("%Y%m%d")
            stream = self.files.get(gateway)
            if stream is not None and (self.days.get(gateway) != day or (segment and self.sizes.get(gateway, 0) >= segment)):
                stream.close()
                del self.files[gateway]
                stream = None
                if self.tidy and segment and self.total is not None and self.total > room - segment:
                    self.tidy(room - segment)   # the segment just closed may be one to go
                    self.total = None           # and looked at again
            if stream is None:
                stream = self.files[gateway] = self._new_file(gateway).open("a", encoding="utf-8")
                self.days[gateway] = day
                self.sizes[gateway] = 0
            stream.write(line)
            stream.flush()
            self.sizes[gateway] = self.sizes.get(gateway, 0) + size
            if self.total is not None:
                self.total += size
            self.last_write[gateway] = time.monotonic()
        except OSError as exc:
            if self.problem != str(exc):
                log.warning("Recording paused: %s", exc)
            self.problem = str(exc)
            self.paused_until = time.monotonic() + PAUSE_S
            self.written = 0
            broken = self.files.pop(gateway, None)
            if broken is not None:
                try:
                    broken.close()
                except OSError:
                    pass
            return False
        self.problem = None
        self.written += 1
        return True

    def _new_file(self, gateway):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = self.directory / f"{gateway}-{stamp}.jsonl"
        n = 2
        while path.exists():   # a segment closed within the second it began
            path = self.directory / f"{gateway}-{stamp}-{n}.jsonl"
            n += 1
        listed = read_registry(self.directory)
        write_registry(self.directory, (listed if listed is not None else set()) | {path.name})   # entered before it is begun
        return path

    def _keep_to(self, room, segment, adding):
        """Keeps this Hub's recordings within room as they are written: looked at every FREE_CHECK_EVERY packets, and
        tidied when over; with nothing closed left to delete, recording pauses and says why. The room is watched all the
        same: recording never stops the care rules."""
        if self.total is None or self.written % FREE_CHECK_EVERY == 0:
            own, _ = own_recordings(self.directory)
            self.total = sum(path.stat().st_size for path in own if path.exists())
        if self.total + adding <= room:
            return
        if self.tidy:
            self.tidy(max(0, room - segment - adding))   # a segment's headroom, so as not to tidy at every packet
            own, _ = own_recordings(self.directory)
            self.total = sum(path.stat().st_size for path in own if path.exists())
        if self.total + adding > room:
            self.total = None
            raise OSError(f"The recordings have reached their limit of {room / 1024 ** 3:.1f} GB, so recording has paused")

    def close_idle(self, idle_s):
        """Closes the files of gateways that have sent nothing for idle_s: a gateway that stopped kept its last file open
        for good, and the privacy limit passed it over (review of 11/23, B-149). Its next packet opens a new one."""
        now = time.monotonic()
        for gateway in [g for g in self.files if now - self.last_write.get(g, now) >= idle_s]:
            try:
                self.files.pop(gateway).close()
            except OSError:
                pass

    def close(self):
        for stream in self.files.values():
            try:
                stream.close()
            except OSError:
                pass
        self.files.clear()
