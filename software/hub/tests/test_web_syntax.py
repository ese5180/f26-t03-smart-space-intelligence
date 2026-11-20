"""Every page script parses. Twice on 11/20 one character broke the whole Hub page (an apostrophe left unescaped, an
else left behind), and only a browser showed it. Uses Node's --check: node itself, or the Node inside VS Code (any
Electron app runs as Node with ELECTRON_RUN_AS_NODE). Skipped where there is neither."""
import os
from pathlib import Path
import shutil
import subprocess
import unittest

WEB = Path(__file__).resolve().parents[1] / "web"
VSCODE = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe"


def runtime():
    """The command and environment that run Node, or None."""
    node = os.environ.get("S2I_NODE") or shutil.which("node")
    if node:
        return [node], os.environ
    if VSCODE.is_file():
        return [str(VSCODE)], {**os.environ, "ELECTRON_RUN_AS_NODE": "1"}
    return None


@unittest.skipIf(runtime() is None, "no Node here (nor VS Code to borrow it from)")
class PageScripts(unittest.TestCase):
    def test_every_script_parses(self):
        command, env = runtime()
        scripts = sorted(WEB.rglob("*.js"))
        self.assertTrue(scripts)
        for script in scripts:
            if "vendor" in script.parts:
                continue
            done = subprocess.run([*command, "--check", str(script)], env=env, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(done.returncode, 0, f"{script.relative_to(WEB)}: {done.stderr.strip()[-600:]}")

    def test_a_broken_script_is_caught(self):
        command, env = runtime()
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "bad.js"
            bad.write_text("export const a = 1;\n}\nelse {\n", encoding="utf-8")
            done = subprocess.run([*command, "--check", str(bad)], env=env, capture_output=True, timeout=60)
        self.assertNotEqual(done.returncode, 0)


if __name__ == "__main__":
    unittest.main()
