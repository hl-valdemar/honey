#!/usr/bin/env python3
"""Verify generated grammar, captures and compiler agreement without changing the checkout."""

import argparse
import filecmp
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import platform
import shlex
import signal
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
HONEY = ROOT.parents[1]


def run(*command, cwd=ROOT, stdout=None):
    command = [str(part) for part in command]
    print(f"+ [{cwd}] {shlex.join(command)}", flush=True)
    process = subprocess.Popen(command, cwd=cwd, stdout=stdout, start_new_session=True)
    try:
        status = process.wait(timeout=300)
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        raise
    if status:
        raise subprocess.CalledProcessError(status, command)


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


def verify_highlights():
    captures = LiteralCaptures()
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as output:
        run("tree-sitter", "highlight", "--html", "--css-classes",
            ROOT / "test/reference/highlights.hon", stdout=output)
        output.seek(0)
        captures.feed(output.read())
    missing = captures.expected.keys() - captures.seen
    if missing:
        raise SystemExit(f"missing highlight literals: {', '.join(sorted(missing))}")
    print("exact literal captures: passed", flush=True)


def verify_generated():
    with tempfile.TemporaryDirectory(prefix="honey-generated-") as temp:
        generated = Path(temp) / "src"
        run("tree-sitter", "generate", "--output", generated)
        for path in sorted(generated.rglob("*")):
            if not path.is_file():
                continue
            relative = Path("src") / path.relative_to(generated)
            tracked = ROOT / relative
            if not tracked.is_file() or not filecmp.cmp(path, tracked, shallow=False):
                raise SystemExit(f"stale generated file: {relative}; run npm run generate")
    print("generated parser and headers: current", flush=True)
    query = ROOT / "queries/highlights.scm"
    adapter = ROOT / "editors/zed/languages/honey/highlights.scm"
    if not filecmp.cmp(query, adapter, shallow=False):
        raise SystemExit(f"editor highlights differ: copy {query} to {adapter}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap", required=True, type=Path,
                        help="Retained Honey compiler with its matching std/ and ffi/ distribution")
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        parser.error("compiler agreement requires Apple Silicon macOS")
    bootstrap = args.bootstrap.resolve()
    if not bootstrap.is_file() or not os.access(bootstrap, os.X_OK):
        parser.error(f"not an executable bootstrap compiler: {bootstrap}")
    for relative in ("std/build/build.hon", "std/mem/mem.hon", "ffi/c/stdio.hon"):
        if not (bootstrap.parent.parent / relative).is_file():
            parser.error(f"bootstrap distribution is missing {relative}")
    expected = json.loads((ROOT / "package.json").read_text())["devDependencies"]["tree-sitter-cli"]
    version = subprocess.check_output(["tree-sitter", "--version"], text=True, timeout=30).split()[1]
    if version != expected:
        parser.error(f"tree-sitter-cli {expected} required, found {version}")

    with tempfile.TemporaryDirectory(prefix="honey-compatibility-") as temp:
        distribution = Path(temp)
        os.environ["TREE_SITTER_LIBDIR"] = str(distribution / "parser-cache")
        verify_generated()
        verify_highlights()
        run("tree-sitter", "test", "--rebuild")
        compiler = distribution / "build/honey"
        compiler.parent.mkdir()
        for name in ("source", "std", "ffi", "programs", "tests"):
            (distribution / name).symlink_to(HONEY / name, target_is_directory=True)
        run(bootstrap, "build", HONEY / "source", "-o", compiler, "--release")
        probe = subprocess.run([str(compiler)], capture_output=True, timeout=300)
        if probe.returncode != 2 or b"usage: honey run <file-or-directory>" not in probe.stderr:
            raise SystemExit("fresh compiler failed its CLI usage probe")
        run(sys.executable, ROOT / "test/verify_reference.py", distribution, "--compiler")
    print("compiler/highlighter compatibility: passed", flush=True)


if __name__ == "__main__":
    main()
