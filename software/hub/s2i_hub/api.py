"""REST, WebSocket and the page. Loopback only: there are no users or permissions yet (SEC-03)."""
import asyncio
from contextlib import asynccontextmanager
import math
from pathlib import Path
import re
import sys
import time
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .clock import wall_ms
from . import closing, gateway_wifi, ota
from .incidents import KINDS as INCIDENT_KINDS, incidents
from .rooms import (HEIGHT_UNITS, ITEM_TYPES, OPENING_TYPES, RADAR_HEIGHT_M, ROOM_ID, TEMPLATE, ZONE_KINDS, floor_area,
                    shortest_wall, tangled)
from .strips import DEFAULT_HEIGHT_M, DEFAULT_LEDS, walls_of
from .lights import SCENE_EFFECTS
from .settings import merged, within
from .workshop import JOBS

WEB = Path(__file__).resolve().parents[1] / "web"


def web_build(folder=WEB):
    """Which build of the page this Hub serves: its files' names and what is in them. A page from an earlier build, kept
    open through an update, ran its old code against the new Hub (review C5-22, B-132); by their sizes and times, a
    file changed in the same length at the same time was the same build (review P2A)."""
    import hashlib
    digest = hashlib.sha256()
    for path in sorted(p for p in Path(folder).rglob("*") if p.is_file()):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:16]


class FreshFiles(StaticFiles):
    """The page's files, each sent whole every time it is asked for. Told "not modified" by their size and time, a script
    changed in the same length at the same time was kept from before by a page that had it (review P2B, B-132)."""

    def is_not_modified(self, response_headers, request_headers):
        return False


LOCAL_HOSTS = ("127.0.0.1", "localhost")
MAX_ZONES = 20
MIN_ZONE_M = .2
ROOM_M = 12              # farther than the radar's reach in any direction
MAX_CORNERS = 40
MAX_ITEMS = 80
MAX_STRIPS = 8
STRIP_FIT_M = .01         # a strip may end this far past its wall, from rounding
MIN_FLOOR_M2 = 1
MIN_WALL_M = .3


class WifiChoice(BaseModel):
    ssid: str = Field(max_length=64)
    password: str = Field("", max_length=128)

    # the board the panel showed on USB, said back with a change for a room the Hub has no board for: the change goes
    # to that board or nowhere (review of P3BW)
    seen_serial: str | None = Field(None, pattern=r"^[0-9A-Fa-f]{1,32}$")
    seen_jlink: str | None = Field(None, pattern=r"^[0-9]{1,20}$")

    def __repr__(self):
        return f"WifiChoice({self.ssid!r})"


class DrillRequest(BaseModel):
    gateway: str
    kind: Literal["walk", "wave", "posture", "seat", "fall", "full", "trace", "places", "strip"]


class AdoptEarlier(BaseModel):
    token: str = Field(min_length=1, max_length=64)   # what the page showed: /api/recordings/room earlier_token


class ReplayPause(BaseModel):
    paused: bool


class ReplayRequest(BaseModel):
    """A recording by name, or the moment of something that happened on a gateway (History, Alerts, Watch)."""
    recording: str | None = None
    gateway: str | None = None
    at_ms: int | None = None
    speed: float = Field(default=1, gt=0, le=20)


class Zone(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9-]{1,40}$")
    name: str = Field(min_length=1, max_length=40)
    kind: Literal[ZONE_KINDS]
    x0: float = Field(ge=-ROOM_M, le=ROOM_M)
    y0: float = Field(ge=-ROOM_M, le=ROOM_M)
    x1: float = Field(ge=-ROOM_M, le=ROOM_M)
    y1: float = Field(ge=-ROOM_M, le=ROOM_M)

    @model_validator(mode="after")
    def has_area(self):
        if self.x1 - self.x0 < MIN_ZONE_M or self.y1 - self.y0 < MIN_ZONE_M:
            raise ValueError(f"An area must be at least {MIN_ZONE_M} m on each side")
        return self


class Layout(BaseModel):
    zones: list[Zone] = Field(max_length=MAX_ZONES)
    # the version the page's areas began from: another saved since, it is refused (409) unless left out (review
    # C5-11, B-080: a draft saved after the layout was saved elsewhere put the older areas back, unasked)
    base_version: int | None = None

    @model_validator(mode="after")
    def unique_ids(self):
        if len({zone.id for zone in self.zones}) != len(self.zones):
            raise ValueError("Zone ids must be unique")
        return self


class RadarPlace(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    x: float = Field(ge=-ROOM_M, le=ROOM_M)
    y: float = Field(ge=-ROOM_M, le=ROOM_M)
    heading: float = Field(ge=-360, le=360)
    range: float = Field(gt=0, le=20)
    fov: float = Field(gt=0, le=180)
    height: float = Field(ge=RADAR_HEIGHT_M[0], le=RADAR_HEIGHT_M[1])   # the same limits as entering it in Settings


class RadarHeight(BaseModel):
    """In metres, whatever unit it was typed in; the unit is kept to show it back that way."""
    height: float = Field(ge=RADAR_HEIGHT_M[0], le=RADAR_HEIGHT_M[1])
    unit: Literal[HEIGHT_UNITS] = "m"


class RoomItem(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    type: Literal[ITEM_TYPES]
    x: float = Field(ge=-ROOM_M, le=ROOM_M)
    y: float = Field(ge=-ROOM_M, le=ROOM_M)
    turn: float = Field(default=0, ge=-360, le=360)


class Opening(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    type: Literal[OPENING_TYPES]
    wall: int = Field(ge=0)
    at: float = Field(ge=0, le=4 * ROOM_M)
    width: float = Field(gt=.2, le=6)


class LightStrip(BaseModel):
    """A strip on a wall, kept like a door: which wall, how far from its first corner, how long."""
    model_config = ConfigDict(allow_inf_nan=False)

    wall: int = Field(ge=0)
    at: float = Field(ge=0, le=4 * ROOM_M)
    length: float = Field(ge=.1, le=20)
    height: float = Field(default=DEFAULT_HEIGHT_M, ge=0, le=3)
    leds: int = Field(default=DEFAULT_LEDS, ge=1, le=1000)


class RoomShape(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    outline: list[tuple[float, float]] = Field(min_length=3, max_length=MAX_CORNERS)
    radar: RadarPlace
    items: list[RoomItem] = Field(default=[], max_length=MAX_ITEMS)
    openings: list[Opening] = Field(default=[], max_length=MAX_ITEMS)
    lights: list[LightStrip] = Field(default=[], max_length=MAX_STRIPS)

    @model_validator(mode="after")
    def is_a_room(self):
        if any(abs(value) > ROOM_M for point in self.outline for value in point):
            raise ValueError(f"A room must fit within {ROOM_M} m of the radar")
        if floor_area(self.outline) < MIN_FLOOR_M2:
            raise ValueError(f"A room needs at least {MIN_FLOOR_M2} square metre of floor")
        if tangled(self.outline):
            raise ValueError("Two walls cross. Move a corner so they do not")
        if shortest_wall(self.outline) < MIN_WALL_M:
            raise ValueError(f"Each wall must be at least {MIN_WALL_M} m long")
        if any(opening.wall >= len(self.outline) for opening in self.openings):
            raise ValueError("A door or window is on a wall that no longer exists")
        lengths = [math.dist(a, b) for a, b in walls_of(self.outline)]
        if any(strip.wall >= len(lengths) for strip in self.lights):
            raise ValueError("A light strip is on a wall that no longer exists")
        if any(strip.at + strip.length > lengths[strip.wall] + STRIP_FIT_M for strip in self.lights):
            raise ValueError("A light strip runs past the end of its wall")
        if any(opening.at + opening.width > lengths[opening.wall] + STRIP_FIT_M for opening in self.openings):
            raise ValueError("A door or window runs past the end of its wall")
        return self


class Restore(BaseModel):
    version: int = Field(ge=1)


class UpdateRequest(BaseModel):
    gateway: str
    image: str
    allow_older: bool = False


class SoftwareJob(BaseModel):
    gateway: str
    job: Literal[JOBS]
    image: str | None = None
    whole: bool = False
    new_board: bool = False   # the board on the cable is a new one to set up (asked on the page when needed)
    jlink: str | None = Field(default=None, pattern=r"^[0-9]{1,20}$")   # which board on USB is the new one (B-170)


class Practice(BaseModel):
    action: Literal["wave", "fall", "bathroom", "go_out", "get_up"]


class CareAck(BaseModel):
    gateway: str
    by: str = Field("", max_length=40)   # who looked, if they say


class CoachRequest(BaseModel):
    text: str = Field("", max_length=300)
    seconds: int = Field(0, ge=0, le=600)


class FlagRequest(BaseModel):
    gateway: str
    what: str = Field(pattern=r"^(posture|parts|place|people|wave|other)$")
    note: str = Field("", max_length=200)


class BrokerPassword(BaseModel):
    password: str

    def __repr__(self):
        return "BrokerPassword()"


CLOCK = r"^([01]\d|2[0-3]):[0-5]\d$"
WEB_ADDRESS = r"^(https?://\S+)?$"
BROKER_HOST = r"[A-Za-z0-9_-]{1,63}(\.[A-Za-z0-9_-]{1,63})*|[0-9A-Fa-f:.]*:[0-9A-Fa-f:.]*:[0-9A-Fa-f:.]*"  # paho's thread dies on a name with an empty label
MAX_PASSWORD = 256
MAX_WAIT_S = 86_400
from .settings import MAX_FAST_ALERT_S, MAX_FAST_CHECK_S  # noqa: E402  the floor's limits, the file's repair has them too (B-053)


class NightPathSettings(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    enabled: bool
    start: str = Field(alias="from", pattern=CLOCK)
    to: str = Field(pattern=CLOCK)
    brightness: int = Field(ge=1, le=100)
    hold_s: int = Field(ge=5, le=3600)


class WaveSettings(BaseModel):
    enabled: bool
    anywhere: bool



class SceneSettings(BaseModel):
    """What the strip shows when the room needs nothing else of it. Segments are numbered from its DIN end."""
    on: bool
    effect: Literal[SCENE_EFFECTS]
    color: tuple[int, int, int]
    color2: tuple[int, int, int]
    brightness: int = Field(ge=1, le=100)
    speed: int = Field(ge=0, le=255)
    segments: list[int] = Field(min_length=1, max_length=4)
    reverse: bool

    @model_validator(mode="after")
    def in_range(self):
        if any(not 0 <= value <= 255 for value in (*self.color, *self.color2)):
            raise ValueError("Colours are 0 to 255")
        if any(not 1 <= segment <= 4 for segment in self.segments) or len(set(self.segments)) != len(self.segments):
            raise ValueError("Segments are 1 to 4, each once")
        return self


class LightsSettings(BaseModel):
    alarm: bool
    follow_path: bool
    din_at_start: bool
    dim: bool = False
    dim_from: str = Field("22:00", pattern=CLOCK)
    dim_to: str = Field("07:00", pattern=CLOCK)
    dim_brightness: int = Field(15, ge=1, le=100)
    scene: SceneSettings


class CareSettings(BaseModel):
    enabled: bool
    check_s: int = Field(ge=5, le=MAX_WAIT_S)
    alert_s: int = Field(ge=5, le=MAX_WAIT_S)
    abrupt_check_s: int = Field(ge=5, le=MAX_FAST_CHECK_S)
    abrupt_alert_s: int = Field(ge=5, le=MAX_FAST_ALERT_S)
    fall_within_s: int = Field(default=0, ge=0, le=30)

    @model_validator(mode="after")
    def asks_before_telling(self):
        if self.check_s >= self.alert_s or self.abrupt_check_s >= self.abrupt_alert_s:
            raise ValueError("The question must come before the alert")
        return self


class RestSettings(BaseModel):
    enabled: bool
    night_from: str = Field(pattern=CLOCK)
    night_to: str = Field(pattern=CLOCK)
    sleep_s: int = Field(ge=3600, le=MAX_WAIT_S)
    sleep_low_s: int = Field(ge=3600, le=MAX_WAIT_S)
    sleep_high_s: int = Field(ge=3600, le=MAX_WAIT_S)
    sleep_tell_s: int = Field(ge=60, le=MAX_WAIT_S)
    night_tell_s: int = Field(ge=60, le=MAX_WAIT_S)
    sofa_s: int = Field(ge=300, le=MAX_WAIT_S)
    sofa_low_s: int = Field(ge=300, le=MAX_WAIT_S)
    sofa_high_s: int = Field(ge=300, le=MAX_WAIT_S)
    sofa_again_s: int = Field(ge=300, le=MAX_WAIT_S)
    still_s: int = Field(ge=300, le=MAX_WAIT_S)
    still_low_s: int = Field(ge=300, le=MAX_WAIT_S)
    still_high_s: int = Field(ge=300, le=MAX_WAIT_S)
    still_tell_s: int = Field(ge=60, le=MAX_WAIT_S)
    sudden_check_s: int = Field(ge=5, le=3600)
    sudden_tell_s: int = Field(ge=30, le=MAX_WAIT_S)
    learn: bool
    learn_after: int = Field(ge=1, le=60)

    @model_validator(mode="after")
    def within_bounds(self):
        for what in ("sleep", "sofa", "still"):
            low, value, high = (getattr(self, f"{what}{end}") for end in ("_low_s", "_s", "_high_s"))
            if not low <= value <= high:
                raise ValueError("Each wait must be between its shortest and longest")
        return self


class RoutineSettings(BaseModel):
    bathroom_on: bool
    bathroom_s: int = Field(ge=60, le=MAX_WAIT_S)
    night_on: bool
    night_s: int = Field(ge=60, le=MAX_WAIT_S)
    wake_at: str = Field(pattern=CLOCK)
    morning_on: bool
    morning_by: str = Field(pattern=CLOCK)
    away_on: bool
    away_s: int = Field(ge=60, le=MAX_WAIT_S)
    housekeeping_on: bool
    housekeeping_s: int = Field(ge=60, le=MAX_WAIT_S)
    dnd_on: bool
    dnd_s: int = Field(ge=3600, le=7 * MAX_WAIT_S)
    silent_on: bool
    silent_s: int = Field(ge=60, le=MAX_WAIT_S)
    mismatch_on: bool
    left_on: bool
    left_s: int = Field(ge=60, le=MAX_WAIT_S)


class NotifySettings(BaseModel):
    ntfy_url: str = Field(pattern=WEB_ADDRESS, max_length=300)
    webhook_url: str = Field(pattern=WEB_ADDRESS, max_length=300)
    practice: bool


class HomeAssistantSettings(BaseModel):
    enabled: bool
    host: str = Field(max_length=253)
    port: int
    username: str = Field(max_length=128)
    posture: bool
    device: str = Field(pattern=r"^[0-9a-f]*$", max_length=16)

    @model_validator(mode="after")
    def plain_address(self):
        if self.host and not re.fullmatch(BROKER_HOST, self.host):
            raise ValueError("Just the address, like 192.168.1.20 or homeassistant.local. The port goes in its own box")
        if not 1 <= self.port <= 65535:
            raise ValueError("The port is a number from 1 to 65535, and it is usually 1883")
        return self


class DueRecordings(BaseModel):
    action: Literal["delete", "keep"]
    token: str | None = Field(default=None, max_length=64)
    stop_asking: bool = False


class SystemSettings(BaseModel):
    on: bool


class PrivacySettings(BaseModel):
    paused: bool
    record: bool
    keep_days: int = Field(ge=0, le=3650)
    max_gb: float = Field(default=0, ge=0, le=100_000)   # 0: RECORDINGS_SHARE of the disk, up to RECORDINGS_MAX_GB
    ask_before_delete: bool = True   # recordings past keep_days go only once the user agrees (11/25)


class GuestSettings(BaseModel):
    do_not_disturb: bool
    make_up_room: bool
    in_service: bool
    rented: bool


class PersonSettings(BaseModel):
    height_m: float = Field(ge=1.0, le=2.3)


class TrackingSettings(BaseModel):
    learned: bool
    heard_down: bool = True    # as settings.py, B-008
    own_tracker: bool = False
    own_summaries: bool = False
    own_fill: bool = False
    found_down: bool = True    # as settings.py, B-008


class VoiceSettings(BaseModel):
    enabled: bool
    gpu: bool = True
    keep_loaded: bool = False   # performance: the models stay on the graphics card; energy saving: loaded when woken
    tts: Literal["0.6B", "1.7B"] = "0.6B"
    style: str = Field(default="", max_length=200)
    speaker: Literal["serena", "vivian", "uncle_fu", "dylan", "eric"] = "serena"   # the voice's Mandarin speakers
    # Through the gateway only: the computer never connects to the speaker node (11/21); a COM port here was a way round
    # the gateway and the node's certification in the product (review of 11/23, B-100). The bench uses voice/link.py.
    port: Literal["auto", "gateway", "usb"]   # "usb": the node's own USB audio port (the user, 11/30)
    gateway: str = Field(min_length=1, max_length=40)
    wake_words: list[str] = Field(min_length=1, max_length=8)
    awake_s: int = Field(ge=3, le=60)
    language: Literal["auto", "zh", "en", "ja", "ko", "es", "fr", "de"]
    volume: int = Field(ge=0, le=100)
    speed: float = Field(ge=.6, le=1.6)
    ask_on_check: bool
    max_asks: int = Field(ge=1, le=5)
    alarm_sound: bool
    help_anytime: bool
    light_control: bool
    understand_with_llm: bool
    only_waker: bool = True
    # "question": like Siri, it listens again after an answer only when the answer asks something (the user, 11/30)
    # "until_bye": once called it listens until sent away, or nothing is said to it for stay_s, and says nothing to
    # what was not said to it (the user, 11/30 evening)
    listen_after: Literal["always", "question", "until_bye"] = "always"
    stay_s: int = Field(default=120, ge=20, le=600)
    # only speech at least this loud (dBFS) is heard, the one near the microphone; -100 hears all (the user, 11/30)
    near_db: float = Field(default=-100, ge=-100, le=0)
    same_voice_min: float = Field(default=.12, ge=0, le=.9)
    llm_url: str = Field(pattern=r"^http://(127\.0\.0\.1|localhost)(:\d{1,5})?(/[\w./-]*)?$")
    llm_model: str = Field(min_length=1, max_length=120)
    keep_text: bool

    @model_validator(mode="after")
    def words_are_words(self):
        if any(not 2 <= len(word.strip()) <= 40 for word in self.wake_words):
            raise ValueError("Each wake word must be 2 to 40 characters")
        return self


class BoardName(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class BoardLook(BaseModel):
    kind: Literal["radar", "light"]


class VoiceSay(BaseModel):
    text: str = Field(default="", max_length=200)
    key: Literal["", "test", "ask", "awake"] = ""
    lang: Literal["zh", "en", "ja", "ko", "es", "fr", "de"] = "zh"


class VoiceSound(BaseModel):
    sound: Literal["chime", "alarm", "test", "heard"]


def checked_settings(values):
    """values as the models read them, "900" as 900, "false" as False and a colour as a list of whole numbers, or
    ValidationError for what they refuse."""
    return AllSettings.model_validate(values).model_dump(mode="json", by_alias=True)


class AllSettings(BaseModel):
    system: SystemSettings
    room_name: str = Field(min_length=1, max_length=40)
    night_path: NightPathSettings
    curtain_wave: WaveSettings
    lights: LightsSettings
    care: CareSettings
    rest: RestSettings
    routines: RoutineSettings
    notify: NotifySettings
    homeassistant: HomeAssistantSettings
    privacy: PrivacySettings
    cloud_updates: bool = False   # the gateways' Memfault installing releases by itself (B-058)
    guest: GuestSettings
    person: PersonSettings
    tracking: TrackingSettings
    voice: VoiceSettings
    demo_timer: bool


def foreign_origin(headers):
    """Room positions are private; a page from another site must not read or drive the Hub."""
    origin = headers.get("origin")
    return bool(origin) and urlsplit(origin).hostname not in LOCAL_HOSTS


STOP_BUDGET_S = 8   # for Hub.stop once closed: the tasks, the recordings and History (B-041)


def create_app(hub):
    hub.web_build = web_build()
    @asynccontextmanager
    async def lifespan(_):
        await hub.start()
        yield
        # Closed without /api/quit (Ctrl+C, the console closed, a service stop): the lights, the model and staff are seen
        # to as on a quit, as far as there is time (review of 11/23, B-041)
        await hub.close_once()   # the same one close as /api/quit's, if that came first
        try:
            await asyncio.wait_for(hub.stop(), STOP_BUDGET_S)
        except Exception as exc:   # noqa: BLE001 - the process ends however this went
            print(f"hub: stopping: {exc!r}", file=sys.stderr, flush=True)

    app = FastAPI(title="FallSentry Hub", lifespan=lifespan, docs_url="/api/docs", redoc_url=None,
                  openapi_url="/api/openapi.json")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[*LOCAL_HOSTS, "testserver"])

    @app.exception_handler(RequestValidationError)
    async def refused(request: Request, error: RequestValidationError):
        """What was wrong and where, never what was sent: echoed, an Infinity could not be written as JSON and the
        refusal became a 500 (sixth review, 11/21), and nothing typed, a password included, should come back."""
        return JSONResponse({"detail": [{"loc": list(item.get("loc", ())), "msg": item.get("msg", ""), "type": item.get("type", "")}
                                        for item in error.errors()]}, status_code=422)

    @app.middleware("http")
    async def reject_foreign_origin(request: Request, call_next):
        if request.method != "GET" and foreign_origin(request.headers):
            return JSONResponse({"detail": "Foreign origin"}, status_code=403)
        response = await call_next(request)
        # An updated Hub must not meet a page kept from before: nothing kept at all, for no file is told apart by its
        # size and time alone (review P2B, B-132: "no-cache" let a page check its old script and keep it).
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/state")
    async def state():
        return hub.snapshot()

    @app.get("/api/windows")
    async def windows():
        return {"open": len(hub.subscribers)}

    @app.post("/api/quit", status_code=202)
    async def quit_hub():
        """Closes the Hub and what it runs: the speaker quiet, the light strips dark, the language model unloaded, then
        the Hub itself. Used by stop.ps1 (the Close icon on the desktop) and by the launcher once its last window closes.
        Not while software is being written to a gateway: 409, and whoever asked waits or says so."""
        why = hub.writing()
        if why:
            raise HTTPException(409, f"{why}. Closing now could leave the gateway unable to start: wait for it to finish")
        hub.closing = True   # at once, with nothing awaited since the check: no write may start while it closes (CX-031)
        try:
            return await hub.close_once()
        finally:
            hub.quit()   # whatever closing met, the Hub ends (review 9, B-041)

    @app.post("/api/close", status_code=202)
    async def close_everything():
        """The Hub's own Close FallSentry Hub: what the Close icon on the desktop does, this window included. stop.ps1 does it where
        it can (it asks for /api/quit itself, then closes the windows and says what it closed); elsewhere the Hub
        closes down here and the page says what it managed."""
        why = hub.writing()
        if why:
            raise HTTPException(409, f"{why}. Closing now could leave the gateway unable to start: wait for it to finish")
        hub.closing = True   # as for /api/quit (CX-031)
        # stop.ps1 knows only the Hub on 8785, and stops every Hub process it finds: Close on a Hub tried on another
        # port would have closed the real one (third review, 11/21). That Hub closes itself.
        if hub.port == closing.STOP_SCRIPT_PORT and closing.run_stop_script():
            return {"by": "stop.ps1"}
        try:
            done = await hub.close_once()
        finally:
            hub.quit()
        return {"by": "hub", **done}

    @app.get("/api/drills/falls")
    async def fall_rehearsals(gateway: str):
        """Every rehearsed fall on this gateway, newest first, with its times from the word to go down (SRS-09)."""
        if gateway not in hub.states:
            raise HTTPException(404, "No such gateway")
        keep = ("floor_after_s", "asked_after_s", "alerted_after_s", "up_after_s", "cleared_after_s", "up_cleared_after_s", "stopped")
        return [{"t_ms": e["t_ms"], "kind": e["kind"].split(".")[1], **{key: e["detail"].get(key) for key in keep}}
                for e in hub.timeline.history(gateway, ["drill.fall", "drill.full"], limit=500)]

    @app.get("/api/incidents")
    async def incident_list(gateway: str, days: int = Query(7, ge=1, le=3650)):
        """Each check-in and alarm of the last days, newest first, with how fast it was answered (History, Alerts)."""
        if gateway not in hub.states:
            raise HTTPException(404, "No such gateway")
        since = wall_ms() - days * 86_400_000   # the clock History is stamped with (B-054)
        timeline = hub.timeline
        # only for a real room: a replay keeps its recording's own times, which this computer's restarts would split
        real = hub.states[gateway].kind == "gateway"
        in_db = gateway in timeline.stored, real and "hub" in timeline.stored
        # what only memory has, taken before SQLite is read: practice and replays, and what is still waiting to be
        # written (review 19B). Taken after, an entry written meanwhile, and gone from memory, was in neither
        # (review 22A); taken first, it is in this, or written before the read and in that
        kept = timeline.in_memory(gateway, INCIDENT_KINDS, 20_000, since)
        kept_started = timeline.in_memory("hub", ["hub.started"], 1000, since) if real else []

        def read():
            # in a thread, with a connection of its own: on the Hub's loop, reading and going over up to 20 000 of
            # a room's events held the frames up (review of 11/23, B-107)
            return (timeline.read_apart(gateway, INCIDENT_KINDS, 20_000, since) if in_db[0] else [],
                    timeline.read_apart("hub", ["hub.started"], 1000, since) if in_db[1] else [])
        found, started = await asyncio.to_thread(read)
        found = timeline.together(found, kept, 20_000)
        if real:
            started = timeline.together(started, kept_started, 1000)
        entries = list(reversed(found))
        restarts = [e["t_ms"] for e in started] if real else []
        return await asyncio.to_thread(incidents, entries, restarts)

    @app.get("/api/timeline")
    async def timeline(gateway: str | None = None, after_id: int = 0, limit: int = Query(200, ge=1, le=500),
                       before_id: int | None = None, group: Literal["alert", "zone", "device"] | None = None,
                       skip: str = Query("", max_length=200), only: str = Query("", max_length=200)):
        return hub.timeline.list(gateway, after_id, limit, before_id, group, tuple(k for k in skip.split(",") if k),
                                 tuple(k for k in only.split(",") if k))

    @app.get("/api/devices")
    async def devices():
        return hub.devices()

    @app.get("/api/devices/{gateway}/history")
    async def device_history(gateway: str):
        if gateway not in hub.states:
            raise HTTPException(404, "No such gateway")
        return hub.history(gateway)

    def known_room(room):
        if room != ROOM_ID:
            raise HTTPException(404, "No such room")

    @app.get("/api/rooms/{room}/layout")
    async def get_layout(room: str):
        known_room(room)
        return hub.rooms.current()

    @app.put("/api/rooms/{room}/layout")
    async def put_layout(room: str, layout: Layout):
        known_room(room)
        now = hub.rooms.current()["version"]
        if layout.base_version is not None and layout.base_version != now:
            # with the version saved now, which a page asking again goes by (review P2F)
            raise HTTPException(409, {"message": "The areas were saved again somewhere else since these changes began.",
                                      "version": now})
        return hub.save_layout([zone.model_dump() for zone in layout.zones])

    @app.get("/api/rooms/{room}/shape")
    async def get_shape(room: str):
        known_room(room)
        return {"shape": hub.rooms.shape, "radar": hub.rooms.radar(), "previous": hub.rooms.previous() is not None}

    @app.post("/api/rooms/{room}/shape/previous")
    async def bring_back_shape(room: str):
        """The room drawn before going back to the sample room, in use again."""
        known_room(room)
        previous = hub.rooms.previous()
        if previous is None:
            raise HTTPException(404, "No room was set aside")
        return {"shape": hub.save_shape(previous)}

    @app.get("/api/rooms/{room}/radar-height")
    async def get_radar_height(room: str):
        known_room(room)
        return hub.radar_height()

    @app.put("/api/rooms/{room}/radar-height")
    async def put_radar_height(room: str, request: RadarHeight):
        known_room(room)
        return hub.set_radar_height(request.height, request.unit)

    @app.put("/api/rooms/{room}/shape")
    async def put_shape(room: str, shape: RoomShape):
        known_room(room)
        return {"shape": hub.save_shape(shape.model_dump())}

    @app.delete("/api/rooms/{room}/shape")
    async def delete_shape(room: str):
        known_room(room)
        return {"shape": hub.save_shape(None)}

    @app.get("/api/rooms/{room}/versions")
    async def layout_versions(room: str):
        known_room(room)
        return hub.rooms.versions()

    @app.post("/api/rooms/{room}/restore")
    async def restore_layout(room: str, request: Restore):
        known_room(room)
        if hub.rooms.get(request.version) is None:
            raise HTTPException(404, "No such version")
        return hub.restore_layout(request.version)

    @app.post("/api/rooms/{room}/template")
    async def use_template(room: str):
        known_room(room)
        return hub.save_layout(TEMPLATE)

    @app.get("/api/check")
    async def self_check():
        return hub.self_check()

    @app.get("/api/insights")
    async def insights(day: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        agreed = any(hub.settings["routines"][key] for key in ("bathroom_on", "night_on", "morning_on"))
        return {**hub.insights.report(day), "days": hub.insights.days(), "week": hub.insights.week(day) if agreed else []}

    # which change of the settings an answer shows, counted in this run of the Hub, and which run: a read the Hub
    # answered before a save sent earlier, shown first, put that save back (review 33C)
    def versioned(response):
        response.headers["X-Settings-Version"] = str(getattr(hub, "settings_version", 0))
        response.headers["X-Hub-Run"] = str(getattr(hub, "run_token", ""))

    @app.get("/api/settings")
    async def get_settings(response: Response):
        versioned(response)
        return hub.settings.values

    @app.put("/api/settings")
    async def put_settings(change: dict, response: Response):
        try:
            full = checked_settings(merged(hub.settings.values, change))
        except ValidationError as error:
            raise HTTPException(422, [{"msg": item["msg"]} for item in error.errors()]) from error
        try:
            kept = hub.update_settings(within(change, full))   # kept as read, not as sent (backend review, 11/21)
            versioned(response)
            return kept
        except OSError as error:
            # nothing was changed (B-042): the page says why rather than a bare 500
            raise HTTPException(503, f"The settings could not be saved on this computer ({error.strerror or error}). "
                                     "Nothing was changed.") from error

    @app.put("/api/homeassistant/password", status_code=204)
    async def set_broker_password(request: BrokerPassword):
        if len(request.password) > MAX_PASSWORD:  # A limit on the field would send the password back in its error.
            raise HTTPException(422, "That password is too long")
        hub.homeassistant.set_password(request.password)

    @app.get("/api/updates/{gateway}/images")
    async def update_images(gateway: str):
        if gateway not in hub.states:
            raise HTTPException(404, "No such gateway")
        return [{key: image[key] for key in ("name", "version", "bytes", "hash", "problem")} for image in hub.images(gateway)]

    def refuse(reason):
        """409 with why; one the person may lift by confirming carries what to confirm, for the page to ask."""
        if isinstance(reason, ota.NeedsConfirm):
            raise HTTPException(409, {"words": str(reason), "confirm": reason.confirm})
        if reason:
            raise HTTPException(409, reason)

    @app.post("/api/updates/start", status_code=202)
    async def start_update(request: UpdateRequest):
        if request.gateway not in hub.states:
            raise HTTPException(404, "No such gateway")
        reason = hub.start_update(request.gateway, request.image, request.allow_older)
        refuse(reason)
        return {"accepted": True}

    @app.get("/api/software")
    async def software():
        return await asyncio.to_thread(hub.workshop.details)

    @app.get("/api/software/boards")
    async def software_boards(gateway: str | None = None):
        """The J-Links on USB, for choosing which is a new board for this gateway's room (B-170). Runs nrfutil, so
        off the loop."""
        return await asyncio.to_thread(hub.usb_boards, gateway if gateway in hub.states else None)

    @app.post("/api/software", status_code=202)
    async def start_software(request: SoftwareJob):
        if request.gateway not in hub.states:
            raise HTTPException(404, "No such gateway")
        reason = hub.start_software(request.gateway, request.job, request.image, request.whole, request.new_board,
                                    request.jlink)
        refuse(reason)
        return {"accepted": True}

    async def ask_gateway(gateway, work):
        """The serial port blocks, so it runs off the event loop. Radar frames must not wait for it."""
        if gateway not in hub.states or hub.states[gateway].kind == "replay":
            raise HTTPException(404, "No such gateway")
        wifi = hub.wifi_for(gateway)
        try:
            return await asyncio.to_thread(work, wifi)
        except gateway_wifi.WifiError as error:
            raise HTTPException(409, str(error))
        except OSError as error:
            raise HTTPException(409, "Lost the gateway's USB connection. Check the cable and try again") from error

    class Seen(dict):
        """Who the board on USB is, as the shell says it before anything is asked of the board or written to it
        (GatewayWifi._with_shell), and another room's board refused right there: a J-Link the Hub knew for no board yet
        could be chosen in a room with none, and a Forget went to another room's gateway, which said who it was on that
        same shell (review of P3CC)."""

        def __init__(self, gateway, writing=False):
            super().__init__()
            self.gateway = gateway
            self.writing = writing
            self.token = None   # the hold this change has (Boards.hold), let go by the shell's thread (finish)

        def update(self, who=(), **more):
            who = dict(who, **more)
            board = hub.usb_gateway(who.get("serial"), who.get("jlink"))
            if board is not None and board.get("slot") not in (None, self.gateway):
                raise gateway_wifi.WifiError(f"{board.get('name') or 'That gateway'} is another room's gateway. Choose "
                                             "that room above to set it up. Nothing was changed")
            # a change to a board that does not say which it is, by a J-Link the Hub knows for no board: it cannot be
            # told from another room's, and one was changed (review of P3CD)
            if self.writing and board is None and not who.get("serial"):
                raise gateway_wifi.WifiError("The gateway plugged in by USB did not say which board it is, so it cannot be "
                                             "told from another room's. Nothing was changed. Try again")
            if self.writing:
                # the board is held for this room before anything is written, until the change is done: another room
                # took it meanwhile by its IDENTITY over Wi-Fi (review of P3CE), or after it was forgotten under
                # Devices (review of P3CF), and the change went on to a board that room was using. Held, that room is
                # refused it and it cannot be forgotten; it is this room's only once the change is done (wifi_step)
                if board is None:
                    board, _ = hub.boards.seen("gateway", who["serial"], int(wall_ms()),
                                               **({"usb": who["jlink"]} if who.get("jlink") else {}))
                self.token = hub.boards.hold(self.gateway, board["id"])
                if self.token is None:
                    raise gateway_wifi.WifiError(f"{board.get('name') or 'That gateway'} is another room's gateway, or is "
                                                 "being set up just now. Choose that room above to set it up. Nothing "
                                                 "was changed")
            super().update(who)

        def finish(self, done):
            """How the change went, said by the thread that held the shell, with it still held: done well, the board is
            this room's from now; else only let go (Boards.let_go)."""
            token, self.token = self.token, None
            if token is not None:
                hub.boards.let_go(token, keep=done)

    async def wifi_step(gateway, work, kind=None, ssid=""):
        """work(wifi, seen): seen is this request's own, filled with who the board is through the same shell its
        networks came from; read back from the one object every room shares, after the computer's network was asked
        for, a room's networks went out with the board another request had read meanwhile (review of P3BX). For a
        real gateway's room it refuses another room's board as it is told who it is (Seen)."""
        state = hub.states.get(gateway)
        seen = Seen(gateway, writing=kind is not None) if state is not None and state.kind == "gateway" else {}
        networks = await ask_gateway(gateway, lambda wifi: work(wifi, seen))   # its hold let go by the shell's thread
        computer = await asyncio.to_thread(gateway_wifi.computer_network)
        if networks is None:
            return {"plugged_in": False, "networks": [], "computer": computer}
        if kind:
            hub.note_wifi(gateway, kind, ssid)
        return {"plugged_in": True, "networks": networks, "computer": computer, "usb": usb_board(gateway, seen)}

    def expected_serial(gateway):
        """The device serial of the gateway chosen, as its IDENTITY said it, or None when the Hub does not know it (practice,
        or software before 0.3.16): what a Wi-Fi change checks the board on the USB cable against (B-064)."""
        if hub.states[gateway].kind != "gateway":
            return None
        online, own = hub.gateway_boards.get(gateway), hub.boards.slot_of(gateway)
        if online and own and online != own:
            raise HTTPException(409, "The board on this link is not the one this room keeps as its gateway, so "
                                     "nothing was changed. See Devices, Boards")
        board = online or own   # kept from before: a restart with no IDENTITY yet changed whichever board was plugged in
        return board.partition(":")[2] or None if board else None

    def write_target(gateway, choice):
        """Which board a Wi-Fi change goes to: (device serial, J-Link). The room's own, when the Hub knows it; else the
        board the panel showed, as the page says it back: with nothing to go by, a change made after the cable moved
        went to whichever board was plugged in then (review of P3BW). Practice has its own shell."""
        if gateway not in hub.states or hub.states[gateway].kind != "gateway":
            return None, None
        expect = expected_serial(gateway)
        if expect is not None:
            # the room has a board now, maybe since the page looked: the page's board, if it said one, must be it, or
            # the change went to the room's new board instead of the one shown (review of P3BX)
            if choice.seen_serial and choice.seen_serial != expect:
                raise HTTPException(409, "The gateway this room keeps is not the board shown on the page any more. Look "
                                         "at it again first. Nothing was changed")
            return expect, choice.seen_jlink   # with a J-Link said, only that board, and it must be the room's
        # nor another room's board: a list from a board chosen before, come late, was on the page, and a Forget on it
        # went to that board though another room had it (review of P3CB). The J-Link said goes too: only that one opens
        other = hub.usb_gateway(choice.seen_serial, choice.seen_jlink)
        if other is not None and other.get("slot") not in (None, gateway):
            raise HTTPException(409, f"{other.get('name') or 'That gateway'} is another room's gateway. Choose that room "
                                     "above to change it. Nothing was changed")
        if choice.seen_serial:
            return choice.seen_serial, choice.seen_jlink
        if choice.seen_jlink:
            return None, choice.seen_jlink
        raise HTTPException(409, "Look at the gateway plugged in by USB again first, so the Hub knows which board it "
                                 "changes. Nothing was changed")

    def usb_board(gateway, usb):
        """Which board is plugged in by USB, by name, and whether it is the gateway chosen on the page; with its device
        serial and J-Link, for the page to say back with a change (write_target)."""
        usb = usb or {}
        serial = usb.get("serial")
        if not serial:
            # software before 0.3.16 says no serial: its J-Link still says which board the panel showed
            return {"name": None, "this": False, "known": False, "serial": None, "jlink": usb["jlink"]} if usb.get("jlink") else None
        if usb.get("jlink"):
            hub.boards.seen("gateway", serial, int(wall_ms()), usb=usb["jlink"])
        board = hub.boards.boards.get(f"gateway:{serial}")
        return {"name": board and board["name"], "this": hub.gateway_boards.get(gateway) == f"gateway:{serial}",
                "known": board is not None, "serial": serial, "jlink": usb.get("jlink")}

    @app.get("/api/boards")
    async def board_list():
        return hub.boards.snapshot()

    @app.put("/api/boards/{board}")
    async def rename_board(board: str, request: BoardName):
        try:
            hub.rename_board(board, request.name)
        except KeyError:
            raise HTTPException(404, "No such board") from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return hub.boards.snapshot()

    @app.delete("/api/boards/{board}")
    async def forget_board(board: str):
        try:
            hub.forget_board(board)
        except KeyError:
            raise HTTPException(404, "No such board") from None
        except ValueError as error:   # being set up over USB just now (Boards.hold)
            raise HTTPException(409, str(error)) from None
        return hub.boards.snapshot()

    @app.post("/api/boards/{board}/certify")
    async def certify_board(board: str):
        try:
            hub.certify_board(board)
        except KeyError:
            raise HTTPException(404, "No such board") from None
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        return hub.boards.snapshot()

    @app.post("/api/boards/{board}/uncertify")
    async def uncertify_board(board: str):
        try:
            hub.uncertify_board(board)
        except KeyError:
            raise HTTPException(404, "No such board") from None
        return hub.boards.snapshot()

    @app.post("/api/boards/{board}/look")
    async def look_for_board(board: str, request: BoardLook):
        try:
            hub.look_for(board, request.kind)
        except KeyError:
            raise HTTPException(404, "No such board") from None
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        return hub.boards.snapshot()

    def chosen(jlink):
        """The J-Link the page chose, for a read: only that board is opened (usb_shell), and the room's own still
        has to be it."""
        if jlink is not None and not re.fullmatch(r"[0-9]{1,20}", jlink):
            raise HTTPException(422, "No such J-Link")
        return {"jlink": jlink} if jlink else {}

    @app.get("/api/wifi/{gateway}/boards")
    async def wifi_boards(gateway: str):
        """The gateways plugged in by USB, for the panel to choose among (hub.wifi_boards)."""
        if gateway not in hub.states or hub.states[gateway].kind == "replay":
            raise HTTPException(404, "No such gateway")
        if hub.states[gateway].kind != "gateway":
            return {"own": False, "boards": []}
        return await asyncio.to_thread(hub.wifi_boards, gateway)

    @app.get("/api/wifi/{gateway}")
    async def wifi_list(gateway: str, jlink: str | None = None):
        more = chosen(jlink)
        return await wifi_step(gateway, lambda wifi, seen: wifi.list(expected_serial(gateway), seen=seen, **more))

    @app.post("/api/wifi/{gateway}")
    async def wifi_add(gateway: str, choice: WifiChoice):
        expect, jlink = write_target(gateway, choice)
        return await wifi_step(gateway, lambda wifi, seen: wifi.add(choice.ssid, choice.password, expect, jlink, seen), "wifi.chosen",
                               choice.ssid)

    @app.post("/api/wifi/{gateway}/scan")
    async def wifi_scan(gateway: str, jlink: str | None = None):
        more = chosen(jlink)
        return await wifi_step(gateway, lambda wifi, seen: wifi.scan(expected_serial(gateway), seen=seen, **more))

    @app.post("/api/bluetooth/{gateway}/scan")
    async def bluetooth_scan(gateway: str, jlink: str | None = None):
        more = chosen(jlink)
        # the board on the shell checked as for Wi-Fi: Nearby asked another room's board (review of P3CG)
        state = hub.states.get(gateway)
        seen = Seen(gateway) if state is not None and state.kind == "gateway" else None
        found = await ask_gateway(gateway, lambda wifi: wifi.bluetooth(expected_serial(gateway), seen=seen, **more))
        return {"plugged_in": found is not None, **(found or {"supported": True, "links": [], "heard": []})}

    @app.post("/api/wifi/{gateway}/use")
    async def wifi_use(gateway: str, choice: WifiChoice):
        expect, jlink = write_target(gateway, choice)
        return await wifi_step(gateway, lambda wifi, seen: wifi.use(choice.ssid, expect, jlink, seen), "wifi.chosen", choice.ssid)

    @app.post("/api/wifi/{gateway}/forget")
    async def wifi_forget(gateway: str, choice: WifiChoice):
        expect, jlink = write_target(gateway, choice)
        return await wifi_step(gateway, lambda wifi, seen: wifi.forget(choice.ssid, expect, jlink, seen), "wifi.forgotten",
                               choice.ssid)

    # No /api/light: a command by hand went round the switch and the light rules, lit the strip with S²I switched off,
    # and nothing turned it off again; the page never used it (review of 11/23, B-143). The light rules alone drive it.

    @app.post("/api/drills", status_code=202)
    async def start_drill(request: DrillRequest):
        if request.gateway not in hub.states:
            raise HTTPException(404, "No such gateway")
        problem = hub.start_drill(request.gateway, request.kind)
        if problem:
            raise HTTPException(409, problem)
        return {"accepted": True}

    @app.post("/api/drills/trace/use")
    async def use_trace():
        shape = hub.traced_shape()
        if shape is None:
            raise HTTPException(409, "No walk has given a room")
        try:
            checked = RoomShape(**shape).model_dump()
            zones = [Zone(**zone).model_dump() for zone in hub.traced_zones()]
        except ValueError:
            raise HTTPException(409, "That room does not fit. Draw it in Room instead") from None
        hub.use_trace(checked, zones)
        return {"shape": checked}

    @app.post("/api/drills/strip/use")
    async def use_strip():
        shape = hub.measured_strip()
        if shape is None:
            raise HTTPException(409, "No strip on a wall has been found")
        try:
            checked = RoomShape(**shape).model_dump()
        except ValueError:
            raise HTTPException(409, "That strip does not fit. Draw it in Room instead") from None
        return {"shape": hub.save_shape(checked)}

    @app.post("/api/drills/places/skip", status_code=202)
    async def skip_place():
        hub.skip_place()
        return {}

    @app.post("/api/drills/places/use")
    async def use_places():
        zones = hub.marked_zones()
        if zones is None:
            raise HTTPException(409, "No places have been marked")
        try:
            checked = [Zone(**zone).model_dump() for zone in zones]
        except ValueError:
            raise HTTPException(409, "Those areas do not fit. Draw them in Areas instead") from None
        hub.save_layout(checked)
        return {"zones": checked}

    @app.delete("/api/drills", status_code=202)
    async def end_drill():
        hub.end_drill()
        return {"accepted": True}

    @app.post("/api/care/ack", status_code=202)
    async def acknowledge_care(request: CareAck):
        if request.gateway not in hub.states:
            raise HTTPException(404, "No such gateway")
        hub.acknowledge_care(request.gateway, request.by.strip())
        return {"accepted": True}

    def voice_or_409():
        if hub.voice is None:
            raise HTTPException(409, "The voice assistant is off")
        return hub.voice

    @app.get("/api/voice")
    async def voice_state():
        if hub.voice is None:
            return {"enabled": hub.settings["voice"]["enabled"], "running": False,
                    "problem": None if hub.config.voice_models is not None else "The Hub was started without the voice assistant"}
        return {"running": True, **hub.voice.snapshot()}

    @app.get("/api/voice/facts")
    async def voice_facts():
        """What the assistant's language model is told about the room, as it would be told now."""
        return {"facts": voice_or_409().facts()}

    @app.post("/api/voice/wake", status_code=202)
    async def voice_wake():
        voice_or_409().wake()
        return {"accepted": True}

    def not_while_caring(voice):
        """A test sound or sentence would cut off the question or "staff are told" (sixth review)."""
        if voice.assistant.asking or voice.assistant.alarm:
            raise HTTPException(409, "It is asking after someone or calling for help. Try again once that is over")

    @app.post("/api/voice/say", status_code=202)
    async def voice_say(request: VoiceSay):
        voice = voice_or_409()
        not_while_caring(voice)
        if request.text:
            voice.say("custom", request.lang, text=request.text)
        else:
            voice.say(request.key or "test", request.lang)
        return {"accepted": True}

    @app.post("/api/voice/sound", status_code=202)
    async def voice_sound(request: VoiceSound):
        voice = voice_or_409()
        not_while_caring(voice)
        voice.sound(request.sound)
        return {"accepted": True}

    @app.post("/api/voice/stop", status_code=202)
    async def voice_stop():
        voice = voice_or_409()
        voice.stop()
        voice.assistant.question_cut()   # a question it stopped is asked again (fifteenth review)
        return {"accepted": True}

    @app.post("/api/coach", status_code=202)
    async def coach(request: CoachRequest):
        """What to do next, for the body view to show, with a countdown: for tuning the rules with someone in the room."""
        hub.coach = {"text": request.text, "seconds": request.seconds, "t_ms": int(wall_ms())}
        hub.publish({"type": "coach", **hub.coach})
        return hub.coach

    @app.get("/api/coach")
    async def coach_now():
        return getattr(hub, "coach", None) or {}

    @app.post("/api/flags", status_code=202)
    async def flag(request: FlagRequest):
        if request.gateway not in hub.states:
            raise HTTPException(404, "No such gateway")
        return hub.flag(request.gateway, request.what, request.note)

    @app.post("/api/notify/test", status_code=202)
    async def test_notification():
        hub.test_notification()
        return {"accepted": True}

    @app.get("/api/recordings")
    async def recordings():
        return [{"name": name, "bytes": path.stat().st_size} for name, path in hub.recordings().items()]

    @app.get("/api/recordings/room")
    async def recordings_room():
        """The Hub's recordings and their room, those found from before, and the rest of the folder (B-111)."""
        return await asyncio.to_thread(hub.recordings_status)

    @app.post("/api/recordings/due")
    async def answer_due_recordings(request: DueRecordings):
        """The page's question about recordings older than the days kept: delete those shown (their token), or keep every
        recording from now on (keep_days 0). stop_asking: later ones go without asking (the user, 11/25). Nothing is
        changed by an answer that is refused, and keeping, with or without asking again, is one change: stop_asking
        written first, a tidy between it and the keeping or the token's check deleted recordings (review of P3AR)."""
        if request.action == "keep":
            hub.update_settings({"privacy": {"keep_days": 0, **({"ask_before_delete": False} if request.stop_asking else {})}})
            hub.recordings_due = None
            return {"deleted": 0}
        try:
            gone = await asyncio.to_thread(hub.delete_due_recordings, request.token or "")
        except ValueError:
            raise HTTPException(409, "The old recordings have changed since they were shown. Look again.")
        except OSError as exc:
            raise HTTPException(503, f"The list of recordings could not be written: {exc}")
        if request.stop_asking:   # only once those shown were the ones deleted
            hub.update_settings({"privacy": {"ask_before_delete": False}})
        return {"deleted": len(gone)}

    @app.post("/api/recordings/earlier/adopt")
    async def adopt_earlier_recordings(request: AdoptEarlier):
        """The user lets the Hub apply its limits to the recordings found from before, those the page showed (its
        token), by age and by room like its own (reviews P2X to P2Z)."""
        from .store import EarlierChanged
        try:
            taken = await asyncio.to_thread(hub.adopt_earlier_recordings, request.token)   # each read whole: off the Hub's thread
        except EarlierChanged:
            raise HTTPException(409, "The recordings from before have changed since they were shown. Look at them again.")
        except OSError as exc:
            raise HTTPException(503, f"The list of recordings could not be written: {exc}")
        return {"taken": len(taken)}

    @app.post("/api/replay", status_code=202)
    async def start_replay(request: ReplayRequest):
        name = request.recording
        if name is None:
            if request.gateway is None or request.at_ms is None:
                raise HTTPException(422, "Name a recording, or a gateway and a moment")
            name = hub.recording_at(request.gateway, request.at_ms)
            if name is None:
                raise HTTPException(404, "No recording holds that moment")
        if name not in hub.recordings():
            raise HTTPException(404, "No such recording")
        hub.start_replay(name, request.speed, request.at_ms)   # a moment in a named recording too: the progress bar
        return {"recording": name}

    @app.post("/api/replay/pause", status_code=202)
    async def pause_replay(request: ReplayPause):
        if not hub.replay_running():
            raise HTTPException(409, "No recording is playing")
        hub.replay_source.pause(request.paused)
        return {"paused": request.paused}

    @app.delete("/api/replay", status_code=204)
    async def stop_replay():
        hub.stop_replay()

    @app.post("/api/sim/update", status_code=202)
    async def simulate_update():
        if hub.fake is None:
            raise HTTPException(409, "Simulation is off")
        hub.simulate_update()
        return {"accepted": True}

    @app.post("/api/sim/act", status_code=202)
    async def practice(request: Practice):
        if hub.fake is None:
            raise HTTPException(409, "Simulation is off")
        hub.practice(request.action)
        return {"accepted": True}

    @app.websocket("/ws/live")
    async def live(socket: WebSocket):
        if foreign_origin(socket.headers):
            await socket.close(code=1008)
            return
        await socket.accept()
        queue = hub.subscribe()
        try:
            await socket.send_json({"type": "state", **hub.snapshot()})
            while True:
                await socket.send_json(await queue.get())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.unsubscribe(queue)

    # The page says which build it is: the first state it heard could be from a Hub updated since it was loaded, and
    # that was taken for its own (review P2A, B-132).
    @app.get("/", include_in_schema=False)
    @app.get("/index.html", include_in_schema=False)
    async def page():
        text = (WEB / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(text.replace("<head>", f'<head>\n<meta name="s2i-build" content="{hub.web_build}">', 1))

    app.mount("/", FreshFiles(directory=WEB, html=True), name="web")
    return app
