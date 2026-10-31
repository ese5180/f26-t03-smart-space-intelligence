"""S²I Hub as a desktop application: start the backend, open its own window, stop together.

If a Hub is already running this only opens a window onto it, and leaves that Hub running."""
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
NO_WINDOW = 0x08000000
PROFILE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "S2I Hub" / "window"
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
    hub = subprocess.Popen([console if console.exists() else python, "-X", "utf8", HERE / "run.py", *sys.argv[1:]],
                           creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + START_TIMEOUT_S
    while time.monotonic() < deadline and not hub_is_up():
        time.sleep(.2)
    return hub


def open_window():
    browser = next((path for path in BROWSERS if path.exists()), None) or shutil.which("msedge")
    if browser is None:
        webbrowser.open(URL)
        return None
    # A profile of its own keeps this process alive for exactly as long as the window is open.
    return subprocess.Popen([browser, f"--app={URL}", f"--user-data-dir={PROFILE}", "--window-size=1440,900",
                             "--no-first-run", "--no-default-browser-check", "--disable-extensions"])


def main():
    hub = None if hub_is_up() else start_hub()
    window = open_window()
    if window is None or hub is None:
        return
    window.wait()
    hub.terminate()


if __name__ == "__main__":
    main()
