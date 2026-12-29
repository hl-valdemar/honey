#!/usr/bin/env python3
"""Build a private checkout compiler and run selected Honey regression files."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--stage2", action="store_true")
    parser.add_argument("--timeout", type=int, default=300, help="seconds per command (default: 300)")
    parser.add_argument("tests", nargs="+")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    root = args.root.resolve()
    bootstrap = args.bootstrap.resolve(strict=True)
    for relative in ("std/mem/mem.hon", "ffi/c/stdio.hon"):
        if not (bootstrap.parent.parent / relative).is_file():
            parser.error(f"bootstrap distribution is missing {relative}")
    for test in args.tests:
        if Path(test).is_absolute():
            parser.error(f"test must be checkout-relative: {test}")
        candidate = (root / test).resolve(strict=True)
        if not candidate.is_relative_to(root):
            parser.error(f"test is outside the checkout: {test}")
    evidence_root = root / "build/verification/design"
    evidence_root.mkdir(parents=True, exist_ok=True)
    evidence = Path(tempfile.mkdtemp(prefix="run-", dir=evidence_root))
    snapshot = evidence / "checkout"
    snapshot.mkdir()
    for package in ("source", "std", "ffi", "tests", "programs"):
        shutil.copytree(root / package, snapshot / package)
    helper = Path("tooling/tree-sitter-honey/test/verify_ci.py")
    (snapshot / helper).parent.mkdir(parents=True)
    shutil.copy2(root / helper, snapshot / helper)
    (snapshot / "build.hon").write_text("")
    (snapshot / "build").mkdir()
    compiler = snapshot / "build/honey"
    records = []

    def run(label, command):
        command = [str(part) for part in command]
        print(f"{label}: {' '.join(command)}", flush=True)
        record = {"label": label, "argv": command, "cwd": str(snapshot), "timeout_seconds": args.timeout}
        records.append(record)
        try:
            with (evidence / f"{label}.stdout").open("wb") as stdout, (evidence / f"{label}.stderr").open("wb") as stderr:
                process = subprocess.Popen(command, cwd=snapshot, stdout=stdout, stderr=stderr, start_new_session=True)
                try:
                    status = process.wait(timeout=args.timeout)
                except BaseException:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()
                    raise
            record["status"] = status
            if status:
                raise RuntimeError(f"{label} exited {status}; see {evidence / (label + '.stderr')}")
        finally:
            (evidence / "commands.json").write_text(json.dumps(records, indent=2) + "\n")

    print(f"Evidence: {evidence}", flush=True)
    try:
        run("compiler-stage1", [bootstrap, "build", snapshot / "source", "-o", compiler, "--release"])
        if args.stage2:
            stage2 = snapshot / "build/honey-stage2"
            run("compiler-stage2", [compiler, "build", snapshot / "source", "-o", stage2, "--release"])
            compiler.replace(snapshot / "build/honey-stage1")
            stage2.replace(compiler)
        (evidence / "compiler.sha256").write_text(hashlib.sha256(compiler.read_bytes()).hexdigest() + "\n")
        for index, test in enumerate(args.tests):
            run(f"test-{index}", [compiler, "test", snapshot / test])
        (evidence / "result.txt").write_text("PASS\n")
        print(f"PASS: {', '.join(args.tests)}", flush=True)
    except BaseException as error:
        (evidence / "result.txt").write_text(f"FAIL: {error}\n")
        raise


if __name__ == "__main__":
    main()
