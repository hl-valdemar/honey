#!/usr/bin/env python3
"""Build and drive Honey's public CLI with disposable projects and retained proof."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import tempfile


def require_silent(stdout, stderr):
    if stdout or stderr:
        raise RuntimeError(f"expected empty stdout and stderr, got {stdout!r}, {stderr!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("feature", choices=("execution", "native", "projects", "tests", "bindings"))
    args = parser.parse_args()
    if not __debug__:
        parser.error("verification requires assertions; rerun without Python -O or PYTHONOPTIMIZE")
    root = Path(__file__).resolve().parents[4]
    evidence_root = root / "build/verification/honey"
    evidence_root.mkdir(parents=True, exist_ok=True)
    evidence = Path(tempfile.mkdtemp(prefix=args.feature + "-", dir=evidence_root))

    def run(label, expected, *command, cwd=root):
        command = [str(part) for part in command]
        record = {"argv": command, "cwd": str(cwd), "expected_status": expected}
        (evidence / (label + ".json")).write_text(json.dumps(record, indent=2) + "\n")
        print(f"{label}: {command}", flush=True)
        with (evidence / (label + ".stdout")).open("wb") as stdout, (evidence / (label + ".stderr")).open("wb") as stderr:
            process = subprocess.Popen(command, cwd=cwd, stdout=stdout, stderr=stderr, start_new_session=True)
            try:
                status = process.wait(timeout=300)
            except BaseException:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
                raise
        record["status"] = status
        (evidence / (label + ".json")).write_text(json.dumps(record, indent=2) + "\n")
        if status != expected:
            raise RuntimeError(f"{label}: expected {expected}, got {status}; see {evidence}")
        return (evidence / (label + ".stdout")).read_bytes(), (evidence / (label + ".stderr")).read_bytes()

    def save(path, name):
        shutil.copy2(path, evidence / name)

    scratch = Path(tempfile.mkdtemp(prefix="honey-verify-", dir="/tmp"))

    try:
        print(f"Evidence: {evidence}", flush=True)
        print(f"Scratch: {scratch}", flush=True)
        (evidence / "run.json").write_text(json.dumps({
            "feature": args.feature, "root": str(root), "scratch": str(scratch),
            "platform": platform.platform(),
        }, indent=2) + "\n")
        if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
            raise RuntimeError("Honey native verification requires Apple Silicon macOS")
        bootstrap = Path(shutil.which("honey") or root / "build/honey").resolve()
        if not bootstrap.is_file() or not os.access(bootstrap, os.X_OK):
            raise RuntimeError(f"not an executable bootstrap compiler: {bootstrap}")
        for relative in ("std/build/build.hon", "std/mem/mem.hon", "ffi/c/stdio.hon"):
            if not (bootstrap.parent.parent / relative).is_file():
                raise RuntimeError(f"bootstrap distribution is missing {relative}")
        # A source symlink would rediscover the checkout's new build.hon in the old pin.
        snapshot = scratch / "bootstrap-input"
        for package in ("source", "std", "ffi"):
            shutil.copytree(root / package, snapshot / package)
        (snapshot / "build.hon").write_text("")
        dist = scratch / "dist"
        compiler = dist / "build/honey"
        stage1 = dist / "build/honey-stage1"
        compiler.parent.mkdir(parents=True)
        for package in ("std", "ffi"):
            (dist / package).symlink_to(snapshot / package, target_is_directory=True)
        run("launch-stage1", 0, bootstrap, "build", snapshot / "source", "-o", stage1, cwd=snapshot)
        run("launch-build", 0, stage1, "build", "--project", root, "--artifact", "honey", "-o", compiler, "--release")
        stage1.unlink()
        digest = hashlib.sha256(compiler.read_bytes()).hexdigest()
        (evidence / "compiler.sha256").write_text(digest + "\n")

        _, usage = run("doctor", 2, compiler)
        assert b"usage: honey build" in usage and b"--source NAME" in usage, usage
        assert os.access(compiler, os.X_OK)
        assert hashlib.sha256(compiler.read_bytes()).hexdigest() == digest
        for relative in ("std/build/build.hon", "std/mem/mem.hon", "ffi/c/stdio.hon"):
            assert (dist / relative).is_file(), relative
        run("doctor-clang", 0, "clang", "--version")
        print("READY: isolated checkout compiler and matching templates", flush=True)

        if args.feature in ("execution", "native"):
            package = scratch / "program"
            package.mkdir()
            source = package / "main.hon"
            shutil.copy2(root / "programs/factorial.hon", source)
            save(source, "input.hon")
            if args.feature == "execution":
                for label, entry in (("file", source), ("directory", package)):
                    stdout, stderr = run("execution-" + label, 120, compiler, "run", entry)
                    require_silent(stdout, stderr)
                argument_project = scratch / "argument project"
                run("execution-project-new", 0, compiler, "new", argument_project)
                source = argument_project / "source/main.hon"
                package = source.parent
                source.write_text(
                    'import "@std/process"\nimport "@std/mem"\n'
                    'main proc(init process.Init) i32 {\n'
                    '    if (init.args.len != 6) return 80\n'
                    '    if (!mem.eql(u8, init.args[0], init.args[1])) return 81\n'
                    '    if (!mem.eql(u8, init.args[2], "a b")) return 82\n'
                    '    if (init.args[3].len != 0) return 83\n'
                    '    if (!mem.eql(u8, init.args[4], "héllø 世界")) return 84\n'
                    '    if (!mem.eql(u8, init.args[5], "--release")) return 85\n'
                    '    for init.args |argument| {\n'
                    '        if (argument.ptr[argument.len] != 0) return 86\n'
                    '    }\n'
                    '    return 23\n}\n'
                )
                save(source, "arguments.hon")
                for label, entry in (("file", source), ("directory", package)):
                    stdout, stderr = run("execution-arguments-" + label, 23, compiler, "run",
                                         entry, entry, "a b", "", "héllø 世界", "--release")
                    require_silent(stdout, stderr)
                    stdout, stderr = run("execution-no-arguments-" + label, 80, compiler, "run", entry)
                    require_silent(stdout, stderr)
                for mode in ("--debug", "--release"):
                    stdout, stderr = run("execution-named-" + mode[2:], 23, compiler, "run", mode,
                                         "--project", argument_project, "--source", "app", "--",
                                         package, "a b", "", "héllø 世界", "--release")
                    require_silent(stdout, stderr)
            else:
                for entry_label, entry in (("file", source), ("directory", package)):
                    for mode in ("--debug", "--release"):
                        label = "native-" + entry_label + "-" + mode[2:]
                        executable = scratch / label
                        run(label + "-build", 0, compiler, "build", entry, "-o", executable, mode)
                        stdout, stderr = run(label + "-run", 120, executable)
                        require_silent(stdout, stderr)
                        run(label + "-metadata", 0, "file", executable)
                for label, entry in (("file", source), ("directory", package)):
                    run("native-ir-" + label, 0, compiler, "emit-llvm", entry)
                    executable = scratch / ("from-ir-" + label)
                    run("native-ir-" + label + "-link", 0, "clang", "-target", "arm64-apple-macosx11.0.0", "-x", "ir", evidence / ("native-ir-" + label + ".stdout"), "-o", executable)
                    stdout, stderr = run("native-ir-" + label + "-run", 120, executable)
                    require_silent(stdout, stderr)

        if args.feature in ("projects", "tests", "bindings"):
            project = scratch / "hello honey"
            run("project-new", 0, compiler, "new", project, cwd=scratch)
            for relative in ("source/main.hon", "build.hon", ".honey-origin", "std/mem/mem.hon", "ffi/c/stdio.hon"):
                assert (project / relative).is_file(), relative
            save(project / "build.hon", "project-build.hon")
            save(project / ".honey-origin", "project-origin.txt")

            if args.feature == "projects":
                run("project-fresh-build", 0, compiler, "build", project)
                stdout, stderr = run("project-fresh-run", 0, project / "build/app")
                require_silent(stdout, stderr)
                source = project / "source/main.hon"
                source.write_text("main proc() i32 { return 42 }\n")
                local = project / "std/local-edit.hon"
                local.write_text("# verification local edit\n")
                before = {path: path.read_bytes() for path in (source, local, project / "build.hon", project / ".honey-origin")}
                run("project-init", 0, compiler, "init", cwd=project)
                nested = project / "nested/working directory"
                nested.mkdir(parents=True)
                for label, command, cwd in (
                    ("explicit-debug", ("build", project, "--debug"), root),
                    ("implicit-release", ("build", "--release"), nested),
                ):
                    run("project-" + label, 0, compiler, *command, cwd=cwd)
                    run("project-" + label + "-run", 42, project / "build/app")
                assert all(path.read_bytes() == content for path, content in before.items())
                save(source, "project-main.hon")
                save(local, "project-local-edit.hon")
                (evidence / "project-preservation.txt").write_text("init and builds preserved source, config, provenance, and local std edit\n")

            elif args.feature == "tests":
                checks = project / "source/checks.test.hon"
                passing = 'import "@std/testing"\nanswer test { try testing.expect_equal(19 + 23, 42) }\n'
                checks.write_text(passing)
                save(checks, "passing.test.hon")
                nested = project / "nested"
                nested.mkdir()
                for label, command, cwd in (
                    ("file", ("test", checks), root),
                    ("directory", ("test", project / "source"), root),
                    ("configured", ("test",), nested),
                    ("named-debug", ("test", "--check", "unit", "--project", project, "--debug"), root),
                    ("named-release", ("test", "--release", "--project", project, "--check", "unit"), nested),
                ):
                    _, stderr = run("tests-" + label, 0, compiler, *command, cwd=cwd)
                    assert b"1 passed, 0 failed\n" in stderr, stderr
                checks.write_text('import "@std/testing"\nanswer test { try testing.expect(false) }\n')
                save(checks, "failing.test.hon")
                _, stderr = run("tests-failure", 1, compiler, "test", checks)
                assert b"0 passed, 1 failed\n" in stderr, stderr

            else:
                header = root / "tests/cimport/fixtures/bindings.h"
                save(header, "bindings-input.h")
                command = (compiler, "translate-c", "my-lib_2", "--project", project, "--header", header, "--symbol", "ANSWER")
                run("bindings-selected", 0, *command)
                generated = project / "ffi/my-lib_2/bindings.hon"
                recipe = project / "ffi/my-lib_2/.honey-cimport"
                original = generated.read_bytes()
                original_recipe = recipe.read_bytes()
                save(generated, "bindings-selected.hon")
                save(recipe, "bindings-recipe.txt")
                run("bindings-regenerate", 0, *command)
                assert generated.read_bytes() == original and recipe.read_bytes() == original_recipe
                source = project / "source/main.hon"
                source.write_text('import "@ffi/my-lib_2"\nmain proc() i32 { return my_lib_2.ANSWER }\n')
                save(source, "bindings-consumer.hon")
                run("bindings-consumer-build", 0, compiler, "build", project)
                run("bindings-consumer-run", 42, project / "build/app")
                run("bindings-all", 0, compiler, "translate-c", "all_bindings", "--project", project, "--header", header, "--all")
                save(project / "ffi/all_bindings/bindings.hon", "bindings-all.hon")
                generated.write_bytes(original + b"\n# verification local edit\n")
                edited = generated.read_bytes()
                _, stderr = run("bindings-refuse-edit", 1, *command)
                assert b"refusing to overwrite" in stderr and generated.read_bytes() == edited, stderr
                save(generated, "bindings-preserved-edit.hon")

        (evidence / "result.txt").write_text(f"PASS: {args.feature}\n")
        print(f"PASS: {args.feature}", flush=True)
    except BaseException as error:
        (evidence / "result.txt").write_text(f"FAIL: {type(error).__name__}: {error}\n")
        raise
    finally:
        shutil.rmtree(scratch)
        assert not scratch.exists()
        (evidence / "cleanup.txt").write_text(f"removed {scratch}\nevidence retained at {evidence}\n")
        print(f"CLEAN: {scratch}; evidence retained at {evidence}", flush=True)


if __name__ == "__main__":
    main()
