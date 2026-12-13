#!/usr/bin/env python3
"""Verify generated grammar, captures and compiler agreement without changing the checkout."""

import argparse
import filecmp
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
HONEY = ROOT.parents[1]


def run(evidence, label, *command, cwd=ROOT, expected=0, env=None, echo=True, own_group=True):
    command = [str(part) for part in command]
    record = {"argv": command, "cwd": str(cwd), "expected_status": expected}
    (evidence / (label + ".json")).write_text(json.dumps(record, indent=2) + "\n")
    print(f"+ [{cwd}] {shlex.join(command)}", flush=True)
    environment = (os.environ if env is None else env).copy()
    with (evidence / (label + ".stdout")).open("wb") as stdout, (evidence / (label + ".stderr")).open("wb") as stderr:
        process = subprocess.Popen(command, cwd=cwd, env=environment, stdout=stdout, stderr=stderr, start_new_session=own_group)
        try:
            status = process.wait(timeout=300)
        except BaseException:
            try:
                if own_group:
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.terminate()
                    try:
                        process.wait(timeout=0.5)
                    except subprocess.TimeoutExpired:
                        process.kill()
            except ProcessLookupError:
                pass
            process.wait()
            raise
    record["status"] = status
    (evidence / (label + ".json")).write_text(json.dumps(record, indent=2) + "\n")
    output = (evidence / (label + ".stdout")).read_bytes()
    errors = (evidence / (label + ".stderr")).read_bytes()
    if echo:
        sys.stdout.write(output.decode(errors="replace"))
        sys.stderr.write(errors.decode(errors="replace"))
    if status != expected:
        raise RuntimeError(f"{label}: expected {expected}, got {status}; see {evidence}")
    return output, errors


class LiteralCaptures(HTMLParser):
    def __init__(self):
        super().__init__()
        self.expected = {"123": "number", "1.5": "number", "null": "constant builtin"}
        self.seen = set()
        self.classes = []

    def handle_starttag(self, tag, attributes):
        if tag == "span":
            self.classes.append(dict(attributes).get("class", ""))

    def handle_endtag(self, tag):
        if tag == "span":
            self.classes.pop()

    def handle_data(self, data):
        if data in self.expected:
            actual = self.classes[-1] if self.classes else ""
            expected = self.expected[data]
            if actual != expected:
                raise SystemExit(f"highlight capture for {data!r}: expected {expected}, got {actual}")
            self.seen.add(data)


def verify_highlights(evidence, environment, own_group=True):
    captures = LiteralCaptures()
    output, _ = run(evidence, "highlight", "tree-sitter", "highlight", "--html", "--css-classes",
                    ROOT / "test/reference/highlights.hon", env=environment, echo=False, own_group=own_group)
    captures.feed(output.decode())
    missing = captures.expected.keys() - captures.seen
    if missing:
        raise SystemExit(f"missing highlight literals: {', '.join(sorted(missing))}")
    print("exact literal captures: passed", flush=True)


def verify_generated(evidence, environment, generated=None, own_group=True):
    with tempfile.TemporaryDirectory(prefix="honey-generated-") as temp:
        if generated is None:
            generated = Path(temp) / "src"
            run(evidence, "generate", "tree-sitter", "generate", "--output", generated, env=environment, own_group=own_group)
        expected = {path.relative_to(ROOT / "src") for path in (ROOT / "src").rglob("*") if path.is_file()}
        actual = {path.relative_to(generated) for path in generated.rglob("*") if path.is_file()}
        for relative in sorted(expected | actual):
            tracked = ROOT / "src" / relative
            produced = generated / relative
            if not tracked.is_file() or not produced.is_file() or not filecmp.cmp(produced, tracked, shallow=False):
                raise SystemExit(f"stale generated file: src/{relative}; run npm run generate")
    print("generated parser and headers: current", flush=True)
    query = ROOT / "queries/highlights.scm"
    adapter = ROOT / "editors/zed/languages/honey/highlights.scm"
    if not filecmp.cmp(query, adapter, shallow=False):
        raise SystemExit(f"editor highlights differ: copy {query} to {adapter}")


def interrupted(signal_number, _frame):
    raise SystemExit(128 + signal_number)


def main():
    signal.signal(signal.SIGTERM, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    compiler_input = parser.add_mutually_exclusive_group(required=True)
    compiler_input.add_argument("--bootstrap", type=Path,
                                help="Retained Honey compiler with its matching std/ and ffi/ distribution")
    compiler_input.add_argument("--compiler", type=Path, help="Compiler artifact built by the current Honey build graph")
    parser.add_argument("--generated", type=Path, help="Fresh parser output supplied by the Honey build graph")
    parser.add_argument("--inherited-process-group", action="store_true", help="Keep descendants in the invoking build tool's managed process group")
    args = parser.parse_args()
    own_group = not args.inherited_process_group
    if args.generated and not args.compiler:
        parser.error("--generated requires --compiler")
    evidence_root = HONEY / "build/verification/tree-sitter-honey"
    evidence_root.mkdir(parents=True, exist_ok=True)
    evidence = Path(tempfile.mkdtemp(prefix="compatibility-", dir=evidence_root))
    distribution = Path(tempfile.mkdtemp(prefix="honey-compatibility-", dir="/tmp"))
    try:
        print(f"Evidence: {evidence}", flush=True)
        print(f"Scratch: {distribution}", flush=True)
        (evidence / "run.json").write_text(json.dumps({
            "root": str(HONEY), "scratch": str(distribution), "platform": platform.platform(),
        }, indent=2) + "\n")
        if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
            parser.error("compiler agreement requires Apple Silicon macOS")
        executable = (args.bootstrap or args.compiler).resolve()
        if not executable.is_file() or not os.access(executable, os.X_OK):
            parser.error(f"not an executable compiler: {executable}")
        for relative in ("std/build/build.hon", "std/mem/mem.hon", "ffi/c/stdio.hon"):
            if not (executable.parent.parent / relative).is_file():
                parser.error(f"compiler distribution is missing {relative}")
        expected = json.loads((ROOT / "package.json").read_text())["devDependencies"]["tree-sitter-cli"]
        output, _ = run(evidence, "tree-sitter-version", "tree-sitter", "--version", echo=False, own_group=own_group)
        version = output.decode().split()[1]
        if version != expected:
            parser.error(f"tree-sitter-cli {expected} required, found {version}")
        environment = dict(os.environ, TREE_SITTER_LIBDIR=str(distribution / "parser-cache"))
        verify_generated(evidence, environment, args.generated.resolve() if args.generated else None, own_group=own_group)
        verify_highlights(evidence, environment, own_group=own_group)
        run(evidence, "corpus", "tree-sitter", "test", "--rebuild", env=environment, own_group=own_group)
        compiler = distribution / "build/honey"
        compiler.parent.mkdir()
        if args.compiler:
            compiler.symlink_to(executable)
            for name in ("std", "ffi"):
                (distribution / name).symlink_to(HONEY / name, target_is_directory=True)
        else:
            snapshot = distribution / "bootstrap-input"
            for name in ("source", "std", "ffi"):
                shutil.copytree(HONEY / name, snapshot / name)
            (snapshot / "build.hon").write_text("")
            stage1 = distribution / "build/honey-stage1"
            for name in ("std", "ffi"):
                (distribution / name).symlink_to(snapshot / name, target_is_directory=True)
            run(evidence, "launch-stage1", executable, "build", snapshot / "source", "-o", stage1, cwd=snapshot, own_group=own_group)
            run(evidence, "launch-build", stage1, "build", "--project", HONEY, "--artifact", "honey", "-o", compiler, "--release", own_group=own_group)
            stage1.unlink()
        for name in ("source", "programs", "tests"):
            (distribution / name).symlink_to(HONEY / name, target_is_directory=True)
        (evidence / "compiler.sha256").write_text(hashlib.sha256(compiler.read_bytes()).hexdigest() + "\n")
        _, usage = run(evidence, "doctor", compiler, expected=2, echo=False, own_group=own_group)
        if b"usage: honey build" not in usage or b"--source NAME" not in usage:
            raise RuntimeError("fresh compiler failed its CLI usage probe")
        run(evidence, "reference", sys.executable, ROOT / "test/verify_reference.py", distribution, "--compiler", env=environment, own_group=own_group)
        (evidence / "result.txt").write_text("PASS: compiler/highlighter compatibility\n")
        print("compiler/highlighter compatibility: passed", flush=True)
    except BaseException as error:
        (evidence / "result.txt").write_text(f"FAIL: {type(error).__name__}: {error}\n")
        raise
    finally:
        shutil.rmtree(distribution)
        (evidence / "cleanup.txt").write_text(f"removed {distribution}\nevidence retained at {evidence}\n")
        print(f"CLEAN: {distribution}; evidence retained at {evidence}", flush=True)


if __name__ == "__main__":
    main()
