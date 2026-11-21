"""One Hub to a data folder. Two shared the timeline, whose ids each counted on its own: the second Hub's writes failed,
its failed write left the database locked for the first, whose care alerts then failed to be written and sent, and
both pulled at the one gateway (fifth review, 11/21). The lock is the operating system's, so it goes with the process,
however that ends."""
import os
from pathlib import Path

LOCK_NAME = "hub.lock"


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
        raise AlreadyRunning(f"Another S²I Hub is already running with {folder}") from exc
    return stream
