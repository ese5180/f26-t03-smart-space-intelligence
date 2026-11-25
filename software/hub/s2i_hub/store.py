"""Timeline (SQLite for real gateways, memory for replay and simulation) and raw JSONL records."""
from collections import deque
from datetime import datetime, timezone
import hashlib
import json
import logging
import queue
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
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
QUEUE_MAX = 4000                # packets waiting for the recording thread: some three minutes of frames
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
    """The list, or None when there is none. One there whose bytes are not text, or not as the Hub writes it, raises
    RegistryUnreadable, and is set aside by the next change (review P2Y: bytes that are not UTF-8 raised past it and
    stopped the Hub). One that cannot be opened or read just now (a permission, a program holding it) raises OSError:
    nothing is set aside for that, and the next try may read it (review P3B)."""
    path = Path(directory) / REGISTRY
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RegistryUnreadable(f"the list of this Hub's recordings is not text: {exc}") from exc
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


def _plain(seen):
    """A plain file, not a link or any other reparse point (a junction, a symbolic link)."""
    return stat.S_ISREG(seen.st_mode) and not getattr(seen, "st_file_attributes", 0) & 0x400


def delete_if_same(path, known, directory=None):
    """Deletes the recording at path only while it is a plain file in directory (by default the one it is named in) and
    every byte of it is the closed recording known: read whole and deleted through one handle that no one else can
    write, rename or delete it by meanwhile (review P2Z), opened on the file itself, never through a link to another
    (review P3A). Returns "deleted", "changed" (kept: not as the Hub closed it, or not a plain file there) or "busy"
    (kept for now: open elsewhere, or not to be read or deleted). It reads the whole file: run it off the Hub's thread."""
    path = Path(path)
    home = os.path.normcase(os.path.realpath(directory if directory is not None else path.parent))
    if not _closed_ok(known):
        return "changed"
    if os.name == "nt":
        return _delete_if_same_windows(path, known, home)
    # elsewhere: read through one descriptor opened on the name itself, and deleted only if the name still leads to it
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return "busy"
    try:
        with os.fdopen(fd, "rb") as stream:
            held = os.fstat(stream.fileno())
            if not _plain(held) or os.path.normcase(os.path.realpath(path.parent)) != home:
                return "changed"
            if held.st_ino != known["file_id"]:
                return "changed"   # another file under its name, its bytes the same or not (review of P3AT)
            if held.st_size != known["bytes"] or _read_whole(stream) != known["sha256"]:
                return "changed"
            now = os.lstat(path)
            if (now.st_dev, now.st_ino, now.st_size, now.st_mtime_ns) != (held.st_dev, held.st_ino, held.st_size, held.st_mtime_ns):
                return "changed"
            os.unlink(path)
            return "deleted"
    except OSError:
        return "busy"


def _delete_if_same_windows(path, known, home):
    import ctypes
    import msvcrt
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                     wintypes.DWORD, wintypes.HANDLE]
    kernel32.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    kernel32.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    generic_read, delete, share_read, open_existing = 0x80000000, 0x00010000, 0x1, 3
    sequential, open_reparse_point = 0x08000000, 0x00200000
    # the name itself, not what a link leads to; others may read it while it is checked, never write, rename or delete it
    handle = kernel32.CreateFileW(str(path), generic_read | delete, share_read, None, open_existing,
                                  sequential | open_reparse_point, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        return "busy"
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)
    except OSError:
        kernel32.CloseHandle(handle)
        return "busy"
    with os.fdopen(fd, "rb") as stream:   # closing it closes the handle, and deletes the file if it was marked so

        class Info(ctypes.Structure):   # BY_HANDLE_FILE_INFORMATION, as far as its attributes
            _fields_ = [("attributes", wintypes.DWORD), ("rest", ctypes.c_byte * 48)]
        info = Info()
        if not kernel32.GetFileInformationByHandle(handle, ctypes.byref(info)):
            return "busy"
        if info.attributes & (0x400 | 0x10):   # a reparse point (a link) or a folder: not a recording the Hub wrote
            return "changed"
        # and the file the handle is on is in the recordings' own folder
        final = ctypes.create_unicode_buffer(32768)
        if not kernel32.GetFinalPathNameByHandleW(handle, final, len(final), 0):
            return "busy"
        name = final.value
        prefix, unc = "\\\\?\\", "\\\\?\\UNC\\"
        name = "\\\\" + name[len(unc):] if name.startswith(unc) else name[len(prefix):] if name.startswith(prefix) else name
        if os.path.normcase(os.path.dirname(name)) != home:
            return "changed"
        try:
            held = os.fstat(stream.fileno())
            if held.st_ino != known["file_id"]:
                return "changed"   # another file under its name, its bytes the same or not (review of P3AT)
            if held.st_size != known["bytes"] or _read_whole(stream) != known["sha256"]:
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
    from before that are still as they were found (the same; the ones the user is asked about, review P3A), and the
    bytes of each part. Only plain files are recordings: a link is not (review P3A). A closed recording no longer the
    size it was closed at is not taken for the Hub's; every byte is checked before anything is deleted
    (delete_if_same). With a list that cannot be read, nothing is the Hub's."""
    directory = Path(directory)
    found = {"own": {}, "earlier": {}, "own_bytes": 0, "earlier_bytes": 0, "others_bytes": 0, "problem": None}
    try:
        listed = read_registry(directory) or {"files": {}, "earlier": {}}
    except OSError as exc:   # RegistryUnreadable among them: nothing is the Hub's this time
        listed, found["problem"] = {"files": {}, "earlier": {}}, str(exc)
    try:
        entries = list(directory.iterdir())
    except OSError:
        return found
    for path in entries:
        if path.name in (REGISTRY, REGISTRY + ".tmp"):
            continue
        try:
            seen = os.lstat(path)
        except OSError:
            continue
        if stat.S_ISDIR(seen.st_mode):
            continue
        own, earlier = listed["files"].get(path.name), listed["earlier"].get(path.name)
        if _plain(seen) and own is not None and (not own or own.get("bytes") == seen.st_size):
            found["own"][path] = own
            found["own_bytes"] += seen.st_size
        elif _plain(seen) and earlier is not None and _seen(seen) == earlier:
            found["earlier"][path] = earlier
            found["earlier_bytes"] += seen.st_size
        else:
            found["others_bytes"] += seen.st_size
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


def earlier_shown(directory):
    """The recordings from before the page shows and the limits are applied to: those still as they were found."""
    return {path.name: known for path, known in recordings_in(directory)["earlier"].items()}


def adopt_earlier(directory, token=None):
    """The recordings found from before that are still as they were found (earlier_shown), taken for this Hub's: each
    read whole, and from the next tidy on deleted by age and by room like its own. Those on the list no longer as they
    were found are left as anybody's. With token, only while those are the ones the user was shown (earlier_token),
    else EarlierChanged and nothing taken: the page and this take them the same way (review P3A). Reads every byte of
    them: run it off the Hub's thread. Returns the names taken."""
    directory = Path(directory)
    shown = earlier_shown(directory)
    if token is not None and earlier_token(shown) != token:
        raise EarlierChanged("the recordings from before have changed since they were shown")
    read = {}
    for name, known in shown.items():
        try:
            now = file_identity(directory / name)
        except OSError:
            now = None
        read[name] = now if now is not None and {k: now[k] for k in _FOUND} == known else None
    taken = []

    def adopt(new):
        if token is not None and earlier_token(earlier_shown(directory)) != token:
            raise EarlierChanged("the recordings from before have changed since they were shown")
        for name, now in read.items():
            if new["earlier"].get(name) != shown[name] or now is None:
                continue   # changed meanwhile: left as it is
            del new["earlier"][name]
            new["files"][name] = now
            taken.append(name)
        # those no longer as they were found were not shown: off the list, plain files that are anybody's
        for name in [name for name in new["earlier"] if name not in shown]:
            del new["earlier"][name]
    change_registry(directory, adopt)
    return taken


def settle_left_open(directory, keep):
    """Entries for files being written that no recorder here is writing or still to enter (keep(), asked while the
    list is held): found from before, as they are now, or off the list when gone. A closing that could not be entered
    held the room for good (review P3A)."""
    directory = Path(directory)
    moved = []

    def settle(listed):
        held = keep()
        for name, known in list(listed["files"].items()):
            if known or name in held:
                continue
            del listed["files"][name]
            try:
                seen = os.lstat(directory / name)
            except OSError:
                continue
            if _plain(seen):
                listed["earlier"][name] = _seen(seen)
                moved.append(name)
    listed = read_registry(directory)
    if listed and any(not known for known in listed["files"].values()):
        change_registry(directory, settle)
    return moved


BEHIND = "Recording has fallen behind, so some frames were not recorded"


class Recorder:
    """Raw JSONL files in the format replay reads back, one per gateway and day (UTC) and per Hub run. A new file each
    day lets the privacy limit (keep_days) reach a Hub that runs for weeks: one file per run was never finished, never
    tidied, and grew by up to 1.4 GB a day (fifth review, 11/21).

    Recording never stops the room being watched. A full disk, or a file that cannot be written, pauses recording for
    PAUSE_S and says why in problem; before, the write raised before the frame reached the care rules. Nothing it
    meets is raised past write (review P3A: a total cleared from another thread raised TypeError, and the frame never
    reached the care rules).

    What it holds is changed by one thread at a time (lock), and the lock is never held through the list of recordings
    being written (review P3A: a tidy closing files held it through that, and the Hub's thread waited): files are taken
    off under the lock and entered after it.

    Once the Hub runs (threaded), its thread only hands packets over (submit): a thread of the recorder's own writes
    them, opens and closes the files and keeps the list, so nothing on the disk is ever waited for where the care rules
    run (review P3B: opening a file waited on the list while a tidy wrote it)."""

    def __init__(self, directory: Path, free_floor=FREE_FLOOR_BYTES, disk_usage=shutil.disk_usage):
        self.directory = directory
        self.files = {}
        self.days = {}
        self.sizes = {}        # gateway -> the bytes in its file being written
        self.digests = {}      # gateway -> the SHA-256 of what is in it, worked out as it is written
        self.total = None      # the bytes of this Hub's recordings, looked at again every FREE_CHECK_EVERY packets
        self.stale = False     # set from any thread: the total is looked at again before the next recording (invalidate)
        self.room = None       # () -> the bytes the recordings may take, or None for no limit (hub.py)
        self.tidy = None       # (bytes) -> tidies the oldest till they take no more; True when done before it returns (hub.py)
        self.lock = threading.RLock()   # the files being written
        self._names = threading.Lock()  # opened: never held while another lock is taken
        self.opened = set()    # names entered as being written by this recorder and not yet entered closed
        self.to_enter = []     # (path, closed, size written) taken off and not yet entered: tried again till they are
        self.last_write = {}   # gateway -> when its file was last written (time.monotonic)
        self.threaded = False  # set by the Hub when it runs: packets handed to the recording thread (submit)
        self.queue = queue.Queue(QUEUE_MAX)
        self.worker = None
        self._starting = threading.Lock()
        # closing (review P3D): asked from any thread, done by the recording thread once what was handed over is written
        self._closing = threading.RLock()       # asking to close, and the thread seeing it was asked, one at a time
        self._close_asked = threading.Event()   # nothing more is handed over once it is set
        self.closed = threading.Event()         # every file closed and the closing done, as far as it went
        self.closed_ok = False                  # and every file entered closed
        self._reopen_asked = False              # a Hub started again while a closing was under way (reopen)
        self._live = None                       # the recording thread taking work now; None once it has ended
        self._writing_here = 0                  # writes under way on callers' threads, not threaded (submit)
        self._written_here = threading.Condition(self._closing)   # said when the last of them is done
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

    def invalidate(self):
        """What the recordings take is looked at again before the next is written (after a tidy, or the limits applied
        to recordings from before). Safe from any thread: it only sets a flag."""
        self.stale = True

    def submit(self, gateway, packet):
        """From the Hub's thread: the packet handed to the recording thread, never waited on and never raised from.
        Whether it was taken. Not threaded (a Hub that is not running), it is written here and now."""
        try:
            if not self.threaded:
                # written here and now: not once a closing was asked (review P3F: a recorder not threaded opened a new
                # file after it was closed), and entered as under way, which the closing waits for on its own thread,
                # not under its lock (review P3G: close(0.05) waited 325 ms on a write)
                done = self._here(lambda: self.write(gateway, packet))
                return bool(done)
            if time.monotonic() < self.paused_until:
                return False
            # whether it is closing, and handing over, one step under the closing's lock: nothing slips in after a closing
            # began, to be written after the files were closed or by a thread of its own (review P3E)
            with self._closing:
                if self._close_asked.is_set():
                    return False
                self._start_worker()
                self.queue.put_nowait(("write", gateway, packet))
            return True
        except queue.Full:
            if self.problem != BEHIND:
                log.warning("Recording paused: %s", BEHIND)
            self.problem = BEHIND
            return False
        except Exception as exc:   # recording never stops the room being watched
            log.warning("A packet could not be handed to recording: %r", exc)
            return False

    def submit_close_idle(self, idle_s):
        """The files of gateways gone quiet closed, by the recording thread when there is one."""
        if not self.threaded:
            # as a write here and now is: none once closing, and the closing waits for one under way (review P3H: its
            # entering went on, and failed, after close() had said all was entered)
            self._here(lambda: self.close_idle(idle_s))
            return
        try:
            with self._closing:
                if self._close_asked.is_set():
                    return
                self._start_worker()
                self.queue.put_nowait(("idle", idle_s, None))
        except queue.Full:
            pass   # the recording thread is behind: the next tidy asks again

    def submit_task(self, work):
        """Work on the recordings done on the recording thread, in turn with what it writes (a tidy). Whether taken."""
        try:
            with self._closing:
                if self._close_asked.is_set():
                    return False
                self._start_worker()
                self.queue.put_nowait(("task", work, None))
            return True
        except queue.Full:
            return False   # the recording thread is behind: the next tidy asks again

    def _here(self, work):
        """Work on the files done on the caller's thread (a recorder not threaded): not once a closing was asked (then
        None), and entered as under way till it is done, which the closing waits for on its own thread."""
        with self._closing:
            if self._close_asked.is_set():
                return None
            self._writing_here += 1
        try:
            return work()
        finally:
            with self._closing:
                self._writing_here -= 1
                if not self._writing_here:
                    self._written_here.notify_all()

    def _start_worker(self):
        """A recording thread, if none is taking work. Called holding the closing's lock, which a thread that ends takes
        to say it has (_live), so that work is never handed to one on its way out."""
        with self._starting:   # one recording thread, whichever thread hands work over first
            if self._live is None or not self._live.is_alive():
                self.worker = self._live = threading.Thread(target=self._run, name="recording", daemon=True)
                self.worker.start()

    def _run(self):
        while True:
            kind, first, second = self.queue.get()
            try:
                if kind == "write":
                    self.write(first, second)
                elif kind == "idle":
                    self.close_idle(first)
                elif kind == "task":
                    first()
                # "wake": asked to close, with nothing else waiting
            except Exception as exc:   # the thread goes on, whatever one packet met
                log.warning("Recording failed: %r", exc)
            finally:
                self.queue.task_done()
            with self._closing:
                closing = self._close_asked.is_set() and not self.closed.is_set() and self.queue.empty()
            if closing and self._finish_closing():
                return

    def ask_close(self):
        """Asks for every file to be closed and entered once what was handed over is written, by the recording thread
        itself; nothing is handed over after it. Returns at once, from any thread: whether it is done is closed, and
        whether every file was entered closed_ok. Review P3D: the last closing and entering, done by the thread that
        closed the Hub after it waited for the recording thread, held the Hub's exit past its budget."""
        with self._closing:
            self._reopen_asked = False   # the last asked of the two stands
            if self._close_asked.is_set() and not self.closed.is_set():
                return   # a closing under way
            self.closed.clear()
            self.closed_ok = False
            self._close_asked.set()
            # no recording thread taking work (a Hub not running): one to close, so that no caller waits on the disk
            self._start_worker()
            try:
                self.queue.put_nowait(("wake", None, None))
            except queue.Full:
                pass   # the thread is busy with what was handed over, and closes once that is written

    def reopen(self):
        """Packets taken again (a Hub started again after it was stopped): at once after a closing that is done, and as
        soon as one under way is done (review P3E: asked while the last entering was still going, it was lost)."""
        with self._closing:
            if not self._close_asked.is_set():
                return
            if self.closed.is_set():
                self._close_asked.clear()
            else:
                self._reopen_asked = True

    def _finish_closing(self):
        """On the recording thread: every file closed and entered, and closed said. Whether the thread ends: it goes on,
        taking work again, when the Hub was started again meanwhile."""
        ok = False
        with self._closing:   # writes begun here and now before the closing was asked, done first
            while self._writing_here:
                self._written_here.wait()
        try:
            with self.lock:
                for gateway in list(self.files):
                    self._take_off(gateway)
            self.enter_closed()
            ok = not self.to_enter
        except Exception as exc:   # whatever it met, closed is said: what is left is found from before at the next start
            log.warning("Recording could not be closed: %r", exc)
        with self._closing:
            self.closed_ok = ok
            self.closed.set()
            if self._reopen_asked:
                self._reopen_asked = False
                self._close_asked.clear()
                return False
            self._live = None   # said under the lock: work handed over from now on starts a thread of its own
            return True

    def drain(self, timeout=10.0):
        """Waits until every packet handed over is written (for tests, and before closing). Whether it was."""
        deadline = time.monotonic() + timeout
        while self.queue.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(.01)
        return not self.queue.unfinished_tasks

    def write(self, gateway, packet):
        """Whether it was written. Never raises."""
        if time.monotonic() < self.paused_until:
            return False
        try:
            with self.lock:
                done = self._write(gateway, packet)
        except Exception as exc:   # recording never stops the room being watched
            self._pause(OSError(f"Recording failed ({exc!r}), so it has paused"))
            done = False
        if self.to_enter:
            self.enter_closed()
        return done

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
                self._take_off(gateway)
                self.enter_closed()   # on the Hub's thread, as it was written: the segment just closed may be one to go
                stream = None
                total = self.total
                if self.tidy and segment and total is not None and total > room - segment:
                    self.tidy(room - segment)   # the segment just closed may be one to go
                    self.invalidate()           # and looked at again
            if stream is None:
                path = self._new_file(gateway)
                try:
                    stream = path.open("ab")
                except OSError:
                    self._unbegun(path)
                    raise
                self.files[gateway] = stream
                self.days[gateway] = day
                self.sizes[gateway] = 0
                self.digests[gateway] = hashlib.sha256()
            stream.write(line)
            stream.flush()
            self.digests[gateway].update(line)
            self.sizes[gateway] = self.sizes.get(gateway, 0) + size
            total = self.total
            if total is not None:
                self.total = total + size
            self.last_write[gateway] = time.monotonic()
        except OSError as exc:
            self._pause(exc)
            if gateway in self.files:
                self._take_off(gateway)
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
        with self._names:
            self.opened.add(path.name)   # before it is on the list: a settle that sees it on the list sees it here
        try:
            change_registry(self.directory, lambda listed: listed["files"].__setitem__(path.name, {}))   # entered before it is begun
        except Exception:
            with self._names:
                self.opened.discard(path.name)   # not begun: nothing for this recorder to answer for
            raise
        return path

    def _unbegun(self, path):
        """A file entered as being written that could not be opened: off the list and no longer this recorder's, so that
        nothing is left that no one answers for (review P3B). If the list cannot be written now, the entry is settled
        as one no one writes (settle_left_open)."""
        with self._names:
            self.opened.discard(path.name)
        try:
            change_registry(self.directory, lambda listed: listed["files"].pop(path.name, None))
        except OSError:
            pass

    def open_names(self):
        """The names this recorder has entered as being written and not yet entered closed."""
        with self._names:
            return set(self.opened)

    def _take_off(self, gateway):
        """Closes a gateway's file and puts it to be entered (enter_closed), by what was written to it. Under the lock."""
        stream = self.files.pop(gateway)
        digest = self.digests.pop(gateway, None)
        size = self.sizes.get(gateway)
        try:
            stream.close()
        except OSError:
            pass
        self.to_enter.append((Path(stream.name), None if digest is None else digest.hexdigest(), size))

    def enter_closed(self):
        """The files taken off, entered as closed: by the SHA-256 worked out as each was written, when its size on the
        disk is what was written; otherwise (a write that failed part way) as found from before. Not under the lock.
        One that cannot be entered now stays to be entered, tried again with the next recording and the next tidy, and
        is counted as being written meanwhile."""
        with self.lock:
            waiting, self.to_enter = self.to_enter, []
        left = []
        for path, digest, size in waiting:
            # each on its own: one that fails, however, stays to be entered, and the rest are still tried (review P3B:
            # a failure in one branch let the whole queue go)
            try:
                self._enter_one(path, digest, size)
            except Exception as exc:
                log.warning("A recording could not be entered as closed (%r): %s is tried again", exc, path.name)
                left.append((path, digest, size))
                continue
            with self._names:
                self.opened.discard(path.name)
        if left:
            with self.lock:
                self.to_enter[:0] = left
        self.invalidate()

    def _enter_one(self, path, digest, size):
        try:
            seen = _seen(os.lstat(path))
        except FileNotFoundError:
            change_registry(self.directory, lambda listed: listed["files"].pop(path.name, None))
            return
        if digest is not None and seen["bytes"] == size:
            closed = {**seen, "sha256": digest}
            change_registry(self.directory, lambda listed: listed["files"].__setitem__(path.name, closed))
            return

        def found(listed):
            listed["files"].pop(path.name, None)
            listed["earlier"][path.name] = seen
        change_registry(self.directory, found)
        log.warning("A recording is not as it was written: %s is kept, found from before", path.name)

    def close_all(self):
        """Every file being written closed and entered: a new one begins with each gateway's next packet."""
        with self.lock:
            for gateway in list(self.files):
                self._take_off(gateway)
        self.enter_closed()

    def writing(self):
        """The files being written now."""
        with self.lock:
            return {Path(stream.name) for stream in self.files.values()}

    def _own_total(self):
        """What this Hub's recordings take. A list that cannot be read just now raises OSError: counted as nothing, the
        room was taken for empty and recording went on past it (review P3C)."""
        found = recordings_in(self.directory)
        if found["problem"]:
            raise OSError(found["problem"])
        total = 0
        for path in found["own"]:
            try:
                total += path.stat().st_size
            except OSError:
                pass
        return total

    def _keep_to(self, room, segment, adding):
        """Keeps this Hub's recordings within room as they are written: looked at every FREE_CHECK_EVERY packets and
        whenever invalidated, and tidied ahead of the room; with nothing left to delete, recording pauses and says why.
        The room is watched all the same: recording never stops the care rules."""
        total = self.total
        if total is None or self.stale or self.written % FREE_CHECK_EVERY == 0:
            self.stale = False
            try:
                total = self.total = self._own_total()
            except OSError:
                if total is None:
                    raise   # nothing known of what they take: recording pauses, and says why
                self.stale = True   # what was known stands, and the list is read again with the next recording
        if total + adding <= room - segment:
            return
        # within a segment of the room: tidied ahead of it, off the Hub's thread where the Hub runs (each file read whole
        # before it goes, review P2Z), here and now where it does not (tidy returns True)
        if self.tidy and self.tidy(max(0, room - 2 * segment - adding)):
            self.enter_closed()
            total = self.total = self._own_total()
            written = sum(os.path.getsize(stream.name) for stream in self.files.values() if os.path.exists(stream.name))
            if total + adding > room and written and total - written + adding <= room:
                # the room made smaller than what is being written (review P2X): those files are closed and go as the
                # oldest do, and recording goes on in new ones; it pauses when even then there is no room
                self.close_all()
                self.tidy(max(0, room - segment - adding))
                total = self.total = self._own_total()
        if total + adding > room:
            self.total = None
            raise OSError(f"The recordings have reached their limit of {room / 1024 ** 3:.1f} GB, so recording has paused")

    def close_idle(self, idle_s):
        """Closes the files of gateways that have sent nothing for idle_s: a gateway that stopped kept its last file open
        for good, and the privacy limit passed it over (review of 11/23, B-149). Its next packet opens a new one."""
        now = time.monotonic()
        with self.lock:
            for gateway in [g for g in self.files if now - self.last_write.get(g, now) >= idle_s]:
                self._take_off(gateway)
        self.enter_closed()

    def close(self, timeout=10.0):
        """What was handed over written, every file closed and entered, by the recording thread, waited on for timeout
        at most. Whether it all was. Not done in time, it goes on on its own thread (a daemon: the process ends without
        it) and what it leaves is found from before at the next start (settle_left_open); never waited on for ever
        (review P3C, P3D)."""
        self.ask_close()
        if not self.closed.wait(timeout):
            log.warning("Recording did not close in time: its last files are left as they are")
            return False
        return self.closed_ok
