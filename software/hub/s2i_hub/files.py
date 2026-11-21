"""Files written whole or not at all: a power cut, or the Hub stopped, in the middle of a write left a file cut short,
which read as nothing (a day's totals, which layout is in use, the update results) and was then written over with
nothing (fifth review, 11/21)."""
import os
from pathlib import Path


def write_whole(path: Path, content):
    """content is str (UTF-8) or bytes."""
    path = Path(path)
    temp = path.with_name(path.name + ".tmp")
    data = content.encode("utf-8") if isinstance(content, str) else content
    with temp.open("wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)
