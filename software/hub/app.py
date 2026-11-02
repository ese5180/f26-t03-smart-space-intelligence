"""S²I Hub as a desktop application: start the backend, open its own window, stop together.

If a Hub is already running this only opens a window onto it, and leaves that Hub running."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

HERE = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8785/"
START_TIMEOUT_S = 20
OPEN_TIMEOUT_S = 30   # a window that never connects does not keep the Hub running
CLOSE_GRACE_S = 30    # a reloading page reconnects within this long, and someone reopening the window finds the Hub here
POLL_S = 1
NO_WINDOW = 0x08000000
PROFILE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "S2I Hub" / "window"
LOG = Path.home() / ".s2i" / "hub" / "hub.log"
DEFAULT_ARGS = ("--gateway", "auto", "--simulate")   # the real room, with practice one click away
BROWSERS = (Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"))


def hub_is_up():
    try:
        with urllib.request.urlopen(URL + "api/state", timeout=1):
            return True
    except (urllib.error.URLError, OSError):
        return False


def start_hub():
    python = Path(sys.executable)
    console = python.with_name("python.exe")  # pythonw has no stdout for the Hub's first line
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("ab") as log:  # there is no console, so this is the only trace of a failure
        hub = subprocess.Popen([console if console.exists() else python, "-X", "utf8", HERE / "run.py", *(sys.argv[1:] or DEFAULT_ARGS)],
                               creationflags=NO_WINDOW, stdout=log, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + START_TIMEOUT_S
    while time.monotonic() < deadline and not hub_is_up():
        time.sleep(.2)
    return hub


def open_window():
    browser = next((path for path in BROWSERS if path.exists()), None) or shutil.which("msedge")
    if browser is None:
        webbrowser.open(URL)
        return
    subprocess.Popen([browser, f"--app={URL}", f"--user-data-dir={PROFILE}", "--window-size=1440,900",
                      "--no-first-run", "--no-default-browser-check", "--disable-extensions"])


def windows_open():
    try:
        with urllib.request.urlopen(URL + "api/windows", timeout=1) as response:
            return json.load(response)["open"]
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        return 0


def wait_for_windows_to_close(hub):
    # Edge hands a new window to any window already open on this profile and exits, so its process
    # says nothing about the window. Every open page holds a socket to the Hub, and the Hub counts them.
    # Quiet polls are counted rather than timed: a computer waking from sleep jumps the clock past any deadline.
    quiet_s, limit_s = 0, OPEN_TIMEOUT_S
    while hub.poll() is None and quiet_s < limit_s:
        time.sleep(POLL_S)
        if windows_open():
            quiet_s, limit_s = 0, CLOSE_GRACE_S
        else:
            quiet_s += POLL_S


def main():
    hub = None if hub_is_up() else start_hub()
    open_window()
    if hub is not None:
        wait_for_windows_to_close(hub)
        hub.terminate()


if __name__ == "__main__":
    main()
