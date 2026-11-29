"""What the Hub knows about the room right now, as short lines the language model can answer from (brain.py): each
person the radar sees, with their posture, how long, where and whether they are moving; any concern the Hub has;
what happened lately; the light, the services, the devices and the time. Only what the Hub itself shows on its pages,
and none of it leaves this computer."""
from datetime import datetime
import math

POSTURES = {"stand": "standing", "sit": "sitting", "lie": "lying down, on a bed or sofa", "floor": "on the floor"}
WALKING_M_S = .3
EVENT_KINDS = ("posture.changed", "care.check", "care.alert", "care.cleared", "gesture.wave", "zone.entered", "zone.left")


def colour_name(rgb):
    """The nearest of the brain's colour names: with numbers the model told an orange strip it was blue (11/20)."""
    from .brain import COLOURS
    try:
        r, g, b = (int(v) for v in rgb)
    except (TypeError, ValueError):
        return "unknown"
    return min(COLOURS, key=lambda name: sum((x - y) ** 2 for x, y in zip(COLOURS[name], (r, g, b))))


def ago(ms):
    s = max(0, round(ms / 1000))
    if s < 90:
        return f"{s} s"
    if s < 5400:
        return f"{round(s / 60)} min"
    return f"{s / 3600:.1f} h"


def people(state, now_ms, last_change=None):
    """One line per person the radar sees, or why it sees nobody. last_change: (t_ms, posture) of the newest posture
    change on the timeline, which outlasts a restart of the Hub, when the posture tracker's own memory does not."""
    if not state.connected:
        return ["The radar's gateway is not connected, so the Hub cannot see the room right now"]
    frame = state.frame or {}
    if not frame or now_ms - frame.get("t_ms", 0) > 5000:
        return ["The radar has not reported for a few seconds, so who is in the room is not known right now"]
    targets = frame.get("targets", [])
    if not targets:
        # Said outright: told only this, the model answered "what posture am I in?" from an event 42 min old (11/20)
        return ["The radar sees nobody in the room right now, so it cannot tell anyone's posture or place: say it does "
                "not see them at the moment (the events below are history, not now)"]
    zones = {}
    for zone in state.zones.snapshot():
        for track in zone.get("tracks", []):
            zones.setdefault(track, []).append(zone.get("name") or zone.get("kind"))
    radar = state.radar_pose
    lines = []
    for n, target in enumerate(targets, 1):
        track = target["id"]
        posture = POSTURES.get(target.get("posture"), "posture not known yet")
        entry = state.postures.tracks.get(track)
        since_ms = entry.swapped_ms if entry and entry.swapped_ms and target.get("posture") else None
        if since_ms is not None and len(targets) == 1 and last_change and last_change[1] == target.get("posture"):
            since_ms = min(since_ms, last_change[0])
        since = f" for about {ago(now_ms - since_ms)}" if since_ms is not None else ""
        x, y = target.get("x_mm", 0) / 1000, target.get("y_mm", 0) / 1000
        away = math.hypot(x - radar["x"], y - radar["y"])
        speed = math.hypot(target.get("vx_mm_s", 0), target.get("vy_mm_s", 0)) / 1000
        moving = "walking" if speed >= WALKING_M_S else "keeping still"
        where = f", in the {' and '.join(zones[track])} area" if track in zones else ""
        lines.append(f"Person {n}: {posture}{since}, {moving}, about {away:.1f} m from the radar{where}")
    return lines


def history(hub, gateway, limit=6):
    return hub.timeline.history(gateway, EVENT_KINDS, limit) if hub.timeline else []


def events(entries, now_ms):
    lines = []
    for entry in entries:
        d = entry["detail"]
        kind = entry["kind"]
        if kind == "posture.changed":
            what = f"someone went from {POSTURES.get(d.get('was'), 'unknown')} to {POSTURES.get(d.get('posture'), 'unknown')}"
        elif kind == "care.check":
            what = "the Hub started asking if someone was all right"
        elif kind == "care.alert":
            what = "the Hub told staff someone may need help"
        elif kind == "care.cleared":
            what = f"a concern ended ({d.get('reason', 'ended')})"
        elif kind == "gesture.wave":
            what = "someone waved"
        else:
            what = f"someone {'came into' if kind == 'zone.entered' else 'left'} the {d.get('name') or d.get('kind')} area"
        lines.append(f"{len(lines) + 1}) {ago(now_ms - entry['t_ms'])} ago, {what}")
    return lines


def describe(hub, gateway, voice_state, now_ms):
    """Everything above as one block of lines."""
    state = hub.states.get(gateway)
    lines = [f"Local time: {datetime.now().strftime('%A %d %B %Y, %H:%M')}", f"Room: {hub.settings['room_name']}"]
    if state is not None:
        entries = history(hub, gateway)
        change = next(((e["t_ms"], e["detail"].get("posture")) for e in entries if e["kind"] == "posture.changed"), None)
        lines += people(state, now_ms, change)
        occupancy = state.occupancy(now_ms).get("state")
        if occupancy:
            lines.append(f"The room looks {occupancy}")
        concern = state.care.snapshot(now_ms) or state.rest.snapshot(now_ms)
        if concern:
            lines.append(f"Concern: the Hub is {'calling staff about' if concern.get('stage') == 'alert' else 'asking after'} "
                         f"someone{' on the floor' if concern.get('floor') else ''}")
        lines.append(f"Radar: {state.radar.snapshot(state.connected)['state']}")
        recent = events(entries, now_ms)
        if recent:
            lines.append("What happened lately, 1) being the most recent: " + "; ".join(recent))
    scene = hub.settings["lights"]["scene"]
    director = hub.directors.get(gateway)
    online = bool(director and director.online)
    light = "off" if not scene["on"] else (f"on, {scene['effect']}, colour {colour_name(scene['color'])}, "
                                            f"brightness {scene['brightness']}%")
    lines.append(f"Light strip: {light}{'' if online else ' (the strip itself is not connected right now)'}")
    before = getattr(getattr(hub, "voice", None), "light_before", None)
    if isinstance(before, dict) and before.get("color") is not None:
        was = "off" if not before.get("on") else (f"on, {before.get('effect')}, colour {colour_name(before['color'])}, "
                                                  f"brightness {before.get('brightness')}%")
        lines.append(f"Light strip before the last change asked by voice: {was}")   # "换回之前的颜色" (11/29)
    guest = hub.settings["guest"]
    lines.append(f"Do not disturb: {'on' if guest['do_not_disturb'] else 'off'}; housekeeping asked for: "
                 f"{'yes' if guest['make_up_room'] else 'no'}")
    lines.append(f"Your own speaker volume: {hub.settings['voice']['volume']}%")
    if voice_state in ("asking", "alarm"):
        lines.append("You are in the middle of " + ("asking someone if they are all right" if voice_state == "asking"
                                                     else "calling staff for someone"))
    return "\n".join(f"- {line}" for line in lines)
