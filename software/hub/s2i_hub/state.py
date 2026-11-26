"""What the Hub knows about one gateway and its nodes, derived only from received packets.

Every change worth showing comes back as a note (kind, detail) for the timeline.
Unknown and Stale are separate from offline: losing the gateway says nothing about a node."""
from collections import deque
from datetime import datetime
import math

from . import protocol
from .care import STILL_M, CareWatch
from .gestures import SEATED_FROM_M, WaveDetector
from .hands import SEATED_HEAD, Hands
from .health import LinkHealth
from .people import People, Steady
from .parts import parts as body_parts
from .rest import RestWatch
from .postures import FLOOR, Bodies, Facing, Postures
from . import presence as learned
from .stature import Statures
from .tracker import Tracker, keeps_still, summarise
WAVE_AFTER_SWAP_MS = 3000   # no wave this soon after standing up or sitting down: the arms move getting up, and on 11/3
# one was heard 2 s after a stand-up was read
from .rooms import DEFAULT_RADAR, in_room
from .routines import Routines
from .services import RoomServices
from .settings import DEFAULTS, sensing_off
from .zones import EMPTY, MARGIN_M as ZONE_MARGIN_M, UNKNOWN, ZoneEngine, contains

TOP_NEAR_M = .45         # sitting closer than SEATED_FROM_M, a wave takes the highest point this near the track (_top_near):
                         # a hand held up or waving sitting was 0.11 to 0.40 m from the body on 11/5
STALE_MS = 5000          # SRS-03: no report for 5 s
WALL_MARGIN_M = .3       # tracks wander a little past a wall someone is standing at
FOLLOWED_M, FOLLOWED_MS = 1.0, 30_000   # a track this close to where someone inside was last seen, this recently, is them
SAME_TRACK_MS = 2000     # a track number back within this is the same track, wherever the tracker has moved it
FRAME_EXPIRY_MS = 2000   # a position older than this is not shown
CLOUD_PARTS_MS = 500     # a frame's point cloud parts come together; one still short of a part by then is let go
CLOUD_FRESH_MS = 1000    # a cloud older than this says nothing about what is in an area now
CLOUDLESS_MS = 2000      # (tracking.own_tracker) no whole cloud for this long: the node sends none, and the radar's own
                         # tracks are used as they are
FILL_AFTER_MS = 1000     # (tracking.own_fill) the chip with no track at all this long, while our own tracker has one...
FILL_FRAMES = 25         # ...with points in this many frames (2 s), confirmed: that one is shown. On 11/10, 11/12 and 11/5
                         # the camera saw someone for 5 to 24 s with points on the radar and the chip had no track at all
FILL_RECENT_MS = 1000    # ...and points of its own this recently...
FILL_NEAR_MM = 800       # ...and beginning this near where the chip last had a track: someone it lost. Filled where the
                         # camera saw someone, it was within 0.66 m in 14 of 17 times (78 s in all, 5 s lost here); filled
                         # in a room the camera saw empty, it was 1.09 m away or more all 25 times. And only inside the
                         # chip's staticBoundaryBox (tracker.STATIC_BOX), where it would keep someone still itself: on
                         # 11/11 and 11/18 every one filled in after people had gone was 0.1 to 0.4 m past its side, on
                         # their way out of the door
FILL_IDS = range(200, 230)   # the numbers it is shown under, clear of the chip's and of the node's summaries
INFO_WAIT_MS = 3000
BOOT_KEY_FROM = (0, 3, 21)   # the first gateway software that sends BOOT_KEY after its GATEWAY_INFO
LINK_AHEAD_FROM = (0, 3, 21) # the first that says a radar link's numbers ahead of its frames (transport.c, B-158)
KEY_ASKS = 5                 # times INFO is asked for again on one link for a BOOT_KEY that has not come


def version_tuple(text):
    try:
        return tuple(int(part) for part in str(text).split(".")[:3])
    except ValueError:
        return ()
FPS_WINDOW_MS = 3000
MOTION_FRESH_MS = 5000   # the node reports hand motion only from the software that added it
REST_KINDS = ("bed", "seat", "sofa")
BARELY_MOVING_MS = 30 * 60_000  # someone staying this close to one spot this long
RESTING_MS = 12 * 3_600_000   # how long someone last seen in a bed or chair is taken to still be there
ROSE_MS = 5000           # a track that began there has to last this long to say they got up
REST_MARGIN_M = .8       # how far from a bed or chair such a track can begin
SHOWN_VACANT_MS = 30_000 # the same in practice and on the demo timer, for people watching and waiting
VACANT_MS = 600_000      # ten quiet minutes before a room counts as vacant; a still guest can lose their track
PRACTICE_ASK_S, PRACTICE_TELL_S = 6, 15   # practice is watched by people waiting for it
PRACTICE_SHORTEN = 60    # a minute of a routine's wait is a second in practice
DOOR_MARGIN_M = .6
RULES_LOW_M = .17        # the height rules were tuned taking the radar to be 1.46 m up, as measured on 10/31. On 11/4 it
                         # measured 1.63 m, and a sitter's track height near the desk shows no step since 10/31, so it
                         # was that high all along. The rules are handed the radar this much lower, which reads heights
                         # as they were tuned on, until they are tuned again on true heights. What is shown is true.


def placed(target, radar):
    """A track in room coordinates, given where the radar stands. Records keep the radar's own numbers."""
    turn = math.radians(radar["heading"])
    across, along = math.cos(turn), math.sin(turn)
    x, y = target.get("x_mm", 0), target.get("y_mm", 0)
    vx, vy = target.get("vx_mm_s", 0), target.get("vy_mm_s", 0)
    return {**target, "x_mm": round(x * across - y * along + radar["x"] * 1000), "y_mm": round(x * along + y * across + radar["y"] * 1000),
            "vx_mm_s": round(vx * across - vy * along), "vy_mm_s": round(vx * along + vy * across)}


def placed_point(point, radar):
    """A point, as the protocol lists it, in room coordinates. Its height stays the radar's, as a track's does."""
    x, y, z, speed, snr = point
    where = placed({"x_mm": x, "y_mm": y}, radar)
    return [where["x_mm"], where["y_mm"], z, speed, snr]
HALF_SEQ = 0x80000000


class Node:
    def __init__(self):
        self.reset()

    def reset(self):
        self.link = None
        self.diag = None
        self.status = None
        self.epoch = None        # the gateway's count of its connections to this node, from its diagnostics
        self.boot_id = None
        self.last_report_ms = 0
        self.stale = False

    def snapshot(self, connected):
        if not connected or self.link is None:
            state = "unknown"
        elif self.link == "disconnected":
            state = "offline"
        elif self.link == "connecting":
            state = "connecting"
        else:
            state = "stale" if self.stale else "online"
        return {"state": state, "link": self.link, "diag": self.diag, "status": self.status}



class _AsGiven:
    """Steady when our own tracker gives the tracks: nobody to hold"""
    @staticmethod
    def among(targets, *args, **kwargs):
        return targets

    @staticmethod
    def holding(track):
        return False


AS_GIVEN = _AsGiven()

def _open_concerns(care, rest):
    """Every concern open now: (rule, track, zone) -> "check" or "alert", keyed as care.concern_key keys notes."""
    out = {(None, track, None): watch.stage for track, watch in care.watches.items() if watch.stage in ("check", "alert")}
    if care.called_ms is not None:
        out[(None, None, None)] = "alert"   # a call for help out loud
    for stay in rest.stays.values():
        if stay.stage in ("check", "alert"):
            out[(stay.rule, None, stay.zone["zone"])] = stay.stage
    if rest.up and rest.up["stage"] in ("check", "alert"):
        out[("night", None, None)] = rest.up["stage"]
    return out


FOUND_M = 0.5   # someone held by a bed this near where one was lost in it is them found again, or in their place
NEW_RUN_BACK = 3   # the radar's frame numbers back by this many or more: it started again
TOGETHER_MS = 10_000   # two tracks seen together this lately are two people: one is not the other found again


def _found_again(lost, here, areas):
    """Whether one lost in a bed is held by a bed again: someone seen in one now within FOUND_M of where they were
    last seen, who was not in a bed beside them when they were lost; with no last place known, someone in the bed they
    were lost in. Two in one bed are two, however near."""
    zone_id, _, at, others = lost
    for track, last in here:
        if track in others:
            continue
        x, y = last.get("x_mm", 0) / 1000, last.get("y_mm", 0) / 1000
        if at is None:
            if zone_id in areas and contains(areas[zone_id], x, y, ZONE_MARGIN_M):
                return True
        elif math.hypot(x - at[0], y - at[1]) <= FOUND_M:
            return True
    return False


class GatewayState:
    def __init__(self, gateway_id, kind, address="", zones=(), settings=DEFAULTS, radar=DEFAULT_RADAR, outline=None):
        self.id = gateway_id
        self.radar_pose = radar
        self.outline = outline    # the walls of a room someone has drawn
        self.bed_tracks = set()   # the tracks in a bed, all the bed areas as one, as the rules have heard (_for_rules)
        self.bed_lost = set()     # (bed area, track, where, others then) lost in it while someone else was in a bed
        self.radar_frame = None   # the radar's last frame number, to know a new run of it by
        self.radar_away = False   # the radar's link went: its next frame is of a new run
        self.together = {}        # (track, track), the lower first: when they were last seen in one frame
        self.tracing = False      # someone is walking the walls, which may not be where they were drawn
        self.anchor = None        # (x, y, t_ms) where someone has been staying
        self.rested_ms = None     # when a track ended in a bed or chair
        self.rest_zone = None     # and which
        self.rest_tracks = {}     # track id: when a track began there
        self.tracks_seen = set()  # who was in the last frame
        self.framed = False       # frames have come at some time, so their stopping means something
        self.beyond_ms = None     # when something was last seen past the walls
        self.indoors = {}         # track id: (t_ms, x, y) of those known to have come from inside the walls
        self.kind = kind          # gateway, simulator or replay
        self.address = address
        self.connected = False
        self.connected_ms = 0
        self.board = None         # the board this link's IDENTITY named (the Hub sets it), None until it does (B-057)
        self.info_ms = None       # when the last GATEWAY_INFO came: what it says is this link's only if after connected_ms
        self.key_asks = 0         # INFO asked for again on this link for its BOOT_KEY (B-029)
        self.info_held = False    # the Hub holds this link's GATEWAY_INFO until its IDENTITY (B-028)
        self.error = "Waiting for gateway"
        self.boot_id = None
        self.seq = None
        self.uptime_ms = 0
        self.restarts = 0
        self.packets = self.gaps = self.duplicates = self.out_of_order = 0
        self.invalid = self.unknown = 0
        self.last_packet_ms = 0
        self.health = None
        self.light_ack = None
        self.frame = None
        self.frame_motion = None   # the radar node's motion summary in the tracks packet that made the frame
        self.cloud = self.cloud_parts = None   # the last whole point cloud, and the frame's parts so far
        self.hands = Hands()
        self.bodies = Bodies()
        self.facing = Facing()
        self.source = None
        self.frame_times = deque()
        self.awaiting_frame = False
        self.restart = None
        self.settled = None       # the last version seen confirmed, which a trial goes back to
        self.radar = Node()
        self.light = Node()
        self.speaker = Node()   # the speaker's audio node, from gateway 0.3.17
        self.link_health = LinkHealth()
        self.zones = ZoneEngine(zones)
        self.waves = {}          # track id: its own detector, for each track the node speaks of
        self.rate = 1.0          # frames a second over 10, from the radar's frame period; counts of frames scale with it
        self.steady = Steady()
        self.people = People()
        self.presence = learned.Presence()   # the learned check on People's choice (tracking.learned)
        self.own = None          # our own tracker on the point cloud (tracking.own_tracker), made when first used
        self.held = None         # (own) a frame's tracks waiting for its cloud, with what came meanwhile
        self.renumber_notes = []  # what the care watch said as the radar's numbers started again, for the next notes
        self.cloud_seen_ms = None   # (own) when a frame's whole cloud last came
        self.fill = None         # (own_fill) our own tracker, run on every cloud to stand in when the chip has nobody
        self.fill_ids = {}       # (own_fill) its track number: the number it is shown under
        self.chip_none_ms = None   # (own_fill) since when the chip has had no track
        self.chip_last = []      # (own_fill) where the chip's tracks were the last time it had any (x_mm, y_mm)
        self.fill_on = None      # (own_fill) the track of ours being shown in its place
        self.statures = Statures()           # each person's own head and body heights
        self.postures = Postures()
        self.motion_ms = None
        self.someone_ms = None
        self.watching_since_ms = None
        self.settings = settings
        self.care = CareWatch()
        self.rest = RestWatch(settings, shorten=PRACTICE_SHORTEN if kind == "simulator" else 1)   # beds and sofas
        self.configure_care()
        self.services = RoomServices(settings)
        self.routines = Routines(settings, shorten=PRACTICE_SHORTEN if kind == "simulator" else 1, practice=kind == "simulator")
        self._reset_info()

    def open_concerns(self):
        """The concerns the Hub has open now, for the voice and the strip to follow (see Assistant.sync)."""
        return _open_concerns(self.care, self.rest)

    def configure_care(self):
        care = self.settings["care"]
        practice = self.kind == "simulator"
        self.care.configure(care["check_s"], care["alert_s"], PRACTICE_ASK_S if practice else care["abrupt_check_s"], PRACTICE_TELL_S if practice else care["abrupt_alert_s"])

    def _unobserved(self, now_ms):
        self.watching_since_ms = None
        self.anchor = None
        # The night path's light no longer by track numbers: frames stopped, whoever lit it may come back under another
        # number and another under theirs, before a new run of the radar is known (its new link said late). Its time
        # holds; back in that bed under that number, someone else put it out after 13 s (review 37A).
        self.services.forget_tracks()
        self.rest_tracks, self.tracks_seen = {}, set()
        resting = next((z for z in self.zones.zones for (zone, _), presence in self.zones.present.items()
                        if presence.confirmed and z["id"] == zone and z["kind"] in REST_KINDS), None)
        if resting:
            self._rested_in(resting, now_ms)
        return self.zones.no_data(now_ms) + self.care.no_data() + self.rest.no_data() + self.routines.blind()

    def _rested_in(self, zone, now_ms):
        self.rested_ms = now_ms
        self.rest_zone = zone

    def forget_rest(self):
        self.rested_ms = self.rest_zone = None
        self.rest_tracks = {}

    def _got_up(self, targets, now_ms):
        """Only a track that began where someone was resting says they got up. A blip does not last, and somebody else
        coming and going says nothing about them."""
        before, self.tracks_seen = self.tracks_seen, {target["id"] for target in targets}
        if self.rested_ms is None:
            return
        known, self.rest_tracks = self.rest_tracks, {}
        for target in targets:
            began = known.get(target["id"])
            if began is None and target["id"] not in before and contains(self.rest_zone, target["x_mm"] / 1000, target["y_mm"] / 1000, REST_MARGIN_M):
                began = now_ms
            if began is None:
                continue
            self.rest_tracks[target["id"]] = began
            if now_ms - began >= ROSE_MS:
                self.forget_rest()
                return

    def reporting(self, now_ms):
        """Are frames arriving? Without them nothing can be said about the room, not even that it is empty."""
        return self.watching_since_ms is not None and self._frame_is_fresh(now_ms)

    def occupancy(self, now_ms):
        """Occupied, vacant or not sure, and for how long the room has looked that way. A room does not empty by itself:
        anyone leaving a bed or chair is seen somewhere else on the way out, and without that the radar has only lost
        someone keeping still. Calling a sleeping guest's room empty is the worst thing this can say."""
        if not self.reporting(now_ms):
            return {"state": "unknown", "since_ms": None}
        vacant_ms = SHOWN_VACANT_MS if self.kind == "simulator" or self.settings["demo_timer"] else VACANT_MS
        if self.rested_ms is not None and now_ms - self.rested_ms < RESTING_MS:
            if self.rested_ms >= self.watching_since_ms:
                return {"state": "occupied", "since_ms": self.someone_ms, "resting": True}
            if self.someone_ms < self.watching_since_ms or now_ms - self.someone_ms >= vacant_ms:
                return {"state": "unknown", "since_ms": None}  # blind since then, so they may have gone
            return {"state": "occupied", "since_ms": self.someone_ms}
        if self.someone_ms is not None and now_ms - self.someone_ms < vacant_ms:
            return {"state": "occupied", "since_ms": self.someone_ms}
        quiet_from = max(self.someone_ms or 0, self.watching_since_ms, self.beyond_ms or 0)
        return {"state": "vacant", "since_ms": quiet_from} if now_ms - quiet_from >= vacant_ms else {"state": "unknown", "since_ms": None}

    def _in_bed_area(self, now_ms):
        """Anyone in a bed area in the frame now, held by it yet or not: by the bed's edge, held by a walkway drawn over
        it before the bed had them, they were taken for up (review 27A). Only for the morning rule to wait on:
        one frame of it after getting out of bed is not being back in it (review 28A)."""
        if not self._frame_is_fresh(now_ms) or not self.frame:
            return False
        beds = [zone for zone in self.zones.zones if zone.get("kind") == "bed"]
        return any(contains(zone, target["x_mm"] / 1000, target["y_mm"] / 1000, ZONE_MARGIN_M)
                   for target in self.frame.get("targets") or () for zone in beds)

    def _in_bed(self):
        """A track held by a bed area, last seen in it, any of them (two can be drawn over each other). Not the area's
        own state, which stays occupied EMPTY_MS after the last one left: out of the only bed and then out of sight, up
        was let go in those seconds (review 24A). By where it was last seen, not whether it is seen this very
        frame: a moment unseen in the larger of two beds took someone out of the smaller for up (review 25A)."""
        beds = {zone["id"]: zone for zone in self.zones.zones if zone.get("kind") == "bed"}
        for (zone_id, _), presence in self.zones.present.items():
            zone = beds.get(zone_id)
            last = presence.last or {}
            if zone and presence.confirmed and contains(zone, last.get("x_mm", 0) / 1000, last.get("y_mm", 0) / 1000,
                                                        ZONE_MARGIN_M):
                return True
        return False

    def _outside_tracks(self, now_ms):
        """The tracks in the frame now outside every bed area, by the margin a track must clear to leave one."""
        if not self._frame_is_fresh(now_ms) or not self.frame or not self.frame.get("targets"):
            return set()
        beds = [zone for zone in self.zones.zones if zone.get("kind") == "bed"]
        return {target.get("id") for target in self.frame["targets"]
                if not any(contains(zone, target["x_mm"] / 1000, target["y_mm"] / 1000, ZONE_MARGIN_M) for zone in beds)}

    def _outside_beds(self, now_ms):
        """Someone in the frame now outside every bed area."""
        return bool(self._outside_tracks(now_ms))

    def _up_out_of_bed(self, now_ms):
        """Someone seen now outside every bed area, with every bed known empty: for the morning rule, up (B-095). Known
        empty, not only not occupied: the first frame after a link came back, its bed still unknown, read someone lying
        in it as up, and nothing took that back once the bed said occupied (review 19B). Outside by where they
        are, with the margin a track must clear to leave an area, not by the area that holds them: one not yet held by
        the bed they are in is in it all the same."""
        beds = [zone for zone in self.zones.zones if zone.get("kind") == "bed"]
        if any(self.zones.state.get(zone["id"]) != EMPTY for zone in beds):
            return False
        return self._outside_beds(now_ms)

    def _anchor(self, targets, now_ms):
        if not targets:
            return
        if not self.settings["routines"]["night_on"]:
            self.anchor = None  # how long someone kept still is mostly sleep, not counted unless they have agreed
            return
        x, y = targets[0]["x_mm"] / 1000, targets[0]["y_mm"] / 1000
        if self.anchor is None or math.hypot(x - self.anchor[0], y - self.anchor[1]) > STILL_M:
            self.anchor = (x, y, now_ms)

    def barely_moving(self, now_ms):
        """In the room for a long while in almost one place, which is where a sensor that needs movement gets it wrong."""
        return self.settings["routines"]["night_on"] and self.anchor is not None and self.occupancy(now_ms)["state"] == "occupied" and now_ms - self.anchor[2] >= BARELY_MOVING_MS

    def _reset_info(self):
        self.version = None
        self.confirmed = None
        self.build_id = None
        self.boot_key = None      # the hash of the key its running software is signed with (BOOT_KEY, 0.3.21 on)
        self.info_silent = False

    def new_layout(self, zones, now_ms):
        """Areas start over, so what the rules were following in the old ones ends with them."""
        kept = next((zone for zone in zones if self.rest_zone and zone["id"] == self.rest_zone["id"]), None)
        if kept:
            self.rest_zone = kept
        else:
            self.forget_rest()
        notes = self.zones.no_data(now_ms)
        self.zones.set_zones(zones)
        notes += self.routines.layout(zones)
        notes += self.rest.layout(zones, now_ms)
        return self._serve(notes, now_ms)

    def wants_info(self):
        """Ask once per connection; ask again while an image that answers is unconfirmed, and, a few times, while one
        that sends BOOT_KEY (0.3.21 on) has not yet: lost from a batch, it left the board refused a USB write until the
        link was made again (review 10, B-029)."""
        if self.version is not None and self.confirmed is False:
            return True
        if self.boot_key is None and self.version and version_tuple(self.version) >= BOOT_KEY_FROM and self.key_asks < KEY_ASKS:
            self.key_asks += 1
            return True
        return False

    def connection(self, connected, now_ms, detail=""):
        notes = []
        if connected and not self.connected:
            self.connected_ms = now_ms
            self.info_silent = False   # whether this link's gateway answers is for this link to say (B-154)
            self.error = ""
            notes.append(("link.connected", {"address": self.address}))
        elif not connected:
            if self.connected:
                notes.append(("link.lost", {"reason": detail}))
                self.link_health.lost(now_ms)
            # What the gateway said of its nodes held for that connection only. Kept, a light strip that stayed connected
            # to the gateway through a 4 s Wi-Fi drop on 11/18 was never reported again, and took no commands for two hours.
            self.radar.link = self.light.link = self.speaker.link = None
            self.error = detail
            notes += self._unobserved(now_ms)
        if connected != self.connected:
            # which board is at the other end, and which key started it, are said again on every link (B-029, B-057)
            self.board = None
            self.boot_key = None
            self.key_asks = 0
        self.connected = connected
        return self._serve(notes, now_ms)

    def packet(self, p, now_ms):
        if p.get("kind") == protocol.TARGETS and "raw_count" not in p:
            # how many tracks the radar itself gave inside the walls, counted as it came, before our own tracker or
            # anything else made the frame's tracks: what the care rules go by to know someone was alone (review of
            # P3X: our own tracker's one track stood for the chip's two, and by numbers, two that kept changing theirs
            # were never two)
            p = {**p, "raw_count": sum(1 for target in p.get("targets") or () if self._inside_walls(target))}
        if self._waits_for_cloud() or self.held is not None:
            return self._own_packet(p, now_ms)
        return self._one(p, now_ms)

    def _waits_for_cloud(self):
        tracking = self.settings["tracking"]
        return bool(tracking.get("own_tracker") or tracking.get("own_summaries") or tracking.get("own_fill"))

    def _one(self, p, now_ms):
        notes = self._packet(p, now_ms)
        moved, self.renumber_notes = self.renumber_notes, []
        return self._serve(moved + notes + self._review(now_ms), now_ms)

    def _own_packet(self, p, now_ms):
        """tracking.own_tracker: the tracks are made here from the point cloud (tracker.py), so a frame's tracks packet
        waits for its cloud, and so does whatever comes meanwhile, kept in order (a packet behind one already had would
        be dropped as out of order)."""
        notes = []
        on = self._waits_for_cloud()
        live = p.get("kind") == protocol.TARGETS and p.get("source") == "live_radar" and "invalid" not in p
        if self.held is not None and (live or not on or now_ms - self.held["t_ms"] > CLOUD_PARTS_MS):
            notes += self._let_go()
        if live and on:
            self.held = {"p": p, "t_ms": now_ms, "seen": set(), "parts": None, "points": [], "after": []}
            return notes
        if self.held is None:
            return notes + self._one(p, now_ms)
        held = self.held
        held["after"].append((p, now_ms))
        if (p.get("kind") == protocol.POINTS and "invalid" not in p and p.get("frame") == held["p"]["frame"]
                and p["part"] not in held["seen"]):
            held["seen"].add(p["part"])
            held["parts"] = p["parts"]
            held["points"] += p["points"]
            if len(held["seen"]) == held["parts"]:
                notes += self._let_go()
        return notes

    def _let_go(self):
        held, self.held = self.held, None
        p, now_ms = held["p"], held["t_ms"]
        if held["parts"] is not None and len(held["seen"]) == held["parts"]:
            self.cloud_seen_ms = now_ms
        clouds = self.cloud_seen_ms is not None and now_ms - self.cloud_seen_ms <= CLOUDLESS_MS
        paused = sensing_off(self.settings) and self.kind != "replay"
        tracking = self.settings["tracking"]
        if clouds and not paused and tracking.get("own_tracker"):
            p = self._own_frame(p, held["points"], now_ms)
        elif clouds and not paused:
            if tracking.get("own_fill"):
                p = self._fill(p, held["points"], now_ms)
            if tracking.get("own_summaries"):
                p = self._own_summaries(p, held["points"])
        notes = self._one(p, now_ms)
        for q, t_ms in held["after"]:
            notes += self._one(q, t_ms)
        return notes

    def _own_frame(self, p, points, now_ms):
        """The frame's tracks and their summaries from our own tracker, which is told who the posture rules read on the
        floor (someone down is held where they went down)."""
        if self.own is None:
            self.own = Tracker(self.radar_pose["height"])
        self.own.radar_h = self.radar_pose["height"]
        floor = {track for track, entry in self.postures.tracks.items() if entry.posture == FLOOR}
        targets, motions = self.own.frame(now_ms, points, floor)
        return {**p, "targets": targets, "motions": motions, "motion": motions[0] if motions else None, "own": True}

    def _fill(self, p, points, now_ms):
        """tracking.own_fill: the chip's tracks as they are; but when it has had none at all for FILL_AFTER_MS and our own
        tracker, run on every cloud, has a confirmed track with points in FILL_FRAMES frames, inside the chip's
        staticBoundaryBox and within FILL_NEAR_MM of where the chip last had one, that one is shown, until the chip has a
        track again (one beginning where it was takes over what was known of them, as any new track does).
        It is held on the floor only if the posture rules heard that person go down from standing (Postures.down_heard),
        or their own points put them there (Postures.sunk, review of P3BF): tracks held down without either were the
        people too many on 11/11."""
        if self.fill is None:
            self.fill = Tracker(self.radar_pose["height"])
        self.fill.radar_h = self.radar_pose["height"]
        down = set()
        for own, shown in self.fill_ids.items():
            entry = self.postures.tracks.get(shown)
            if entry is not None and entry.posture == FLOOR and (entry.down_heard or entry.sunk):
                down.add(own)
        targets, motions = self.fill.frame(now_ms, points, down)
        if p.get("targets"):
            self.chip_none_ms = None
            self.chip_last = [(t.get("x_mm", 0), t.get("y_mm", 0)) for t in p["targets"]]
            self.fill_on = None
            return p
        self.chip_none_ms = self.chip_none_ms if self.chip_none_ms is not None else now_ms
        if now_ms - self.chip_none_ms < FILL_AFTER_MS:
            return p
        tracks = {t.id: t for t in self.fill.tracks}
        # with points of its own lately: a track kept for someone keeping still, with none, is often nobody left behind
        # (filled in with no such limit, rooms the camera saw empty showed someone in 4.17% of frames, not 3.01%)
        ready = [(t, m) for t, m in zip(targets, motions)
                 if tracks[t["id"]].frames_seen >= FILL_FRAMES and now_ms - tracks[t["id"]].seen_ms <= FILL_RECENT_MS
                 and keeps_still(t["x_mm"] / 1000, t["y_mm"] / 1000)]
        kept = [(t, m) for t, m in ready if t["id"] == self.fill_on]
        if not kept:   # a new one only where the chip lost someone: one elsewhere was a reflection, as often as not
            kept = [(t, m) for t, m in ready
                    if any(math.hypot(t["x_mm"] - x, t["y_mm"] - y) <= FILL_NEAR_MM for x, y in self.chip_last)]
        if not kept:
            self.fill_on = None
            return p
        target, motion = max(kept, key=lambda tm: tracks[tm[0]["id"]].frames_seen)
        self.fill_on = target["id"]
        if target["id"] not in self.fill_ids:
            used = set(self.fill_ids.values())
            self.fill_ids[target["id"]] = next((n for n in FILL_IDS if n not in used), FILL_IDS[0])
            self.fill_ids = {k: v for k, v in self.fill_ids.items() if k in tracks}
        shown = self.fill_ids[target["id"]]
        motion = {**motion, "track": shown}
        return {**p, "targets": [{**target, "id": shown}], "motions": [motion], "motion": motion, "own": True, "filled": True}

    @staticmethod
    def _own_summaries(p, points):
        """tracking.own_summaries: for the wave detector only, each chip track summed up here from the points nearest it
        alone. The node sums up every point within NEAR_M of a track, so whoever is beside them lends them their arm: of
        31 waves outside wave steps, 23 came while two or three people were in the class on 11/18. Postures, People and
        the floor keep the node's own: given only the nearest points, the second of two chip tracks on one person
        sitting kept their legs alone, read on the floor and was told about (11/11 17:07)."""
        targets = [t for t in p.get("targets") or []]
        if not targets:
            return {**p, "wave_motions": []}
        own = {t["id"]: [] for t in targets}
        for point in points:
            nearest = min(targets, key=lambda t: (point[0] - t.get("x_mm", 0)) ** 2 + (point[1] - t.get("y_mm", 0)) ** 2)
            own[nearest["id"]].append(point)
        ordered = sorted(targets, key=lambda t: math.hypot(t.get("x_mm", 0), t.get("y_mm", 0)))
        return {**p, "wave_motions": [summarise(t, own[t["id"]]) for t in ordered]}

    def _serve(self, notes, now_ms):
        """Rules read the same notes the timeline gets, and their decisions join them: the night path each one's way
        in and out of the beds (_for_each), the routines the room's (_for_rules)."""
        if not notes:
            return notes
        minute = self._minute(now_ms)
        held = self._bed_held()
        each = self._for_each(notes, self.bed_tracks, held)
        room = self._for_rules(notes, held)
        # the tracks in the frame these notes came with, if they did: going into a bed is whoever was up only under
        # their own track, or into their bed while they are seen nowhere else (Routines.back_how)
        seen = ({target["id"] for target in self.frame["targets"]} if self.frame and self.frame["t_ms"] == now_ms else None)
        return (notes + [note for kind, detail in each for note in self.services.note(kind, detail, now_ms, minute)]
                + [note for kind, detail in room for note in self.routines.note(kind, detail, now_ms, minute, seen)])

    def _bed_held(self):
        beds = {zone["id"] for zone in self.zones.zones if zone.get("kind") == "bed"}
        return {track for (zone_id, track), presence in self.zones.present.items() if zone_id in beds and presence.confirmed}

    @staticmethod
    def _for_each(notes, before, held):
        """The notes the night path hears: of the bed areas, each one's first into a bed and out of the last, all of
        them as one bed for that one (two can be drawn over each other: out of one, in the other, is not getting up,
        Review 26A). Someone else's getting up, the resident still in bed, is a way to light all the same:
        with the beds as one for the room, the second one out of bed went in the dark (review of 11/23)."""
        bed = [i for i, (kind, detail) in enumerate(notes) if kind in ("zone.entered", "zone.left") and detail.get("kind") == "bed"]
        if not bed:
            return notes
        keep, into, out = set(), set(), {}
        for i in bed:
            kind, detail = notes[i]
            track = detail.get("track")
            if kind == "zone.entered" and track not in before and track not in into:
                keep.add(i)
                into.add(track)
            elif kind == "zone.left" and track not in held:
                out[track] = i   # out of the last bed holding it
        keep |= set(out.values())
        return [note for i, note in enumerate(notes) if i not in bed or i in keep]

    def _for_rules(self, notes, held):
        """The notes the routines hear: of the bed areas, all of them as one bed for the room, only the first one into a
        bed of a room with nobody in one, and the last one out, once a frame. History has each; the rules took one of
        two beds drawn over each other for the bed, and out of it, still in the other, ended the night in bed and was
        taken for up (review 26A); and their night is the room's, so someone else out of another bed ended it
        with the resident still in theirs (review 27A).

        The last one out is lost in bed, for the rules, if anyone was lost in a bed since and not found in it again:
        the resident lost in theirs and someone else out of another in the same frame, the last of the two the rules
        heard was the one up, and the night in bed ended (review 28A)."""
        bed = [i for i, (kind, detail) in enumerate(notes) if kind in ("zone.entered", "zone.left") and detail.get("kind") == "bed"]
        beds = [notes[i] for i in bed]

        def only(index=None, note=None):   # the notes in their order, of the bed areas' only the one at index
            return [note if i == index else n for i, n in enumerate(notes) if i not in bed or i == index]
        if not bed and held == self.bed_tracks:
            return notes
        areas = {zone["id"]: zone for zone in self.zones.zones}
        someone_before = bool(self.bed_tracks)
        self.bed_tracks = set(held)
        for kind, detail in beds:
            if kind == "zone.left" and detail.get("lost"):
                track = detail.get("track")
                last, gone_ms = self.zones.departed.get((detail.get("zone"), track)) or ({}, None)
                at = (last["x_mm"] / 1000, last["y_mm"] / 1000) if "x_mm" in last and "y_mm" in last else None
                # with those in a bed beside them before they went, who are someone else: the second in a bed 0.44 m
                # away, held all along, was taken for the first found (review 31A). Before they went, not
                # before their leaving was said a second later: one in their place in that second was taken for
                # someone beside them (review 32A).
                # And anyone seen with them in the TOGETHER_MS before they went, in a bed then or not: a visitor by
                # the bed, seen with the resident, into the bed after they went, was taken for them found (review
                # 33A); and by the last frame they were seen in alone, a visitor missed in that one frame was
                # (review 34A).
                others = frozenset(other for (zone_id, other), presence in self.zones.present.items()
                                   if other != track and presence.confirmed and areas.get(zone_id, {}).get("kind") == "bed"
                                   and (gone_ms is None or presence.first_ms < gone_ms)) | self._seen_with(track, gone_ms)
                self.bed_lost.add((detail.get("zone"), track, at, others))
        # found again: someone held by a bed now, where one was last seen lost in it, once the whole frame is in. By
        # where they are, not by the areas touching: someone into the far end of a bed drawn 20 cm over the resident's
        # was taken for the resident found (review 29A); and checked as each one came in, a new track in the
        # same frame as the old one's loss, in the same place, was not taken for them (review 30A)
        if self.bed_lost:
            seen = {target.get("id") for target in (self.frame or {}).get("targets") or ()}
            here = [(track, presence.last) for (zone_id, track), presence in self.zones.present.items()
                    if presence.confirmed and presence.last and areas.get(zone_id, {}).get("kind") == "bed" and track in seen]
            self.bed_lost = {lost for lost in self.bed_lost if not _found_again(lost, here, areas)}
        if not someone_before and self.bed_tracks:
            first = next((i for i in bed if notes[i][0] == "zone.entered"), None)
            return only(first, notes[first] if first is not None else None)
        if someone_before and not self.bed_tracks:
            out = [i for i in bed if notes[i][0] == "zone.left"]
            lost = bool(self.bed_lost) or any(notes[i][1].get("lost") for i in out)
            self.bed_lost = set()
            if not out:
                return only()
            last = next((i for i in out if notes[i][1].get("lost")), out[-1])
            return only(last, ("zone.left", {**notes[last][1], "lost": True}) if lost else notes[last])
        if not self.bed_tracks:
            self.bed_lost = set()
        return only()

    @staticmethod
    def _minute(now_ms):
        when = datetime.fromtimestamp(now_ms / 1000)
        return when.hour * 60 + when.minute

    def _lapsed(self, now_ms):
        """Frames stopped. A tick usually sees it first, but a frame can arrive before one does, as when a computer wakes."""
        return self._unobserved(now_ms) if self.watching_since_ms is not None and not self._frame_is_fresh(now_ms) else []

    def _review(self, now_ms):
        return self._lapsed(now_ms) + self.link_health.review(now_ms, connected=self.connected, link=self.radar.link,
                                                              stale=self.radar.stale, last_packet_ms=self.last_packet_ms)

    def _packet(self, p, now_ms):
        if "invalid" in p:
            self.invalid += 1
            self.error = p["invalid"]
            return []
        notes = []
        boot, seq = p["gateway_boot_id"], p["gateway_seq"]
        if self.boot_id is not None and boot != self.boot_id:
            notes += self._rebooted(p, now_ms)
        elif self.boot_id is not None:
            delta = (seq - self.seq) & 0xFFFFFFFF
            if delta == 0:
                self.duplicates += 1
                return notes
            if delta >= HALF_SEQ:
                self.out_of_order += 1
                return notes
            self.gaps += delta - 1
        self.boot_id, self.seq = boot, seq
        self.uptime_ms = p["gateway_uptime_ms"]
        self.last_packet_ms = now_ms
        self.packets += 1
        if p.get("unknown"):
            self.unknown += 1
            return notes
        kind = p["kind"]
        if kind == protocol.TARGETS:
            notes += self._targets(p, now_ms)
        elif kind == protocol.NODE_STATUS:
            notes += self._node_status(p, now_ms)
        elif kind == protocol.GATEWAY_STATUS:
            self.health = {k: p[k] for k in protocol.HEALTH_FIELDS}
        elif kind == protocol.BLE_DIAGNOSTICS:
            notes += self._diagnostics(p, now_ms)
        elif kind == protocol.GATEWAY_INFO:
            notes += self._info(p, now_ms)
        elif kind == protocol.BOOT_KEY:
            self.boot_key = p["boot_key"]
        elif kind == protocol.LIGHT_ACK:
            self.light_ack = {"seq": p["command_seq"], "result": p["result"], "t_ms": now_ms}
        elif kind == protocol.POINTS:
            self._points(p, now_ms)
        return notes

    def _points_in(self, zone_id, now_ms):
        """How many of the radar's points in the latest whole cloud are in this area, or None without a recent cloud
        (a node from before 11/2 sends none, and a frame short of a part is never kept)."""
        cloud = self.cloud
        zone = next((z for z in self.zones.zones if z["id"] == zone_id), None)
        if cloud is None or zone is None or now_ms - cloud["t_ms"] > CLOUD_FRESH_MS:
            return None
        return sum(contains(zone, point[0] / 1000, point[1] / 1000) for point in cloud["points"])

    def _points(self, p, now_ms):
        """A frame's point cloud is kept once every part has come, in room coordinates like the tracks, with any raised
        hand of those shown. A frame short of a part is never shown, and nothing is kept while watching is paused, as for
        the tracks."""
        if sensing_off(self.settings) and self.kind != "replay":
            self.cloud = self.cloud_parts = None
            return
        if self.cloud and self.cloud["frame"] == p["frame"]:
            return
        building = self.cloud_parts
        if building is None or building["frame"] != p["frame"] or now_ms - building["t_ms"] > CLOUD_PARTS_MS:
            building = self.cloud_parts = {"frame": p["frame"], "parts": p["parts"], "seen": set(), "points": [], "t_ms": now_ms}
        if p["part"] in building["seen"] or p["parts"] != building["parts"]:
            return
        building["seen"].add(p["part"])
        building["points"] += p["points"]
        if len(building["seen"]) == building["parts"]:
            cloud = [placed_point(point, self.radar_pose) for point in building["points"]]
            people = self.frame["targets"] if self._frame_is_fresh(now_ms) else []
            radar = (self.radar_pose["x"] * 1000, self.radar_pose["y"] * 1000)
            self.cloud = {"frame": p["frame"], "t_ms": now_ms, "points": cloud, "hands": self.hands.frame(people, cloud, now_ms, radar, self._head_mm, self._seated),
                          "parts": self._parts(people, cloud, radar)}
            self.bodies.frame(people, cloud, now_ms)
            if not self.settings["tracking"].get("own_tracker"):
                self.presence.cloud(now_ms, cloud)
            self.facing.frame(people, cloud, now_ms, self._rules_m(), radar)
            self.cloud_parts = None

    def _rebooted(self, p, now_ms):
        self.restarts += 1
        self.seq = None
        self.restart = {"lost_ms": self.last_packet_ms, "booted_ms": now_ms - p["gateway_uptime_ms"],
                        "back_ms": now_ms, "version_before": self.version, "version_after": None,
                        "confirmed_before": self.confirmed, "settled_before": self.settled,
                        "version_ms": None, "frame_ms": None, "updated": None}
        self.frame = self.frame_motion = None
        self.cloud = self.cloud_parts = None
        self.frame_times.clear()
        self.health = None
        self.radar.reset()
        self.light.reset()
        self.speaker.reset()
        self.link_health.reset()
        self.steady = Steady()
        self.people = People()
        self.presence = learned.Presence()
        self.statures = Statures()
        self.postures = Postures()
        self.hands = Hands()
        self.bodies = Bodies()
        self.facing = Facing()
        self._reset_info()
        self._new_tracks()
        # Told by the boot id every packet carries, before this one is used: every pair seen together is of the last
        # boot, whatever the gateway's software. Kept, a pair of its numbers kept the resident's new number, out of bed
        # in plain sight, from being taken for them found (review P2T, B-159).
        self.together.clear()
        self.awaiting_frame = True
        return [("gateway.rebooted", {"boot_id": p["gateway_boot_id"], "uptime_ms": p["gateway_uptime_ms"]})]

    def _seen_with(self, track, gone_ms):
        """The tracks seen in one frame with track in the TOGETHER_MS before gone_ms (when it went unseen)."""
        since = (gone_ms if gone_ms is not None else max(self.together.values(), default=0)) - TOGETHER_MS
        return frozenset(b if a == track else a for (a, b), t_ms in self.together.items() if track in (a, b) and t_ms >= since)

    def _new_tracks(self):
        """The radar's track numbers start again (the gateway or the radar node started again, and the radar's board
        with it): a number heard before is someone else now. The night path held one for whoever lit it, and someone
        else into bed under the same number put it out (review 30A)."""
        self.services.forget_tracks()
        self.routines.forget_tracks()
        self.renumber_notes += self.care.renumbered()   # handed on first with the packet's notes (_one, tick)
        self.postures.forget()
        # and every number starts again for People's hold and the body's still points, as a break starts one (review of
        # P3BH: the still points kept under a number were someone else's after it)
        self.people.since = {}
        self.bodies.forget(list(self.bodies.still))
        # Who was seen together stays, to go by its own time: a pair of numbers seen together before only keeps one lost
        # in bed from being taken for found, the safe side for the night in bed. Cleared here, a new link said late
        # cleared what was seen in the new run, and the resident was taken for up (review 35A).

    def _frame_is_fresh(self, now_ms):
        return self.frame is not None and abs(now_ms - self.frame["t_ms"]) <= FRAME_EXPIRY_MS  # abs: the clock can be put back

    def _followed(self, track, x, y, now_ms, tracks):
        for other, (seen_ms, seen_x, seen_y) in self.indoors.items():
            if other == track and abs(now_ms - seen_ms) <= SAME_TRACK_MS:
                return True
            if (other == track or other not in tracks) and math.hypot(x - seen_x, y - seen_y) <= FOLLOWED_M:
                return True
        return False

    def _inside_walls(self, target):
        if not self.outline or self.tracing:
            return True
        spot = placed(target, self.radar_pose)
        return in_room(self.outline, spot["x_mm"] / 1000, spot["y_mm"] / 1000, WALL_MARGIN_M)

    def _in_the_room(self, targets, now_ms):
        """Those within the walls, for a room someone has drawn. Walls only say where a track may begin. Someone sitting
        still near the radar gives it next to no points, and on 11/1 their track slid a metre onto a reflection past the
        wall while they sat there. A walk round the room can miss a corner too. Losing a person is worse than keeping a
        ghost, so a track that has been inside stays in wherever it goes, as does one that begins where such a track ended.
        Until someone is inside: at 19:19 that day the reflection held the room while the person sat at the desk under a new
        track. Someone past a wall the walk missed is lost while another person is inside, which is the smaller mistake.
        But never someone the posture rules hold on the floor while it is plainly their track (People.holds, as no filter
        after this hides them): down against a wall, their track a little past its margin, they went while someone else
        was inside, from the posture rules, the page and care (review of P3BH). Only that track: any other past the
        walls goes as before."""
        if not self.outline or self.tracing:
            return targets
        tracks = {target["id"] for target in targets}
        inside, followed, outside = [], [], []
        for target in targets:
            spot = placed(target, self.radar_pose)
            x, y = spot["x_mm"] / 1000, spot["y_mm"] / 1000
            if in_room(self.outline, x, y, WALL_MARGIN_M):
                inside.append((target, x, y))
                continue
            if self._followed(target["id"], x, y, now_ms, tracks):
                followed.append((target, x, y))
            outside.append((target, x, y))
        kept = inside or followed
        chosen = {id(target) for target, _, _ in kept}
        kept = kept + [one for one in outside if id(one[0]) not in chosen and self.people.holds(one[0], now_ms)]
        for target, x, y in kept:
            self.indoors[target["id"]] = (now_ms, x, y)
        self.indoors = {track: seen for track, seen in self.indoors.items() if abs(now_ms - seen[0]) <= FOLLOWED_MS}
        chosen = {id(target) for target, _, _ in kept}
        return [target for target in targets if id(target) in chosen]   # in the frame's order, as they came

    def _learned(self):
        """The trained presence model while Settings has it on, for the real radar and replays. The practice person has
        no point cloud, which the model would take for a track left behind."""
        try:
            on = self.settings["tracking"]["learned"]
        except KeyError:   # settings made before the switch existed
            on = False
        profile = (self.radar.status or {}).get("profile")
        return learned.shared() if on and self.kind != "simulator" and profile == learned.PROFILE else None

    def _resting(self, track):
        zone = self.zones.holding(track)
        return zone is not None and zone["kind"] in REST_KINDS

    def _lying_area(self, x, y):
        """The kind of drawn bed or sofa area this point is in ("bed" or "sofa"; a sofa first where both are drawn), or
        None. Someone low in one is lying there, not on the floor: only the bed and sofa rules apply (rest.py), and with
        those rules off, none. The user's decision of 11/24, answering B-023 and B-151: "如果我在沙发和床上倒下，说明我是
        躺下了，而不是倒地"; "床区域不读成地上，默认按照正常处理". By the point itself and the line drawn, with no margin:
        the area someone was last confirmed in (ZoneEngine.holding) keeps them 0.15 m past its line, and someone down
        0.1 m outside a bed was never asked about (review of P3K)."""
        kinds = {zone["kind"] for zone in self.zones.zones if zone["kind"] in ("bed", "sofa") and contains(zone, x, y)}
        return "sofa" if "sofa" in kinds else "bed" if kinds else None

    def _parts(self, people, cloud, radar):
        """Each person's points as head, torso, arms and legs, and what the posture rules read, for the body view."""
        out = body_parts(people, cloud, radar, self.radar_pose["height"], self.postures.of, self.settings["person"]["height_m"],
                         self._facing)
        for track, person in out.items():
            entry = self.postures.tracks.get(int(track)) if track.lstrip("-").isdigit() else None
            if entry is not None:
                tops = [t for _, t in entry.tops]
                person["reads"] = {"body_m": entry.body and round(entry.body + RULES_LOW_M, 2),
                                   "track_m": round(sorted(r[1] for r in entry.recent)[len(entry.recent) // 2] + RULES_LOW_M, 2) if entry.recent else None,
                                   "highest_m": round(sorted(tops)[len(tops) // 2] + RULES_LOW_M, 2) if tops else None}
        return out

    def _head_mm(self, track):
        """How high this person's head is, in mm from the radar, as their posture puts it for the height set, or None.
        Just up off the floor sitting is where they pass on the way up: on 11/4 someone getting up read sitting 2 s while
        standing, and their head over the seated line drew a hand held up for 3 s. So then the head is taken as standing."""
        posture = "stand" if self.postures.just_up(track) else self.postures.of(track)
        share = {"stand": 1.0, "sit": SEATED_HEAD}.get(posture)
        if share is None:
            return None
        line = (share * self.settings["person"]["height_m"] - self.radar_pose["height"]) * 1000
        own = self.statures.head(track, posture)
        # this person's own head, learnt from their points (stature.py), only ever raises the line: a sparse cloud's top is
        # often a shoulder, and on 11/9 using it as it was drew a hand in 13.5% of seated frames, against 10.1% before
        return line if own is None else max(line, own * 1000)

    def _arm_up(self, track):
        """Is a hand drawn up for this person that Postures should take as an arm? Not one drawn sitting right over them:
        on 11/9 standing up 0.55 m from the radar, the head over the seated line was drawn as a hand 0.06 to 0.17 m from
        the body, and with every frame armed the head was never seen up, so they read sitting for 23 s."""
        return track in self.hands.up and track not in self.hands.close_in

    def _seated(self, track):
        """Is the head _head_mm gives for this person a seated one?"""
        return self.postures.of(track) == "sit" and not self.postures.just_up(track)

    def _rules_m(self):
        """How high the radar is as the height rules take it (RULES_LOW_M)."""
        return self.radar_pose["height"] - RULES_LOW_M

    def _facing(self, track):
        """Which way someone sitting faces, from their knees, as a unit vector in the room, or None."""
        way = self.facing.toward(track) if self.postures.of(track) == "sit" else None
        return way and [round(way[0], 2), round(way[1], 2)]

    def _by_a_door(self, x, y):
        return any(z["kind"] == "door" and contains(z, x, y, DOOR_MARGIN_M) for z in self.zones.zones)

    def _observe(self, p, now_ms):
        motions = protocol.motions_of(p)
        # Steady holds the nearest person against their track sliding off. Someone further away has fewer fast points
        # when they walk, so holding them too, untried, could leave them behind.
        # our own tracks (tracking.own_tracker) are people already, held where their points are: Steady and the learned
        # check, which choose among the chip's, let them by
        steady = AS_GIVEN if p.get("own") else self.steady
        # who the posture rules held on the floor as of the last frame, heard going down or by their own points (as
        # _fill has it), since when under that number and where: People shows them through every filter while the
        # radar has had that number in every frame since, there (reviews of P3BF and P3BG), and so do the walls (review
        # of P3BH), which choose first. Their numbers start again with the posture rules' (_new_tracks), so none is
        # carried to someone else under an old number
        self.people.sunk = {track: (entry.held_ms, entry.held_at[0] * 1000, entry.held_at[1] * 1000)
                            for track, entry in self.postures.tracks.items()
                            if entry.posture == FLOOR and (entry.sunk or entry.down_heard) and entry.held_ms is not None}
        inside = self._in_the_room(steady.among(p["targets"], now_ms, p.get("motion"), set(self.hands.up)), now_ms)
        told = motions   # every track's points, held or not: one held where it was, with none, is nobody (People._hollow)
        if motions:
            self.motion_ms = now_ms
            motions = [motion for motion in motions if not steady.holding(motion["track"])]
            p = {**p, "motion": p.get("motion") if p.get("motion") in motions else None, "motions": motions}
            if "wave_motions" in p:
                p["wave_motions"] = [m for m in p["wave_motions"] if not steady.holding(m["track"])]
        self.people.radar_m = self._rules_m()
        self.people.heard_down = self.postures.heard_down = bool(self.settings["tracking"].get("heard_down"))
        self.people.found_down = bool(self.settings["tracking"].get("found_down"))
        self.postures.fall_within_ms = self.settings["care"].get("fall_within_s", 0) * 1000 or None
        people = self.people.among(inside, now_ms, told, p["targets"])
        # a number the radar left out of a frame that came, or back after a break, starts again here (People.since):
        # in the posture rules as a track begun where it is (Postures.since), and with none of the still points kept
        # under it before (review of P3BH: past a break a number may be someone else, and they took up the old reading)
        self.postures.since = self.people.since
        self.bodies.forget(key for key, start in self.people.since.items() if start == now_ms)
        if not p.get("own"):
            self.presence.trees = self._learned()
            chosen = self.presence.frame([placed(target, self.radar_pose) for target in p["targets"]], inside, people, now_ms,
                                         self.radar_pose)
            # the learned check does not take away anyone People keeps as down (People.kept): it was trained on who is
            # there, not on who is on the floor
            ids = {target["id"] for target in chosen}
            people = chosen + [target for target in people if target["id"] in self.people.kept and target["id"] not in ids]
        # the tracks People shows, and those it hides that it sees moving as a body, as the radar gave them and as
        # Steady holds them: one hidden beside someone held down may be the helper whose points are in theirs
        # (Postures._crowded, review of P3BG); one left behind, hollow or stopped dead is nobody
        counted = {target["id"] for target in people} | self.people.bodies
        self.postures.raw = [(target["id"], target.get("x_mm", 0) / 1000, target.get("y_mm", 0) / 1000)
                             for target in [*p["targets"], *inside] if target["id"] in counted]
        notes = self.postures.frame(people, self._rules_m(), now_ms, self._first_tops(people, motions, p["frame"]), self._arm_up,
                                    lambda track: self.bodies.height(track, self._rules_m()), self.people.walked,
                                    self.bodies.seen.get, self.bodies.since.get)
        self.statures.frame(people, {motion["track"]: motion for motion in told}, self.postures.of, lambda track: track in self.hands.up,
                            now_ms)
        targets = [{**placed(target, self.radar_pose), "posture": self.postures.of(target["id"]),
                    "hollow": self.people.hollow(target["id"], now_ms), "facing": self._facing(target["id"])} for target in people]
        self.frame = {"frame": p["frame"], "seq": p["seq"], "t_ms": now_ms, "targets": targets, "beyond": len(p["targets"]) - len(inside),
                      "came": p.get("came")}   # the number its tracks packet came to the Hub with, if it said
        self.routines.saw({target["id"] for target in targets}, now_ms)   # who is up at night, followed frame by frame
        ids = sorted({target["id"] for target in targets})
        for i, one in enumerate(ids):
            for other in ids[i + 1:]:
                self.together[(one, other)] = now_ms
        if len(self.together) > 64:   # those not seen together lately go
            self.together = {pair: t_ms for pair, t_ms in self.together.items() if now_ms - t_ms <= TOGETHER_MS}
        self.watching_since_ms = self.watching_since_ms or now_ms
        self.framed = True
        if len(inside) < len(p["targets"]):
            self.beyond_ms = now_ms
        if targets:
            self.someone_ms = now_ms
        self._got_up(targets, now_ms)
        zone_notes = self.zones.frame(targets, now_ms)
        notes += zone_notes + self._wave(p, now_ms)
        for kind, detail in notes:
            if kind == "zone.left" and detail.get("lost") and detail["kind"] in REST_KINDS and detail["stayed_ms"] >= ROSE_MS:
                self._rested_in(next(z for z in self.zones.zones if z["id"] == detail["zone"]), now_ms)
        self._anchor(targets, now_ms)
        if self.settings["care"]["enabled"]:
            for detail in [detail for kind, detail in notes if kind == "gesture.wave"]:
                notes += self.care.waved(detail["track"]) + self.rest.waved(detail["track"], now_ms)
            notes += self.care.frame(targets, p.get("motion"), self._resting, now_ms, self._by_a_door, self.postures.of, self.postures.dropped, self.postures.heard,
                                     self._lying_area, raw=p.get("raw_count", 0), dropped_at=self.postures.dropped_at)
        notes += self.rest.frame(targets, {motion["track"]: motion for motion in told or []}, zone_notes, now_ms, self._minute(now_ms),
                                 self.postures.dropped_at, lambda zone: self._points_in(zone, now_ms))
        return notes

    def _targets(self, p, now_ms):
        number = p.get("frame")
        # The radar started again without the gateway or its node (subscribed again, its board reset): its track
        # numbers from the start, both boot ids as they were (review 31A). Known by the first frame after the
        # radar was subscribed again with no frames for a while, or by its frame numbers going back by more than a
        # frame or two, whichever comes first: by numbers back near the start alone, a run whose first frames never
        # came was missed, and a frame out of order near the start was taken for one (review 32A).
        # Only by what says so: not by gaps in the frames, nor by their pace against a clock. The gateway stamps a
        # frame when it sends it, not when it was seen, and a gap or a slow send was taken for a new run (reviews
        # 35A and 36A). A new run whose first frames never came and whose new link is said late is not known
        # until that is said: that wants the run said in the frames themselves (gateway 0.3.21, not yet).
        last = self.radar_frame
        if last is not None and (self.awaiting_frame or self.radar_away
                                 or (isinstance(number, int) and last - number >= NEW_RUN_BACK)):
            self._new_tracks()
        self.radar_away = False
        if isinstance(number, int):
            self.radar_frame = number
        notes = self._lapsed(now_ms)
        self.source = p["source"]
        self.frame_motion = p.get("motion")
        self.radar.last_report_ms = now_ms
        self.frame_times.append(now_ms)
        self.link_health.frame(now_ms)
        if sensing_off(self.settings) and self.kind != "replay":
            self.frame = None
            notes += self._unobserved(now_ms)
        else:
            notes += self._observe(p, now_ms)
        if self.radar.stale:
            self.radar.stale = False
            notes.append(("radar.resumed", {}))
        if self.awaiting_frame:
            self.awaiting_frame = False
            notes.append(("radar.first_frame", {"frame": p["frame"]}))
            notes += self._finish_restart(now_ms)
        return notes

    @property
    def wave_building(self):
        """How far the likeliest wave in the room has got, for the page."""
        return max((detector.building for detector in self.waves.values()), default=0)

    def _wave(self, p, now_ms):
        """Each track the node speaks of has a detector of its own; one it falls silent about starts again."""
        notes, heard = [], set()
        for motion in p["wave_motions"] if "wave_motions" in p else p.get("motions") or []:
            target = next((t for t in self.frame["targets"] if t["id"] == motion["track"]), None)
            if target is None:
                continue
            heard.add(motion["track"])
            detector = self.waves.setdefault(motion["track"], WaveDetector())
            detector.grid, detector.rate = self.postures.grid, self.rate
            speed = math.hypot(target.get("vx_mm_s", 0), target.get("vy_mm_s", 0)) / 1000
            where = (target.get("x_mm", 0) / 1000 - self.radar_pose["x"], target.get("y_mm", 0) / 1000 - self.radar_pose["y"])
            seated = self.postures.of(motion["track"]) == "sit"
            head = self.statures.head(motion["track"], "sit" if seated else "stand")
            if seated and math.hypot(*where) < SEATED_FROM_M:
                motion = self._top_near(motion, target, p["frame"])
            heard_wave = detector.frame(motion, speed, now_ms, target.get("z_mm", 0) / 1000, where, self._rules_m(), seated,
                                        None if head is None else head + self._rules_m(),
                                        self.postures.of(motion["track"]) == FLOOR)
            if heard_wave and not self.postures.just_swapped(motion["track"], now_ms, WAVE_AFTER_SWAP_MS):
                zone = self.zones.holding(motion["track"])
                notes.append(("gesture.wave", {"track": motion["track"], "zone": zone and zone["id"], "name": zone and zone["name"],
                                               "kind": zone and zone["kind"]}))
        self.waves = {track: detector for track, detector in self.waves.items() if track in heard}
        return notes

    def _first_tops(self, people, motions, frame):
        """The node's summaries for Postures, with the highest point from near the body (_top_near) for a track close by
        that has no posture yet. Its first readings set the posture, and the node takes the top from 0.8 m round, which
        close by reaches the radar's own clutter: on 11/10 the Hub restarted with someone seated 0.64 m off, 78% of the
        first tops were a point by the radar 1.66 m up, and they read standing 37 s."""
        if not motions:
            return motions
        where = {target["id"]: placed(target, self.radar_pose) for target in people}
        out = []
        for motion in motions:
            target = where.get(motion["track"])
            if (target is not None and self.postures.of(motion["track"]) is None
                    and math.hypot(target["x_mm"] / 1000 - self.radar_pose["x"], target["y_mm"] / 1000 - self.radar_pose["y"]) < SEATED_FROM_M):
                motion = self._top_near(motion, target, frame)
            out.append(motion)
        return out

    def _top_near(self, motion, target, frame):
        """The node's summary with its highest point no higher than the cloud's within TOP_NEAR_M of the track. The node
        takes the top from 0.8 m round it, and at a desk that reaches reflections and stray points: on 11/9, 0.45 to 0.72 m
        from a seated person, 1.7 to 2.4 m off the floor, they made a raised hand of a chair rolled to and fro, and so false
        waves. The cloud comes just after the tracks, so it is the last frame's, or the node's top stands."""
        cloud = self.cloud
        if not motion.get("near") or cloud is None or not 0 <= frame - cloud["frame"] <= 1:
            return motion
        x, y = target.get("x_mm", 0), target.get("y_mm", 0)
        near = [point[2] for point in cloud["points"] if math.hypot(point[0] - x, point[1] - y) <= TOP_NEAR_M * 1000]
        top = max(near) / 1000 if near else min(motion["top_m"], motion["height_m"])
        return {**motion, "top_m": min(top, motion["top_m"]), "node_top_m": motion["top_m"]}

    def _finish_restart(self, now_ms):
        record = self.restart
        if record is None or record["frame_ms"] is not None:
            return []
        record["frame_ms"] = now_ms
        record["version_after"] = self.version
        record["updated"] = self.version is not None and record["version_before"] != self.version
        # A trial that never confirmed itself, followed by the version that ran before it, is MCUboot taking it back
        went_back = record["updated"] and record["confirmed_before"] is False and self.version == record["settled_before"]
        return [("gateway.went_back" if went_back else "gateway.updated" if record["updated"] else "gateway.restart_done", dict(record))]

    def _node_status(self, p, now_ms):
        notes = []
        boot = p["node_boot_id"]
        if self.radar.boot_id is not None and boot != self.radar.boot_id:
            notes.append(("radar.rebooted", {"boot_id": boot}))
            self._new_tracks()
        self.radar.boot_id = boot
        self.radar.status = {k: p[k] for k in protocol.STATUS_FIELDS} | {key: p.get(key) for key in ("points_peak", "processing_us", "sending_us")} \
            | {"profile": p.get("profile", "standard"), "frame_ms": p.get("frame_ms") or protocol.FRAME_MS}
        self.postures.grid = self.hands.grid = protocol.HEIGHT_GRID.get(self.radar.status["profile"], Postures.grid)
        self.rate = protocol.FRAME_MS / self.radar.status["frame_ms"]
        self.postures.rate = self.people.rate = self.steady.rate = self.hands.rate = self.rate
        self.link_health.expected_fps = round(1000 / self.radar.status["frame_ms"], 1)
        self.link_health.drops(p["ble_drops"], boot, now_ms)
        self.radar.last_report_ms = now_ms
        self.source = self.source or p["source"]
        return notes

    def _diagnostics(self, p, now_ms):
        role = p["role"]
        node = {"radar": self.radar, "light": self.light}.get(role, self.speaker)
        notes = []
        if role == "radar":
            self.link_health.attempts(p["link_epoch"], now_ms)
            if node.epoch is not None and p["link_epoch"] != node.epoch:
                # a new link to the radar: subscribed again, its board reset with it, whether its frames came before
                # this or not and whatever its link said: told by the age of the last frame alone, a run was missed
                # when this came early, late, or with the link said subscribed both times (review 33A). Every
                # time: kept from it as "the run its frames showed already", a second new link a moment later was
                # (review 36A). Said late, what the numbers were taken for in the new run is forgotten too:
                # the safe side for each rule (the night path stays lit, the morning asks).
                self._new_tracks()
                if self.version is not None and version_tuple(self.version) >= LINK_AHEAD_FROM:
                    # said ahead of the new run's frames, so every pair seen together is of the last run: kept, a
                    # pair of the last run's numbers kept the resident's new number, out of bed in plain sight, from
                    # being taken for them found, and their getting up went unseen (review 37A, B-159). From
                    # older software it can come late, after pairs of the new run, and they stay (review 35A).
                    self.together.clear()
            if node.link == "subscribed" and p["link"] != "subscribed":
                self.radar_away = True   # gone: its next frame is of a new run
        if (role == "light" and p["link"] == node.link == "subscribed" and node.epoch is not None
                and p["link_epoch"] != node.epoch):
            # connected again between two diagnostics, a second apart: restarted, dark, and no change of link said so,
            # so the alarm light was not sent again (review of 11/23, B-098)
            notes.append(("light.link", {"link": "subscribed", "mtu": p["mtu"], "again": True}))
        node.epoch = p["link_epoch"]
        if p["link"] != node.link:
            if node.link is not None or p["link"] != "disconnected":
                notes.append((f"{role}.link", {"link": p["link"], "mtu": p["mtu"]}))
            if p["link"] == "subscribed":
                node.last_report_ms = now_ms
                # Diagnostics come once a second, so the first frame can arrive before this does.
                if role == "radar" and not self._frame_is_fresh(now_ms):
                    self.awaiting_frame = True
            else:
                node.stale = False
        node.link = p["link"]
        node.diag = {k: p[k] for k in ("mtu", *protocol.DIAG_FIELDS)}
        return notes

    def _info(self, p, now_ms):
        notes = []
        if p["version"] != self.version:
            notes.append(("gateway.version", {"version": p["version"], "confirmed": p["confirmed"],
                                              "build_id": p["build_id"]}))
            if self.restart is not None and self.restart["frame_ms"] is None:
                self.restart["version_after"] = p["version"]
                self.restart["version_ms"] = now_ms
        elif p["confirmed"] and self.confirmed is False:
            notes.append(("gateway.confirmed", {"version": p["version"]}))
        self.version, self.confirmed, self.build_id = p["version"], p["confirmed"], p["build_id"]
        self.info_ms = now_ms
        if p["confirmed"]:
            self.settled = p["version"]
        self.info_silent = False
        return notes

    def tick(self, now_ms):
        notes, self.renumber_notes = self.renumber_notes, []
        if (self.connected and (self.info_ms is None or self.info_ms < self.connected_ms) and not self.info_silent and not self.info_held
                and now_ms - self.connected_ms >= INFO_WAIT_MS):
            self.info_silent = True
            notes.append(("gateway.version_unreported", {}))
        # Only the radar has a heartbeat so far; the light node reports nothing between ACKs.
        if (self.connected and self.radar.link == "subscribed" and not self.radar.stale
                and now_ms - self.radar.last_report_ms > STALE_MS):
            self.radar.stale = True
            notes.append(("radar.stale", {}))
        notes += self._review(now_ms) + self.services.tick(now_ms)
        # the one test of whether frames are coming, as occupancy() has: a frame still fresh from a link gone down is not
        # one (review 10, B-155)
        reporting = not self.framed or self.reporting(now_ms)
        if not reporting:
            notes += self.care.tick(now_ms)
        occupancy = {**self.occupancy(now_ms), "up_out_of_bed": self._up_out_of_bed(now_ms), "in_bed": self._in_bed(),
                     "in_bed_area": self._in_bed_area(now_ms), "outside_beds": self._outside_beds(now_ms),
                     "outside_tracks": self._outside_tracks(now_ms)}
        notes = self._serve(notes, now_ms) + self.routines.tick(now_ms, self._minute(now_ms), occupancy, reporting)
        return notes + self.rest.tick(now_ms, self._minute(now_ms), self.routines.up_ms if reporting else None, reporting,
                                      back=self.routines.back, up_id=self.routines.up_id if reporting else None)

    def concern(self, now_ms):
        """What most needs someone to look: the care watch's, or a bed's or sofa's (rest.py). The floor wins a tie."""
        care, rest = self.care.snapshot(now_ms), self.rest.snapshot(now_ms)
        rank = {"remind": 1, "check": 2, "alert": 3}
        return rest if care is None or (rest is not None and rank[rest["stage"]] > rank[care["stage"]]) else care

    def fps(self, now_ms):
        while self.frame_times and now_ms - self.frame_times[0] > FPS_WINDOW_MS:
            self.frame_times.popleft()
        return round(len(self.frame_times) * 1000 / FPS_WINDOW_MS, 1)

    def _zones_now(self, now_ms):
        """A page can ask between ticks, or as a computer wakes, before the zones have heard that frames stopped."""
        zones = self.zones.snapshot()
        return zones if self._frame_is_fresh(now_ms) else [{**zone, "state": UNKNOWN, "tracks": []} for zone in zones]

    def snapshot(self, now_ms):
        version_state = ("reported" if self.version else
                         "unreported" if self.info_silent or self.kind == "replay" else "waiting")
        frame_age = now_ms - self.frame["t_ms"] if self.frame else None
        return {
            "id": self.id, "kind": self.kind, "address": self.address, "connected": self.connected,
            "error": self.error, "source": self.source,
            "gateway": {
                "boot_id": self.boot_id, "uptime_ms": self.uptime_ms, "version": self.version,
                "version_state": version_state, "confirmed": self.confirmed, "build_id": self.build_id,
                "restarts": self.restarts, "packets": self.packets, "gaps": self.gaps,
                "duplicates": self.duplicates, "out_of_order": self.out_of_order, "invalid": self.invalid,
                "unknown": self.unknown, "health": self.health, "last_packet_ms": self.last_packet_ms},
            "radar": {**self.radar.snapshot(self.connected), "fps": self.fps(now_ms), "frame_age_ms": frame_age},
            "light": {**self.light.snapshot(self.connected), "last_ack": self.light_ack},
            "speaker": self.speaker.snapshot(self.connected),
            "link": self.link_health.summary(now_ms),
            "alerts": self.link_health.active() if self.connected or self.kind != "replay" else [],
            "zones": self._zones_now(now_ms),
            "restart": self.restart,
            "hands": self.motion_ms is not None and now_ms - self.motion_ms <= MOTION_FRESH_MS,
            "care": self.concern(now_ms),
            "rest": self.rest.status(),
            "occupancy": self.occupancy(now_ms),
            "services": {**self.services.snapshot(now_ms), "carried_out": self.kind == "simulator"},
            "routines": self.routines.snapshot(),
        }
