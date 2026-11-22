"""Every board S²I uses, each known by its own identity and with a name of its own (the user, 11/21: "之后板子要给名称
所有板子要一一对应，以方别人拿不知道的板子刷了我们的固件也能用").

A gateway is known by its device serial, which its IDENTITY reports (gateway 0.3.16) and `s2i diagnostics` prints over
USB. A radar or light node is known by its Bluetooth address, which the gateway that has it reports. A speaker node is
known by its USB serial number, the chip's own ID.

A board seen for the first time is named after its kind ("Radar node 2") and kept, so a board nobody here has seen,
flashed with S²I's software, works and gets a name with nothing to set up. Each node belongs to one gateway at a time:
the first that has it while that gateway has none of its kind. The Hub then tells each gateway which node of each kind
is its own (BIND), so two rooms' boards within reach of each other stay apart. A gateway whose own node has been gone
for ADOPT_AFTER_MS may take another: a broken board is replaced by flashing a new one, and nothing else."""
import json
import logging
from pathlib import Path

from . import protocol
from .files import write_whole

log = logging.getLogger(__name__)

KINDS = {"gateway": "Gateway", "radar": "Radar node", "light": "Light node", "speaker": "Speaker"}
NODE_KINDS = protocol.ROLES             # the kinds a gateway reports and binds: ("radar", "light")
ADOPT_AFTER_MS = 120_000                # a gateway's own node gone this long, it may take another
NAME_MAX = 40
SAVE_SEEN_EVERY_MS = 60_000             # last seen alone is written this often at most
BIND_AGAIN_MS = 30_000                  # the binding is sent again this often: a gateway that restarted has none


def board_id(kind, key):
    return f"{kind}:{key}"


class Boards:
    def __init__(self, path: Path):
        self.path = path
        self.boards = {}
        self.saved_ms = 0
        self.missing = {}     # (gateway board id, kind) -> when its own node was first reported gone
        self.sent = {}        # (gateway state id, kind) -> (binding, sent at)
        try:
            stored = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            for board in stored.get("boards", []):
                if board.get("kind") in KINDS and isinstance(board.get("key"), str) and isinstance(board.get("name"), str):
                    self.boards[board_id(board["kind"], board["key"])] = board
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            log.warning("boards.json could not be read (%s); boards are named again as they are seen", exc)

    # Keeping them

    def save(self, now=0):
        self.saved_ms = now
        try:
            write_whole(self.path, json.dumps({"boards": list(self.boards.values())}, indent=1))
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
        found = self.boards.get(board_id(kind, key))
        new = found is None
        if new:
            found = self.boards[board_id(kind, key)] = {"id": board_id(kind, key), "kind": kind, "key": key,
                                                        "name": self._name_for(kind), "first_ms": now, "last_ms": now,
                                                        "owner": None}
        changed = new or any(found.get(name) != value for name, value in extra.items())
        found.update(extra, last_ms=now)
        if changed or now - self.saved_ms >= SAVE_SEEN_EVERY_MS:
            self.save(now)
        return found, new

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
        """The board is no longer kept: a gateway's nodes are let go with it, and a node seen again is named again."""
        board = self.boards.pop(wanted)
        for other in self.boards.values():
            if other.get("owner") == wanted:
                other["owner"] = None
        self.missing = {key: at for key, at in self.missing.items() if key[0] != wanted}
        self.save(board["last_ms"])
        return board

    # Who has what

    def own(self, gateway, kind):
        """The node of this kind that is this gateway's own, or None."""
        return next((b for b in self.boards.values() if b["kind"] == kind and b.get("owner") == gateway), None)

    def others(self, gateway, kind):
        """The nodes of this kind that other gateways have."""
        return [b for b in self.boards.values() if b["kind"] == kind and b.get("owner") not in (None, gateway)]

    def name_of(self, kind, key):
        board = self.boards.get(board_id(kind, key)) if key else None
        return board["name"] if board else None

    def gateway_report(self, serial, nodes, now):
        """A gateway's IDENTITY: its serial and, for each node kind, {"address", "type"} or None. Returns its board and
        the notes for History: a board seen for the first time, a node joining a gateway, a node another gateway has."""
        gateway, new = self.seen("gateway", serial, now)
        notes = [("board.new", {"board": gateway["id"], "name": gateway["name"], "kind": "gateway"})] if new else []
        for kind in NODE_KINDS:
            reported = nodes.get(kind)
            own = self.own(gateway["id"], kind)
            if reported is None:
                if own is not None:
                    self.missing.setdefault((gateway["id"], kind), now)
                continue
            node, new = self.seen(kind, reported["address"], now, address_type=reported["type"])
            if new:
                notes.append(("board.new", {"board": node["id"], "name": node["name"], "kind": kind}))
            if node.get("owner") is None and (own is None or self.gone_for(gateway["id"], kind, now) >= ADOPT_AFTER_MS):
                if own is not None:
                    own["owner"] = None   # kept, and free for whichever gateway has it next
                node["owner"] = gateway["id"]
                self.save(now)
                notes.append(("board.joined", {"board": node["id"], "name": node["name"], "kind": kind,
                                               "gateway": gateway["name"], "instead_of": own and own["name"]}))
                own = node
            elif node.get("owner") not in (None, gateway["id"]):
                notes.append(("board.refused", {"board": node["id"], "name": node["name"], "kind": kind,
                                                "gateway": gateway["name"], "owner": self.boards[node["owner"]]["name"]
                                                if node["owner"] in self.boards else None}))
            if own is node:
                self.missing.pop((gateway["id"], kind), None)
            elif own is not None:
                self.missing.setdefault((gateway["id"], kind), now)
        return gateway, notes

    def gone_for(self, gateway, kind, now):
        since = self.missing.get((gateway, kind))
        return 0 if since is None else now - since

    def binding(self, gateway, kind, now):
        """(mode, [(address, type)]) for BIND: only its own node while that is around, or recently was; otherwise any
        node but the other gateways' own, so that a new or spare board can join."""
        own = self.own(gateway, kind)
        if own is not None and self.gone_for(gateway, kind, now) < ADOPT_AFTER_MS:
            return protocol.BIND_ONLY, [(own["key"], own.get("address_type", 1))]
        taken = [(b["key"], b.get("address_type", 1)) for b in self.others(gateway, kind)]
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

    def snapshot(self):
        order = list(KINDS)
        names = {key: board["name"] for key, board in self.boards.items()}
        return [{**{key: board.get(key) for key in ("id", "kind", "key", "name", "first_ms", "last_ms", "usb")},
                 "owner": board.get("owner"), "owner_name": names.get(board.get("owner"))}
                for board in sorted(self.boards.values(), key=lambda b: (order.index(b["kind"]), b["name"].casefold()))]
