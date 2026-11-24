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

    def server(self, listing=LISTING, fail=False, fail_on_device=False, port="fixed"):
        def run(args, **kw):
            extra = ["--record", str(self.record)] + (["--fail"] if fail else []) + (["--fail-on-device"] if fail_on_device else [])
            return subprocess.Popen([sys.executable, str(self.fake), *args[1:], *extra], **kw)
        made = LlamaServer(self.fake, self.model, port=self.port if port == "fixed" else port, run=run, list_devices=lambda: listing)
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
            run = lambda args, **kw: subprocess.Popen([sys.executable, {str(self.fake)!r}, *args[1:], "--record", {str(self.record)!r}], **kw)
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
