"""The install's own language model (s2i_hub/voice/llamaserver.py): started on the discrete card, answering, let go,
and gone with the Hub however the Hub ends. A stand-in plays llama-server."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

import httpx

from s2i_hub.voice import llamaserver
from s2i_hub.voice.llamaserver import LlamaServer, choose_device

HERE = Path(__file__).resolve().parents[1]
# the stand-in run by the base Python: a virtual environment's python.exe on Windows starts it as a child of its own,
# and the process listening would not be the one started, as llama-server.exe is
PYTHON = getattr(sys, "_base_executable", sys.executable)
LISTING = """Available devices:
  Vulkan0: Intel(R) Arc(TM) 140T GPU (16GB) (18347 MiB, 17579 MiB free)
  Vulkan1: NVIDIA GeForce RTX 5080 Laptop GPU (16003 MiB, 15235 MiB free)
"""
FAKE = textwrap.dedent("""
    import json, sys
    from http.server import BaseHTTPRequestHandler, HTTPServer
    args = sys.argv[1:]
    with open(args[args.index("--record") + 1], "a") as record:
        record.write(json.dumps(args) + "\\n")
    if "--fail" in args:
        sys.exit(3)
    if "--fail-on-device" in args and "--device" in args:
        sys.exit(5)   # a card found, and not loaded on
    port = int(args[args.index("--port") + 1])
    alias = args[args.index("--alias") + 1]
    if "--slow" in args:
        import time
        time.sleep(2)   # loading, before it listens

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"status": "ok"} if self.path == "/health" else {"data": [{"id": alias}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    HTTPServer(("127.0.0.1", port), Answer).serve_forever()
""")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Devices(unittest.TestCase):
    def test_the_discrete_card_is_chosen(self):
        """On this computer the server, left to choose, split the model between the Intel GPU and the NVIDIA card."""
        self.assertEqual(choose_device(LISTING), "Vulkan1")

    def test_the_one_there_is_or_the_largest_or_the_processor(self):
        self.assertEqual(choose_device("  Vulkan0: Intel(R) Arc(TM) 140T GPU (16GB) (18347 MiB, 17579 MiB free)\n"), "Vulkan0")
        self.assertEqual(choose_device("  Vulkan0: AMD Radeon 780M (4096 MiB, 4000 MiB free)\n"
                                       "  Vulkan1: Intel(R) UHD Graphics (2048 MiB, 2000 MiB free)\n"), "Vulkan0")
        self.assertIsNone(choose_device("Available devices:\n"))


class Server(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.fake = self.folder / "llama-server.py"
        self.fake.write_text(FAKE, encoding="utf-8")
        self.model = self.folder / "model.gguf"
        self.model.write_bytes(b"GGUF")
        self.record = self.folder / "args.json"
        self.port = free_port()
        self.launched = []   # every start, recorded or not: one let go at once may not have written its own

    def server(self, listing=LISTING, fail=False, fail_on_device=False, port="fixed", slow=False, **more):
        def run(args, **kw):
            self.launched.append(args)
            extra = ["--record", str(self.record)] + (["--fail"] if fail else []) + (["--fail-on-device"] if fail_on_device else [])
            extra += ["--slow"] if slow else []
            return subprocess.Popen([PYTHON, str(self.fake), *args[1:], *extra], **kw)
        made = LlamaServer(self.fake, self.model, port=self.port if port == "fixed" else port, run=run,
                           list_devices=more.pop("list_devices", lambda: listing), **more)
        self.addCleanup(made.release)
        return made

    def starts(self):
        return [json.loads(line) for line in self.record.read_text(encoding="utf-8").splitlines()]

    def test_it_starts_on_the_discrete_card_answers_and_is_let_go(self):
        server = self.server()
        self.assertIsNone(server.ensure("http://127.0.0.1:1234/v1", "qwen3.5-4b"))
        self.assertTrue(server.loaded())
        self.assertEqual(server.url_for("http://127.0.0.1:1234/v1"), f"http://127.0.0.1:{self.port}/v1")
        args = self.starts()[-1]
        self.assertEqual(args[args.index("--device") + 1], "Vulkan1")
        self.assertEqual(args[args.index("--alias") + 1], "qwen3.5-4b")
        self.assertIn("--reasoning-budget", args)
        self.assertIsNone(server.ensure("http://127.0.0.1:1234/v1", "qwen3.5-4b"), "running: nothing more")
        self.assertTrue(server.release())
        self.assertFalse(server.loaded())
        self.assertFalse(server.release(), "nothing to let go")

    def test_with_no_card_it_runs_on_the_processor(self):
        server = self.server(listing="Available devices:\n")
        self.assertIsNone(server.ensure(None, "qwen3.5-4b"))
        args = self.starts()[-1]
        self.assertNotIn("--device", args)
        self.assertEqual(args[args.index("-ngl") + 1], "0")

    def test_what_went_wrong_is_said(self):
        server = self.server(fail=True)
        self.assertIn("stopped as it started", server.ensure(None, "qwen3.5-4b"))
        self.model.unlink()
        self.assertIn("not in this install", self.server().ensure(None, "qwen3.5-4b"))

    def test_a_model_name_changed_is_started_again_under_it(self):
        """Review P2W: the settings' model name changed, and the server kept the old one."""
        server = self.server()
        self.assertIsNone(server.ensure(None, "first-alias"))
        self.assertIsNone(server.ensure(None, "first-alias"))
        self.assertIsNone(server.ensure(None, "changed-alias"))
        aliases = [args[args.index("--alias") + 1] for args in self.starts()]
        self.assertEqual(aliases, ["first-alias", "changed-alias"])
        self.assertTrue(server.loaded(None, "changed-alias"))

    def test_on_its_own_port_each_start_and_a_port_taken_is_said(self):
        server = self.server(port=None)
        self.assertIsNone(server.ensure(None, "qwen3.5-4b"))
        first = server.port
        server.release()
        self.assertIsNone(server.ensure(None, "qwen3.5-4b"))
        self.assertEqual(server.url_for(None), f"http://127.0.0.1:{server.port}/v1")
        self.assertNotEqual(first, 0)
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", self.port))
            taken.listen()
            self.assertIn("is taken by another program", self.server().ensure(None, "qwen3.5-4b"))

    def test_a_card_it_cannot_load_on_gives_way_to_the_processor(self):
        """Review P2W: a card found but not loaded on ended in a failure, not the processor."""
        server = self.server(fail_on_device=True)
        self.assertIsNone(server.ensure(None, "qwen3.5-4b"))
        self.assertIsNone(server.device)
        started = self.starts()
        self.assertEqual(len(started), 2)
        self.assertIn("--device", started[0])
        self.assertEqual(started[1][started[1].index("-ngl") + 1], "0")

    def test_not_held_to_the_hub_it_is_not_started(self):
        from unittest import mock
        with mock.patch.object(llamaserver._Job, "add", return_value=False):
            problem = self.server().ensure(None, "qwen3.5-4b")
        self.assertIn("could not be held to the Hub", problem)

    def test_a_release_while_it_starts_has_the_start_give_way(self):
        """Review P2X: released from another thread in the middle of a start, the start read a process that was gone
        and raised AttributeError."""
        import threading
        server = self.server(slow=True)
        said = {}
        starting = threading.Thread(target=lambda: said.update(problem=server.ensure(None, "qwen3.5-4b")))
        starting.start()
        deadline = time.monotonic() + 10
        while not self.record.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        process = server.process
        self.assertIsNotNone(process, "under way")
        server.release()
        starting.join(30)
        self.assertFalse(starting.is_alive())
        self.assertIn("was let go as it started", said["problem"])
        self.assertIsNotNone(process.poll(), "its process gone")
        self.assertIsNone(server.process)
        self.assertIsNone(server.job)
        self.assertIsNone(server.ensure(None, "qwen3.5-4b"), "a start after the release goes ahead")

    def test_a_release_while_the_cards_are_looked_at_starts_nothing(self):
        """Review P2Y: the look at the cards held the lock a release waited on, and the start went ahead after it."""
        import threading
        looking, go_on = threading.Event(), threading.Event()

        def cards():
            looking.set()
            go_on.wait(10)
            return LISTING
        server = self.server(list_devices=cards)
        said = {}
        starting = threading.Thread(target=lambda: said.update(problem=server.ensure(None, "qwen3.5-4b")))
        starting.start()
        self.assertTrue(looking.wait(10))
        began = time.monotonic()
        self.assertFalse(server.release(), "nothing running")
        self.assertLess(time.monotonic() - began, 2, "the release did not wait for the look")
        go_on.set()
        starting.join(10)
        self.assertIn("was let go as it started", said["problem"])
        self.assertEqual(self.launched, [], "nothing started after the release")

    def test_its_own_look_at_the_cards_is_stopped_by_a_release(self):
        """llama-server --list-devices can take up to 30 s on a card that is slow to answer: a release stops it."""
        import threading
        from unittest import mock
        started = []
        real_popen = subprocess.Popen

        def slow_look(args, **kw):
            look = real_popen([PYTHON, "-c", "import time; time.sleep(60)"], **kw)
            started.append(look)
            return look
        made = LlamaServer(self.fake, self.model, run=lambda *a, **k: self.fail("not to be started"))
        self.addCleanup(made.release)
        said = {}
        with mock.patch.object(llamaserver.subprocess, "Popen", slow_look):
            starting = threading.Thread(target=lambda: said.update(problem=made.ensure(None, "qwen3.5-4b")))
            starting.start()
            deadline = time.monotonic() + 10
            while not started and time.monotonic() < deadline:
                time.sleep(.05)
            made.release()
            starting.join(10)
        self.assertFalse(starting.is_alive())
        self.assertIn("was let go as it started", said["problem"])
        self.assertIsNotNone(started[0].poll(), "the look ended")

    @unittest.skipUnless(os.name == "nt", "a Windows job")
    def test_its_look_at_the_cards_goes_with_the_hub_however_the_hub_ends(self):
        """Review P2Z: a Hub killed outright as it looked at the cards left the look running."""
        pid_file = self.folder / "look.pid"
        hub = textwrap.dedent(f"""
            import os, subprocess, sys, threading, time
            sys.path.insert(0, {str(HERE)!r})
            from s2i_hub.voice import llamaserver
            real = subprocess.Popen

            def slow_look(args, **kw):
                look = real([{PYTHON!r}, "-c", "import time; time.sleep(60)"], **kw)
                open({str(pid_file)!r}, "w").write(str(look.pid))
                return look
            llamaserver.subprocess.Popen = slow_look
            server = llamaserver.LlamaServer({str(self.fake)!r}, {str(self.model)!r}, run=lambda *a, **k: None)
            threading.Thread(target=server.ensure, args=(None, "qwen3.5-4b"), daemon=True).start()
            while not os.path.exists({str(pid_file)!r}):
                time.sleep(.05)
            time.sleep(.5)
            os._exit(9)   # ended outright as it looked
        """)
        done = subprocess.run([sys.executable, "-c", hub], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 9, done.stderr)
        look = int(pid_file.read_text())
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32")
        deadline = time.monotonic() + 10
        alive = True
        while alive and time.monotonic() < deadline:
            handle = kernel32.OpenProcess(0x1000, False, look)   # PROCESS_QUERY_LIMITED_INFORMATION
            code = ctypes.c_ulong()
            alive = bool(handle) and kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value == 259   # STILL_ACTIVE
            if handle:
                kernel32.CloseHandle(handle)
            if alive:
                time.sleep(.2)
        self.assertFalse(alive, "the look went with the Hub")

    def test_a_listening_table_that_cannot_be_read_is_not_taken_for_ready(self):
        """Review P2Y: with the table not read, health and the model's name alone made it ready."""
        from unittest import mock

        def unreadable(port):
            raise OSError("the listening table could not be read (error 87)")
        with mock.patch.object(llamaserver, "START_S", 3):
            server = self.server(listening=unreadable)
            problem = server.ensure(None, "qwen3.5-4b")
        self.assertIn("could not be told to be the one on port", problem)
        self.assertIn("error 87", problem)
        self.assertIsNone(server.process)

    def test_a_free_port_taken_before_the_server_listens_is_given_up_for_another(self):
        """Review P2X: the port was found free, let go, and only then given to the server."""
        from unittest import mock
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            ports = iter([taken.getsockname()[1], free_port()])
            with mock.patch.object(llamaserver, "free_port", lambda: next(ports)):
                server = self.server(port=None)
                self.assertIsNone(server.ensure(None, "qwen3.5-4b"))
            self.assertEqual(len(self.launched), 2)
            self.assertEqual(self.launched[0][self.launched[0].index("--port") + 1], str(taken.getsockname()[1]))
            self.assertNotEqual(server.port, taken.getsockname()[1])
            self.assertEqual(self.launched[1][self.launched[1].index("--port") + 1], str(server.port))
            self.assertIn("--device", self.launched[1], "the same card: the port was the trouble, not the card")
            self.assertEqual(llamaserver.listeners(server.port), {server.process.pid})

    def test_another_program_answering_on_its_port_is_not_taken_for_it(self):
        """Review P2X: health and the model's name alone did not show that what answered was this server."""
        server = self.server(port=None, listening=lambda port: {os.getpid()})   # someone else listening, by the table
        problem = server.ensure(None, "qwen3.5-4b")
        self.assertIn("taken by another program", problem)
        self.assertEqual(len(self.launched), llamaserver.PORT_TRIES)
        self.assertIsNone(server.process)

    @unittest.skipUnless(os.name == "nt", "the listening table is Windows'")
    def test_its_own_process_is_the_one_listening(self):
        server = self.server()
        self.assertIsNone(server.ensure(None, "qwen3.5-4b"))
        self.assertEqual(llamaserver.listeners(server.port), {server.process.pid})

    @unittest.skipUnless(os.name == "nt", "a Windows job")
    def test_its_job_is_let_go_every_time(self):
        """Review P2W: five starts and releases left seven handles open."""
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32")
        count = ctypes.c_ulong()

        def handles():
            kernel32.GetProcessHandleCount(kernel32.GetCurrentProcess(), ctypes.byref(count))
            return count.value
        server = self.server()
        self.assertIsNone(server.ensure(None, "qwen3.5-4b"))
        job = server.job
        self.assertTrue(server.release())
        self.assertIsNone(job.handle)
        before = handles()
        for _ in range(5):
            self.assertIsNone(server.ensure(None, "qwen3.5-4b"))
            self.assertTrue(server.release())
        self.assertLessEqual(handles() - before, 1)

    @unittest.skipUnless(os.name == "nt", "a Windows job")
    def test_it_goes_with_the_hub_however_the_hub_ends(self):
        """A Hub that ended without letting it go left it holding the graphics memory."""
        hub = textwrap.dedent(f"""
            import os, subprocess, sys
            sys.path.insert(0, {str(HERE)!r})
            from s2i_hub.voice.llamaserver import LlamaServer
            run = lambda args, **kw: subprocess.Popen([{PYTHON!r}, {str(self.fake)!r}, *args[1:], "--record", {str(self.record)!r}], **kw)
            server = LlamaServer({str(self.fake)!r}, {str(self.model)!r}, port={self.port}, run=run, list_devices=lambda: "")
            print(server.ensure(None, "qwen3.5-4b"), flush=True)
            os._exit(9)   # ended outright, nothing let go
        """)
        done = subprocess.run([sys.executable, "-c", hub], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.stdout.strip(), "None", done.stderr)
        deadline = time.monotonic() + 10
        answering = True
        while answering and time.monotonic() < deadline:
            try:
                httpx.get(f"http://127.0.0.1:{self.port}/health", timeout=1)
                time.sleep(.2)
            except httpx.HTTPError:
                answering = False
        self.assertFalse(answering, "the server went with it")


class Wiring(unittest.TestCase):
    def test_an_install_runs_its_own_and_a_checkout_lm_studio(self):
        from s2i_hub.hub import Config, Hub
        with tempfile.TemporaryDirectory() as folder:
            own = Hub(Config(Path(folder), llm_server=Path("llama-server.exe"), llm_model_file=Path("m.gguf")))
            self.assertIsInstance(own.llm, LlamaServer)
            self.assertIsInstance(Hub(Config(Path(folder) / "b")).llm, llamaserver.LmStudio)
