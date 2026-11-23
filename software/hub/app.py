"""S²I Hub as a desktop application: start the backend if it is not running, and open its own window.

Closing the window leaves the Hub running and watching the room (the user, 11/21: the Hub had closed with its last
window, which nobody asked for). Its On switch stops and starts the radar, the light strip and the voice assistant;
Close S²I Hub, in Settings or on the desktop (stop.ps1), closes the Hub itself."""
import http.client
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
NO_WINDOW = 0x08000000
OWN_GROUP = 0x00000200   # CREATE_NEW_PROCESS_GROUP: the Hub outlives this launcher. Not DETACHED_PROCESS: with no
                         # console of its own, every console program the Hub starts (the voice worker, nrfutil) would open a window
PROFILE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "S2I Hub" / "window"
LOG = Path.home() / ".s2i" / "hub" / "hub.log"
DEFAULT_ARGS = ("--gateway", "auto", "--simulate")   # the real room, with practice one click away
BROWSERS = (Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"))


def port_holder():
    """Who holds the port: "hub" (it said so), "other" (another program: it answered, and not as the Hub does),
    "busy" (something holds it and has not said what it is), or None. Another program on it was taken for the Hub, and
    the window opened on it (review of 11/23, B-105); one that dropped the connection was taken for the Hub too, and an
    answer that was not HTTP stopped the launcher (Codex's review 19B). The Hub takes the port only once it has
    started, so "hub" also says it is ready."""
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=1):
            pass
    except OSError:
        return None
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/windows", timeout=3) as answer:
            said = json.loads(answer.read().decode("utf-8"))
        return "hub" if isinstance(said, dict) and "open" in said else "other"
    except urllib.error.HTTPError:
        return "other"   # it answered, and not as the Hub does
    except (ConnectionError, http.client.RemoteDisconnected):
        return "busy"    # took the connection and let it go unanswered: a Hub starting or stopping, or not one
    except (http.client.HTTPException, ValueError, UnicodeDecodeError):
        return "other"   # an answer, but not HTTP, or not the Hub's
    except urllib.error.URLError as error:
        return None if isinstance(error.reason, ConnectionRefusedError) else "busy"
    except OSError:
        return "busy"    # took the connection and has not answered yet: a Hub too busy, or not one


def held_until_known(seconds=START_TIMEOUT_S, waiting=("busy",)):
    """Waits for whatever holds the port to say what it is, for up to seconds: "hub", "other", None, or still "busy".
    waiting: the answers that are not yet an answer."""
    deadline = time.monotonic() + seconds
    holder = port_holder()
    while holder in waiting and time.monotonic() < deadline:
        time.sleep(.5)
        holder = port_holder()
    return holder


def hub_is_up():
    return port_holder() == "hub"


def say(message):
    """A message box: the launcher has no console, and its failures were silent."""
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "S²I Hub", 0x30)
    except Exception:   # noqa: BLE001 - not on Windows: the log has it
        print(message, file=sys.stderr)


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
    # waited for by main, within the one START_TIMEOUT_S: waited for here as well, it was 40 s before "within 20 s"
    # (Codex's review 24C)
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
    holder = port_holder()
    if holder == "busy":
        # held, and not yet known: no second Hub beside it, and no window on what may not be one
        holder = held_until_known()
    elif holder is None:
        start_hub()
        # until it says what it is, within the time: one look, between two of the Hub's own, found the port free for a
        # moment and said it had not started (Codex's review 23C); looked at twice, "hub" then "busy" warned (22C)
        holder = held_until_known(waiting=("busy", None))
        if holder is None:
            say(f"S²I Hub did not start within {START_TIMEOUT_S} s. Its log is {LOG}.")
            return
    if holder == "hub":
        open_window()
    elif holder == "other":
        say(f"Another program is using port {PORT}, so S²I Hub cannot start. Close that program, then open S²I Hub again.")
    elif holder == "busy":
        say(f"Something holds port {PORT} and has not said it is S²I Hub. If S²I Hub is busy, open it again in a "
            f"moment; if not, close the program using the port. Its log is {LOG}.")
    else:
        say(f"S²I Hub did not start within {START_TIMEOUT_S} s. Its log is {LOG}.")


if __name__ == "__main__":
    main()
