"""The language model an installed Hub brings with it: llama.cpp's llama-server, which the Hub runs itself on a port of
its own, so that understanding needs no LM Studio (packaging plan, section 5). The same calls as lmstudio.py: ensure,
release, and the address to ask.

The server runs on one graphics card, the discrete one where there is one: left to choose, it split the model between
this computer's integrated Intel GPU and its NVIDIA card. With no card it can use, it runs on the processor. It is held
in a Windows job that closes with the Hub, so a Hub that ends however it ends takes the server and its graphics memory
with it."""
import os
import re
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
        if self.handle:
            import ctypes
            from ctypes import wintypes
            self.kernel32.AssignProcessToJobObject(wintypes.HANDLE(self.handle), wintypes.HANDLE(int(process._handle)))


class LlamaServer:
    def __init__(self, exe, model_file, port=PORT, run=subprocess.Popen, list_devices=None):
        self.exe, self.model_file, self.port = str(exe), str(model_file), port
        self.run = run
        self.list_devices = list_devices or self._list_devices
        self.process = None
        self.job = None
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
        try:
            return httpx.get(f"http://127.0.0.1:{self.port}/health", timeout=2).json().get("status") == "ok"
        except (httpx.HTTPError, ValueError, AttributeError):
            return False

    def loaded(self, url=None, model=None):
        return self.process is not None and self.process.poll() is None and self._answers()

    def ensure(self, url, model):
        """Starts the server with the model if it is not running. Returns None, or what went wrong."""
        if self.loaded():
            return None
        self.release(url, model)
        if not os.path.exists(self.exe) or not os.path.exists(self.model_file):
            return f"the language model is not in this install ({self.exe if not os.path.exists(self.exe) else self.model_file})"
        self.device = choose_device(self.list_devices())
        args = [self.exe, "-m", self.model_file, "--host", "127.0.0.1", "--port", str(self.port), "-c", str(CONTEXT),
                "--alias", model, "--reasoning-budget", "0", "--jinja", "-np", "1"]
        args += ["--device", self.device, "-ngl", "99"] if self.device else ["-ngl", "0"]
        try:
            self.process = self.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=NO_WINDOW)
        except OSError as exc:
            self.process = None
            return f"the language model did not start: {exc}"
        self.job = _Job()
        self.job.add(self.process)
        deadline = time.monotonic() + START_S
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                code = self.process.returncode
                self.process = None
                return f"the language model stopped as it started (exit {code})"
            if self._answers():
                return None
            time.sleep(.25)
        self.release(url, model)
        return f"the language model did not answer within {START_S} s"

    def release(self, url=None, model=None):
        """Stops the server, giving its graphics memory back. Whether it was running and is not now."""
        process, self.process = self.process, None
        if process is None or process.poll() is not None:
            return False
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(5)
        return True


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
