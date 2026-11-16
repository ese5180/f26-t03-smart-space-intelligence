"""Test CI failure handling with stub tools, not firmware or radio hardware."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

CI = Path(__file__).resolve().parents[1]
SOURCE = CI.parents[1]
spec = importlib.util.spec_from_file_location("ci_results", CI / "results.py")
results = importlib.util.module_from_spec(spec)
spec.loader.exec_module(results)

# These deliberately fake only SDK commands. The actual run.sh, collector,
# shell exit handling, and the monitor's Python tests execute unchanged.
STUB = r'''
import json, os
from pathlib import Path
import sys
a=sys.argv[1:]
tool=Path(sys.argv[0]).name
if tool=='python3':
    if a[:2]==['-m','pip']: sys.exit(0)
    if a and a[0].endswith('imgtool.py'):
        if 'keygen' in a: Path(a[a.index('-k')+1]).write_text('CI TEST KEY')
        sys.exit(0)
    if a and a[0].endswith('scripts/twister'):
        out=Path(a[a.index('--outdir')+1]); out.mkdir(parents=True)
        bad=os.environ.get('STUB_ZTEST_FAIL')=='1'
        (out/'twister.json').write_text(json.dumps({'testsuites':[{'status':'failed' if bad else 'passed',
            'runnable':True,'testcases':[{'status':'failed' if bad else 'passed'}]}]}))
        (out/'handler.log').write_text('Stub runner: tests orchestration only')
        sys.exit(1 if bad else 0)
    os.execv(REAL_PYTHON,[REAL_PYTHON,*a])
if tool in ('cmake','ninja'): sys.exit(0)
if a and a[0]=='init':
    for name in ('nrf','zephyr'): Path(name).mkdir()
if a and a[0]=='manifest': print('manifest: {projects: []}')
if a and a[0]=='build':
    source=Path(a[a.index('-s')+1]); out=Path(a[a.index('-d')+1])
    if os.environ.get('STUB_BUILD_FAIL')==source.name: sys.exit(42)
    paths=(['zephyr/zephyr.hex'] if source.name in ('radar_node','light_node') else
        ['gateway/zephyr/zephyr.signed.hex','gateway/zephyr/zephyr.signed.bin',
         'mcuboot/zephyr/zephyr.hex','hci_ipc/zephyr/zephyr.hex'])
    for name in [*paths,'never-upload.pem','CMakeCache.txt']:
        p=out/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_text('stub')
'''


class ResultTests(unittest.TestCase):
    def test_no_hex_fails_and_keys_are_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build, out = root / "build", root / "out"
            build.mkdir()
            (build / "signing.pem").write_text("PRIVATE TEST KEY")
            with self.assertRaises(ValueError):
                results.collect(build, out)
            (build / "zephyr.hex").write_text(":00000001FF")
            results.collect(build, out)
            self.assertEqual([p.name for p in out.iterdir()], ["zephyr.hex"])

    def test_zero_or_failed_suites_fail_and_logs_survive(self):
        for status, runnable in (("skipped", True), ("failed", True), ("passed", False), ("passed", True)):
            with self.subTest(status=status, runnable=runnable), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                build, out = root / "build", root / "out"
                build.mkdir()
                suite = {"status": status, "runnable": runnable, "testcases": [{"status": status}]}
                (build / "twister.json").write_text(json.dumps({"testsuites": [suite]}))
                (build / "handler.log").write_text("runner log")
                (build / ".config-trace.json").write_text('{"internal": true}')
                (build / ".cache").mkdir()
                (build / ".cache/internal.json").write_text('{"internal": true}')
                if status == "passed" and runnable:
                    results.tests(build, out)
                else:
                    with self.assertRaises(ValueError):
                        results.tests(build, out)
                self.assertTrue((out / "handler.log").is_file())
                self.assertFalse((out / ".config-trace.json").exists())
                self.assertFalse((out / ".cache/internal.json").exists())


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("bash"), "Linux Bash required")
class OrchestrationTests(unittest.TestCase):
    def run_pipeline(self, root, **extra):
        tools = root / "bin"
        tools.mkdir()
        for name in ("python3", "west", "cmake", "ninja"):
            script = tools / name
            script.write_text(f"#!{sys.executable}\nREAL_PYTHON={sys.executable!r}\n" + STUB)
            script.chmod(0o755)
        sdk = root / "sdk-toolchain"
        sdk.mkdir()
        (sdk / "sdk_version").write_text("stub-1.0.1")
        env = {**os.environ, "PATH": str(tools) + os.pathsep + os.environ["PATH"],
               "CI_SOURCE": str(SOURCE), "CI_WORK": str(root / "work"),
               "ZEPHYR_SDK_INSTALL_DIR": str(sdk), "PYTHONDONTWRITEBYTECODE": "1", **extra}
        process = subprocess.run(["bash", str(CI / "run.sh")], env=env,
                                 capture_output=True, text=True, timeout=45)
        return process, root / "work/artifacts"

    def test_build_failure_stays_failed_and_other_stages_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            p, out = self.run_pipeline(Path(tmp), STUB_BUILD_FAIL="gateway")
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            summary = (out / "summary.md").read_text()
            self.assertIn("gateway | Failed (42)", summary)
            self.assertIn("radar_node | Passed", summary)
            self.assertIn("light_node | Passed", summary)
            self.assertIn("zephyr-unit-tests | Passed", summary)
            self.assertIn("python-unit-tests | Passed", summary)
            self.assertFalse((out / "firmware/gateway").exists())
            self.assertTrue((out / "tests/zephyr/handler.log").exists())

    def test_test_failure_preserves_hex_and_failure_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            p, out = self.run_pipeline(Path(tmp), STUB_ZTEST_FAIL="1")
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            self.assertTrue(list((out / "firmware").rglob("*.hex")))
            self.assertFalse(list(out.rglob("*.pem")))
            self.assertTrue((out / "tests/zephyr/twister.json").exists())
            self.assertTrue((out / "sha256.json").exists())


if __name__ == "__main__":
    unittest.main()
