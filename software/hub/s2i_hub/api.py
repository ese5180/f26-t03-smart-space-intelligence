"""REST, WebSocket and the page. Loopback only: there are no users or permissions yet (SEC-03)."""
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .rooms import ROOM_ID, TEMPLATE, ZONE_KINDS

WEB = Path(__file__).resolve().parents[1] / "web"
LOCAL_HOSTS = ("127.0.0.1", "localhost")
MAX_ZONES = 20
MIN_ZONE_M = .2
ROOM_M = 12              # farther than the radar's reach in any direction


class ReplayRequest(BaseModel):
    recording: str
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

    @model_validator(mode="after")
    def unique_ids(self):
        if len({zone.id for zone in self.zones}) != len(self.zones):
            raise ValueError("Zone ids must be unique")
        return self


class Restore(BaseModel):
    version: int = Field(ge=1)


def foreign_origin(headers):
    """Room positions are private; a page from another site must not read or drive the Hub."""
    origin = headers.get("origin")
    return bool(origin) and urlsplit(origin).hostname not in LOCAL_HOSTS


def create_app(hub):
    @asynccontextmanager
    async def lifespan(_):
        await hub.start()
        yield
        await hub.stop()

    app = FastAPI(title="S2I Hub", lifespan=lifespan, docs_url="/api/docs", redoc_url=None,
                  openapi_url="/api/openapi.json")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[*LOCAL_HOSTS, "testserver"])

    @app.middleware("http")
    async def reject_foreign_origin(request: Request, call_next):
        if request.method != "GET" and foreign_origin(request.headers):
            return JSONResponse({"detail": "Foreign origin"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache"  # An updated Hub must not meet a page kept from before.
        return response

    @app.get("/api/state")
    async def state():
        return hub.snapshot()

    @app.get("/api/windows")
    async def windows():
        return {"open": len(hub.subscribers)}

    @app.get("/api/timeline")
    async def timeline(gateway: str | None = None, after_id: int = 0, limit: int = Query(200, ge=1, le=500)):
        return hub.timeline.list(gateway, after_id, limit)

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
        return hub.save_layout([zone.model_dump() for zone in layout.zones])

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

    @app.get("/api/recordings")
    async def recordings():
        return [{"name": name, "bytes": path.stat().st_size} for name, path in hub.recordings().items()]

    @app.post("/api/replay", status_code=202)
    async def start_replay(request: ReplayRequest):
        if request.recording not in hub.recordings():
            raise HTTPException(404, "No such recording")
        hub.start_replay(request.recording, request.speed)
        return {"recording": request.recording}

    @app.delete("/api/replay", status_code=204)
    async def stop_replay():
        hub.stop_replay()

    @app.post("/api/sim/update", status_code=202)
    async def simulate_update():
        if hub.fake is None:
            raise HTTPException(409, "Simulation is off")
        hub.simulate_update()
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

    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app
