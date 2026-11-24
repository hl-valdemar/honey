#!/usr/bin/env python3
"""Bounded exhaustive checks of real Honey slice construction, not a formal proof."""
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time


COVERED = (
    "source/sema/check/check.hon",
    "source/lower/lower.hon",
    "source/ir/ir.hon",
    "source/interpreter/interpreter.hon",
    "source/llvm/instructions.hon",
)
INDICES = (*range(6), 2**63 - 1, 2**63, 2**64 - 1)
FAMILIES = ("array", "slice", "array_pointer", "string")


def probe(family, bound, selector):
    values = ", ".join(str(81 + i) for i in range(bound))
    if family == "string":
        setup = f'    base :: "{"QRST"[:bound]}"\n'
        base = "base"
    else:
        setup = f"    values [{bound}]u8 :: [{values}]\n"
        if family == "array":
            base = "values"
        elif family == "array_pointer":
            setup += "    base :: &values\n"
            base = "base"
        else:
            setup += "    base :: values[..]\n"
            base = "base"
    return (
        f"probe_{selector} proc(start, end, expected usize) i32 {{\n"
        + setup
        + f"    view :: {base}[start..end]\n"
        + f"    original :: {base}[..]\n"
        + "    if (view.len != expected or view.ptr != original.ptr + start) return 43\n"
        + "    return 42\n}\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[4],
                        help="checkout to build; use a disposable source copy for mutation checks")
    args = parser.parse_args()
    root = args.root.resolve()
    if sys.version_info[:3] != (3, 12, 12):
        parser.error("run with: uv run --no-project --no-config --python 3.12.12 " + str(Path(__file__)))
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        parser.error("requires Apple Silicon macOS and Clang")
    bootstrap = shutil.which("honey") or str(root / "build/honey")
    evidence_root = root / "build/verification/slice-bounds"
    evidence_root.mkdir(parents=True, exist_ok=True)
    evidence = Path(tempfile.mkdtemp(prefix="run-", dir=evidence_root))
    print(f"Evidence: {evidence}", flush=True)
    started = time.monotonic()
    completed = 0

    with tempfile.TemporaryDirectory(prefix="honey-slice-bounds-") as temporary, (evidence / "actions.jsonl").open("w") as actions:
        scratch = Path(temporary)

        def run(label, command):
            command = [str(part) for part in command]
            process = subprocess.Popen(command, cwd=root, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, start_new_session=True)
            try:
                stdout, stderr = process.communicate(timeout=300)
            except BaseException:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.communicate()
                raise
            result = {"label": label, "argv": command, "cwd": str(root),
                      "status": process.returncode, "stdout": stdout.decode("utf-8", "backslashreplace"),
                      "stderr": stderr.decode("utf-8", "backslashreplace")}
            actions.write(json.dumps(result) + "\n")
            actions.flush()
            return result

        def require_build(label, command):
            result = run(label, command)
            if result["status"] != 0:
                raise RuntimeError(f"{label}: {result}; see {evidence}")

        try:
            (evidence / "run.json").write_text(json.dumps({
                "root": str(root), "scratch": str(scratch), "python": sys.version,
                "bootstrap": bootstrap,
                "bootstrap_sha256": hashlib.sha256(Path(bootstrap).read_bytes()).hexdigest(),
                "source_sha256": {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in COVERED},
                "indices": INDICES, "bounds": list(range(5)), "families": FAMILIES,
            }, indent=2) + "\n")
            dist = scratch / "dist"
            compiler = dist / "build/honey"
            compiler.parent.mkdir(parents=True)
            for package in ("std", "ffi"):
                (dist / package).symlink_to(root / package, target_is_directory=True)
            require_build("clang-version", ["clang", "--version"])
            require_build("checkout-build", [bootstrap, "build", root / "source", "-o", compiler, "--release"])
            (evidence / "compiler.sha256").write_text(hashlib.sha256(compiler.read_bytes()).hexdigest() + "\n")

            variants = list(itertools.product(FAMILIES, range(5)))
            procedures = [probe(family, bound, selector) for selector, (family, bound) in enumerate(variants)]
            native_source = evidence / "native.hon"
            native_source.write_text(
                'import "@std/process"\nimport "@ffi/c"\n'
                + "\n".join(procedures)
                + "main proc(init process.Init) i32 {\n"
                + "    if (init.args.values.len != 5) return 2\n"
                + "    selector :: c.strtoull(ptrcast!(init.args.values.ptr[1].ptr), null, 10)\n"
                + "    start :: usize(c.strtoull(ptrcast!(init.args.values.ptr[2].ptr), null, 10))\n"
                + "    end :: usize(c.strtoull(ptrcast!(init.args.values.ptr[3].ptr), null, 10))\n"
                + "    expected :: usize(c.strtoull(ptrcast!(init.args.values.ptr[4].ptr), null, 10))\n"
                + "    match selector {\n"
                + "".join(f"        {i}: return probe_{i}(start, end, expected)\n" for i in range(len(variants)))
                + "        else: return 2\n    }\n}\n"
            )
            executables = {}
            for mode in ("debug", "release"):
                executables[mode] = scratch / mode
                require_build(mode + "-build", [compiler, "build", native_source, "-o", executables[mode], "--" + mode])

            inputs = evidence / "inputs"
            inputs.mkdir()
            cases = list(itertools.product(range(len(variants)), INDICES, INDICES))
            for case_id, (selector, start, end) in enumerate(cases):
                family, bound = variants[selector]
                valid = start <= end <= bound
                length = end - start if start <= end else 0
                source = inputs / f"case-{case_id}.hon"
                source.write_text(procedures[selector] + f"main proc() i32 {{ return probe_{selector}({start}, {end}, {length}) }}\n")
                for engine, command in (
                    ("interpreter", [compiler, "run", source]),
                    ("debug", [executables["debug"], selector, start, end, length]),
                    ("release", [executables["release"], selector, start, end, length]),
                ):
                    result = run(f"case-{case_id}-{engine}", command)
                    accepted = (result["status"] == 42 and result["stdout"] == result["stderr"] == "") if valid else (
                        result["status"] == 1 and result["stdout"] == "" and "slice bounds are invalid" in result["stderr"])
                    if not accepted:
                        finding = {"case": case_id, "family": family, "bound": bound,
                                   "start": start, "end": end, "valid": valid, "engine": engine,
                                   "source": str(source), "result": result}
                        (evidence / "counterexample.json").write_text(json.dumps(finding, indent=2) + "\n")
                        raise RuntimeError(f"counterexample: {finding}; see {evidence}")
                    completed += 1
                if (case_id + 1) % 81 == 0:
                    print(f"Checked {case_id + 1}/{len(cases)} inputs in all three engines", flush=True)
            summary = f"PASS: {len(cases)} inputs; {completed} engine checks; {time.monotonic() - started:.1f}s\n"
            (evidence / "result.txt").write_text(summary)
            print(summary, end="", flush=True)
        except BaseException as error:
            (evidence / "result.txt").write_text(f"FAIL after {completed} engine checks: {error}\n")
            raise
    (evidence / "cleanup.txt").write_text(f"removed {scratch}\n")


if __name__ == "__main__":
    main()
