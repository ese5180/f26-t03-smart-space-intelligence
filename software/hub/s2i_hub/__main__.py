"""Run the S2I Hub: python -m s2i_hub --gateway GATEWAY_IP"""
import argparse
from datetime import datetime
import faulthandler
import os
from pathlib import Path
import socket
import sys

import uvicorn

from .api import create_app
from .hub import AUTO, Config, Hub
from .single import AlreadyRunning, hold, hold_live

AUTO_LINKS = 2   # rooms an installed Hub searches for: Gateway 1 and Gateway 2 at once (11/26)


PRIVATE = Path.home() / ".s2i" / "private"
ALREADY_RUNNING = 3   # the exit code that tells supervise.py not to start this Hub again
DID_NOT_START = 4     # it never had its port (startup failed, or the port is taken): supervise.py tries again


def say(text):
    print(f"{datetime.now().isoformat(timespec='seconds')} S2I Hub: {text}", flush=True)


def watch_windows_closing():
    """Windows ends a console program at once when its console is closed, or at log off or shut down, and nothing of
    the Hub's own would say so (review of 11/23, B-018). This only writes down that it came."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    names = {0: "Ctrl+C", 1: "Ctrl+Break", 2: "the console closing", 5: "log off", 6: "shut down"}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
    def handler(event):
        say(f"Windows is ending this program ({names.get(event, event)})")
        return False   # and lets Windows go on as it would have
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)
    return handler   # kept, or the callback is collected


def arguments(argv=None):
    parser = argparse.ArgumentParser(description="S2I Hub, the local room backend")
    parser.add_argument("--gateway", action="append", default=[],
                        help="Gateway host or host:port, or 'auto' to search the local networks. Repeat for more")
    parser.add_argument("--simulate", action="store_true", help="Also run a built-in gateway tagged synthetic")
    parser.add_argument("--auto-links", type=int, default=AUTO_LINKS,
                        help="With only 'auto' given: how many gateways are searched for, each its own room")
    parser.add_argument("--recordings", action="append", type=Path, default=[], help="Extra folder of JSONL recordings")
    parser.add_argument("--data-dir", type=Path, default=Path.home() / ".s2i" / "hub",
                        help="Timeline and records; keep it outside Git")
    # appended to a default, the default could not be left out: an installed Hub given its own folder offered this
    # computer's private releases as well (review C1-19, B-110)
    parser.add_argument("--images", action="append", type=Path, default=None,
                        help="Folder of signed gateway images, one folder per release. Repeat for more; given, "
                             "~/.s2i/private/releases is not used")
    parser.add_argument("--test-images", type=Path, default=PRIVATE / "releases-test", help="Folder of images that must fail, for the safety tests")
    parser.add_argument("--radar-images", type=Path, default=None,
                        help="Folder of the radar node's builds (radar*.uf2); by default releases-xiao in --private. "
                             "An installed Hub has its own (review P2S)")
    parser.add_argument("--private", type=Path, default=PRIVATE, help="Where this computer keeps its signing key; keep it outside Git")
    parser.add_argument("--port", type=int, default=8785)
    parser.add_argument("--voice-models", type=Path, default=Path.home() / ".s2i" / "voice-models",
                        help="The voice assistant's models (install.ps1 -Voice fetches them)")
    parser.add_argument("--voice-python", type=Path, default=Path.home() / ".s2i" / "venvs" / "voice" / "Scripts" / "python.exe",
                        help="The voice environment's Python, which runs the models")
    parser.add_argument("--no-voice", action="store_true", help="Run without the voice assistant")
    parser.add_argument("--llm-server", type=Path, default=None,
                        help="llama-server.exe to run the language model with, instead of LM Studio (an install's own)")
    parser.add_argument("--llm-model-file", type=Path, default=None, help="The GGUF model --llm-server runs")
    args = parser.parse_args(argv)
    if args.images is None:
        args.images = [PRIVATE / "releases"]
    if not args.gateway and not args.simulate:
        args.gateway = [AUTO]
    # Each gateway its own room, both heard at once (the user, 11/26: "hub要能同时收到gw1和2的信息"): the installed
    # Hub, started with one 'auto', searches for this many, each link keeping the board it first heard (boards.py)
    if args.gateway and all(gateway.partition(":")[0] == AUTO for gateway in args.gateway):
        args.gateway += [args.gateway[0]] * max(0, args.auto_links - len(args.gateway))
    return args


def take_port(port):
    """The Hub's port, bound before anything of the Hub starts, or None if another program has it. Bound by uvicorn
    itself, it was taken only after the Hub had started: a second Hub took the gateway's one receiver and the speaker
    first, and only then found the port taken and stopped (review C1-11, B-045). Exclusive on Windows, where a socket
    can otherwise be bound over another's."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "nt":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        sock.bind(("127.0.0.1", port))
    except OSError:
        sock.close()
        return None
    return sock


def main():
    args = arguments()
    config = Config(args.data_dir, args.gateway, args.recordings, args.simulate, args.images, args.test_images, args.private,
                    None if args.no_voice else args.voice_models, args.voice_python, radar_images=args.radar_images,
                    llm_server=args.llm_server, llm_model_file=args.llm_model_file)
    try:
        held = hold(args.data_dir)   # noqa: F841 - kept for as long as the Hub runs
    except AlreadyRunning as exc:
        say(str(exc))
        raise SystemExit(ALREADY_RUNNING) from None
    args.data_dir.mkdir(parents=True, exist_ok=True)
    faults = (args.data_dir / "faults.log").open("a", encoding="utf-8")   # a crash in native code leaves its stacks here
    faults.write(f"--- {datetime.now().isoformat(timespec='seconds')} S2I Hub started\n")
    faults.flush()
    faulthandler.enable(faults, all_threads=True)
    closing = watch_windows_closing()   # noqa: F841 - kept for as long as the Hub runs
    listening = take_port(args.port)
    if listening is None:
        say(f"did not start: port {args.port} is taken by another program, and nothing of the Hub was begun")
        raise SystemExit(DID_NOT_START)
    try:
        # with a gateway to connect to, the computer's one live Hub; simulation and replays alone take nothing
        live = hold_live() if args.gateway else None   # noqa: F841 - kept for as long as the Hub runs
    except AlreadyRunning as exc:
        listening.close()
        say(f"{exc}; nothing of this Hub was begun")
        raise SystemExit(ALREADY_RUNNING) from None
    say(f"http://127.0.0.1:{args.port}/  data: {args.data_dir}")
    hub = Hub(config)
    hub.port = args.port
    # Open pages hold sockets: the server closes them rather than wait on them for ever once told to stop
    server = uvicorn.Server(uvicorn.Config(create_app(hub), host="127.0.0.1", port=args.port, log_level="warning",
                                           timeout_graceful_shutdown=5))
    hub.on_quit = lambda: setattr(server, "should_exit", True)   # POST /api/quit
    hub.listening = lambda: server.started
    try:
        server.run(sockets=[listening])
    finally:
        say("stopped" if server.started else "did not start")
    if not server.started:
        # uvicorn returns from a failed startup as from a clean stop, and supervise took it for being closed and
        # never tried again (review of aea101d, B-010)
        raise SystemExit(DID_NOT_START)


if __name__ == "__main__":
    main()
