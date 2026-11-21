"""Run the S2I Hub: python -m s2i_hub --gateway GATEWAY_IP"""
import argparse
from pathlib import Path

import uvicorn

from .api import create_app
from .hub import AUTO, Config, Hub
from .single import AlreadyRunning, hold


PRIVATE = Path.home() / ".s2i" / "private"


def main():
    parser = argparse.ArgumentParser(description="S2I Hub, the local room backend")
    parser.add_argument("--gateway", action="append", default=[],
                        help="Gateway host or host:port, or 'auto' to search the local networks. Repeat for more")
    parser.add_argument("--simulate", action="store_true", help="Also run a built-in gateway tagged synthetic")
    parser.add_argument("--recordings", action="append", type=Path, default=[], help="Extra folder of JSONL recordings")
    parser.add_argument("--data-dir", type=Path, default=Path.home() / ".s2i" / "hub",
                        help="Timeline and records; keep it outside Git")
    parser.add_argument("--images", action="append", type=Path, default=[PRIVATE / "releases"],
                        help="Folder of signed gateway images, one folder per release")
    parser.add_argument("--test-images", type=Path, default=PRIVATE / "releases-test", help="Folder of images that must fail, for the safety tests")
    parser.add_argument("--private", type=Path, default=PRIVATE, help="Where this computer keeps its signing key; keep it outside Git")
    parser.add_argument("--port", type=int, default=8785)
    parser.add_argument("--voice-models", type=Path, default=Path.home() / ".s2i" / "voice-models",
                        help="The voice assistant's models (install.ps1 -Voice fetches them)")
    parser.add_argument("--voice-python", type=Path, default=Path.home() / ".s2i" / "venvs" / "voice" / "Scripts" / "python.exe",
                        help="The voice environment's Python, which runs the models")
    parser.add_argument("--no-voice", action="store_true", help="Run without the voice assistant")
    args = parser.parse_args()
    if not args.gateway and not args.simulate:
        args.gateway = [AUTO]
    config = Config(args.data_dir, args.gateway, args.recordings, args.simulate, args.images, args.test_images, args.private,
                    None if args.no_voice else args.voice_models, args.voice_python)
    try:
        held = hold(args.data_dir)   # noqa: F841 - kept for as long as the Hub runs
    except AlreadyRunning as exc:
        raise SystemExit(str(exc)) from None
    print(f"S2I Hub: http://127.0.0.1:{args.port}/  data: {args.data_dir}", flush=True)
    hub = Hub(config)
    hub.port = args.port
    # Open pages hold sockets: the server closes them rather than wait on them for ever once told to stop
    server = uvicorn.Server(uvicorn.Config(create_app(hub), host="127.0.0.1", port=args.port, log_level="warning",
                                           timeout_graceful_shutdown=5))
    hub.on_quit = lambda: setattr(server, "should_exit", True)   # POST /api/quit
    server.run()


if __name__ == "__main__":
    main()
