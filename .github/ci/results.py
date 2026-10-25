"""Collect allowlisted CI outputs; never copy signing keys or SDK directories."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def collect(build, output):
    files = sorted(build.rglob("*.hex"))
    if not files:
        raise ValueError("Build produced no HEX files")
    for path in files:
        target = output / path.relative_to(build)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


def tests(build, output):
    output.mkdir(parents=True, exist_ok=True)
    for path in build.rglob("*"):
        relative = path.relative_to(build)
        if (path.is_file() and path.suffix in (".log", ".xml", ".json")
                and not any(part.startswith(".") for part in relative.parts)):
            target = output / path.relative_to(build)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    report = json.loads((build / "twister.json").read_text())
    suites = report.get("testsuites", [])
    executed = [s for s in suites if s.get("status") == "passed" and s.get("runnable")
                and any(t.get("status") == "passed" for t in s.get("testcases", []))]
    if not executed:
        raise ValueError("No Zephyr suite actually ran and passed")
    if any(s.get("status") in ("failed", "error", "blocked") for s in suites):
        raise ValueError("A Zephyr suite failed")


def manifest(output):
    values = []
    for path in sorted(output.rglob("*")):
        if path.is_file() and path.name != "sha256.json":
            values.append({"path": path.relative_to(output).as_posix(),
                           "bytes": path.stat().st_size,
                           "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    (output / "sha256.json").write_text(json.dumps(values, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("collect", "tests", "manifest"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path, nargs="?")
    args = parser.parse_args()
    if args.command == "manifest":
        manifest(args.source)
    else:
        if args.destination is None:
            parser.error("destination is required")
        {"collect": collect, "tests": tests}[args.command](args.source, args.destination)
