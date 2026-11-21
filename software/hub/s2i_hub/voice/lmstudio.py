"""Keeping the local language model loaded in LM Studio while the assistant may need it, and out of the graphics card
when it may not (Save graphics memory, or understanding by rules only). Uses LM Studio's own lms tool."""
from pathlib import Path
import subprocess

import httpx

LMS = Path.home() / ".lmstudio" / "bin" / "lms.exe"
CONTEXT = 4096   # one sentence and the prompt fit in a fraction of this


def _lms(*args, timeout=120):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run([str(LMS), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=flags)


def loaded(url, model):
    """Whether the model is loaded and answering, by LM Studio's own list."""
    base = url.split("/v1")[0]
    try:
        reply = httpx.get(f"{base}/api/v0/models", timeout=2)
        return any(m.get("id") == model and m.get("state") == "loaded" for m in reply.json().get("data", []))
    except (httpx.HTTPError, ValueError):
        return False


def ensure(url, model):
    """Starts LM Studio's server and loads the model on the GPU if it is not loaded. Returns None, or what went wrong."""
    if loaded(url, model):
        return None
    if not LMS.exists():
        return "LM Studio is not installed"
    try:
        _lms("server", "start", timeout=60)
        if loaded(url, model):
            return None
        done = _lms("load", model, "--context-length", str(CONTEXT), "--gpu", "max", "--identifier", model, "-y")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"LM Studio did not answer: {exc}"
    return None if loaded(url, model) else (done.stderr or done.stdout or "the model did not load").strip()[-200:]


def release(url, model):
    """Unloads the model, giving its graphics memory back. Whether it was loaded and is not now: closing said "unloaded"
    when there was nothing to unload, or when the unload failed (backend review, 11/21)."""
    if LMS.exists() and loaded(url, model):
        try:
            _lms("unload", model, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return not loaded(url, model)
    return False
