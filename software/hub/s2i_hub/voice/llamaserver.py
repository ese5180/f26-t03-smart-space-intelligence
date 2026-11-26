"""The language model an installed Hub brings with it: llama.cpp's llama-server, which the Hub runs itself on a port of
its own, so that understanding needs no LM Studio (packaging plan, section 5). The same calls as lmstudio.py: ensure,
release, and the address to ask.

The server runs on one graphics card, the discrete one where there is one: left to choose, it split the model between
this computer's integrated Intel GPU and its NVIDIA card. With no card it can use, it runs on the processor. It is held
in a Windows job that closes with the Hub, so a Hub that ends however it ends takes the server and its graphics memory
with it."""
import os
from pathlib import Path
import re
import socket
import subprocess
import threading
import time

import httpx

PORT = 8786
CONTEXT = 4096     # one sentence and the prompt fit in a fraction of this, as with LM Studio
START_S = 90       # loading 2.7 GB from a slow disk
PORT_TRIES = 3     # a free port another program took first is given up for another this many times
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DEVICE = re.compile(r"^\s*(?P<id>\w+?\d+): (?P<name>.+?) \((?P<total>\d+) MiB, (?P<free>\d+) MiB free\)", re.M)
DISCRETE = ("NVIDIA", "GeForce", "Radeon", "AMD")


def choose_device(listing):
    """The device to run on from llama-server --list-devices: a discrete card first (NVIDIA, then AMD), else the one
    with the most memory, else None for the processor."""
    devices = [m.groupdict() for m in DEVICE.finditer(listing)]
    if not devices:
        return None
    for maker in DISCRETE:
        found = [d for d in devices if maker.lower() in d["name"].lower()]
        if found:
            return max(found, key=lambda d: int(d["total"]))["id"]
    return max(devices, key=lambda d: int(d["total"]))["id"]


class _Job:
    """A Windows job that ends its processes when the Hub's handle to it closes: when the Hub ends."""

    def __init__(self):
        self.handle = None
        if os.name != "nt":
            return
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        handle = kernel32.CreateJobObjectW(None, None)
        if not handle:
            return

        class Limits(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

        class Counters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]

        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Limits), ("Io", Counters), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]
        info = Extended()
        info.Basic.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):   # extended limits
            kernel32.CloseHandle(handle)
            return
        self.handle, self.kernel32 = handle, kernel32

    def add(self, process):
        """Whether the process is in the job, so that it ends with the Hub. Off Windows there is no job, and nothing to
        hold it to."""
        if os.name != "nt":
            return True
        if not self.handle:
            return False
        from ctypes import wintypes
        return bool(self.kernel32.AssignProcessToJobObject(wintypes.HANDLE(self.handle), wintypes.HANDLE(int(process._handle))))

    def close(self):
        """Lets go of the job: what is still in it ends (review P2W: five starts left seven handles open)."""
        if self.handle:
            from ctypes import wintypes
            self.kernel32.CloseHandle(wintypes.HANDLE(self.handle))
            self.handle = None


def free_port():
    """A port nothing on this computer has: each start has its own, so that what answers on it is this server."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def port_taken(port):
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return True
    return False


def listeners(port):
    """The processes listening on port on this computer's loopback or every address, by process id. None off Windows,
    where it is not told; on Windows a table that cannot be read raises OSError (review P2Y: it was taken for nothing
    to check, and the server for ready on its health alone)."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class Row(ctypes.Structure):   # MIB_TCPROW_OWNER_PID
        _fields_ = [("state", wintypes.DWORD), ("local_addr", wintypes.DWORD), ("local_port", wintypes.DWORD),
                    ("remote_addr", wintypes.DWORD), ("remote_port", wintypes.DWORD), ("pid", wintypes.DWORD)]
    iphlpapi = ctypes.WinDLL("iphlpapi")
    size = wintypes.DWORD(0)
    listener_table, af_inet = 3, 2   # TCP_TABLE_OWNER_PID_LISTENER, AF_INET
    for _ in range(3):   # the table can grow between asking its size and reading it
        table = ctypes.create_string_buffer(size.value or 4)
        done = iphlpapi.GetExtendedTcpTable(table, ctypes.byref(size), False, af_inet, listener_table, 0)
        if done == 0:
            break
        if done != 122:   # ERROR_INSUFFICIENT_BUFFER
            raise OSError(f"the listening table could not be read (error {done})")
    else:
        raise OSError("the listening table kept growing as it was read")
    count = ctypes.cast(table, ctypes.POINTER(wintypes.DWORD))[0]
    rows = (Row * count).from_buffer(table, ctypes.sizeof(wintypes.DWORD))
    loopback, everywhere = socket.htonl(0x7F000001), 0
    return {row.pid for row in rows
            if socket.ntohs(row.local_port & 0xFFFF) == port and row.local_addr in (loopback, everywhere)}


class LlamaServer:
    """One server at a time, its process, port, model name and job held together: a start and a release never run at
    once, and a release asked while a start is under way has the start give way (review P2X: a release in the middle
    of a start left it reading a process that was gone)."""

    # its server is held to the Hub's Windows job, and goes with the Hub: nothing of it is left for stop.ps1
    outlives_hub = False

    def __init__(self, exe, model_file, port=None, run=subprocess.Popen, list_devices=None, listening=listeners):
        """port: one to run on, for tests; by default a free one each start."""
        self.exe, self.model_file = str(exe), str(model_file)
        self.fixed_port, self.port = port, port or PORT
        self.run = run
        self.list_devices = list_devices   # for tests: () -> the listing; by default llama-server's own, which a release stops
        self._listing = None                # the cards, once listed: they do not change while the Hub runs
        self.listening = listening
        self.process = None
        self.job = None
        self.alias = None    # the model name it was started with: the settings' name, which can change
        self.device = None   # what it runs on, once started: a device id, or None for the processor
        self._life = threading.Lock()    # one start or release at a time
        self._asked = threading.Lock()
        self._releases = 0               # releases asked for: a start under way that sees one more gives way

    def url_for(self, settings_url):
        """The address to ask: this server's own, whatever the settings name for LM Studio."""
        return f"http://127.0.0.1:{self.port}/v1"

    def _released_since(self, releases):
        with self._asked:
            return self._releases != releases

    def _devices(self, releases):
        """The cards llama-server finds, or None when a release was asked as it looked (review P2Y: the look held the
        lock a release waited on, up to its 30 s, and the start went ahead after it). Not under the lock: a release
        stops the look and does not wait for it."""
        if self.list_devices is not None:
            return self.list_devices()
        if self._listing is not None:
            return self._listing
        try:
            look = subprocess.Popen([self.exe, "--list-devices"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        except OSError:
            return ""
        # held to the Hub as the server is: a Hub that ends however it ends takes the look with it (review P2Z: one
        # killed outright left it running, a card that hangs keeping it for good)
        job = _Job()
        if not job.add(look):
            look.kill()
            look.communicate()
            job.close()
            return ""
        deadline = time.monotonic() + 30
        try:
            while True:
                if self._released_since(releases) or time.monotonic() > deadline:
                    look.kill()
                    look.communicate()
                    return None if self._released_since(releases) else ""
                try:
                    out, _ = look.communicate(timeout=.2)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if look.poll() is None:
                look.kill()
                look.wait(5)
            job.close()
        self._listing = out.decode("utf-8", "replace")
        return self._listing

    def _owners(self, port):
        """Who listens on port: a set, None where it is not told, or an OSError where it cannot be read now."""
        try:
            return self.listening(port)
        except OSError as exc:
            return exc

    def _answers(self, process, port, alias):
        """This server, with its model: its own process alive, the one listening on its port (where that is told: a
        table that cannot be read now is not taken for it), ready, and naming the model it was given (reviews P2W to
        P2Y)."""
        if process is None or process.poll() is not None:
            return False
        owners = self._owners(port)
        if isinstance(owners, OSError) or (owners is not None and owners != {process.pid}):
            return False
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=2).json().get("status") != "ok":
                return False
            models = httpx.get(f"http://127.0.0.1:{port}/v1/models", timeout=2).json().get("data", [])
            return any(m.get("id") == alias for m in models)
        except (httpx.HTTPError, ValueError, AttributeError, TypeError):
            return False

    def loaded(self, url=None, model=None):
        process, port, alias = self.process, self.port, self.alias
        return self._answers(process, port, alias) and (model is None or model == alias)

    def ensure(self, url, model):
        """Starts the server with the model if it is not running as that model: one started under a name since
        changed is started again (review P2W). Returns None, or what went wrong."""
        with self._asked:
            releases = self._releases
        if not os.path.exists(self.exe) or not os.path.exists(self.model_file):
            return f"the language model is not in this install ({self.exe if not os.path.exists(self.exe) else self.model_file})"
        if self.loaded(url, model):
            return None
        listing = self._devices(releases)
        if listing is None:
            return "the language model was let go as it started"
        device = choose_device(listing)
        with self._life:
            # a release asked while the cards were looked at, or while this waited for another start: nothing started
            if self._released_since(releases):
                return "the language model was let go as it started"
            if self.loaded(url, model):
                return None
            self._stop()
            kind, problem = self._start_on(model, device, releases)
            if kind == "stopped" and device:
                # a card it found but could not load on (a driver too old, too little memory): the processor, once
                kind, problem = self._start_on(model, None, releases)
            return None if problem is None else f"the language model {problem}"

    def _start_on(self, model, device, releases):
        """A start, on a port of its own: one another program took between finding it free and the server taking it
        is given up for another, PORT_TRIES times (review P2X)."""
        for _ in range(1 if self.fixed_port else PORT_TRIES):
            kind, problem = self._start(model, device, releases)
            if kind != "port":
                break
        return kind, problem

    def _start(self, model, device, releases):
        """(None, None) when it answers; else what kind of failure ("port", "stopped", "let go", "start") and its words."""
        port = self.fixed_port or free_port()
        if self.fixed_port:
            # a port it has just let go of is free again a moment later
            deadline = time.monotonic() + 3
            while port_taken(port) and time.monotonic() < deadline:
                time.sleep(.1)
            if port_taken(port):
                return "port", f"cannot start: port {port} is taken by another program"
        args = [self.exe, "-m", self.model_file, "--host", "127.0.0.1", "--port", str(port), "-c", str(CONTEXT),
                "--alias", model, "--reasoning-budget", "0", "--jinja", "-np", "1"]
        args += ["--device", device, "-ngl", "99"] if device else ["-ngl", "0"]
        try:
            process = self.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=NO_WINDOW)
        except OSError as exc:
            return "start", f"did not start: {exc}"
        job = _Job()
        self.process, self.job, self.port, self.alias, self.device = process, job, port, model, device
        if not job.add(process):
            # not held to the Hub, it would outlive it with the graphics memory: not started at all
            self._stop()
            return "start", "could not be held to the Hub (a Windows job), so it was not started"
        deadline = time.monotonic() + START_S
        unread = None   # the last time the listening table could not be read, said if it never could be
        while time.monotonic() < deadline:
            if self._released_since(releases):
                self._stop()
                return "let go", "was let go as it started"
            if process.poll() is not None:
                code = process.returncode
                taken = not self.fixed_port and port_taken(port)
                self._stop()
                if taken:
                    return "port", f"found port {port} taken as it started"
                return "stopped", f"stopped as it started (exit {code}{', on ' + device if device else ''})"
            if self._answers(process, port, model):
                return None, None
            owners = self._owners(port)
            if isinstance(owners, OSError):
                unread = owners
            elif owners and owners - {process.pid}:
                # another program answers on the port it was given: this one is let go, and another port tried
                self._stop()
                return "port", f"found port {port} taken by another program as it started"
            time.sleep(.25)
        self._stop()
        if unread is not None:
            return "timeout", f"could not be told to be the one on port {port} within {START_S} s ({unread})"
        return "timeout", f"did not answer within {START_S} s"

    def release_held(self):
        """All this Hub holds: its one server."""
        return self.release()

    def name_for(self, url, model):
        return model   # its --alias

    def release(self, url=None, model=None):
        """Stops the server, giving its graphics memory back, and lets go of its job; a start under way gives way first.
        Whether it was running and is not now."""
        with self._asked:
            self._releases += 1
        with self._life:
            return self._stop()

    def _stop(self):
        process, self.process = self.process, None
        job, self.job = self.job, None
        was_running = process is not None and process.poll() is None
        try:
            if was_running:
                process.terminate()
                try:
                    process.wait(10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(5)
        finally:
            if job is not None:
                job.close()
        return was_running


def process_started():
    """This process's start as Windows keeps it (a FILETIME, 100 ns since 1601, UTC, to the microsecond as CIM gives it
    to stop.ps1), or None where it cannot be read. With the process id, it says which process a record is of: the id
    alone is given again to later processes (review of P3BA)."""
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        k32.GetProcessTimes.restype = wintypes.BOOL
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(k32.GetCurrentProcess(), *(ctypes.byref(t) for t in times)):
            return None
    except (AttributeError, OSError):
        return None
    filetime = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    return filetime - filetime % 10


def record_name():
    """The file a Hub's LM Studio account is written to: llm-loaded-<process id>-<its start>.json, or None where the
    start cannot be read (then none is written, and stop.ps1 has nothing of this process's to go by)."""
    started = process_started()
    return None if started is None else f"llm-loaded-{os.getpid()}-{started}.json"


def let_go(backend, url, model):
    """The model let go: all a backend that keeps account holds (LmStudio, LlamaServer), else the one named. True: let
    go; False: nothing was loaded; None: not known to be let go."""
    if getattr(type(backend), "release_held", None) is not None:
        return backend.release_held()
    return backend.release(url, model)


# A load of LM Studio's not waited out (under way, its wait failed, its time ran out) may still come this long after:
# till then, its name not on LM Studio's list says nothing of it. stop.ps1 holds to the same.
SETTLE_S = 300


class LmStudio:
    """LM Studio, as before: the address the settings give, and its own lms tool. A loading and a letting go never run
    at once, as with LlamaServer: a release beside a loading under way found nothing loaded yet, and the loading then
    left it loaded (review of P3AV).

    What this Hub loads, it loads under a name of its own, s2i-hub-<process id>-<run>-<model> (lms load --identifier;
    run is drawn afresh at each start, so a later process given the same id never takes an earlier one's for its own:
    review of P3AZ), and it lets go of only names of its own: told apart from the model's own name, never guessed. A model someone else loaded
    under the model's own name is used as it is, and neither the Hub nor stop.ps1 lets it go. By the model's name, one
    the Hub had not loaded was taken for its own: a check that could not be read, a Hub stopped before it loaded, or a
    model loaded by someone else meanwhile (reviews of P3AX, P3AY).

    held is what it loaded, or is loading, under its own names and has not seen let go, from just before each lms load
    it runs (a closing that cannot wait for it still knows of it: the name is this run's own, so nothing else can be
    unloaded by it), and only then: never when no lms load ran (another LM Studio than this computer's own, no lms, a
    server that would not start), as such a record could never be let go, and stopped every later loading (review of
    P3AZ). With record, held is written to a file of this process's own (llm-loaded-<pid>.json beside the
    settings), for stop.ps1 to unload once the Hub is gone, if the Hub could not. One model at a time: another of its own
    goes first, and must be known gone before the next is loaded (review of P3AY: two could be left on the card)."""

    # LM Studio runs on its own: a model the Hub could not say it let go of stays loaded after the Hub (stop.ps1)
    outlives_hub = True

    def __init__(self, record=None):
        self._life = threading.Lock()
        self._held_lock = threading.Lock()
        self._held = []          # (url, name of its own), in the order asked
        # (url, name) -> since when (time.time()) a load of it may still come: under way, or given up before it ended.
        # Kept with the record, so switching, closing and stop.ps1 all hold to it (review of P3BD)
        self._pending = {}
        self._serving = {}       # (url, model) -> the name its requests go to: its own, or the model's when borrowed
        self.record = Path(record) if record is not None else None
        self.started = process_started()
        import secrets
        self.run = secrets.token_hex(4)   # this start's own
        self.prefix = f"s2i-hub-{os.getpid()}-{self.run}-"

    def url_for(self, settings_url):
        return settings_url

    def own_name(self, model):
        return self.prefix + model

    def name_for(self, url, model):
        """The name requests for this model go to: this Hub's own when it loaded it, the model's own when borrowed."""
        with self._held_lock:
            return self._serving.get((url, model), model)

    def held(self):
        with self._held_lock:
            return list(self._held)

    def _hold(self, url, name, on):
        if not name.startswith(self.prefix):
            raise ValueError(f"{name} is not a name of this Hub's own")   # never on the account, never let go
        with self._held_lock:
            key = (url, name)
            if on and key not in self._held:
                self._held.append(key)
            elif not on and key in self._held:
                self._held.remove(key)
                self._pending.pop(key, None)
                self._serving = {k: v for k, v in self._serving.items() if (k[0], v) != key}
            else:
                return
            self._write()

    def _mark(self, url, name, since):
        """since: from when a load of it may still come; None: it has ended, and the list says what became of it."""
        with self._held_lock:
            key = (url, name)
            if key not in self._held:
                return
            if since is None:
                self._pending.pop(key, None)
            else:
                self._pending[key] = since
            self._write()

    def _unsettled(self, url, name):
        """A load of it may still come: its name off the list says nothing yet."""
        with self._held_lock:
            since = self._pending.get((url, name))
        return since is not None and time.time() - since < SETTLE_S

    def _serve(self, url, model, name):
        with self._held_lock:
            self._serving[(url, model)] = name

    def _write(self):
        """The record, as held is now; none when nothing is held. Called with _held_lock."""
        if self.record is None:
            return
        try:
            if self._held:
                import json
                part = self.record.with_name(self.record.name + ".part")
                models = [{"url": u, "model": m, "pending_since": self._pending.get((u, m))} for u, m in self._held]
                part.write_text(json.dumps({"pid": os.getpid(), "started": self.started, "run": self.run,
                                            "models": models}), encoding="utf-8")
                os.replace(part, self.record)
            else:
                self.record.unlink(missing_ok=True)
        except OSError as exc:
            print(f"llm: what is loaded in LM Studio could not be written down: {exc!r}", flush=True)

    def _let_go_of(self, url, name):
        """One of its own names let go, with _life held. True, False (it was not loaded) or None (not known). Off the
        list while a load of it may still come is not known: it could come after (review of P3BD)."""
        from . import lmstudio
        result = lmstudio.release(url, name)
        if result is False and self._unsettled(url, name):
            result = None
        if result is not None:
            self._hold(url, name, False)
        return result

    def ensure(self, url, model):
        from . import lmstudio
        own = self.own_name(model)
        with self._life:
            for other in self.held():
                if other != (url, own) and self._let_go_of(*other) is None:
                    # one at a time: not loaded beside one not known to be gone (review of P3AY)
                    return (f"{other[1]}, loaded before, could not be known to be let go, so {model} was not loaded "
                            f"beside it")
            if (url, own) not in self.held() and lmstudio.loaded(url, model) is True:
                self._serve(url, model, model)   # someone else's, under the model's own name: used as it is
                return None
            # on the account just before lms load runs, and only then: a closing that cannot wait for it still knows of
            # it. Where lms does not load, with no lms, or with LM Studio's server not starting, nothing is loaded by this
            # Hub, and nothing goes on its account: such a record could never be let go, and stopped every loading
            # after it (review of P3AZ)
            started, fresh, ended = [], [], []

            def loading():
                if (url, own) not in self.held():
                    fresh.append(True)
                started.append(True)
                self._hold(url, own, True)
                self._mark(url, own, time.time())   # under way: if the Hub stops now, it may still come

            def not_started():
                # Windows made no lms load process: what this call put on the account comes off again (review of P3BA)
                started.clear()
                if fresh:
                    self._hold(url, own, False)
            problem = lmstudio.ensure(url, model, identifier=own, before_load=loading, not_started=not_started,
                                      finished=lambda: ended.append(True))
            if problem is None:
                self._hold(url, own, True)   # loaded under this run's own name: this run's, however it came to be
                self._mark(url, own, None)
                self._serve(url, model, own)
            elif started and ended:
                self._mark(url, own, None)   # lms load ended and was waited out: the list says what became of it
                if lmstudio.loaded(url, own) is False:
                    self._hold(url, own, False)   # not there: nothing of its own to let go
            elif started:
                # not waited out (its wait failed, or its time ran out): it may still come, and until SETTLE_S has
                # passed a list without it says nothing, here, at switching and closing, and in stop.ps1 (reviews of
                # P3BC, P3BD)
                self._mark(url, own, time.time())
            return problem

    def release(self, url, model):
        """This model let go, if this Hub loaded it; one borrowed is left as it is."""
        own = self.own_name(model)
        with self._life:
            if (url, own) not in self.held():
                return False
            return self._let_go_of(url, own)

    def release_held(self):
        """Lets go of all this Hub loaded, and only that. True: something was let go and all is known gone; False:
        nothing held, or none of it loaded; None: some of it not known to be let go."""
        with self._life:
            results = [self._let_go_of(url, name) for url, name in self.held()]
        if any(result is None for result in results):
            return None
        return any(results)
