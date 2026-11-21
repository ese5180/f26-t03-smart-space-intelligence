"""S²I Hub as a desktop application: start the backend, open its own window, stop together.

If a Hub is already running this only opens a window onto it, and leaves that Hub running."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

HERE = Path(__file__).resolve().parent
PORT = 8785
URL = f"http://127.0.0.1:{PORT}/"
START_TIMEOUT_S = 20
OPEN_TIMEOUT_S = 30   # a window that never connects does not keep the Hub running
CLOSE_GRACE_S = 30    # a reloading page reconnects within this long, and someone reopening the window finds the Hub here
QUIT_TIMEOUT_S = 30   # for the Hub to close down (strip dark, model unloaded) before it is stopped outright
WRITING_WAIT_S = 20 * 60   # for software being written to a gateway to finish before closing anyway
WRITING_POLL_S = 10
POLL_S = 1
NO_WINDOW = 0x08000000
PROFILE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "S2I Hub" / "window"
LOG = Path.home() / ".s2i" / "hub" / "hub.log"
DEFAULT_ARGS = ("--gateway", "auto", "--simulate")   # the real room, with practice one click away
BROWSERS = (Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"))


def hub_is_up():
    """Whether a Hub holds the port. One too busy to answer within a second is still there (the replays of 11/19), and
    a second Hub started beside it ran its gateways and the assistant before failing to take the port (backend review,
    11/21). The Hub takes the port only once it has started, so this also says it is ready."""
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=1):
            return True
    except OSError:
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
    # A fall alert chimes in a window nobody has clicked in yet (UI review, 11/21)
    subprocess.Popen([browser, f"--app={URL}", f"--user-data-dir={PROFILE}", "--window-size=1440,900",
                      "--no-first-run", "--no-default-browser-check", "--disable-extensions",
                      "--autoplay-policy=no-user-gesture-required"])


def windows_open():
    """How many pages are open on the Hub, or None when it does not answer: a Hub too busy to answer is not one with no
    window. Counted as none, a computer kept busy by replays on 11/19 had this stop the Hub after 30 slow answers."""
    try:
        with urllib.request.urlopen(URL + "api/windows", timeout=1) as response:
            return json.load(response)["open"]
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        return None


def wait_for_windows_to_close(hub):
    # Edge hands a new window to any window already open on this profile and exits, so its process
    # says nothing about the window. Every open page holds a socket to the Hub, and the Hub counts them.
    # Quiet polls are counted rather than timed: a computer waking from sleep jumps the clock past any deadline.
    quiet_s, limit_s = 0, OPEN_TIMEOUT_S
    while hub.poll() is None and quiet_s < limit_s:
        time.sleep(POLL_S)
        pages = windows_open()
        if pages is None:
            continue   # no answer says nothing about the windows
        if pages:
            quiet_s, limit_s = 0, CLOSE_GRACE_S
        else:
            quiet_s += POLL_S


def close_hub(hub):
    """The Hub closes the way the desktop's Close S2I Hub closes it, the speaker quiet, the light strip dark and the
    language model unloaded, and is stopped outright only if it does not. Stopped outright, it left the strip as it was
    and the model in the graphics card."""
    if hub.poll() is not None:
        return
    # Software being written to a gateway is waited for (409): cut off, the gateway could be left unable to start
    deadline = time.monotonic() + WRITING_WAIT_S
    while True:
        try:
            with urllib.request.urlopen(urllib.request.Request(URL + "api/quit", method="POST"), timeout=QUIT_TIMEOUT_S):
                pass
        except urllib.error.HTTPError as error:
            if error.code == 409 and time.monotonic() < deadline and hub.poll() is None:
                time.sleep(WRITING_POLL_S)
                continue
        except (urllib.error.URLError, OSError):
            pass
        break
    try:
        hub.wait(QUIT_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        hub.terminate()


def main():
    hub = None if hub_is_up() else start_hub()
    open_window()
    if hub is not None:
        wait_for_windows_to_close(hub)
        close_hub(hub)


if __name__ == "__main__":
    main()
