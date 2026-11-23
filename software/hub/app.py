"""S²I Hub as a desktop application: start the backend if it is not running, and open its own window.

Closing the window leaves the Hub running and watching the room (the user, 11/21: the Hub had closed with its last
window, which nobody asked for). Its On switch stops and starts the radar, the light strip and the voice assistant;
Close S²I Hub, in Settings or on the desktop (stop.ps1), closes the Hub itself."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import webbrowser

HERE = Path(__file__).resolve().parent
PORT = 8785
URL = f"http://127.0.0.1:{PORT}/"
START_TIMEOUT_S = 20
NO_WINDOW = 0x08000000
OWN_GROUP = 0x00000200   # CREATE_NEW_PROCESS_GROUP: the Hub outlives this launcher. Not DETACHED_PROCESS: with no
                         # console of its own, every console program the Hub starts (the voice worker, nrfutil) would open a window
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
    """The Hub runs under s2i_hub.supervise, which starts it again if it ends without being closed (review of 11/23,
    B-010); the Hub's own output goes to hub.log, and supervise.log has only what stopped supervise itself starting."""
    python = Path(sys.executable)
    console = python.with_name("python.exe")  # pythonw has no stdout for the Hub's first line
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.with_name("supervise.log").open("ab") as log:  # there is no console, so this is the only trace of a failure
        hub = subprocess.Popen([console if console.exists() else python, "-X", "utf8", "-m", "s2i_hub.supervise", *(sys.argv[1:] or DEFAULT_ARGS)],
                               cwd=HERE, creationflags=NO_WINDOW | OWN_GROUP, stdin=subprocess.DEVNULL, stdout=log,
                               stderr=subprocess.STDOUT, close_fds=True)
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


def main():
    if not hub_is_up():
        start_hub()
    open_window()


if __name__ == "__main__":
    main()
