"""Command line for a running Hub, for rehearsals and test scripts. Standard library only."""
import argparse
from datetime import datetime
import json
import sys
import urllib.error
import urllib.request

ROOM = "/api/rooms/default"


def call(args, path, method="GET", body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(args.hub + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        raw = response.read()
    return json.loads(raw) if raw else None


def stamp(ms):
    return datetime.fromtimestamp(ms / 1000).strftime("%H:%M:%S") if ms else "-"


def show_gateway(g):
    gw, radar, link = g["gateway"], g["radar"], g["link"]
    print(f"{g['id']}  {g['address'] or 'searching'}  {'connected' if g['connected'] else 'disconnected'}")
    print(f"  firmware  {gw['version'] or 'not reported'}"
          f"{'' if gw['confirmed'] is None else ' confirmed' if gw['confirmed'] else ' test image'}")
    print(f"  radar     {radar['state']}  {link['fps_10s']}/{link['expected_fps']} frames/s  "
          f"{link['drops_60s']} dropped and {link['attempts_60s']} connection attempts in the last minute")
    print(f"  light     {g['light']['state']}")
    for zone in g["zones"]:
        tracks = f"  tracks {zone['tracks']}" if zone["tracks"] else ""
        print(f"  zone      {zone['name']}: {zone['state']}{tracks}")
    for alert in g["alerts"]:
        print(f"  ALERT     {alert['level']} {alert['key']} since {stamp(alert['since_ms'])}")


def status(args):
    state = call(args, "/api/state")
    for gateway in state["gateways"]:
        show_gateway(gateway)
    print(f"room layout version {state['room']['version']}")


def check(args):
    """Exit 0 only when every real gateway is connected, the radar is online and nothing is alerting."""
    problems = []
    for g in call(args, "/api/state")["gateways"]:
        if g["kind"] == "replay":
            continue
        if not g["connected"]:
            problems.append(f"{g['id']}: gateway disconnected. {g['error']}")
        elif g["radar"]["state"] != "online":
            problems.append(f"{g['id']}: radar {g['radar']['state']}")
        problems += [f"{g['id']}: {alert['key']}" for alert in g["alerts"]]
    print("\n".join(problems) or "OK")
    return 1 if problems else 0


def timeline(args):
    query = f"/api/timeline?limit={args.limit}" + (f"&gateway={args.gateway}" if args.gateway else "")
    for entry in call(args, query):
        print(stamp(entry["t_ms"]), entry["gateway"], entry["kind"], json.dumps(entry["detail"]))


def history(args):
    for entry in call(args, f"/api/devices/{args.gateway}/history"):
        print(stamp(entry["t_ms"]), entry["kind"], json.dumps(entry["detail"]))


def recordings(args):
    for item in call(args, "/api/recordings"):
        print(f"{item['bytes'] / 1e6:8.1f} MB  {item['name']}")


def replay(args):
    call(args, "/api/replay", "POST", {"recording": args.recording, "speed": args.speed})
    print("Replaying", args.recording)


def stop(args):
    call(args, "/api/replay", "DELETE")


def zones(args):
    layout = call(args, f"{ROOM}/layout")
    print(f"version {layout['version']}, saved {stamp(layout['saved_ms'])}")
    for zone in layout["zones"]:
        print(f"  {zone['name']} ({zone['kind']})  x {zone['x0']} to {zone['x1']} m, y {zone['y0']} to {zone['y1']} m")


def restore(args):
    print("Saved as version", call(args, f"{ROOM}/restore", "POST", {"version": args.version})["version"])


def main():
    parser = argparse.ArgumentParser(description="Talk to a running S2I Hub")
    parser.add_argument("--hub", default="http://127.0.0.1:8785")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="Gateways, radar, zones and alerts").set_defaults(run=status)
    commands.add_parser("check", help="Exit 0 only if everything is healthy").set_defaults(run=check)
    command = commands.add_parser("timeline", help="Recent events")
    command.add_argument("--gateway")
    command.add_argument("--limit", type=int, default=30)
    command.set_defaults(run=timeline)
    command = commands.add_parser("history", help="Firmware versions and restarts")
    command.add_argument("gateway", nargs="?", default="gw-1")
    command.set_defaults(run=history)
    commands.add_parser("recordings", help="Recordings available to replay").set_defaults(run=recordings)
    command = commands.add_parser("replay", help="Play a recording")
    command.add_argument("recording")
    command.add_argument("--speed", type=float, default=1)
    command.set_defaults(run=replay)
    commands.add_parser("stop", help="Stop the replay").set_defaults(run=stop)
    commands.add_parser("zones", help="Current room layout").set_defaults(run=zones)
    command = commands.add_parser("restore", help="Make an earlier layout current as a new version")
    command.add_argument("version", type=int)
    command.set_defaults(run=restore)
    args = parser.parse_args()
    args.hub = args.hub.rstrip("/")
    try:
        return args.run(args) or 0
    except urllib.error.HTTPError as error:
        print(f"Hub refused the request ({error.code}): {error.read().decode(errors='replace')}", file=sys.stderr)
    except OSError as error:
        print(f"No Hub at {args.hub}: {error}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
