"""Keeping the local language model loaded in LM Studio while the assistant may need it, and out of the graphics card
when it may not (Save graphics memory, or understanding by rules only). Uses LM Studio's own lms tool."""
from pathlib import Path
import re
import subprocess

import httpx

LMS = Path.home() / ".lmstudio" / "bin" / "lms.exe"
CONTEXT = 4096   # one sentence and the prompt fit in a fraction of this


def _lms(*args, timeout=120):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run([str(LMS), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=flags)


# The Windows errors that, from Popen, are taken to mean no process was made: the file or its folder not found, no
# access, not a program Windows can run, run as administrator needed, blocked by policy. A guard on how CPython makes
# a process on Windows now, not a mark of where the error came from: Popen also raises after a process is made
# (closing the parent's pipe and thread handles: the handle is invalid, and the like), and any other error leaves what
# became of the load not known (reviews of P3BB, P3BC).
NOT_STARTED = {2, 3, 5, 193, 216, 740, 1260}


def _start_lms(*args):
    """An lms process started, not waited for: an error here may be Windows making no process at all, told apart from
    one met while waiting for it (review of P3BB: subprocess.run raised both alike)."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen([str(LMS), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", creationflags=flags)


def base_of(url):
    return url.split("/v1")[0].rstrip("/")


def this_computers(url):
    """Whether the address is this computer's own LM Studio, the one its lms tool loads into and unloads from: lms has
    no way to be told another address (review of P3AX: the Hub looked at one address and unloaded at another)."""
    return re.fullmatch(r"https?://(127\.0\.0\.1|localhost):1234", base_of(url)) is not None


def loaded(url, model):
    """Whether the model is loaded, by LM Studio's own list: True or False only with a list read; None when none could
    be (no answer, not JSON, no list in it). An unread list was taken for "not loaded", and an unload unconfirmed for
    done (review of P3AX)."""
    try:
        reply = httpx.get(f"{base_of(url)}/api/v0/models", timeout=2)
        if not reply.is_success:
            return None   # an error page with a list in it says nothing of the models (review of P3AY)
        listed = reply.json().get("data")
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    if not isinstance(listed, list):
        return None
    states = [m.get("state") for m in listed if isinstance(m, dict) and m.get("id") == model]
    if "loaded" in states:
        return True
    if any(state != "not-loaded" for state in states):
        return None   # listed with no state it can be told by: not known (review of P3AY)
    return False


def _stop_waiting(process):
    """An lms process not waited out: told to stop, and read for at most 5 s more. Whatever goes wrong here is let be:
    what became of the load stays not known, and an error here ended the voice's model task (review of P3BC)."""
    try:
        process.kill()
    except OSError:
        pass
    try:
        process.communicate(timeout=5)
    except Exception:   # noqa: BLE001 - its time out, its pipes closed, or the wait failed again
        pass


def ensure(url, model, identifier=None, before_load=None, not_started=None, finished=None):
    """Starts LM Studio's server and loads the model on the GPU, under identifier (the model's own name if none), if it
    is not loaded under it. Returns None, or what went wrong. Only at this computer's own LM Studio: a model already
    loaded at another address is used as it is. before_load is called just before lms load is run, and only then;
    not_started after it when Windows made no lms load process at all (review of P3BA); finished once lms load has
    ended and been waited out, and only then is what LM Studio's list says the end of it (review of P3BC)."""
    name = identifier or model
    if loaded(url, name) is True:
        return None
    if not this_computers(url):
        return (f"{model} is not loaded in LM Studio at {base_of(url)}, and the Hub loads models only into this "
                f"computer's own LM Studio (127.0.0.1:1234): load it there yourself, or use that address")
    if not LMS.exists():
        return "LM Studio is not installed"
    try:
        _lms("server", "start", timeout=60)
        if loaded(url, name) is True:
            return None
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"LM Studio did not answer: {exc}"
    if before_load is not None:
        before_load()
    try:
        process = _start_lms("load", model, "--context-length", str(CONTEXT), "--gpu", "max", "--identifier", name, "-y")
    except OSError as exc:
        if getattr(exc, "winerror", None) in NOT_STARTED and not_started is not None:
            not_started()   # CreateProcess made no lms load process: nothing of it can be loaded
        return f"lms load could not be run: {exc}"
    # made: from here on, whatever goes wrong, what became of the load is not known, and it stays on the account
    try:
        out, err = process.communicate(timeout=120)
    except subprocess.TimeoutExpired as exc:
        _stop_waiting(process)
        return f"LM Studio did not answer: {exc}"
    except OSError as exc:
        _stop_waiting(process)
        return f"lms load was started, and waiting for it failed: {exc}"
    if finished is not None:
        finished()
    return None if loaded(url, name) is True else (err or out or "the model did not load").strip()[-200:]


def release(url, model):
    """Unloads the model, giving its graphics memory back. True: it was loaded and is not now. False: it was not loaded,
    nothing to do. None: it was loaded and is not known to be let go (the unload failed, timed out, or left it loaded,
    or there is no lms tool to unload it with). Closing said "unloaded" when there was nothing to unload, or when the
    unload failed (backend review, 11/21); and a failed unload read as nothing to do (review of P3AW)."""
    state = loaded(url, model)
    if state is False:
        return False
    if state is None or not this_computers(url) or not LMS.exists():
        # not read, or not where lms unloads: not unloaded here, and not known to be let go (review of P3AX)
        return None
    try:
        _lms("unload", model, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return True if loaded(url, model) is False else None
