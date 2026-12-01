"""One Hub to a data folder. Two shared the timeline, whose ids each counted on its own: the second Hub's writes failed,
its failed write left the database locked for the first, whose care alerts then failed to be written and sent, and
both pulled at the one gateway (fifth review, 11/21). The lock is the operating system's, so it goes with the process,
however that ends."""
import os
from pathlib import Path

LOCK_NAME = "hub.lock"
# One live Hub to a computer: one that may connect to a real gateway, and through it the speaker, whatever its data
# folder and port. Two with other folders and ports both took the one gateway's receiver (review P2T, B-045).
# A Windows mutex in the global namespace, so every session sees it; it goes with the process. S2I_LIVE_LOCK names
# another, for tests beside a Hub that is running.
LIVE_MUTEX = "Global\\S2I-Hub-live"
ERROR_ALREADY_EXISTS = 183


class AlreadyRunning(Exception):
    pass


def hold(folder: Path):
    """Takes the folder for this process, or raises AlreadyRunning. Keep what it returns for as long as the Hub runs."""
    folder.mkdir(parents=True, exist_ok=True)
    stream = (folder / LOCK_NAME).open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        stream.close()
        raise AlreadyRunning(f"Another FallSentry Hub is already running with {folder}") from exc
    return stream


def hold_live(name=None):
    """Takes this computer's one live Hub for this process, or raises AlreadyRunning. Keep what it returns for as long
    as the Hub runs. Simulation and replays alone take nothing, so they can run beside it."""
    name = name or os.environ.get("S2I_LIVE_LOCK") or LIVE_MUTEX
    if os.name != "nt":
        return hold(Path.home() / ".s2i" / name.replace("\\", "-").replace("/", "-"))
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    handle = kernel32.CreateMutexW(None, False, name)
    error = ctypes.get_last_error()
    if handle and error != ERROR_ALREADY_EXISTS:
        return handle
    if handle:
        kernel32.CloseHandle(wintypes.HANDLE(handle))
    # there already, or another user's that this one may not open: either way another Hub has the hardware
    raise AlreadyRunning("Another FallSentry Hub on this computer is connected to the room's gateway; close it first")
