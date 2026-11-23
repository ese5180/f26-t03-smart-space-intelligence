"""The Hub's end of the voice worker (worker.py): starts it with the voice environment's Python, sends it the room's
sound, and hands back what it hears and the speech it makes. Standard library only."""
import collections
from multiprocessing.connection import Listener
import os
import re
from pathlib import Path
import secrets
import shutil
import subprocess
import threading
import time

WORKER = Path(__file__).with_name("worker.py")
RESTART_S = 5
ACCEPT_S = 120   # the worker connects before it loads its models; a worker that never does is ended
SOUND_KEPT_S = 2.0   # sound waiting for the worker, by its length: older goes first when it is not reading
BYTES_S = 2 * 16000  # 16-bit mono at 16 kHz
SOUND = ("audio", "far", "echo")
READY_S = 600        # from connecting to ready: models load on a cold start; one that never says ready is ended (B-067)
PING_S = 10       # once ready, the worker is asked this often whether its loop still runs
STUCK_S = 90      # and is ended, and started again, when it has not answered for this long (B-067)
QUIT_S = 5        # for the worker to end by itself before it is ended
END_TRIES = 3     # times ending it is tried, RESTART_S apart; then every HELD_RETRY_S, and none starts meanwhile
HELD_RETRY_S = 30
LOG = Path.home() / ".s2i" / "hub" / "voice-worker.log"
LOG_MAX_BYTES = 5_000_000   # past this, the log is kept as .log.1 and a new one begun (B-048)


def worker_processes(port):
    """On Windows, the processes of the worker started for this port, the launcher and its child (the real
    interpreter) both, by their command line: each start has a port of its own. None when they could not be looked for."""
    if port is None:
        return None
    query = f"Get-CimInstance Win32_Process -Filter \"Name like 'python%' and CommandLine like '%worker.py%--port {int(port)} %'\" | ForEach-Object {{ $_.ProcessId }}"
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", query], capture_output=True,
                              text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (subprocess.TimeoutExpired, OSError):
        return None
    if done.returncode != 0:
        return None
    return [int(line) for line in done.stdout.split() if line.strip().isdigit()]


def end_tree(proc, port=None, seen=None):
    """Ends the worker and what it started, and says whether all of it has ended: on Windows a venv's python.exe is a
    launcher with the real interpreter as its child, and killing the launcher alone left the worker running, holding the
    GPU and the speaker (11/19). A taskkill that fails or hangs is no end (Codex's review 14), and with the launcher gone
    its child is still looked for, by the port on its command line: "ended" was said of a launcher that had gone with
    its child still there (Codex's review 15, B-067). Where they cannot be looked for, the launcher's end is taken,
    unless they were seen before (seen, kept across tries): once seen, only a look that finds none is their end
    (Codex's review 17)."""
    if os.name != "nt":
        if proc is None or proc.poll() is not None:
            return True
        proc.kill()
        try:
            proc.wait(QUIT_S)
        except subprocess.TimeoutExpired:
            return False
        return True
    left = worker_processes(port)
    if seen is not None and left:
        seen.update(left)
    pids = set(left or ())
    if proc is not None and proc.poll() is None:
        pids.add(proc.pid)
    if pids:
        try:
            subprocess.run(["taskkill", "/T", "/F", *[part for pid in sorted(pids) for part in ("/PID", str(pid))]],
                           capture_output=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (subprocess.TimeoutExpired, OSError):
            pass
    if proc is not None and proc.poll() is None:
        try:
            proc.wait(QUIT_S)
        except subprocess.TimeoutExpired:
            return False
    if left is None and not seen:
        return True   # nothing more can be known than the launcher's end, and nothing of it was ever seen
    # gone only when looked for and not found: a second look that failed is no end, with them seen a moment ago
    # (Codex's review 16)
    gone = worker_processes(port) == []
    if gone and seen is not None:
        seen.clear()
    return gone


def cut(conn):
    """Ends a connection from another thread, so the reader blocked in recv() is let go, as if the worker had gone.
    Closed: on Windows a shutdown of the socket left recv() waiting until the worker closed its end, which a stuck worker
    never does (Codex's review 14, B-067; tried 11/23)."""
    try:
        conn.close()
    except OSError:
        pass


def last_line(path):
    """The log's last line, without its time: read from its end only, the whole of it was read each time."""
    try:
        with open(path, "rb") as log:
            log.seek(max(0, log.seek(0, os.SEEK_END) - 65_536))
            lines = log.read().decode("utf-8", errors="replace").strip().splitlines()
    except OSError:
        return ""
    return re.sub(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ", "", lines[-1])[:300] if lines else ""


def start_log(path):
    """The log for a new worker: the last one kept as .log.1 once it is past LOG_MAX_BYTES, and a line saying when this
    one began. It grew for ever, with no time on anything in it (review of 11/23, B-048)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.stat().st_size > LOG_MAX_BYTES:
            os.replace(path, path.with_name(path.name + ".1"))
    except OSError:
        pass   # none yet, or held: written on
    log = open(path, "ab")
    log.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} voice worker starting\n".encode())
    log.flush()
    return log


def has_cuda():
    """Whether this computer has an NVIDIA driver to run CUDA, without importing torch here (seconds): its library on
    Windows, nvidia-smi elsewhere."""
    if os.name == "nt":
        return (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvcuda.dll").is_file()
    return shutil.which("nvidia-smi") is not None


def missing(python, models, mode="full", tts="0.6B"):
    """What is missing for the worker to start and do its work, or [] when nothing is, by the files the worker loads,
    in the order it chooses: the wake word's model, one to write down what is said (the CPU one if its folder is there,
    the GPU one in full with CUDA, else SenseVoice), and in full the voice it speaks with, already here (with no
    internet it waited on Hugging Face and failed). Only two were looked for, and a worker without its speech model
    started, and stopped (review of 11/23, B-073); then folders only, and empty ones passed (Codex's review 19B).
    Telling voices apart is a model it can do without."""
    from . import worker as W   # its names only: it imports nothing heavy until it runs
    models = Path(models)
    gaps = []

    def lacking(folder, files):
        return [name for name in files.values() if not (models / folder / name).exists()]
    if not Path(python).exists():
        gaps.append(f"the voice environment ({python}); run install.ps1 -Voice")
    if lacking(W.KWS_DIR, W.KWS_FILES):
        gaps.append(f"the model {W.KWS_DIR} in {models} ({', '.join(lacking(W.KWS_DIR, W.KWS_FILES))}); run install.ps1 -Voice")
    chosen = W.recogniser(models, mode, has_cuda())   # as the worker chooses it
    if chosen == "cpu":
        # the worker takes this one whenever its folder is there, whole or not
        if lacking(W.ASR_CPU_DIR, W.ASR_CPU_FILES):
            gaps.append(f"the model {W.ASR_CPU_DIR} in {models} is not whole "
                        f"({', '.join(lacking(W.ASR_CPU_DIR, W.ASR_CPU_FILES))}); run install.ps1 -Voice")
    elif lacking(W.SENSEVOICE_DIR, W.SENSEVOICE_FILES):
        # SenseVoice, or the GPU one by the driver here: the worker asks its own torch, and with no CUDA there it
        # takes SenseVoice, which must then be here too (Codex's review 23C)
        gaps.append(f"a model to write down speech on this computer ({W.ASR_CPU_DIR} or {W.SENSEVOICE_DIR}) in "
                    f"{models}; run install.ps1 -Voice")
    voice = W.TTS_MODELS.get(tts, W.TTS_MODELS["0.6B"])
    if mode == "full" and W.local_model(models, voice) == voice:
        gaps.append(f"the speech model {voice} in {models / 'hf'}; run install.ps1 -Voice")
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
        # What goes to the worker, in the order it was sent, written by a thread of its own: written on the Hub's loop,
        # a worker busy loading its models stopped reading, the pipe filled, and the whole Hub (radar, care timers)
        # waited on it (review of 11/23, B-031). Sound waiting is kept to SOUND_KEPT_S, oldest let go first; a reset
        # lets go of the sound before it, which the worker would only throw away (Codex's review 13). Nothing else is.
        self.queue = collections.deque()
        self.sound_bytes = 0
        self.waiting = threading.Condition()
        self.dropped = 0
        self.port = None    # the port the last worker was started for, on its command line (B-067)
        self.held = False   # an earlier worker would not end: none is started until it has
        self.connected_at = None  # when the worker connected (time.monotonic)
        self.pinged = self.ponged = 0
        self.ponged_at = None     # when the worker last answered a ping (time.monotonic)

    @property
    def ready(self):
        return self.conn is not None and self.info is not None

    def start(self):
        self.running = True
        self.thread = threading.Thread(target=self._run, name="voice-worker", daemon=True)
        self.thread.start()

    def stop(self):
        """Asks the worker to quit and ends it if it has not in QUIT_S. Never waits on the pipe: asked to quit while
        holding the lock, a worker that read nothing kept the Hub waiting, and the old worker on the graphics card
        (review of 11/23, B-067)."""
        self.running = False
        self.send(("quit",))
        if self.proc:
            try:
                self.proc.wait(QUIT_S)
            except subprocess.TimeoutExpired:
                end_tree(self.proc, self.port)
        with self.waiting:
            self.waiting.notify_all()
        with self.lock:
            if self.conn is not None:
                try:
                    self.conn.close()
                except OSError:
                    pass
        if self.thread:
            self.thread.join(3)

    def send(self, message):
        """Queues it for the worker and returns at once: False when there is no worker to send it to."""
        if self.conn is None:
            return False
        with self.waiting:
            if message[0] == "reset":
                self._let_sound_go(keep=0)
            self.queue.append(message)
            if message[0] in SOUND:
                self.sound_bytes += len(message[1])
                self._let_sound_go(keep=SOUND_KEPT_S * BYTES_S)
            self.waiting.notify()
        return True

    def _let_sound_go(self, keep):
        """Oldest first, sound only, until no more than `keep` bytes of it wait; called holding the condition."""
        if self.sound_bytes <= keep:
            return
        kept = collections.deque()
        for message in self.queue:
            if message[0] in SOUND and self.sound_bytes > keep:
                self.sound_bytes -= len(message[1])
                self.dropped += 1
            else:
                kept.append(message)
        self.queue = kept

    def _write(self, conn):
        """Writes what is queued to this connection, the rest before sound, until it closes; once the worker is ready,
        a ping every PING_S, answered from the worker's own loop."""
        next_ping = time.monotonic() + PING_S
        while self.conn is conn:
            now = time.monotonic()
            if self.info is not None and now >= next_ping:
                next_ping = now + PING_S
                if self.pinged == self.ponged:
                    self.pinged += 1
                    with self.waiting:
                        self.queue.append(("ping", self.pinged))
            with self.waiting:
                if not self.queue:
                    self.waiting.wait(min(1, PING_S))
                message = self.queue.popleft() if self.queue else None
                if message is not None and message[0] in SOUND:
                    self.sound_bytes -= len(message[1])
            if message is None:
                continue
            try:
                conn.send(message)
            except (OSError, EOFError, ValueError):
                return

    def _watch(self, conn):
        """A worker that has stopped answering is ended, so its reader starts another: stuck, it held the graphics card
        and the Hub went on thinking it was there (review of 11/23, B-067). From the time it was ready: loading takes
        what it takes."""
        while self.conn is conn:
            time.sleep(1)
            if self.info is None:
                # connected and loading: allowed READY_S, then ended too, or a load that hung held it for good
                # (Codex's review 13)
                if self.connected_at is not None and time.monotonic() - self.connected_at > READY_S:
                    self.error = f"The voice worker did not finish loading in {READY_S} s, so it was started again"
                    cut(conn)   # the reader then ends it, and makes sure of it before starting another
                    return
                continue
            if self.ponged_at is None:
                continue
            if time.monotonic() - self.ponged_at > STUCK_S:
                self.error = f"The voice worker stopped answering for {STUCK_S} s, so it was started again"
                cut(conn)
                return

    def _end(self, proc):
        """Ends the last worker before another is started, trying again while it will not end: one left running held
        the graphics card beside the next (Codex's review 14, B-067). None starts until it has ended: after END_TRIES
        it is tried every HELD_RETRY_S, and the page says so all that time; started anyway, the next one's ready took
        the warning off (Codex's review 15). Returns whether it ended (False only once the Hub is stopping)."""
        port, seen = self.port, set()   # what was seen of it, carried from one try to the next
        for attempt in range(END_TRIES):
            if end_tree(proc, port, seen):
                return True
            self.error = f"The voice worker could not be ended (try {attempt + 1} of {END_TRIES})"
            if not self.running:
                return False
            time.sleep(RESTART_S)
        while self.running:
            self.held = True
            self.error = ("An earlier voice worker could not be ended and is still running (Task Manager: python). "
                          f"No other is started until it has; tried again every {HELD_RETRY_S} s")
            time.sleep(HELD_RETRY_S)
            if end_tree(proc, port, seen):
                self.held = False
                self.error = "An earlier voice worker could not be ended for a while; it has now, and another is started"
                return True
        return False

    def _run(self):
        while self.running:
            key = secrets.token_bytes(16)
            listener = Listener(("127.0.0.1", 0), authkey=key)
            # unbuffered: what it says, and the error it stopped on, reach the file at once, not a block at a time
            env = {**os.environ, "S2I_VOICE_KEY": key.hex(), "PYTHONIOENCODING": "utf-8", "HF_HUB_DISABLE_TELEMETRY": "1",
                   "PYTHONUNBUFFERED": "1"}
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                # Its messages go to a file: a pipe nobody reads fills up and stops the worker
                self.port = listener.address[1]
                with start_log(LOG) as log:
                    self.proc = self.popen([self.python, "-X", "utf8", str(WORKER), "--port", str(listener.address[1]),
                                            "--models", self.models, "--mode", self.mode, "--tts", self.tts,
                                            "--style", self.style, "--speaker", self.speaker], env=env, creationflags=flags,
                                           stdout=log, stderr=log)
                self.starts += 1
                listener._listener._socket.settimeout(ACCEPT_S)
                conn = listener.accept()
            except Exception as exc:
                self.error = f"The voice worker did not start: {last_line(LOG) or exc}"
                self._end(self.proc)
                listener.close()
                time.sleep(RESTART_S)
                continue
            listener.close()
            with self.waiting:
                self.queue.clear()   # what was meant for an earlier worker
                self.sound_bytes = 0
            self.pinged = self.ponged = 0
            self.ponged_at = None
            self.connected_at = time.monotonic()
            with self.lock:
                self.conn = conn
            writer = threading.Thread(target=self._write, args=(conn,), name="voice-worker-send", daemon=True)
            writer.start()
            threading.Thread(target=self._watch, args=(conn,), name="voice-worker-watch", daemon=True).start()
            try:
                while True:
                    message = conn.recv()
                    if message[0] == "ready":
                        self.info, self.error = message[1], None
                        self.ponged_at = time.monotonic()
                    elif message[0] == "pong":
                        self.ponged, self.ponged_at = message[1], time.monotonic()
                        continue
                    elif message[0] == "error":
                        self.error = str(message[1]).strip().splitlines()[-1][:300]
                    self.on_message(message)
            except (EOFError, OSError):
                pass
            with self.lock:
                self.conn = None
            with self.waiting:
                self.waiting.notify_all()
            writer.join(2)
            self.info = None
            self._end(self.proc)
            if self.running:
                self.error = self.error or f"The voice worker stopped: {last_line(LOG) or 'it stopped'}"
                time.sleep(RESTART_S)

    def snapshot(self):
        return {"ready": self.ready, "mode": self.mode, "info": self.info, "error": self.error, "starts": self.starts,
                "dropped": self.dropped, "held": self.held}
