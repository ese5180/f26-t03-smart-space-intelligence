"""Every board S²I uses, each known by its own identity and with a name of its own, and only the boards certified here
are used (the user, 11/21: "雷达节点，只能用我们认证的xiao链接的雷达。灯带节点，只能用我们认证的Xiao。如果之后加更多的
灯带也方便区分").

A gateway is known by its device serial, which its IDENTITY reports (gateway 0.3.16) and `s2i diagnostics` prints over
USB. A radar, light or speaker node is known by its Bluetooth address, which the gateway that has it reports: the
chip's own, which S²I's software never changes. From gateway 0.3.17 the speaker node is the gateway's too (11/21: its
sound goes through the gateway, and the computer is not connected to it).

A node is certified for one gateway, by someone pressing Certify on the Devices page. A XIAO nobody has certified,
even one flashed with S²I's own software, is named and listed as waiting, and nothing it sends is used: the radar's
frames are dropped, the light node is sent nothing and the speaker node's sound is neither heard nor sent. The Hub tells each gateway which nodes
it may take (BIND): its certified ones, or, while it has none of a kind or someone has asked it to look for another
("Add"), any but the other gateways' certified ones, so that a new board can be found and certified.

This stops a board being used because it runs S²I's software. It does not stop a board built to copy a certified one's
Bluetooth address: that needs pairing keys on the nodes."""
import json
import logging
import threading
from pathlib import Path

from . import protocol
from .files import write_whole

log = logging.getLogger(__name__)

KINDS = {"gateway": "Gateway", "radar": "Radar node", "light": "Light node", "speaker": "Speaker node"}
NODE_KINDS = protocol.ROLES             # the kinds a gateway reports and binds: ("radar", "light", "speaker")
CERTIFIED_KINDS = NODE_KINDS
LOOK_MS = 120_000                       # Add: how long a gateway looks for a new node of a kind
NAME_MAX = 40
SAVE_SEEN_EVERY_MS = 60_000             # last seen alone is written this often at most
BIND_AGAIN_MS = 30_000                  # the binding is sent again this often: a gateway that restarted has none
NOTE_AGAIN_MS = 10 * 60_000             # a node waiting, or another gateway's, is noted in History this often at most


def board_id(kind, key):
    return f"{kind}:{key}"


class Boards:
    def __init__(self, path: Path):
        self.path = path
        self.boards = {}
        self.saved_ms = 0
        self.looking = {}     # (gateway board id, kind) -> until when it looks for a new node of that kind
        self.sent = {}        # (gateway state id, kind) -> (binding, sent at)
        self.noted = {}       # (gateway board id, node board id) -> when last noted as waiting or refused
        # a board is taken for a room by its IDENTITY on the event loop, and by a change over USB on a worker thread:
        # each look-and-take is one step, so two rooms never both have it (review of P3CE)
        self.lock = threading.RLock()
        self.save_lock = threading.Lock()   # one writer of boards.json at a time, never under self.lock
        self.holds = {}       # gateway board id -> (room, token): a change over USB under way on it (hold)
        self.room_holds = {}  # room -> the gateway board its empty slot is kept for while that board is held
        try:
            stored = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            for board in stored.get("boards", []):
                if board.get("kind") in KINDS and isinstance(board.get("key"), str) and isinstance(board.get("name"), str):
                    self.boards[board_id(board["kind"], board["key"])] = board
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            log.warning("boards.json could not be read (%s); boards are named again as they are seen", exc)

    # Keeping them

    def save(self, now=0):
        """Written by one writer at a time, the text made under the lock and written outside it: the event loop waited
        on a disk write a worker thread made under the lock, and two writers met on the one .tmp (review of P3CF).
        Never called with the lock held."""
        with self.save_lock:
            with self.lock:
                self.saved_ms = max(self.saved_ms, now)
                text = json.dumps({"boards": list(self.boards.values())}, indent=1)
            try:
                write_whole(self.path, text)
            except OSError as exc:
                log.warning("boards.json could not be written (%s)", exc)

    def _name_for(self, kind):
        taken = {board["name"].casefold() for board in self.boards.values()}
        number = 1
        while f"{KINDS[kind]} {number}".casefold() in taken:
            number += 1
        return f"{KINDS[kind]} {number}"

    def seen(self, kind, key, now, **extra):
        """The board of this kind with this key, made and named if it is new. Returns (board, new)."""
        with self.lock:
            found, new, due = self._seen(kind, key, now, **extra)
        if due:
            self.save(now)
        return found, new

    def _seen(self, kind, key, now, **extra):
        found = self.boards.get(board_id(kind, key))
        new = found is None
        if new:
            found = self.boards[board_id(kind, key)] = {"id": board_id(kind, key), "kind": kind, "key": key,
                                                        "name": self._name_for(kind), "first_ms": now, "last_ms": now,
                                                        "owner": None}
        changed = new or any(found.get(name) != value for name, value in extra.items())
        found.update(extra, last_ms=now)
        return found, new, changed or now - self.saved_ms >= SAVE_SEEN_EVERY_MS

    def rename(self, wanted, name):
        """Raises KeyError for no such board and ValueError for a name that cannot be used."""
        board = self.boards[wanted]
        name = " ".join(name.split())
        if not 1 <= len(name) <= NAME_MAX:
            raise ValueError(f"A name is 1 to {NAME_MAX} characters")
        if any(other["name"].casefold() == name.casefold() for other in self.boards.values() if other is not board):
            raise ValueError(f"Another board is called {name}. Each board has a name of its own")
        board["name"] = name
        self.save(board["last_ms"])
        return board

    def forget(self, wanted):
        """The board is no longer kept, nor certified: a gateway's nodes lose their certificate with it, and a board
        seen again is named again and waits to be certified. Raises ValueError for one being changed over USB just
        now (hold): forgotten meanwhile, another room took it and the change went on to it (review of P3CF)."""
        with self.lock:
            if wanted in self.holds:
                raise ValueError("This gateway is being set up over USB just now. Try again when that is done")
            board = self.boards.pop(wanted)
            for other in self.boards.values():
                if other.get("owner") == wanted:
                    other["owner"] = None
            self.looking = {key: until for key, until in self.looking.items() if key[0] != wanted}
        self.save(board["last_ms"])
        return board

    # Which link each gateway is (11/22: with two gateways on one hotspot, gw-1 searching took whichever answered first,
    # and the room's page went blank on the gateway with no radar)

    def slot_of(self, state_id):
        """The gateway board this link (gw-1, gw-2) is for, or None before one has been heard on it."""
        return next((b["id"] for b in self.boards.values() if b["kind"] == "gateway" and b.get("slot") == state_id), None)

    def claim(self, state_id, gateway):
        """Whether this gateway may be on this link: it is the link's own, or the link has none and the gateway is no
        other link's, and then it becomes the link's own. Forgetting a gateway (Devices, Boards) frees its link."""
        with self.lock:
            taken, changed = self._claim(state_id, gateway)
        if changed:
            self.save(self.boards[gateway]["last_ms"])
        return taken

    def _claim(self, state_id, gateway):
        """(taken, changed), with the lock held. Not a board another room is changing over USB (hold)."""
        board = self.boards[gateway]
        own = self.slot_of(state_id)
        if own == gateway:
            return True, False
        if own is not None or board.get("slot") not in (None, state_id):
            return False, False
        if self.holds.get(gateway, (state_id,))[0] != state_id or self.room_holds.get(state_id) not in (None, gateway):
            return False, False   # held for another room's change, or this room's slot kept for another board
        board["slot"] = state_id
        return True, True

    def hold(self, state_id, gateway):
        """For a change over USB from this room: the board is held for it until the change is done (let_go), and
        meanwhile no other room takes it and it is not forgotten; this room's empty slot is kept for it, so no other
        board takes that meanwhile (review of P3CG). Returns the token let_go takes, the change's own, or None for
        another room's board, a board held already, or one when this room has another or keeps its slot for another.
        Taken outright before, a change that failed left the board this room's for good (review of P3CF)."""
        with self.lock:
            board = self.boards.get(gateway)
            own = self.slot_of(state_id)
            if (board is None or board.get("slot") not in (None, state_id) or own not in (None, gateway)
                    or gateway in self.holds or self.room_holds.get(state_id) not in (None, gateway)):
                return None
            token = object()
            self.holds[gateway] = (state_id, token)
            if own is None:
                self.room_holds[state_id] = gateway
            return token

    def let_go(self, token, keep):
        """The change over USB that holds this token is done: held no longer, and, done well, the board is its
        room's from now, in the same step, so no other room or board comes between. Another change's token lets go
        of nothing (review of P3CG). Whether the board is the room's now."""
        changed = taken = False
        with self.lock:
            gateway = next((g for g, (_, mine) in self.holds.items() if mine is token), None)
            if gateway is None:
                return False
            state_id, _ = self.holds.pop(gateway)
            if self.room_holds.get(state_id) == gateway:
                del self.room_holds[state_id]
            if keep and gateway in self.boards:
                taken, changed = self._claim(state_id, gateway)
        if changed:
            self.save(self.boards[gateway]["last_ms"])
        return taken

    def being_set_up(self, gateway):
        """Whether a change over USB holds this board just now (hold)."""
        with self.lock:
            return gateway in self.holds

    # Certificates

    def certify(self, node, gateway, now):
        """Raises KeyError for no such board and ValueError for one that cannot be certified for this gateway."""
        board, owner = self.boards[node], self.boards[gateway]
        if board["kind"] not in CERTIFIED_KINDS or owner["kind"] != "gateway":
            raise ValueError("Only a radar, light or speaker node is certified, and for a gateway")
        if board.get("owner") not in (None, gateway):
            other = self.boards.get(board["owner"])
            raise ValueError(f"{board['name']} is certified for {other['name'] if other else 'another gateway'}. "
                             f"Take its certificate away there first")
        board["owner"] = gateway
        self.looking.pop((gateway, board["kind"]), None)
        self.save(now)
        return board

    def uncertify(self, node, now):
        board = self.boards[node]
        board["owner"] = None
        self.save(now)
        return board

    def certified(self, gateway, kind, key):
        """Whether this node is certified for this gateway."""
        board = self.boards.get(board_id(kind, key)) if key else None
        return bool(board and gateway and board.get("owner") == gateway)

    def look(self, gateway, kind, now):
        """Add: the gateway may take any node of this kind but the certified ones for LOOK_MS, letting go of its own
        for that long, so that a new one can be found and certified (each gateway has one radar and one light node at
        a time)."""
        if kind not in NODE_KINDS or self.boards.get(gateway, {}).get("kind") != "gateway":
            raise ValueError("A gateway looks for a radar, light or speaker node")
        self.looking[(gateway, kind)] = now + LOOK_MS

    def looking_for(self, gateway, kind, now):
        return self.looking.get((gateway, kind), 0) > now

    # Who has what

    def own(self, gateway, kind):
        """The nodes of this kind certified for this gateway."""
        return [b for b in self.boards.values() if b["kind"] == kind and gateway and b.get("owner") == gateway]

    def others(self, gateway, kind):
        """The nodes of this kind certified for other gateways."""
        return [b for b in self.boards.values() if b["kind"] == kind and b.get("owner") not in (None, gateway)]

    def name_of(self, kind, key):
        board = self.boards.get(board_id(kind, key)) if key else None
        return board["name"] if board else None

    def _noted(self, gateway, node, now):
        """Whether to note this again in History: once, then every NOTE_AGAIN_MS at most."""
        last = self.noted.get((gateway, node))
        if last is not None and now - last < NOTE_AGAIN_MS:
            return False
        self.noted[(gateway, node)] = now
        return True

    def gateway_report(self, serial, nodes, now):
        """A gateway's IDENTITY: its serial and, for each node kind, {"address", "type"} or None. Returns its board and
        the notes for History: a board seen for the first time, one waiting to be certified, one another gateway's."""
        gateway, new = self.seen("gateway", serial, now)
        notes = [("board.new", {"board": gateway["id"], "name": gateway["name"], "kind": "gateway"})] if new else []
        for kind in NODE_KINDS:
            reported = nodes.get(kind)
            if reported is None:
                continue
            node, new = self.seen(kind, reported["address"], now, address_type=reported["type"])
            if new:
                notes.append(("board.new", {"board": node["id"], "name": node["name"], "kind": kind}))
            owner = node.get("owner")
            if owner is None and self._noted(gateway["id"], node["id"], now):
                notes.append(("board.waiting", {"board": node["id"], "name": node["name"], "kind": kind,
                                                "gateway": gateway["name"]}))
            elif owner not in (None, gateway["id"]) and self._noted(gateway["id"], node["id"], now):
                notes.append(("board.refused", {"board": node["id"], "name": node["name"], "kind": kind, "gateway": gateway["name"],
                                                "owner": self.boards[owner]["name"] if owner in self.boards else None}))
        return gateway, notes

    def binding(self, gateway, kind, now):
        """(mode, [(address, type)]) for BIND: its certified nodes only; or, while it has none or is looking for
        another, any but the certified ones (its own too while looking), so that a new one can be found."""
        own = [(b["key"], b.get("address_type", 1)) for b in self.own(gateway, kind)]
        if own and not self.looking_for(gateway, kind, now):
            return protocol.BIND_ONLY, own[:protocol.BIND_MAX]
        # a BIND names BIND_MAX at most: with more, those seen last, near enough to be taken, are the ones named
        # (B-117; the first ones, of any age, were before); the gateway's own come last, being looked past only
        others = sorted(self.others(gateway, kind), key=lambda b: b.get("last_ms") or 0, reverse=True)
        taken = [(b["key"], b.get("address_type", 1)) for b in others] + own
        return (protocol.BIND_EXCEPT, taken[:protocol.BIND_MAX]) if taken else (protocol.BIND_ANY, [])

    def binds_due(self, state_id, gateway, now, force=False):
        """The BIND payloads to send this gateway now: those that changed, and all of them every BIND_AGAIN_MS."""
        due = []
        for index, kind in enumerate(NODE_KINDS):
            wanted = self.binding(gateway, kind, now)
            sent = self.sent.get((state_id, kind))
            if force or sent is None or sent[0] != wanted or now - sent[1] >= BIND_AGAIN_MS:
                self.sent[(state_id, kind)] = (wanted, now)
                due.append(protocol.encode_bind(index, *wanted))
        return due

    def forget_sent(self, state_id):
        """The link went: the next session sends every binding again."""
        self.sent = {key: value for key, value in self.sent.items() if key[0] != state_id}

    def snapshot(self, now=0):
        order = list(KINDS)
        names = {key: board["name"] for key, board in self.boards.items()}
        return [{**{key: board.get(key) for key in ("id", "kind", "key", "name", "first_ms", "last_ms", "usb")},
                 "owner": board.get("owner"), "owner_name": names.get(board.get("owner")),
                 "certified": board["kind"] in CERTIFIED_KINDS and board.get("owner") is not None,
                 "looking": [kind for kind in NODE_KINDS if self.looking_for(board["id"], kind, now)] if board["kind"] == "gateway" else []}
                for board in sorted(self.boards.values(), key=lambda b: (order.index(b["kind"]), b["name"].casefold()))]
