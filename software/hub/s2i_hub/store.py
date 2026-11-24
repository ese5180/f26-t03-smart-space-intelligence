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
import threading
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
# while every byte of it is still what the Hub wrote. Reviews P2W to P2Z: by their names alone, another Hub's recordings
# copied in as they were named were taken for its own and deleted; so was a file put in place of one it closed, one
# changed in the middle when only its ends were compared, and one changed with its size and time kept when the file
# system's word was taken. A closed recording is known by its size and the SHA-256 of all of it, worked out as it is
# written; before it is deleted it is read whole through a handle no one else can write, rename or delete it by, and
# deleted through that handle only if it matches (delete_if_same). That reading is done off the Hub's thread.
# Recordings found from before (there when the list was begun, left open by a Hub that ended, named on a list of an
# earlier form) are kept and deleted only once the user lets the Hub apply its limits to them (adopt_earlier).
REGISTRY = "hub-recordings.json"
REGISTRY_VERSION = 3
HASH_CHUNK = 1024 * 1024
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_LOCK = threading.RLock()   # the list changed from the Hub's thread and from a page's request at once (adopt_earlier)
_FOUND = ("bytes", "mtime_ns", "file_id")


class RegistryUnreadable(OSError):
    """The list is there and cannot be read: nothing is taken for the Hub's, and it is never written over."""


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _seen(stat):
    """What the file system says of a file: its size, its last write and its file id."""
    return {"bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns, "file_id": stat.st_ino}


def _seen_ok(known):
    # a file's time may be any whole number (one set before 1970 is below zero); its size and id are counts
    return (_count(known["bytes"]) and _count(known["file_id"]) and isinstance(known["mtime_ns"], int)
            and not isinstance(known["mtime_ns"], bool))


def _found_ok(known):
    return isinstance(known, dict) and set(known) == set(_FOUND) and _seen_ok(known)


def _closed_ok(known):
    return (isinstance(known, dict) and set(known) == set(_FOUND) | {"sha256"} and _seen_ok(known)
            and isinstance(known["sha256"], str) and bool(_SHA256.match(known["sha256"])))


def _parse_registry(text):
    """A list as write_registry writes it, every entry checked: in files, {} for one being written or a closed one in
    full; in earlier, one as it was found. A list of an earlier form (version 1: names; version 2: sizes and ends) is
    read with all it named found from before, to be let go by the user (review P2Y). Anything else is unreadable: the
    one check for reading and for writing."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not a list of recordings")
    version, files, earlier = data.get("version", 1), data.get("files"), data.get("earlier", {})
    if version in (1, 2):
        names = files if isinstance(files, list) else list(files) if isinstance(files, dict) else None
        names = None if names is None or not isinstance(earlier, dict) else names + list(earlier)
        if names is None or not all(isinstance(n, str) for n in names):
            raise ValueError("not a list of recordings")
        return {"files": {}, "earlier": {n: {} for n in names}, "earlier_found": None}
    if version != REGISTRY_VERSION or not isinstance(files, dict) or not isinstance(earlier, dict):
        raise ValueError("not a list of recordings")
    for name, known in files.items():
        if not isinstance(name, str) or not (known == {} or _closed_ok(known)):
            raise ValueError(f"not a list of recordings ({name!r})")
    for name, known in earlier.items():
        if not isinstance(name, str) or not _found_ok(known):
            raise ValueError(f"not a list of recordings ({name!r})")
    found = data.get("earlier_found")
    return {"files": files, "earlier": earlier, "earlier_found": found if isinstance(found, str) else None}


def read_registry(directory):
    """The list, or None when there is none. One there that cannot be read, or read as text, or is not as the Hub
    writes it raises RegistryUnreadable (review P2Y: bytes that are not UTF-8 raised past it and stopped the Hub)."""
    path = Path(directory) / REGISTRY
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:   # UnicodeDecodeError is a ValueError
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
    """Reads the list, changes it and writes it whole, one change at a time. An unreadable list is set aside first, and
    when it cannot be, OSError is raised and nothing is written (review P2X). A missing list begins empty."""
    with _LOCK:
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


def file_identity(path):
    """A recording as the Hub knows it when closed: its size, last write and file id, and the SHA-256 of all of it, read
    here. A file that changed as it was read raises OSError."""
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        before = os.fstat(stream.fileno())
        for chunk in iter(lambda: stream.read(HASH_CHUNK), b""):
            digest.update(chunk)
        after = os.fstat(stream.fileno())
    if _seen(before) != _seen(after):
        raise OSError(f"{Path(path).name} changed as it was read")
    return {**_seen(after), "sha256": digest.hexdigest()}


def _read_whole(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(HASH_CHUNK), b""):
        digest.update(chunk)
    return digest.hexdigest()


def delete_if_same(path, known):
    """Deletes the recording at path only while every byte of it is the closed recording known: read whole and deleted
    through one handle that no one else can write, rename or delete it by meanwhile (review P2Z). Returns "deleted",
    "changed" (kept: not as the Hub closed it) or "busy" (kept for now: open elsewhere, or not to be read or deleted).
    It reads the whole file: run it off the Hub's thread."""
    if not _closed_ok(known):
        return "changed"
    if os.name == "nt":
        return _delete_if_same_windows(path, known)
    # elsewhere: read through one descriptor, and deleted only if the name still leads to that file
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return "busy"
    try:
        with os.fdopen(fd, "rb") as stream:
            held = os.fstat(stream.fileno())
            if held.st_size != known["bytes"] or _read_whole(stream) != known["sha256"]:
                return "changed"
            now = os.stat(path)
            if (now.st_dev, now.st_ino, now.st_size, now.st_mtime_ns) != (held.st_dev, held.st_ino, held.st_size, held.st_mtime_ns):
                return "changed"
            os.unlink(path)
            return "deleted"
    except OSError:
        return "busy"


def _delete_if_same_windows(path, known):
    import ctypes
    import msvcrt
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                     wintypes.DWORD, wintypes.HANDLE]
    kernel32.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    generic_read, delete, share_read, open_existing, sequential = 0x80000000, 0x00010000, 0x1, 3, 0x08000000
    # others may read it while it is checked, never write, rename or delete it
    handle = kernel32.CreateFileW(str(path), generic_read | delete, share_read, None, open_existing, sequential, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        return "busy"
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)
    except OSError:
        kernel32.CloseHandle(handle)
        return "busy"
    with os.fdopen(fd, "rb") as stream:   # closing it closes the handle, and deletes the file if it was marked so
        try:
            if os.fstat(stream.fileno()).st_size != known["bytes"] or _read_whole(stream) != known["sha256"]:
                return "changed"
        except OSError:
            return "busy"

        class Disposition(ctypes.Structure):   # FILE_DISPOSITION_INFO
            _fields_ = [("DeleteFile", wintypes.BOOLEAN)]
        mark = Disposition(True)
        if not kernel32.SetFileInformationByHandle(handle, 4, ctypes.byref(mark), ctypes.sizeof(mark)):   # FileDispositionInfo
            return "busy"
    return "deleted"


def earlier_token(earlier):
    """What the user was shown of the recordings found from before: applying the limits takes these, and only while
    they are still the ones there (review P2Z: one found meanwhile was taken with them)."""
    return hashlib.sha256(json.dumps(earlier, sort_keys=True).encode("utf-8")).hexdigest()[:16]


class EarlierChanged(ValueError):
    """The recordings found from before are no longer those the user was shown."""


def enter_closed(directory, paths):
    """Recordings this Hub has closed, entered as they are now, read whole."""
    found = {Path(path).name: file_identity(path) for path in paths}
    change_registry(directory, lambda listed: listed["files"].update(found))


def forget_recordings(directory, names):
    """Recordings no longer the Hub's: deleted, or changed since it closed them (then kept, as anybody's)."""
    if names:
        change_registry(directory, lambda listed: [listed["files"].pop(name, None) for name in names])


def recordings_in(directory):
    """What is in the folder: this Hub's recordings (path -> what is known of it: {} while it is written), those found
    from before (the same), and the bytes of each part. A recording no longer the size it was closed at is not taken
    for the Hub's; the whole check is made before anything is deleted (same_file). With a list that cannot be read,
    nothing is the Hub's."""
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
    """Once, as the Hub starts, before anything is recorded, and reading no recording through. With no list yet, the
    recordings named as the Hub names them are found from before (review P2X). With a list, those left open by a Hub
    that ended, and those an earlier form of the list named, are found from before too: nothing shows they are still
    what that Hub wrote (review P2Y). Entries for files no longer there go. A folder not there yet holds nothing from
    before."""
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

    def seen(name):
        try:
            return _seen(os.stat(directory / name))
        except OSError:
            return None
    if listed is None:
        found = {path.name: _seen(path.stat()) for path in sorted(directory.iterdir())
                 if path.is_file() and OWN_RECORDING.match(path.name)}
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        def begin(new):
            new["earlier"].update(found)
            new["earlier_found"] = stamp
        change_registry(directory, begin)
        if found:
            print(f"hub: {len(found)} recording{'s' if len(found) != 1 else ''} from before kept in {directory} until you "
                  "let the Hub apply its limits to them (Settings, Privacy)", file=sys.stderr, flush=True)
        return
    left_open = {name: seen(name) for name, known in listed["files"].items() if not known}
    unseen = {name: seen(name) for name, known in listed["earlier"].items() if not known}
    gone = [(part, name) for part in ("files", "earlier") for name, known in listed[part].items()
            if known and seen(name) is None]
    if left_open or unseen or gone:
        def close_up(new):
            for name, now in {**left_open, **unseen}.items():
                new["files"].pop(name, None)
                if now is None:
                    new["earlier"].pop(name, None)
                else:
                    new["earlier"][name] = now
            for part, name in gone:
                new[part].pop(name, None)
        change_registry(directory, close_up)


def adopt_earlier(directory, token=None):
    """The recordings found from before, still as they were found, taken for this Hub's: each read whole, and from the
    next tidy on deleted by age and by room like its own. Those changed since are left as anybody's. With token, only
    while they are those the user was shown (earlier_token), else EarlierChanged and nothing taken. Reads every byte of
    them: run it off the Hub's thread. Returns the names taken."""
    directory = Path(directory)
    listed = read_registry(directory) or {"earlier": {}}
    if token is not None and earlier_token(listed["earlier"]) != token:
        raise EarlierChanged("the recordings from before have changed since they were shown")
    read = {}
    for name, known in listed["earlier"].items():
        try:
            now = file_identity(directory / name)
        except OSError:
            now = None
        read[name] = now if now is not None and {k: now[k] for k in _FOUND} == known else None
    taken = []

    def adopt(new):
        if token is not None and earlier_token(new["earlier"]) != token:
            raise EarlierChanged("the recordings from before have changed since they were shown")
        for name, now in read.items():
            if new["earlier"].get(name) != listed["earlier"][name]:
                continue   # changed on the list meanwhile: left for the next time
            del new["earlier"][name]
            if now is not None:
                new["files"][name] = now
                taken.append(name)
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
        self.digests = {}      # gateway -> the SHA-256 of what is in it, worked out as it is written
        self.total = None      # the bytes of this Hub's recordings, looked at again every FREE_CHECK_EVERY packets
        self.room = None       # () -> the bytes the recordings may take, or None for no limit (hub.py)
        self.tidy = None       # (bytes) -> tidies the oldest till they take no more; True when done before it returns (hub.py)
        self.lock = threading.RLock()   # the files being written, for a tidy off the Hub's thread (review P2Z)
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
        with self.lock:
            return self._write(gateway, packet)

    def _write(self, gateway, packet):
        try:
            self._begin()
            self.directory.mkdir(parents=True, exist_ok=True)
            if self.written % FREE_CHECK_EVERY == 0 and self.disk_usage(self.directory).free < self.free_floor:
                raise OSError("The disk is nearly full, so recording has paused")
            line = (json.dumps(packet, separators=(",", ":")) + os.linesep).encode("utf-8")   # as it is on the disk
            room = self.room() if self.room else None
            size = len(line)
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
                stream = self.files[gateway] = self._new_file(gateway).open("ab")
                self.days[gateway] = day
                self.sizes[gateway] = 0
                self.digests[gateway] = hashlib.sha256()
            stream.write(line)
            stream.flush()
            self.digests[gateway].update(line)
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
        """Closes a gateway's file and enters it as it was closed, by what was written to it: only then can it be tidied.
        One whose size on the disk is not what was written (a write that failed part way) is entered as found from
        before; one that cannot be entered at all stays as one being written, never deleted, and found from before at
        the next start."""
        stream = self.files.pop(gateway)
        digest = self.digests.pop(gateway, None)
        path = Path(stream.name)
        try:
            stream.close()
        except OSError:
            pass
        try:
            seen = _seen(os.stat(path))
            if digest is not None and seen["bytes"] == self.sizes.get(gateway):
                closed = {**seen, "sha256": digest.hexdigest()}
                change_registry(self.directory, lambda listed: listed["files"].__setitem__(path.name, closed))
            else:
                def found(listed):
                    listed["files"].pop(path.name, None)
                    listed["earlier"][path.name] = seen
                change_registry(self.directory, found)
                log.warning("A recording is not as it was written: %s is kept, found from before", path.name)
        except OSError as exc:
            log.warning("A recording could not be entered as closed (%s): %s is kept", exc, path.name)

    def close_all(self):
        """Every file being written closed and entered: a new one begins with each gateway's next packet."""
        with self.lock:
            for gateway in list(self.files):
                self._close(gateway)

    def writing(self):
        """The files being written now."""
        with self.lock:
            return {Path(stream.name) for stream in self.files.values()}

    def _own_total(self):
        own, _ = own_recordings(self.directory)
        total = 0
        for path in own:
            try:
                total += path.stat().st_size
            except OSError:
                pass
        return total

    def _keep_to(self, room, segment, adding):
        """Keeps this Hub's recordings within room as they are written: looked at every FREE_CHECK_EVERY packets, and
        tidied when over; with nothing closed left to delete, recording pauses and says why. The room is watched all the
        same: recording never stops the care rules."""
        if self.total is None or self.written % FREE_CHECK_EVERY == 0:
            self.total = self._own_total()
        if self.total + adding <= room - segment:
            return
        # within a segment of the room: tidied ahead of it, off the Hub's thread where the Hub runs (each file read whole
        # before it goes, review P2Z), here and now where it does not (tidy returns True)
        if self.tidy and self.tidy(max(0, room - 2 * segment - adding)):
            self.total = self._own_total()
            written = sum(os.path.getsize(stream.name) for stream in self.files.values() if os.path.exists(stream.name))
            if self.total + adding > room and written and self.total - written + adding <= room:
                # the room made smaller than what is being written (review P2X): those files are closed and go as the
                # oldest do, and recording goes on in new ones; it pauses when even then there is no room
                self.close_all()
                self.tidy(max(0, room - segment - adding))
                self.total = self._own_total()
        if self.total + adding > room:
            self.total = None
            raise OSError(f"The recordings have reached their limit of {room / 1024 ** 3:.1f} GB, so recording has paused")

    def close_idle(self, idle_s):
        """Closes the files of gateways that have sent nothing for idle_s: a gateway that stopped kept its last file open
        for good, and the privacy limit passed it over (review of 11/23, B-149). Its next packet opens a new one."""
        now = time.monotonic()
        with self.lock:
            for gateway in [g for g in self.files if now - self.last_write.get(g, now) >= idle_s]:
                self._close(gateway)

    def close(self):
        self.close_all()
