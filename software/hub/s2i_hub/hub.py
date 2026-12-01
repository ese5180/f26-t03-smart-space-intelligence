"""The Hub: every source feeds one pipeline, and every consumer reads from it."""
import asyncio
import collections
from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import sys
import threading
import time

from . import drills, gateway_wifi, notify, ota, protocol, strips
from .care import ALERT, OK, concern_key


def owner_key(detail):
    """What whose a concern is goes by: a care watch's, by the watch and when this stretch on it began, which go with the
    person whatever track the radar gives them; found again under another track before anything was asked, its owner
    stayed under the track it had (review of P3R). Anything else (a bed, a call out loud) as care.concern_key keys it."""
    if detail.get("watch_id") is not None:
        return "watch", detail["watch_id"], detail.get("began_ms")
    return concern_key(detail)
from .boards import Boards
from .homeassistant import PASSWORD_FILE, HomeAssistant
from .insights import Insights
from .lights import LightDirector
from .rest import RestProfile
from .rooms import Rooms, in_room
from .running import Running
from .loopwatch import LoopWatch
from .settings import Settings, sensing_off, system_on
from .sources.fake_gateway import FakeGateway
from .sources.gateway import PORT, GatewaySource
from .sources.replay import LEAD_MS as REPLAY_LEAD_MS, ReplaySource
from .state import INFO_WAIT_MS, GatewayState, placed, placed_point
from .store import (Recorder, Timeline, adopt_earlier, delete_if_same, earlier_token, forget_recordings,
                    recordings_in, settle_left_open)
from .workshop import CHOOSE_NEW_BOARD, Workshop
from .zones import contains

SOURCE = Path(__file__).resolve().parents[3]
PRACTICE_LAP = ((-3.5, .5), (3.5, .5), (3.5, 5.5), (-3.5, 5.5))
PRACTICE_PLACES = ((3.2, 1.2), (-1.6, 4.6), (-3, 2), (2.6, 3.8))
PRACTICE_STRIP_STAYS = (16, 7, 7)   # the first stop outlasts the ten seconds to get there
TICK_S = 1
FAULT_LOG_S = 60
RESEND_S = (10, 30, 60)      # an urgent message that did not go is tried again after these
TELL_AGAIN_MS = 5 * 60_000   # staff are told again this often while nobody has said they looked (SRS-05)
RADAR_RESEND_MS = 30_000     # the radar switch is told again this often while the gateway has not said it matches
CLOCK_SAID_MS = 120_000      # the computer's clock this far from the Hub's is said in the log
REHEARSALS = ("fall", "full", "posture")   # drills in which someone lies down as if fallen
REHEARSAL_WORDS = 'This is a rehearsal in {room}, not a real call.'
# What only the person can say, asked on the page before going on (ota.NeedsConfirm)
# What a recorded TARGETS or POINTS line carries once nothing of anyone in an area not agreed to is in it (_recordable).
# A line without it was written raw, by a Hub before that (B-157)
KEPT_PRIVATE = "kept_private"
BLE_JOBS = ("slots", "damaged", "signature", "faulty")   # Software jobs that reach the gateway over Bluetooth


def new_board_words(jlink, name=None, this=False):
    """What the person confirms before New board: which board is written whole, by its J-Link, and whether it is
    this room's gateway (review of P3BW: the words said only "the board on the USB cable")."""
    which = f"the board on J-Link {jlink}" + (f", {name}, this room's gateway" if this else "")
    return (f"New board writes a new bootloader, radio software and software to {which}. Its Wi-Fi networks stay. "
            "Only for a board that has never run this project's gateway firmware, or to give this room's gateway a new bootloader. Go ahead?")
RADAR_ACK_MS = 2000          # a RADAR_STATE this long after the switch was sent is not its answer, but news
RADAR_SETTLE_MS = 1000       # the radar node's counts from this long after the switch on say what the radar does
RADAR_STOP_WAIT_MS = 30_000  # still counting this long after the switch, it is running whatever was asked
RADAR_STATUS_STALE_MS = 5000 # the radar node reports once a second: nothing for this long and nothing is known
SUBSCRIBER_QUEUE = 128
DRILL_OTHER_FRAMES = 3   # frames another radar track must be seen in to end a rehearsal's say (Hub._drill_seen)
SIM_SWAP_S, SIM_WIFI_S, SIM_CONFIRM_S = 5, 2, 8
TIDY_EVERY_S = 3600
# the recording thread's time to write what it was handed, close its files and enter them when the Hub closes: well
# within the budget the server gives all of Hub.stop (api.STOP_BUDGET_S, 8 s), which a longer wait was cut short by
# (review P3D)
RECORDER_CLOSE_S = 4
DAY_S = 86_400
MIN_FREE_BYTES = 2 * 1024 ** 3
# What the recordings may take with privacy.max_gb at 0: a share of their disk, and never more than this. 90 days were
# about 100 GB, and nothing kept them from a small disk (review C1-20, B-111); here that is 90 days still.
RECORDINGS_SHARE = 0.15
RECORDINGS_MAX_GB = 100
# Never deleted by age (keep_days 0): the recordings may take up to this share of their disk, the oldest replaced by new
# ones past it, and the disk keeps FREE_SHARE free for everything else (the user, 11/25: "录像最多占硬盘的 90%")
RECORDINGS_NEVER_SHARE = 0.9
FREE_SHARE = 0.1
GOOD_FPS = 9
AUTO = "auto"
SKIP_NOTE_MS = 10 * 60_000   # a gateway found that is not this room's is noted in History this often at most
HISTORY_KINDS = ("gateway.version", "gateway.confirmed", "gateway.updated", "gateway.went_back", "gateway.restart_done")
# Once closing has begun nothing new may start writing to a gateway: closing then stopped it half way (review R2, CX-031)
CLOSING = "FallSentry Hub is closing. Open it again to do this"


from . import clock  # noqa: E402
from .clock import wall_ms  # noqa: E402  steady: care timers never stall or jump with the computer's clock (B-054)


@dataclass
class Config:
    data_dir: Path
    gateways: list = field(default_factory=list)   # host or host:port
    recordings: list = field(default_factory=list)  # extra folders of JSONL recordings
    simulate: bool = False
    images: list = field(default_factory=list)      # folders of signed gateway images
    test_images: Path = None                        # folders of images that must fail, for the safety tests
    private: Path = None                            # where this computer keeps its signing key
    voice_models: Path = None                       # the voice assistant's models; None runs the Hub without it
    voice_python: Path = None                       # the voice environment's Python, which runs the models (voice/worker.py)
    radar_images: Path = None                       # the radar node's builds; None: the private folder's releases-xiao
    llm_server: Path = None                         # llama-server.exe an install brings; None: LM Studio, as before
    llm_model_file: Path = None                     # the GGUF it runs


QUIT_LIGHT_WAIT_S = 3   # for the light strips to say they are dark; the Hub closes anyway after it
QUIT_MODEL_WAIT_S = 20   # for a language model being loaded to finish, so that it can be let go
CLOSE_BUDGET_S = 25      # all of close_down: stop.ps1 waits 30 s for /api/quit before it stops the Hub outright
TASK_AGAIN_S = 5         # a loop of the Hub's own that failed is started again this long after
RECORD_IDLE_S = 600      # a recording file nothing has been written to for this long is closed (B-149)
IDENTITY_WAIT_MS = 10_000   # a new link's nodes wait this long for its IDENTITY before what they send is used (B-154)
IDENTITY_FROM = (0, 3, 16)  # the first gateway software that says which nodes it has
IDENTITY_SEARCH_MS = 25_000  # a searching link's gateway has this long to say which board it is: over two of its own
                             # periods (10 s), and asked again meanwhile (wants_info). At 10 s, a status read in the same
                             # batch ahead of its IDENTITY had it passed by (review of P3CD)
UNNAMED_AVOID_S = 10        # and one that did not is tried again this soon: it may only have been slow
HOLD_PACKETS = 64           # a link's packets kept until it says which board it is (B-028)
CALLED_AGAIN_EVERY_MS = 60_000   # staff told again that someone is still calling at most this often (B-068)
HANDSHAKE = (protocol.GATEWAY_INFO, protocol.BOOT_KEY, protocol.RADAR_STATE)   # held apart from the frames
CLOSE_VOICE_S = 5        # for the assistant to stop
CLOSE_RELEASE_S = 8      # for LM Studio to unload the model


def lights_closed(director):
    """Whether a light strip has said it is dark; one that cannot say is taken as not (B-041)."""
    try:
        return bool(director.closed())
    except Exception:   # noqa: BLE001
        return False


SQLITE_HEADER = b"SQLite format 3\x00"
COMPANIONS = ("-wal", "-shm")
BEFORE_OPEN = ".before-open"   # a copy of a -wal or -shm made before History is opened (B-044)


def not_sqlite(path):
    """Whether the file is there, has something in it, and does not start as every SQLite database does: such a file is
    kept aside without being opened, since opening it let SQLite drop the -wal beside it (review 10, B-044)."""
    try:
        with path.open("rb") as stream:
            head = stream.read(len(SQLITE_HEADER))
    except OSError:
        return False
    return bool(head) and head != SQLITE_HEADER


def copy_companions(path):
    """Copies of the -wal and -shm beside History, made before it is opened, so that what they held is kept whatever
    opening it does. Returns {suffix: copy}."""
    copies = {}
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for suffix in COMPANIONS:
        part = path.with_name(path.name + suffix)
        if part.is_file():
            # a name of its own: one fixed name copied over a copy left from before, the only one of what it held
            # (review 13, B-044)
            for number in range(1000):
                copy = part.with_name(f"{part.name}{BEFORE_OPEN}-{stamp}{f'-{number}' if number else ''}")
                if not copy.exists():
                    break
            else:
                continue
            shutil.copy2(part, copy)
            copies[suffix] = copy
    return copies


def drop_copies(copies):
    for copy in copies.values():
        try:
            copy.unlink()
        except OSError:
            pass


def set_aside(path, copies=None):
    """Moves a damaged database and its -wal and -shm aside together, under a name no earlier one has, and returns where
    the database went. All or none: a -wal left behind would be read into the new database, so if any part cannot be
    moved, those moved go back and OSError is raised, with nothing claimed (review 9, B-044). copies: the -wal
    and -shm as they were before opening (copy_companions), kept in place of any that opening took away."""
    copies = copies or {}
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for number in range(1000):
        kept = path.with_name(f"{path.stem}-unreadable-{stamp}{f'-{number}' if number else ''}{path.suffix}")
        if not any(kept.with_name(kept.name + suffix).exists() for suffix in ("", "-wal", "-shm")):
            break
    else:
        raise OSError(f"no free name to keep {path.name} aside")
    moved = []
    try:
        for suffix in ("", *COMPANIONS):
            part = path.with_name(path.name + suffix)
            if not part.exists() and suffix in copies and copies[suffix].exists():
                part = copies.pop(suffix)   # opening took it away: its copy is what it held
            if part.exists():
                os.replace(part, kept.with_name(kept.name + suffix))
                moved.append(suffix)
    except OSError as error:
        for suffix in reversed(moved):
            try:
                os.replace(kept.with_name(kept.name + suffix), path.with_name(path.name + suffix))
            except OSError as back:
                print(f"hub: {kept.name}{suffix} could not be put back: {back!r}", file=sys.stderr, flush=True)
        raise OSError(f"{path.name} could not be kept aside: {error}") from error
    # a copy unlike what opening left (cut short, or written over) is kept too, beside it: what it held before opening
    # was lost when only the file as opening left it was kept (review 11, B-044)
    for suffix, copy in list(copies.items()):
        moved_to = kept.with_name(kept.name + suffix)
        try:
            same = moved_to.exists() and copy.exists() and copy.read_bytes() == moved_to.read_bytes()
            if not same and copy.exists():
                os.replace(copy, moved_to.with_name(moved_to.name + BEFORE_OPEN))
            if not same:
                copies.pop(suffix)
        except OSError as unkept:
            # the only copy of what it held before opening stays where it is, never deleted (review 12)
            copies.pop(suffix, None)
            print(f"hub: {copy} could not be moved beside the kept History, so it is left there: {unkept!r}",
                  file=sys.stderr, flush=True)
    drop_copies(copies)   # only those just as their own file was
    return kept


def damaged(error):
    """Whether SQLite said the file itself is damaged or is not a database, rather than that it is busy or cannot be
    opened (those are OperationalError, and the file is left alone)."""
    name = getattr(error, "sqlite_errorname", None)
    if name is None:
        return type(error) is sqlite3.DatabaseError
    return name.startswith(("SQLITE_CORRUPT", "SQLITE_NOTADB"))


class Hub:
    def __init__(self, config):
        self.config = config
        self.on_quit = None       # () -> None, stops the server (__main__); POST /api/quit
        self.port = 8785          # where this Hub answers (__main__ sets it)
        # The assistant is started and stopped one at a time: two quick changes of voice left the first new one running
        # on the speaker's port while the Hub talked to the second, whose questions and siren made no sound (backend
        # review, 11/21). Only the latest wanted start happens, and none once the Hub is closing.
        self.voice_lock = asyncio.Lock()
        from .voice.llamaserver import LlamaServer, LmStudio
        # the language model: the install's own llama-server, or LM Studio as before (packaging plan, section 5)
        # LM Studio's: what this Hub loaded there, written down for stop.ps1 under this very process's id and start
        # (reviews of P3AX, P3BA)
        from .voice.llamaserver import record_name
        named = record_name()
        self.llm = (LlamaServer(config.llm_server, config.llm_model_file) if config.llm_server
                    else LmStudio(record=config.data_dir / named if named else None))
        self.voice_wanted = 0
        # the language model's backend is the Hub's: one lock for every loading and letting go of it, and which
        # assistant may (the latest made). An assistant shut down while its loading ran on past the wait for it went on
        # beside the next (review of P3AU)
        self.llm_generation = 0
        self._llm_lock = None
        self.closing = False
        self.states = {}
        self.sources = {}
        self.light_seq = 0
        self.directors = {}       # gateway id -> what its light strip shows
        self.tasks = []
        self.subscribers = set()
        self.replay_task = None
        self.replay_name = None
        self.replay_source = None
        self.replay_hidden = False  # people in a raw recording were left out of its replay (B-157)
        self.replay_resets = 0      # how many times the replay was let go of for agreement withdrawn (_replay_again)
        self.replay_boot = secrets.token_hex(4)   # this Hub's own: started again, it counts from 0 again
        self.fake = None
        self.update_task = None
        self.timeline = None
        self.running = None       # running.py: whether the last Hub stopped cleanly, and this one's heartbeat
        self.listening = lambda: True   # __main__ says once uvicorn has the port (server.started)
        # the settings' changes counted in this run, and the run's own name, said with the settings: what the page
        # needs to tell which of two answers the Hub made later, when a read overtook a save (review 33C)
        self.settings_version = 0
        self.run_token = os.urandom(4).hex()
        self.recorder = Recorder(config.data_dir / "records")
        self.recorder.room = self.recordings_room   # kept to as they are written (B-111)
        self.recorder.tidy = self._tidy_for_recorder
        self._tidying = threading.Lock()   # one tidy of the recordings at a time
        self._busy = set()                 # recordings the last tidy could not delete (review P3A), each once (P3B)
        self._tidy_task = None             # the tidy running off the Hub's thread (review P2Z)
        self._tidy_queued = False          # a tidy waiting on the recording thread
        self.boards = Boards(config.data_dir / "boards.json")   # every board by its own identity, with its name
        self.gateway_boards = {}  # gateway id -> the board on the other end of its link, from its IDENTITY
        self.gateway_ble = {}     # gateway id -> its own Bluetooth address, when its IDENTITY says it (0.3.21 on)
        self.radar_power = {}     # gateway id -> its last RADAR_STATE: {wanted, measuring, t_ms} (0.3.21 on)
        self.radar_sent = {}      # gateway id -> (on, when) the switch was last sent
        self.cloud_state = {}     # gateway id -> its last CLOUD_STATE: {allowed, t_ms} (0.3.22 on)
        self.cloud_sent = {}      # gateway id -> (allow, when) the cloud update switch was last sent
        self.radar_counts = {}    # gateway id -> the radar node's last (when, its boot, what it says of the radar)
        self.kept_refused = {}    # gateway id -> the trial build last not kept, said once (B-057)
        self.identified = {}      # gateway id -> the board its IDENTITY named on the link now up, none until it does
        self.unidentified = {}    # gateway id -> its nodes used with no IDENTITY on this link, said once (B-154)
        self.waived = {}          # gateway id -> this link taken with no IDENTITY: older software, or none in time (B-028)
        self.held = {}            # gateway id -> its packets before its IDENTITY, used once it is taken (B-028)
        self.held_handshake = {}  # gateway id -> its GATEWAY_INFO, BOOT_KEY and RADAR_STATE meanwhile, never pushed out
        self.coming = set()   # links with an IDENTITY in the read in hand (identity_coming)
        self.arrivals = 0         # numbers every packet as it comes: what is held goes back in that order (B-028), and
                                  # a frame held from before watching came back on is not one of this round's
        self.update_target = None # (gateway id, image) of the last update started over the air
        self.radar_off_ms = 0     # when S²I was last switched off or sensing paused
        # the number each real room's latest frame came with, and the packets' number when S²I, watching for falls and
        # sensing were last all switched back on: until a room's frame has come since, it is not watched yet; and
        # whether staff wait to hear that it is (review 20B, B-053). By when it came, not when it was taken up:
        # a frame held for the gateway to say which board it is, let go after the switch, was told as watching again
        # (review 22A). Numbered, not timed: a frame and the switch can share a millisecond
        self.frame_came = {}
        self.watch_back_at = None
        self.watch_back_pending = False
        # counts the switches of S²I, watching for falls and sensing: what one of them is to tell staff of watching is
        # told only while it is still the last (review 21A)
        self.watch_cycle = 0
        self.clock_said = 0       # the computer's clock's distance from the Hub's when last said (B-054)
        self.history_lost = None  # History's database that could not be read, kept aside (B-044)
        self.close_task = None    # the one close_down, once asked for (B-041)
        self.looked = collections.deque(maxlen=256)   # the alerts someone has said they looked at, by id (B-102)
        self.room_alerts = {}     # gateway id -> its alerts since someone last looked (B-102)
        self.stopping = False     # Hub.stop has begun: its tasks are cancelled for good (B-043)
        # gateway id -> {care.concern_key: whether the rehearsal raised it}, decided when the concern is first raised
        # and kept to its end, so a real concern during a rehearsal stays real (review 8, B-038)
        self.concern_owner = {}
        # gateway id -> {owner key: "rehearsal" or "real"}, how each concern's alarm was sent: what is told again as real
        # when it is found as nobody known goes by what staff were sent, not by a question (_whose_lost)
        self.alerted = {}
        # gateway id -> {(lineage, began_ms)}: concerns made real for good, to their end, by a call for help out loud or a
        # real alarm sent: nothing after judges them the rehearsal's again (review of P3Z)
        self.made_real = {}
        self.help_open = set()    # rooms where a call for help out loud was heard and nobody has said they looked since
        # of those, where it was told again with no real alarm open, a real alarm of its own: gateway id -> its alert id
        self.help_raised = {}
        # gateway id -> {concern (alert_key): the id of the alert sent for it}: its end says which alert it ended
        self.alert_of = {}
        self.alert_by_id = {}     # alert id -> its state (alert_states'), to go back to when a later one ends first
        self.alert_real = {}      # gateway id -> whether the room's current alert (alert_states) is a real one
        self.skipped = {}         # (gateway id, board id) -> when a gateway found was noted as not this room's
        self.gateway_nodes = {}   # gateway id -> the nodes that board last said it has
        self.called_again_told = {}   # gateway id -> when staff were last told someone is still calling (B-068)

        self.rooms = Rooms(config.data_dir / "rooms")
        from .api import checked_settings   # the page's models, so the file is read as a saved change is
        self.settings = Settings(config.data_dir / "settings.json", check=checked_settings)
        # whoever lives in each room: their usual nights and stillness, each room's its own. One for all, two rooms'
        # people were learned as one (review of 11/23, B-056). The first room keeps the file there was before.
        self.rest_profiles = {}
        self.updater = ota.Updater()
        self.workshop = Workshop(config.images, config.test_images, config.private or config.data_dir / "private", config.data_dir, SOURCE,
                                 on_done=self._software_done, radar_images=config.radar_images)
        self.software_gateway = None
        self.insights = Insights(config.data_dir / "insights")
        self.sending = set()
        # gateway -> the last message to staff about someone there: when, and which ways failed. Per room and only care
        # messages: a practice reminder that went through made a real room's failed alarm read "told" (third review)
        self.staff_last = {}
        self.alert_states = {}    # room -> the latest alert's message to staff: alert_state()
        self.alert_count = 0      # each alert's id, which its messages carry
        self.recordings_due = None   # recordings past the days kept, asked about on the page before they go (11/25)
        self._due_names = {}         # each one's name and what was known of it when shown: what a yes deletes
        self.message_count = 0    # each message to staff, numbered in the order begun
        self.faults = {}          # part of the once-a-second work -> when its fault was last logged
        self.told = {}            # gateway -> {since_ms, last_ms, times}: staff told and nobody has said they looked
        self.drill = None
        self.drill_gateway = None
        self.drill_spot = None    # where the person rehearsing was as the drill began (B-038)
        self.drill_person = None  # and their track, carried on only by care.adopted (B-038)
        self.drill_who = None     # and who their care watch is about, which goes with them under any track (P3R)
        # since it began, has the room shown anyone else, or stopped showing anything? Then nothing new is theirs (P3V)
        self.drill_broken = False
        self.drill_gaps = None    # the room's care.gaps as it began
        self.drill_intact_before = True   # as it was before the notes now judged came (_care_notes)
        self.drill_crowd = None   # the room's care.crowd_frames as it began
        self.wifi = gateway_wifi.GatewayWifi()
        practice = gateway_wifi.PracticeShell([gateway_wifi.Network("Home Wi-Fi", password="practice-only")])
        self.practice_wifi = gateway_wifi.GatewayWifi(lambda: practice)
        self.homeassistant = HomeAssistant(self.settings, self.states, self.workshop.private / PASSWORD_FILE)
        # only while every alert open in the room is the rehearsal's: a real one beside it is real (B-038)
        self.homeassistant.rehearsing = lambda state_id: self._only_rehearsal_alerts(self.states[state_id])
        self.voice = None

    # Sources call these. t_ms is the recorded time during replay.

    def on_connection(self, gateway_id, connected, detail="", t_ms=None):
        self._guarded(f"{gateway_id} link", self._connection, gateway_id, connected, detail, t_ms)

    def _connection(self, gateway_id, connected, detail, t_ms):
        state = self.states[gateway_id]
        now = wall_ms() if t_ms is None else t_ms
        self.identified.pop(gateway_id, None)   # which board is at the other end is said again on every link (B-057)
        self.waived.pop(gateway_id, None)
        self.held.pop(gateway_id, None)
        self.held_handshake.pop(gateway_id, None)
        state.info_held = False   # answered on the last link, not this one (review of P3CE)
        self.coming.discard(gateway_id)
        self.gateway_ble.pop(gateway_id, None)   # its address too: the last link's board's (review 11, B-057)
        self.gateway_nodes.pop(gateway_id, None)   # and which nodes it has: the last link's may be another board's (B-154)
        self.unidentified.pop(gateway_id, None)
        if not connected:
            self.boards.forget_sent(gateway_id)   # a gateway that restarts has no binding: the next session sends it
            self.radar_sent.pop(gateway_id, None)   # the switch is sent again to the next session (B-040)
            self.radar_power.pop(gateway_id, None)
            self.cloud_sent.pop(gateway_id, None)    # and the cloud update switch (B-058)
            self.cloud_state.pop(gateway_id, None)
            self.radar_counts.pop(gateway_id, None)   # what its radar node said is of a link now gone
        self._notes(state, state.connection(connected, now, detail), now)

    def on_packet(self, gateway_id, packet, t_ms=None):
        """One packet from a gateway or a replay. A fault in it is logged and the next packet still comes: raised to the
        source, it ended the link, lost the rest of that read and the concerns being asked about (fourth review, 11/21)."""
        self._guarded(f"{gateway_id} packet", self._packet, gateway_id, packet, t_ms)

    def _packet(self, gateway_id, packet, t_ms, held=None):
        """held: for a packet let go after its link was taken, when it came and what of it could be written down then
        (None for nothing), so it is not recorded by what is agreed when it goes (review 14, B-106)."""
        state = self.states[gateway_id]
        now = wall_ms() if t_ms is None else t_ms
        if held is None:
            self.arrivals += 1
            came = self.arrivals
        else:
            came = held[2]
        judged = None
        if state.kind == "gateway" and t_ms is None and not self._link_accepted(state):
            judged = self._hold(state, packet, now)
            if judged is None:
                return   # held until the link says which board it is, or let go with a board refused
        if state.kind == "gateway" and packet.get("kind") in (protocol.TARGETS, protocol.POINTS) and not self.node_ok(gateway_id, "radar"):
            return   # a radar node nobody has certified: nothing it sends is used, or kept (boards.py)
        if held is not None:
            arrived, record, _ = held
            if record is not None and self._keeps(record):   # agreed when it came, and still: what both allow
                self._keep_packet(gateway_id, {**self._recordable(state, record), "received_unix_ms": arrived})
        elif state.kind == "gateway" and self._keeps(packet):
            self._keep_packet(gateway_id, {**self._recordable(state, packet), "received_unix_ms": now})
        if state.kind == "replay":
            packet = self._replayed(state, packet)
        cloud, frame = state.cloud, state.frame
        # the tracks packet carries the number it came with into the state, and the frame made of it carries it out:
        # let go later (tracking.own_* holds tracks for their cloud, and the next tracks let the one before go), a
        # frame was known by the packet that let it go, or by a frame number a repeated packet shared (review 23A, 24A)
        given = {**packet, "came": came} if packet.get("kind") == protocol.TARGETS else packet
        self._care_notes(state, lambda: state.packet(given, now), now)
        if state.cloud is not cloud and state.cloud:
            self._publish({"type": "points", "gateway": gateway_id, **state.cloud})
        # Not this packet's kind: with tracking.own_* on, a tracks packet waits for its points (GatewayState._own_packet),
        # so the frame is made while the last points packet is in hand
        new_frame = state.frame is not frame and state.frame
        if new_frame and state.kind == "gateway":
            self.insights.frame(self._countable(state), now, state.link_health.expected_fps, state.id)
            # by when its own tracks came; a frame that does not say is no word of the room now
            own = state.frame.get("came")
            if own is not None:
                self.frame_came[state.id] = max(self.frame_came.get(state.id, 0), own)
            if self.watch_back_pending and self._room_observed(now):
                self.watch_back_pending = False   # the first frame since watching came back on: staff hear it is
                self._spawn(self._watching_again(self.watch_cycle), "watching again")
        if new_frame and gateway_id == self.drill_gateway:
            self._drill_frame(state, now)
        if (state.kind == "gateway" and packet.get("kind") == protocol.IDENTITY and "invalid" not in packet and packet.get("serial")
                and judged != "judged"):
            if not self._identity(state, packet, now, live=t_ms is None):
                return
        if packet.get("kind") == protocol.AUDIO and "invalid" not in packet:
            self._audio(state, packet["data"])
            return
        if state.kind == "gateway" and packet.get("kind") == protocol.RADAR_STATE and "invalid" not in packet and t_ms is None:
            self._radar_state(state, packet, now)
        if state.kind == "gateway" and packet.get("kind") == protocol.CLOUD_STATE and "invalid" not in packet and t_ms is None:
            self.cloud_state[state.id] = {"allowed": packet["allowed"], "kept": packet["kept"], "t_ms": now}
            self._send_cloud_updates(state, now)
        if state.kind == "gateway" and packet.get("kind") == protocol.NODE_STATUS and "invalid" not in packet and t_ms is None:
            self._radar_frames(state, packet, now)
        if (state.kind == "gateway" and packet.get("kind") == protocol.GATEWAY_INFO and "invalid" not in packet and t_ms is None
                and not packet.get("confirmed")):
            self._keep_image(state, packet["version"], packet["build_id"])
        director = self.directors.get(gateway_id)
        if director and packet.get("kind") == protocol.LIGHT_ACK and "invalid" not in packet:
            director.acked(packet["command_seq"], packet["result"], now)
        if director and new_frame:
            director.frame(state.frame["targets"], now)
        if new_frame:
            self._publish({"type": "frame", "gateway": gateway_id, "source": state.source,
                           **state.frame, "bursts": state.wave_building})

    def _link_accepted(self, state):
        return state.id in self.identified or bool(self.waived.get(state.id))

    def accepted(self, gateway_id):
        """Whether the link's gateway was taken as this room's: asked by a link that searches, as its session ends."""
        state = self.states.get(gateway_id)
        return state is not None and self._link_accepted(state)

    def _hold(self, state, packet, now):
        """A link's packets before it has said which board it is: nothing of them is used, its version and restarts
        included, until it is known to be this room's gateway. Used before, another room's gateway found by the search
        put its version and a restart into this link's state and History before it was let go (review of 11/23,
        B-028). Returns "judged" for an IDENTITY now taken (what was held goes first), "go" when the link is taken
        without one (software before 0.3.16, or none for IDENTITY_WAIT_MS), and None for a packet held or let go."""
        kind = packet.get("kind")
        if kind == protocol.IDENTITY and "invalid" not in packet and packet.get("serial"):
            if self._identity(state, packet, now, live=True) is False:   # None is taken
                self.held.pop(state.id, None)   # another room's board: what it sent goes with it
                self.held_handshake.pop(state.id, None)
                state.info_held = False
                return None
            asked = any(p.get("kind") == protocol.GATEWAY_INFO and "invalid" not in p for _, p, *_ in self.held_handshake.get(state.id, ()))
            self._let_held_go(state)
            source = self.sources.get(state.id)
            if not asked and source is not None and (state.info_ms is None or state.info_ms < state.connected_ms):
                # its answer to the first INFO_REQUEST lost: asked once more, so the link is not left without its
                # version (review 12, B-028)
                source.send(protocol.INFO_REQUEST)
            return "judged"
        old = (kind == protocol.GATEWAY_INFO and "invalid" not in packet
               and ota.version_key(ota.short_version(packet["version"])) < IDENTITY_FROM)
        # early only on this link's word that it is too old to say: a GATEWAY_INFO from before 0.3.16. Silence is no
        # word (a modern gateway's INFO may come late): it waits IDENTITY_WAIT_MS, and is noted (review 11)
        # a room with a board of its own takes nothing until it says it is that board: taken after the wait, another
        # board's late IDENTITY came after its version and frames were this room's (review 12, B-028, B-062). Nor
        # does a link that searches: with two rooms searching, either could take a gateway that never says which it
        # is, and one too old to say was taken into a room that had another board (review of P3CB)
        bound = self.boards.slot_of(state.id) is not None
        searching = bool(getattr(self.sources.get(state.id), "searching", False))
        if old and (bound or searching):
            return self._pass_unnamed(state, now)
        if not old and (bound or searching):
            if searching and now - state.connected_ms >= IDENTITY_SEARCH_MS and state.id not in self.coming:
                # one that talks and never says who it is held a searching link for good (review of P3CC)
                return self._pass_unnamed(state, now, old=False)
            self._keep_held(state, packet, now)
            return None
        if old or now - state.connected_ms >= IDENTITY_WAIT_MS:
            self.waived[state.id] = True
            if not old:
                self._no_identity_noted(state)
            self._let_held_go(state)
            return "go"
        self._keep_held(state, packet, now)
        return None

    def _pass_unnamed(self, state, now, old=True):
        """A gateway too old to say which board it is (before 0.3.16), on a link that searches or in a room with a board
        of its own: it cannot be told from another room's, so what it sent goes and it is searched past. Only a link
        given its address, in a room with no board yet, still takes one on its word (review of P3CB)."""
        self.held.pop(state.id, None)
        self.held_handshake.pop(state.id, None)
        state.info_held = False
        source = self.sources.get(state.id)
        if source is not None and hasattr(source, "refuse"):
            if old:
                source.refuse("This gateway's software is from before 0.3.16 and does not say which board it is, so it is "
                              "not taken for this room. Update it over USB")
            else:
                source.refuse("This gateway did not say which board it is, so it was passed by", UNNAMED_AVOID_S)
        if now - self.skipped.get((state.id, "unnamed"), -SKIP_NOTE_MS) >= SKIP_NOTE_MS:
            self.skipped[(state.id, "unnamed")] = now
            self._notes(state, [("gateway.unnamed", {"old": old})], now)
        return None

    def _keep_held(self, state, packet, now):
        """Keeps a packet until the link is taken: what says which software it is apart from the frames, so 64 frames do
        not push it out (review 12), each numbered as it came, so all go back in that order: handshake first,
        a frame from between was taken for an old one (review 13, B-028)."""
        # with when it came and what of it may be written down by what is agreed now: a refusal later still holds
        # when it goes, and an agreement given while it waited is not taken back to it (review 14, B-106)
        record = self._recordable(state, packet) if self._keeps(packet) else None
        kept = (self.arrivals, packet, now, record)
        if packet.get("kind") in HANDSHAKE:
            self.held_handshake.setdefault(state.id, []).append(kept)
        else:
            self.held.setdefault(state.id, collections.deque(maxlen=HOLD_PACKETS)).append(kept)
        if packet.get("kind") == protocol.GATEWAY_INFO and "invalid" not in packet:
            state.info_held = True   # it has answered: not "version unreported" while it waits here, on any path

    def _let_held_go(self, state):
        state.info_held = False
        for came, packet, arrived, record in sorted([*self.held_handshake.pop(state.id, ()), *self.held.pop(state.id, ())],
                                                    key=lambda kept: kept[0]):
            self._packet(state.id, packet, None, held=(arrived, record, came))

    def _keep_packet(self, gateway_id, record):
        """Handed to the recorder, which writes it on its own thread once the Hub runs: whatever recording meets, the
        packet goes on to the care rules (review P3B: a failure there kept a frame from them)."""
        try:
            self.recorder.submit(gateway_id, record)
        except Exception as exc:
            print(f"hub: a packet could not be recorded: {exc!r}", file=sys.stderr, flush=True)

    def _identity(self, state, packet, now, live=True):
        """Which board this gateway is and which nodes it has: each is named, a new node joins a gateway that has none of
        its kind, and the gateway is told which nodes are its own (boards.py). False when a link that searches has found
        another room's gateway, or one this link does not know while it has its own: it is let go and searched past."""
        board, notes = self.boards.gateway_report(packet["serial"], packet["nodes"], now)
        source = self.sources.get(state.id)
        # a link with its address set is let go too: after DHCP gave the address to another board, that board's data was
        # kept as this room's, with no word (review of 11/23, B-062)
        if live and not self.boards.claim(state.id, board["id"]) and source is not None and hasattr(source, "refuse"):
            own = self.boards.boards.get(self.boards.slot_of(state.id))
            where = "" if getattr(source, "searching", False) else f" at {getattr(source, 'host', '')}"
            reason = (f"{board['name']}{where} is not this room's gateway" + (f": {own['name']} is" if own else "") +
                      ". To use it here, forget the other under Devices, Boards")
            if board.get("slot") in (None, state.id) and own is None and self.boards.being_set_up(board["id"]):
                # held for a change over USB just now, not another room's: looked for again soon (review of P3CG)
                source.refuse(f"{board['name']} is being set up over USB just now", UNNAMED_AVOID_S)
                self._notes(state, notes, now)
                return False
            source.refuse(reason)
            if now - self.skipped.get((state.id, board["id"]), -SKIP_NOTE_MS) >= SKIP_NOTE_MS:
                self.skipped[(state.id, board["id"])] = now
                notes.append(("gateway.skipped", {"name": board["name"], "own": own and own["name"]}))
            self._notes(state, notes, now)
            return False
        if packet.get("ble") or self.gateway_boards.get(state.id) != board["id"]:
            # its own Bluetooth address, from 0.3.21; one sent before its Bluetooth started says none yet
            self.gateway_ble[state.id] = packet.get("ble")
        self.gateway_boards[state.id] = board["id"]
        if live:
            self.identified[state.id] = board["id"]
            state.board = board["id"]
        self.gateway_nodes[state.id] = packet["nodes"]
        self._notes(state, notes, now)
        source = self.sources.get(state.id)
        if source is not None:
            for payload in self.boards.binds_due(state.id, board["id"], now):
                source.send(protocol.BIND, payload)
        if live:
            self._send_radar_power(state, now)
            self._send_cloud_updates(state, now)

    def node_ok(self, gateway_id, kind):
        """Whether what this gateway's node of this kind sends may be used, and it may be sent anything: it is certified
        for this gateway, or none is connected. A gateway from before 0.3.16 says nothing of its nodes, and its are used."""
        nodes = self.gateway_nodes.get(gateway_id)
        if nodes is None:
            return self._no_identity_coming(gateway_id)
        found = nodes.get(kind)
        return found is None or self.boards.certified(self.gateway_boards.get(gateway_id), kind, found["address"])

    def _no_identity_coming(self, gateway_id):
        """With no IDENTITY yet on this link, whether its nodes may be used: a gateway whose software says nothing of them
        (before 0.3.16, or one that never says its version), or one that has not said for IDENTITY_WAIT_MS. Until then
        what they send waits: taken as certified, the first frames of every link were used whatever node sent them
        (B-154). Never for good, which would leave the room unwatched."""
        state = self.states.get(gateway_id)
        if state is None or state.kind != "gateway":
            return True
        # only what this link has said: the last link's version let the next board's first frames through (review
        # 10, B-154)
        this_link = state.info_ms is not None and state.info_ms >= state.connected_ms
        if this_link and state.version is not None and ota.version_key(ota.short_version(state.version)) < IDENTITY_FROM:
            return True
        if wall_ms() - state.connected_ms < IDENTITY_WAIT_MS:
            return False
        self._no_identity_noted(state)
        return True

    def _no_identity_noted(self, state):
        """Used, so the room is not left unwatched, but said once a link: these nodes are not known to be certified."""
        if not self.unidentified.get(state.id):
            self.unidentified[state.id] = True
            self._notes(state, [("gateway.identity_missing", {"after_s": IDENTITY_WAIT_MS // 1000})], wall_ms())

    def board_names(self, gateway_id):
        """This gateway's board and the nodes it has, by name and whether each is certified, for the page."""
        board = self.boards.boards.get(self.gateway_boards.get(gateway_id))
        nodes = self.gateway_nodes.get(gateway_id) or {}
        return {"board": board and {"id": board["id"], "name": board["name"]},
                "nodes": {kind: found and {"id": f"{kind}:{found['address']}", "name": self.boards.name_of(kind, found["address"]),
                                           "certified": self.boards.certified(board and board["id"], kind, found["address"])}
                          for kind, found in nodes.items()}}

    def _keep_image(self, state, version, build_id):
        """A gateway on trial software has told the Hub its version and build over a working session: it is told to keep
        that build if it is the very one this Hub sent it, or, with no update of this gateway under way, one of this
        computer's builds this Hub would install, known by its build id. Only once the link has said which board it is:
        an INFO came before the IDENTITY. Software the Hub does not know, has withdrawn, or knows only by its version is
        not kept, and the gateway goes back to what it ran before (review 8, B-057). ota.same_build is the test
        the update's own success uses."""
        source = self.sources.get(state.id)
        if source is None or self.identified.get(state.id) is None:
            return   # asked again every INFO_PERIOD_S while on trial (wants_info), after its IDENTITY
        target = self.update_target
        if target is not None and target[0] == state.id and target[2] is not None and self.identified.get(state.id) != target[2]:
            # another board on this link than the last update's: nothing of it is kept, during that update or after it
            # failed for answering in its place (reviews 9 and 10)
            return
        if target is not None and target[0] == state.id and self.updater.busy:
            candidates = [target[1]]
        else:
            candidates = [image for image in self.images(state.id) if not image["problem"]]
        trusted = any(image.get("build_id") and ota.same_build(image, version, build_id) for image in candidates)
        if not trusted:
            if self.kept_refused.get(state.id) != (version, build_id):
                self.kept_refused[state.id] = (version, build_id)
                print(f"hub: {state.id} runs {version} (build {build_id}) on trial, which is not the build sent or one of this "
                      f"computer's; not kept", file=sys.stderr, flush=True)
            return
        source.send(protocol.KEEP_IMAGE, protocol.encode_keep_image(version, build_id))

    def _radar_state(self, state, packet, now):
        """The gateway says what its radar switch is and whether the radar is measuring (0.3.21 on, B-040)."""
        self.radar_power[state.id] = {"wanted": packet["wanted"], "measuring": packet["measuring"], "t_ms": now}
        self._send_radar_power(state, now)

    def _send_cloud_updates(self, state, now, force=False):
        """The gateway hears whether Memfault may install a newer release by itself: once per session (its IDENTITY),
        whenever its CLOUD_STATE says otherwise, and on each switch, as the radar's switch is (B-058; the user, 11/25).
        A gateway before 0.3.22 never answers, and its Memfault checks go on as they did."""
        source = self.sources.get(state.id)
        if source is None or state.kind != "gateway":
            return
        wanted = bool(self.settings["cloud_updates"])
        known = self.cloud_state.get(state.id)
        last = self.cloud_sent.get(state.id)
        if not force:
            # as asked and kept in its flash: done. As asked but not kept yet, it would come back otherwise after a
            # restart: told again after RADAR_RESEND_MS, which has it try to keep it again (review of P3AS)
            if known is not None and known["allowed"] == wanted and known["kept"]:
                return
            if last is not None and last[0] == wanted:
                answered = known is not None and known["kept"] and known["t_ms"] > last[1] + RADAR_ACK_MS
                if not answered and now - last[1] < RADAR_RESEND_MS:
                    return
        if source.send(protocol.CLOUD_UPDATES, protocol.encode_cloud_updates(wanted)):
            self.cloud_sent[state.id] = (wanted, now)

    def cloud_updates(self, gateway_id):
        """For the page: whether this gateway's Memfault may install releases itself and whether that is kept in its
        flash, as it last said; None before it says (before 0.3.22 it never does)."""
        known = self.cloud_state.get(gateway_id)
        return None if known is None else {"allowed": known["allowed"], "kept": known["kept"]}

    def radar_wanted(self):
        """Whether the radar should be measuring: S²I switched on and sensing not paused (B-040)."""
        return not sensing_off(self.settings)

    def _send_radar_power(self, state, now, force=False):
        """The gateway hears the switch: once per session (its IDENTITY), whenever its RADAR_STATE says otherwise, and on
        each switch. A gateway before 0.3.21 never answers; it is told again at most every RADAR_RESEND_MS, and the page
        says its radar is still running (B-040)."""
        source = self.sources.get(state.id)
        if source is None or state.kind != "gateway":
            return
        wanted = self.radar_wanted()
        known = self.radar_power.get(state.id)
        last = self.radar_sent.get(state.id)
        if not force:
            if known is not None and known["wanted"] == wanted:
                return
            if last is not None and last[0] == wanted:
                # asked already: a gateway that has answered since and still says otherwise has restarted, and is told
                # at once; one yet to answer, or that never does, is told again after RADAR_RESEND_MS
                answered = known is not None and known["t_ms"] > last[1] + RADAR_ACK_MS
                if not answered and now - last[1] < RADAR_RESEND_MS:
                    return
        if source.send(protocol.RADAR_POWER, protocol.encode_radar_power(wanted)):
            # only a switch that went counts: one the link refused is tried again at the next chance (review of 9067454)
            self.radar_sent[state.id] = (wanted, now)

    def _radar_frames(self, state, packet, now):
        """What the radar node says of its radar, once a second: its own control thread's state, which is "idle" only once
        the radar's stream has gone quiet, is what says the radar has stopped. Not the gateway's letting go of its
        targets, nor a frame count standing still, which a broken line does too (reviews of 9067454 and
        1196308, B-040)."""
        seen = self.radar_counts.setdefault(state.id, collections.deque(maxlen=12))
        seen.append((now, packet.get("node_boot_id"), packet.get("radar_state")))

    def radar_running(self, gateway_id):
        """What the page may say of this gateway's radar while S²I is off or sensing paused: "stopped" only once its radar
        node has said "idle" since then; "stopping" until RADAR_STOP_WAIT_MS has passed, "running" after; "unconfirmed"
        from a radar node too old to say; "unknown" with no word from it. On: "measuring"."""
        if self.radar_wanted():
            return "measuring"
        now = wall_ms()
        said = [c for c in self.radar_counts.get(gateway_id, ()) if c[0] >= self.radar_off_ms + RADAR_SETTLE_MS]
        if not said or now - said[-1][0] > RADAR_STATUS_STALE_MS:
            return "unknown"
        radar = said[-1][2]
        if radar is None or radar == "unknown":
            # too old to say, or a radar node that has not yet seen its radar stop (review 8, B-040)
            return "unconfirmed"
        if radar == "idle":
            return "stopped"
        return "stopping" if now - self.radar_off_ms < RADAR_STOP_WAIT_MS else "running"

    def _push_binds(self):
        """Every gateway hears its bindings now: a certificate given or taken changes what the others may take too."""
        now = wall_ms()
        for state_id, gateway in self.gateway_boards.items():
            source = self.sources.get(state_id)
            if source is not None and gateway in self.boards.boards:
                for payload in self.boards.binds_due(state_id, gateway, now, force=True):
                    source.send(protocol.BIND, payload)

    def _note_boards(self, notes):
        state = next((s for s in self.states.values() if s.kind == "gateway"), None)
        if state is not None:
            self._notes(state, notes, wall_ms())

    def certify_board(self, wanted, gateway=None):
        """Certify a node for a gateway: by default the gateway that has it now. Raises KeyError or ValueError."""
        board = self.boards.boards[wanted]
        if gateway is None:
            gateway = next((self.gateway_boards.get(state_id) for state_id, nodes in self.gateway_nodes.items()
                            if (nodes.get(board["kind"]) or {}).get("address") == board["key"]), None)
        if gateway is None:
            raise ValueError("No gateway has it now. Certify it while its gateway is connected and has it")
        self.boards.certify(wanted, gateway, wall_ms())
        self._push_binds()
        self._note_boards([("board.certified", {"board": wanted, "name": board["name"], "gateway": self.boards.boards[gateway]["name"]})])
        return board

    def uncertify_board(self, wanted):
        board = self.boards.uncertify(wanted, wall_ms())
        self._push_binds()
        self._note_boards([("board.uncertified", {"board": wanted, "name": board["name"]})])
        return board

    def look_for(self, gateway, kind):
        """Add a radar or light node: the gateway looks for a new one for a while (boards.py)."""
        self.boards.look(gateway, kind, wall_ms())
        self._push_binds()
        self._note_boards([("board.looking", {"gateway": self.boards.boards[gateway]["name"], "kind": kind})])

    def _speaker_name(self):
        """The name of the speaker node of the room the assistant serves."""
        room = self.voice.gateway() if self.voice else next((s.id for s in self.states.values() if s.kind == "gateway"), None)
        found = (self.gateway_nodes.get(room) or {}).get("speaker")
        return self.boards.name_of("speaker", found["address"]) if found else None

    def rename_board(self, wanted, name):
        board = self.boards.rename(wanted, name)
        for state in self.states.values():
            if state.kind == "gateway":
                self._notes(state, [("board.renamed", {"board": wanted, "name": board["name"]})], wall_ms())
                break
        return board

    def forget_board(self, wanted):
        board = self.boards.forget(wanted)
        for state_id, gateway in list(self.gateway_boards.items()):
            if gateway == wanted:
                del self.gateway_boards[state_id]
                self.gateway_ble.pop(state_id, None)
        self._push_binds()
        for state in self.states.values():
            if state.kind == "gateway":
                self._notes(state, [("board.forgotten", {"board": wanted, "name": board["name"]})], wall_ms())
                break
        return board

    def _audio(self, state, data):
        """A frame from the speaker node, for the assistant if this is its room and the node is certified. Never kept:
        what the microphone hears is not recorded."""
        link = getattr(self.voice, "link", None) if self.voice else None
        if (state.kind == "gateway" and hasattr(link, "feed") and link.room() == state.id
                and self.node_ok(state.id, "speaker")):
            # whose microphone: this room, this connection of its gateway, its speaker node; another is begun anew
            # (review 15, B-103)
            speaker = (self.gateway_nodes.get(state.id) or {}).get("speaker")
            link.feed(data, (state.id, state.connected_ms, speaker and speaker.get("address")))

    def _keeps(self, packet):
        if packet.get("kind") == protocol.AUDIO:
            return False
        privacy = self.settings["privacy"]
        return privacy["record"] and not (sensing_off(self.settings) and packet.get("kind") in (protocol.TARGETS, protocol.POINTS))

    def _recordable(self, state, packet):
        """What is written down of a packet: nothing of anyone in an area whose watching nobody has agreed to (the bed
        without nights agreed, the bathroom without visits). Recorded raw, they were kept 90 days and shown on replay,
        against SEC-06 (review of 11/23, B-106). Records keep the radar's own numbers; the areas are the room's."""
        kind = packet.get("kind")
        if kind not in (protocol.TARGETS, protocol.POINTS):
            return packet
        private = [zone for zone in state.zones.zones if not self._agreed(zone.get("kind"))]
        packet = {**packet, KEPT_PRIVATE: 1}   # so that its replay knows it was kept to what was agreed (B-157)
        if not private:
            return packet
        radar = state.radar_pose

        def inside(x_mm, y_mm):
            return any(contains(zone, x_mm / 1000, y_mm / 1000) for zone in private)
        if kind == protocol.POINTS:
            points = [point for point in packet.get("points") or () if not inside(*placed_point(point, radar)[:2])]
            return {**packet, "points": points}
        targets, gone = [], set()
        for target in packet.get("targets") or ():
            where = placed(target, radar)
            if inside(where["x_mm"], where["y_mm"]):
                gone.add(target.get("id"))
            else:
                targets.append(target)
        if not gone:
            return packet
        kept = {**packet, "targets": targets}
        if packet.get("motions") is not None:
            kept["motions"] = [m for m in packet["motions"] if m.get("track") not in gone]
        if packet.get("motion") is not None and packet["motion"].get("track") in gone:
            kept["motion"] = kept["motions"][0] if kept.get("motions") else None
        return kept

    def on_address(self, gateway_id, address):
        self.states[gateway_id].address = address

    def wants_info(self, gateway_id):
        state = self.states[gateway_id]
        # asked again until the link says which board it is: the gateway sends its IDENTITY with every answer, so one
        # lost, or late behind a status, does not keep the room waiting a period or more (review of P3CD). Only one that
        # has answered: an image that does not know the request is asked once, as before, each costing it a rejection
        if state.kind == "gateway" and not self._link_accepted(state):
            # nor, until it does, by what the last link said: its version asked a BOOT_KEY again of a board that
            # had not answered on this one (review of P3CE)
            return bool(state.info_held)
        return state.wants_info()

    def identity_coming(self, gateway_id, coming=True):
        """The link has an IDENTITY in the read in hand: it is not passed by for want of one, however the packets ahead
        of it in that read fall on the wait (review of P3CE). Said again with False once that read is done: kept on,
        an IDENTITY that failed kept every later read from the wait (review of P3CF)."""
        (self.coming.add if coming else self.coming.discard)(gateway_id)

    def _replayed(self, state, packet):
        """What a replay shows of a recorded packet. A recording written by this Hub kept nobody in an area not agreed
        to (its lines say KEPT_PRIVATE): shown as the room's areas and what is agreed now allow, as one made now would
        be. One written raw, by a Hub before that (all of them until 4a2e354, and every Hub run from before it), was
        made with areas this Hub cannot know: those drawn then, since moved or taken away, or a radar placed
        elsewhere. Kept to the room's areas now, someone in a bed taken away since was shown (review of P3K); kept to a
        layout named for it, the radar's place and any change to the room meanwhile still were not that recording's
        (review of P3L). Its people and points are left out, unless nothing is withheld now (beds and bathrooms both
        agreed to). The file is left as it is: the models are trained on it (the user, 11/24, B-157: "早期录像可以过滤……
        但是要保证剩下来的可以成功的训练我们的模型"). The room live is never filtered."""
        if packet.get("kind") not in (protocol.TARGETS, protocol.POINTS):
            return packet
        if packet.get(KEPT_PRIVATE) or (self._agreed("bed") and self._agreed("bathroom")):
            return self._recordable(state, packet)
        self.replay_hidden = True
        if packet["kind"] == protocol.POINTS:
            return {**packet, "points": []}
        hidden = {**packet, "targets": []}
        if packet.get("motions") is not None:
            hidden["motions"] = []
        if packet.get("motion") is not None:
            hidden["motion"] = None
        return hidden

    def _agreed(self, kind):
        """Whether someone has agreed to this kind of area being watched. Bathroom visits and sleep are theirs."""
        routines = self.settings["routines"]
        return {"bathroom": routines["bathroom_on"], "bed": routines["night_on"]}.get(kind, True)

    def _kept(self, state, kind, detail):
        if state.kind != "gateway":
            return True
        if kind == "service.light":
            return self._agreed("bed")
        if kind.startswith("zone."):
            return self._agreed(detail.get("kind"))
        return kind != "posture.changed" or "lie" not in (detail["posture"], detail["was"]) or self._agreed("bed")

    def _countable(self, state):
        private = [zone for zone in state.zones.zones if not self._agreed(zone["kind"])]
        return [target for target in state.frame["targets"] if not any(contains(zone, target["x_mm"] / 1000, target["y_mm"] / 1000) for zone in private)]

    def _written(self, state, kind, detail):
        """A wave is worth keeping wherever it was, but not where that was if that is private."""
        private = state.kind == "gateway" and kind == "gesture.wave" and not self._agreed(detail.get("kind"))
        return {**detail, "zone": None, "name": None, "kind": None} if private else detail

    def _notes(self, state, notes, now):
        """What each note sets going. Telling staff comes first, and every step is on its own: the light, the timeline or
        the day's insights failing (a full disk at midnight) skipped the rest of the batch, and staff were never told of an
        alert, nor told again (review of 11/23, B-009)."""
        director = self.directors.get(state.id)
        fine_told = []   # whether each alarm "I'm fine" ended was the rehearsal's: staff are told once, after the batch
        for kind, detail in notes:
            if kind == "care.cleared" and detail.get("alert") is None:
                # the end of a concern an alert was sent for says which alert it ended: looked at, a later fall's had
                # none (review of P3AI)
                ended = (self.alert_of.get(state.id) or {}).pop(self._alert_key(detail), None)
                if ended is not None:
                    detail = {**detail, "alert": ended}
                    self._rebind(state, ended)
            rehearsal = kind.startswith("care.") and self._judge_rehearsal(state, kind, detail, now)
            calling = kind == "care.called_again" and self._call_again_due(state.id, now)
            raised = None
            if calling and state.kind == "gateway" and not self._real_open(state):
                # told again with no real alarm open, it is the room's real alarm (_raise_call): so said where it is
                # kept, with its own alert id, History's Alerts make it a row of its own that only its answer ends
                # (reviews of P3AG, P3AH: a later call's rule switched off ended it; its answer said a later fall's id)
                raised = self._raise_call(state, now)
                detail = {**detail, "raised": True, "alert": raised}
                self.help_raised[state.id] = raised
            elif calling and self._real_open(state):
                # told again under the room's real alarm open (_send_spoken): so said where it is kept, counted to
                # that alarm's row (review of P3AI)
                detail = {**detail, "alert": (self.alert_states.get(state.id) or {}).get("id")}
            if kind == "care.alert" and state.kind != "replay":
                told = self.told.get(state.id)
                if told is None:
                    told = self.told[state.id] = {"since_ms": now, "last_ms": now, "times": 0}
                elif not rehearsal:
                    # a rehearsal's alarm does not put off the reminder of one already open: after a real call for
                    # help, it put it off by minutes (review of P3AA)
                    told["last_ms"] = now
                told["times"] += 1
            steps = []
            if kind == "care.alert":
                steps.append(("staff", self._send_alert, state, detail, rehearsal))
                if detail.get("watch_id") is not None:
                    sent = self.alerted.setdefault(state.id, {})
                    if sent.get(owner_key(detail)) != "real":   # never back from real (review of P3Z)
                        sent[owner_key(detail)] = "rehearsal" if rehearsal else "real"
                    if not rehearsal and detail.get("lineage") is not None:
                        self.made_real.setdefault(state.id, set()).add((detail["lineage"], detail.get("began_ms")))
            if kind in ("care.check", "care.alert") and not rehearsal:
                # a rehearsal is no real check-in or alert for Memfault's counts (B-038)
                steps.append(("care event", self._send_care_event, state, kind, detail))
            if kind in ("routine.raised", "routine.housekeeping"):
                steps.append(("routine", self._send_routine, state, kind, detail))
            if kind == "care.waved":
                steps.append(("wave", self._send_wave, state))
            if kind == "care.cleared" and detail.get("reason") == "said_fine" and detail.get("alert") is not None:
                # staff were told, and the person said out loud they are fine, which ended the alarm (_end_concerns)
                fine_told.append(rehearsal)
            if calling:
                steps.append(("spoken", self._send_spoken, state, "They are still calling for help.", True, now, raised))
            if self.voice and kind.startswith("care."):
                steps.append(("voice", self.voice.care, state.id, kind, detail, now))
            if director:
                steps.append(("light", director.note, kind, detail, now))
            if self._kept(state, kind, detail):
                steps.append(("timeline", self._record, state, kind, detail, now))
            if state.kind == "gateway" and not rehearsal:   # nor for the day's counts
                steps.append(("insights", self.insights.event, kind, now, detail))
            if kind == "gesture.wave" and self.drill and self.drill.running and state.id == self.drill_gateway:
                steps.append(("drill", self.drill.wave, now))
            if kind.startswith("care.") and self.drill and self.drill.kind in ("fall", "full") and state.id == self.drill_gateway:
                steps.append(("drill", self.drill.care, kind, now))
            for part, work, *args in steps:
                self._guarded(f"{kind} ({part})", work, *args)
        if fine_told:
            # once for all the alarms "I'm fine" ended, as a rehearsal's only if every one of them was: the first one's
            # kind decided it, and a real alarm ended beside a rehearsal's was told of as the rehearsal (review of P3CO)
            self._guarded("care.cleared (staff)", self._send_fine, state, all(fine_told))

    def _call_again_due(self, gateway_id, now):
        """Whether staff are told again that someone is still calling: at most once every CALLED_AGAIN_EVERY_MS for a
        room. Every call heard is still noted and counted; told each time, a television talking on sent staff a message
        a sentence (review of 11/23, B-068)."""
        last = self.called_again_told.get(gateway_id)
        if last is not None and 0 <= now - last < CALLED_AGAIN_EVERY_MS:
            return False
        self.called_again_told[gateway_id] = now
        return True

    def _rehearsing(self, state):
        """A rehearsal of a fall (a Fall, Full or Posture drill) running in this room. What it raises is told to staff as
        a rehearsal, not urgent, and counted nowhere: it went out as a real alert, to Memfault and Home Assistant as
        one too (review of 11/23, B-038)."""
        return bool(self.drill and self.drill.running and state.id == self.drill_gateway and self.drill.kind in REHEARSALS)

    def _judge_rehearsal(self, state, kind, detail, now):
        """Whether this care note is of a concern the rehearsal itself raised. That is decided when the concern is first
        raised (a check-in or an alert), kept while it is open, its reminders after the rehearsal included, and dropped
        when it ends, so the next concern of the same track is judged afresh. A call for help out loud makes it real from
        then on. Told by the room, a real call for help during a rehearsal went out as a rehearsal (review 8);
        judged by the time and the head count alone, someone out of view, or a track cleared and back, was too (review
        9, B-038)."""
        owners = self.concern_owner.setdefault(state.id, {})
        key = owner_key(detail)
        if kind == "care.adopted" and key not in owners:   # a new track carries the concern on, and its owner
            was = concern_key({**detail, "track": detail.get("was")})
            if was in owners:
                owners[key] = owners.pop(was)
            elif (isinstance(detail.get("track"), int) and detail["track"] < 0 and detail.get("was") is not None
                  and self._theirs({**detail, "track": detail["was"]}) and self._rehearsing(state)):
                # the person rehearsing's concern moved to a key no track has (the radar's numbers started again, or
                # its track jumped off) before anything was asked of them: after it, nothing says whose it was, so it
                # is decided now, by their own track. Left to its first question, after the rehearsal had stopped, it
                # went to staff as real (review of P3O). A call for help out loud still makes it real. By when it
                # began (began_ms), not when it moved: someone down before the rehearsal began is real (review of P3P);
                # not saying when, it is real too.
                owners[key] = detail.get("began_ms") is not None and self._rehearsals_own(
                    state, {**detail, "track": detail["was"]}, now, intact=self.drill_intact_before)
        if (kind == "care.adopted" and detail.get("was") is not None and self._theirs({**detail, "track": detail["was"]})
                and state.id == self.drill_gateway and self._rehearsing(state)):
            # the person rehearsing, under the track the care watch gave them: in this room and this rehearsal only,
            # another room's track of the same number was taken for them (review 12, B-038)
            self.drill_person = detail.get("track")
        if (detail.get("voice") == "help" and kind not in ("care.cleared", "care.unknown")) or kind == "care.called_again":
            # a call for help out loud: everyone in this room being asked after or told of, or down, is real from now on
            # to the end of their concern; it said nothing of whom. Told again, the rehearsal's alarm stayed the
            # rehearsal's, and its reminder went out as one (review of P3Z). Not its end: ended by "I'm fine", it was
            # opened again, and the page stayed in the alarm (review of P3CO)
            self._make_real(state)
            self.help_open.add(state.id)
            owners[key] = False
        mark = (detail.get("lineage"), detail.get("began_ms"))
        if mark[0] is not None and mark in self.made_real.get(state.id, ()):
            # made real once, real to its end: looked at, still down and asked about again, it went out as the
            # rehearsal's (review of P3Z)
            owners[key] = False
        if key not in owners and kind in ("care.check", "care.alert"):
            owners[key] = self._rehearsals_own(state, detail, now)
        owned = owners.get(key, False)
        if kind in ("care.cleared", "care.unknown"):
            owners.pop(key, None)
        if kind == "care.cleared" and detail.get("reason") in ("acknowledged", "said_fine"):
            # someone looked, or said out loud they are fine: a call for help is answered. A rule switched off is not:
            # the night rule off ended it, and the fall after went out as the rehearsal's (review of P3AC)
            self.help_open.discard(state.id)
            self.help_raised.pop(state.id, None)
        return owned

    def _room_real(self, state, detail):
        """Whether another concern open in this room now is real (its own alarm or question not the rehearsal's): then a
        new one is too. With a real alarm open and its person out of view, the next fall went out as the rehearsal's
        (review of P3AB)."""
        owners = self.concern_owner.get(state.id) or {}
        mine = owner_key(detail)
        for key in state.open_concerns():
            theirs = self._owner_of(state, key)
            if theirs != mine and owners.get(theirs) is not True:
                return True
        return False

    def _make_real(self, state):
        """Every concern in this room now, asked about, told of, or someone down, real to its end (made_real)."""
        real = self.made_real.setdefault(state.id, set())
        owners = self.concern_owner.setdefault(state.id, {})
        for watch in state.care.watches.values():
            if watch.stage != OK or state.care._down(watch):
                real.add((watch.lineage, watch.began_ms))
                for one in (watch.id, *watch.was):
                    owners[owner_key({"watch_id": one, "began_ms": watch.began_ms})] = False

    def _rehearsals_own(self, state, detail, now, intact=None):
        """A concern just raised is the rehearsal's only when a rehearsal of a fall runs in this room, the concern began
        after it did, it is where the person rehearsing is (within drills.FALL_NEAR_M of where they stood, as the Fall
        drill finds them, or of where the only person in view was as the rehearsal began), and nobody else is in view
        there. Anyone alone in view was taken for them, wherever they fell (review 10, B-038). No place to go by
        (nobody, or more than one, in view as it began; a bed or sofa concern, which has no place): real."""
        if not self._rehearsing(state):
            return False
        if getattr(state.care, "called_ms", None) is not None or state.id in self.help_open:
            # a call for help out loud, of whatever kind (nobody of concern then, someone's concern, told again), and
            # nobody has said they looked: whoever goes down after is real. Standing, they asked for help, then fell,
            # and it went out as the rehearsal's (reviews of P3AA, P3AB)
            return False
        if self._room_real(state, detail):
            return False
        # only while the room has shown nobody but them since it began, and never stopped showing: whoever is found
        # after may be anyone (review of P3V). A concern moved as new numbers came goes by how it was before them
        if not (not self.drill_broken if intact is None else intact):
            return False
        # when the concern began, which someone looking, or a wave from the floor, never moves: by how long until the
        # next question, someone looked at and still down was taken for the rehearsal begun after (review of P3Q).
        # Later than now, it says nothing to go by: real
        began = detail.get("began_ms")
        if began is None:
            began = now - 1000 * (detail.get("still_s") or 0)
        if began > now or began < getattr(self.drill, "started_ms", now + 1):
            return False
        # the very person: the one alone in view as it began, by their track. Someone else near the mat after they
        # left, or a new track where theirs was lost, is not known to be them (review 11)
        if not self._theirs(detail):
            return False
        spot = self._rehearsal_spot()
        x, y = detail.get("x"), detail.get("y")
        if spot is None or not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            return False
        if math.dist((x, y), spot) > drills.FALL_NEAR_M:
            return False
        seen = ((state.frame or {}).get("targets")) or ()
        there = [t for t in seen if math.dist((t.get("x_mm", 0) / 1000, t.get("y_mm", 0) / 1000), spot) <= drills.FALL_NEAR_M]
        return len(there) <= 1 and len(seen) <= 1

    def _care_notes(self, state, notes_of, now):
        """A room's notes from a packet or a tick, judged with what the room shows now: whether the rehearsal still has
        only its person in view (_drill_seen), and whether an alarm sent as the rehearsal's is still known to be theirs
        (_whose_lost)."""
        before = not self.drill_broken
        renumbers = state.care.renumbers
        notes = notes_of()
        # a concern moved as new numbers came is judged as the room was before them: their changing who a watch is
        # about is no break. Frames that stopped, or someone else, seen in this same batch are (review of P3W: by
        # which of a packet and a tick saw the frames stop first, the rehearsal kept it or not)
        self.drill_intact_before = before and not self._drill_seen(state, state.care.renumbers != renumbers)
        self._notes(state, notes, now)
        self._whose_lost(state, now)

    def _drill_seen(self, state, renumbered=False):
        """While a rehearsal runs: anyone in view not the person rehearsing (by who their watch is about), or the frames
        stopped since it began, and nothing new is its own from then on (review of P3V: found in a frame beside someone,
        after someone else was seen, or after the frames stopped, someone else's fall went out as the rehearsal's). So
        do DRILL_OTHER_FRAMES frames with more than one track, ours or the radar's own inside the walls, however the
        people filter took them and whatever numbers they had (reviews of P3W, P3X); a single frame's reflection does
        not. Returns whether this batch showed the frames stopping or someone else, as against only a watch now about
        whoever it was before new numbers, which they bring by themselves."""
        if self.drill_broken or not self._rehearsing(state):
            return False
        care = state.care
        hard = ((self.drill_gaps is not None and care.gaps != self.drill_gaps)
                or (self.drill_crowd is not None and care.crowd_frames - self.drill_crowd >= DRILL_OTHER_FRAMES))
        for target in ((state.frame or {}).get("targets")) or ():
            watch = care.watches.get(target.get("id"))
            person = None if watch is None else watch.person
            if person == self.drill_who:
                continue
            if (person is None and renumbered) or (person is not None and care.renamed.get(person) == self.drill_who):
                # new numbers in this very batch moved the frame's track's watch off, or a watch now about whoever it
                # was before them: nothing new is theirs, what was stays. Someone in view with no watch otherwise is
                # nobody known (review of P3Y)
                self.drill_broken = True
                continue
            hard = True
        if hard:
            self.drill_broken = True
        return hard

    def _whose_lost(self, state, now):
        """An alarm sent as the rehearsal's whose watch was found again as nobody known (care._found): staff are told now,
        as a real one, once, on its own timing. It waited for the next reminder, minutes on (review of P3V). By what was
        sent (alerted): once a real alarm has gone, under any id it had, it is not sent again (review of P3W: each new id
        sent another); asked about as the rehearsal's and alerted as real, it was (review of P3Y)."""
        owners = self.concern_owner.setdefault(state.id, {})
        sent = self.alerted.get(state.id) or {}
        again = []
        for track, watch in list(state.care.watches.items()):
            if watch.stage != ALERT or not watch.was:
                continue
            keys = [owner_key({"watch_id": one, "began_ms": watch.began_ms}) for one in (watch.id, *watch.was)]
            how = {sent.get(key) for key in keys}
            if "real" in how or "rehearsal" not in how:
                continue
            for key in keys:
                owners[key] = False
            self.alerted.setdefault(state.id, {})[keys[0]] = "real"   # as _notes keeps it too, whatever comes of sending
            again.append(("care.alert", {**state.care._detail(track, watch),
                                         "still_s": round((now - watch.still_ms) / 1000), "again": "who"}))
        if again:
            self._notes(state, again, now)

    def _theirs(self, detail):
        """Whether a care note is of the person rehearsing: by who its watch is about, which their track found again
        (renumbered, lost and back) carries on without a word (review of P3R), and which someone else given their old
        track number does not have: by the number, a real fall went to staff as the rehearsal's (review of P3S). Nobody
        known as the rehearsal began (care was off, so no watch), nothing that says who is theirs: by the number then, it
        was too (review of P3T). By their track only for a note that does not say who at all."""
        if detail.get("person") is not None:
            return self.drill_who is not None and detail["person"] == self.drill_who
        return self.drill_person is not None and detail.get("track") == self.drill_person

    def _rehearsal_spot(self):
        """Where the person rehearsing is: where the Fall drill saw them stand, else where they were as it began."""
        found = getattr(self.drill, "_spot", None)
        spot = found() if callable(found) else None
        return spot if spot is not None else getattr(self, "drill_spot", None)

    def _only_rehearsal_alerts(self, state):
        """Whether every alert open in this room now is a rehearsal's: what Home Assistant and the reminders go by. Any
        real one open makes the room's real, and one that has ended counts no more (review 9, B-038)."""
        owners = self.concern_owner.get(state.id) or {}
        alerts = [key for key, stage in state.open_concerns().items() if stage == "alert"]
        return bool(alerts) and all(owners.get(self._owner_of(state, key)) for key in alerts)

    @staticmethod
    def _owner_of(state, key):
        """The owner_key of a concern open now (state.open_concerns' key): a care watch's by the watch."""
        rule, track, zone = key
        watch = state.care.watches.get(track) if rule is None and track is not None else None
        return owner_key({"watch_id": watch.id, "began_ms": watch.began_ms}) if watch is not None else key

    def _forget_owners(self, state):
        """With no concern open and no rehearsal running, whose each concern was is over."""
        if (state.id in self.concern_owner and not self._rehearsing(state) and not state.open_concerns()
                and not any(state.care._down(watch) for watch in state.care.watches.values())):
            # kept while someone down has yet to be asked about: whose it is was decided for them (_judge_rehearsal)
            del self.concern_owner[state.id]
            self.alerted.pop(state.id, None)
            self.made_real.pop(state.id, None)

    def _record(self, state, kind, detail, now):
        entry = self.timeline.add(state.id, kind, self._written(state, kind, detail), now, persist=state.kind == "gateway")
        self._publish({"type": "timeline", "entry": entry})

    def _send_alert(self, state, detail, rehearsal=False):
        """Replays never call anyone. Practice says so in the message, so nobody runs to an empty room. rehearsal: this
        alert is of a concern the rehearsal raised (_judge_rehearsal)."""
        practice = state.kind == "simulator"
        notify_set = bool(self.settings["notify"]["ntfy_url"] or self.settings["notify"]["webhook_url"])
        if state.kind == "replay" or (practice and not self.settings["notify"]["practice"]):
            alert = self._alert_state(state.id, "none")
            if state.id in self.told:
                self.told[state.id]["alert"] = alert
            return
        # What the voice may say of this alert: staff told, being tried, or nobody to tell (review of 11/23, B-153).
        # Home Assistant is not a way of telling them: its state going out says nobody has seen it.
        if rehearsal and self._real_open(state):
            # a real alarm open, nobody has said they looked: what the voice says, the page shows and the reminders go
            # by stay its own. The rehearsal's message is sent, settling nothing: its going out said the real one, which
            # had failed, had gone (review of P3AB)
            alert = None
        else:
            alert = self._alert_state(state.id, "trying" if notify_set else "none")
            self.alert_real[state.id] = not rehearsal
            self.alert_by_id[alert]["real"] = not rehearsal   # what going back to it (_rebind) goes by
            if state.id in self.told:
                self.told[state.id]["alert"] = alert   # the reminders are this alert's (review of 09ac4cd)
            # kept with it (the timeline writes this very note after), and with its concern, whose end says it too
            # (review of P3AI)
            detail["alert"] = alert
            self.alert_of.setdefault(state.id, {})[self._alert_key(detail)] = alert
        minutes = max(1, round(detail["still_s"] / 60))
        room = self.settings["room_name"]
        title = f"{'Practice: ' if practice else 'Rehearsal: ' if rehearsal else ''}Please check on {room}"
        place = {"bed": "in bed", "sofa": "on the sofa"}.get(detail.get("place"), "in a chair")
        hours = f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"
        words = {"sleep": f"They have been {place} for about {hours} and have not answered",
                 "still": f"They have not moved {place} for about {hours} and have not answered",
                 "sudden": f"They went down suddenly {place} and have not moved for about {hours}",
                 "night": f"They got up in the night about {hours} ago, are not back in bed and have not answered"}
        where = words.get(detail.get("rule")) or ("They have looked to be on the floor" if detail.get("floor") else "They have not moved") + f" for about {minutes} min"
        if detail.get("voice") == "help":
            where = "Someone asked for help out loud" if detail.get("track") is None else f"{where}, and they asked for help out loud"
        elif detail.get("said_fine"):
            where = f"{where}. They said they were fine but have not got up"
        if detail.get("radar_silent"):
            where = f"{where}. The radar has stopped reporting since, so the Hub cannot see them now"
        if detail.get("unasked"):
            where = f"{where}. The Hub could not ask them first"
        message = f"Someone may need help in {room}. {where}."
        if rehearsal:
            message = f"{REHEARSAL_WORDS.format(room=room)} {message}"
        self._deliver(state, title, message, urgent=not (practice or rehearsal), care=True, alert=alert)

    def _send_care_event(self, state, kind, detail):
        """Memfault hears, through the gateway, each time the Hub asked after someone and each time it told staff, with the
        kind of concern: on the floor, a bed, sofa or chair rule, or not moving. Where, who and for how long stay here.
        Only a real room reports; replays and practice do not."""
        source = self.sources.get(state.id)
        if state.kind != "gateway" or source is None or not state.connected:
            return
        if detail.get("voice") == "help" and detail.get("track") is None and not detail.get("rule"):
            # a call for help with nobody on the radar has no cause the gateway knows yet. Only that: the night-up rule
            # and a sleeper whose track was lost have no track either, and went unreported (fourth review, 11/21)
            return
        cause = "floor" if detail.get("floor") else "rest" if detail.get("rule") else "still"
        sudden = bool(detail.get("abrupt")) or detail.get("rule") == "sudden"
        source.send(protocol.CARE_EVENT, protocol.encode_care_event(kind.split(".")[1], cause, sudden))

    def _send_routine(self, state, kind, detail):
        """Worth a look, not an emergency, so these are never urgent."""
        practice = state.kind == "simulator"
        if state.kind == "replay" or (practice and not self.settings["notify"]["practice"]) or detail.get("resumed"):
            return   # resumed: staff were told before a gap in frames set it aside (B-155)
        room = self.settings["room_name"]
        seen = {"occupied": "Someone has been seen lately.", "vacant": "Nobody has been seen lately."}.get(detail.get("room"), "It cannot tell if anyone is in.")
        words = {"bathroom": f"{room}: a long time in the bathroom, about {detail.get('minutes')} min. Worth a look.",
                 "night": f"{room}: up for about {detail.get('minutes')} min and not back in bed. Worth a look.",
                 "morning": f"{room} has not been up yet this morning. Please say good morning.",
                 "dnd": f"{room} has had Do not disturb on for about {detail.get('hours')} hours. {seen} This does not replace your usual check.",
                 "mismatch": f"{room} is marked rented but has looked empty for over a day. Knock first." if detail.get("empty") else f"Someone seems to be in {room}, which is marked not rented. Knock first.",
                 "service": f"{room} has been marked as being cleaned for over two hours. Worth a look.",
                 "silent": f"{room} has not reported for about {detail.get('minutes')} min. It cannot tell you anything until it is back.",
                 "left": f"{room}: someone went to the door in the night and has not been seen since. Worth a look."}
        message = f"{room} looks empty and asked for cleaning. Please knock first." if kind == "routine.housekeeping" else words[detail["what"]]
        title = "Ready for housekeeping" if kind == "routine.housekeeping" else f"Worth a look: {room}"
        label = "Practice: " if practice else "Demo timer: " if self.settings["demo_timer"] else ""
        self._deliver(state, f"{label}{title}", message, urgent=False)

    def _send_wave(self, state):
        """A wave from the floor adds to the concern. It is told to whoever is already going to look."""
        practice = state.kind == "simulator"
        if state.kind == "replay" or (practice and not self.settings["notify"]["practice"]):
            return
        room = self.settings["room_name"]
        # not the alert's own message: whether it goes says nothing of whether staff have the alert (review of
        # 09ac4cd), so it neither settles the alert's state nor the page's word on the last message to staff
        self._deliver(state, f"{'Practice: ' if practice else ''}Please check on {room}", f"Someone in {room} may be waving for attention. Please go and look.", urgent=not practice, care=True)

    def _real_open(self, state):
        """Whether the room's current alert is a real one nobody has said they looked at: the one its state, its voice
        and its reminders are of. Looked at, a rehearsal after it set up a state of its own again (review of P3AC)."""
        current = (self.alert_states.get(state.id) or {}).get("id")
        told = self.told.get(state.id) or {}
        return (bool(self.alert_real.get(state.id)) and current is not None and told.get("alert") == current
                and current not in self.looked)

    def _rebind(self, state, ended):
        """An alarm that had the room's reminders ended (up, out of the concern) while another real one is still open:
        the reminders, and what the voice and the page say, are that one's again, the call for help raised as its own
        alarm or the latest real alarm left. They went on under the alarm that had ended, counted to no row (review of
        P3AJ)."""
        told = self.told.get(state.id)
        if told is None or told.get("alert") != ended:
            return
        left = [alert for alert in (self.alert_of.get(state.id) or {}).values() if alert not in self.looked]
        if state.id in self.help_open and self.help_raised.get(state.id) is not None:
            left.append(self.help_raised[state.id])
        left = [alert for alert in left if alert in self.alert_by_id and alert != ended]
        real = [alert for alert in left if self.alert_by_id[alert].get("real")]
        if not real:
            # nothing real left open: whatever is (a rehearsal's), the room has no real alarm open, and a call for help
            # after is one of its own. Going back to a rehearsal's alarm made it real, and a call was told under it
            # (review of P3AK)
            self.alert_real[state.id] = False
            if left:
                self._go_back(state, told, max(left))
            return
        self._go_back(state, told, max(real))
        self.alert_real[state.id] = True

    def _go_back(self, state, told, back):
        """The room's reminders, its alert, and what is known of that alert's messages, the page's and the voice's
        alike, are back's: back to a rehearsal's, the page said the real one's that had ended (review of P3AL)."""
        told["alert"] = back
        self.alert_states[state.id] = self.alert_by_id[back]
        if self.alert_by_id[back].get("staff_last") is not None:
            self.staff_last[state.id] = self.alert_by_id[back]["staff_last"]
        else:
            self.staff_last.pop(state.id, None)

    @staticmethod
    def _alert_key(detail):
        """Which concern an alert was sent for: a care watch's by the concern it is (its lineage and when it began), a
        bed's, a sofa's or a call's as care.concern_key keys it."""
        if detail.get("lineage") is not None:
            return "watch", detail["lineage"], detail.get("began_ms")
        return concern_key(detail)

    def _raise_call(self, state, now=None):
        """A call for help told again with no real alarm open: the room's real alarm now, with a state of its own and the
        reminders its. Returns its alert id."""
        notify_set = bool(self.settings["notify"]["ntfy_url"] or self.settings["notify"]["webhook_url"])
        alert = self._alert_state(state.id, "trying" if notify_set else "none")
        self.alert_real[state.id] = True
        self.alert_by_id[alert]["real"] = True
        when = wall_ms() if now is None else now
        told = self.told.setdefault(state.id, {"since_ms": when, "last_ms": when, "times": 0})
        told["alert"], told["last_ms"] = alert, when
        return alert

    def _send_spoken(self, state, words, calling=False, now=None, raised=None):
        """What the speaker node heard, once staff are already on their way. calling: a call for help told again. With
        no real alarm open in the room (the rehearsal's only), it is the room's real one now: a state of its own, what
        the voice and the page say of it, its reminders. Sent settling nothing, its failing went unseen behind the
        rehearsal's message that had gone (review of P3AC)."""
        practice = state.kind == "simulator"
        if state.kind == "replay" or (practice and not self.settings["notify"]["practice"]):
            return
        alert, settles = raised, True
        if raised is not None:
            pass   # the real alarm this call was raised as (_notes, _raise_call)
        elif not practice and self._real_open(state):
            # of the room's real alarm open: looked at, it is not sent, as that alarm's own messages are not. Whatever
            # comes of it says nothing of how that alarm's own message went (review of P3AF)
            alert = (self.alert_states.get(state.id) or {}).get("id")
            settles = False
        elif calling and not practice:
            alert = self._raise_call(state, now)
        room = self.settings["room_name"]
        self._deliver(state, f"{'Practice: ' if practice else ''}Please check on {room}", f"Someone in {room} may need help. {words}",
                      urgent=not practice, care=True, alert=alert, settles=settles)

    def _send_fine(self, state, rehearsal=False):
        """Staff were told, and the person has since said out loud that they are fine, which ended the alarm in the room
        (_end_concerns): they are told so, and still asked to look. It is about an alarm that has ended, so it settles
        nothing of that alarm's own message."""
        practice = state.kind == "simulator"
        if state.kind == "replay" or (practice and not self.settings["notify"]["practice"]):
            return
        room = self.settings["room_name"]
        title = f"{'Practice: ' if practice else 'Rehearsal: ' if rehearsal else ''}Update on {room}"
        message = f"They said out loud in {room} that they are fine, so the alarm there has stopped. Please still go and look when you can."
        if rehearsal:
            message = f"{REHEARSAL_WORDS.format(room=room)} {message}"
        self._deliver(state, title, message, urgent=not (practice or rehearsal), care=True, settles=False)

    def _deliver(self, state, title, message, urgent, care=False, alert=None, settles=True):
        task = asyncio.create_task(self._send(state, title, message, urgent, care, alert, settles))
        self.sending.add(task)
        task.add_done_callback(self.sending.discard)

    async def _send(self, state, title, message, urgent, care=False, alert=None, settles=True):
        """An urgent message that did not go is tried again after 10, 30 and 60 s, rather than at the next reminder
        5 min later (fifth review, 11/21): only on the ways it did not go, and not once someone has said they looked.
        Every way was sent again when one failed, so staff got the same alarm twice or more, and after "They are OK"
        too (B-102). alert: the id of the alert this message is for, whose state it settles."""
        went = {}   # channel -> error or None, the latest try of each
        self.message_count += 1
        number = self.message_count
        for wait_s in (*RESEND_S, None):
            if care and alert is not None and alert in self.looked:
                # someone has said they looked at this one, whatever came after it (review 10, B-102); before its first
                # try too: waiting its turn, a reminder went out after "They are OK" (review of P3AE)
                return
            failed = [channel for channel, error in went.items() if error]
            results = await notify.send(self.settings["notify"], title, message, urgent=urgent,
                                        **({"only": failed} if went else {}))
            for channel, error in results:
                went[channel] = error
                kind = "notify.failed" if error else "notify.sent"
                self._notes(state, [(kind, {"channel": channel, "error": error})], wall_ms())
            current = self.alert_states.get(state.id)
            mine = self.alert_by_id.get(alert) if alert is not None else None
            if went and care and settles and mine is not None:
                # An alert's own messages (its first, its retries, its reminders), known by its id, say how telling
                # staff of it went: an earlier alert's answer coming late, or a wave's message, was taken for it
                # (reviews of ab2cf17 and 09ac4cd). Kept with it even while another is the room's: gone back to, it
                # said its retry that went had failed (review of P3AK). The page shows the room's current one's.
                if mine["state"] != "sent":   # any of its messages, late or not, that went: it reached staff
                    mine["state"] = "sent" if any(error is None for error in went.values()) else "failed"
                if number >= mine.get("result_of", 0):
                    # the ways of the latest begun of its messages that has answered, its retries too: an earlier one's
                    # retry answering after a later reminder had gone both ways said the latest had not gone by ntfy
                    # (review of P3AO). A later one with no answer yet, or nowhere to go (went empty, so not here),
                    # leaves what is known: going by the latest begun, the only answer known was left unsaid (P3AP)
                    mine["result_of"] = number
                    mine["staff_last"] = {"t_ms": wall_ms(), "failed": [channel for channel, error in went.items() if error],
                                          "all_failed": all(error for error in went.values())}
                    if current is mine:
                        self.staff_last[state.id] = mine["staff_last"]
            if not urgent or wait_s is None or not any(error for error in went.values()):
                return
            await asyncio.sleep(wait_s)

    def _alert_state(self, gateway_id, value):
        """A new alert in this room, and what is known of its message to staff. Returns its id."""
        self.alert_count += 1
        self.alert_states[gateway_id] = {"id": self.alert_count, "state": value, "since_ms": wall_ms()}
        self.alert_by_id[self.alert_count] = self.alert_states[gateway_id]
        if len(self.alert_by_id) > 512:   # those long over; never one a concern, a call or a reminder still has
            kept = {alert for room in self.alert_of.values() for alert in room.values()}
            kept |= set(self.help_raised.values()) | {told.get("alert") for told in self.told.values()}
            kept |= {state["id"] for state in self.alert_states.values()}
            for old in sorted(self.alert_by_id)[:-256]:
                if old not in kept:
                    del self.alert_by_id[old]
        self.room_alerts.setdefault(gateway_id, []).append(self.alert_count)
        self.staff_last.pop(gateway_id, None)   # nothing is known yet of this one's messages
        return self.alert_count

    def alert_state(self, gateway_id):
        """The latest alert's message to staff in this room: "trying" (not answered yet), "sent" (a service took it),
        "failed" (every way failed) or "none" (no way set up); None before any alert. Nothing here says staff have
        read it, let alone that they are on their way."""
        return (self.alert_states.get(gateway_id) or {}).get("state")

    def staff(self):
        """Who hears when staff are told, for the page: the card said "Staff have been told" with no way of telling
        anyone set up (UI review, 11/21). Home Assistant counts once it is on and has a broker."""
        notify, ha = self.settings["notify"], self.settings["homeassistant"]
        ways = [name for name, on in (("ntfy", bool(notify["ntfy_url"])), ("webhook", bool(notify["webhook_url"])),
                                      ("Home Assistant", ha["enabled"] and bool(ha["host"]))) if on]
        return {"ways": ways, "practice": notify["practice"]}

    def test_notification(self):
        state = next(iter(self.states.values()), None)
        if state:
            self._deliver(state, "FallSentry test", f"This is a test from {self.settings['room_name']}.", False)

    def _publish(self, message):
        for queue in self.subscribers:
            if queue.full():
                queue.get_nowait()  # A slow page loses old messages; the Hub never waits for it.
            queue.put_nowait(message)

    def subscribe(self):
        queue = asyncio.Queue(SUBSCRIBER_QUEUE)
        self.subscribers.add(queue)
        return queue

    def unsubscribe(self, queue):
        self.subscribers.discard(queue)

    def _room_snapshot(self, s, now):
        """A room as the page shows it. A call for help out loud nobody has looked at is its concern while nothing else
        is open: up and out of the concern it came with, the room showed nothing to answer, its reminders still going
        out (review of P3AE). They are OK answers it as it answers the rest."""
        clock = self._clock(s, now)
        room = s.snapshot(clock)
        opened = len(s.open_concerns())
        care = room.get("care")
        if s.id in self.help_open and (care is None or care.get("stage") != "alert"):
            # before what is not urgent too: a sofa's "time to move about" took its place, and They are OK answered a
            # call for help nobody had been shown (review of P3AF). An alarm open stays what is shown
            since = (self.told.get(s.id) or {}).get("since_ms", clock)
            care = {"track": None, "stage": "alert", "abrupt": False, "floor": False, "lost": False, "voice": "help",
                    "still_s": round((clock - since) / 1000), "x": None, "y": None, "since_ms": since}
            opened = max(opened, 1)
        return {**room, "care": care, "lights": self.directors[s.id].snapshot() if s.id in self.directors else None,
                "told": self.told.get(s.id), "staff_last": self.staff_last.get(s.id),
                # what is known of the room's current alarm's message, as the voice says it (alert_state): with none
                # known yet, the page said staff had been told (review of P3AM)
                "alert_state": self.alert_state(s.id),
                "radar_running": self.radar_running(s.id) if s.kind == "gateway" else None,
                "cloud_updates": self.cloud_updates(s.id) if s.kind == "gateway" else None,
                # the card shows the worst; They are OK answers them all (UI review, 11/21)
                "open": opened, **self.board_names(s.id)}

    def snapshot(self):
        now = wall_ms()
        return {"t_ms": now, "gateways": [self._room_snapshot(s, now) for s in self.states.values()],
                "replay": {"running": self.replay_running(), "recording": self.replay_name, "hidden": self.replay_hidden,
                           "version": self.replay_version,
                           **(self.replay_source.snapshot() if self.replay_source else {})},
                "room": {key: layout for key, layout in self.rooms.current().items() if key != "zones"},
                "room_name": self.settings["room_name"], "paused": self.settings["privacy"]["paused"],
                # the strip's scene as saved, so an open Lights page shows what the voice assistant changed (11/30)
                "lights_scene": self.settings["lights"]["scene"],
                "update": self.updater.state, "software": self.workshop.live(), "guest": self.settings["guest"], "demo_timer": self.settings["demo_timer"],
                "drill": self.drill and {**self.drill.snapshot(), "gateway": self.drill_gateway},
                "homeassistant": self.homeassistant.status(now), "simulate": self.fake is not None,
                "voice": self.voice.brief() if self.voice else {"running": False}, "staff": self.staff(),
                "boards": self.boards.snapshot(now), "speaker_name": self._speaker_name(),
                "safety": self.safety(), "web": getattr(self, "web_build", None),
                # old recordings waiting for the user's yes before they go (the user, 11/25)
                "recordings_due": getattr(self, "recordings_due", None)}

    def devices(self):
        now = wall_ms()
        return [{"id": s.id, "kind": s.kind, "address": s.address, "connected": s.connected,
                 "version": s.version, "confirmed": s.confirmed, "build_id": s.build_id, "restarts": s.restarts,
                 "radar": s.radar.snapshot(s.connected)["state"], "light": s.light.snapshot(s.connected)["state"],
                 "link": s.link_health.summary(now), "alerts": s.link_health.active()}
                for s in self.states.values() if s.kind != "replay"]

    def history(self, gateway_id):
        """Newest first. A version appears when it changes, not each time the Hub reconnects."""
        shown, last = [], None
        for entry in reversed(self.timeline.history(gateway_id, HISTORY_KINDS)):
            version = entry["detail"].get("version")
            if entry["kind"] != "gateway.version" or version != last:
                shown.append(entry)
            last = version or last
        return shown[::-1]

    def save_layout(self, zones):
        before = self.rooms.current()["zones"]
        return self._apply_layout(before, self.rooms.save(zones, wall_ms()), "room.saved")

    def restore_layout(self, version):
        before = self.rooms.current()["zones"]
        return self._apply_layout(before, self.rooms.use(version), "room.restored")

    def save_shape(self, shape):
        saved = self.rooms.save_shape(shape)
        for state in self.states.values():
            state.radar_pose = self.rooms.radar()
            state.outline = self.rooms.walls()
            self._notes(state, [("room.shape", {"custom": saved is not None})], self._clock(state, wall_ms()))
        self._publish({"type": "shape"})
        return saved

    def radar_height(self):
        entered = self.rooms.height
        return {"height": self.rooms.radar()["height"], "unit": entered["unit"] if entered else "m", "entered": entered is not None}

    def set_radar_height(self, height, unit):
        """Every source takes the new height at once: postures, the floor rules and the trackers all measure from it."""
        before = self.rooms.radar()["height"]
        self.rooms.set_height(height, unit)
        now = self.rooms.radar()["height"]
        for state in self.states.values():
            state.radar_pose = self.rooms.radar()
            if now != before:   # a change of unit alone is no news
                self._notes(state, [("room.radar_height", {"height": now, "was": before})], self._clock(state, wall_ms()))
        self._publish({"type": "shape"})
        return self.radar_height()

    def images(self, gateway_id):
        """What this source could be updated to. Practice offers the next version, which needs no file."""
        if self.states[gateway_id].kind == "simulator":
            major, minor, patch = self.fake.version
            return [{"name": "practice", "file": "", "version": f"{major}.{minor}.{patch + 1}", "bytes": ota.PRACTICE_BYTES,
                     "hash": "practice-new", "sha256": "", "problem": None}]
        return ota.list_images(self.config.images, self.workshop.keys())

    def start_update(self, gateway_id, name, allow_older):
        """Returns why it cannot start, or None once it has. A gateway is updated over Bluetooth only at the address its
        IDENTITY says, never found by its name: one that says none is updated over USB (B-013, the user, 11/24)."""
        state = self.states[gateway_id]
        if self.closing:
            return CLOSING
        if self.updater.busy:
            return "An update is already running"
        if self.workshop.busy:
            return "Something is running on the Software page. Wait for it to finish"
        if state.kind == "replay" or not state.connected:
            return "The gateway must be connected first"
        if state.kind == "gateway" and (state.info_ms is None or state.info_ms < state.connected_ms):
            # its version as this link says it: the last link's let an update start bound to nothing (review 11)
            return "The gateway has not yet said which software it runs. Wait a few seconds and try again"
        if (state.kind == "gateway" and state.version and ota.version_key(ota.short_version(state.version)) >= IDENTITY_FROM
                and self.identified.get(gateway_id) is None):
            # it says which board it is: an update begun before it had was bound to no board (review 10, B-057)
            return "The gateway has not yet said which board it is. Wait a few seconds and try again"
        image = next((i for i in self.images(gateway_id) if i["name"] == name), None)
        if image is None:
            return "That image is not here any more"
        if image["problem"]:
            return image["problem"]
        if state.version and not allow_older and ota.version_key(image["version"]) <= ota.version_key(state.version):
            return f"That is not newer than {state.version}"
        if state.kind == "simulator":
            data = bytes(image["bytes"])
            link = lambda: ota.PracticeLink(self.fake, image["version"])
        else:
            data = Path(image["file"]).read_bytes()
            try:
                ota.check_signed(data, image, self.workshop.keys())   # the bytes sent are the build listed, as it is now
            except ValueError as error:
                return f"{Path(image['file']).name} {error}"
            if not self.gateway_ble.get(gateway_id):
                return ota.NO_ADDRESS_WORDS.format(version=state.version or "it runs")
            link = self._ble_link(gateway_id)
        self.updater.start(image, data, state, link, allow_older)
        self.update_target = (gateway_id, image, self.identified.get(gateway_id))
        return None

    def _ble_link(self, gateway_id):
        """Bluetooth links for one job on this room's gateway, all to the same gateway (ota.BleLink): the address its
        IDENTITY says, and nothing else (B-013)."""
        target = {"address": self.gateway_ble.get(gateway_id), "version": self.states[gateway_id].version}
        return lambda: ota.BleLink(target)

    def usb_boards(self, gateway_id=None):
        """The J-Links plugged in by USB, for the page to ask which one is the new board (B-170): each with the name of
        the gateway the Hub knows it as, if any; whether it is this room's; and whether it can be chosen, by the rules
        the workshop holds to (_which): this room's own board when the room has one, else a board no gateway has, so
        that the page offers nothing the Hub would refuse (review of P3BW)."""
        same = lambda serial: str(serial).lstrip("0")
        known = {same(b["usb"]): b.get("name") for b in self.boards.boards.values() if b.get("kind") == "gateway" and b.get("usb")}
        own = (self.boards.boards.get(self.gateway_boards.get(gateway_id)) or {}).get("usb") if gateway_id else None
        found = []
        for serial in self.workshop.jlinks():
            this = bool(own) and same(serial) == same(own)
            name = known.get(same(serial))
            found.append({"jlink": serial, "gateway": name, "this": this, "can": this or (not own and not name)})
        return found

    def usb_gateway(self, serial=None, jlink=None):
        """The gateway board the Hub knows by this device serial, or else by this J-Link, or None."""
        if serial:
            return self.boards.boards.get(f"gateway:{serial}")
        same = lambda number: str(number).lstrip("0")
        return next((b for b in self.boards.boards.values() if b.get("kind") == "gateway" and b.get("usb")
                     and same(b["usb"]) == same(jlink)), None) if jlink else None

    def wifi_boards(self, gateway_id):
        """The gateways plugged in by USB, for the Wi-Fi panel to choose which one it sets up when several are and the
        room has no board of its own yet (the user, 11/26: unplugging all but one was asked for): each by its J-Link
        with the name the Hub knows it by, whether it is this room's, and whether it can be chosen here, which another
        room's gateway cannot. Listed by the serial ports, as the panel opens them: no nrfutil is needed."""
        same = lambda serial: str(serial).lstrip("0")
        by_usb = {same(b["usb"]): b for b in self.boards.boards.values() if b.get("kind") == "gateway" and b.get("usb")}
        own = self.gateway_boards.get(gateway_id) or self.boards.slot_of(gateway_id)
        found = []
        for serial in gateway_wifi.usb_jlinks():
            board = by_usb.get(same(serial)) or {}
            this = bool(own) and board.get("id") == own
            other = board.get("slot") not in (None, gateway_id)
            found.append({"jlink": serial, "gateway": board.get("name"), "this": this,
                          "can": this if own else not other})
        return {"own": bool(own), "boards": found}

    def start_software(self, gateway_id, job, image, whole, new_board=False, jlink=None):
        """Returns why it cannot start, or None once it has. A job over Bluetooth needs the address the gateway says, as
        for start_update. new_board: the person has said on the page that the board on the cable is a new one to set
        up, bootloader and all (B-029). jlink: which board on USB is the new one, said by the person when there are
        several (B-170)."""
        state = self.states[gateway_id]
        if self.closing:
            return CLOSING
        real = state.kind == "gateway"
        if real and job in BLE_JOBS and not self.gateway_ble.get(gateway_id):
            return ota.NO_ADDRESS_WORDS.format(version=state.version or "it runs")
        if real and job == "install" and whole:
            if not jlink:
                return CHOOSE_NEW_BOARD   # which board is written whole is the person's to say (review of P3BW)
            if not new_board:
                board_id = self.gateway_boards.get(gateway_id)
                own = self.boards.boards.get(board_id) or {}
                this = bool(own.get("usb")) and str(own["usb"]).lstrip("0") == str(jlink).lstrip("0")
                return ota.NeedsConfirm(new_board_words(jlink, own.get("name"), this), "new_board")
        link = (lambda: ota.PracticeLink(self.fake, "0.0.0")) if state.kind == "simulator" else self._ble_link(gateway_id)
        # Who this gateway is, for writing it over USB: the board its IDENTITY named, and that board's J-Link (B-029)
        # its board id, for the Hub's own records, and the device serial the board says over USB, which has no
        # "gateway:" before it: the id compared with that was never matched (review of P3BV)
        board_id = self.gateway_boards.get(gateway_id)
        board = self.boards.boards.get(board_id) or {}
        expect = {"board": board_id, "serial": board_id.partition(":")[2] or None if board_id else None,
                  "jlink": board.get("usb"), "chosen": jlink if whole else None}
        self.workshop.known_jlinks = lambda: [b for b in self.boards.boards.values() if b.get("kind") == "gateway" and b.get("usb")]
        # Only a job that starts names the gateway its result goes to: a refused one for practice sent a real
        # gateway's result to practice's history (backend review, 11/21)
        previous, self.software_gateway = self.software_gateway, gateway_id
        why = self.workshop.begin(job, state, self.updater, link, self.wifi_for(gateway_id), image, whole, expect)
        if why is not None:
            self.software_gateway = previous
        return why

    def _software_done(self, job, result):
        self._notes(self.states[self.software_gateway], [("software.done", {"job": job, "good": result["good"], "words": result["words"]})], wall_ms())

    def wifi_for(self, gateway_id):
        return self.practice_wifi if self.states[gateway_id].kind == "simulator" else self.wifi

    def note_wifi(self, gateway_id, kind, ssid):
        self._notes(self.states[gateway_id], [(kind, {"ssid": ssid})], wall_ms())

    def safety(self):
        """What keeps watch, each True while it does: the page says on every page what is off (UI review, 11/21)."""
        s = self.settings
        return {"system": system_on(s), "care": s["care"]["enabled"], "rest": s["rest"]["enabled"], "sensing": not s["privacy"]["paused"],
                "alarm_light": s["lights"]["alarm"], "siren": s["voice"]["alarm_sound"],
                # off, nobody is asked out loud and no siren sounds (third review); None where this Hub has no voice
                "voice": s["voice"]["enabled"] if self.config.voice_models is not None else None,
                "night_from": s["rest"]["night_from"]}

    def voice_on(self):
        """The assistant runs: turned on itself, and S²I switched on."""
        return self.settings["voice"]["enabled"] and system_on(self.settings)

    def update_settings(self, change):
        was = {**self.settings["voice"], "enabled": self.voice_on()}
        kept_for = {key: self.settings["privacy"].get(key) for key in ("keep_days", "ask_before_delete")}
        was_cloud = self.settings["cloud_updates"]
        kept = self.safety()
        agreed = {kind: self._agreed(kind) for kind in ("bed", "bathroom")}
        values = self.settings.update(change)
        if any(on and not self._agreed(kind) for kind, on in agreed.items()) and "replay" in self.states:
            self._replay_again()
        self.settings_version = getattr(self, "settings_version", 0) + 1   # once it is changed
        self._voice_settings(was, {**values["voice"], "enabled": self.voice_on()})
        now_safety = self.safety()
        changed = [(what, on) for what, on in now_safety.items() if kept[what] != on]
        if changed:   # each switch of what keeps watch is in History, for whoever asks why nobody was told
            real = [s for s in self.states.values() if s.kind == "gateway"] or [s for s in self.states.values() if s.kind != "replay"]
            for state in real:
                self._notes(state, [("settings.safety", {"what": what, "on": on}) for what, on in changed], self._clock(state, wall_ms()))
        for state in self.states.values():
            state.configure_care()
            now = self._clock(state, wall_ms())
            on = system_on(values)
            if not (on and values["care"]["enabled"]):
                self._notes(state, state.care.acknowledge("off"), now)
            if not (on and values["care"]["enabled"] and values["rest"]["enabled"]):
                self._notes(state, state.rest.acknowledge(now, "off"), now)
            if state.id in self.directors:
                self.directors[state.id].update(now)
        watching_now = now_safety["system"] and now_safety["care"] and now_safety["sensing"]
        if watching_now and not (kept["system"] and kept["care"] and kept["sensing"]):
            self.watch_back_at = self.arrivals   # frames that came before this say nothing of the room now
        if not watching_now or (kept["system"], kept["care"], kept["sensing"]) != (
                now_safety["system"], now_safety["care"], now_safety["sensing"]):
            self.watch_back_pending = False   # what this switch tells takes the place of what was waited for
        if (kept["system"], kept["care"], kept["sensing"]) != (now_safety["system"], now_safety["care"], now_safety["sensing"]):
            self.watch_cycle += 1
        if kept["system"] != now_safety["system"]:
            self._spawn(self._switched(now_safety["system"], self.watch_cycle), "switching S2I")
        if any(values["privacy"].get(key) != was_on for key, was_on in kept_for.items()):
            self._tidy_soon()   # what is asked about old recordings, or what goes, as the days or asking now say
        elif (now_safety["system"] and (kept["care"], kept["sensing"]) != (now_safety["care"], now_safety["sensing"])
              and self._loop_running()):
            # watching for falls switched on its own, or sensing paused, S2I staying on: staff hear of it as of S2I
            # switched, rather than only History (review of 11/23, B-053), and as it is: care switched on with sensing
            # paused was told as watching again (review 18A)
            self._spawn(self._care_switched(now_safety["care"], now_safety["sensing"], kept["care"] and kept["sensing"],
                                            self.watch_cycle), "switching care")
        if (kept["system"] and kept["sensing"]) != (now_safety["system"] and now_safety["sensing"]):
            if not self.radar_wanted():
                self.radar_off_ms = wall_ms()   # what the radar does from now on says whether it stopped
            for state in self.states.values():   # the radar itself stops or starts, not only its reading (B-040)
                self._send_radar_power(state, wall_ms(), force=True)
        if values["cloud_updates"] != was_cloud:
            for state in self.states.values():   # each gateway's Memfault, on or off at once (B-058)
                self._send_cloud_updates(state, wall_ms(), force=True)
        return values

    def _still_the_switch(self, cycle):
        """This switch is still the last: told after another, its "watching again" or "not watching yet" was out of date,
        and set staff waiting for a frame with sensing paused again (review 21A)."""
        return cycle is None or cycle == self.watch_cycle

    def _watching_on(self):
        return system_on(self.settings) and self.settings["care"]["enabled"] and not self.settings["privacy"]["paused"]

    async def _switched(self, on, cycle=None):
        """S²I switched on or off from its own switch. Off, the language model leaves the graphics card once the
        assistant has stopped, as it does when the assistant alone is turned off (_release_llm; review of P3AU: it was
        left loaded with nothing to use it). Staff hear either way."""
        if not on and self.config.voice_models is not None:
            async with self.voice_lock:   # the restart that stops the assistant was queued first
                if not system_on(self.settings) and self.voice is None:
                    # under the Hub's one lock for the model, once a loading still holding it has ended; it let go
                    # beside the loading, which could load it again after (review of P3AV). Past the wait, the loading
                    # lets go itself as it ends: its assistant is shut down and none came after it
                    await self._release_llm(QUIT_MODEL_WAIT_S)
        room = self.settings["room_name"]
        care, sensing = self.settings["care"]["enabled"], not self.settings["privacy"]["paused"]
        if on and not self._still_the_switch(cycle):
            return   # switched again since: that switch tells its own
        if on and care and sensing and self._room_observed(wall_ms()):
            await self._tell_staff(f"FallSentry is watching {room} again", f"FallSentry was switched on, so it is watching {room} for falls again.")
        elif on and care and sensing:
            # nothing from the room since: told so, and told again once it comes (review 20B)
            self.watch_back_pending = True
            await self._tell_staff(f"FallSentry is on, but not watching {room} yet",
                                   f"FallSentry was switched on, but nothing has come from the room's gateway and radar since, "
                                   f"so it is not watching {room} yet. Staff are told once it is. Check the gateway if "
                                   f"this lasts.")
        elif on:
            why = "watching for falls is switched off" if not care else "sensing is paused"
            await self._tell_staff(f"FallSentry is on, but not watching {room}",
                                   f"FallSentry was switched on, but {why} in its Settings, so it is not watching {room} for "
                                   f"falls. Switch it on there to start.")
        else:
            await self._tell_staff(f"FallSentry stopped watching {room}",
                                   f"FallSentry was switched off on its computer, so it is no longer watching {room} for falls. "
                                   f"Switch it on in FallSentry Hub to start again.")

    @staticmethod
    def _loop_running():
        """Whether the Hub's loop is there to tell staff on: settings changed before it starts, from a script, tell no one."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return False
        return True

    def _room_observed(self, now):
        """Whether frames are coming from a real room's gateway now, and have since watching was last switched back
        on: a frame from just before a pause is still fresh for FRAME_EXPIRY_MS, and sensing paused and on again within
        it was told as watching again on that frame (review 20B, B-053)."""
        since = self.watch_back_at
        return any(state.kind == "gateway" and state.reporting(now)
                   and (since is None or self.frame_came.get(state.id, 0) > since)
                   for state in self.states.values())

    async def _watching_again(self, cycle):
        """The first frame since watching came back on. Told only if it is still on, by the same switch, with this
        round's frames: queued, then paused again before it went, it said watching with sensing paused (review
        21A)."""
        if not (self._still_the_switch(cycle) and self._watching_on()):
            return
        if not self._room_observed(wall_ms()):
            self.watch_back_pending = True   # gone again before it was told: the next frame tells it
            return
        room = self.settings["room_name"]
        await self._tell_staff(f"FallSentry is watching {room} for falls again",
                               f"Frames are coming from {room}'s gateway and radar, so FallSentry is watching {room} for falls "
                               f"again.")

    async def _care_switched(self, care, sensing, was_watching, cycle=None):
        """What staff hear when watching for falls or sensing is switched, S2I staying on: whether the room is watched
        now, and if not, why."""
        if care and sensing and not self._still_the_switch(cycle):
            return   # switched again since: that switch tells its own
        room = self.settings["room_name"]
        observed = self._room_observed(wall_ms())
        if care and sensing and not observed:
            # switched on, and nothing yet comes from the room: not "watching again" with its gateway still away
            # (review 19A), nor on a frame from before (20B); told again once it comes
            self.watch_back_pending = True
            await self._tell_staff(f"FallSentry is not watching {room} yet",
                                   f"Watching for falls and sensing are on in FallSentry Hub, but nothing is coming from the "
                                   f"room's gateway and radar yet, so it is not watching {room}. Check the gateway.")
        elif care and sensing:
            await self._tell_staff(f"FallSentry is watching {room} for falls again",
                                   f"Watching for falls and sensing are both on in FallSentry Hub, so it is watching {room} again.")
        elif not was_watching and care:
            await self._tell_staff(f"FallSentry is still not watching {room}",
                                   f"Watching for falls was switched on in FallSentry Hub, but sensing is paused, so it is still "
                                   f"not watching {room}. Turn sensing back on in Settings to start.")
        elif not was_watching:
            return   # it was not watching, and is not: what changed says nothing new
        elif not care:
            await self._tell_staff(f"FallSentry stopped watching {room} for falls",
                                   f"Watching for falls was switched off in FallSentry Hub's settings, so nobody is told if "
                                   f"someone in {room} falls. Switch it on in Settings to start again.")
        else:
            await self._tell_staff(f"FallSentry stopped watching {room} for falls",
                                   f"Sensing was paused in FallSentry Hub, so it is not watching {room} for falls. Turn sensing "
                                   f"back on in Settings to start again.")

    def spoken(self, gateway_id, answer):
        """An answer the speaker node heard, "fine" or "help", for the care rules (care.py and rest.py say what each can
        end). Returns the notes it made, so the assistant knows what to say back."""
        if answer == "fine":
            # an answer: whatever was being asked about or told of ends, as for "They are OK" (11/27, care.py said)
            return self._end_concerns(gateway_id, "said_fine")
        state = self.states[gateway_id]
        now = self._clock(state, wall_ms())
        notes = state.care.said(answer, now)
        self._notes(state, notes, now)
        return notes

    def voice_note(self, gateway_id, detail, text):
        """What the assistant heard: what it meant goes on the timeline, the words to the page only (keep_text aside).
        Talk that was not for it (the television, people talking to each other) goes to the Voice page only: on 11/20
        it was most of History, dozens of lines an hour saying nothing."""
        state = self.states[gateway_id]
        if detail.get("meaning") not in ("none", "other_voice", "others") or detail.get("woke"):
            self._notes(state, [("voice.heard", detail)], self._clock(state, wall_ms()))
        self._publish({"type": "voice", "text": text, **detail})

    async def _start_voice(self):
        from .voice.service import VoiceService
        self.voice = VoiceService(self, self.config.voice_models, self.config.voice_python)
        await self.voice.start()

    async def close_once(self):
        """close_down once, however many ask (/api/quit, the page's Close, the app ending without either), within
        CLOSE_BUDGET_S and never raising: a step that raised returned 500 with closing set, the Hub's own quit never ran,
        and it stayed up refusing every write (review 9, B-041)."""
        if self.close_task is None:
            self.close_task = asyncio.create_task(self._close_safely())
        return await asyncio.shield(self.close_task)

    async def _close_safely(self):
        try:
            return await asyncio.wait_for(self.close_down(), CLOSE_BUDGET_S + 2)
        except Exception as exc:   # noqa: BLE001 - closing goes on whatever it met
            print(f"hub: closing down: {exc!r}", file=sys.stderr, flush=True)
            unsure = self.config.voice_models is not None and getattr(self.llm, "outlives_hub", False)
            return {"lights_off": [], "lights_not_answering": sorted(self.directors), "model_released": False,
                    "model_unsure": unsure, **self._model_left(unsure), "error": type(exc).__name__}

    async def close_down(self):
        """Before the Hub closes for good (stop.ps1, the desktop's Close S2I Hub, the launcher once its last window has
        closed): the speaker quiet and the assistant stopped, every light strip dark, and the language model out of the
        graphics card, so nothing is left sounding, blinking or held with no Hub behind it (11/21, "关闭全部系统").
        Says what it managed. A restart of the assistant under way finishes first and starts nothing: one that started
        after this loaded the model again (backend review, 11/21)."""
        self.closing = True
        began = time.monotonic()
        # Staff first, while the rest goes on: told last, after up to 80 s of lights and the model, the message was cut
        # off when stop.ps1 gave up at 30 s (review of 11/23, B-041)
        staff = asyncio.create_task(self._tell_staff_closing())
        try:
            if self.voice and self.voice.link:
                self.voice.stop()   # quiet at once; raising, it skipped the assistant's shutdown and the lights (review 10)
        except Exception as exc:   # noqa: BLE001
            print(f"hub: the speaker could not be quietened: {exc!r}", file=sys.stderr, flush=True)
        # each step on its own: one that fails or hangs leaves the others to be tried (review 9, B-041)
        try:
            async with asyncio.timeout(CLOSE_VOICE_S):
                async with self.voice_lock:
                    await self._stop_voice()
        except Exception as exc:   # noqa: BLE001 - TimeoutError included
            print(f"hub: the voice assistant did not stop ({exc!r}); closing anyway", file=sys.stderr, flush=True)
        now = wall_ms()
        for gateway_id, director in self.directors.items():
            try:
                director.close(now)
            except Exception as exc:   # noqa: BLE001
                print(f"hub: the light strip of {gateway_id} could not be closed: {exc!r}", file=sys.stderr, flush=True)
        for _ in range(int(QUIT_LIGHT_WAIT_S / .05)):
            if all(lights_closed(director) for director in self.directors.values()):
                break
            await asyncio.sleep(.05)
        released = unsure = False
        if self.config.voice_models is not None:
            voice = self.settings["voice"]
            left = CLOSE_BUDGET_S - (time.monotonic() - began)
            # under the Hub's one lock, once a loading still holding it has ended: unloaded before it finished, it would
            # stay in the graphics card with no Hub (third review); let go beside it, it could load again after (review
            # of P3AV). Past the time there is, let go anyway: the backend's own lock has a start give way (llama-server)
            # or waits for it (LM Studio), and the Hub says it is unsure, so stop.ps1 looks again once the Hub is gone
            held = await self._take_llm_lock(min(QUIT_MODEL_WAIT_S, left - CLOSE_RELEASE_S))
            try:
                from .voice.llamaserver import let_go
                # all this Hub holds, and only that: what it loaded, not what the settings name now (review of P3AX)
                result = await asyncio.wait_for(asyncio.to_thread(let_go, self.llm, voice["llm_url"], voice["llm_model"]),
                                                CLOSE_RELEASE_S)
                # None: it was loaded and is not known to be let go; it read as nothing to do (review of P3AW)
                released, unsure = result is True, result is None or not held
            except Exception as exc:   # noqa: BLE001 - stop.ps1 unloads it itself when the Hub says it is unsure
                print(f"hub: the language model was not let go: {exc!r}", file=sys.stderr, flush=True)
                released, unsure = False, True
            finally:
                if held:
                    self.llm_lock().release()
            # only a backend that outlives the Hub is left for stop.ps1: the install's own llama-server goes with the
            # Hub's job, and stop.ps1 unloading LM Studio's model by name could take another program's (review of P3AW)
            unsure = unsure and getattr(self.llm, "outlives_hub", False)
        try:
            await asyncio.wait_for(staff, max(1.0, CLOSE_BUDGET_S - (time.monotonic() - began)))
        except Exception as exc:   # noqa: BLE001
            print(f"hub: the message to staff that S2I closed did not go: {exc!r}", file=sys.stderr, flush=True)
        return {"lights_off": sorted(g for g, d in self.directors.items() if d.online and lights_closed(d)),
                "lights_not_answering": sorted(g for g, d in self.directors.items() if not lights_closed(d)),
                "model_released": released, "model_unsure": unsure, **self._model_left(unsure)}

    def _model_left(self, unsure):
        """What may be left in LM Studio, when the Hub is unsure it let go: what this Hub loaded there and has not seen
        let go, as it wrote down for stop.ps1 (llm-loaded-<pid>.json), not the settings' model (review of P3AX)."""
        held = getattr(self.llm, "held", None)
        if not unsure or not getattr(self.llm, "outlives_hub", False) or held is None:
            return {}
        return {"models_left": [{"url": url, "model": model} for url, model in held()]}

    async def _tell_staff_closing(self):
        """Staff hear that nobody is watching the room any more: closed, the Hub had stopped looking for falls without a
        word to anyone (fifth review, 11/21)."""
        if not system_on(self.settings):
            return   # they were told when it was switched off
        room = self.settings["room_name"]
        await self._tell_staff(f"FallSentry stopped watching {room}", f"FallSentry was closed on its computer, so it is no longer watching "
                                                                f"{room} for falls. Open FallSentry Hub to start again.")

    async def _when_listening(self):
        """Once this Hub has its port, and only then, it is the one running: its heartbeat starts, hub.started is kept,
        and the last Hub's not closing is told. A start that failed to take the port used up the last Hub's marker and
        told staff it had started again (review of aea101d, B-018)."""
        while not self.listening():
            await asyncio.sleep(.1)
        now = wall_ms()
        before = self.running.before
        self.running.start(now, getattr(self, "port", None))
        self.timeline.add("hub", "hub.started", {"pid": os.getpid()}, now, persist=True)
        if before is not None:
            detail = {"started_ms": before.get("started_ms"), "last_seen_ms": before.get("beat_ms"), "pid": before.get("pid")}
            self.timeline.add("hub", "hub.unclean_stop", detail, now, persist=True)
            await self._tell_staff_unclean(detail, now)
        if self.history_lost is not None:
            self.timeline.add("hub", "hub.history_lost", self.history_lost, now, persist=True)
            await self._tell_staff(f"FallSentry History reset in {self.settings['room_name']}",
                                   f"FallSentry could not read its History and started a new one, so earlier events are not "
                                   f"shown. The old file was kept as {self.history_lost['kept']}. FallSentry is watching as usual.")

    async def _tell_staff_unclean(self, detail, now):
        """The last Hub was ended without closing: staff hear for how long nobody was watching (B-010)."""
        last = detail.get("last_seen_ms")
        if not isinstance(last, (int, float)) or not system_on(self.settings):
            return
        room = self.settings["room_name"]
        since = datetime.fromtimestamp(last / 1000).strftime("%H:%M")
        minutes = max(1, round((now - last) / 60_000))
        await self._tell_staff(f"FallSentry restarted in {room}", f"FallSentry stopped unexpectedly at about {since} and has started "
                                                           f"again. It was not watching {room} for about {minutes} min.")

    async def _tell_staff(self, title, body):
        """A message to staff that is not about anyone: only for a real room, only where a way of telling them is set
        up, and never in the way of whatever sent it."""
        if not any(state.kind == "gateway" for state in self.states.values()) or not self.staff()["ways"]:
            return
        try:
            await notify.send(self.settings["notify"], title, body, urgent=False)
        except Exception as exc:
            print(f"hub: telling staff ({title}) failed: {exc!r}", file=sys.stderr, flush=True)

    def writing(self):
        """What would be cut off by closing now, or None: a gateway update, or a job writing to the gateway over USB.
        Closing killed nrfutil, or the serial upload, half way through slot 0 or the bootloader (fifth review, 11/21)."""
        if self.updater.busy:
            return "A gateway update is under way"
        if self.workshop.busy:
            return f"Gateway software ({self.workshop.state.get('job') or 'a job'}) is under way"
        return None

    def quit(self):
        if self.on_quit:
            self.on_quit()

    async def _restart_voice(self, wanted):
        """Stops whatever assistant there is, then starts one as the settings say now, unless a later change will."""
        async with self.voice_lock:
            try:
                await asyncio.wait_for(self._stop_voice(), 20)
            except Exception as exc:   # whatever happened to the old one, the new one starts
                print(f"voice: stopping the assistant failed: {exc!r}", file=sys.stderr, flush=True)
            if wanted != self.voice_wanted or self.closing or not self.voice_on():
                if wanted == self.voice_wanted and not self.closing and not self.voice_on():
                    self._spawn(self._release_llm(), "letting the language model go")
                return
            try:
                await self._start_voice()
            except Exception as exc:
                print(f"voice: starting the assistant failed: {exc!r}", file=sys.stderr, flush=True)

    def llm_lock(self):
        """The one lock for the language model's backend, on the running loop."""
        loop = asyncio.get_running_loop()
        if self._llm_lock is None or self._llm_lock[0] is not loop:
            self._llm_lock = (loop, asyncio.Lock())
        return self._llm_lock[1]

    async def _take_llm_lock(self, wait=None):
        """The Hub's one lock for the model, waited for up to wait seconds (None: as long as it takes). Whether it was
        taken. Only the wait is cut short, never a loading or letting go under the lock."""
        try:
            await asyncio.wait_for(self.llm_lock().acquire(), None if wait is None else max(.01, wait))
            return True
        except TimeoutError:
            return False

    async def _release_llm(self, wait=None):
        """The assistant turned off, or S²I, and none after it: the language model let go, once whatever loading was
        under way has finished (it holds the lock). An assistant started meanwhile settles it instead. Past wait, not
        here: that loading lets go itself as it ends, its assistant shut down. Whether it was let go here."""
        if not await self._take_llm_lock(wait):
            return False
        try:
            if self.voice is not None:
                return False
            backend = getattr(self, "llm", None)
            if backend is None:
                from .voice.llamaserver import LmStudio
                backend = LmStudio()
            settings = self.settings["voice"]
            from .voice.llamaserver import let_go
            return bool(await asyncio.to_thread(let_go, backend, settings["llm_url"], settings["llm_model"]))
        finally:
            self.llm_lock().release()

    async def _stop_voice(self):
        if self.voice:
            voice, self.voice = self.voice, None
            await voice.shut_down()

    def _voice_settings(self, was, now):
        """Turning the assistant on or off, Save graphics memory, or another port restarts it; the volume goes to the
        node; the language model is loaded or let go as it is turned on or off."""
        if self.config.voice_models is None:
            return
        restart = any(was[key] != now[key] for key in ("enabled", "port", "gpu", "tts", "style", "speaker"))
        if restart:
            self.voice_wanted += 1
            self._spawn(self._restart_voice(self.voice_wanted), "restarting the voice assistant")
        elif self.voice and self.voice.link and was["volume"] != now["volume"]:
            self.voice.apply_volume()
        if self.voice and not restart and was.get("speed") != now.get("speed"):
            self.voice.speed(now["speed"])
        if self.voice and not restart and was.get("keep_loaded") != now.get("keep_loaded"):
            self.voice.keep_loaded(now.get("keep_loaded"))   # performance or energy saving (the user, 11/25)
        if self.voice and not restart and ((was["understand_with_llm"], was["llm_model"], was.get("llm_url"))
                                           != (now["understand_with_llm"], now["llm_model"], now.get("llm_url"))):
            # by the voice's one loader: a task of its own beside it loaded and let go at once (review of P3AS)
            self.voice.settle_model()

    def acknowledge_care(self, gateway_id, by=""):
        """They are OK, from the Hub's screen; by is whoever says so, kept with it for whoever asks later (SEC-03)."""
        self._end_concerns(gateway_id, "acknowledged", by)

    def _end_concerns(self, gateway_id, reason, by=""):
        """"They are OK" pressed (acknowledged), or "I'm fine" said out loud (said_fine, spoken): every question and alarm
        open in the room ends, a call for help out loud as well. Someone still on the floor is asked about again later
        (CareWatch.acknowledge). Returns the notes."""
        state = self.states[gateway_id]
        now = self._clock(state, wall_ms())
        # a bed or sofa concern open as well, or a call for help the Hub still holds after its concern ended: the look
        # may have been at it, and not at a question care asked only on a borrowed clock, which goes back to its own
        # (CareWatch.acknowledge, reviews of P3BJ, P3BK)
        others = state.rest.snapshot(now) is not None or gateway_id in self.help_open
        if reason == "said_fine":
            notes = state.care.said("fine", now, others=others) + state.rest.acknowledge(now, "said_fine")
        else:
            notes = state.care.acknowledge(t_ms=now, others=others) + state.rest.acknowledge(now)
        was_raised = gateway_id in self.help_raised
        raised = self.help_raised.pop(gateway_id, None)
        if gateway_id in self.help_open:
            if was_raised:
                # told again as a real alarm of its own: its answer ends its own row, under its own id, whatever else
                # this ends (reviews of P3AG, P3AH: its answer said a later fall's id)
                notes.append(("care.cleared", {**state.care._voice_detail(), "voice": "help", "raised": True,
                                               "reason": reason, "alert": raised}))
            elif not any(kind == "care.cleared" for kind, _ in notes):
                # only a call for help open, up and out of the concern it came with: its answer was kept nowhere, who
                # looked nor when (review of P3AF). Once, beside what the care watch and the rest rules end themselves
                notes.append(("care.cleared", {**state.care._voice_detail(), "voice": "help", "reason": reason,
                                               "alert": (self.told.get(gateway_id) or {}).get("alert")}))
        # every alert of the room since it was last looked at, which this ends: only the latest was, and an earlier one
        # was tried again (review 11, B-102). One after this is new.
        self.looked.extend(self.room_alerts.pop(gateway_id, []))
        self.help_open.discard(gateway_id)   # a call for help is answered by someone looking, or by their "I'm fine"
        if by:
            notes = [(kind, {**detail, "by": by}) if kind == "care.cleared" else (kind, detail) for kind, detail in notes]
        self._notes(state, notes, now)
        return notes

    def _spot(self, kind):
        zone = next((z for z in self.rooms.current()["zones"] if z["kind"] == kind), None)
        return ((zone["x0"] + zone["x1"]) / 2, (zone["y0"] + zone["y1"]) / 2) if zone else None

    def practice(self, action):
        """Ask the built-in gateway's person to do something, at a place that makes sense in this room."""
        person = self.fake.person
        if action == "wave":
            person.wave(self._spot("curtain"))
        elif action == "fall":
            person.fall(self._spot("path"))
        elif action == "bathroom":
            person.out_of_sight(self._spot("bathroom"))
        elif action == "go_out":
            person.out_of_sight(self._spot("door"))
        else:
            person.get_up()

    def start_drill(self, gateway_id, kind):
        """Returns why it cannot start, or None once it has."""
        state = self.states[gateway_id]
        now = wall_ms()
        if self.drill and self.drill.running:
            return "A rehearsal is already running"
        if state.kind == "replay":
            return "A rehearsal needs the live room"
        if not system_on(self.settings):
            return "FallSentry is switched off. Switch it on first"
        if self.settings["privacy"]["paused"]:
            return "Sensing is paused. Turn it back on in Settings"
        if not state.connected or not state.fps(now):
            return "The radar is not reporting yet"
        zones, left_out = drills.walkable(self.rooms.current()["zones"], self.rooms.walls())
        if kind == "walk" and not zones:
            return "Every area is past the walls. Move one in Room" if left_out else "Add an area first"
        if kind == "strip" and not self.rooms.shape:
            return "Save your room in Room first, so the strip has walls to go on"
        at = (self.rooms.radar()["x"], self.rooms.radar()["y"])   # where the radar stands, for who is nearest it (B-144)
        self.drill = {"walk": lambda: drills.Walk(zones, now, left_out), "wave": lambda: drills.WaveTrial(now), "posture": lambda: drills.PostureTrial(now, at),
                      "seat": lambda: drills.SeatTrial(now, at), "fall": lambda: drills.FallTrial(now, at), "full": lambda: drills.FullTrial(now, at),
                      "trace": lambda: drills.Trace(self.rooms.radar(), now), "places": lambda: drills.Places(now),
                      "strip": lambda: drills.Strip(self.rooms.walls(), now, self.rooms.shape.get("lights", []))}[kind]()
        self.drill_gateway = gateway_id
        # where the person rehearsing is as it starts: the only one in view, or nobody to go by (review 10, B-038)
        seen = ((state.frame or {}).get("targets")) or ()
        self.drill_spot = (seen[0].get("x_mm", 0) / 1000, seen[0].get("y_mm", 0) / 1000) if len(seen) == 1 else None
        self.drill_person = seen[0].get("id") if len(seen) == 1 else None   # their track (review 11, B-038)
        held = state.care.watches.get(self.drill_person) if self.drill_person is not None else None
        self.drill_who = held.person if held is not None else None
        self.drill_broken = self.drill_who is None
        self.drill_gaps = state.care.gaps
        self.drill_crowd = state.care.crowd_frames
        state.tracing = kind == "trace"
        if state.kind == "simulator" and kind == "walk":
            self.fake.person.visit([((z["x0"] + z["x1"]) / 2, (z["y0"] + z["y1"]) / 2) for z in zones])
        if state.kind == "simulator" and kind == "trace":
            self.fake.person.lap(PRACTICE_LAP)
        if state.kind == "simulator" and kind == "places":
            self.fake.person.stop_at(PRACTICE_PLACES)
        if state.kind == "simulator" and kind == "strip":
            self.fake.person.stop_at(strips.practice_stops(self.rooms.walls(), self.rooms.shape.get("lights", []), self.rooms.radar()), PRACTICE_STRIP_STAYS)
        self._publish({"type": "state", **self.snapshot()})
        return None

    def publish(self, message):
        self._publish(message)

    def flag(self, gateway_id, what, note=""):
        """Someone watching the body view says it is wrong just now. What was shown then is kept with it, so the rules
        can be checked against the recording at that moment."""
        state = self.states[gateway_id]
        now = self._clock(state, wall_ms())
        shown = {track: {key: value for key, value in person.items() if key != "points"}
                 for track, person in ((state.cloud or {}).get("parts") or {}).items()}
        detail = {"what": what, "note": note, "targets": (state.frame or {}).get("targets", []), "parts": shown}
        entry = self.timeline.add(state.id, "flag", detail, now, persist=state.kind == "gateway")
        self._publish({"type": "timeline", "entry": entry})
        return entry

    def end_drill(self):
        """The first press stops it and leaves the result up. The next one clears it."""
        if self.drill and self.drill.running:
            self.drill.stop(wall_ms(), drills.ASKED)
            self._drill_finished()
        else:
            self.drill = self.drill_gateway = None
        self._publish({"type": "state", **self.snapshot()})

    def _drill_frame(self, state, now):
        drill = self.drill
        if not drill or not drill.running:
            return
        before = drill.snapshot()
        if drill.kind in ("seat", "full"):   # these score the raised hand drawn too
            drill.frame(state.frame["targets"], state.frame_motion, now, (state.cloud or {}).get("hands", ()))
        else:
            drill.frame(state.frame["targets"], state.frame_motion, now)
        self._drill_moved(state, before)

    def review_drill(self, now):
        drill = self.drill
        if not drill or not drill.running:
            return
        state = self.states[self.drill_gateway]
        before = drill.snapshot()
        if not state.connected or not state.fps(now):
            drill.stop(now, drills.LOST)
        else:
            drill.tick(now)
        self._drill_moved(state, before)

    def _drill_moved(self, state, before):
        """Someone is following along from across the room, so a change cannot wait for the next tick."""
        if not self.drill.running:
            self._drill_finished()
        after = self.drill.snapshot()
        if state.kind == "simulator" and self.drill.running and after.get("phase") == "wave" != before.get("phase"):
            self.fake.person.wave()
        if after != before:
            self._publish({"type": "state", **self.snapshot()})

    def skip_place(self):
        if self.drill and self.drill.kind == "places" and self.drill.running:
            before = self.drill.snapshot()
            self.drill.skip()
            self._drill_moved(self.states[self.drill_gateway], before)

    def marked_zones(self):
        """The areas with those just marked in place of any of the same kind."""
        made = self.drill.zones() if self.drill and self.drill.kind == "places" else []
        kept = [z for z in self.rooms.current()["zones"] if z["kind"] not in {m["kind"] for m in made} and z["id"] not in {m["id"] for m in made}]
        return [*kept, *made] if made else None

    def traced_shape(self):
        """The room as the last walk round it found it. What was on the old walls stays if it still fits."""
        room = self.drill.room if self.drill and self.drill.kind == "trace" else None
        if not room:
            return None
        old = self.rooms.shape or {"items": [], "openings": []}
        lengths = [math.dist(a, b) for a, b in zip(room["outline"], room["outline"][1:] + room["outline"][:1])]
        items = [{**item, **self._turned(item["x"], item["y"], room["turn"]), "turn": item["turn"] + room["turn"]} for item in old["items"]]
        return {"outline": room["outline"], "radar": {**self.rooms.radar(), "heading": room["heading"]},
                "items": [item for item in items if in_room(room["outline"], item["x"], item["y"])],
                "openings": [o for o in old["openings"] if o["wall"] < len(lengths) and o["at"] + o["width"] / 2 <= lengths[o["wall"]]],
                "lights": [s for s in old.get("lights", []) if s["wall"] < len(lengths) and s["at"] + s["length"] <= lengths[s["wall"]]]}

    def measured_strip(self):
        """The room with the strip the last walk along it found, or None if it found none on a wall."""
        found = self.drill.found if self.drill and self.drill.kind == "strip" else None
        if not found or found.get("wall") is None or not self.rooms.shape:
            return None
        return strips.with_measured(self.rooms.shape, found)

    def _turned(self, x, y, degrees):
        """Turning the radar's heading moves what is drawn round the radar, so it stays where the tracks will be."""
        radar = self.rooms.radar()
        across, along = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
        away_x, away_y = x - radar["x"], y - radar["y"]
        return {"x": round(away_x * across - away_y * along + radar["x"], 2), "y": round(away_x * along + away_y * across + radar["y"], 2)}

    def traced_zones(self):
        turn = self.drill.room["turn"]
        moved = []
        for zone in self.rooms.current()["zones"]:
            centre = self._turned((zone["x0"] + zone["x1"]) / 2, (zone["y0"] + zone["y1"]) / 2, turn)
            half_x, half_y = (zone["x1"] - zone["x0"]) / 2, (zone["y1"] - zone["y0"]) / 2
            moved.append({**zone, "x0": round(centre["x"] - half_x, 2), "x1": round(centre["x"] + half_x, 2),
                          "y0": round(centre["y"] - half_y, 2), "y1": round(centre["y"] + half_y, 2)})
        return moved

    def use_trace(self, shape, zones):
        self.drill.room = None  # a second press must not turn the areas again
        self.save_shape(shape)
        self.save_layout(zones)

    def _drill_finished(self):
        state = self.states[self.drill_gateway]
        state.tracing = False
        self._notes(state, [(f"drill.{self.drill.kind}", self.drill.result())], wall_ms())

    def _apply_layout(self, before, layout, kind):
        """The same layout again changes nothing, so the areas keep what they have observed."""
        zones = layout["zones"]
        if zones != before:
            now = wall_ms()
            for state in self.states.values():
                self._notes(state, [*state.new_layout(zones, now), (kind, {"version": layout["version"], "zones": len(zones)})], now)
            self._publish({"type": "layout", "version": layout["version"]})
        return layout

    @staticmethod
    def _clock(state, now):
        return state.last_packet_ms if state.kind == "replay" else now

    def tidy_records(self):
        """Delete History and recordings past the guest's limit. Zero keeps them. Then the oldest recordings while they
        take more than their room (recordings_room), whatever the limit. The recording being written is never touched.
        Returns the recordings deleted. All of it here and now: the Hub itself tidies its recordings off its thread
        (_tidy_soon), as each is read whole before it goes."""
        self.recorder.close_idle(RECORD_IDLE_S)   # a gateway gone quiet has its file closed, whatever the limit (B-149)
        self._tidy_history()
        return self._tidy_recordings()

    def _tidy_now_and_then(self):
        """What the Hub tidies as it runs: the files of gateways gone quiet closed by the recording thread (B-149),
        History here, where SQLite stays, and the recordings off this thread."""
        self.recorder.submit_close_idle(RECORD_IDLE_S)
        self._guarded("tidy", self._tidy_history)
        self._tidy_soon()

    def _tidy_history(self):
        """History and the day's totals past the days kept: on the Hub's thread, where SQLite stays."""
        keep_days = self.settings["privacy"]["keep_days"]
        if not keep_days:
            return
        # History by the clock its events are stamped with: by the computer's, a clock 30 days fast pruned what this
        # Hub had just written (review 8, B-054)
        if self.timeline is not None:
            self.timeline.prune(int(wall_ms() - keep_days * DAY_S * 1000))
        # the day's totals too, by their day (B-145)
        self._guarded("insights", self.insights.prune, datetime.fromtimestamp(wall_ms() / 1000 - keep_days * DAY_S).strftime("%Y-%m-%d"))

    def _tidy_recordings(self, room=None):
        with self._tidying:
            return self._tidy_recordings_held(room)

    def _tidy_recordings_held(self, room=None):
        self._busy = set()
        # closings not yet entered, tried again; entries for files no one here is writing, found from before (P3A)
        self.recorder.enter_closed()
        try:
            moved = settle_left_open(self.recorder.directory, self.recorder.open_names)
        except OSError as exc:
            moved = []
            print(f"hub: the list of recordings could not be written: {exc}", file=sys.stderr, flush=True)
        if moved:
            print(f"hub: {len(moved)} recording{'s' if len(moved) != 1 else ''} left open and never entered as closed: "
                  "kept, found from before", file=sys.stderr, flush=True)
        gone = self._recordings_past_days() + self._recordings_past_room(room)
        if gone and self.settings["privacy"].get("ask_before_delete", True):
            # those the room took may have been asked about: what is asked is what is still there (review of P3AR)
            self._recordings_past_days()
        self.recorder.invalidate()   # looked at again before the next recording
        return gone

    def _tidy_soon(self, room=None):
        """The recordings tidied off the Hub's thread: each is read whole before it goes (review P2Z), which must not hold
        up the care rules. Once the Hub runs, on the recording thread itself, one thing after another with the
        recordings it writes: no tidy on another thread waits on the recorder while the recorder waits on it (review
        P3C). Without a running Hub (tests, a Hub made to be looked at) it is done here and now, or, under a running loop,
        on a thread of its own. Whether it was done before this returns."""
        if self.recorder.threaded:
            if threading.current_thread() is self.recorder.worker:
                return self._tidy_for_recorder(room)
            if not self._tidy_queued:   # one waiting at a time: asked again before it runs, nothing more
                self._tidy_queued = True
                if not self.recorder.submit_task(lambda: self._queued_tidy(room)):
                    self._tidy_queued = False
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._guarded("tidy", self._tidy_recordings, room)
            return True
        if self._tidy_task is None or self._tidy_task.done():
            self._tidy_task = loop.create_task(asyncio.to_thread(self._guarded, "tidy", self._tidy_recordings, room))
        return False

    def _queued_tidy(self, room):
        self._tidy_queued = False
        self._guarded("tidy", self._tidy_recordings, room)

    def _tidy_for_recorder(self, room):
        """Asked by the recorder as it writes, holding its own lock: never waits for a tidy already under way (review
        P3C: one on another thread held the tidy's lock and waited on the recorder's), and then says it was not done."""
        if threading.current_thread() is not self.recorder.worker and not self.recorder.threaded:
            return self._tidy_soon(room)
        if not self._tidying.acquire(blocking=False):
            return False
        try:
            self._guarded("tidy", self._tidy_recordings_held, room)
        finally:
            self._tidying.release()
        return True

    def recordings_room(self):
        """How many bytes the recordings may take: privacy.max_gb, or with it at 0 a share of their disk (B-111). Never
        deleted by age (keep_days 0), up to RECORDINGS_NEVER_SHARE of the disk, the disk kept FREE_SHARE free: past
        it the oldest are replaced by new ones (the user, 11/25)."""
        max_gb = self.settings["privacy"].get("max_gb") or 0
        never = not self.settings["privacy"]["keep_days"]
        if max_gb and not never:
            return int(max_gb * 1024 ** 3)
        try:
            disk = shutil.disk_usage(self.recorder.directory)
        except OSError:
            return int(max_gb * 1024 ** 3) if max_gb else RECORDINGS_MAX_GB * 1024 ** 3
        if never:
            # a size set by hand is a limit too, never past the 90% or the tenth kept free (review of P3AR)
            own = recordings_in(self.recorder.directory)["own_bytes"]
            limits = [disk.total * RECORDINGS_NEVER_SHARE, own + disk.free - disk.total * FREE_SHARE]
            return int(max(0, min(limits + ([max_gb * 1024 ** 3] if max_gb else []))))
        return int(min(disk.total * RECORDINGS_SHARE, RECORDINGS_MAX_GB * 1024 ** 3))

    def _recordings_past_room(self, room=None):
        """This Hub's own recordings only, the oldest first, till they take no more than room (by default their room),
        each only while every byte of it is what the Hub wrote (store.delete_if_same): anything else in the folder stays
        where it is, and the room it takes is said (reviews P2V to P2Z). With the room made smaller than the files being
        written, those are closed and go as the oldest do; recording goes on in new files."""
        if not self.recorder.directory.is_dir():
            return []
        room = self.recordings_room() if room is None else room
        gone, changed = [], []
        for closing in (False, True):
            if closing:
                # only when it is the files being written that take the room: one kept in use or changed elsewhere does
                # not have them closed at every tidy
                written = 0
                for path in writing:
                    try:
                        written += path.stat().st_size if path in found["own"] else 0
                    except OSError:
                        pass
                if not written or total - written > room:
                    break
                self.recorder.close_all()
            found = recordings_in(self.recorder.directory)
            others = found["others_bytes"] + found["earlier_bytes"]
            if others and others != getattr(self, "_others_said", None):
                self._others_said = others
                print(f"hub: {others / 1024 ** 2:.0f} MB of files in {self.recorder.directory} are not this Hub's recordings "
                      "or were found from before: they are left where they are", file=sys.stderr, flush=True)
            writing = self.recorder.writing()
            files = []
            for path, known in found["own"].items():
                try:
                    files.append((path.stat().st_mtime, path, known))
                except OSError:
                    continue
            total = found["own_bytes"] - sum(found["own"][path].get("bytes", 0) for path in found["own"] if path.name in changed)
            for _, path, known in sorted(files, key=lambda row: row[0]):
                if total <= room:
                    break
                if path in writing or path.name in changed or not known:
                    continue
                done = delete_if_same(path, known)
                if done == "changed":
                    # not as the Hub wrote it: kept, and no longer counted as the Hub's (review P2Y: it held the room)
                    changed.append(path.name)
                    total -= known["bytes"]
                elif done == "deleted":
                    total -= known["bytes"]
                    gone.append(path.name)
                else:   # busy: open elsewhere, it goes next time; tidying must never stop the Hub
                    self._busy.add(path.name)
            if total <= room:
                break
        self._forget(gone, changed)
        if gone:
            print(f"hub: recordings over {room / 1024 ** 3:.1f} GB: the oldest {len(gone)} deleted", file=sys.stderr, flush=True)
        return gone

    def _forget(self, gone, changed=()):
        """Off the list: the recordings deleted, and those found changed since the Hub closed them, which are kept as
        anybody's and said."""
        for name in changed:
            print(f"hub: {name} has changed since this Hub closed it: it is kept, and no longer counted as its recording",
                  file=sys.stderr, flush=True)
        try:
            forget_recordings(self.recorder.directory, list(gone) + list(changed))
        except OSError as exc:   # the files are gone all the same; tidying must never stop the Hub
            print(f"hub: the list of recordings could not be written: {exc}", file=sys.stderr, flush=True)

    def recordings_status(self):
        """For the settings page: this Hub's recordings and their room, those found from before (kept till the user
        lets the Hub apply its limits to them, how many of them are already older than the days kept, and a token for
        what was shown), and everything else in the folder (reviews P2X to P2Z)."""
        found = recordings_in(self.recorder.directory)
        keep_days = self.settings["privacy"]["keep_days"]
        older = 0
        if keep_days:
            oldest = time.time() - keep_days * DAY_S
            for path in found["earlier"]:
                try:
                    older += path.stat().st_mtime < oldest
                except OSError:
                    pass
        return {"own_bytes": found["own_bytes"], "room_bytes": self.recordings_room(), "keep_days": keep_days,
                "earlier_files": len(found["earlier"]), "earlier_bytes": found["earlier_bytes"], "earlier_older": older,
                "earlier_token": earlier_token({path.name: known for path, known in found["earlier"].items()})
                if found["earlier"] else None,
                "others_bytes": found["others_bytes"], "busy_files": len(getattr(self, "_busy", [])),
                "problem": self.recorder.problem or found["problem"]}

    def delete_due_recordings(self, token):
        """The user agreed to delete the old recordings the page showed (token): those, and only while they are the
        ones shown. Raises ValueError when they are not. The rest are asked about again."""
        with self._tidying:
            due = getattr(self, "recordings_due", None)
            if not due or due["token"] != token:
                raise ValueError("the old recordings changed since they were shown")
            shown = dict(self._due_names)
            # what is there now, under the same lock, only looked at: the tidy's own way would delete them all, unasked,
            # had asking been turned off meanwhile (review of P3AT)
            now = self._scan_due() or []
            if earlier_token({path.name: dict(known) for path, known in now}) != token:
                raise ValueError("the old recordings changed since they were shown")
            gone = self._recordings_past_days(approved=shown)
            if self.settings["privacy"].get("ask_before_delete", True):
                self._ask_about(self._scan_due() or [])   # what is left past the days, asked about from now
            else:
                self.recordings_due, self._due_names = None, {}
            self.recorder.invalidate()
        return gone

    def _scan_due(self):
        """This Hub's own recordings past the days kept, closed and known, as (path, what is known of it); None with no
        days kept. Only looks: deletes nothing."""
        keep_days = self.settings["privacy"]["keep_days"]
        if not keep_days or not self.recorder.directory.is_dir():
            return None
        oldest = time.time() - keep_days * DAY_S
        writing = self.recorder.writing()
        due = []
        for path, known in recordings_in(self.recorder.directory)["own"].items():   # this Hub's alone
            try:
                if path in writing or not known or path.stat().st_mtime >= oldest:
                    continue
            except OSError:
                continue
            due.append((path, known))
        return due

    def _ask_about(self, due):
        """The page's question about these, and each one's name and what was known of it, for a yes to delete."""
        self._due_names = {path.name: dict(known) for path, known in due}
        self.recordings_due = {"files": len(due), "bytes": sum(known.get("bytes", 0) for _, known in due),
                               "days": self.settings["privacy"]["keep_days"],
                               "token": earlier_token(self._due_names)} if due else None

    def adopt_earlier_recordings(self, token=None):
        """The user lets the Hub apply its limits to the recordings found from before, those that were shown (token):
        those still as they were found are read whole and taken for its own, and from the next tidy on go by age and by
        room like the rest. What its recordings take is looked at again before the next is written (review P2Z: it was
        not, and one more went past the room). Reads every byte of them: the page runs it off the Hub's thread."""
        taken = adopt_earlier(self.recorder.directory, token)
        self.recorder.invalidate()
        if taken:
            print(f"hub: {len(taken)} recording{'s' if len(taken) != 1 else ''} from before now kept to this Hub's limits",
                  file=sys.stderr, flush=True)
        return taken

    def _recordings_past_days(self, approved=None):
        """This Hub's own recordings older than the days kept (by their files' own times, which are the computer's),
        each only while every byte of it is what the Hub wrote (reviews P2V to P2Z). With ask_before_delete on, none
        goes unless the user agreed to those very ones (approved: each one's name and what was known of it when it was
        shown, its size, time, file id and SHA-256): they are asked about on the page instead (recordings_due; the user,
        11/25: "删除前询问"). A recording put in a shown one's place under its name, a different file, is not the one
        agreed to and is not deleted (review of P3AS: the yes went by names, and deleted it)."""
        due = self._scan_due()
        if due is None:
            self.recordings_due, self._due_names = None, {}
            return []
        if approved is None and self.settings["privacy"].get("ask_before_delete", True):
            self._ask_about(due)
            return []
        if approved is None:
            self.recordings_due, self._due_names = None, {}   # not asking: nothing is asked about any more
        gone, changed = [], []
        for path, known in due:
            if approved is not None:
                if approved.get(path.name) != known:
                    continue   # not shown, or not the file that was shown under that name: asked about next
                known = approved[path.name]   # deleted only while every byte is the one agreed to
            done = delete_if_same(path, known)
            if done == "changed":
                changed.append(path.name)   # kept, as anybody's (review P2Y)
            elif done == "deleted":
                gone.append(path.name)
            else:   # busy: open elsewhere, it goes next time; tidying must never stop the Hub
                self._busy.add(path.name)
        self._forget(gone, changed)
        return gone

    def self_check(self):
        """Everything a demonstration depends on, in words someone can act on."""
        now = wall_ms()
        checks = []

        def check(name, good, fix=""):
            checks.append({"name": name, "good": bool(good), "fix": "" if good else fix})

        real = [s for s in self.states.values() if s.kind == "gateway"]
        check("A real gateway is set up", real, "This Hub was started for practice only. Open it from its icon on the desktop")
        for state in real:
            snapshot = state.snapshot(now)
            check("Gateway connected", state.connected, "It can take a minute to find. If it does not appear, check its power and that it is on the same Wi-Fi as this computer")
            check("Gateway software reported", state.version, "It may be restarting. Wait a minute")
            check("Software confirmed", state.confirmed, "It is on trial and goes back at the next restart unless it confirms itself")
            check("Radar online", snapshot["radar"]["state"] == "online", "Check the radar and its radio board have power")
            check(f"At least {GOOD_FPS} radar updates a second", state.fps(now) >= GOOD_FPS, "Move the gateway closer to the radar")
            check("No warnings", not state.link_health.active(), "See Devices for what they say")
        height = self.rooms.radar()["height"]
        check("Radar height is set", self.rooms.height is not None, f"Nobody has entered it, so it is taken as {height} m. Measure from the floor to the radar and enter it in Settings, or standing and sitting will read wrongly")
        check("Space for recordings", shutil.disk_usage(self.config.data_dir.parent if not self.config.data_dir.exists() else self.config.data_dir).free >= MIN_FREE_BYTES,
              "Free up some disk space")
        check("FallSentry is switched on", system_on(self.settings), "Switch it on at the bottom of the left-hand bar")
        check("Sensing is not paused", not self.settings["privacy"]["paused"], "Turn it back on in Settings")
        check("Keeping recordings", self.settings["privacy"]["record"], "Turn it on in Settings if you want a fallback recording")
        check("Recordings are being written", self.recorder.problem is None, f"{self.recorder.problem}. Free up some disk space")
        return checks

    async def _ticker(self):
        """Each room's timed care, its light strip, the assistant and the page, once a second. A fault in one part is
        logged and the rest carry on: one exception ended every timed check for the rest of the run while the page still
        looked healthy (backend review, 11/21)."""
        ticks = 0
        while True:
            await asyncio.sleep(TICK_S)
            now = wall_ms()
            ticks += 1
            self._guarded("running", self.running.beat, now)
            self._guarded("drill", self.review_drill, now)
            for state in list(self.states.values()):
                self._tick_room(state, now)
            if self.voice:
                self._guarded("voice", self.voice.tick, now)

            if ticks % TIDY_EVERY_S == 0:
                self._tidy_now_and_then()
            self._guarded("page", lambda: self._publish({"type": "state", **self.snapshot()}))
            self._guarded("clock", self._watch_clock)

    def _watch_clock(self):
        """The computer's clock set more than CLOCK_SAID_MS from the Hub's is said in the log, once for each change: the
        Hub's times (History, the night hours) follow the clock it started with until it starts again (B-054)."""
        drift = clock.drift_ms()
        if abs(drift) > CLOCK_SAID_MS and abs(drift - self.clock_said) > CLOCK_SAID_MS:
            self.clock_said = drift
            print(f"hub: the computer's clock is {drift / 1000:+.0f} s from the Hub's; the Hub's times keep to the clock "
                  "it started with until it is started again", file=sys.stderr, flush=True)

    def _tick_room(self, state, now):
        """Each part on its own: a fault in the timed care must not stop the light strip following the alarm, nor the
        other way round (third review, 11/21)."""
        if state.kind != "replay":
            self._guarded(f"{state.id} care", lambda: self._care_notes(state, lambda: state.tick(now), now))
            self._guarded(f"{state.id} staff", self._tell_again, state, now)
            self._guarded(f"{state.id} rehearsal", self._forget_owners, state)
        if state.id in self.directors:
            self._guarded(f"{state.id} lights", self._tick_lights, state, now)
        if state.kind == "gateway":
            self._guarded(f"{state.id} tally", self._tally, state, now)

    def _tick_lights(self, state, now):
        self.directors[state.id].sync(state.open_concerns(), now)
        self.directors[state.id].tick(now)

    def _tell_again(self, state, now):
        """While staff have been told and nobody has said they looked, they are told again every TELL_AGAIN_MS: one
        message was all there was, easy to miss on a busy shift (SRS-05, "repeats until someone acknowledges it"; UI
        review, 11/21)."""
        told = self.told.get(state.id)
        if told is None:
            return
        # a call for help out loud nobody has said they looked at goes on being told of, whatever became of the concern
        # it came with: up and out of it, the reminders stopped though nobody had looked (review of P3AD)
        calling = state.id in self.help_open
        concern = state.concern(now)
        if not calling and (not concern or concern["stage"] != "alert"):
            del self.told[state.id]
            return
        if now - told["last_ms"] < TELL_AGAIN_MS:
            return
        told["last_ms"], told["times"] = now, told["times"] + 1
        minutes = max(1, round((now - told["since_ms"]) / 60_000))
        # whose reminder it is: counted to that alarm's row in History's Alerts, not to every one open (review of P3AI)
        self._notes(state, [("alert.told_again", {"times": told["times"], "open_min": minutes, "alert": told.get("alert")})], now)
        practice = state.kind == "simulator"
        if practice and not self.settings["notify"]["practice"]:
            return
        room = self.settings["room_name"]
        rehearsal = not calling and self._only_rehearsal_alerts(state)
        words = (f"Someone may still need help in {room}. Nobody has said they looked, {minutes} min after staff were "
                 f"first told.")
        self._deliver(state, f"{'Practice: ' if practice else 'Rehearsal: ' if rehearsal else ''}Still needs help: {room}",
                      f"{REHEARSAL_WORDS.format(room=room)} {words}" if rehearsal else words,
                      urgent=not (practice or rehearsal), care=True, alert=told.get("alert"))

    def _guarded(self, part, work, *args):
        try:
            work(*args)
        except Exception as exc:
            said = self.faults.get(part)
            if said is None or time.monotonic() - said > FAULT_LOG_S:   # once a minute, not once a second
                self.faults[part] = time.monotonic()
                print(f"hub: the work for {part} failed: {exc!r}", file=sys.stderr, flush=True)

    def _tally(self, state, now):
        for zone in state.zones.snapshot():
            if zone["state"] == "occupied" and self._agreed(zone["kind"]):
                self.insights.area(zone["name"], TICK_S, now)
        occupancy = state.occupancy(now)
        if occupancy["state"] == "vacant" and self.settings["guest"]["rented"]:
            self.insights.empty(TICK_S, now - occupancy["since_ms"], now)
        if state.barely_moving(now):
            self.insights.barely_moving(TICK_S, now)

    def recordings(self):
        folders = [self.recorder.directory, *self.config.recordings]
        found = [path for folder in folders if folder.is_dir() for path in folder.glob("*.jsonl")]
        files = sorted(found, key=lambda path: path.stat().st_mtime, reverse=True)
        return {path.name: path for path in files}

    def replay_running(self):
        return self.replay_task is not None and not self.replay_task.done()

    def start_replay(self, name, speed, from_ms=None):
        path = self.recordings()[name]
        self.stop_replay()
        self.timeline.clear("replay")
        self.states["replay"] = GatewayState("replay", "replay", name, self.rooms.current()["zones"], self.settings, self.rooms.radar(), self.rooms.walls())
        self.replay_hidden = False
        self.replay_name = name
        self.replay_source = ReplaySource(path, speed, self, from_ms)
        self.replay_task = asyncio.create_task(self.replay_source.run())

    def recording_at(self, gateway_id, t_ms):
        """The recording of this gateway that holds the moment t_ms, or None: each is named for the gateway and the
        moment it began, and was last written when it ended."""
        best = None
        for name, path in self.recordings().items():
            stem = name.removesuffix(".jsonl")
            if not stem.startswith(f"{gateway_id}-"):
                continue
            try:
                began = datetime.strptime(stem[len(gateway_id) + 1:], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000
            except ValueError:
                continue
            if began <= t_ms <= path.stat().st_mtime * 1000 and (best is None or began > best[0]):
                best = (began, name)
        return best and best[1]

    def _replay_again(self):
        """Agreement withdrawn with a recording played: what is on the page, and in its History, was let through under
        what was agreed then; paused or ended, nothing came to change it (reviews of P3M and P3N: the bed area occupied
        with the track in it, its bed's events still there). All of it goes at once, the replay stopped first. A replay
        that was still on is started again where it was, the ten minutes before run through under what is agreed now,
        paused if it was; one that had ended, or whose recording is gone, stays ended."""
        source, name, running = self.replay_source, self.replay_name, self.replay_running()
        paused = source is not None and not source.going.is_set()
        self.stop_replay()
        self.timeline.clear("replay")
        self.states["replay"] = GatewayState("replay", "replay", name, self.rooms.current()["zones"], self.settings,
                                             self.rooms.radar(), self.rooms.walls())
        self.replay_hidden = False
        # an open page keeps what it was sent: told, it lets go of the replay's events and figures too (review of P3O).
        # Counted in every state too: a slow page loses old messages, and this one went with them (review of P3P)
        self.replay_resets += 1
        self._publish({"type": "replay_reset", "version": self.replay_version})
        if not running or name not in self.recordings():
            return
        self.start_replay(name, source.speed, None if source.at_ms is None else source.at_ms + REPLAY_LEAD_MS)
        if paused:
            self.replay_source.pause(True)

    @property
    def replay_version(self):
        """Which replay a page's lists are of: this Hub's, and how many times it was let go of. A Hub started again has
        another, though its count is 0 again: by the count alone a page kept an earlier Hub's replay events (review of
        P3Q)."""
        return f"{self.replay_boot}.{self.replay_resets}"

    def stop_replay(self):
        if self.replay_running():
            self.replay_task.cancel()

    def simulate_update(self):
        """Rehearse the timeline: a shortened swap, then the next patch version as a test image."""
        if self.update_task is None or self.update_task.done():
            major, minor, patch = self.fake.version
            self.update_task = asyncio.create_task(self.fake.restart(
                swap_s=SIM_SWAP_S, wifi_s=SIM_WIFI_S, version=(major, minor, patch + 1),
                confirm_after_s=SIM_CONFIRM_S))

    async def start(self):
        self.timeline = self._open_timeline(self.config.data_dir / "hub.db")  # SQLite stays on this thread.
        self.running = Running(self.config.data_dir)   # reads what the last Hub left; writes nothing yet
        for number, gateway in enumerate(self.config.gateways, 1):
            host, _, port = gateway.partition(":")
            self._add_gateway(f"gw-{number}", "gateway", None if host == AUTO else host, int(port or PORT))
        if self.config.simulate:
            self.fake = FakeGateway()
            await self.fake.start()
            self._add_gateway("sim", "simulator", "127.0.0.1", self.fake.port)
        self._spawn(self._when_listening(), "starting")
        self.recorder.reopen()          # a Hub started again after a stop records again
        self.recorder.threaded = True   # from now on its thread writes, and the Hub's only hands packets over (P3B)
        self._tidy_now_and_then()
        self.loopwatch = LoopWatch()
        self._spawn(self.loopwatch.run(), "the stall watch", again=self.loopwatch.run)
        self._spawn(self._ticker(), "the once-a-second work", again=self._ticker)
        self._spawn(self.homeassistant.run(), "the Home Assistant link", again=self.homeassistant.run)
        if self.config.voice_models is not None and self.voice_on():
            self._spawn(self._restart_voice(self.voice_wanted), "starting the voice assistant")

    def _open_timeline(self, path):
        """History's database. One that cannot be read is kept aside, renamed with the time, and a new one started, so
        the Hub watches the room whatever happened to its History: a damaged hub.db kept the Hub from starting at all
        (review of 11/23, B-044). Staff hear of it once the Hub is running (_when_listening)."""
        if not_sqlite(path):
            return self._history_reset(path, "the file is not an SQLite database", {})
        copies = copy_companions(path)   # opening may take a -wal SQLite cannot use away (review 10)
        try:
            timeline = Timeline(path)
        except sqlite3.DatabaseError as error:
            if not damaged(error):
                drop_copies(copies)
                raise   # held by another program, or no right to it: the file is fine and is left where it is
            return self._history_reset(path, str(error), copies)
        except BaseException:
            drop_copies(copies)
            raise
        drop_copies(copies)
        return timeline

    def _history_reset(self, path, why, copies):
        kept = set_aside(path, copies)
        print(f"hub: History could not be read ({why}); kept as {kept.name}, and a new one started", file=sys.stderr, flush=True)
        self.history_lost = {"kept": kept.name, "error": why}
        return Timeline(path)

    def _spawn(self, work, name, again=None):
        """A task of the Hub's own, a coroutine or a task already made. Once it ends it leaves self.tasks; if it failed,
        that is said in the log, and one that should run for as long as the Hub (again: what starts it anew) is started
        again TASK_AGAIN_S later. A failure was never seen, the finished tasks were all kept, and a Home Assistant link
        or the stall watch that stopped stayed stopped (review of 11/23, B-043)."""
        task = work if isinstance(work, asyncio.Future) else asyncio.create_task(work, name=name)
        self.tasks.append(task)

        def ended(finished):
            if finished in self.tasks:
                self.tasks.remove(finished)
            done = lambda: self.closing or self.stopping
            error = None if finished.cancelled() else finished.exception()
            if error is not None:
                print(f"hub: {name} failed: {error!r}", file=sys.stderr, flush=True)
            if again is not None and not done():
                # cancelled by anything but the Hub closing is as ending: it stayed stopped (review 9, B-043)
                why = "was cancelled" if finished.cancelled() else "ended" if error is None else "failed"
                if error is None:
                    print(f"hub: {name} {why}; starting it again", file=sys.stderr, flush=True)
                asyncio.get_running_loop().call_later(TASK_AGAIN_S, lambda: done() or self._spawn(again(), name, again))

        task.add_done_callback(ended)
        return task

    def _add_gateway(self, gateway_id, kind, host, port):
        address = f"{host}:{port}" if host else ""
        self.states[gateway_id] = GatewayState(gateway_id, kind, address, self.rooms.current()["zones"], self.settings, self.rooms.radar(), self.rooms.walls())
        if kind == "gateway":   # practice and replays learn nothing that lasts
            name = "rest-learned.json" if not self.rest_profiles else f"rest-learned-{gateway_id}.json"
            profile = self.rest_profiles[gateway_id] = RestProfile(self.config.data_dir / name)
            self.states[gateway_id].rest.profile = profile
        self.sources[gateway_id] = GatewaySource(gateway_id, host, port, self)
        self.directors[gateway_id] = LightDirector(self.settings, lambda: self.rooms.shape, lambda command: self._send_light(gateway_id, command))
        self._spawn(self.sources[gateway_id].run(), f"the link to {gateway_id}", again=self.sources[gateway_id].run)

    def _send_light(self, gateway_id, command):
        """Queue one command for the light node. Its seq, or None if too many are waiting, or the light node connected
        is not certified, which is sent nothing (boards.py)."""
        if not self.node_ok(gateway_id, "light"):
            return None
        self.light_seq = (self.light_seq + 1) & 0xFFFF
        if command.get("plain"):   # a light node from before effects takes the steady colour (B-092)
            payload = protocol.encode_light_command(self.light_seq, command["mask"], command["brightness"], *command["color"])
        else:
            payload = protocol.encode_light_effect(self.light_seq, command["effect"], command["mask"], command["brightness"],
                                                   command["color"], command["color2"], command["speed"], command["param"])
        return self.light_seq if self.sources[gateway_id].send(protocol.LIGHT_COMMAND, payload) else None

    def light(self, gateway_id, mask, brightness, colour):
        """Send the light node a command through its gateway. Returns the command's seq, whose ACK comes back as light.last_ack,
        or raises ValueError with what is in the way."""
        state = self.states.get(gateway_id)
        source = self.sources.get(gateway_id)
        if state is None or source is None:
            raise ValueError("No such gateway")
        if not state.connected:
            raise ValueError("The gateway is not connected")
        if not self.node_ok(gateway_id, "light"):
            raise ValueError("The light node connected is not certified. Certify it in Devices, Boards, if it is yours")
        director = self.directors.get(gateway_id)
        if director and director.concerns:
            # A command by hand under the alarm left the strip dark while the Hub thought it was blinking red, and the
            # red never came back (backend review, 11/21)
            raise ValueError("The light strip is showing a check-in or an alarm. Try again once that is over")
        self.light_seq = (self.light_seq + 1) & 0xFFFF
        if not source.send(protocol.LIGHT_COMMAND, protocol.encode_light_command(self.light_seq, mask, brightness, *colour)):
            raise ValueError("Too many light commands are waiting")
        return self.light_seq

    async def _close_recorder(self):
        """The recording thread writes what it was handed, closes its files and enters them; this only waits, on the
        loop and for RECORDER_CLOSE_S at most, for it to say it has. No thread of the loop's own does any of it (review
        P3C: closing on the loop held the loop up; P3D: closing on the loop's executor went on after the wait gave up,
        and the server's end waited on the executor). Whether it was done in time."""
        self.recorder.ask_close()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + RECORDER_CLOSE_S
        while not self.recorder.closed.is_set() and loop.time() < deadline:
            await asyncio.sleep(.05)
        closed = self.recorder.closed.is_set() and self.recorder.closed_ok
        if not closed:
            print("hub: recording did not stop in time: its last files are left as they are, and found from before "
                  "at the next start", file=sys.stderr, flush=True)
        return closed

    async def stop(self):
        self.stopping = True
        self.workshop.stop()
        await self._stop_voice()
        pending = [*self.tasks, *self.sending, *(t for t in (self.replay_task, self.update_task, self.updater.task, self.workshop.task) if t)]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        if self.fake:
            await self.fake.stop()
        await self._close_recorder()
        self.insights.flush()
        started = self.running is not None and self.running.started_ms is not None
        if started:   # a Hub that never took its port was never the one running, and leaves the last one's marker
            self.timeline.add("hub", "hub.stopping", {"pid": os.getpid()}, wall_ms(), persist=True)
        self.timeline.close()
        if started:
            self.running.stopped()
