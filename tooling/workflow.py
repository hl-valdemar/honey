#!/usr/bin/env python3
"""Isolated jj tasks and procedural, exact-candidate delivery gates.

workspace creates TASK/{source,scratch,build,evidence,task.json} without snapshotting
its source. verify --finalize snapshots only the exclusively owned task checkout,
parks it on a new jj child, and checks its finalized parent in a private Git clone.
Alternatively --candidate accepts a full, already finalized commit ID.

A trusted JSON plan comes from --plan (outside the task checkout), or
--plan-base-path (read from the accepted base, never candidate files):
  {"schema":1,"author":"builder","approved_scope":"approved implementation",
   "checks":[{"name":"documents","argv":["python3","{trusted}/check_docs.py"],
     "cwd":".","timeout":30,"cases":{"pattern":"checked (\\d+)","minimum":1}}]}
Each external check is a counted suite: its regex must capture an actual positive
case count. The mandatory ADR operation instead uses its CLI exit-status contract.
No implicit empty plan or compiler suite is selected. Optional inputs lists
absolute retained toolchain, compiler, bootstrap std/ffi files or directories;
all are fingerprinted. Checks receive WORKFLOW_CANDIDATE_ROOT,
WORKFLOW_TRUSTED_ROOT, WORKFLOW_SCRATCH and
WORKFLOW_BUILD. argv supports {candidate}, {trusted}, {scratch}, {build} tokens.
Use scratch/build, not the source tree, for generated output. Child checks run
under macOS sandbox-exec with candidate/trusted trees (including Git metadata)
and pinned checker inputs write-denied; verification fails closed without it.
macOS rejects changed nested sandbox profiles. A transient launcher owned by the
outer verification process applies each child's profile outside that sandbox,
always retaining every ancestor's protected paths. It holds no delivery state
and closes with the command; there is no unprotected child-execution mode.
Judge scripts must come from {trusted} or external inputs, not candidate files.
Inline commands and module lookup use the trusted execution context. A harness
may exercise candidate code through WORKFLOW_CANDIDATE_ROOT, but owns the assertions.

Gate changes (the complete tooling/ admission-code bundle plus
protected_paths) require nonempty upgrade_checks, run from the accepted base
checkout, with independent regression code named using {trusted} or an absolute
external path. They must test the candidate via WORKFLOW_CANDIDATE_ROOT. A fresh
review must confirm those upgrade criteria. Plan changes are also gate changes.
The ADR checker runs from the pinned accepted-base checkout with its helper
siblings, or --adr-tool supplies an external standalone bootstrap checker with
recorded path and hash. Neither candidate checker nor candidate plan can replace
trusted gates in the same landing.

verify requires --implementation-author independently of the plan's policy author.
review records independent procedural review, not a cryptographic attestation or
product authority. Reviewers must inspect the exact diff, evidence, approved
scope, and upgrade criteria before recording scope confirmation.

integrate --repo DEFAULT --base L --head SOURCE FULL_ID --remote SELECTOR
imports finalized offers into the central history and prepares one exact candidate
containing local main L and the observed remote R. Use verify --integration and
review for that preparation, then land --integration --evidence --review.
Feature-only verification cannot publish. Explicit --git-only supports a genuine
plain-Git default; native jj never silently falls back to Git.

The canonical common-Git-directory honey-workflow/lock serializes participating
integrators and default writers through activation, publication and readback.
Writers must hand off the default checkout; this is not OS exclusion against
arbitrary editors or an atomic filesystem compare-and-swap. Guarded normal jj
edit activates a precreated exact empty successor, preserving the old revision,
then local main advances before any receive. Dirty or mixed state stops.

Publication checks ancestry independently and uses --force-with-lease=ref:R only
as the atomic expected-old condition, never history-rewrite authority. No forced
refspec is used. Normal auth, transport and server protections remain in force.
Unknown sends cannot be repeated while their old expected head is still current.
status observes separate local and remote facts without promoting or publishing.
Local evidence is editable and enforcement remains procedural, not tamper-proof.

Git plumbing ignores inherited repository/object/config overrides, replacements
and legacy grafts so explicit repositories and original object IDs remain
authoritative. SSH/authentication environment, PATH, and normal Git configuration
files still apply. Judges run in the trusted checkout with Python startup paths
removed and a private home; candidate access is explicit through the environment.
"""

import argparse
import array
import contextlib
from collections import deque
import datetime
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import select
import shlex
import signal
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time
from typing import NamedTuple, cast
from urllib.parse import unquote
import unicodedata
import uuid


GATES = {"tooling"}
IDENTITY = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class Rejected(Exception):
    pass


class AncestryUnknown(Rejected):
    pass


def require(condition, message):
    if not condition:
        raise Rejected(message)


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def digest(path):
    path = Path(path)
    require(not path.is_symlink(), f"symlink input: {path}")
    h = hashlib.sha256()
    if path.is_file():
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(block)
    elif path.is_dir():
        for child in sorted(path.rglob("*")):
            require(not child.is_symlink(), f"symlink input: {child}")
            h.update(str(child.relative_to(path)).encode() + b"\0")
            h.update(str(child.stat().st_mode & 0o777).encode() + b"\0")
            if child.is_file():
                h.update(digest(child).encode())
    else:
        raise Rejected(f"missing input: {path}")
    return h.hexdigest()


def save(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    with temporary.open("w") as stream:
        stream.write(json.dumps(value, indent=2, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def load(path):
    return json.loads(Path(path).read_text())


def load_hashed(path):
    path = Path(path)
    require(not path.is_symlink(), f"symlink input: {path}")
    data = path.read_bytes()
    return json.loads(data), hashlib.sha256(data).hexdigest()


# Keep launch spelling in filesystem lookup order. Safety decisions use the
# vnode's actual spelling, including on normalization-insensitive APFS.
def fd_path(descriptor):
    value = fcntl.fcntl(descriptor, 50, bytes(1024))  # Darwin F_GETPATH
    path = Path(os.fsdecode(value.split(b"\0", 1)[0]))
    require(path.is_absolute(), "cannot establish physical filesystem path")
    return path


def physical_path(path, *, entry=False):
    path = Path(path).absolute()
    try:
        info = path.lstat() if entry else path.stat()
    except FileNotFoundError:
        if not entry and path.is_symlink():
            return physical_path(path.parent / os.readlink(path))
        require(path.name and path.name != "..", f"cannot establish physical ancestry: {path}")
        return physical_path(path.parent) / path.name
    link = entry and stat.S_ISLNK(info.st_mode)
    if sys.platform != "darwin":
        return path.parent.resolve(strict=True) / path.name if link else path.resolve(strict=True)
    # O_SYMLINK opens the directory entry itself, not the symlink's target.
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | (0x00200000 if link else 0))
    try:
        require(os.path.samestat(info, os.fstat(descriptor)), f"filesystem path changed: {path}")
        return fd_path(descriptor)
    finally:
        os.close(descriptor)


def inside(path, root):
    root = os.stat(root)
    path = physical_path(path, entry=True)
    for ancestor in (path, *path.parents):
        try:
            if os.path.samestat(root, ancestor.stat()):
                return True
        except FileNotFoundError:
            continue
    return False


def bound_inside(identity, root):
    return inside(identity["path"], root) or any(
        inside(link["path"], root) for link in identity["links"])


SUPERVISOR = """import json,os,signal,subprocess,sys
signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGINT, signal.SIGTERM})
descriptor = int(sys.argv[1])
try:
    child = subprocess.Popen(json.loads(sys.argv[2]), close_fds=True)
    status = child.wait()
except OSError as error:
    print(str(error), file=sys.stderr)
    status = 127
os.write(descriptor, (str(status) + '\\n').encode())
os.close(descriptor)
while True:
    signal.pause()
"""


class OwnedProcess:
    """A live supervisor reserves the session identity until group cleanup."""

    def __init__(self, argv, **kwargs):
        self.args = argv
        self.returncode = None
        self.status = None
        self.reader, writer = os.pipe()
        try:
            self.process = subprocess.Popen(
                [sys.executable, "-I", "-B", "-c", SUPERVISOR, str(writer), json.dumps(list(argv))],
                pass_fds=(writer,), start_new_session=True, **kwargs)
        except BaseException:
            os.close(self.reader)
            raise
        finally:
            os.close(writer)
        self.pid = self.process.pid

    def exited(self):
        if self.status is None and select.select([self.reader], [], [], 0)[0]:
            data = os.read(self.reader, 64)
            require(data.endswith(b"\n"), "owned command supervisor lost its exit status")
            self.status = int(data)
        return self.status is not None

    def stop(self):
        if self.returncode is None:
            errors = []
            try:
                self.exited()
            except BaseException as error:
                errors.append(error)
            # Even a lost supervisor status requires group cleanup. Its PID is
            # still reserved until this sole owner signals and then reaps it.
            try:
                os.killpg(self.pid, signal.SIGKILL)
            except BaseException as error:
                errors.append(error)
            try:
                self.process.wait()
            finally:
                os.close(self.reader)
                self.returncode = self.status if self.status is not None else -signal.SIGKILL
            if errors:
                raise Rejected("; ".join(str(error) for error in errors))
        return self.returncode

    def wait(self, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self.exited():
            if deadline is not None and time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(self.args, timeout)
            time.sleep(0.01)
        return self.stop()


def stop_process_group(process):
    process.stop()


def git_environment():
    redirected = {
        "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_IMPLICIT_WORK_TREE",
        "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE", "GIT_REPLACE_REF_BASE",
        "GIT_NO_REPLACE_OBJECTS", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_INTERNAL_SUPER_PREFIX",
        "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_EXEC_PATH",
        "HONEY_WORKFLOW_GIT", "HONEY_WORKFLOW_JJ",
    }
    env = {key: value for key, value in os.environ.items()
           if key not in redirected and not key.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}
    env.update(GIT_GRAFT_FILE=os.devnull, GIT_NO_REPLACE_OBJECTS="1")
    return env


def command(argv, cwd=None, *, ok=True, env=None):
    argv = argv if isinstance(argv, SandboxedCommand) else [str(x) for x in argv]
    # Files, rather than pipes, prevent an orphan holding stdout from hanging us.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = start_process(argv, cwd=cwd, env=env, stdout=out, stderr=err)
        try:
            process.wait(timeout=30)
        finally:
            if process.returncode is None:
                stop_process_group(process)
        out.seek(0)
        err.seek(0)
        result = subprocess.CompletedProcess(argv, process.returncode, out.read().decode(errors="replace"),
                                             err.read().decode(errors="replace"))
    if ok and result.returncode:
        raise Rejected(f"command failed: {argv!r}\n{result.stderr}")
    return result


def commit(control, repo, value):
    require(bool(IDENTITY.fullmatch(value)), "use a full commit ID, not a revision expression")
    resolved = control.git(repo, "rev-parse", "--verify", value + "^{commit}").stdout.strip()
    require(resolved == value, "commit identity mismatch")
    return resolved


def descendant(control, repo, older, newer):
    result = control.git(repo, "merge-base", "--is-ancestor", older, newer, ok=False)
    if result.returncode not in (0, 1):
        raise AncestryUnknown(f"cannot determine commit ancestry: {result.stderr.strip()}")
    return result.returncode == 0


def outside_binding(path, root):
    binding = path_binding(path)
    require(not bound_inside(binding, root),
            f"trusted/state path must be outside candidate checkout: {path}")
    return binding


def outside(path, root):
    return Path(outside_binding(path, root)["path"])


def external_file(path, root):
    binding = outside_binding(path, root)
    raw = Path(binding["path"]).read_bytes()
    return raw, {"kind": "external", **binding, "sha256": hashlib.sha256(raw).hexdigest()}


def private_clone(control, repo, target, head):
    gitdir = control.gitdir(repo)
    control.git_command("clone", "--no-hardlinks", "--no-checkout", gitdir, target)
    control.git_command("-C", target, "fetch", "--no-tags", gitdir, head)
    control.git_command("-C", target, "checkout", "--detach", head)


def workspace(args):
    task = outside(args.task_dir, args.repo)
    control = ControlTools(args.repo, need_jj=True)
    base = commit(control, args.repo, args.base)
    task.mkdir(parents=True, exist_ok=False)
    for name in ("scratch", "build", "evidence"):
        (task / name).mkdir()
    source = task / "source"
    private_clone(control, args.repo, source, base)
    control.jj("git", "init", "--colocate", source)
    control.jj("-R", source, "new", base, "-m", args.name or task.name)
    identity = control.jj("--ignore-working-copy", "--at-op=@", "-R", source,
                          "log", "-r", "@", "--no-graph", "-T", 'change_id ++ " " ++ commit_id').stdout.strip()
    record = {"schema": 1, "base": base, "source": str(source), "revision": identity,
              "scratch": str(task / "scratch"), "build": str(task / "build"),
              "evidence": str(task / "evidence"), "created": now()}
    save(task / "task.json", record)
    return record


def finalize(control, repo):
    require((Path(repo) / ".jj").exists(), "--finalize requires an exclusively owned jj checkout")
    control.jj("-R", repo, "new", "-m", "next task (verified parent parked)")
    return control.jj("--ignore-working-copy", "--at-op=@", "-R", repo,
                      "log", "-r", "@-", "--no-graph", "-T", "commit_id").stdout.strip()


def check_definition(check):
    require(isinstance(check, dict), "check must be an object")
    require(check.get("kind", "suite") == "suite", "external checks must be counted suites")
    require(isinstance(check.get("name"), str) and check["name"], "check name required")
    require(isinstance(check.get("argv"), list) and check["argv"] and
            all(isinstance(x, str) and x for x in check["argv"]), "nonempty argv required")
    require(isinstance(check.get("timeout"), (int, float)) and
            not isinstance(check["timeout"], bool) and math.isfinite(check["timeout"]) and
            check["timeout"] > 0, "finite positive timeout required")
    cwd = check.get("cwd", ".")
    require(isinstance(cwd, str) and not Path(cwd).is_absolute() and ".." not in Path(cwd).parts,
            "cwd must be inside checkout")
    cases = check.get("cases", {})
    require(isinstance(cases, dict) and isinstance(cases.get("minimum"), int) and
            not isinstance(cases["minimum"], bool) and cases["minimum"] > 0,
            "positive expected case minimum required")
    require(isinstance(cases.get("pattern"), str), "case-count pattern required")
    try:
        require(re.compile(cases["pattern"]).groups == 1, "case-count regex needs one capture group")
    except re.error as error:
        raise Rejected(f"invalid case-count regex: {error}") from error


def read_plan(control, args, repo, base):
    if args.plan:
        raw, provenance = external_file(args.plan, repo)
    else:
        path = args.plan_base_path
        require(not Path(path).is_absolute() and ".." not in Path(path).parts, "invalid base plan path")
        raw = control.git(repo, "show", f"{base}:{path}").stdout.encode()
        provenance = {"kind": "base", "commit": base, "path": path,
                      "sha256": hashlib.sha256(raw).hexdigest()}
    plan = json.loads(raw)
    require(isinstance(plan, dict) and type(plan.get("schema")) is int and plan["schema"] == 1,
            "unsupported plan schema")
    require(isinstance(plan.get("author"), str) and plan["author"].strip(), "plan author required")
    require(isinstance(plan.get("approved_scope"), str) and plan["approved_scope"].strip(),
            "approved scope required (verification does not grant product authority)")
    require(isinstance(plan.get("checks"), list) and plan["checks"], "trusted check plan cannot be empty")
    require(isinstance(plan.get("upgrade_checks", []), list), "upgrade_checks must be a list")
    require(isinstance(plan.get("protected_paths", []), list), "protected_paths must be a list")
    checks = plan["checks"] + plan.get("upgrade_checks", [])
    for check in checks:
        check_definition(check)
    require(len({c["name"] for c in checks}) == len(checks), "check names must be unique")
    require(isinstance(plan.get("inputs", []), list), "inputs must be a list")
    for path in plan.get("inputs", []):
        require(isinstance(path, str) and Path(path).is_absolute(), "input paths must be absolute")
        outside(path, repo)
        require(not Path(path).is_symlink(), f"symlink input: {path}")
    for path in plan.get("protected_paths", []):
        require(isinstance(path, str) and not Path(path).is_absolute() and ".." not in Path(path).parts,
                "protected paths must be repository-relative")
    return plan, provenance


def clean(control, root, candidate):
    require(control.git_command("-C", root, "rev-parse", "HEAD").stdout.strip() == candidate,
            "verification checkout HEAD changed")
    require(not control.git_command("-C", root, "status", "--porcelain", "--untracked-files=all",
                                    "--ignored").stdout.strip(), "verification inputs became dirty")


def argument_path(argument):
    return argument.split("=", 1)[1] if argument.startswith("-") and "=" in argument else argument


def invocation_links(path):
    pending = deque(Path(path).absolute().parts[1:])
    current = Path("/")
    links = []
    while pending:
        part = pending.popleft()
        if part == "..":
            current = current.parent
            continue
        component = current / part
        if component.is_symlink():
            require(len(links) < 40, "executable symlink chain is too long")
            target_name = os.readlink(component)
            target = Path(target_name)
            links.append({"path": str(physical_path(component, entry=True)), "target": target_name})
            if target.is_absolute():
                current = Path("/")
                pending.extendleft(reversed(target.parts[1:]))
            else:
                pending.extendleft(reversed(target.parts))
        else:
            current = component
    return links


def path_binding(path):
    lookup = Path(path).absolute()
    resolved = physical_path(lookup)
    try:
        info = resolved.stat()
        object_id = [info.st_dev, info.st_ino]
    except FileNotFoundError:
        object_id = None
    return {"path": str(resolved), "lookup_path": str(lookup),
            "links": invocation_links(lookup), "object": object_id}


def path_identity(path):
    identity = path_binding(path)
    identity["sha256"] = digest(identity["path"])
    return identity


def validate_path_binding(identity, message):
    current = path_binding(identity["lookup_path"])
    require(all(identity[key] == value for key, value in current.items()), message)


DEFAULT_PATH = "/usr/bin:/bin" if sys.platform == "darwin" else os.defpath
PYTHON_NAME = re.compile(r"(?:[Pp]ython(?:\d+(?:\.\d+)?)?t?|pypy\d*)")


def select_executable(name, cwd, search):
    directories = ("",) if search is None or "/" in name else search.split(os.pathsep)
    for directory in directories:
        executable = (Path(cwd) / directory / name).absolute()
        if executable.is_file() and os.access(executable, os.X_OK):
            return str(executable)
    raise Rejected(f"missing executable: {name}")


class ProgramLookup(NamedTuple):
    name: str
    cwd: Path
    search: str
    selected: str


class BoundInvocation(NamedTuple):
    argv: list[str]
    tool: dict
    lookups: tuple[ProgramLookup, ...]


def shebang(path):
    with open(path, "rb") as stream:
        header = stream.readline(512)
    if not header.startswith(b"#!"):
        # In particular, env's execvp must not implicitly run a text file as sh.
        require(header[:4] in (b"\x7fELF", b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
                               b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe",
                               b"\xbe\xba\xfe\xca", b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca"),
                f"unsupported executable image: {path}")
        return []
    if sys.platform == "darwin":
        # XNU ends at newline or '#' and splits on space/tab, without quoting.
        end = re.search(rb"[\n#]", header[2:])
        require(end, f"invalid shebang: {path}")
        line = header[2:2 + end.start()].strip(b" \t")
        parts = re.split(rb"[ \t]+", line)
    else:
        # Linux passes the whole optional argument, not a string of shell words.
        line = header[2:256].split(b"\n", 1)[0].strip(b" \t")
        parts = re.split(rb"[ \t]+", line, maxsplit=1)
    require(parts[0] and b"\0" not in line, f"invalid shebang: {path}")
    return [os.fsdecode(part) for part in parts]


def python_startup_variable(name):
    return name.startswith("PYTHON") or name == "__PYVENV_LAUNCHER__"


def env_target(args, cwd, path):
    """Inspect env's utility selection; leave native env and its argv intact."""
    search = None
    clear = False
    while args:
        option = args[0][0]
        if option == "--":
            args = args[1:]
            break
        if option in ("-", "-i") or (sys.platform != "darwin" and option == "--ignore-environment"):
            clear = True
            args = args[1:]
        elif option == "-v" and sys.platform == "darwin":
            args = args[1:]
        elif option[:2] in ("-P", "-u", "-S") or (
                sys.platform != "darwin" and option.split("=", 1)[0] in ("--unset", "--split-string")):
            flag, value = option[:2], option[2:]
            if option.startswith("--"):
                long, _, value = option.partition("=")
                flag = "-u" if long == "--unset" else "-S"
            args = args[1:]
            if not value:
                require(args, f"env {flag} requires an argument")
                (value, _), *args = args
            if flag == "-u":
                if value == "PATH":
                    path = DEFAULT_PATH
            elif flag == "-P":
                require(sys.platform == "darwin", "unsupported env lookup option: -P")
                search = value
            else:
                # The static, non-expanding subset has the same quote rules.
                # This parses selection only; it never replaces the -S argv.
                require(not any(character in value for character in ("$", "\\", "#")),
                        "env split-string expansions require an explicit argv")
                lexer = shlex.shlex(value, posix=True)
                lexer.whitespace = " \t\r\n\v\f"
                lexer.whitespace_split = True
                args = [(part, None) for part in lexer] + args
        elif option.startswith("-"):
            raise Rejected(f"unsupported env lookup option: {option}")
        else:
            break
    if clear:
        path = DEFAULT_PATH
    while args and "=" in args[0][0]:
        key, value = args[0][0].split("=", 1)
        require(key, "invalid env assignment")
        require(not python_startup_variable(key), f"reserved Python startup variable in env: {key}")
        if key == "PATH":
            path = value
        args = args[1:]
    require(args, "env checker requires a primary executable")
    return args, cwd, path, path if search is None else search


def python_entrypoint(args):
    """CPython stops processing options at -c, -m, stdin or the script operand."""
    args = iter(args)
    for arg in args:
        if arg == "--":
            operand = next(args, "-")
            return operand if operand != "-" else None
        if arg == "--check-hash-based-pycs":
            next(args, None)
        elif arg.startswith("--"):
            if not arg.startswith("--check-hash-based-pycs="):
                return None
        elif arg == "-":
            return None
        elif not arg.startswith("-"):
            return arg
        else:
            for index, option in enumerate(arg[1:], 2):
                if option in "cmhV":
                    return None
                if option in "WX":
                    if len(arg) == index:
                        next(args, None)
                    break
    return None


def checker_binding(path, candidate_roots):
    identity = path_binding(path)
    require(not any(bound_inside(identity, root) for root in candidate_roots),
            f"candidate-controlled checker requires a trusted admission harness: {path}")
    return identity


def bind_tools(argv, cwd, env, candidate_roots, *, control=False):
    argv = list(argv)
    args = [(arg, index) for index, arg in enumerate(argv)]
    path = search = env.get("PATH", DEFAULT_PATH)
    system_env = physical_path("/usr/bin/env")
    tools, lookups = [], []
    while True:
        require(len(tools) < 16, "primary interpreter chain is too long")
        name, position = args[0]
        # ADR receives only an absolute invocation path. Its own cwd and PATH
        # must not be able to select a different interpreter for a control script.
        require(not control or Path(name).is_absolute(),
                f"control-tool interpreter must use an absolute path: {name}")
        executable = select_executable(name, cwd, search)
        tool = checker_binding(executable, candidate_roots)
        tool["sha256"] = digest(tool["path"])
        tools.append(tool)
        if position is not None:
            argv[position] = executable
        elif search is not None and "/" not in name:
            lookups.append(ProgramLookup(name, cwd, search, executable))

        operands = [arg for arg, _ in args[1:]]
        entry = None
        if any(PYTHON_NAME.fullmatch(Path(tool[key]).name) for key in ("path", "lookup_path")):
            entry = python_entrypoint(operands)
            invocation_directory = physical_path(Path(executable).parent)
            for parent in (invocation_directory, invocation_directory.parent):
                config = parent / "pyvenv.cfg"
                identity = checker_binding(config, candidate_roots)
                if config.exists() or config.is_symlink():
                    require(config.is_file() and not config.is_symlink(), f"invalid interpreter configuration: {config}")
                    identity["sha256"] = digest(identity["path"])
                    tool.setdefault("configuration", []).append(identity)
                else:
                    tool.setdefault("configuration_absent", []).append(identity)
        tool["arguments"], tool["absent_arguments"] = [], []
        if not control:
            # The script operand can be a Python import bundle. Other directory
            # arguments are data, even if they happen to have a __main__.py.
            for arg in dict.fromkeys(operands):
                operand = (cwd / (arg if arg == entry else argument_path(arg))).absolute()
                if operand.is_file() or (arg == entry and operand.is_dir()):
                    identity = checker_binding(operand, candidate_roots)
                    identity["sha256"] = digest(identity["path"])
                    tool["arguments"].append(identity)
                else:
                    tool["absent_arguments"].append(str(operand))
                    if arg == entry:
                        tool["directory_entrypoint"] = str(operand)

        if Path(tool["path"]) == system_env:
            args, cwd, path, search = env_target(args[1:], cwd, path)
            continue
        interpreter = shebang(tool["path"])
        if not interpreter:
            break
        require(search is not None or sys.platform != "darwin", "kernel cannot chain script interpreters")
        # No shell split or rewrite: the original script still goes to exec.
        args = [(arg, None) for arg in [*interpreter, executable, *operands]]
        search = None
    tools[0]["indirect"] = tools[1:]
    return BoundInvocation(argv, tools[0], tuple(lookups))


def tool_identities(tool):
    yield tool
    yield from tool["indirect"]


def tool_paths(tool):
    for selected in tool_identities(tool):
        yield selected
        yield from selected["arguments"]
        yield from selected.get("configuration", ())
        yield from selected.get("configuration_absent", ())


def protections(identities):
    protected, literal = [], []
    for identity in identities:
        (protected if identity["object"] is not None else literal).append(identity["path"])
        literal.extend(link["path"] for link in identity["links"])
    return tuple(protected), tuple(literal)


def validate_tools(tools, lookups=()):
    hashes = {}
    for tool in tools:
        for identity in tool_paths(tool):
            if identity["object"] is None:
                path = Path(identity["lookup_path"])
                require(not path.exists() and not path.is_symlink(), "interpreter configuration presence changed")
            validate_path_binding(identity, "checker invocation target changed")
            if "sha256" in identity:
                path = identity["path"]
                if path not in hashes:
                    hashes[path] = digest(path)
                require(hashes[path] == identity["sha256"], "checker/toolchain identity changed")
        for selected in tool_identities(tool):
            for path in selected["absent_arguments"]:
                require(not Path(path).is_file(), "checker argument appeared after admission")
            if "directory_entrypoint" in selected:
                require(not Path(selected["directory_entrypoint"]).is_dir(),
                        "checker directory entrypoint appeared after admission")
    for lookup in lookups:
        require(select_executable(lookup.name, lookup.cwd, lookup.search) == lookup.selected,
                "checker interpreter selection changed after admission")


class ControlTools:
    """One absolute invocation and identity per required control program."""

    def __init__(self, repo=None, *, need_jj=False, retained=None, roots=()):
        self.environment = git_environment()
        self.identities = {}
        self.repositories = {}
        self.revisions = {}
        self.trees = {}
        roots = (*roots, repo) if repo is not None else roots
        cwd = Path.cwd()
        native = repo is not None and (Path(repo) / ".jj").exists()
        require(retained is None or not native or "jj" in retained, "missing retained jj control tool")
        for name in retained if retained is not None else ("git", "jj") if native or need_jj else ("git",):
            if retained is None:
                lookup = select_executable(name, cwd, self.environment.get("PATH", DEFAULT_PATH))
                binding = checker_binding(lookup, roots)
                if sys.platform == "darwin" and name == "git" and binding["path"] == "/usr/bin/git":
                    # The Apple command-line shim otherwise resolves Xcode again on every call.
                    lookup = command(["/usr/bin/xcrun", "--no-cache", "--find", "git"],
                                     env=self.environment).stdout.strip()
                    require(Path(lookup).is_absolute(), "xcrun did not select an absolute Git executable")
            else:
                validate_tools([retained[name]])
                lookup = retained[name]["lookup_path"]
                require(Path(lookup).is_absolute(), f"invalid retained {name} control tool")
            invocation = bind_tools([lookup], cwd, self.environment, roots, control=True)
            require(retained is None or invocation.tool == retained[name], f"{name} control selection changed")
            self.identities[name] = invocation.tool
        require("git" in self.identities, "missing retained Git control tool")
        self.protection = protections(identity for program in self.identities.values() for identity in tool_paths(program))

    def path(self, name):
        return self.identities[name]["lookup_path"]

    def handoff(self, env):
        for name in ("git", "jj"):
            key = "HONEY_WORKFLOW_" + name.upper()
            env.pop(key, None)
            if name in self.identities:
                env[key] = self.path(name)
        return env

    def run(self, name, args, *, ok=True, env=None):
        validate_tools([self.identities[name]])
        argv = [str(arg) for arg in (self.path(name), *args)]
        if "WORKFLOW_SANDBOX_SESSION" in self.environment:
            argv = sandbox_command(argv, *self.protection)
        return command(argv, ok=ok, env=self.environment if env is None else env)

    def git_command(self, *args, ok=True, config=()):
        env = None
        if config:
            # Separate keys and values: an endpoint in a config key can contain "=".
            env = dict(self.environment, GIT_CONFIG_COUNT=str(len(config)))
            for index, (key, value) in enumerate(config):
                env[f"GIT_CONFIG_KEY_{index}"] = key
                env[f"GIT_CONFIG_VALUE_{index}"] = value
        return self.run("git", ("--no-replace-objects", *args), ok=ok, env=env)

    def jj(self, *args):
        return self.run("jj", args)

    def gitdir(self, repo):
        repo = physical_path(repo)
        entries = [repo / ".git", repo / ".jj" / "repo"]
        jj_repository = entries[1]
        if jj_repository.is_file():
            jj_repository = physical_path(repo / ".jj" / jj_repository.read_text().strip())
        if jj_repository.is_dir():
            entries.extend(jj_repository / "store" / name for name in ("type", "git_target"))
        lookup = []
        for entry in entries:
            item = path_binding(entry)
            if entry.is_file():
                item["sha256"] = digest(item["path"])
            lookup.append(item)
        cached = self.repositories.get(repo)
        if cached and cached[0] == lookup and object_binding(cached[1]) == cached[2]:
            return cached[1]
        if (repo / ".jj").exists():
            location = self.jj("--ignore-working-copy", "--at-op=@", "-R", repo, "git", "root")
        else:
            location = self.git_command("-C", repo, "rev-parse", "--absolute-git-dir")
        result = physical_path(location.stdout.strip())
        self.repositories[repo] = lookup, result, object_binding(result)
        return result

    def object_key(self, repo, oid):
        require(bool(IDENTITY.fullmatch(oid)), "use a full commit ID, not a revision expression")
        identity = object_binding(self.gitdir(repo))
        return identity["path"], *identity["object"], oid

    def git_context(self, repo):
        # Keep Git's relative transport paths rooted in the task checkout,
        # including when native jj owns the backing Git directory elsewhere.
        return "-C", str(Path(repo).absolute()), "--git-dir", str(self.gitdir(repo))

    def git(self, repo, *args, ok=True, config=()):
        return self.git_command(*self.git_context(repo), *args, ok=ok, config=config)


class SandboxedCommand(list[str]):
    def __init__(self, argv, protected, literal_paths=()):
        super().__init__(argv)
        self.protected = protected
        self.literal_paths = literal_paths


def send_message(stream, value):
    stream.write(json.dumps(value).encode() + b"\n")
    stream.flush()


def receive_message(stream):
    line = stream.readline(1024 * 1024)
    require(line and line.endswith(b"\n"), "invalid sandbox launcher message")
    message = json.loads(line)
    require(isinstance(message, dict), "sandbox launcher message must be an object")
    return message


class SandboxRun:
    """One ephemeral lifetime owns admission, subruns and required cleanup."""

    def __init__(self, connection=None):
        self.connection = connection
        self.children = set()
        self.subruns = set()
        self.sessions = set()
        self.failures = []
        self.state = "open"


class SandboxRequest(socketserver.BaseRequestHandler):
    request: socket.socket

    def handle(self):
        server = cast("SandboxServer", self.server)
        process = None
        run = None
        subrun = None
        stream = None
        descriptors = array.array("i")
        response = None
        acknowledged_close = False
        try:
            _, ancillary, _, _ = self.request.recvmsg(1, socket.CMSG_SPACE(3 * descriptors.itemsize))
            for level, kind, data in ancillary:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    descriptors.frombytes(data[:len(data) - len(data) % descriptors.itemsize])
            stream = self.request.makefile("rwb")
            request = receive_message(stream)
            with server.admission:
                require(not server.closing, "sandbox launcher is shutting down")
                inherited, inherited_literals, run = server.sessions[request["session"]]
                require(run.state == "open", "verification run is closing")
                if request.get("op") == "run":
                    require(not descriptors, "verification run must not pass descriptors")
                    subrun = SandboxRun(self.request)
                    run.subruns.add(subrun)
                    session = server.session(inherited, subrun, inherited_literals)
                else:
                    require(len(descriptors) == 3, "sandbox launcher requires stdin/stdout/stderr descriptors")
                    protected = tuple(dict.fromkeys((*inherited, *request["protected"])))
                    literals = tuple(dict.fromkeys((*inherited_literals, *request.get("literal_paths", []))))
                    for descriptor in descriptors[1:]:
                        path = fd_path(descriptor)
                        require(not any(inside(path, root) for root in protected) and
                                not any(path == physical_path(literal, entry=True) for literal in literals),
                                "sandbox launcher output is inside protected inputs")
                    session = server.session(protected, run, literals)
                    env = request["env"]
                    env["WORKFLOW_SANDBOX_SESSION"] = session
                    env["WORKFLOW_SANDBOX_SOCKET"] = server.server_address
                    argv = sandbox_command(request["argv"], protected, literals) if protected or literals else request["argv"]
                    process = OwnedProcess(argv, cwd=request["cwd"], env=env, stdin=descriptors[0],
                                           stdout=descriptors[1], stderr=descriptors[2])
                    run.children.add(self.request)
            if subrun is not None:
                send_message(stream, {"session": session})
                require(receive_message(stream).get("close") is True, "invalid verification run close")
                acknowledged_close = True
            else:
                send_message(stream, {"pid": process.pid, "argv": argv})
                done = False
                while not done:
                    message = receive_message(stream)
                    if message.get("stop"):
                        break
                    timeout = message["timeout"]
                    require(timeout is None or
                            (type(timeout) in (int, float) and math.isfinite(timeout) and timeout > 0),
                            "invalid sandbox launcher timeout")
                    deadline = None if timeout is None else time.monotonic() + timeout
                    while True:
                        if process.exited():
                            done = True
                            break
                        if select.select([self.request], [], [], 0.02)[0]:
                            cancellation = receive_message(stream)
                            require(cancellation.get("stop"), "invalid sandbox launcher cancellation")
                            done = True
                            break
                        if deadline is not None and time.monotonic() >= deadline:
                            send_message(stream, {"timeout": True})
                            break
        except (OSError, ValueError, KeyError, TypeError, OverflowError, Rejected) as error:
            response = {"error": str(error)}
        except BaseException as error:
            with server.admission:
                (subrun or run or server.root).failures.append(str(error))
            response = {"error": f"sandbox handler failed: {error}"}
        finally:
            try:
                if process is not None:
                    returncode = process.stop()
                    if response is None:
                        response = {"returncode": returncode}
                if subrun is not None:
                    server.close_run(subrun)
                    response = {"closed": True, "failures": subrun.failures}
            except BaseException as error:
                with server.admission:
                    (subrun or run or server.root).failures.append(str(error))
                response = {"error": f"required process cleanup failed: {error}"}
            for close in ([stream.close] if stream is not None else []) + [
                    lambda descriptor=descriptor: os.close(descriptor) for descriptor in descriptors]:
                try:
                    close()
                except BaseException as error:
                    with server.admission:
                        (subrun or run or server.root).failures.append(str(error))
                    response = {"error": f"required process cleanup failed: {error}"}
            if subrun is not None:
                response = {"closed": True, "failures": subrun.failures}
            delivered = False
            try:
                if response:
                    try:
                        self.request.sendall(json.dumps(response).encode() + b"\n")
                        delivered = True
                    except OSError:
                        pass
            finally:
                with server.admission:
                    if run is not None:
                        run.children.discard(self.request)
                        if subrun is not None:
                            if subrun.failures and not (acknowledged_close and delivered):
                                run.failures.extend(subrun.failures)
                            run.subruns.remove(subrun)
                    server.connections.remove(self.request)
                    server.admission.notify_all()


class SandboxProcess:
    def __init__(self, argv, *, cwd, env, stdout, stderr):
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(30)
        self.stream = None
        self.returncode = None
        try:
            self.socket.connect(env["WORKFLOW_SANDBOX_SOCKET"])
            descriptors = array.array("i", [0, stdout.fileno(), stderr.fileno()])
            self.socket.sendmsg([b"\0"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, descriptors)])
            self.stream = self.socket.makefile("rwb")
            protected = argv.protected if isinstance(argv, SandboxedCommand) else ()
            raw = argv[3:] if isinstance(argv, SandboxedCommand) else argv
            send_message(self.stream, {"session": env["WORKFLOW_SANDBOX_SESSION"],
                                       "argv": raw, "protected": protected,
                                       "literal_paths": argv.literal_paths if isinstance(argv, SandboxedCommand) else (),
                                       "cwd": str(cwd) if cwd is not None else os.getcwd(), "env": env})
            response = receive_message(self.stream)
            require("pid" in response, response.get("error", "sandbox launcher did not start child"))
            self.pid, self.args = response["pid"], response["argv"]
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.stream:
            self.stream.close()
        self.socket.close()

    def stop(self):
        if self.returncode is not None:
            return
        try:
            send_message(self.stream, {"stop": True})
            response = receive_message(self.stream)
            require("returncode" in response, response.get("error", "sandbox launcher did not stop child"))
            self.returncode = response["returncode"]
        finally:
            self.close()

    def wait(self, timeout=None):
        if self.returncode is not None:
            return self.returncode
        self.socket.settimeout(None if timeout is None else timeout + 5)
        send_message(self.stream, {"timeout": timeout})
        response = receive_message(self.stream)
        require("returncode" in response or response.get("timeout"),
                response.get("error", "sandbox launcher lost child"))
        if response.get("timeout"):
            raise subprocess.TimeoutExpired(self.args, timeout)
        self.returncode = response["returncode"]
        self.close()
        return self.returncode


class SandboxServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = False
    block_on_close = True

    def __init__(self, *args):
        super().__init__(*args)
        self.admission = threading.Condition()
        self.closing = False
        self.connections: set[socket.socket] = set()
        self.sessions = {}
        self.root = SandboxRun()

    def session(self, protected, run, literal_paths=()):
        token = uuid.uuid4().hex
        self.sessions[token] = (protected, literal_paths, run)
        run.sessions.add(token)
        return token

    def process_request(self, request, client_address):
        request = cast(socket.socket, request)
        with self.admission:
            if self.closing:
                request.close()
                return
            self.connections.add(request)
            super().process_request(request, client_address)

    def handle_error(self, request, client_address):
        with self.admission:
            self.root.failures.append(str(sys.exc_info()[1]))

    def cancel_run(self, run):
        if run.state == "closed":
            return
        run.state = "closing"
        for child in run.subruns:
            self.cancel_run(child)
            with contextlib.suppress(OSError):
                child.connection.shutdown(socket.SHUT_RDWR)
        for connection in run.children:
            with contextlib.suppress(OSError):
                connection.shutdown(socket.SHUT_RDWR)

    def close_run(self, run):
        with self.admission:
            self.cancel_run(run)
            self.admission.wait_for(lambda: not run.children and not run.subruns)
            for session in run.sessions:
                del self.sessions[session]
            run.state = "closed"

    def shutdown_children(self):
        with self.admission:
            self.closing = True
            self.cancel_run(self.root)
            for connection in self.connections:
                with contextlib.suppress(OSError):
                    connection.shutdown(socket.SHUT_RDWR)


@contextlib.contextmanager
def sandbox_run():
    connection = socket.socket(socket.AF_UNIX)
    stream = None
    previous = os.environ["WORKFLOW_SANDBOX_SESSION"]
    try:
        connection.connect(os.environ["WORKFLOW_SANDBOX_SOCKET"])
        connection.sendall(b"\0")
        stream = connection.makefile("rwb")
        send_message(stream, {"op": "run", "session": previous})
        response = receive_message(stream)
        require("session" in response, response.get("error", "verification run did not open"))
        os.environ["WORKFLOW_SANDBOX_SESSION"] = response["session"]
        try:
            yield
        finally:
            os.environ["WORKFLOW_SANDBOX_SESSION"] = previous
            send_message(stream, {"close": True})
            response = receive_message(stream)
            require(response.get("closed"), response.get("error", "verification run did not close"))
            require(not response["failures"],
                    "required process cleanup failed: " + "; ".join(response["failures"]))
    finally:
        if stream is not None:
            stream.close()
        connection.close()


@contextlib.contextmanager
def sandbox_launcher():
    if "WORKFLOW_SANDBOX_SOCKET" in os.environ or "WORKFLOW_SANDBOX_SESSION" in os.environ:
        require(bool(os.environ.get("WORKFLOW_SANDBOX_SOCKET")) and
                bool(os.environ.get("WORKFLOW_SANDBOX_SESSION")), "incomplete sandbox launcher session")
        with sandbox_run():
            yield
        return
    with tempfile.TemporaryDirectory(prefix="honey-launch-", dir="/tmp") as directory:
        server = thread = None
        interrupts = {signal.SIGINT, signal.SIGTERM}
        previous = signal.pthread_sigmask(signal.SIG_BLOCK, interrupts)
        try:
            server = SandboxServer(str(Path(directory) / "socket"), SandboxRequest)
            token = server.session((), server.root)
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
            thread.start()
            os.environ.update(WORKFLOW_SANDBOX_SOCKET=server.server_address, WORKFLOW_SANDBOX_SESSION=token)
            signal.pthread_sigmask(signal.SIG_SETMASK, previous)
            with sandbox_run():
                yield
        finally:
            signal.pthread_sigmask(signal.SIG_BLOCK, interrupts)
            try:
                os.environ.pop("WORKFLOW_SANDBOX_SOCKET", None)
                os.environ.pop("WORKFLOW_SANDBOX_SESSION", None)
                if server is not None:
                    try:
                        server.shutdown_children()
                    finally:
                        try:
                            if thread is not None and thread.ident is not None:
                                server.shutdown()
                                thread.join()
                        finally:
                            server.server_close()
                    require(not server.root.failures,
                            "required process cleanup failed: " + "; ".join(server.root.failures))
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, previous)


def start_process(argv, *, cwd, env, stdout, stderr):
    environment = os.environ.copy() if env is None else env
    if environment.get("WORKFLOW_SANDBOX_SOCKET") and environment.get("WORKFLOW_SANDBOX_SESSION"):
        return SandboxProcess(argv, cwd=cwd, env=environment, stdout=stdout, stderr=stderr)
    require(not isinstance(argv, SandboxedCommand), "protected execution requires the owned sandbox launcher")
    return OwnedProcess(argv, cwd=cwd, env=environment, stdout=stdout, stderr=stderr)


def sandbox_command(argv, protected, literal_paths=()):
    sandbox = Path("/usr/bin/sandbox-exec")
    require(sys.platform == "darwin" and sandbox.is_file(),
            "immutable verification requires macOS sandbox-exec; unavailable")
    protected = tuple(dict.fromkeys(str(physical_path(path)) for path in protected))
    literal_paths = tuple(dict.fromkeys(str(physical_path(path, entry=True)) for path in literal_paths))
    paths = " ".join(f"(subpath {json.dumps(path, ensure_ascii=False)})" for path in protected)
    paths += " " + " ".join(f"(literal {json.dumps(path, ensure_ascii=False)})" for path in literal_paths)
    return SandboxedCommand([str(sandbox), "-p", f"(version 1)(allow default)(deny file-write* {paths})", *argv],
                            protected, literal_paths)


class PreparedCheck(NamedTuple):
    definition: dict[str, object]
    directory: Path
    environment: dict[str, str]
    record: dict[str, object]
    protected: tuple[str, ...]
    literal_paths: tuple[str, ...]
    lookups: tuple[ProgramLookup, ...]


def prepare_check(check, cwd, index, env, substitutions, candidate_roots):
    argv = list(check["argv"])
    for token, value in substitutions.items():
        argv = [arg.replace("{" + token + "}", value) for arg in argv]
    directory = Path(cwd) / check.get("cwd", ".")
    record: dict[str, object] = {"name": check["name"], "kind": check["kind"], "argv": argv, "cwd": str(directory),
              "prepared": now(), "timeout": check["timeout"], "stdout": f"{index}.stdout",
              "stderr": f"{index}.stderr", "status": "failed", "returncode": None}
    if check["kind"] == "suite":
        record["cases"] = None
    pinned, literals, lookups = (), (), ()
    try:
        directory = physical_path(directory)
        require(inside(directory, cwd) and directory.is_dir(), "check cwd escapes checkout or is missing")
        record["cwd"] = str(directory)
        for original, expanded in zip(check["argv"], argv):
            if "{trusted}" in original:
                require(inside(physical_path(directory / argument_path(expanded)), substitutions["trusted"]),
                        "trusted checker path escapes trusted checkout")
        invocation = bind_tools(argv, directory, env, candidate_roots)
        record["argv"], record["tool"], lookups = invocation
        pinned, literals = protections(tool_paths(invocation.tool))
    except (OSError, ValueError, Rejected) as error:
        record["error"] = str(error)
    return PreparedCheck(check, directory, env, record, pinned, literals, lookups)


def run_check(prepared, evidence, protected, literals, frontier, lookups):
    check, directory, env, record, *_ = prepared
    stdout, stderr = evidence / record["stdout"], evidence / record["stderr"]
    record["started"] = now()
    process = None
    interrupted = False
    try:
        require("error" not in record, record.get("error"))
        validate_tools(frontier, lookups)
        launched = sandbox_command(record["argv"], protected, literals)
        record["sandbox_argv"] = launched
        with stdout.open("wb") as out, stderr.open("wb") as err:
            process = start_process(launched, cwd=directory, env=env, stdout=out, stderr=err)
            record["sandbox_argv"] = process.args
            try:
                record["returncode"] = process.wait(timeout=check["timeout"])
                record["status"] = "passed" if process.returncode == 0 else "failed"
            except subprocess.TimeoutExpired:
                record["status"] = "timeout"
            except KeyboardInterrupt:
                record["status"] = "interrupted"
                interrupted = True
    except (OSError, Rejected) as error:
        record["error"] = str(error)
    finally:
        if process and process.returncode is None:
            try:
                stop_process_group(process)
            except (OSError, Rejected) as error:
                record["status"], record["error"] = "failed", f"required process cleanup failed: {error}"
        stdout.touch(exist_ok=True)
        stderr.touch(exist_ok=True)
        record["finished"] = now()
        record["stdout_sha256"], record["stderr_sha256"] = digest(stdout), digest(stderr)
    if check["kind"] == "suite" and record["status"] == "passed":
        text = stdout.read_text(errors="replace") + "\n" + stderr.read_text(errors="replace")
        matches = re.findall(check["cases"]["pattern"], text)
        try:
            require(bool(matches), "check reported no case count")
            counts = [int(value) for value in matches]
            require(all(value >= check["cases"]["minimum"] for value in counts), "unexpectedly zero/insufficient cases")
            record["cases"] = counts
        except (ValueError, Rejected) as error:
            record["status"], record["error"] = "failed", str(error)
    return record, interrupted


def judge_context(control, evidence):
    paths = {name: str(evidence / name) for name in ("candidate", "trusted", "scratch", "build")}
    env = {key: value for key, value in os.environ.items() if not python_startup_variable(key)}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", HOME=str(evidence / "home"),
               WORKFLOW_CANDIDATE_ROOT=paths["candidate"], WORKFLOW_TRUSTED_ROOT=paths["trusted"],
               WORKFLOW_SCRATCH=paths["scratch"], WORKFLOW_BUILD=paths["build"])
    return control.handoff(env), paths


def adr_argv(python, tool, repo, base, candidate, *, bundled):
    # -I also removes the script directory; explicitly admit only this pinned
    # bundle so accepted-base sibling helpers remain available.
    bootstrap = ("import runpy,sys; from pathlib import Path; tool=sys.argv.pop(1); " +
                 ("sys.path.insert(0,str(Path(tool).parent)); " if bundled else "") +
                 "sys.argv[0]=tool; runpy.run_path(tool,run_name='__main__')")
    return [python, "-I", "-B", "-c", bootstrap, str(tool), "check", "--repo", str(repo),
            "--base", base, "--candidate", candidate]


def verify(args):
    if args.integration:
        require(not any((args.repo, args.base, args.candidate, args.finalize)),
                "--integration cannot override repository, base or candidate")
        prepared, _, _ = preparation(args.integration)
        args.repo = prepared["repository"]["root"]
        args.base = prepared["base"]["commit"]
        args.candidate = prepared["candidate"]["commit"]
    else:
        require(args.repo and args.base and (args.candidate or args.finalize),
                "feature verification requires --repo --base and --candidate or --finalize")
    evidence = outside(args.evidence, args.repo)
    evidence.mkdir(parents=True, exist_ok=False)
    record = {"schema": 1, "status": "running", "complete": False, "started": now(), "checks": []}
    save(evidence / "evidence.json", record)
    try:
        with sandbox_launcher():
            verify_candidate(args, evidence, record)
    except BaseException as error:
        record.update(status="failed", complete=True, finished=now(),
                      error=str(error) or "interrupted")
        save(evidence / "evidence.json", record)
        raise
    record.update(status="ready", complete=True, finished=now())
    save(evidence / "evidence.json", record)
    return record


def verify_candidate(args, evidence, record):
    repo = physical_path(args.repo)
    try:
        require(args.implementation_author.strip(), "implementation author required")
        record["implementation_author"] = args.implementation_author
        control = ControlTools(repo)
        record["control_tools"] = control.identities
        base = commit(control, repo, args.base)
        candidate = commit(control, repo, finalize(control, repo) if args.finalize else args.candidate)
        record.update(base=base, candidate=candidate, **{
            key: value for key, value in revision(control, repo, candidate).items() if key != "commit"})
        if args.integration:
            prepared, prepared_control, integration = preparation(args.integration)
            require(prepared_control.identities == control.identities, "integration control tools changed")
            require(prepared["candidate"] == revision(control, repo, candidate),
                    "prepared candidate changed")
            record.update(schema=2, integration=integration, remote_base=prepared["remote_base"]["commit"])
        require(base != candidate and descendant(control, repo, base, candidate),
                "candidate must strictly descend from accepted base")
        changed = control.git(repo, "diff", "--no-renames", "--name-only", "-z", base, candidate).stdout.rstrip("\0").split("\0")
        require(changed != [""], "candidate contains zero changed files")
        if (repo / ".jj").exists():
            active = control.jj("--ignore-working-copy", "--at-op=@", "-R", repo,
                                "log", "-r", f"working_copies() & {candidate}", "--no-graph", "-T", "commit_id").stdout.strip()
            require(not active, "candidate is still a live jj working-copy revision; finalize it first")
            conflicts = control.jj("--ignore-working-copy", "--at-op=@", "-R", repo,
                                   "log", "-r", candidate, "--no-graph", "-T", "conflict").stdout.strip()
            require(conflicts == "false", "candidate contains unresolved jj conflicts")
        sources = [repo]
        if args.integration:
            sources.extend(Path(offer["source"]["path"]) for offer in prepared["offers"])
        plan, provenance = read_plan(control, args, repo, base)
        for source in sources[1:]:
            if args.plan:
                outside(args.plan, source)
            if args.adr_tool:
                outside(args.adr_tool, source)
            for path in plan.get("inputs", []):
                outside(path, source)
        record.update(plan=plan, plan_identity=provenance, verifier=path_identity(__file__),
                      toolchains={"python": sys.version, "git": control.git_command("--version").stdout.strip()})
        if (repo / ".jj").exists():
            record["toolchains"]["jj"] = control.jj("--version").stdout.strip()
        private_clone(control, repo, evidence / "candidate", candidate)
        private_clone(control, repo, evidence / "trusted", base)
        root, trusted = evidence / "candidate", evidence / "trusted"
        adr_bases = list(dict.fromkeys((base, record.get("remote_base", base))))
        record["adr_bases"] = adr_bases
        for adr_base in adr_bases:
            control.git(root, "fetch", "--no-tags", "--no-write-fetch-head", control.gitdir(repo), adr_base)
        protected = GATES | set(plan.get("protected_paths", []))
        if provenance["kind"] == "base":
            protected.add(provenance["path"])
        upgrades = sorted(path for path in changed if any(path == gate or path.startswith(gate.rstrip("/") + "/") for gate in protected))
        record["gate_changes"] = upgrades
        require(not upgrades or plan.get("upgrade_checks"), "gate changes require trusted independent upgrade_checks")
        for check in plan.get("upgrade_checks", []):
            code_arguments = check["argv"][1:] if len(check["argv"]) > 1 else check["argv"]
            trusted_arguments = [arg for arg in code_arguments if "{trusted}" in arg or
                                  (Path(argument_path(arg)).is_absolute() and
                                   not any(bound_inside(path_binding(argument_path(arg)), source)
                                           for source in (root, repo)))]
            require(trusted_arguments, "upgrade check must name trusted/base or external regression code")
        tool = evidence / "adr.py"
        if args.adr_tool:
            raw_tool, record["adr_tool"] = external_file(args.adr_tool, repo)
            tool.write_bytes(raw_tool)
        else:
            tool = trusted / "tooling/adr.py"
            record["adr_tool"] = {"kind": "base", "commit": base, "path": "tooling/adr.py", "sha256": digest(tool)}
        record["adr_tool"]["retained_path"] = str(tool)
        record["inputs"] = [path_identity(path) for path in plan.get("inputs", [])]
        for name in ("scratch", "build", "home"):
            (evidence / name).mkdir()
        env, substitutions = judge_context(control, evidence)
        checks = [(dict(name="adr" if index == 0 else "adr-remote", kind="operation",
                        argv=adr_argv(sys.executable, tool, root, adr_base, candidate, bundled=not args.adr_tool),
                        cwd=".", timeout=30), trusted) for index, adr_base in enumerate(adr_bases)]
        checks += [(dict(check, kind="suite"), trusted) for check in plan["checks"]]
        checks += [(dict(check, kind="suite"), trusted) for check in plan.get("upgrade_checks", [])] if upgrades else []
        protected_files, file_literals = protections(external_identities(record))
        control_files, control_literals = control.protection
        protected_inputs = [root, trusted, tool, *protected_files, *control_files]
        if args.integration:
            protected_inputs.extend((repo, prepared["repository"]["common"]))
        literals = [*file_literals, *control_literals]
        prepared = [prepare_check(check, cwd, index, env, substitutions, [root, *sources])
                    for index, (check, cwd) in enumerate(checks)]
        # No check runs until the entire selected execution frontier is admitted.
        rejected = next((check for check in prepared if "error" in check.record), None)
        frontier = [*record["control_tools"].values(),
                    *(check.record["tool"] for check in prepared if "tool" in check.record)]
        lookups = []
        for check in prepared:
            protected_inputs.extend(check.protected)
            literals.extend(check.literal_paths)
            lookups.extend(check.lookups)
        clean(control, root, candidate)
        for check in ([rejected] if rejected else prepared):
            result, interrupted = run_check(check, evidence, protected_inputs, literals, frontier, lookups)
            record["checks"].append(result)
            save(evidence / "evidence.json", record)
            require(result["status"] == "passed", f"check {result['name']} {result['status']}: {result.get('error', '')}")
            require(not interrupted, "verification interrupted")
            clean(control, root, candidate)
            clean(control, trusted, base)
            validate_tools(frontier, lookups)
            for item in record["inputs"]:
                validate_path_binding(item, "external verification input changed")
                require(digest(item["path"]) == item["sha256"], "external verification input changed")
        validate_external(record)
        record["status"] = "checked"
    except (Rejected, OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        record["status"], record["error"] = "failed", str(error) or "interrupted"
    finally:
        record["complete"], record["finished"] = record["status"] == "failed", now()
        save(evidence / "evidence.json", record)
    require(record["status"] == "checked", f"verification failed; retained evidence: {evidence}: {record.get('error')}")
    return record


def external_identities(record):
    yield record["verifier"]
    yield from record["inputs"]
    for key in ("plan_identity", "adr_tool"):
        if record[key]["kind"] == "external":
            yield record[key]


def validate_external(record):
    for item in external_identities(record):
        message = f"stale external input: {item['lookup_path']}"
        validate_path_binding(item, message)
        require(digest(item["path"]) == item["sha256"], message)
    validate_tools([*record["control_tools"].values(), *(check["tool"] for check in record["checks"])])


def validate_check_outputs(evidence, record):
    for check in record["checks"]:
        for stream in ("stdout", "stderr"):
            require(digest(evidence / check[stream]) == check[stream + "_sha256"], "stale check output")


def accepted_evidence(path, repo=None, *, control=None):
    evidence = outside(path, repo) if repo is not None else physical_path(path)
    record, evidence_sha256 = load_hashed(evidence / "evidence.json")
    require(record.get("schema") in (1, 2) and record.get("complete") is True and record.get("status") == "ready",
            "verification evidence is incomplete or failed")
    require(record.get("checks") and all(check["status"] == "passed" for check in record["checks"]),
            "required check evidence is missing or failed")
    adr_bases = list(dict.fromkeys((record["base"], record.get("remote_base", record["base"])) ))
    require(record.get("adr_bases") == adr_bases, "ADR baseline evidence mismatch")
    expected = ["adr"] + (["adr-remote"] if len(adr_bases) == 2 else []) + [
        c["name"] for c in record["plan"]["checks"]]
    if record["schema"] == 2:
        prepared, _, integration = preparation(record["integration"]["path"], control=control)
        require(integration == record["integration"], "stale integration evidence")
        require(record["base"] == prepared["base"]["commit"] and
                record["remote_base"] == prepared["remote_base"]["commit"] and
                {key: record[key] for key in ("candidate", "tree", "parents")} ==
                {"candidate": prepared["candidate"]["commit"], "tree": prepared["candidate"]["tree"],
                 "parents": prepared["candidate"]["parents"]}, "integration revision evidence mismatch")
    if record["gate_changes"]:
        expected += [c["name"] for c in record["plan"]["upgrade_checks"]]
    require([check["name"] for check in record["checks"]] == expected, "required check evidence mismatch")
    validate_external(record)
    require(digest(record["adr_tool"]["retained_path"]) == record["adr_tool"]["sha256"], "trusted ADR checker changed")
    validate_check_outputs(evidence, record)
    root, trusted = evidence / "candidate", evidence / "trusted"
    control = ControlTools(repo, retained=record["control_tools"], roots=(root, trusted))
    clean(control, root, record["candidate"])
    clean(control, trusted, record["base"])
    tree = control.git(root, "rev-parse", record["candidate"] + "^{tree}").stdout.strip()
    require(tree == record["tree"], "candidate tree mismatch")
    return evidence, record, control, evidence_sha256


def binding(record, evidence_sha256):
    result = {key: record[key] for key in ("base", "candidate", "tree", "parents", "implementation_author")} | {
        "plan_sha256": record["plan_identity"]["sha256"], "evidence_sha256": evidence_sha256}
    if record["schema"] == 2:
        result.update(integration=record["integration"], remote_base=record["remote_base"])
    return result


def review(args):
    _, record, _, evidence_sha256 = accepted_evidence(args.evidence)
    require(args.reviewer.strip() and args.reviewer != record["implementation_author"], "review must be independent of builder")
    require(args.scope_confirmed, "reviewer must confirm approved scope")
    require(not record["gate_changes"] or args.verifier_upgrade_reviewed,
            "reviewer must assess independent verifier upgrade evidence and criteria")
    path = Path(args.review)
    require(not path.exists(), "review artifact already exists; preserve old review and create a fresh one")
    result = {"schema": record["schema"], **binding(record, evidence_sha256), "reviewer": args.reviewer,
              "approved_scope": record["plan"]["approved_scope"], "scope_confirmed": True,
              "verifier_upgrade_reviewed": args.verifier_upgrade_reviewed, "decision": "approve", "recorded": now()}
    save(path, result)
    return result


def reviewed(path, record, evidence_sha256):
    review_record, review_sha256 = load_hashed(path)
    require(review_record.get("schema") == record["schema"] and review_record.get("decision") == "approve",
            "independent approval required")
    require(all(review_record.get(k) == v for k, v in binding(record, evidence_sha256).items()), "stale review identity")
    require(review_record.get("reviewer") and review_record["reviewer"] != record["implementation_author"], "review is not independent")
    require(review_record.get("scope_confirmed") is True and
            review_record.get("approved_scope") == record["plan"]["approved_scope"], "review scope mismatch")
    require(not record["gate_changes"] or review_record.get("verifier_upgrade_reviewed") is True,
            "verifier upgrade criteria were not independently reviewed")
    return review_sha256


def publication_identity(control, repo, endpoint):
    if endpoint.startswith("file://"):
        path_start = endpoint.find("/", len("file://"))
        if path_start == -1:
            return {"kind": "url", "endpoint": endpoint}
        local = unquote(endpoint[path_start:], errors="strict")
    elif "://" in endpoint or ":" in endpoint.split("/", 1)[0]:
        return {"kind": "url", "endpoint": endpoint}
    else:
        local = endpoint
    if local.startswith("~"):
        key = f"workflow.identity-{uuid.uuid4().hex}.path"
        local = control.git(repo, "config", "--type=path", "--get", key,
                            config=((key, local),)).stdout.removesuffix("\n")
    lookup = str((Path(repo) / local).absolute()).rstrip("/") or "/"
    locations = [str(physical_path(lookup))]
    suffixes = ("/.git", "", ".git/.git", ".git")
    for suffix in suffixes:
        candidate = Path(lookup + suffix)
        try:
            mode = candidate.stat().st_mode
        except OSError:
            continue
        if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            continue
        repository = control.git_command(
            "rev-parse", "--resolve-git-dir", candidate, ok=False)
        if repository.returncode == 0:
            gitdir = str(physical_path(repository.stdout.removesuffix("\n")))
            common = control.git_command(
                "--git-dir", gitdir, "rev-parse", "--path-format=absolute", "--git-common-dir")
            common_path = physical_path(common.stdout.removesuffix("\n"))
            info = common_path.stat()
            for location in (gitdir, str(common_path)):
                if location not in locations:
                    locations.append(location)
            return {"kind": "local", "repository_object": [info.st_dev, info.st_ino],
                    "locations": locations}
        if stat.S_ISREG(mode):
            break
    for suffix in suffixes:
        location = str(physical_path(lookup + suffix))
        if location not in locations:
            locations.append(location)
    return {"kind": "local-locator", "locations": locations}


def publication_may_share_target(recorded, current):
    if recorded["kind"] == current["kind"] == "local":
        return recorded["repository_object"] == current["repository_object"]
    local_kinds = ("local", "local-locator")
    if recorded["kind"] in local_kinds and current["kind"] in local_kinds:
        return any(location in recorded["locations"] for location in current["locations"])
    return recorded == current


class PublicationTarget(NamedTuple):
    endpoint: str
    identity: dict
    ref: str
    alias: str
    config: tuple[tuple[str, str], ...]


REMOTE_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")


def target(control, args) -> PublicationTarget:
    require(not args.branch.startswith("-") and "\n" not in args.branch, "invalid branch")
    ref = "refs/heads/" + args.branch
    control.git_command("check-ref-format", ref)
    require(args.remote and not args.remote.startswith("-") and not REMOTE_CONTROL.search(args.remote),
            "invalid remote")
    settings = control.git(
        args.repo, "config", "--null", "--get-regexp",
        r"^(remote\..*\.(url|pushurl)|url\..*\.(insteadof|pushinsteadof))$", ok=False)
    require(settings.returncode in (0, 1), "cannot inspect Git URL configuration")
    if settings.stdout:
        require(settings.stdout.endswith("\0"), "unframed Git URL configuration")
        for record in settings.stdout[:-1].split("\0"):
            key, separator, value = record.partition("\n")
            require(separator and not REMOTE_CONTROL.search(key) and not REMOTE_CONTROL.search(value),
                    "control character in Git URL configuration")

    unique = uuid.uuid4().hex
    probe = "workflow-select-" + unique
    # Git lists command-scope remotes here, but `remote get-url` rejects them.
    listing = control.git(args.repo, "remote", "-v", ok=False,
                          config=((f"remote.{probe}.url", args.remote),))
    # Reject unframed continuation lines rather than accepting a truncated URL.
    require(listing.returncode == 0 and not re.search(r"(?m)^[^\t\n]*\n", listing.stdout),
            "cannot resolve Git publication endpoint")
    name = re.escape(args.remote) + r"\t"
    selected = name if re.search(r"(?m)^" + name, listing.stdout) else probe + r"\t"
    if selected == name:
        overrides = control.git(
            args.repo, "config", "--null", "--name-only", "--get-regexp",
            r"^remote\." + re.escape(args.remote) +
            r"\.(uploadpack|receivepack|proxy|proxyauthmethod|vcs|serveroption|mirror)$", ok=False)
        require(overrides.returncode in (0, 1), "cannot inspect named-remote transport settings")
        require(not overrides.stdout, "unsupported named-remote transport override")
    endpoints = re.findall(r"(?m)^" + selected + r"([^\n]*) \(push\)$", listing.stdout)
    require(len(endpoints) == 1, "Git publication endpoint missing or ambiguous")
    endpoint, = endpoints
    require(endpoint and not endpoint.startswith("-") and not REMOTE_CONTROL.search(endpoint),
            "invalid Git publication endpoint")

    # Explicit pushurl suppresses pushInsteadOf. Git rewrites the opaque URL
    # once via insteadOf, so caller rules cannot rewrite the resulting endpoint.
    alias = "workflow-publish-" + unique
    opaque = "workflow-endpoint:" + unique
    config = ((f"url.{endpoint}.insteadOf", opaque),
              (f"remote.{alias}.url", opaque), (f"remote.{alias}.pushurl", opaque))
    return PublicationTarget(endpoint, publication_identity(control, args.repo, endpoint), ref, alias, config)


def remote_head(control, repo, publication: PublicationTarget):
    output = control.git(repo, "ls-remote", "--exit-code", publication.alias, publication.ref,
                         config=publication.config).stdout
    head, _, ref = output.removesuffix("\n").partition("\t")
    require(ref == publication.ref and IDENTITY.fullmatch(head), "remote target missing or ambiguous")
    return head


def remote_relation(control, repo, publication: PublicationTarget, head, candidate):
    if head == candidate:
        return "current"
    # Fetch only into object storage, never move the task's branch or jj revision.
    # The ref may move after advertisement, leaving head unavailable locally.
    try:
        control.git(repo, "fetch", "--no-tags", "--no-write-fetch-head", publication.alias,
                    publication.ref, config=publication.config)
        return "integrated" if descendant(control, repo, candidate, head) else "not-integrated"
    except (Rejected, OSError, subprocess.SubprocessError) as error:
        raise AncestryUnknown(str(error)) from error


def jj_read(control, repo, *args):
    return control.jj("--ignore-working-copy", "--at-op=@", "-R", repo,
                      "--config", "git.auto-local-bookmark=false",
                      "--config", "git.abandon-unreachable-commits=false",
                      "--config", "experimental-advance-branches.enabled-branches=[]", *args)


def jj_id(control, repo, expression):
    output = jj_read(control, repo, "log", "-r", expression, "--no-graph",
                     "-T", 'commit_id ++ "\\n"').stdout.splitlines()
    require(len(output) == 1 and IDENTITY.fullmatch(output[0]), "revision is missing, conflicted or ambiguous")
    return output[0]


def revision(control, repo, oid):
    key = control.object_key(repo, oid)
    if key not in control.revisions:
        commit(control, repo, oid)
        values = control.git(repo, "show", "-s", "--format=%T%n%P", oid).stdout.splitlines()
        control.revisions[key] = {"commit": oid, "tree": values[0],
                                  "parents": values[1].split() if len(values) > 1 else []}
    return control.revisions[key]


def object_binding(path):
    path = physical_path(path)
    info = path.stat()
    return {"path": str(path), "object": [info.st_dev, info.st_ino]}


def repository_binding(control, repo, git_only=False):
    root = physical_path(repo)
    common = physical_path(control.git(
        root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip())
    result = {"kind": "git" if git_only else "jj", "root": str(root),
              "root_identity": object_binding(root), "common": str(common),
              "common_identity": object_binding(common)}
    if git_only:
        require(not (root / ".jj").exists() and not (common.parent / ".jj").exists(),
                "--git-only is not allowed in a jj repository")
        require(control.git(root, "rev-parse", "--show-toplevel").stdout.strip() == str(root),
                "Git-only integration requires the actual central worktree root")
    else:
        require((root / ".jj" / "repo").is_dir() and not (root / ".jj" / "repo").is_symlink(),
                "integration requires the central default, not a linked jj workspace")
        require(physical_path(jj_read(control, root, "root").stdout.strip()) == root,
                "integration requires the actual jj root")
        require(not (root / ".jj").is_symlink(), "default jj metadata may not be a symlink")
        result["jj_repository"] = object_binding(root / ".jj" / "repo")
        result["jj_workspace"] = object_binding(root / ".jj" / "working_copy")
        result["workspace"] = "default"
        require(jj_id(control, root, "@") == jj_id(control, root, "default@"),
                "integration requires the default jj workspace")
    return result


def workflow_state(repository):
    return Path(repository["common"]) / "honey-workflow"


def state_directory(path):
    if not path.exists():
        state_directory(path.parent)
        path.mkdir(exist_ok=True)
        descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    return path


@contextlib.contextmanager
def integration_lock(repository):
    state = workflow_state(repository)
    state_directory(state)
    with (state / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield state


def local_main(control, prepared):
    repo = prepared["repository"]["root"]
    branch = prepared["branch"]
    if prepared["repository"]["kind"] == "jj":
        return jj_id(control, repo, "bookmarks(exact:" + json.dumps(branch) + ")")
    return commit(control, repo, control.git(repo, "rev-parse", "refs/heads/" + branch).stdout.strip())


def backing_main(control, prepared, expected):
    value = control.git(prepared["repository"]["root"], "rev-parse", "--verify",
                        "refs/heads/" + prepared["branch"], ok=False)
    require(value.returncode == 0 and value.stdout.strip() == expected,
            "backing Git main differs from accepted local main")


def untrack_main(control, repo, branch):
    # No --remote filter: all existing associations must stop owning local main.
    jj_read(control, repo, "bookmark", "untrack", "exact:" + branch)


def finalized(control, repo, oid):
    value = revision(control, repo, oid)
    if (Path(repo) / ".jj").exists():
        require(not jj_read(control, repo, "log", "-r", f"working_copies() & {oid}", "--no-graph",
                            "-T", "commit_id").stdout.strip(),
                "candidate is still a live jj working-copy revision; finalize it first")
        require(jj_read(control, repo, "log", "-r", oid, "--no-graph", "-T", "conflict").stdout == "false",
                f"unresolved jj conflicts: {oid}")
    return value


def import_head(control, repository, source, oid, ref):
    repo = repository["root"]
    source_control = ControlTools(source)
    value = finalized(source_control, source, oid)
    provenance = {"source": object_binding(source), "git": object_binding(source_control.gitdir(source)),
                  "revision": value, "ref": ref}
    control.git(repo, "fetch", "--no-tags", "--no-write-fetch-head", source_control.gitdir(source),
                f"{oid}:{ref}")
    if repository["kind"] == "jj":
        jj_read(control, repo, "git", "import")
        require(jj_id(control, repo, oid) == oid, "selected head is not visible in central jj history")
    require(revision(control, repo, oid) == value, "imported revision identity changed")
    return provenance


def observe_head(control, prepared, publication, oid, ref):
    repo = prepared["repository"]["root"]
    control.git(repo, "fetch", "--no-tags", "--no-write-fetch-head", publication.alias,
                f"{publication.ref}:{ref}", config=publication.config)
    require(control.git(repo, "rev-parse", ref).stdout.strip() == oid,
            "remote moved during observation; prepare again")
    if prepared["repository"]["kind"] == "jj":
        # Import an exact observation, never fetch a possibly different configured
        # origin URL and label that result as the publication endpoint.
        listing = control.git(repo, "remote", "-v").stdout
        for line in listing.splitlines():
            match = re.fullmatch(r"([^\t]+)\t(.*) \(fetch\)", line)
            if match and publication_may_share_target(
                    publication.identity, publication_identity(control, repo, match[2])):
                observer = "refs/remotes/" + match[1] + "/" + prepared["branch"]
                control.git(repo, "update-ref", observer, oid)
        jj_read(control, repo, "git", "import")


def check_adr_dates(control, repo, bases, candidate):
    accepted = set()
    for base in bases:
        accepted.update(control.git(repo, "ls-tree", "-r", "--name-only", "-z", base,
                                    "--", "docs/adr").stdout.split("\0"))
    paths = control.git(repo, "ls-tree", "-r", "--name-only", "-z", candidate,
                        "--", "docs/adr").stdout.split("\0")
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    for path in paths:
        if path not in accepted and re.fullmatch(r"docs/adr/[0-9]{4,}/README\.md", path):
            text = control.git(repo, "show", f"{candidate}:{path}").stdout
            date = re.search(r"""(?m)^recorded:\s*["']?(\d{4}-\d{2}-\d{2})["']?\s*$""", text)
            require(date and date[1] == today,
                    f"{path}: recorded must match actual first-main acceptance/publication date {today}")


def pending_promotion(state, transaction=None):
    for path in (state / "transactions").glob("*/promotion-intent.json"):
        if path.parent.name != transaction and not (path.parent / "local.json").exists():
            raise Rejected(f"pending default transition must be reconciled first: {path}")


def integrate(args):
    repo = physical_path(args.repo)
    control = ControlTools(repo, need_jj=not args.git_only,
                           roots=tuple(physical_path(source) for source, _ in args.head))
    repository = repository_binding(control, repo, args.git_only)
    with integration_lock(repository) as state:
        pending_promotion(state)
        transaction = uuid.uuid4().hex
        directory = state_directory(state / "transactions" / transaction)
        prepared = {"schema": 2, "transaction": transaction, "repository": repository,
                    "branch": args.branch, "selector": args.remote, "created": now(),
                    "control_tools": control.identities}
        base = commit(control, repo, args.base)
        require(local_main(control, prepared) == base, "stale local main; integrate from current accepted main")
        if repository["kind"] == "jj":
            untrack_main(control, repo, args.branch)
        prepared["default"] = read_default(control, prepared, base)
        publication = target(control, argparse.Namespace(repo=str(repo), remote=args.remote, branch=args.branch))
        prepared["publication"] = {"endpoint": publication.endpoint, "identity": publication.identity,
                                   "ref": publication.ref}
        remote = remote_head(control, repo, publication)
        observe_head(control, prepared, publication, remote, f"refs/remotes/honey-{transaction}/published")
        prepared["base"] = revision(control, repo, base)
        prepared["remote_base"] = revision(control, repo, remote)
        offers = []
        for index, (source, oid) in enumerate(args.head):
            source = physical_path(source)
            offers.append(import_head(control, repository, source, oid,
                                      f"refs/remotes/honey-{transaction}/offer-{index}"))
        prepared["offers"] = offers
        require(offers or (remote != base and descendant(control, repo, base, remote)),
                "select finalized offers, or an observed remote that advances local main")
        inputs = list(dict.fromkeys([base, *(offer["revision"]["commit"] for offer in offers), remote]))
        parents = [oid for oid in inputs if not any(
            oid != other and descendant(control, repo, oid, other) for other in inputs)]
        if len(parents) == 1:
            candidate = parents[0]
        elif repository["kind"] == "jj":
            description = "Honey integration " + transaction
            jj_read(control, repo, "new", "--no-edit", *parents, "-m", description)
            candidate = jj_id(control, repo, "description(exact:" + json.dumps(description + "\n") + ")")
            jj_read(control, repo, "bookmark", "create", "honey/integration/" + transaction, "-r", candidate)
            require(jj_read(control, repo, "log", "-r", candidate, "--no-graph",
                            "-T", "conflict").stdout == "false",
                    f"integration conflict preserved at {candidate}; resolve separately and prepare again")
        else:
            checkout = directory / "combine"
            private_clone(control, repo, checkout, parents[0])
            combined = control.git_command("-C", checkout, "merge", "--no-ff", "--no-edit",
                                           "--no-autostash", *parents[1:], ok=False)
            require(combined.returncode == 0, f"integration conflict preserved in {checkout}: {combined.stderr}")
            candidate = control.git_command("-C", checkout, "rev-parse", "HEAD").stdout.strip()
            control.git(repo, "fetch", "--no-tags", "--no-write-fetch-head", checkout,
                        f"{candidate}:refs/remotes/honey-{transaction}/combined")
        prepared["candidate"] = finalized(control, repo, candidate)
        require(candidate != base and all(descendant(control, repo, oid, candidate) for oid in inputs),
                "integration must advance and contain local main, remote and every selected head")
        require(prepared["candidate"]["tree"] != prepared["base"]["tree"], "integration contains zero changed files")
        check_adr_dates(control, repo, (base, remote), candidate)
        if repository["kind"] == "jj":
            pin = "honey/integration/" + transaction
            if len(parents) == 1:
                jj_read(control, repo, "bookmark", "create", pin, "-r", candidate)
            prepared["pin"] = pin
        else:
            prepared["pin"] = f"refs/honey/integration/{transaction}"
            control.git(repo, "update-ref", prepared["pin"], candidate, "0" * len(candidate))
        require(local_main(control, prepared) == base and
                read_default(control, prepared, base) == prepared["default"],
                "default or local main changed during preparation")
        require(repository_binding(control, repo, args.git_only) == repository, "repository binding changed")
        path = directory / "prepared.json"
        save(path, prepared)
        return {"integration": str(path), "transaction": transaction, "base": base,
                "remote_base": remote, "candidate": candidate, "tree": prepared["candidate"]["tree"],
                "parents": prepared["candidate"]["parents"], "state": str(directory),
                "lock": str(state / "lock")}


def preparation(path, *, control=None):
    path = physical_path(path)
    value, sha256 = load_hashed(path)
    require(isinstance(value, dict) and value.get("schema") == 2, "schema2 prepared integration required")
    require(isinstance(value.get("transaction"), str) and re.fullmatch(r"[a-f0-9]{32}", value["transaction"]),
            "invalid integration transaction")
    repository = value["repository"]
    require(repository["kind"] in ("jj", "git"), "invalid repository kind")
    expected = workflow_state(repository) / "transactions" / value["transaction"] / "prepared.json"
    require(path == expected and not path.is_symlink(), "prepared integration is outside canonical state")
    if control is None:
        control = ControlTools(repository["root"], retained=value["control_tools"])
    else:
        require(control.identities == value["control_tools"], "integration control tools changed")
        validate_tools(control.identities.values())
    require(repository_binding(control, repository["root"], repository["kind"] == "git") == repository,
            "central repository or default identity changed")
    revisions = {}
    for item in (value["base"], value["remote_base"], value["candidate"],
                 *(offer["revision"] for offer in value["offers"])):
        oid = item["commit"]
        if oid not in revisions:
            revisions[oid] = revision(control, repository["root"], oid)
        require(revisions[oid] == item, "prepared revision changed")
    candidate = value["candidate"]["commit"]
    pin = (jj_id(control, repository["root"], "bookmarks(exact:" + json.dumps(value["pin"]) + ")")
           if repository["kind"] == "jj" else
           control.git(repository["root"], "rev-parse", value["pin"]).stdout.strip())
    require(pin == candidate, "integration retention pin changed")
    finalized(control, repository["root"], candidate)
    binding = {"path": str(path), "sha256": sha256, "transaction": value["transaction"],
               "repository": repository}
    return value, control, binding


def tree_manifest(control, repo, oid):
    key = control.object_key(repo, oid)
    if key in control.trees:
        return control.trees[key]
    result = {}
    for entry in control.git(repo, "ls-tree", "-r", "-z", oid).stdout.split("\0"):
        if entry:
            metadata, name = entry.split("\t", 1)
            mode, kind, object_id = metadata.split()
            require(kind == "blob" and mode in ("100644", "100755", "120000"),
                    "unsupported default materialization (submodule or special entry)")
            result[name] = [mode, object_id]
    control.trees[key] = result
    return result


def footprint(path):
    # Conservative also on case-sensitive filesystems. It covers APFS case and
    # normalization aliases without following ignored symlinks or their targets.
    return unicodedata.normalize("NFD", path).casefold().rstrip("/")


def manifest(control, repo, oid, candidate=None):
    expected = tree_manifest(control, repo, oid)
    future = tree_manifest(control, repo, candidate) if candidate and candidate != oid else expected
    tracked = tuple(footprint(name) for name in expected.keys() | future.keys())
    actual, passthrough = {}, []
    directories = {str(parent) for name in expected for parent in Path(name).parents if str(parent) != "."}
    algorithm = "sha256" if len(oid) == 64 else "sha1"
    def walk(directory):
        with os.scandir(directory) as entries:
            for entry in entries:
                relative = str(Path(entry.path).relative_to(repo))
                if directory == Path(repo) and entry.name in (".git", ".jj"):
                    continue
                info = entry.stat(follow_symlinks=False)
                is_directory = stat.S_ISDIR(info.st_mode)
                if relative not in expected and relative not in directories:
                    classification = control.git(
                        repo, "--work-tree", repo, "-c", "core.bare=false", "check-ignore",
                        "--no-index", "--quiet", "--", relative + ("/" if is_directory else ""), ok=False)
                    require(classification.returncode in (0, 1), "cannot classify live default ignore policy")
                    ignored = classification.returncode == 0
                    require(ignored or is_directory, f"default has nonignored untracked work: {relative}")
                    key = footprint(relative)
                    label = "ignored" if ignored else "untracked directory"
                    require(not any(key == name or name.startswith(key + "/") or key.startswith(name + "/")
                                    for name in tracked), f"{label} default path collides with checkout: {relative}")
                    require(stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode) or is_directory,
                            f"unsupported ignored entry: {relative}")
                    item = {"kind": "ignored" if ignored else "empty-directory", "path": relative,
                            "object": [info.st_dev, info.st_ino], "mode": info.st_mode}
                    if ignored:
                        item.update(mtime=info.st_mtime_ns, ctime=info.st_ctime_ns)
                        if stat.S_ISLNK(info.st_mode):
                            item["target"] = os.readlink(entry.path)
                    passthrough.append(item)
                    if ignored:
                        continue
                if is_directory:
                    # Nonignored directories are metadata only if every child
                    # is another such directory or an already-safe ignored root.
                    walk(Path(entry.path))
                    continue
                h = hashlib.new(algorithm)
                if stat.S_ISLNK(info.st_mode):
                    raw = os.fsencode(os.readlink(entry.path))
                    h.update(f"blob {len(raw)}\0".encode())
                    h.update(raw)
                    mode = "120000"
                else:
                    require(stat.S_ISREG(info.st_mode), f"unsupported live default entry: {relative}")
                    h.update(f"blob {info.st_size}\0".encode())
                    with open(entry.path, "rb") as stream:
                        require(os.path.samestat(info, os.fstat(stream.fileno())), "default changed during scan")
                        for block in iter(lambda: stream.read(1024 * 1024), b""):
                            h.update(block)
                        after = os.fstat(stream.fileno())
                    require((info.st_size, info.st_mtime_ns, info.st_ctime_ns) ==
                            (after.st_size, after.st_mtime_ns, after.st_ctime_ns), "default changed during scan")
                    mode = "100755" if info.st_mode & 0o111 else "100644"
                actual[relative] = [mode, h.hexdigest()]
    walk(Path(repo))
    require(actual == expected, "default has dirty or missing tracked files")
    if passthrough:
        policy = lambda values: {name: value for name, value in values.items() if Path(name).name == ".gitignore"}
        require(policy(expected) == policy(future),
                "tracked ignore-policy changes with protected local paths require explicit resolution")
    return {"source": hashlib.sha256(json.dumps(actual, sort_keys=True).encode()).hexdigest(),
            "passthrough": sorted(passthrough, key=lambda item: item["path"])}


def read_default(control, prepared, accepted):
    repository, repo = prepared["repository"], prepared["repository"]["root"]
    require(repository_binding(control, repo, repository["kind"] == "git") == repository,
            "default repository identity changed")
    if repository["kind"] == "jj":
        oid = jj_id(control, repo, "@")
        value = revision(control, repo, oid)
        require(len(value["parents"]) == 1, "default must be an empty single-parent revision")
        parent = value["parents"][0]
        require(value["tree"] == revision(control, repo, parent)["tree"], "default revision is nonempty")
        require(descendant(control, repo, parent, accepted), "default parent is unrelated to accepted local main")
        require(jj_read(control, repo, "log", "-r", oid, "--no-graph", "-T", "conflict").stdout == "false",
                "default revision is conflicted")
        require(jj_read(control, repo, "sparse", "list").stdout.strip() == ".", "sparse default is unsupported")
        working = jj_read(control, repo, "debug", "working-copy").stdout
        operation = re.search(r'Current operation: OperationId\("([0-9a-f]+)"\)', working)
        tree = re.search(r'Resolved\(TreeId\("([0-9a-f]+)"\)\)', working)
        require(operation and tree and tree[1] == value["tree"], "default working-copy state is stale or unsupported")
        recorded = jj_id(control, repo, "at_operation(" + operation[1] + ", @)")
        require(recorded == oid, "default workspace is stale")
        state = {"revision": value, "working_copy_operation": operation[1]}
    else:
        oid = control.git(repo, "rev-parse", "HEAD").stdout.strip()
        require(oid == accepted and control.git(repo, "symbolic-ref", "HEAD").stdout.strip() ==
                "refs/heads/" + prepared["branch"], "Git-only default must be on accepted local main")
        for entry in control.git(repo, "worktree", "list", "--porcelain", "-z").stdout.split("\0\0"):
            fields = dict(field.split(" ", 1) for field in entry.split("\0") if " " in field)
            if fields.get("branch") == "refs/heads/" + prepared["branch"]:
                require(physical_path(fields["worktree"]) == Path(repo),
                        "accepted branch is also checked out in another Git worktree")
        state = {"revision": revision(control, repo, oid)}
        parent = oid
    state["manifest"] = manifest(control, repo, oid, prepared.get("candidate", {}).get("commit"))
    if (Path(repo) / ".git").exists():
        if repository["kind"] == "jj":
            backing_main(control, prepared, local_main(control, prepared))
        require(control.git(repo, "rev-parse", "HEAD").stdout.strip() == parent,
                "colocated Git HEAD differs from default parent")
        require(not control.git(repo, "ls-files", "--unmerged").stdout, "default index is unmerged")
        require(not control.git(repo, "diff", "--cached", "--quiet", parent, ok=False).returncode,
                "default has staged index changes")
        flags = control.git(repo, "ls-files", "-v", "-z").stdout.split("\0")
        require(all(not entry or entry.startswith("H ") for entry in flags),
                "default index has unsupported skip-worktree or assume-unchanged state")
        state["git_head"] = parent
        state["index"] = control.git(repo, "ls-files", "--stage", "-z").stdout
        gitdir = control.gitdir(repo)
        require(not any((gitdir / name).exists() for name in
                        ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "index.lock")),
                "default has an in-progress Git operation")
    return state


def selected_target(control, prepared, selector=None, *, observed=None):
    publication = target(control, argparse.Namespace(repo=prepared["repository"]["root"],
                         branch=prepared["branch"], remote=selector or prepared["selector"]))
    pinned = prepared["publication"]
    require(publication.ref == pinned["ref"] and publication_may_share_target(pinned["identity"], publication.identity),
            "publication target changed; prepare a new integration")
    if observed is not None:
        # Only the synthetic transport alias and its config nonce may differ.
        require((publication.endpoint, publication.identity, publication.ref) ==
                (observed.endpoint, observed.identity, observed.ref),
                "publication binding changed since remote observation; run land again")
    return publication


def landing_approval(args, integration, control):
    evidence, record, checked_control, evidence_sha256 = accepted_evidence(
        args.evidence, integration["repository"]["root"], control=control)
    require(record["schema"] == 2 and record["integration"] == integration,
            "feature-only evidence cannot publish; verify the prepared integration")
    require(control.identities == checked_control.identities, "landing controls differ from verification")
    review_path = physical_path(args.review, entry=True)
    review_sha256 = reviewed(review_path, record, evidence_sha256)
    bindings = {"schema": 2, "integration": integration,
                "evidence": {"path": str(evidence), "sha256": evidence_sha256},
                "review": {"path": str(review_path), "sha256": review_sha256}}
    return evidence, record, bindings


def adr_recheck(control, record, retained):
    controls, control_literals = control.protection
    env, paths = judge_context(control, retained)
    for check in record["checks"]:
        if check["kind"] != "operation":
            continue
        files, literals = protections((*external_identities(record), *tool_paths(check["tool"])))
        command(sandbox_command(check["argv"], [paths["candidate"], paths["trusted"],
                record["integration"]["repository"]["root"], record["integration"]["repository"]["common"],
                *controls, *files], (*control_literals, *literals)), cwd=paths["trusted"], env=env)
    validate_external(record)


def same_promoted_default(current, sealed):
    # Writable jj observations can advance this op without changing the accepted checkout.
    return current.keys() == sealed.keys() and all(
        name == "working_copy_operation" or current[name] == value for name, value in sealed.items())


def validated_promotion(receipt_path, prepared, control, bindings):
    receipt, sha256 = load_hashed(receipt_path)
    require(all(receipt.get(key) == value for key, value in bindings.items()), "stale local promotion receipt")
    candidate = prepared["candidate"]["commit"]
    require(local_main(control, prepared) == candidate and
            same_promoted_default(read_default(control, prepared, candidate), receipt["after"]),
            "local promotion changed")
    backing_main(control, prepared, candidate)
    return sha256


def same_passthrough(before, after):
    return before["manifest"]["passthrough"] == after["manifest"]["passthrough"]


def promote(directory, prepared, control, bindings, confirm_approval, *, externally_present):
    intent_path, receipt_path = directory / "promotion-intent.json", directory / "local.json"
    repo, kind = prepared["repository"]["root"], prepared["repository"]["kind"]
    base, candidate = prepared["base"]["commit"], prepared["candidate"]["commit"]
    if receipt_path.exists():
        validated_promotion(receipt_path, prepared, control, bindings)
        return receipt_path
    if intent_path.exists():
        intent = load(intent_path)
        require(all(intent.get(key) == value for key, value in bindings.items()), "stale promotion intent")
    else:
        require(local_main(control, prepared) == base and
                read_default(control, prepared, base) == prepared["default"],
                "default or local main changed since preparation")
        check_adr_dates(control, repo, (base, prepared["remote_base"]["commit"]), candidate)
        before = prepared["default"]
        recovery = "honey/recovery/" + before["revision"]["commit"]
        if kind == "jj":
            existing = jj_read(control, repo, "log", "-r", "present(bookmarks(exact:" + json.dumps(recovery) + "))",
                               "--no-graph", "-T", "commit_id").stdout.strip()
            require(not existing or existing == before["revision"]["commit"], "recovery bookmark changed")
            if not existing:
                jj_read(control, repo, "bookmark", "create", recovery, "-r", before["revision"]["commit"])
            description = "Honey default successor " + prepared["transaction"]
            expression = "description(exact:" + json.dumps(description + "\n") + ")"
            existing = jj_read(control, repo, "log", "-r", expression, "--no-graph",
                               "-T", 'commit_id ++ "\\n"').stdout.splitlines()
            require(len(existing) <= 1, "multiple owned successors; preserve and inspect")
            if existing:
                successor = existing[0]
            else:
                jj_read(control, repo, "new", "--no-edit", candidate, "-m", description)
                successor = jj_id(control, repo, expression)
        else:
            recovery = "refs/" + recovery
            existing = control.git(repo, "rev-parse", "--verify", recovery, ok=False)
            require(existing.returncode != 0 or existing.stdout.strip() == base, "recovery ref changed")
            if existing.returncode:
                control.git(repo, "update-ref", recovery, base, "0" * len(base))
            successor = None
        intent = {**bindings, "before": before, "successor": successor,
                  "recovery": recovery, "externally_present": externally_present, "started": now()}
        confirm_approval()
        save(intent_path, intent)
    main = local_main(control, prepared)
    require(main in (base, candidate), "local main changed during promotion")
    if kind == "jj":
        successor = intent["successor"]
        workspaces = jj_read(control, repo, "workspace", "list", "-T",
                             'name ++ " " ++ target.commit_id() ++ "\\n"').stdout.splitlines()
        require(all(name == "default" or oid != successor
                    for name, oid in (line.rsplit(" ", 1) for line in workspaces)),
                "owned successor is active in another workspace")
        require(revision(control, repo, successor)["parents"] == [candidate] and
                revision(control, repo, successor)["tree"] == prepared["candidate"]["tree"],
                "owned successor changed")
        active = jj_id(control, repo, "@")
        if active == intent["before"]["revision"]["commit"]:
            require(main == base and read_default(control, prepared, base) == intent["before"],
                    "default changed before activation")
            # This guard is secondary to writer handoff and the complete live
            # preflight. Normal jj edit can snapshot a nonparticipating editor.
            guarded = (successor + " & roots(ancestors(@ & " + active + ")):: & "
                       "roots(ancestors(bookmarks(exact:" + json.dumps(prepared["branch"]) + ") & " + base + "))::")
            confirm_approval()
            control.jj("--at-op=@", "-R", repo, "--config", "snapshot.auto-update-stale=false",
                       "--config", "experimental-advance-branches.enabled-branches=[]", "edit", guarded)
        if main == base:
            check_adr_dates(control, repo, (base, prepared["remote_base"]["commit"]), candidate)
        after = read_default(control, prepared, candidate)
        require(after["revision"]["commit"] == successor, "default is not the exact owned successor")
        require(same_passthrough(intent["before"], after),
                "protected local paths changed before moving or exporting main; preserve and inspect")
        if main == base:
            confirm_approval()
            jj_read(control, repo, "bookmark", "move", "exact:" + prepared["branch"],
                    "--from", base, "--to", candidate)
        confirm_approval()
        jj_read(control, repo, "git", "export")
        require(control.git(repo, "rev-parse", "refs/heads/" + prepared["branch"]).stdout.strip() == candidate,
                "accepted local main was not exported to backing Git")
    elif main == base:
        check_adr_dates(control, repo, (base, prepared["remote_base"]["commit"]), candidate)
        require(read_default(control, prepared, base) == intent["before"], "default changed before activation")
        confirm_approval()
        control.git(repo, "merge", "--ff-only", "--no-autostash", candidate)
    require(local_main(control, prepared) == candidate, "local main changed after activation")
    backing_main(control, prepared, candidate)
    after = read_default(control, prepared, candidate)
    require(same_passthrough(intent["before"], after),
            "protected local paths changed during activation; preserve and inspect")
    if kind == "jj":
        require(after["revision"]["commit"] == intent["successor"], "default successor changed")
    confirm_approval()
    save(receipt_path, {**bindings, "before": intent["before"], "after": after,
                        "successor": intent["successor"], "recovery": intent["recovery"],
                        "externally_present": intent["externally_present"], "finished": now()})
    return receipt_path


def local_fact(path, prepared, control):
    directory = Path(path).parent
    candidate, base = prepared["candidate"]["commit"], prepared["base"]["commit"]
    main = local_main(control, prepared)
    receipt = directory / "local.json"
    intent = directory / "promotion-intent.json"
    if receipt.exists():
        value = load(receipt)
        backing_main(control, prepared, candidate)
        return ("promoted" if main == candidate and
                same_promoted_default(read_default(control, prepared, candidate), value["after"])
                else "changed"), main
    if intent.exists():
        if main in (base, candidate):
            value = load(intent)
            accepted = candidate if prepared["repository"]["kind"] == "jj" else main
            current = read_default(control, prepared, accepted)
            if main == base and current == value["before"]:
                return "promoting", main
            if (current["revision"]["commit"] == (value["successor"] or candidate) and
                    same_passthrough(value["before"], current)):
                return "promoting", main
        return "changed", main
    return ("unpromoted" if main == base and read_default(control, prepared, base) == prepared["default"]
            else "changed"), main


def result_records(path, prepared, publication):
    directory = Path(path).parent
    attempts = sorted((directory / "attempts").glob("*.json"), key=lambda item: item.stat().st_mtime_ns)
    latest = attempts[-1] if attempts else None
    receipt = directory / "local.json"
    return {"local": "unknown", "remote": "unknown", "externally_present": False,
            "head": None, "endpoint": publication.endpoint,
            "ref": publication.ref, "candidate": prepared["candidate"]["commit"],
            "integration": str(path), "transaction": prepared["transaction"], "local_main": None,
            "attempt": str(latest) if latest else None, "promotion": str(receipt) if receipt.exists() else None,
            "returncode": load(latest).get("returncode") if latest else None}


def result_facts(path, prepared, control, publication):
    result = result_records(path, prepared, publication)
    try:
        result["local"], result["local_main"] = local_fact(path, prepared, control)
    except (Rejected, OSError, subprocess.SubprocessError) as error:
        result["local"] = "changed"
        result["local_error"] = str(error)
        try:
            result["local_main"] = local_main(control, prepared)
        except (Rejected, OSError, subprocess.SubprocessError):
            pass
    return result


def remote_facts(control, prepared, publication, result):
    repo, candidate = prepared["repository"]["root"], prepared["candidate"]["commit"]
    head = remote_head(control, repo, publication)
    result["head"] = head
    relation = remote_relation(control, repo, publication, head, candidate)
    result["remote"] = relation if relation != "not-integrated" else (
        "missing" if head == prepared["remote_base"]["commit"] else "stale")
    result["externally_present"] = relation in ("current", "integrated") and (
        not result["attempt"] or bool(result["promotion"] and
                                      load(result["promotion"]).get("externally_present")))
    return relation


def check_uncertain_attempts(state, publication, head, relation):
    if relation in ("current", "integrated"):
        return
    for previous_path in (state / "transactions").glob("*/attempts/*.json"):
        previous = load(previous_path)
        if (previous.get("status") in ("publishing", "unknown") and previous.get("argv") and
                previous.get("remote_base") == head and previous.get("ref") == publication.ref and
                publication_may_share_target(previous["target_identity"], publication.identity)):
            raise Rejected("earlier publication is uncertain; inspect remote, never retry automatically")


def status(args):
    path = physical_path(args.integration)
    prepared, control, _ = preparation(path)
    with integration_lock(prepared["repository"]):
        publication = selected_target(control, prepared, args.remote)
        result = result_facts(path, prepared, control, publication)
        try:
            remote_facts(control, prepared, publication, result)
            if prepared["repository"]["kind"] == "jj":
                require(not jj_read(control, prepared["repository"]["root"], "bookmark", "list",
                                    "--tracked", "exact:" + prepared["branch"]).stdout.strip(),
                        "local main was retracked; observation cannot import")
            observe_head(control, prepared, publication, result["head"],
                         f"refs/remotes/honey-{prepared['transaction']}/status-{uuid.uuid4().hex}")
        except (Rejected, OSError, subprocess.SubprocessError) as error:
            result["error"] = str(error)
        return result


def land(args):
    with sandbox_launcher():
        return land_candidate(args)


def land_candidate(args):
    path = physical_path(args.integration)
    prepared, control, integration = preparation(path)
    repo, candidate = prepared["repository"]["root"], prepared["candidate"]["commit"]
    base, remote = prepared["base"]["commit"], prepared["remote_base"]["commit"]
    directory = path.parent
    with integration_lock(prepared["repository"]) as state:
        retained, record, bindings = landing_approval(args, integration, control)
        pending_promotion(state, prepared["transaction"])
        require(descendant(control, repo, base, candidate) and descendant(control, repo, remote, candidate),
                "candidate is not fast-forward from both accepted baselines")

        def recheck_approval():
            _, _, fresh_bindings = landing_approval(args, integration, control)
            require(fresh_bindings == bindings, "verification evidence or review changed during landing")
            if prepared["repository"]["kind"] == "jj":
                tracked = jj_read(control, repo, "bookmark", "list", "--tracked", "exact:" + prepared["branch"]).stdout
                require(not tracked.strip(), "local main was retracked; prepare again")

        def confirm_approval():
            # Local preflight and retention commands can run after full admission.
            # Reopen the pinned bytes without accepting a replacement approval.
            review = physical_path(args.review, entry=True)
            require(physical_path(args.evidence) == retained and str(review) == bindings["review"]["path"] and
                    digest(path) == integration["sha256"] and
                    digest(retained / "evidence.json") == bindings["evidence"]["sha256"] and
                    digest(review) == bindings["review"]["sha256"],
                    "prepared integration, verification evidence or review changed during landing")
            validate_check_outputs(retained, record)

        publication = selected_target(control, prepared, args.remote)
        result = result_records(path, prepared, publication)
        relation = remote_facts(control, prepared, publication, result)
        present = relation in ("current", "integrated")
        check_uncertain_attempts(state, publication, result["head"], relation)
        require(result["head"] == remote or (present and result["promotion"]),
                "stale remote integration base; re-integrate, reverify and review")
        adr_recheck(control, record, retained)
        publication = selected_target(control, prepared, args.remote, observed=publication)
        activation_head = remote_head(control, repo, publication)
        if activation_head != result["head"]:
            check_uncertain_attempts(state, publication, activation_head, "not-integrated")
            raise Rejected("remote changed before local promotion; prepare again")
        selected_target(control, prepared, args.remote, observed=publication)
        recheck_approval()
        receipt = promote(directory, prepared, control, bindings, confirm_approval, externally_present=present)
        result.update(local="promoted", local_main=candidate, promotion=str(receipt))
        if present:
            confirm_approval()
            return result

        adr_recheck(control, record, retained)
        publication = selected_target(control, prepared, args.remote)
        result["endpoint"] = publication.endpoint
        relation = remote_facts(control, prepared, publication, result)
        present = relation in ("current", "integrated")
        check_uncertain_attempts(state, publication, result["head"], relation)
        require(present or result["head"] == remote, "remote changed after local promotion; prepare again")
        recheck_approval()
        promotion_sha256 = validated_promotion(receipt, prepared, control, bindings)
        publication = selected_target(control, prepared, args.remote, observed=publication)
        confirm_approval()
        if present:
            result["externally_present"] = True
            return result
        attempts = state_directory(directory / "attempts")
        journal = attempts / (uuid.uuid4().hex + ".json")
        ref = publication.ref
        argv = [*control.git_context(repo), "-c", "push.followTags=false",
                "-c", "push.recurseSubmodules=check", "push", "--porcelain", "--atomic",
                "--no-follow-tags", "--recurse-submodules=check",
                f"--force-with-lease={ref}:{remote}", publication.alias, f"{candidate}:{ref}"]
        attempt = {"schema": 2, "candidate": candidate, "remote_base": remote, "ref": ref,
                   "target_identity": publication.identity, "endpoint": publication.endpoint,
                   "integration": integration, "promotion": promotion_sha256,
                   "argv": [control.path("git"), "--no-replace-objects", *argv],
                   "transport_config": dict(publication.config), "status": "publishing",
                   "head_before": remote, "head_after": None, "returncode": None, "reason": None,
                   "stdout": "", "stderr": "", "started": now()}
        save(journal, attempt)
        result["attempt"] = str(journal)
        try:
            pushed = control.git_command(*argv, ok=False, config=publication.config)
            attempt.update(returncode=pushed.returncode, stdout=pushed.stdout, stderr=pushed.stderr)
        except (Rejected, OSError, subprocess.SubprocessError, KeyboardInterrupt) as error:
            attempt["reason"] = str(error) or "interrupted"
        attempt["status"] = "unknown"
        save(journal, attempt)
        result["remote"], result["head"] = "unknown", None
        try:
            relation = remote_facts(control, prepared, publication, result)
            if relation in ("current", "integrated"):
                attempt["status"] = relation
            elif (attempt["returncode"] not in (None, 0) and
                  re.search(r"(?m)^!\t[^\n]*\[(?:remote )?rejected\]", attempt["stdout"])):
                attempt["status"] = "rejected"
                attempt["reason"] = "remote explicitly rejected publication"
            else:
                attempt["reason"] = "publication outcome uncertain; no retry"
        except (Rejected, OSError, subprocess.SubprocessError, KeyboardInterrupt) as error:
            result["remote"] = "unknown"
            attempt["reason"] = str(error) or "interrupted readback"
        attempt["head_after"] = result["head"]
        attempt["finished"] = now()
        save(journal, attempt)
        result.update(attempt=str(journal), returncode=attempt["returncode"])
        if attempt["status"] in ("current", "integrated"):
            # Only the actual bound endpoint's observation may update tracking.
            try:
                observe_head(control, prepared, publication, result["head"],
                             f"refs/remotes/honey-{prepared['transaction']}/readback")
            except (Rejected, OSError, subprocess.SubprocessError) as error:
                result["observer_error"] = str(error)
        require(attempt["status"] in ("current", "integrated"),
                f"landing {attempt['status']}: {attempt['reason']}; attempt: {journal}")
        facts = result_facts(path, prepared, control, publication)
        result.update({key: facts[key] for key in ("local", "local_main", "promotion")})
        return result


def parser():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = cli.add_subparsers(dest="command", required=True)
    task = sub.add_parser("workspace", help="create an isolated, owned jj task")
    task.add_argument("--repo", required=True)
    task.add_argument("--base", required=True)
    task.add_argument("--task-dir", required=True)
    task.add_argument("--name")
    check = sub.add_parser("verify", help="retain exact-candidate evidence")
    check.add_argument("--integration")
    check.add_argument("--repo")
    check.add_argument("--base")
    check.add_argument("--implementation-author", required=True)
    identity = check.add_mutually_exclusive_group()
    identity.add_argument("--candidate")
    identity.add_argument("--finalize", action="store_true")
    plan = check.add_mutually_exclusive_group(required=True)
    plan.add_argument("--plan")
    plan.add_argument("--plan-base-path")
    check.add_argument("--evidence", required=True)
    check.add_argument("--adr-tool")
    reviewer = sub.add_parser("review", help="record independent pinned review")
    reviewer.add_argument("--evidence", required=True)
    reviewer.add_argument("--review", required=True)
    reviewer.add_argument("--reviewer", required=True)
    reviewer.add_argument("--scope-confirmed", action="store_true")
    reviewer.add_argument("--verifier-upgrade-reviewed", action="store_true")
    integration = sub.add_parser("integrate", help="prepare an exact central integration without moving default")
    integration.add_argument("--repo", required=True)
    integration.add_argument("--base", required=True)
    integration.add_argument("--head", nargs=2, action="append", default=[], metavar=("SOURCE", "FULL_ID"))
    integration.add_argument("--remote", required=True)
    integration.add_argument("--branch", default="main")
    integration.add_argument("--git-only", action="store_true")
    for name in ("land", "status"):
        action = sub.add_parser(name, help="promote locally then publish, or observe actual state")
        action.add_argument("--integration", required=True)
        action.add_argument("--remote")
        if name == "land":
            action.add_argument("--evidence", required=True)
            action.add_argument("--review", required=True)
    return cli


def main():
    args = parser().parse_args()
    previous = signal.signal(signal.SIGTERM, lambda signum, frame: signal.default_int_handler(signum, frame))
    try:
        result = {"workspace": workspace, "integrate": integrate, "verify": verify, "review": review,
                  "land": land, "status": status}[args.command](args)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except (Rejected, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    finally:
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    sys.exit(main())
