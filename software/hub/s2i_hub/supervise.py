"""Keep the Hub running: start it, and start it again when it ends without being asked to. On 11/23 at 02:05 the Hub
was ended from outside and nothing started it again, so the room was not watched until morning (review of 11/23,
B-010). Closing it on purpose (Close S2I Hub, POST /api/quit, Ctrl+C) ends it with code 0, and another Hub already
running with code 3; this stops on either. Anything else is started again after 5 s, longer if it keeps failing at once.

python -m s2i_hub.supervise [the Hub's own arguments]"""
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import time

from .__main__ import ALREADY_RUNNING
from .single import AlreadyRunning, hold

NO_WINDOW = 0x08000000
PACKAGE_ROOT = Path(__file__).resolve().parents[1]   # where python -m s2i_hub finds the package
LOG_BYTES = 20 * 1024 ** 2   # the Hub's output is kept in hub.log, and the one before in hub.log.1
SETTLED_S = 120              # a Hub that ran this long before ending is started again at once (after 5 s)
WAITS_S = (5, 15, 30, 60)


def data_dir(args):
    for i, arg in enumerate(args):
        if arg == "--data-dir" and i + 1 < len(args):
            return Path(args[i + 1])
        if arg.startswith("--data-dir="):
            return Path(arg.split("=", 1)[1])
    return Path.home() / ".s2i" / "hub"


def log_file(folder):
    log = folder / "hub.log"
    try:
        if log.stat().st_size > LOG_BYTES:
            log.replace(log.with_name("hub.log.1"))
    except OSError:
        pass
    return log.open("ab")


def say(stream, text):
    stream.write(f"{datetime.now().isoformat(timespec='seconds')} supervise: {text}\n".encode())
    stream.flush()


def supervise(command, folder, sleep=time.sleep, clock=time.monotonic, runs=None):
    """Runs command until it ends with 0 or ALREADY_RUNNING. Returns the last exit code. runs limits the starts, for tests."""
    fails = 0
    started = 0
    while True:
        began = clock()
        try:
            with log_file(folder) as log:
                say(log, "starting the Hub")
                hub = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, cwd=PACKAGE_ROOT,
                                       creationflags=NO_WINDOW if sys.platform == "win32" else 0)
                code = hub.wait()
                lived = clock() - began
                if code in (0, ALREADY_RUNNING):
                    try:
                        say(log, f"the Hub ended with {code}; not starting it again")
                    except OSError:
                        pass   # a closing decided is kept: the log failing does not start it again (Codex's review of 3db1049)
                    return code
                fails = 0 if lived >= SETTLED_S else fails + 1
                wait = WAITS_S[min(fails, len(WAITS_S) - 1)]
                say(log, f"the Hub ended with {code} after {lived:.0f} s without being closed; starting it again in {wait} s")
        except OSError as exc:
            # its log could not be opened, or the Hub not started at all: still tried again, never given up on
            # (Codex's review of aea101d)
            code, fails = None, fails + 1
            wait = WAITS_S[min(fails, len(WAITS_S) - 1)]
            print(f"supervise: could not start the Hub: {exc!r}; trying again in {wait} s", file=sys.stderr, flush=True)
        started += 1
        if runs is not None and started >= runs:
            return code
        sleep(wait)


def main():
    args = sys.argv[1:]
    folder = data_dir(args)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        held = hold(folder / "supervise")   # noqa: F841 - one of these to a data folder
    except AlreadyRunning:
        return ALREADY_RUNNING
    command = [sys.executable, "-X", "utf8", "-m", "s2i_hub", *args]
    return supervise(command, folder)


if __name__ == "__main__":
    sys.exit(main())
