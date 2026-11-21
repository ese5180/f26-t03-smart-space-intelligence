"""Close S²I from inside the Hub: the same as the desktop's Close S2I Hub, this window included (11/21, "关闭系统放到hub里").

On Windows the Hub hands the job to stop.ps1, the script behind the desktop shortcut: it asks the Hub to close down
(POST /api/quit: the speaker quiet, the light strips dark, the language model unloaded), waits for it to stop, closes the
Hub's own windows and says in a small box what it closed. Without it (another system, or the script missing) the Hub
closes down by itself and the page says so; its window then stays open for whoever closes it."""
import os
from pathlib import Path
import subprocess

STOP_SCRIPT = Path(__file__).resolve().parents[1] / "stop.ps1"
STOP_SCRIPT_PORT = 8785   # stop.ps1 closes the Hub on this port, and every Hub process it finds
NO_WINDOW = 0x08000000


def stop_command(script=STOP_SCRIPT):
    """Started through cmd's start, so that stop.ps1 is not a child of the Hub: when it ends a Hub that would not close,
    it ends that Hub's process tree, and would end itself with it."""
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return ["cmd.exe", "/d", "/c", "start", "", "/b", str(powershell), "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-WindowStyle", "Hidden", "-File", str(script)]


def run_stop_script(script=STOP_SCRIPT, popen=subprocess.Popen, windows=os.name == "nt"):
    """Whether stop.ps1 is now closing the Hub. False where it cannot: the Hub then closes down by itself."""
    if not windows or not script.exists():
        return False
    try:
        popen(stop_command(script), creationflags=NO_WINDOW, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
              stderr=subprocess.DEVNULL, close_fds=True)
    except OSError:
        return False
    return True
