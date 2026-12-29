#!/usr/bin/env python3
"""Assemble a Honey distribution and accept it from the eventual installed location.

Capture version 1 uses absolute paths into its invocation's private `view/`.
`cwd` is the original working directory, projected into the view when it is in
the project. External working directories, native tools, and SDKs stay external.
Literal flags are replayed as argv, not scanned for undeclared input paths.
Each command relocates the view before changing markers or configuration.
"""

import argparse
import filecmp
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Capture:
    name: str
    root: Path
    source: Path
    discovery_root: Path
    cwd: Path
    target: str
    compiler: Path
    arguments: list

    @classmethod
    def read(cls, directory):
        data = json.loads((directory / "capture.json").read_text(encoding="utf-8"))
        if data["version"] != 1:
            raise ValueError(f"unsupported capture version: {data['version']!r}")
        view = directory / "view"
        roots = [Path(data[key]) for key in ("root", "source", "discovery_root")]
        for path in roots:
            path.relative_to(view)
        cwd = Path(data["cwd"])
        compiler = Path(data["compiler"])
        if not cwd.is_absolute() or not compiler.is_absolute():
            raise ValueError("capture cwd and compiler must be absolute")
        if not data["target"].startswith("arm64-apple-macosx"):
            raise ValueError(f"unsupported compiler target: {data['target']!r}")
        return cls(data["name"], *roots, cwd, data["target"], compiler, data["arguments"])

    def materialize(self, source_view, workspace):
        private_view = workspace / "view"
        shutil.copytree(source_view, private_view, symlinks=True)

        def relocate(path):
            try:
                return private_view / path.relative_to(source_view)
            except ValueError:
                return path  # External cwd, compiler, and SDK paths do not move.

        for directory, subdirectories, files in os.walk(private_view):
            for name in subdirectories + files:
                link = Path(directory) / name
                if link.is_symlink():
                    target = Path(os.readlink(link))
                    moved = relocate(target)
                    if target.is_absolute() and target == moved:
                        raise ValueError(f"capture alias escapes its view: {link} -> {target}")
                    if target != moved:
                        link.unlink()
                        link.symlink_to(moved)
        return Capture(
            self.name, relocate(self.root), relocate(self.source),
            relocate(self.discovery_root), relocate(self.cwd), self.target, relocate(self.compiler),
            [str(relocate(Path(arg))) if arg.startswith(str(source_view) + "/") else arg
             for arg in self.arguments],
        )


def run(label, *argv, cwd, stdout=None, silent=False):
    result = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE if silent else stdout)
    if result.returncode:
        raise ValueError(f"{label} exited with status {result.returncode}: {argv!r}")
    if silent and result.stdout:
        raise ValueError(f"{label} unexpectedly wrote to stdout: {result.stdout!r}")


def require_libraries(root):
    for relative in ("std/build/build.hon", "std/mem/mem.hon", "ffi/c/stdio.hon"):
        if not (root / relative).is_file():
            raise ValueError(f"distribution is missing {relative}: {root}")


def require_executable(path):
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError(f"expected an executable file: {path}")
    return path


@contextmanager
def compatible_markers(capture):
    """Keep old root discovery from treating a nested marker as a project config."""
    entry = capture.source
    directory = entry if entry.is_dir() else entry.parent
    directory.relative_to(capture.discovery_root)
    renamed = []
    discovery = capture.discovery_root / "build.hon"
    if discovery.is_symlink():
        discovery.unlink()
    discovery.write_bytes(b"")
    try:
        while directory != capture.discovery_root:
            for name in ("build.hon", "build.bro"):
                marker = directory / name
                if not marker.exists() and not marker.is_symlink():
                    continue
                with tempfile.NamedTemporaryFile(
                    dir=directory, prefix=".honey-stage1-build.", suffix=".hon", delete=False,
                ) as temporary:
                    moved = Path(temporary.name)
                marker.replace(moved)
                renamed.append((moved, marker))
                if entry == marker:
                    entry = moved
            directory = directory.parent
        yield entry
    finally:
        for moved, marker in reversed(renamed):
            moved.replace(marker)


def honey_literal(value):
    # Honey strings accept byte escapes rather than JSON's Unicode escapes.
    return '"' + "".join(
        "\\" + byte if byte in '\\"' else f"\\x{ord(byte):02x}" if ord(byte) < 32 or ord(byte) == 127 else byte
        for byte in str(value)
    ) + '"'


def write_configuration(capture):
    target = capture.target[len("arm64-apple-macosx"):]
    source_kind = "tree" if capture.source.is_dir() else "file"
    flags = ", ".join(map(honey_literal, capture.arguments))
    (capture.root / "build.hon").write_text(
        f'''import "@std/build"
configure proc(b @mut build.Context) void ! build.Error {{
    try build.project(b, {{
        target = {{ macos_deployment_target = {honey_literal(target)} }},
        tools = {{ clang = build.external({honey_literal(capture.compiler)}) }},
    }})
    src :: try build.source(b, {{
        name = "install-source", root = build.{source_kind}({honey_literal(capture.source)}),
        native = {{ flags = &[{flags}] }},
    }})
    _ = try build.executable(b, {{ name = {honey_literal(capture.name)}, default = true, source = src }})
    _ = try build.test_suite(b, {{ name = "install-source", source = src }})
}}
''', encoding="utf-8",
    )


def assemble(directory, retained, output, mode):
    retained = retained.resolve(strict=True)
    expected_pin = os.environ.get("HONEY_VERIFY_BOOTSTRAP_PIN")
    if expected_pin:
        expected_root = Path(expected_pin).resolve(strict=True)
        if retained != expected_root:
            raise ValueError(f"bootstrap pin mismatch: recipe uses {retained}; verifier requires {expected_root}")
    pin = (retained / "bin/honey").resolve(strict=True)
    if retained not in pin.parents:
        raise ValueError(f"retained executable escapes its distribution: {pin}")
    require_executable(pin)
    require_libraries(retained)
    capture = Capture.read(directory)
    require_libraries(capture.root)
    with tempfile.TemporaryDirectory(prefix="honey-assemble-", dir="/tmp") as scratch:
        workspace = Path(scratch)
        frozen = capture.materialize(directory / "view", workspace)
        stage1 = workspace / "honey-stage1"
        llvm = workspace / "stage1.ll"
        with compatible_markers(frozen) as entry, llvm.open("xb") as output_ir:
            run("retained compiler LLVM emission", pin, "emit-llvm", entry, cwd=workspace, stdout=output_ir)
        optimization = "-O2" if mode == "--release" else "-O0"
        run("stage-1 native compilation", frozen.compiler, "-target", frozen.target, optimization, llvm,
            *frozen.arguments, "-o", stage1, cwd=frozen.cwd)
        require_executable(stage1)
        write_configuration(frozen)
        (output / "bin").mkdir()
        candidate = output / "bin/honey"
        print(f"Building stage 2 in {output}", flush=True)
        run("stage-2 build", stage1, "build", "--project", frozen.root, "--artifact", frozen.name,
            "-o", candidate, mode, cwd=frozen.cwd)
        require_executable(candidate)
        for library in ("std", "ffi"):
            shutil.copytree(capture.root / library, output / library)


def compare_library(expected, actual):
    names = {path.name for path in expected.iterdir()}
    if actual.is_symlink() or not actual.is_dir() or names != {path.name for path in actual.iterdir()}:
        raise ValueError(f"library entries differ from {expected}: {actual}")
    for name in names:
        source, staged = expected / name, actual / name
        if source.is_dir():
            compare_library(source, staged)
        elif staged.is_symlink() or not staged.is_file() or not filecmp.cmp(source, staged, shallow=False):
            raise ValueError(f"library file differs from {source}: {staged}")


def accept(staged, directory, workspace, mode):
    candidate = require_executable(staged / "bin/honey")
    require_libraries(staged)
    capture = Capture.read(directory)
    for library in ("std", "ffi"):
        compare_library(capture.root / library, staged / library)
    frozen = capture.materialize(directory / "view", workspace)
    write_configuration(frozen)
    run("candidate source tests", candidate, "test", "--project", frozen.root,
        "--check", "install-source", mode, cwd=frozen.cwd)
    smoke = workspace / "smoke"
    run("standalone project creation", candidate, "new", smoke, cwd=workspace)
    for library in ("std", "ffi/c"):
        compare_library(staged / library, smoke / library)
    run("standalone project build", candidate, "build", smoke, mode, cwd=workspace)
    run("standalone native execution", smoke / "build/app", cwd=workspace, silent=True)
    run("standalone interpreted execution", candidate, "run", smoke / "source", cwd=workspace, silent=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command, paths in (
        ("assemble", ("capture", "retained", "output")),
        ("accept", ("staged", "capture", "workspace")),
    ):
        # Honey passes the effective mode as its normal CLI option token.
        action = commands.add_parser(command)
        for name in paths:
            action.add_argument(name, type=Path)
        mode = action.add_mutually_exclusive_group(required=True)
        mode.add_argument("--debug", dest="mode", action="store_const", const="--debug")
        mode.add_argument("--release", dest="mode", action="store_const", const="--release")
    args = parser.parse_args()
    try:
        directory = args.capture.resolve(strict=True)
        if args.command == "assemble":
            assemble(directory, args.retained, args.output.resolve(strict=True), args.mode)
        else:
            accept(args.staged.resolve(strict=True), directory, args.workspace.resolve(strict=True), args.mode)
    except (OSError, ValueError, KeyError) as error:
        print(f"compiler distribution {args.command}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
