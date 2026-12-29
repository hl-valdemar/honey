#!/usr/bin/env python3
"""Verify a retained-pin build, scoped checks, and an explicitly requested install."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile


def tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest.update(str(path.relative_to(root)).encode())
            digest.update(b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def distribution_stamp(root: Path) -> dict[str, str]:
    for relative in ("bin/honey", "std/build/build.hon", "std/mem/mem.hon", "ffi/c/stdio.hon"):
        if not (root / relative).is_file():
            raise RuntimeError(f"incomplete compiler distribution: {root / relative}")
    return {
        "binary": hashlib.sha256((root / "bin/honey").read_bytes()).hexdigest(),
        "std": tree_digest(root / "std"),
        "ffi": tree_digest(root / "ffi"),
    }


def installation_roots(prefix: Path) -> list[Path]:
    roots: list[Path] = []
    for pointer in (prefix / "bin/honey", prefix / "opt/honey/previous",
                    prefix / "opt/honey/active/current/bin/honey",
                    prefix / "opt/honey/active/previous/bin/honey"):
        if pointer.exists():
            root = pointer.resolve().parent.parent
            if root not in roots:
                roots.append(root)
    return roots


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--pin", type=Path, required=True, help="retained full compiler distribution")
    parser.add_argument("--prefix", type=Path, default=Path(os.environ.get("PREFIX") or Path.home() / ".local"))
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--test", action="append", dest="tests",
                        help="scoped test file or directory; repeat to select checks")
    parser.add_argument("--compiler", type=Path,
                        help="use an already verified matching orchestrator instead of seeding one")
    parser.add_argument("--selfhost", action="store_true", help="run the full retained-pin acceptance fixture")
    parser.add_argument("--install", action="store_true", help="activate the root recipe at --prefix after checks")
    parser.add_argument("--verify-only", action="store_true", help="only verify the existing installation")
    args = parser.parse_args()
    if args.verify_only and (args.install or args.selfhost):
        parser.error("--verify-only cannot install or run selfhost acceptance")
    if args.install and not args.selfhost:
        parser.error("--install requires --selfhost acceptance before activation")
    if not __debug__:
        parser.error("verification requires assertions")
    root, pin, prefix = args.root.resolve(), args.pin.resolve(), args.prefix.expanduser().absolute()
    if args.evidence:
        evidence = args.evidence.resolve()
        evidence.mkdir(parents=True, exist_ok=False)
    else:
        directory = root / "build/verification/installation"
        directory.mkdir(parents=True, exist_ok=True)
        evidence = Path(tempfile.mkdtemp(prefix="run-", dir=directory))
    scratch = Path(tempfile.mkdtemp(prefix="honey-install-verify-"))
    record: dict = {
        "root": str(root), "pin": str(pin), "prefix": str(prefix),
        "scratch": str(scratch), "install_requested": args.install,
        "selfhost_requested": args.selfhost, "actions": [],
    }

    def save() -> None:
        temporary = evidence / "run.json.next"
        temporary.write_text(json.dumps(record, indent=2) + "\n")
        temporary.replace(evidence / "run.json")

    def run(label: str, *argv: str | Path, expected: int = 0, cwd: Path = root,
            env: dict[str, str] | None = None) -> tuple[bytes, bytes]:
        command = [str(value) for value in argv]
        step = {"label": label, "argv": command, "cwd": str(cwd), "expected_status": expected}
        record["actions"].append(step)
        save()
        print(f"START {label}: {command}", flush=True)
        with (evidence / f"{label}.stdout").open("wb") as stdout, (evidence / f"{label}.stderr").open("wb") as stderr:
            child = subprocess.Popen(command, cwd=cwd, stdout=stdout, stderr=stderr,
                                     start_new_session=True, env=env)
            step["pid"] = child.pid
            save()
            try:
                status = child.wait(timeout=3600)
            except BaseException:
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    child.wait()
                raise
        step["status"] = status
        save()
        if status != expected:
            raise RuntimeError(f"{label}: expected {expected}, got {status}; see {evidence}")
        print(f"PASS {label}: {status}", flush=True)
        return (evidence / f"{label}.stdout").read_bytes(), (evidence / f"{label}.stderr").read_bytes()

    def silent(label: str, *argv: str | Path, cwd: Path = root) -> None:
        stdout, stderr = run(label, *argv, cwd=cwd)
        if stdout or stderr:
            raise RuntimeError(f"{label}: expected silent stdout and stderr; see {evidence}")

    try:
        print(f"Evidence: {evidence}", flush=True)
        pin_binary = (pin / "bin/honey").resolve(strict=True)
        if not pin_binary.is_relative_to(pin):
            raise RuntimeError("retained compiler executable escapes its distribution")
        record["pin_before"] = distribution_stamp(pin)
        retained = {str(path): distribution_stamp(path) for path in installation_roots(prefix)}
        record["retained_before"] = retained
        active_before = (prefix / "bin/honey").resolve() if (prefix / "bin/honey").exists() else None
        record["active_before"] = str(active_before) if active_before else None
        save()
        if not args.verify_only:
            compiler = args.compiler.resolve() if args.compiler else root / "build/honey"
            if not args.compiler:
                if compiler.is_symlink():
                    raise RuntimeError("refusing to overwrite a symlinked build/honey")
                snapshot = scratch / "bootstrap-input"
                for package in ("source", "std", "ffi"):
                    shutil.copytree(root / package, snapshot / package)
                (snapshot / "build.hon").write_text("")
                seed_root = evidence / "seed"
                seed = seed_root / "bin/honey"
                seed.parent.mkdir(parents=True)
                run("retained-pin-stage1", pin / "bin/honey", "build", snapshot / "source", "-o", seed,
                    "--release", cwd=snapshot)
                for package in ("std", "ffi"):
                    shutil.move(snapshot / package, seed_root / package)
                record["seed"] = str(seed)
                record["seed_stamp"] = distribution_stamp(seed_root)
                save()
                compiler.parent.mkdir(parents=True, exist_ok=True)
                run("stage1-builds-orchestrator", seed, "build", "--project", root, "--artifact", "honey",
                    "-o", compiler, "--release")
            if os.path.samefile(pin_binary, compiler):
                raise RuntimeError("the retained pin and adopting orchestrator are the same executable")
            record["orchestrator"] = str(compiler)
            record["orchestrator_sha256"] = hashlib.sha256(compiler.read_bytes()).hexdigest()
            save()
            tests = args.tests if args.tests is not None else ["std/build", "tests/build", "tests/install",
                                                               "tests/cimport/cimport.test.hon"]
            for index, path in enumerate(tests):
                run(f"check-{index}", compiler, "test", root / path, "--project", root)
            if args.selfhost:
                run("retained-pin-acceptance", "python3", root / "tests/install/selfhost.py",
                    "--compiler", compiler, "--repository", root, "--retained", pin,
                    "--workspace", scratch / "selfhost-acceptance", "--mode", "release")
            if args.install:
                record["live_bootstrap_expected"] = str(pin)
                save()
                run("install", compiler, "install", "--project", root, "--recipe", "honey",
                    "--prefix", prefix, "--release", env={**os.environ, "HONEY_VERIFY_BOOTSTRAP_PIN": str(pin)})
        if args.install or args.verify_only:
            launcher = prefix / "bin/honey"
            installed = launcher.resolve(strict=True)
            distribution = installed.parent.parent
            record["installed"] = str(installed)
            record["installed_stamp"] = distribution_stamp(distribution)
            if tree_digest(distribution / "std") != tree_digest(root / "std"):
                raise RuntimeError("installed std differs from the verified checkout")
            if tree_digest(distribution / "ffi") != tree_digest(root / "ffi"):
                raise RuntimeError("installed ffi differs from the verified checkout")
            if args.install and active_before:
                previous = prefix / "opt/honey/active/previous/bin/honey"
                if previous.resolve(strict=True) != active_before:
                    raise RuntimeError("installation did not retain the formerly active compiler as previous")
            smoke = scratch / "installed-project"
            silent("installed-new", launcher, "new", smoke, cwd=scratch)
            if tree_digest(smoke / "std") != tree_digest(distribution / "std"):
                raise RuntimeError("installed new did not copy the candidate's std")
            if tree_digest(smoke / "ffi/c") != tree_digest(distribution / "ffi/c"):
                raise RuntimeError("installed new did not copy the candidate's ffi/c")
            (smoke / "source/installed.test.hon").write_text(
                'import "@std/testing"\ninstalled_smoke test { try testing.expect(main() == 0) }\n')
            silent("installed-build", launcher, "build", "--project", smoke, "--release", cwd=scratch)
            silent("installed-native", smoke / "build/app", cwd=scratch)
            stdout, stderr = run("installed-test", launcher, "test", "--project", smoke, cwd=scratch)
            if stdout or b"1 passed, 0 failed" not in stderr:
                raise RuntimeError("installed test did not report the expected source test result")
            silent("installed-run", launcher, "run", "--project", smoke, "--source", "app", cwd=scratch)
            if launcher.resolve(strict=True) != installed:
                raise RuntimeError("active compiler changed during installation verification")
            save()
        if distribution_stamp(pin) != record["pin_before"]:
            raise RuntimeError("retained pin or its matching libraries changed")
        for path, stamp in retained.items():
            if distribution_stamp(Path(path)) != stamp:
                raise RuntimeError(f"retained previous distribution changed: {path}")
        record["result"] = "PASS"
        save()
        print(f"PASS: installation verification; evidence retained at {evidence}", flush=True)
    except BaseException as error:
        record["result"] = "FAIL"
        record["error"] = f"{type(error).__name__}: {error}"
        save()
        raise
    finally:
        shutil.rmtree(scratch)


if __name__ == "__main__":
    main()
