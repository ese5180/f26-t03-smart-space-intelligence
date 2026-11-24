"""Timeline (SQLite for real gateways, memory for replay and simulation) and raw JSONL records."""
from collections import deque
from datetime import datetime, timezone
import hashlib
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
# The recordings this Hub made, kept beside them (B-111): only these are ever deleted, by age or by room, and each only
# while it is still the file the Hub closed, by its size and its first and last ENDS_BYTES. By their names alone,
# another Hub's recordings copied in as they were named were taken for its own and deleted (reviews P2W, P2X), and so
# was a file put in place of one it had closed. Those named as the Hub names them that are there when the list is
# begun are found from before: kept, and deleted only once the user lets the Hub tidy them (adopt_earlier).
REGISTRY = "hub-recordings.json"
REGISTRY_VERSION = 2
ENDS_BYTES = 64 * 1024


class RegistryUnreadable(OSError):
    """The list is there and cannot be read: nothing is taken for the Hub's, and it is never written over."""


def _parse_registry(text):
    """A list as write_registry writes it (version 2), or as the Hub wrote it before (version 1: names, and those it
    took for an earlier Hub's by their names, which are now found from before). Anything else is unreadable: the one
    check for reading and for writing (review P2X)."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not a list of recordings")
    files = data.get("files")
    if data.get("version", 1) == 1 and isinstance(files, list):
        migrated = data.get("migrated", {})
        migrated = migrated.get("files", []) if isinstance(migrated, dict) else None
        if not isinstance(migrated, list) or not all(isinstance(n, str) for n in files + migrated):
            raise ValueError("not a list of recordings")
        return {"files": {n: {} for n in files if n not in migrated},
                "earlier": {n: {} for n in files if n in migrated}, "earlier_found": None}
    earlier = data.get("earlier", {})
    if data.get("version") != REGISTRY_VERSION or not isinstance(files, dict) or not isinstance(earlier, dict):
        raise ValueError("not a list of recordings")
    for entries in (files, earlier):
        for name, known in entries.items():
            if not isinstance(name, str) or not isinstance(known, dict):
                raise ValueError("not a list of recordings")
    return {"files": files, "earlier": earlier, "earlier_found": data.get("earlier_found")}


def read_registry(directory):
    """The list, or None when there is none. One there that cannot be read raises RegistryUnreadable."""
    path = Path(directory) / REGISTRY
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise RegistryUnreadable(f"the list of this Hub's recordings cannot be read: {exc}") from exc
    try:
        return _parse_registry(text)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise RegistryUnreadable(f"the list of this Hub's recordings is not as the Hub writes it ({exc})") from exc


def set_aside_registry(directory):
    """An unreadable list moved to a name of its own, never over another file (review P2X). Raises OSError when it
    cannot be moved: then nothing is written in its place."""
    path = Path(directory) / REGISTRY
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    for n in range(1, 1000):
        aside = path.with_name(f"{REGISTRY}.unreadable-{stamp}" + (f"-{n}" if n > 1 else ""))
        if aside.exists():
            continue
        try:
            os.rename(path, aside)   # on Windows never over a file there; elsewhere looked for just above
        except FileExistsError:
            continue
        print(f"hub: the list of this Hub's recordings could not be read: kept as {aside.name}, and a new one begun",
              file=sys.stderr, flush=True)
        return aside
    raise OSError(f"the list of this Hub's recordings could not be read nor set aside in {directory}")


def write_registry(directory, listed):
    path = Path(directory) / REGISTRY
    data = {"version": REGISTRY_VERSION, "files": listed["files"], "earlier": listed["earlier"]}
    if listed.get("earlier_found"):
        data["earlier_found"] = listed["earlier_found"]
    tmp = path.with_name(REGISTRY + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def change_registry(directory, change):
    """Reads the list, changes it and writes it whole. An unreadable list is set aside first, and when it cannot be,
    OSError is raised and nothing is written (review P2X). A missing list begins empty. Returns the list as written."""
    try:
        listed = read_registry(directory)
    except RegistryUnreadable:
        set_aside_registry(directory)
        listed = None
    if listed is None:
        listed = {"files": {}, "earlier": {}, "earlier_found": None}
    change(listed)
    write_registry(directory, listed)
    return listed


def identity(path):
    """What a closed recording is known by: its size and the SHA-256 of its first and last ENDS_BYTES."""
    with open(path, "rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        digest = hashlib.sha256(stream.read(ENDS_BYTES))
        if size > ENDS_BYTES:
            stream.seek(max(ENDS_BYTES, size - ENDS_BYTES))
            digest.update(stream.read(ENDS_BYTES))
    return {"bytes": size, "ends": digest.hexdigest()}


def same_file(path, known):
    """Whether path is still the recording known: only a closed one is known, and only as it was closed."""
    if not known or "ends" not in known:
        return False
    try:
        return identity(path) == {"bytes": known["bytes"], "ends": known["ends"]}
    except OSError:
        return False


def enter_closed(directory, paths):
    """Recordings this Hub has closed, entered as they are now."""
    found = {Path(path).name: identity(path) for path in paths}
    change_registry(directory, lambda listed: listed["files"].update(found))


def forget_recordings(directory, names):
    if names:
        change_registry(directory, lambda listed: [listed["files"].pop(name, None) for name in names])


def recordings_in(directory):
    """What is in the folder: this Hub's recordings (path -> what is known of it: {} while it is written), those found
    from before (the same), and the bytes of each part. A recording no longer the size it was closed at is not taken
    for the Hub's (the whole check, its ends, is made before anything is deleted: same_file). With a list that cannot
    be read, nothing is the Hub's."""
    directory = Path(directory)
    found = {"own": {}, "earlier": {}, "own_bytes": 0, "earlier_bytes": 0, "others_bytes": 0, "problem": None}
    try:
        listed = read_registry(directory) or {"files": {}, "earlier": {}}
    except RegistryUnreadable as exc:
        listed, found["problem"] = {"files": {}, "earlier": {}}, str(exc)
    try:
        entries = list(directory.iterdir())
    except OSError:
        return found
    for path in entries:
        try:
            if not path.is_file() or path.name in (REGISTRY, REGISTRY + ".tmp"):
                continue
            size = path.stat().st_size
        except OSError:
            continue
        for part in ("own", "earlier"):
            known = listed["files" if part == "own" else "earlier"].get(path.name)
            if known is not None and (not known or known.get("bytes") == size):
                found[part][path] = known
                found[part + "_bytes"] += size
                break
        else:
            found["others_bytes"] += size
    return found


def own_recordings(directory):
    """The recordings in directory that this Hub made, by its list, and the bytes the other files there take (those
    found from before among them)."""
    found = recordings_in(directory)
    return list(found["own"]), found["others_bytes"] + found["earlier_bytes"]


def begin_registry(directory):
    """Once, as the Hub starts, before anything is recorded: with no list yet, the recordings named as the Hub names
    them are found from before, each as it is now, and kept till the user lets the Hub tidy them (review P2X: taken for
    the Hub's own, another Hub's copied in as they were named were deleted). With a list, those a Hub that ended left
    open are entered as they are now. A folder not there yet holds nothing from before."""
    directory = Path(directory)
    if not directory.is_dir():
        return
    try:
        listed = read_registry(directory)
    except RegistryUnreadable:
        # set aside first, and when it cannot be, nothing is begun and recording pauses (review P2X); what it named is
        # then found from before, like anything named as the Hub names its recordings
        set_aside_registry(directory)
        listed = None
    if listed is None:
        found = {}
        for path in sorted(directory.iterdir()):
            if path.is_file() and OWN_RECORDING.match(path.name):
                try:
                    found[path.name] = identity(path)
                except OSError:
                    pass
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        def begin(new):
            new["earlier"].update(found)
            new["earlier_found"] = stamp
        change_registry(directory, begin)
        if found:
            print(f"hub: {len(found)} recording{'s' if len(found) != 1 else ''} from before kept in {directory} until you let the Hub tidy them "
                  "(Settings, Privacy)", file=sys.stderr, flush=True)
        return
    # entered as they are now: those a Hub that ended left open, and those an earlier list named without their ends
    later = {part: {name: identity(directory / name) for name, known in listed[part].items()
                    if not known and (directory / name).is_file()} for part in ("files", "earlier")}
    gone = {part: [name for name, known in listed[part].items() if not known and not (directory / name).is_file()]
            for part in ("files", "earlier")}
    if any(later.values()) or any(gone.values()):
        def close_up(new):
            for part in ("files", "earlier"):
                new[part].update(later[part])
                for name in gone[part]:
                    new[part].pop(name, None)
        change_registry(directory, close_up)


def adopt_earlier(directory):
    """The recordings found from before, still as they were found, taken for this Hub's: from now on they are tidied
    like its own. Those changed since are left as anybody's. Returns the names taken."""
    taken = []

    def adopt(listed):
        for name, known in list(listed["earlier"].items()):
            if same_file(Path(directory) / name, known):
                listed["files"][name] = known
                taken.append(name)
            del listed["earlier"][name]
    change_registry(directory, adopt)
    return taken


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
        self.last_write = {}   # gateway -> when its file was last written (time.monotonic)
        self.free_floor = free_floor
        self.disk_usage = disk_usage
        self.problem = None
        self.written = 0
        self.paused_until = 0.0
        self.begun = False     # the list of its recordings begun (begin_registry); tried again before each recording
        try:
            self._begin()
        except OSError as exc:
            # a folder the list cannot be written in, or a list that cannot be read: recording paused and why said;
            # the Hub starts and watches the room all the same (review P2X)
            self._pause(exc)

    def _begin(self):
        if not self.begun:
            begin_registry(self.directory)
            self.begun = True

    def _pause(self, exc):
        if self.problem != str(exc):
            log.warning("Recording paused: %s", exc)
        self.problem = str(exc)
        self.paused_until = time.monotonic() + PAUSE_S
        self.written = 0

    def write(self, gateway, packet):
        """Whether it was written."""
        if time.monotonic() < self.paused_until:
            return False
        try:
            self._begin()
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
                self._close(gateway)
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
            self._pause(exc)
            if gateway in self.files:
                self._close(gateway)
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
        change_registry(self.directory, lambda listed: listed["files"].__setitem__(path.name, {}))   # entered before it is begun
        return path

    def _close(self, gateway):
        """Closes a gateway's file and enters it as it was closed: only then can it be tidied. When it cannot be entered,
        it stays as one being written, and is never deleted."""
        stream = self.files.pop(gateway)
        path = Path(stream.name)
        try:
            stream.close()
        except OSError:
            pass
        try:
            enter_closed(self.directory, [path])
        except OSError as exc:
            log.warning("A recording could not be entered as closed (%s): %s is kept", exc, path.name)

    def close_all(self):
        """Every file being written closed and entered: a new one begins with each gateway's next packet."""
        for gateway in list(self.files):
            self._close(gateway)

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
            written = sum(os.path.getsize(stream.name) for stream in self.files.values() if os.path.exists(stream.name))
            if self.total + adding > room and written and self.total - written + adding <= room:
                # the room made smaller than what is being written (review P2X): those files are closed and go as the
                # oldest do, and recording goes on in new ones; it pauses when even then there is no room
                self.close_all()
                self.tidy(max(0, room - segment - adding))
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
            self._close(gateway)

    def close(self):
        self.close_all()
