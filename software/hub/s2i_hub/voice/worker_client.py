"""The Hub's end of the voice worker (worker.py): starts it with the voice environment's Python, sends it the room's
sound, and hands back what it hears and the speech it makes. Standard library only."""
from multiprocessing.connection import Listener
import os
from pathlib import Path
import secrets
import subprocess
import threading
import time

WORKER = Path(__file__).with_name("worker.py")
RESTART_S = 5
ACCEPT_S = 120   # the worker connects before it loads its models; a worker that never does is ended
LOG = Path.home() / ".s2i" / "hub" / "voice-worker.log"


def end_tree(proc):
    """Ends the worker and what it started. On Windows a venv's python.exe is a launcher with the real interpreter as
    its child, and killing the launcher alone left the worker running, holding the GPU and the speaker (11/19)."""
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        proc.kill()


def last_line(path):
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return ""
    return lines[-1][:300] if lines else ""


def missing(python, models):
    """What is missing for the worker to start, or [] when nothing is."""
    gaps = []
    if not Path(python).exists():
        gaps.append(f"the voice environment ({python}); run install.ps1 -Voice")
    for need in ("sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20", "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"):
        if not (Path(models) / need).exists():
            gaps.append(f"the model {need} in {models}; run install.ps1 -Voice")
    return gaps


class WorkerClient:
    """on_message(message) is called from the reader thread for everything the worker says."""

    def __init__(self, python, models, mode, on_message, popen=subprocess.Popen, tts="0.6B", style="", speaker="serena"):
        self.python, self.models, self.mode = str(python), str(models), mode
        self.tts, self.style, self.speaker = tts, style, speaker
        self.on_message = on_message
        self.popen = popen
        self.conn = None
        self.proc = None
        self.lock = threading.Lock()
        self.running = False
        self.thread = None
        self.info = None          # what it said when it was ready
        self.error = None
        self.starts = 0

    @property
    def ready(self):
        return self.conn is not None and self.info is not None

    def start(self):
        self.running = True
        self.thread = threading.Thread(target=self._run, name="voice-worker", daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        self.send(("quit",))
        if self.proc:
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                end_tree(self.proc)
        with self.lock:
            if self.conn is not None:
                try:
                    self.conn.close()
                except OSError:
                    pass
        if self.thread:
            self.thread.join(3)

    def send(self, message):
        with self.lock:
            if self.conn is None:
                return False
            try:
                self.conn.send(message)
                return True
            except (OSError, EOFError, ValueError):
                return False

    def _run(self):
        while self.running:
            key = secrets.token_bytes(16)
            listener = Listener(("127.0.0.1", 0), authkey=key)
            env = {**os.environ, "S2I_VOICE_KEY": key.hex(), "PYTHONIOENCODING": "utf-8", "HF_HUB_DISABLE_TELEMETRY": "1"}
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                LOG.parent.mkdir(parents=True, exist_ok=True)
                # Its messages go to a file: a pipe nobody reads fills up and stops the worker
                with open(LOG, "ab") as log:
                    self.proc = self.popen([self.python, "-X", "utf8", str(WORKER), "--port", str(listener.address[1]),
                                            "--models", self.models, "--mode", self.mode, "--tts", self.tts,
                                            "--style", self.style, "--speaker", self.speaker], env=env, creationflags=flags,
                                           stdout=log, stderr=log)
                self.starts += 1
                listener._listener._socket.settimeout(ACCEPT_S)
                conn = listener.accept()
            except Exception as exc:
                self.error = f"The voice worker did not start: {last_line(LOG) or exc}"
                end_tree(self.proc)
                listener.close()
                time.sleep(RESTART_S)
                continue
            listener.close()
            with self.lock:
                self.conn = conn
            try:
                while True:
                    message = conn.recv()
                    if message[0] == "ready":
                        self.info, self.error = message[1], None
                    elif message[0] == "error":
                        self.error = str(message[1]).strip().splitlines()[-1][:300]
                    self.on_message(message)
            except (EOFError, OSError):
                pass
            with self.lock:
                self.conn = None
            self.info = None
            end_tree(self.proc)
            if self.running:
                self.error = self.error or f"The voice worker stopped: {last_line(LOG) or 'it stopped'}"
                time.sleep(RESTART_S)

    def snapshot(self):
        return {"ready": self.ready, "mode": self.mode, "info": self.info, "error": self.error, "starts": self.starts}
