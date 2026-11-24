"""The language model an installed Hub brings with it: llama.cpp's llama-server, which the Hub runs itself on a port of
its own, so that understanding needs no LM Studio (packaging plan, section 5). The same calls as lmstudio.py: ensure,
release, and the address to ask.

The server runs on one graphics card, the discrete one where there is one: left to choose, it split the model between
this computer's integrated Intel GPU and its NVIDIA card. With no card it can use, it runs on the processor. It is held
in a Windows job that closes with the Hub, so a Hub that ends however it ends takes the server and its graphics memory
with it."""
import os
import re
import socket
import subprocess
import time

import httpx

PORT = 8786
CONTEXT = 4096     # one sentence and the prompt fit in a fraction of this, as with LM Studio
START_S = 90       # loading 2.7 GB from a slow disk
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


class LlamaServer:
    def __init__(self, exe, model_file, port=None, run=subprocess.Popen, list_devices=None):
        """port: one to run on, for tests; by default a free one each start."""
        self.exe, self.model_file = str(exe), str(model_file)
        self.fixed_port, self.port = port, port or PORT
        self.run = run
        self.list_devices = list_devices or self._list_devices
        self.process = None
        self.job = None
        self.alias = None    # the model name it was started with: the settings' name, which can change
        self.device = None   # what it runs on, once started: a device id, or None for the processor

    def url_for(self, settings_url):
        """The address to ask: this server's own, whatever the settings name for LM Studio."""
        return f"http://127.0.0.1:{self.port}/v1"

    def _list_devices(self):
        try:
            done = subprocess.run([self.exe, "--list-devices"], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=30, creationflags=NO_WINDOW)
            return done.stdout + done.stderr
        except (OSError, subprocess.TimeoutExpired):
            return ""

    def _answers(self):
        """This server, with its model: its own process alive, ready on its port, and naming the model it was given
        (review P2W: health alone on a fixed port could be another program's)."""
        if self.process is None or self.process.poll() is not None:
            return False
        try:
            if httpx.get(f"http://127.0.0.1:{self.port}/health", timeout=2).json().get("status") != "ok":
                return False
            models = httpx.get(f"http://127.0.0.1:{self.port}/v1/models", timeout=2).json().get("data", [])
            return any(m.get("id") == self.alias for m in models)
        except (httpx.HTTPError, ValueError, AttributeError, TypeError):
            return False

    def loaded(self, url=None, model=None):
        return self._answers() and (model is None or model == self.alias)

    def ensure(self, url, model):
        """Starts the server with the model if it is not running as that model: one started under a name since
        changed is started again (review P2W). Returns None, or what went wrong."""
        if self.loaded(url, model):
            return None
        self.release(url, model)
        if not os.path.exists(self.exe) or not os.path.exists(self.model_file):
            return f"the language model is not in this install ({self.exe if not os.path.exists(self.exe) else self.model_file})"
        device = choose_device(self.list_devices())
        problem = self._start(model, device)
        if problem and device and problem.startswith("stopped"):
            # a card it found but could not load on (a driver too old, too little memory): the processor, once
            problem = self._start(model, None)
        return None if problem is None else f"the language model {problem}"

    def _start(self, model, device):
        self.port = self.fixed_port or free_port()
        if self.fixed_port:
            # a port it has just let go of is free again a moment later
            deadline = time.monotonic() + 3
            while port_taken(self.fixed_port) and time.monotonic() < deadline:
                time.sleep(.1)
            if port_taken(self.fixed_port):
                return f"cannot start: port {self.fixed_port} is taken by another program"
        self.alias, self.device = model, device
        args = [self.exe, "-m", self.model_file, "--host", "127.0.0.1", "--port", str(self.port), "-c", str(CONTEXT),
                "--alias", model, "--reasoning-budget", "0", "--jinja", "-np", "1"]
        args += ["--device", device, "-ngl", "99"] if device else ["-ngl", "0"]
        try:
            self.process = self.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=NO_WINDOW)
        except OSError as exc:
            self.process = None
            return f"did not start: {exc}"
        self.job = _Job()
        if not self.job.add(self.process):
            # not held to the Hub, it would outlive it with the graphics memory: not started at all
            self.release()
            return "could not be held to the Hub (a Windows job), so it was not started"
        deadline = time.monotonic() + START_S
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                code = self.process.returncode
                self.release()
                return f"stopped as it started (exit {code}{', on ' + device if device else ''})"
            if self._answers():
                return None
            time.sleep(.25)
        self.release()
        return f"did not answer within {START_S} s"

    def release(self, url=None, model=None):
        """Stops the server, giving its graphics memory back, and lets go of its job. Whether it was running and is not
        now."""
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


class LmStudio:
    """LM Studio, as before: the address the settings give, and its own lms tool."""

    def url_for(self, settings_url):
        return settings_url

    def ensure(self, url, model):
        from . import lmstudio
        return lmstudio.ensure(url, model)

    def release(self, url, model):
        from . import lmstudio
        return lmstudio.release(url, model)
