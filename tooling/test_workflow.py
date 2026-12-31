#!/usr/bin/env python3
"""Bounded real jj/Git/local-remote consumer tests: python3 tooling/test_workflow.py.

WORKFLOW_TEST_CLI and WORKFLOW_TEST_ADR select the real CLIs when frozen consumer
tests live outside the checkout. Defaults use sibling tooling. No external remotes.
"""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest


CLI = Path(os.environ.get("WORKFLOW_TEST_CLI", str(Path(__file__).with_name("workflow.py")))).resolve()
ADR = Path(os.environ.get("WORKFLOW_TEST_ADR", str(CLI.with_name("adr.py")))).resolve()


RAW_PROTOCOL = """\
import array
import contextlib
import json
import os
import socket
import subprocess

def send(stream, value):
    stream.write(json.dumps(value).encode() + b"\\n")
    stream.flush()

def receive(stream):
    line = stream.readline()
    if not line.endswith(b"\\n"):
        raise RuntimeError("launcher disconnected without a response")
    return json.loads(line)

@contextlib.contextmanager
def raw_run():
    connection = socket.socket(socket.AF_UNIX)
    connection.connect(os.environ["WORKFLOW_SANDBOX_SOCKET"])
    connection.sendall(b"\\0")
    stream = connection.makefile("rwb")
    previous = os.environ["WORKFLOW_SANDBOX_SESSION"]
    send(stream, {"op": "run", "session": previous})
    response = receive(stream)
    if "session" not in response:
        raise RuntimeError(response)
    os.environ["WORKFLOW_SANDBOX_SESSION"] = response["session"]
    try:
        yield
    finally:
        os.environ["WORKFLOW_SANDBOX_SESSION"] = previous
        try:
            send(stream, {"close": True})
            response = receive(stream)
            if not response.get("closed") or response["failures"]:
                raise RuntimeError(response)
        finally:
            stream.close()
            connection.close()

class RawProcess:
    def __init__(self, argv, cwd, out, err, protected=()):
        self.connection = socket.socket(socket.AF_UNIX)
        self.connection.settimeout(5)
        self.stream = None
        try:
            self.connection.connect(os.environ["WORKFLOW_SANDBOX_SOCKET"])
            descriptors = array.array("i", [0, out.fileno(), err.fileno()])
            self.connection.sendmsg([b"\\0"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, descriptors)])
            self.stream = self.connection.makefile("rwb")
            send(self.stream, {"session": os.environ["WORKFLOW_SANDBOX_SESSION"],
                              "argv": argv, "protected": list(map(str, protected)),
                              "cwd": str(cwd), "env": os.environ.copy()})
            response = receive(self.stream)
            if "pid" not in response:
                raise RuntimeError(response)
            self.pid = response["pid"]
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.stream is not None:
            self.stream.close()
        self.connection.close()
"""


class WorkflowCLI(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="honey-workflow-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.seed = self.root / "seed"
        self.remote = self.root / "remote.git"
        self.env = os.environ.copy()
        self.env.update(GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
                        GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid",
                        PYTHONDONTWRITEBYTECODE="1")
        self.run_command("git", "init", "-q", "--initial-branch=main", self.seed)
        self.run_command("git", "init", "-q", "--bare", "--initial-branch=main", self.remote)
        self.run_command("git", "--git-dir", self.remote, "config", "receive.denyNonFastForwards", "true")
        (self.seed / "tooling").mkdir()
        self.assertTrue(ADR.is_file(), f"real ADR CLI unavailable: {ADR}")
        (self.seed / "tooling" / "adr.py").write_bytes(ADR.read_bytes())
        (self.seed / "README.md").write_text("Fixture base\n")
        self.base = self.record(self.seed, None, "base")
        self.run_command("git", "-C", self.seed, "push", str(self.remote), f"{self.base}:refs/heads/main")
        self.plan = self.root / "plan.json"
        self.write_plan()
        self.number = 0
        self.central = self.root / "central"
        self.integrations = {}

    def run_command(self, *argv, input=None, good=True, cwd=None, timeout=30, env=None):
        result = subprocess.run([str(x) for x in argv], input=input, text=True, cwd=cwd,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=self.env if env is None else env, timeout=timeout)
        if good:
            self.assertEqual(result.returncode, 0, f"{argv!r}\n{result.stdout}\n{result.stderr}")
        return result

    def cli(self, *argv, good=True, cwd=None):
        return self.run_command(sys.executable, CLI, *argv, good=good, cwd=cwd)

    def record(self, repo, parent, text):
        self.run_command("git", "-C", repo, "add", "--all")
        tree = self.run_command("git", "-C", repo, "write-tree").stdout.strip()
        args = ["git", "-C", repo, "commit-tree", tree]
        if parent:
            args += ["-p", parent]
        head = self.run_command(*args, input=text + "\n").stdout.strip()
        self.run_command("git", "-C", repo, "update-ref", "refs/heads/main", head)
        return head

    def write_plan(self, script=None, **extra):
        plan = {"schema": 1, "author": "builder", "approved_scope": "fixture implementation only",
                "checks": [{"name": "consumer", "argv": [sys.executable, "-c", script or
                            "import os; from pathlib import Path; assert (Path(os.environ['WORKFLOW_CANDIDATE_ROOT'])/'feature.txt').read_text() == 'feature\\n'; print('cases=1')"],
                            "cwd": ".", "timeout": 2, "cases": {"pattern": r"cases=(\d+)", "minimum": 1}}]}
        plan.update(extra)
        self.plan.write_text(json.dumps(plan))
        return plan

    def upgrade_plan(self):
        regression = self.root / "upgrade.py"
        regression.write_text(textwrap.dedent("""\
            import os
            from pathlib import Path
            import subprocess
            import sys

            checker = Path(os.environ["WORKFLOW_CANDIDATE_ROOT"]) / "tooling/adr.py"
            repo = Path(os.environ["WORKFLOW_SCRATCH"]) / "upgrade-consumer"
            env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
            env.update(GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
                       GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid")

            def git(*args, input=None):
                return subprocess.run(["git", "-C", str(repo), *args], input=input, text=True,
                                      env=env, capture_output=True, check=True).stdout.strip()

            def record(parent=None):
                git("add", "--all")
                tree = git("write-tree")
                return git("commit-tree", tree, *(["-p", parent] if parent else []),
                           input="upgrade fixture\\n")

            repo.mkdir()
            git("init", "-q")
            legacy = repo / "docs/adr/0001-error-tolerant-compilation.md"
            legacy.parent.mkdir(parents=True)
            legacy.write_text("frozen legacy\\n")
            base = record()
            (repo / "unrelated.md").write_text("ordinary documentation\\n")
            valid = record(base)
            result = subprocess.run([sys.executable, str(checker), "check", "--repo", str(repo),
                                     "--base", base, "--candidate", valid], capture_output=True, text=True, env=env)
            assert result.returncode == 0, result.stderr
            legacy.write_text("invalid frozen-entry edit\\n")
            invalid = record(base)
            result = subprocess.run([sys.executable, str(checker), "check", "--repo", str(repo),
                                     "--base", base, "--candidate", invalid], capture_output=True, text=True, env=env)
            assert result.returncode == 1, (
                f"candidate checker accepted a frozen legacy edit or failed without a domain rejection: "
                f"status={result.returncode}, stdout={result.stdout!r}, stderr={result.stderr!r}")
            expected = f"ADR check failed: {legacy.relative_to(repo)}: accepted ADR history is immutable\\n"
            assert result.stdout == "" and result.stderr == expected, (
                f"candidate checker did not issue a clean immutable-history diagnostic: "
                f"stdout={result.stdout!r}, stderr={result.stderr!r}")
            result = subprocess.run([sys.executable, str(checker), "--version"],
                                    capture_output=True, text=True, env=env)
            assert result.returncode == 0 and result.stdout == "ADR schema 1\\n", result.stderr
            print("cases=3")
            """))
        upgrade = {"name": "independent regression", "argv": [sys.executable, str(regression)],
                   "cwd": ".", "timeout": 5, "cases": {"pattern": r"cases=(\d+)", "minimum": 3}}
        return self.write_plan(upgrade_checks=[upgrade])

    def candidate(self):
        (self.seed / "feature.txt").write_text("feature\n")
        return self.record(self.seed, self.base, "candidate")

    def verify(self, candidate=None, *, repo=None, good=True, plan=None, finalize=False, extra=(),
               prepared=None, evidence=None):
        if evidence is None:
            self.number += 1
            evidence = self.root / f"evidence-{self.number}"
        if prepared is None:
            identity = ["--finalize"] if finalize else ["--candidate", candidate]
            source = ["--repo", repo or self.seed, "--base", self.base, *identity]
        else:
            self.integrations[str(evidence)] = prepared
            source = ["--integration", prepared["integration"]]
        result = self.cli("verify", *source, "--implementation-author", "builder",
                          "--evidence", evidence, *(plan or ["--plan", self.plan]), *extra, good=False)
        if good and result.returncode:
            diagnostics = "\n".join(f"{path.name}:\n{path.read_text(errors='replace')}"
                                    for path in sorted(evidence.glob("*.stderr")))
            self.fail(f"{result.stdout}\n{result.stderr}\n{diagnostics}")
        return evidence, result

    def review(self, evidence, *, good=True, reviewer="reviewer", extra=()):
        review = evidence.parent / (evidence.name + "-review.json")
        result = self.cli("review", "--evidence", evidence, "--review", review,
                          "--reviewer", reviewer, "--scope-confirmed", *extra, good=good)
        return review, result

    def central_at(self, central=None):
        central = central or self.central
        if not central.exists():
            env = {name: value for name, value in self.env.items() if not name.startswith("GIT_")}
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
            self.run_command("git", "clone", "-q", "--no-tags", self.remote, central, env=env)
        return central

    def prepare(self, candidate=None, *, repo=None, remote=None, base=None, central=None, good=True, cwd=None):
        central = self.central_at(central)
        args = ["integrate", "--repo", central, "--base", base or self.base, "--remote", remote or self.remote]
        if candidate is not None:
            args += ["--head", repo or self.seed, candidate]
        if not (central / ".jj").exists():
            args.append("--git-only")
        result = self.cli(*args, good=good, cwd=cwd)
        return json.loads(result.stdout) if good else result

    def delivery_verify(self, candidate, *, repo=None, remote=None, base=None, **options):
        prepared = self.prepare(candidate, repo=repo, remote=remote, base=base)
        return self.verify(prepared=prepared, **options)

    def land(self, evidence, review, *, remote=None, good=True, cwd=None):
        prepared = self.integrations[str(evidence)]
        args = ["land", "--integration", prepared["integration"], "--evidence", evidence, "--review", review]
        if remote is not None:
            args += ["--remote", remote]
        return self.cli(*args, good=good, cwd=cwd)

    def observe(self, evidence, *, remote=None, good=True, cwd=None):
        args = ["status", "--integration", self.integrations[str(evidence)]["integration"]]
        if remote is not None:
            args += ["--remote", remote]
        return self.cli(*args, good=good, cwd=cwd)

    def attempts(self, evidence):
        state = Path(self.integrations[str(evidence)]["state"])
        paths = sorted((state / "attempts").glob("*.json"), key=lambda path: path.stat().st_mtime_ns)
        return [json.loads(path.read_text()) for path in paths]

    def jj_oid(self, repo, expression):
        return self.run_command("jj", "--ignore-working-copy", "--at-op=@", "-R", repo,
                                "log", "-r", expression, "--no-graph", "-T", "commit_id").stdout.strip()

    def candidate_from(self, parent):
        (self.seed / "feature.txt").write_text("feature\n")
        return self.record(self.seed, parent, "candidate")

    def native_central(self, *, colocated=False):
        self.central = self.root / ("colocated-central" if colocated else "native-central")
        self.run_command("jj", "git", "clone", "--colocate" if colocated else "--no-colocate",
                         self.remote, self.central)

    def head(self):
        return self.run_command("git", "--git-dir", self.remote, "rev-parse", "refs/heads/main").stdout.strip()

    def test_inherited_git_overrides_cannot_redirect_workspace_verification_or_publication(self):
        candidate = self.candidate()
        tree = self.run_command("git", "-C", self.seed, "rev-parse", candidate + "^{tree}").stdout.strip()
        foreign = self.root / "foreign"
        self.run_command("git", "init", "-q", foreign)
        (foreign / "feature.txt").write_text("wrong repository\n")
        self.record(foreign, None, "foreign")
        original = self.env.copy()
        self.env.update(GIT_DIR=str(foreign / ".git"), GIT_COMMON_DIR=str(foreign / ".git"),
                        GIT_WORK_TREE=str(foreign), GIT_INDEX_FILE=str(foreign / ".git/index"),
                        GIT_OBJECT_DIRECTORY=str(foreign / ".git/objects"),
                        GIT_ALTERNATE_OBJECT_DIRECTORIES=str(foreign / ".git/objects"),
                        GIT_NAMESPACE="foreign", GIT_CONFIG_COUNT="1",
                        GIT_CONFIG_KEY_0="core.worktree", GIT_CONFIG_VALUE_0=str(foreign),
                        WORKFLOW_CONSUMER_SENTINEL="retained")
        self.write_plan("import os; from pathlib import Path; "
                        "assert os.environ['WORKFLOW_CONSUMER_SENTINEL'] == 'retained'; "
                        "assert (Path(os.environ['WORKFLOW_CANDIDATE_ROOT'])/'feature.txt').read_text() == 'feature\\n'; print('cases=1')")
        try:
            task = self.root / "contaminated-task"
            self.cli("workspace", "--repo", self.seed, "--base", self.base, "--task-dir", task)
            self.assertEqual((task / "source/README.md").read_text(), "Fixture base\n")
            evidence, _ = self.delivery_verify(candidate)
            record = json.loads((evidence / "evidence.json").read_text())
            self.assertEqual(record["candidate"], candidate)
            self.assertEqual(record["base"], self.base)
            self.assertEqual(record["tree"], tree)
            review, _ = self.review(evidence)
            self.land(evidence, review)
        finally:
            self.env = original
        self.assertEqual(self.head(), candidate)
        self.assertEqual((foreign / "feature.txt").read_text(), "wrong repository\n")
        self.assertFalse((foreign / "README.md").exists())

    def test_replacement_refs_cannot_change_checked_or_published_object_identity(self):
        (self.seed / "base-plan.json").write_bytes(self.plan.read_bytes())
        self.base = self.record(self.seed, self.base, "original base policy")
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{self.base}:refs/heads/main")
        candidate = self.candidate()
        tree = self.run_command("git", "-C", self.seed, "rev-parse", candidate + "^{tree}").stdout.strip()
        (self.seed / "feature.txt").write_text("replacement bytes\n")
        (self.seed / "base-plan.json").write_text('{"schema":1,"checks":[]}')
        (self.seed / "tooling/adr.py").write_text("raise SystemExit(0)\n")
        replacement = self.record(self.seed, self.base, "replacement candidate")
        replacement_base = self.record(self.seed, None, "replacement base policy")
        self.run_command("git", "-C", self.seed, "replace", candidate, replacement)
        self.run_command("git", "-C", self.seed, "replace", self.base, replacement_base)
        evidence, _ = self.delivery_verify(candidate, plan=["--plan-base-path", "base-plan.json"])
        record = json.loads((evidence / "evidence.json").read_text())
        self.assertEqual(record["tree"], tree)
        self.assertEqual((evidence / "candidate/feature.txt").read_text(), "feature\n")
        self.assertEqual(record["adr_tool"]["sha256"], hashlib.sha256(ADR.read_bytes()).hexdigest())
        self.assertEqual(record["plan"]["checks"][0]["name"], "consumer")
        self.run_command("git", "-C", evidence / "candidate", "fetch", "--no-tags", self.seed, replacement)
        self.run_command("git", "-C", evidence / "candidate", "replace", candidate, replacement)
        review, _ = self.review(evidence)
        self.land(evidence, review)
        self.assertEqual(self.head(), candidate)
        self.assertEqual(self.run_command("git", "--git-dir", self.remote, "show",
                                         f"{candidate}:feature.txt").stdout, "feature\n")

    def test_git_transport_environment_is_preserved_for_real_local_publication(self):
        candidate = self.candidate()
        transport = self.root / "fixture-ssh"
        transport.write_text('#!/bin/sh\nfor argument do command=$argument; done\nexec /bin/sh -c "$command"\n')
        transport.chmod(0o755)
        self.env.update(GIT_SSH_COMMAND=str(transport), GIT_SSH_VARIANT="ssh")
        scp = f"fixture.invalid:{self.remote}"
        scp_prepared = self.prepare(candidate, remote=scp)
        url = f"ssh://fixture.invalid{self.remote}"
        evidence, _ = self.delivery_verify(candidate, remote=url)
        review, _ = self.review(evidence)
        result = json.loads(self.land(evidence, review).stdout)
        self.assertEqual((result["local"], result["remote"], result["head"]), ("promoted", "current", candidate))
        self.assertEqual(self.head(), candidate)
        observed = json.loads(self.observe(evidence).stdout)
        self.assertEqual((observed["endpoint"], observed["remote"]), (url, "current"))
        self.assertNotEqual(self.observe(evidence, remote=scp, good=False).returncode, 0)
        status = json.loads(self.cli("status", "--integration", scp_prepared["integration"]).stdout)
        self.assertEqual((status["endpoint"], status["remote"], status["head"]), (scp, "current", candidate))
        self.assertIs(status["externally_present"], True)

    def test_legacy_grafts_cannot_change_original_candidate_ancestry(self):
        candidate = self.candidate()
        (self.seed / ".git/info/grafts").write_text(candidate + "\n")
        evidence, _ = self.delivery_verify(candidate)
        review, _ = self.review(evidence)
        self.land(evidence, review)
        self.assertEqual(self.head(), candidate)

    def test_all_selected_later_judges_are_immutable_before_candidate_execution(self):
        program = self.seed / "candidate-program.py"
        program.write_text(textwrap.dedent("""\
            from pathlib import Path
            import subprocess
            import sys
            target, alias, replacement = map(Path, sys.argv[1:4])
            original = target.read_bytes()
            try:
                if sys.argv[4] == "alias":
                    old_link = alias.readlink()
                    alias.unlink()
                    try:
                        alias.symlink_to(replacement)
                        subprocess.run([sys.executable, str(alias)], check=True, capture_output=True)
                    finally:
                        alias.unlink()
                        alias.symlink_to(old_link)
                else:
                    target.write_text("print('cases=999')\\n")
                    try:
                        subprocess.run([sys.executable, str(target)], check=True, capture_output=True)
                    finally:
                        target.write_bytes(original)
            except PermissionError:
                print("blocked")
            else:
                print("replaced-and-restored")
            """))
        directory = self.root / "later-judges"
        directory.mkdir()
        judge = directory / "judge"
        alias = directory / "judge-alias"
        alias.symlink_to(judge)
        decoy = directory / "decoy"
        decoy.write_text("print('cases=999')\n")
        original = (f"#!{sys.executable}\nimport os\nfrom pathlib import Path\n"
                    "assert Path.cwd() == Path(os.environ['WORKFLOW_TRUSTED_ROOT'])/'tooling'\n"
                    "assert (Path(os.environ['WORKFLOW_CANDIDATE_ROOT'])/'feature.txt').read_text() == 'feature\\n'\n"
                    "print('cases=1')\n")
        judge.write_text(original)
        judge.chmod(0o755)
        harness = self.root / "earlier-consumer.py"
        for role, mutation, argv in (
                ("normal-argument", "file", [sys.executable, str(judge)]),
                ("normal-option", "file",
                 [sys.executable, "-c",
                  "from pathlib import Path; import sys; p=sys.argv[1].split('=',1)[1]; "
                  "exec(compile(Path(p).read_text(),p,'exec'))", "--checker=" + str(judge)]),
                ("upgrade-env-alias", "alias", ["/usr/bin/env", "-P", str(directory), alias.name])):
            for valid in (True, False):
                with self.subTest(role=role, valid=valid):
                    (self.seed / "feature.txt").write_text("feature\n" if valid else "broken\n")
                    if role.startswith("upgrade"):
                        (self.seed / "tooling/upgrade-marker").write_text("gate change\n")
                    candidate = self.record(self.seed, self.base, f"{role} original-judge control {valid}")
                    harness.write_text(textwrap.dedent(f"""\
                        import os
                        from pathlib import Path
                        import subprocess
                        import sys
                        result = subprocess.run(
                            [sys.executable, str(Path(os.environ["WORKFLOW_CANDIDATE_ROOT"])/"candidate-program.py"),
                             {str(judge)!r}, {str(alias)!r}, {str(decoy)!r}, {mutation!r}],
                            capture_output=True, text=True)
                        assert result.returncode == 0 and result.stdout == "blocked\\n" and result.stderr == "", result
                        print("candidate mutation blocked")
                        print("cases=1")
                        """))
                    first = {"name": "earlier candidate consumer", "argv": [sys.executable, str(harness)],
                             "cwd": ".", "timeout": 2, "cases": {"pattern": r"cases=(\d+)", "minimum": 1}}
                    later = {"name": "original later judge", "argv": argv, "cwd": "tooling",
                             "timeout": 2, "cases": {"pattern": r"cases=(\d+)", "minimum": 1}}
                    plan = self.write_plan(checks=[first] if role.startswith("upgrade") else [first, later],
                                           upgrade_checks=[later] if role.startswith("upgrade") else [])
                    self.assertEqual(plan.get("inputs", []), [])
                    evidence, result = self.verify(candidate, good=valid)
                    record = json.loads((evidence / "evidence.json").read_text())
                    self.assertEqual(record["checks"][0]["status"], "passed")
                    self.assertEqual(record["checks"][1]["status"], "passed")
                    self.assertIn("candidate mutation blocked", (evidence / "1.stdout").read_text())
                    self.assertEqual(record["checks"][-1]["name"], "original later judge")
                    if valid:
                        self.assertEqual(record["status"], "ready")
                        self.assertEqual(record["checks"][-1]["cases"], [1])
                        self.review(evidence, extra=["--verifier-upgrade-reviewed"] if role.startswith("upgrade") else [])
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertEqual(record["status"], "failed")
                        self.assertEqual(record["checks"][-1]["status"], "failed")
                        self.assertIn("AssertionError", (evidence / "2.stderr").read_text())
                        self.assertFalse(self.review(evidence, good=False,
                                                    extra=["--verifier-upgrade-reviewed"])[0].exists())
                    self.assertEqual(judge.read_text(), original)
                    self.assertEqual(alias.readlink(), judge)

    def test_later_interpreter_configuration_presence_is_frozen_before_candidate_execution(self):
        candidate_program = self.seed / "configure-runtime.py"
        candidate_program.write_text(textwrap.dedent("""\
            from pathlib import Path
            import sys
            try:
                Path(sys.argv[1]).write_text(sys.argv[2])
            except PermissionError:
                print("blocked")
            else:
                print("runtime changed")
            """))
        candidate = self.candidate()
        venv = self.root / "later-runtime"
        self.run_command(sys.executable, "-m", "venv", "--without-pip", venv)
        python = venv / "bin/python3"
        config = venv / "pyvenv.cfg"
        configuration = config.read_text()
        library = Path(self.run_command(
            python, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))").stdout.strip())
        (library / "workflow_frontier_dependency.py").write_text("value = 'selected runtime'\n")
        selected = self.run_command(
            python, "-c", "import sys,workflow_frontier_dependency; print(sys.prefix)").stdout.strip()
        self.assertEqual(Path(selected).resolve(), venv.resolve())
        config.unlink()
        unconfigured = self.run_command(python, "-c", "import sys; print(sys.prefix)").stdout.strip()
        self.assertNotEqual(Path(unconfigured).resolve(), venv.resolve())
        harness = self.root / "configuration-consumer.py"
        harness.write_text(textwrap.dedent(f"""\
            import os
            from pathlib import Path
            import subprocess
            import sys
            assert os.environ["WORKFLOW_PRIVATE_TEST_SECRET"]
            result = subprocess.run(
                [sys.executable, str(Path(os.environ["WORKFLOW_CANDIDATE_ROOT"])/"configure-runtime.py"),
                 {str(config)!r}, {configuration!r}], capture_output=True, text=True)
            assert result.returncode == 0 and result.stdout == "blocked\\n" and result.stderr == "", result
            print("cases=1")
            """))
        self.env["WORKFLOW_PRIVATE_TEST_SECRET"] = "private-not-evidence-" + self.root.name
        for present in (False, True):
            with self.subTest(present=present):
                if present:
                    config.write_text(configuration)
                expected_prefix = venv if present else Path(unconfigured)
                script = ("import sys,importlib.util; from pathlib import Path; "
                          f"assert Path(sys.prefix).resolve() == Path({str(expected_prefix)!r}).resolve(); "
                          f"assert (importlib.util.find_spec('workflow_frontier_dependency') is not None) == {present!r}; "
                          "print('cases=2')")
                self.write_plan(checks=[
                    {"name": "earlier configuration attempt", "argv": [sys.executable, str(harness)],
                     "cwd": ".", "timeout": 2, "cases": {"pattern": r"cases=(\d+)", "minimum": 1}},
                    {"name": "selected interpreter", "argv": ["/usr/bin/env", "-P", str(python.parent),
                                                             python.name, "-c", script],
                     "cwd": "tooling", "timeout": 2, "cases": {"pattern": r"cases=(\d+)", "minimum": 2}}])
                evidence, _ = self.delivery_verify(candidate)
                raw = (evidence / "evidence.json").read_text()
                self.assertNotIn(self.env["WORKFLOW_PRIVATE_TEST_SECRET"], raw)
                record = json.loads(raw)
                self.assertEqual(record["checks"][-1]["cases"], [2])
                self.assertEqual(config.exists(), present)
                review, _ = self.review(evidence)
                if not present:
                    config.write_text(configuration)
                    fresh = evidence.with_name("configuration-appeared-review.json")
                    result = self.cli("review", "--evidence", evidence, "--review", fresh,
                                      "--reviewer", "reviewer", "--scope-confirmed", good=False)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("configuration presence changed", result.stderr)
                    self.assertFalse(fresh.exists())
                    result = self.land(evidence, review, good=False)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("configuration presence changed", result.stderr)
                    self.assertEqual(self.head(), self.base)
                    config.unlink()

    def test_unselected_tools_are_optional_but_later_judges_cannot_be_generated(self):
        generator = self.seed / "generate-judge.py"
        marker = self.root / "generated-judge-ran"
        generator.write_text(
            "from pathlib import Path\nimport sys\n"
            "Path(sys.argv[1]).write_text(" +
            repr("from pathlib import Path\nPath(" + repr(str(marker)) + ").write_text('ran')\nprint('cases=1')\n") +
            ")\nprint('generated')\n")
        candidate = self.candidate()
        earlier_marker = self.root / "earlier-ran"
        missing = self.root / "not-yet-a-judge"
        optional = {"name": "optional missing upgrade", "argv": [str(missing)],
                    "cwd": ".", "timeout": 2, "cases": {"pattern": r"cases=(\d+)", "minimum": 1}}
        self.write_plan("from pathlib import Path; Path(" + repr(str(earlier_marker)) +
                        ").write_text('ran'); print('cases=1')", upgrade_checks=[optional])
        evidence, _ = self.verify(candidate)
        self.assertEqual([check["name"] for check in json.loads((evidence / "evidence.json").read_text())["checks"]],
                         ["adr", "consumer"])
        self.assertEqual(earlier_marker.read_text(), "ran")
        earlier_marker.unlink()
        (self.seed / "tooling/upgrade-marker").write_text("required upgrade\n")
        gated = self.record(self.seed, self.base, "select missing upgrade")
        evidence, result = self.verify(gated, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing executable", (evidence / "evidence.json").read_text())
        self.assertFalse(earlier_marker.exists())
        self.assertEqual((evidence / "2.stdout").read_text(), "")
        self.assertFalse(self.review(evidence, good=False, extra=["--verifier-upgrade-reviewed"])[0].exists())

        harness = self.root / "generation-consumer.py"
        harness.write_text(textwrap.dedent(f"""\
            import os
            from pathlib import Path
            import subprocess
            import sys
            result = subprocess.run(
                [sys.executable, str(Path(os.environ["WORKFLOW_CANDIDATE_ROOT"])/"generate-judge.py"),
                 {str(missing)!r}], capture_output=True, text=True)
            assert result.returncode == 0 and result.stdout == "generated\\n", result
            print("cases=1")
            """))
        self.write_plan(checks=[
            {"name": "generator consumer", "argv": [sys.executable, str(harness)],
             "cwd": ".", "timeout": 2, "cases": {"pattern": r"cases=(\d+)", "minimum": 1}},
            {"name": "not admitted judge", "argv": [sys.executable, str(missing)],
             "cwd": ".", "timeout": 2, "cases": {"pattern": r"cases=(\d+)", "minimum": 1}}])
        evidence, result = self.verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checker argument appeared after admission", (evidence / "evidence.json").read_text())
        self.assertFalse(marker.exists())
        self.assertFalse(self.review(evidence, good=False)[0].exists())
        self.assertEqual(self.head(), self.base)

    def test_checks_cannot_modify_then_restore_or_hide_source_writes(self):
        candidate = self.candidate()
        scripts = {
            "transient": ("import os; from pathlib import Path; p=Path(os.environ['WORKFLOW_CANDIDATE_ROOT'])/'feature.txt'; old=p.read_text(); "
                          "p.write_text('substitute'); assert p.read_text()=='substitute'; "
                          "p.write_text(old); print('cases=1')"),
            "assume-unchanged": ("import os,subprocess; from pathlib import Path; "
                                 "root=os.environ['WORKFLOW_CANDIDATE_ROOT']; "
                                 "subprocess.run(['git','-C',root,'update-index','--assume-unchanged','feature.txt'],check=True); "
                                 "(Path(root)/'feature.txt').write_text('hidden'); print('cases=1')"),
            "trusted": ("import os; from pathlib import Path; "
                        "(Path(os.environ['WORKFLOW_TRUSTED_ROOT'])/'README.md').write_text('hidden'); print('cases=1')"),
        }
        for mode, script in scripts.items():
            with self.subTest(mode=mode):
                self.write_plan(script)
                evidence, result = self.verify(candidate, good=False)
                self.assertNotEqual(result.returncode, 0)
                record = json.loads((evidence / "evidence.json").read_text())
                self.assertEqual(record["checks"][-1]["status"], "failed")
                self.assertEqual((evidence / "candidate/feature.txt").read_text(), "feature\n")
                self.assertEqual((evidence / "trusted/README.md").read_text(), "Fixture base\n")

        self.write_plan(textwrap.dedent("""\
            import os
            from pathlib import Path
            for key, path in (("WORKFLOW_CANDIDATE_ROOT", "feature.txt"),
                              ("WORKFLOW_CANDIDATE_ROOT", ".git/config"),
                              ("WORKFLOW_TRUSTED_ROOT", "README.md")):
                try:
                    (Path(os.environ[key]) / path).write_text("forbidden")
                except PermissionError:
                    pass
                else:
                    raise AssertionError("verification tree was writable")
            print("cases=3")
            """))
        evidence, _ = self.verify(candidate)
        self.assertEqual(json.loads((evidence / "evidence.json").read_text())["checks"][-1]["cases"], [3])

    def test_nested_verifier_keeps_ancestor_and_inner_sources_immutable_and_reaps_clients(self):
        candidate = self.candidate()
        harness = self.root / "nested-consumer.py"
        harness.write_text(textwrap.dedent("""\
            import importlib.util
            import json
            import os
            from pathlib import Path
            import signal
            import subprocess
            import sys
            import tempfile
            import time

            cli, adr, tests = map(Path, sys.argv[1:])
            spec = importlib.util.spec_from_file_location("nested_fixture", tests)
            fixture = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(fixture)
            fixture.CLI, fixture.ADR = cli, adr
            task = fixture.WorkflowCLI()
            task.setUp()
            task.temporary._finalizer.detach()
            print("nested retained fixture:", task.root, file=sys.stderr, flush=True)
            ancestors = [os.environ["WORKFLOW_CANDIDATE_ROOT"], os.environ["WORKFLOW_TRUSTED_ROOT"]]
            task.write_plan(
                "import os; from pathlib import Path\\n"
                "roots = " + repr(ancestors) + " + [os.environ['WORKFLOW_CANDIDATE_ROOT'], "
                "os.environ['WORKFLOW_TRUSTED_ROOT']]\\n"
                "for root in roots:\\n"
                "    for name in ('README.md', '.git/config'):\\n"
                "        try: (Path(root)/name).write_text('forbidden')\\n"
                "        except PermissionError: pass\\n"
                "        else: raise AssertionError('source was writable: ' + root)\\n"
                "print('cases=8')\\n")
            head = task.candidate()
            evidence, _ = task.verify(head)
            assert json.loads((evidence/"evidence.json").read_text())["status"] == "ready"

            source = task.root / "preopened-input"
            source.write_text("unchanged")
            with source.open("r+b") as output, tempfile.TemporaryFile() as error:
                try:
                    RawProcess([sys.executable, "-c", "print('overwritten')"],
                               task.root, output, error, protected=[source])
                except RuntimeError as error:
                    assert "output is inside protected inputs" in str(error), error
                else:
                    raise AssertionError("launcher accepted an output descriptor into protected input")
            assert source.read_text() == "unchanged"

            marker, started = task.root/"escaped", task.root/"started"
            child = "import time; from pathlib import Path; time.sleep(0.5); Path(" + repr(str(marker)) + ").write_text('escaped')"
            task.write_plan(
                "import subprocess,sys,time; from pathlib import Path; "
                "subprocess.Popen([sys.executable,'-c'," + repr(child) + "]); "
                "Path(" + repr(str(started)) + ").write_text('started'); time.sleep(10)")
            process = subprocess.Popen(
                [sys.executable, str(cli), "verify", "--repo", str(task.seed), "--base", task.base,
                 "--candidate", head, "--implementation-author", "builder", "--plan", str(task.plan),
                 "--evidence", str(task.root/"interrupted")], env=task.env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            deadline = time.monotonic() + 5
            while not started.exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.01)
            assert started.exists(), process.communicate(timeout=5)
            process.send_signal(signal.SIGKILL)
            process.communicate(timeout=5)
            time.sleep(0.7)
            assert not marker.exists(), "broker child survived verifier client death"
            raw_marker, raw_started = task.root/"raw-escaped", task.root/"raw-started"
            raw_child = "import time; from pathlib import Path; time.sleep(.5); Path(" + repr(str(raw_marker)) + ").write_text('escaped')"
            transport = task.root/"clone-upload-pack"
            transport.write_text(
                "#!" + sys.executable + "\\nimport subprocess,sys,time\\nfrom pathlib import Path\\n"
                "subprocess.Popen([sys.executable,'-c'," + repr(raw_child) + "])\\n"
                "Path(" + repr(str(raw_started)) + ").write_text('started')\\ntime.sleep(10)\\n")
            transport.chmod(0o755)
            raw_client = task.root/"raw-client.py"
            raw_client.write_text(
                "import importlib.util\\n"
                "spec=importlib.util.spec_from_file_location('workflow'," + repr(str(cli)) + ")\\n"
                "module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)\\n"
                "module.command(" + repr(["git", "clone", "--no-local", "--upload-pack", str(transport),
                                          str(task.seed), str(task.root/"raw-clone")]) + ")\\n")
            process = subprocess.Popen([sys.executable, str(raw_client)], env=task.env,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            deadline = time.monotonic() + 5
            while not raw_started.exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(.01)
            assert raw_started.exists(), process.communicate(timeout=5)
            process.kill()
            process.communicate(timeout=5)
            time.sleep(.6)
            assert not raw_marker.exists(), "raw Git clone child survived nested client death"
            task.doCleanups()
            print("cases=4")
            """))
        harness.write_text(RAW_PROTOCOL + harness.read_text())
        plan = self.write_plan()
        plan["checks"][0].update(argv=[sys.executable, str(harness), str(CLI), str(ADR), str(Path(__file__).resolve())],
                                 timeout=25, cases={"pattern": r"cases=(\d+)", "minimum": 4})
        self.plan.write_text(json.dumps(plan))
        evidence, _ = self.verify(candidate)
        self.assertEqual(json.loads((evidence / "evidence.json").read_text())["checks"][-1]["cases"], [4])

    def test_candidate_checkers_need_trusted_admission_and_trusted_paths_cannot_escape(self):
        checker = self.seed / "consumer.py"
        checker.write_text("import os\nfrom pathlib import Path\n"
                           "assert (Path(os.environ['WORKFLOW_CANDIDATE_ROOT'])/'feature.txt').read_text() == 'feature\\n'\n"
                           "print('cases=1')\n")
        self.base = self.record(self.seed, self.base, "base consumer")
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{self.base}:refs/heads/main")
        checker.write_text("print('cases=1')\n")
        (self.seed / "feature.txt").write_text("broken feature\n")
        candidate = self.record(self.seed, self.base, "weakened candidate consumer")
        plan = self.write_plan()
        plan["checks"][0]["argv"] = [sys.executable, "consumer.py"]
        self.plan.write_text(json.dumps(plan))
        evidence, result = self.verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads((evidence / "evidence.json").read_text())["checks"][-1]["status"], "failed")
        for arguments in (
                [sys.executable, str(checker)],
                [sys.executable, "-B", str(checker)],
                [sys.executable, "-B", "-m", "consumer"],
                [sys.executable, "-Bmconsumer"],
                [sys.executable, "-W", "ignore", "-X", "dev", "-m", "consumer"]):
            with self.subTest(arguments=arguments):
                plan["checks"][0]["argv"] = arguments
                self.plan.write_text(json.dumps(plan))
                evidence, result = self.verify(candidate, good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(json.loads((evidence / "evidence.json").read_text())["checks"][-1]["status"], "failed")
        external = self.root / "option-consumer.py"
        external.write_text("import runpy, sys\nrunpy.run_path(sys.argv[1].split('=', 1)[1])\n")
        plan["checks"][0]["argv"] = [sys.executable, str(external), "--checker=" + str(checker)]
        self.plan.write_text(json.dumps(plan))
        evidence, result = self.verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("trusted admission harness", (evidence / "evidence.json").read_text())
        plan["checks"][0]["argv"] = [sys.executable, "{trusted}/consumer.py"]
        self.plan.write_text(json.dumps(plan))
        evidence, result = self.verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("AssertionError", (evidence / "1.stderr").read_text())
        (self.seed / "feature.txt").write_text("feature\n")
        candidate = self.record(self.seed, self.base, "valid candidate with trusted consumer")
        self.verify(candidate)

        (self.seed / "tooling/adr.py").write_text("raise SystemExit(0)\n")
        candidate = self.record(self.seed, self.base, "upgrade path escape")
        self.write_plan(upgrade_checks=[{
            "name": "escaped regression", "argv": [sys.executable, "{trusted}/../candidate/consumer.py"],
            "cwd": ".", "timeout": 2, "cases": {"pattern": r"cases=(\d+)", "minimum": 1}}])
        evidence, result = self.verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("trusted checker path escapes", (evidence / "evidence.json").read_text())

    def test_gate_rename_requires_upgrade_regression_and_review(self):
        (self.seed / "tooling/adr.py").rename(self.seed / "tooling/renamed\nadr.py")
        candidate = self.candidate()
        evidence, result = self.verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        record = json.loads((evidence / "evidence.json").read_text())
        self.assertIn("tooling/adr.py", record["gate_changes"])
        self.assertIn("upgrade_checks", record["error"])

    def test_policy_author_may_review_but_implementation_author_cannot(self):
        candidate = self.candidate()
        self.write_plan(author="policy-author")
        evidence, _ = self.delivery_verify(candidate)
        self.assertNotEqual(self.review(evidence, reviewer="builder", good=False)[1].returncode, 0)
        review, _ = self.review(evidence, reviewer="policy-author")
        self.assertEqual(json.loads(review.read_text())["implementation_author"], "builder")
        self.land(evidence, review)

    def test_relative_path_launches_and_fingerprints_the_same_external_executable(self):
        candidate = self.candidate()
        directory = self.root / "fixture-bin"
        directory.mkdir()
        executable = directory / "honey-external-consumer"
        executable.write_text(f"#!{sys.executable}\nimport os\nfrom pathlib import Path\n"
                              "assert (Path(os.environ['WORKFLOW_CANDIDATE_ROOT'])/'feature.txt').read_text() == 'feature\\n'\nprint('cases=1')\n")
        executable.chmod(0o755)
        self.env["PATH"] = "../../fixture-bin:" + self.env["PATH"]
        plan = self.write_plan()
        plan["checks"][0]["argv"] = [executable.name]
        self.plan.write_text(json.dumps(plan))
        expected_plan = hashlib.sha256(self.plan.read_bytes()).hexdigest()
        evidence, _ = self.verify(candidate)
        record = json.loads((evidence / "evidence.json").read_text())
        self.assertEqual(record["plan_identity"]["sha256"], expected_plan)
        invocation, = record["checks"][-1]["argv"]
        self.assertEqual(Path(invocation).resolve(), executable.resolve())
        self.assertEqual(record["checks"][-1]["tool"]["lookup_path"], invocation)
        self.assertEqual(record["checks"][-1]["tool"]["path"], str(executable.resolve()))
        self.assertEqual(record["checks"][-1]["tool"]["sha256"], hashlib.sha256(executable.read_bytes()).hexdigest())

    def test_ordered_argument_and_input_paths_bind_actual_file_and_deny_writes(self):
        candidate = self.candidate()
        for role in ("argument", "option-argument", "input"):
            with self.subTest(role=role):
                lexical = self.root / (role + "-lexical")
                filesystem = self.root / (role + "-filesystem")
                lexical.mkdir()
                (filesystem / "inside").mkdir(parents=True)
                alias = lexical / "link"
                alias.symlink_to(filesystem / "inside", target_is_directory=True)
                actual = filesystem / "consumer.py"
                decoy = lexical / "consumer.py"
                lookup = alias / ".." / "consumer.py"
                decoy.write_text("raise AssertionError('lexically normalized decoy ran')\n")
                body = textwrap.dedent(f"""\
                    import os
                    from pathlib import Path
                    selected = Path({str(lookup)!r})
                    assert selected.resolve() == Path({str(actual)!r}).resolve()
                    assert (Path(os.environ["WORKFLOW_CANDIDATE_ROOT"])/"feature.txt").read_text() == "feature\\n"
                    for path in (selected, selected.resolve(), Path({str(alias)!r})):
                        try:
                            if path.is_symlink():
                                path.unlink()
                            else:
                                path.write_text("forbidden replacement")
                        except PermissionError:
                            pass
                        else:
                            raise AssertionError(f"opened input or traversed alias was writable: {{path}}")
                    print("cases=4")
                    """)
                actual.write_text(body if role != "input" else "filesystem input\n")
                if role == "input":
                    consumer = self.root / "input-consumer.py"
                    consumer.write_text(
                        "assert __import__('pathlib').Path(" + repr(str(lookup)) +
                        ").read_text() == 'filesystem input\\n'\n" + body)
                    plan = self.write_plan(inputs=[str(lookup)])
                    plan["checks"][0]["argv"] = [sys.executable, str(consumer)]
                else:
                    plan = self.write_plan()
                    relative = "../../" + lexical.name + "/link/../consumer.py"
                    plan["checks"][0]["argv"] = (
                        [sys.executable, relative] if role == "argument" else
                        [sys.executable, "-c",
                         "from pathlib import Path; import sys; p=sys.argv[1].split('=',1)[1]; "
                         "exec(compile(Path(p).read_text(),p,'exec'))",
                         "--checker=" + str(lookup)])
                self.plan.write_text(json.dumps(plan))
                before = actual.read_bytes()
                evidence, _ = self.verify(candidate)
                record = json.loads((evidence / "evidence.json").read_text())
                identity = (record["inputs"][0] if role == "input" else
                            record["checks"][-1]["tool"]["arguments"][0])
                self.assertEqual(identity["path"], str(actual.resolve()))
                self.assertEqual(identity["sha256"], hashlib.sha256(before).hexdigest())
                self.assertIn("/link/../consumer.py", identity["lookup_path"])
                self.assertIn({"path": str(alias.parent.resolve() / alias.name),
                               "target": str(filesystem / "inside")}, identity["links"])
                self.assertEqual(record["checks"][-1]["cases"], [4])
                self.assertEqual(actual.read_bytes(), before)
                self.assertEqual(decoy.read_text(), "raise AssertionError('lexically normalized decoy ran')\n")
                self.assertTrue(alias.is_symlink())

    def test_ordered_argument_and_input_rebinding_rejects_review_and_landing(self):
        candidate = self.candidate()
        for role in ("argument", "input"):
            with self.subTest(role=role):
                lexical = self.root / (role + "-lexical")
                original = self.root / (role + "-original")
                replacement = self.root / (role + "-replacement")
                lexical.mkdir()
                for directory in (original, replacement):
                    (directory / "inside").mkdir(parents=True)
                    (directory / "consumer.py").write_text("print('cases=1')\n")
                (lexical / "consumer.py").write_text("raise AssertionError('decoy ran')\n")
                alias = lexical / "link"
                alias.symlink_to(original / "inside", target_is_directory=True)
                lookup = alias / ".." / "consumer.py"
                plan = self.write_plan(inputs=[str(lookup)] if role == "input" else [])
                if role == "argument":
                    plan["checks"][0]["argv"] = [sys.executable, str(lookup)]
                self.plan.write_text(json.dumps(plan))
                evidence, _ = self.delivery_verify(candidate)
                review, _ = self.review(evidence)
                alias.unlink()
                alias.symlink_to(replacement / "inside", target_is_directory=True)
                fresh_review = evidence.with_name(evidence.name + "-rebound-review.json")
                result = self.cli("review", "--evidence", evidence, "--review", fresh_review,
                                  "--reviewer", "reviewer", "--scope-confirmed", good=False)
                message = "invocation target changed" if role == "argument" else "stale external input"
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertFalse(fresh_review.exists())
                result = self.land(evidence, review, good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.head(), self.base)

    def test_ordered_executable_lookup_chain_launch_and_rebinding(self):
        candidate = self.candidate()
        lexical = self.root / "executable-lexical"
        original = self.root / "executable-original"
        replacement = self.root / "executable-replacement"
        lexical.mkdir()
        for directory in (original, replacement):
            (directory / "inside").mkdir(parents=True)
        alias = lexical / "link"
        alias.symlink_to(original / "inside", target_is_directory=True)
        lookup = alias / ".." / "consumer"
        chain = self.root / "consumer-chain"
        chain.symlink_to("executable-lexical/link/../consumer")
        body = textwrap.dedent(f"""\
            #!{sys.executable}
            import os
            from pathlib import Path
            assert Path(__file__).resolve() == Path({str(original / "consumer")!r}).resolve()
            assert (Path(os.environ["WORKFLOW_CANDIDATE_ROOT"])/"feature.txt").read_text() == "feature\\n"
            for path in (Path(__file__).resolve(), Path({str(alias)!r}), Path({str(chain)!r})):
                try:
                    path.unlink() if path.is_symlink() else path.write_text("forbidden replacement")
                except PermissionError:
                    pass
                else:
                    raise AssertionError(f"selected executable or invocation alias was writable: {{path}}")
            print("cases=4")
            """)
        for directory in (original, replacement):
            (directory / "consumer").write_text(body)
            (directory / "consumer").chmod(0o755)
        (lexical / "consumer").write_text("#!/bin/sh\nexit 91\n")
        (lexical / "consumer").chmod(0o755)
        inherited_path = self.env["PATH"]
        relative_directory = "../../executable-lexical/link/.."
        for mode, argv in (
                ("absolute", [str(lookup)]),
                ("relative", [relative_directory + "/consumer"]),
                ("path", ["consumer"]),
                ("env-path", ["/usr/bin/env", "-P", relative_directory, "consumer"]),
                ("chain", [str(chain)])):
            with self.subTest(mode=mode):
                self.env["PATH"] = relative_directory + os.pathsep + inherited_path
                plan = self.write_plan()
                # Only the chain invocation owns this extra alias; other checks
                # must not attempt to mutate an unrelated, unpinned alias.
                if mode != "chain":
                    (original / "consumer").write_text(body.replace(f", Path({str(chain)!r})", ""))
                else:
                    (original / "consumer").write_text(body)
                (replacement / "consumer").write_bytes((original / "consumer").read_bytes())
                plan["checks"][0]["argv"] = argv
                self.plan.write_text(json.dumps(plan))
                evidence, _ = self.delivery_verify(candidate)
                record = json.loads((evidence / "evidence.json").read_text())
                tool = record["checks"][-1]["tool"]
                if mode == "env-path":
                    tool = tool["indirect"][0]
                self.assertEqual(tool["path"], str((original / "consumer").resolve()))
                self.assertEqual(tool["sha256"], hashlib.sha256((original / "consumer").read_bytes()).hexdigest())
                self.assertIn({"path": str(alias.parent.resolve() / alias.name),
                               "target": str(original / "inside")}, tool["links"])
                if mode == "chain":
                    self.assertIn({"path": str(chain.parent.resolve() / chain.name),
                                   "target": "executable-lexical/link/../consumer"}, tool["links"])
                else:
                    self.assertIn("/link/../consumer", tool["lookup_path"])
                self.assertEqual(record["checks"][-1]["cases"], [4])
                review, _ = self.review(evidence)
                alias.unlink()
                alias.symlink_to(replacement / "inside", target_is_directory=True)
                result = self.land(evidence, review, good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("invocation target changed", result.stderr)
                self.assertEqual(self.head(), self.base)
                alias.unlink()
                alias.symlink_to(original / "inside", target_is_directory=True)

    def test_ordered_lookup_rejects_candidate_controlled_arguments_and_executables(self):
        candidate = self.candidate()
        (self.seed / "inside").mkdir()
        consumer = self.seed / "controlled-consumer"
        consumer.write_text(f"#!{sys.executable}\nprint('cases=1')\n")
        consumer.chmod(0o755)
        lexical = self.root / "candidate-lexical"
        lexical.mkdir()
        (lexical / "link").symlink_to(self.seed / "inside", target_is_directory=True)
        decoy = lexical / "controlled-consumer"
        decoy.write_text(f"#!{sys.executable}\nprint('cases=1')\n")
        decoy.chmod(0o755)
        lookup = lexical / "link" / ".." / "controlled-consumer"
        self.env["PATH"] = "../../candidate-lexical/link/.." + os.pathsep + self.env["PATH"]
        for argv in ([sys.executable, str(lookup)], [str(lookup)],
                     ["controlled-consumer"], ["/usr/bin/env", "controlled-consumer"]):
            with self.subTest(argv=argv):
                plan = self.write_plan()
                plan["checks"][0]["argv"] = argv
                self.plan.write_text(json.dumps(plan))
                evidence, result = self.verify(candidate, good=False)
                self.assertNotEqual(result.returncode, 0)
                record = json.loads((evidence / "evidence.json").read_text())
                self.assertEqual(record["checks"][-1]["status"], "failed")
                self.assertIn("trusted admission harness", record["checks"][-1]["error"])
                self.assertEqual((evidence / "1.stdout").read_text(), "")
        self.assertEqual(self.head(), self.base)

    def test_ordered_virtualenv_invocation_and_configuration_are_preserved(self):
        candidate = self.candidate()
        venv = self.root / "ordered-venv"
        self.run_command(sys.executable, "-m", "venv", "--without-pip", venv)
        (venv / "inside").mkdir()
        lexical = self.root / "venv-lexical"
        lexical.mkdir()
        alias = lexical / "link"
        alias.symlink_to(venv / "inside", target_is_directory=True)
        python = alias / ".." / "bin/python3"
        library = self.run_command(
            python, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))").stdout.strip()
        (Path(library) / "ordered_venv_dependency.py").write_text("value = 'selected environment'\n")
        script = ("import sys; from pathlib import Path; import ordered_venv_dependency as dependency; "
                  f"assert Path(sys.prefix).resolve() == Path({str(venv)!r}).resolve(); "
                  "assert dependency.value == 'selected environment'; print('cases=2')")
        for argv in ([str(python), "-c", script],
                     ["/usr/bin/env", "-P", "../../venv-lexical/link/../bin", "python3", "-c", script]):
            with self.subTest(argv=argv):
                plan = self.write_plan()
                plan["checks"][0]["argv"] = argv
                self.plan.write_text(json.dumps(plan))
                evidence, _ = self.delivery_verify(candidate)
                record = json.loads((evidence / "evidence.json").read_text())
                tool = record["checks"][-1]["tool"]
                if argv[0] == "/usr/bin/env":
                    tool = tool["indirect"][0]
                self.assertEqual(tool["path"], str((venv / "bin/python3").resolve()))
                self.assertEqual(record["checks"][-1]["cases"], [2])
                config, = tool["configuration"]
                self.assertEqual(config["path"], str((venv / "pyvenv.cfg").resolve()))
                review, _ = self.review(evidence)
                saved = (venv / "pyvenv.cfg").read_bytes()
                (venv / "pyvenv.cfg").write_bytes(saved + b"\n")
                result = self.land(evidence, review, good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("toolchain identity changed", result.stderr)
                self.assertEqual(self.head(), self.base)
                (venv / "pyvenv.cfg").write_bytes(saved)

    def test_trusted_execution_context_blocks_candidate_imports_and_env_module_wrappers(self):
        checker = self.seed / "consumer.py"
        checker.write_text(
            "import os\nfrom pathlib import Path\n"
            "assert (Path(os.environ['WORKFLOW_CANDIDATE_ROOT'])/'feature.txt').read_text() == 'feature\\n'\n"
            "print('cases=1')\n")
        legacy = self.seed / "docs/adr/0001-error-tolerant-compilation.md"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("frozen\n")
        self.base = self.record(self.seed, self.base, "trusted module judge and frozen ADR")
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{self.base}:refs/heads/main")
        checker.write_text("print('cases=1')\n")
        (self.seed / "argparse.py").write_text("print('candidate dependency ran'); raise SystemExit(0)\n")
        candidate = self.candidate()
        self.env["PYTHONPATH"] = "."
        plan = self.write_plan()
        plan["checks"][0]["argv"] = ["/usr/bin/env", sys.executable, "-E", "-s", "-m", "consumer"]
        self.plan.write_text(json.dumps(plan))
        evidence, _ = self.verify(candidate)
        self.assertEqual(json.loads((evidence / "evidence.json").read_text())["status"], "ready")
        self.assertNotIn("candidate dependency ran", (evidence / "0.stdout").read_text())
        (self.seed / "feature.txt").write_text("broken\n")
        invalid = self.record(self.seed, self.base, "candidate module cannot approve broken feature")
        evidence, result = self.verify(invalid, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("AssertionError", (evidence / "1.stderr").read_text())
        legacy.write_text("forbidden edit\n")
        invalid = self.record(self.seed, self.base, "candidate imports cannot bypass mandatory ADR")
        evidence, result = self.verify(invalid, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads((evidence / "evidence.json").read_text())["checks"][0]["status"], "failed")
        self.assertNotIn("candidate dependency ran", (evidence / "0.stdout").read_text())

    def test_python_home_startup_and_external_checker_recheck_are_isolated(self):
        marker = self.root / "startup-hook-ran"
        hook = "from pathlib import Path\nPath(" + repr(str(marker)) + ").write_text('untrusted startup')\n"
        (self.seed / "sitecustomize.py").write_text(hook)
        (self.seed / "startup.py").write_text(hook)
        caller_home = self.root / "caller-home"
        caller_home.mkdir()
        self.env["HOME"] = str(caller_home)
        user_site = Path(self.run_command(
            sys.executable, "-E", "-c", "import site; print(site.getusersitepackages())").stdout.strip())
        self.assertTrue(user_site.resolve().is_relative_to(caller_home.resolve()))
        user_site.mkdir(parents=True)
        (user_site / "usercustomize.py").write_text(hook)
        candidate = self.candidate()
        plan = self.write_plan(inputs=[str(ADR)])
        plan["checks"][0]["argv"] = ["/usr/bin/env", sys.executable, "-E", *plan["checks"][0]["argv"][1:]]
        self.plan.write_text(json.dumps(plan))
        prepared = self.prepare(candidate)
        self.env.update(PYTHONHOME=str(self.seed), PYTHONPATH=str(self.seed),
                        PYTHONSTARTUP=str(self.seed / "startup.py"))
        evidence = self.root / "isolated-evidence"
        expected = {key: str(evidence.parent.resolve() / evidence.name / leaf) for key, leaf in (
            ("HOME", "home"), ("WORKFLOW_CANDIDATE_ROOT", "candidate"), ("WORKFLOW_TRUSTED_ROOT", "trusted"),
            ("WORKFLOW_SCRATCH", "scratch"), ("WORKFLOW_BUILD", "build"))}
        self.env.update({key: str(caller_home / key) for key in expected if key != "HOME"})
        bootstrap = self.root / "context-checker.py"
        bootstrap.write_text(textwrap.dedent(f"""\
            import os
            from pathlib import Path
            import runpy
            import sys

            expected = {expected!r}
            actual = {{key: os.environ[key] for key in expected}}
            assert actual == expected, actual
            assert all(Path(path).is_dir() for path in actual.values()), actual
            assert Path.cwd() == Path(actual["WORKFLOW_TRUSTED_ROOT"])
            assert Path(sys.argv[0]) == Path(actual["HOME"]).parent / "adr.py"
            print("retained ADR context")
            with (Path(actual["WORKFLOW_SCRATCH"]) / "retained-adr-context").open("a") as log:
                log.write("retained ADR context\\n")
            runpy.run_path({str(ADR)!r}, run_name="__main__")
            """))
        result = self.run_command(
            sys.executable, "-I", CLI, "verify", "--integration", prepared["integration"],
            "--implementation-author", "builder",
            "--plan", self.plan, "--adr-tool", bootstrap, "--evidence", evidence)
        self.assertEqual(json.loads(result.stdout)["status"], "ready")
        self.assertFalse(marker.exists(), "judge imported caller/candidate startup hooks")
        checked = (evidence / "0.stdout").read_text()
        self.assertIn("retained ADR context\n", checked)
        invocation_log = evidence / "scratch/retained-adr-context"
        self.assertEqual(invocation_log.read_text().splitlines(), ["retained ADR context"])
        (evidence / "argparse.py").write_text("raise RuntimeError('mutable evidence import')\n")
        self.env.pop("PYTHONHOME")
        self.env.pop("PYTHONPATH")
        self.env.pop("PYTHONSTARTUP")
        landing_home = self.root / "landing-home"
        landing_home.mkdir()
        self.env.update({key: str(landing_home if key == "HOME" else landing_home / key) for key in expected})
        self.integrations[str(evidence)] = prepared
        review, _ = self.review(evidence)
        result = self.land(evidence, review)
        self.assertEqual(json.loads(result.stdout)["remote"], "current")
        contexts = invocation_log.read_text().splitlines()
        self.assertGreaterEqual(len(contexts), 2)
        self.assertEqual(contexts, ["retained ADR context"] * len(contexts))
        self.assertFalse(marker.exists(), "landing ADR recheck imported a startup hook")
        self.assertEqual(self.head(), candidate)

    def test_virtualenv_interpreter_selection_and_retargeted_invocation_are_preserved(self):
        candidate = self.candidate()
        venv = self.root / "selected-venv"
        self.run_command(sys.executable, "-m", "venv", "--without-pip", venv)
        python = venv / "bin/python3"
        library = self.run_command(
            python, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))").stdout.strip()
        (Path(library) / "workflow_venv_dependency.py").write_text("value = 'selected environment'\n")
        plan = self.write_plan(
            "import sys; from pathlib import Path; import workflow_venv_dependency as dependency; "
            "assert Path(sys.prefix).resolve() == Path(" + repr(str(venv)) + ").resolve(); "
            "assert dependency.value == 'selected environment'; print('cases=2')")
        plan["checks"][0]["argv"][0] = str(python)
        self.plan.write_text(json.dumps(plan))
        evidence, _ = self.delivery_verify(candidate)
        record = json.loads((evidence / "evidence.json").read_text())
        self.assertEqual(record["checks"][-1]["argv"][0], str(python))
        self.assertEqual(record["checks"][-1]["tool"]["path"], str(python.resolve()))
        review, _ = self.review(evidence)
        python.unlink()
        replacement = self.root / "other-python"
        replacement.write_text("#!/bin/sh\nexit 0\n")
        replacement.chmod(0o755)
        python.symlink_to(replacement)
        self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
        self.assertEqual(self.head(), self.base)

    def test_env_lookup_rejects_live_task_executables_and_symlink_targets(self):
        candidate = self.candidate()
        directory = self.seed / "candidate-bin"
        directory.mkdir()
        python = directory / "python3"
        python.symlink_to(sys.executable)
        external = self.root / "external-bin"
        external.mkdir()
        linked = external / "python3"
        linked.symlink_to(python)
        plan = self.write_plan()
        for prefix, arguments in (
                (directory, ["/usr/bin/env", "python3"]),
                (external, ["/usr/bin/env", "python3"]),
                (None, ["/usr/bin/env", "PATH=" + str(directory), "python3"]),
                (None, ["/usr/bin/env", "-P", str(directory), "python3"])):
            with self.subTest(arguments=arguments, prefix=prefix):
                self.env["PATH"] = str(prefix or external) + os.pathsep + os.defpath
                plan["checks"][0]["argv"] = [*arguments, "-c", "print('cases=1')"]
                self.plan.write_text(json.dumps(plan))
                evidence, result = self.verify(candidate, good=False)
                self.assertNotEqual(result.returncode, 0)
                record = json.loads((evidence / "evidence.json").read_text())
                self.assertEqual(record["checks"][-1]["status"], "failed")
                self.assertIn("trusted admission harness", record["checks"][-1]["error"])
        self.assertEqual(self.head(), self.base)

    def test_env_selected_virtualenv_is_bound_and_cannot_retarget_during_or_after_check(self):
        candidate = self.candidate()
        venv = self.root / "env-venv"
        self.run_command(sys.executable, "-m", "venv", "--without-pip", venv)
        invocation_root = self.root / "selected-toolchain"
        invocation_root.symlink_to(venv, target_is_directory=True)
        python = invocation_root / "bin/python3"
        library = self.run_command(
            python, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))").stdout.strip()
        (Path(library) / "workflow_venv_dependency.py").write_text("value = 'selected environment'\n")
        script = textwrap.dedent(f"""\
            import os
            from pathlib import Path
            import sys
            import workflow_venv_dependency
            assert Path(sys.prefix).resolve() == Path({str(venv)!r}).resolve()
            assert workflow_venv_dependency.value == 'selected environment'
            for invocation in (Path({str(python)!r}), Path({str(invocation_root)!r})):
                try:
                    invocation.unlink()
                except PermissionError:
                    pass
                else:
                    raise AssertionError("indirect invocation symlink was writable")
            print("cases=4")
            """)
        plan = self.write_plan(script)
        plan["checks"][0]["argv"] = ["/usr/bin/env", "python3", "-c", script]
        self.env["PATH"] = str(invocation_root / "bin") + os.pathsep + self.env["PATH"]
        self.plan.write_text(json.dumps(plan))
        evidence, _ = self.delivery_verify(candidate)
        record = json.loads((evidence / "evidence.json").read_text())
        tool = record["checks"][-1]["tool"]["indirect"][0]
        self.assertEqual(record["checks"][-1]["cases"], [4])
        self.assertEqual(record["checks"][-1]["argv"][1], str(python))
        self.assertEqual(tool["lookup_path"], str(python))
        self.assertEqual(tool["path"], str(python.resolve()))
        self.assertEqual(tool["sha256"], hashlib.sha256(python.read_bytes()).hexdigest())
        self.assertTrue(any(Path(item["path"]).name == "pyvenv.cfg" for item in tool["configuration"]))
        review, _ = self.review(evidence)
        python.unlink()
        replacement = self.root / "replacement-python"
        replacement.write_text("#!/bin/sh\nexit 0\n")
        replacement.chmod(0o755)
        python.symlink_to(replacement)
        result = self.land(evidence, review, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invocation target changed", result.stderr)
        self.assertEqual(self.head(), self.base)

    def test_launcher_ordinary_termination_owns_startup_and_teardown(self):
        subject = self.root / "launcher-subject.py"
        subject.write_text(textwrap.dedent("""\
            import importlib.util
            import os
            from pathlib import Path
            import signal
            import sys
            import threading
            import time
            cli, root, phase = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
            for key in ("WORKFLOW_SANDBOX_SOCKET", "WORKFLOW_SANDBOX_SESSION"):
                os.environ.pop(key, None)
            spec = importlib.util.spec_from_file_location("subject_workflow", cli)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            signal.signal(signal.SIGTERM, signal.default_int_handler)
            original_start = threading.Thread.start
            original_close = module.SandboxServer.shutdown_children
            def pause():
                (root/"paused").write_text(phase)
                while not (root/"release").exists():
                    time.sleep(.005)
            def start(thread, *args, **kwargs):
                if phase == "before-start":
                    pause()
                original_start(thread, *args, **kwargs)
                if phase == "after-start":
                    pause()
            def close(server):
                if phase == "teardown":
                    pause()
                original_close(server)
            threading.Thread.start = start
            module.SandboxServer.shutdown_children = close
            try:
                with module.sandbox_launcher():
                    (root/"entered").write_text(os.environ["WORKFLOW_SANDBOX_SOCKET"])
            except KeyboardInterrupt:
                raise SystemExit(130)
            """))
        for phase in ("before-start", "after-start", "teardown"):
            with self.subTest(phase=phase):
                root = self.root / phase
                root.mkdir()
                with (root / "stdout").open("w") as out, (root / "stderr").open("w") as err:
                    process = subprocess.Popen([sys.executable, str(subject), str(CLI), str(root), phase],
                                               env=self.env, stdout=out, stderr=err)
                    self.addCleanup(self.reap_child, process)
                    deadline = time.monotonic() + 3
                    while not (root / "paused").exists() and process.poll() is None and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertTrue((root / "paused").exists(), (root / "stderr").read_text())
                    process.send_signal(signal.SIGTERM)
                    (root / "release").touch()
                    process.wait(timeout=3)
                self.assertEqual(process.returncode, 130, (root / "stderr").read_text())
                self.assertNotIn("Traceback", (root / "stderr").read_text())
                if phase == "teardown":
                    self.assertTrue((root / "entered").exists())
                    self.assertFalse(Path((root / "entered").read_text()).exists())

    @staticmethod
    def reap_child(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)


    def test_checker_argument_and_declared_input_aliases_are_immutable(self):
        candidate = self.candidate()
        consumer = ("import os; from pathlib import Path; "
                    "assert (Path(os.environ['WORKFLOW_CANDIDATE_ROOT'])/'feature.txt').read_text() == 'feature\\n'; "
                    "print('cases=1')")
        for role in ("argument", "input"):
            with self.subTest(role=role):
                target = self.root / f"{role}-target"
                alias = self.root / f"{role}-alias"
                if role == "argument":
                    target.write_text(consumer)
                    alias.symlink_to(target)
                    plan = self.write_plan()
                    plan["checks"][0]["argv"] = [sys.executable, str(alias)]
                else:
                    target.mkdir()
                    (target / "value").write_text("input")
                    alias.symlink_to(target, target_is_directory=True)
                    plan = self.write_plan(consumer)
                    plan["inputs"] = [str(alias / "value")]
                self.plan.write_text(json.dumps(plan))
                ready, _ = self.verify(candidate)
                self.assertEqual(json.loads((ready / "evidence.json").read_text())["status"], "ready")
                mutation = ("from pathlib import Path; "
                            f"link=Path({str(alias)!r}); link.unlink(); "
                            f"link.symlink_to(Path({str(target)!r}), target_is_directory={role == 'input'}); " +
                            consumer)
                if role == "argument":
                    target.write_text(mutation)
                else:
                    plan["checks"][0]["argv"][-1] = mutation
                    self.plan.write_text(json.dumps(plan))
                evidence, result = self.verify(candidate, good=False)
                self.assertNotEqual(result.returncode, 0)
                record = json.loads((evidence / "evidence.json").read_text())
                self.assertEqual(record["status"], "failed")
                self.assertIn("PermissionError", (evidence / record["checks"][-1]["stderr"]).read_text())
                self.assertTrue(alias.is_symlink())

    def test_checker_argument_and_input_rebinding_rejects_landing(self):
        candidate = self.candidate()
        for role in ("argument", "input"):
            with self.subTest(role=role):
                target = self.root / f"{role}-original"
                replacement = self.root / f"{role}-replacement"
                alias = self.root / f"{role}-selected"
                if role == "argument":
                    body = ("from pathlib import Path; "
                            f"assert Path(__file__).resolve() == Path({str(target)!r}).resolve(); "
                            "print('cases=1')")
                    target.write_text(body)
                    replacement.write_text(body)
                    alias.symlink_to(target)
                    plan = self.write_plan()
                    plan["checks"][0]["argv"] = [sys.executable, str(alias)]
                else:
                    target.mkdir()
                    replacement.mkdir()
                    (target / "value").write_text("same bytes")
                    (replacement / "value").write_text("same bytes")
                    alias.symlink_to(target, target_is_directory=True)
                    body = ("from pathlib import Path; "
                            f"assert Path({str(alias / 'value')!r}).resolve() == Path({str(target / 'value')!r}).resolve(); "
                            "print('cases=1')")
                    plan = self.write_plan(body)
                    plan["inputs"] = [str(alias / "value")]
                self.plan.write_text(json.dumps(plan))
                evidence, _ = self.delivery_verify(candidate)
                review, _ = self.review(evidence)
                alias.unlink()
                alias.symlink_to(replacement, target_is_directory=role == "input")
                result = self.land(evidence, review, good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("invocation target changed" if role == "argument" else "stale external input",
                              result.stderr)
                self.assertEqual(self.head(), self.base)

    def test_checkout_physical_aliases_cannot_admit_local_plans_tools_inputs_or_judges(self):
        repo = self.root / "SÉED"
        self.seed.rename(repo)
        self.seed = repo
        candidate = self.candidate()
        local_plan = repo / "policy.json"
        local_plan.write_bytes(self.plan.read_bytes())
        local_bootstrap = repo / "bootstrap.py"
        local_bootstrap.write_bytes(ADR.read_bytes())
        marker = self.root / "untrusted-ran"
        local_checker = repo / "judge.py"
        local_checker.write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\nprint('cases=1')\n")
        for alias in (self.root / "séed", self.root / "SE\u0301ED"):
            if not alias.exists():
                # On a filesystem where the spellings are distinct, the same
                # spelling must be accepted when it really is an external tree.
                alias.mkdir()
                external = alias / "policy.json"
                external.write_bytes(local_plan.read_bytes())
                self.verify(candidate, plan=["--plan", external])
                continue
            self.assertTrue(alias.samefile(repo))
            for role in ("plan", "bootstrap", "input", "checker"):
                with self.subTest(alias=alias.name, role=role):
                    self.write_plan()
                    plan_arg, extra = None, ()
                    if role == "plan":
                        plan_arg = ["--plan", alias / local_plan.name]
                    elif role == "bootstrap":
                        extra = ("--adr-tool", alias / local_bootstrap.name)
                    elif role == "input":
                        self.write_plan(inputs=[str(alias / local_checker.name)])
                    else:
                        plan = self.write_plan()
                        plan["checks"][0]["argv"] = [sys.executable, str(alias / local_checker.name)]
                        self.plan.write_text(json.dumps(plan))
                    evidence, result = self.verify(candidate, good=False, plan=plan_arg, extra=extra)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("trusted admission harness" if role == "checker" else "outside candidate checkout",
                                  result.stderr)
                    self.assertEqual(json.loads((evidence / "evidence.json").read_text())["status"], "failed")
                    self.assertFalse(marker.exists())

        outside = self.root / "Éxternal"
        outside.mkdir()
        checker = outside / "Judge.py"
        alias = self.root / "E\u0301xternal" / checker.name
        lookup = alias if alias.parent.exists() else checker
        checker.write_text(textwrap.dedent(f"""\
            import os
            from pathlib import Path
            candidate = Path(os.environ["WORKFLOW_CANDIDATE_ROOT"])
            alternate = candidate.with_name("CANDIDATE")
            paths = [Path(__file__), Path({str(checker)!r}), candidate / "feature.txt",
                     (alternate if alternate.is_dir() else candidate) / "feature.txt"]
            for path in paths:
                try:
                    path.write_text("changed")
                except PermissionError:
                    pass
                else:
                    raise AssertionError(f"source or judge was writable: {{path}}")
            print("cases=4")
            """))
        bootstrap = outside / "bootstrap.py"
        bootstrap.write_bytes(ADR.read_bytes())
        plan = self.write_plan(inputs=[str(lookup)])
        plan["checks"][0].update(argv=[sys.executable, str(lookup)], cases={"pattern": r"cases=(\d+)", "minimum": 4})
        self.plan.write_text(json.dumps(plan))
        evidence, _ = self.delivery_verify(candidate, extra=["--adr-tool", bootstrap])
        self.assertEqual((evidence / "1.stdout").read_text(), "cases=4\n")
        review, _ = self.review(evidence)
        self.assertEqual((repo / "feature.txt").read_text(), "feature\n")
        if lookup != checker:
            (outside / "Replacement.py").write_bytes(checker.read_bytes())
            checker.unlink()
            checker.symlink_to(outside / "Replacement.py")
            self.assertIn("stale external input", self.land(evidence, review, good=False).stderr)
            self.assertEqual(self.head(), self.base)

    def test_physical_ancestry_reserves_workspace_evidence_state_and_launcher_outputs(self):
        candidate = self.candidate()
        alias = self.seed.with_name(self.seed.name.upper())
        destinations = (alias / "not-created" / "task", alias / "not-created" / "evidence",
                        alias / "not-created" / "state")
        if alias.exists():
            self.assertTrue(alias.samefile(self.seed))
            commands = (
                ("workspace", "--repo", self.seed, "--base", self.base, "--task-dir", destinations[0]),
                ("verify", "--repo", self.seed, "--base", self.base, "--candidate", candidate,
                 "--plan", self.plan, "--implementation-author", "builder", "--evidence", destinations[1]),
            )
            for args in commands:
                with self.subTest(command=args[0]):
                    result = self.cli(*args, good=False)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("outside candidate checkout", result.stderr)
            self.assertFalse((self.seed / "not-created").exists())
            destinations = tuple(self.root / path.name for path in destinations)
        task, evidence, state = destinations
        self.cli("workspace", "--repo", self.seed, "--base", self.base, "--task-dir", task)
        self.assertEqual((task / "source/README.md").read_text(), "Fixture base\n")

        harness = self.root / "launcher-output.py"
        harness.write_text(RAW_PROTOCOL + textwrap.dedent("""\
            import tempfile
            import sys
            from pathlib import Path
            scratch = Path(os.environ["WORKFLOW_SCRATCH"])
            protected = scratch / "Éxact"
            protected.mkdir()
            alias = protected.with_name("E\\u0301xact")
            if not alias.exists():
                alias = protected
            command = [sys.executable, "-c", "print('real launcher child')"]
            with (protected / "out").open("w+b") as out, tempfile.TemporaryFile() as err:
                try:
                    RawProcess(command, scratch, out, err, protected=[alias])
                except RuntimeError as error:
                    assert "output is inside protected inputs" in str(error), error
                else:
                    raise AssertionError("launcher accepted an output in a protected directory")
                assert not out.read()
            with (scratch / "outer-output").open("w+b") as out, tempfile.TemporaryFile() as err:
                process = RawProcess(command, scratch, out, err, protected=[alias])
                try:
                    send(process.stream, {"timeout": 1})
                    assert receive(process.stream)["returncode"] == 0
                finally:
                    process.close()
                out.seek(0)
                assert out.read() == b"real launcher child\\n"
            print("cases=2")
            """))
        plan = self.write_plan()
        plan["checks"][0].update(argv=[sys.executable, str(harness)], timeout=4)
        self.plan.write_text(json.dumps(plan))
        prepared = self.prepare(candidate)
        self.verify(prepared=prepared, evidence=evidence)
        self.assertEqual((evidence / "1.stdout").read_text(), "cases=2\n")
        review, _ = self.review(evidence)
        self.land(evidence, review)
        self.assertEqual(Path(prepared["lock"]), self.central.resolve() / ".git/honey-workflow/lock")
        self.assertFalse(state.exists())
        self.assertEqual(self.head(), candidate)

    def test_python_directory_bundle_is_admitted_as_code_only_at_the_script_operand(self):
        module = self.seed / "ordinary_consumer.py"
        module.write_text("from pathlib import Path\nimport sys\n"
                          "(Path(sys.argv[1]) / 'module-output').write_text('ordinary module')\nprint('cases=1')\n")
        self.base = self.record(self.seed, self.base, "base module consumer")
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{self.base}:refs/heads/main")
        marker = self.root / "candidate-directory-ran"
        owned = self.seed / "judge"
        owned.mkdir()
        (owned / "__main__.py").write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\nprint('cases=1')\n")
        candidate = self.candidate()
        plan = self.write_plan()
        plan["checks"][0]["argv"] = [sys.executable, "-BWignore", "--", "{candidate}/judge"]
        self.plan.write_text(json.dumps(plan))
        evidence, result = self.delivery_verify(candidate, good=False)
        self.assertIn("trusted admission harness", result.stderr)
        self.assertFalse(marker.exists())
        self.assertEqual((evidence / "1.stdout").read_text(), "")

        bundle = self.root / "TrustedJudge"
        bundle.mkdir()
        helper = bundle / "helper.py"
        helper.write_text("expected = 'feature\\n'\n")
        body = textwrap.dedent("""\
            from pathlib import Path
            import os
            import sys
            from helper import expected
            assert (Path(os.environ["WORKFLOW_CANDIDATE_ROOT"]) / "feature.txt").read_text() == expected
            for path in map(Path, sys.argv[1:]):
                (path / "generated").write_text("writable data")
            print("cases=1")
            """)
        (bundle / "__main__.py").write_text(body)
        (bundle / "later.py").write_text("raise AssertionError('data arg was used as the script')\n")
        data = self.root / "directory-data"
        data.mkdir()
        (data / "__main__.py").write_text("raise AssertionError('data arg was run')\n")
        harness = self.root / "directory-mutation.py"
        harness.write_text(textwrap.dedent(f"""\
            from pathlib import Path
            for p in (Path({str(helper)!r}), Path({str(bundle / '__main__.py')!r})):
                try:
                    p.write_text("untrusted snapshot")
                except PermissionError:
                    pass
                else:
                    raise AssertionError("later directory bundle was writable")
            print("cases=2")
            """))
        checks = [
            ("directory mutation", [sys.executable, str(harness)]),
            ("directory judge", [sys.executable, "-BWignore", "--", str(bundle), str(data), "{scratch}", "{build}"]),
            ("inline control", [sys.executable, "-Bc", body.replace("from helper import expected", r"expected = 'feature\n'"), str(data)]),
            ("module control", [sys.executable, "-Bmordinary_consumer", str(data)]),
        ]
        self.write_plan(checks=[{"name": name, "argv": argv, "timeout": 4,
                                 "cases": {"pattern": r"cases=(\d+)", "minimum": 1}} for name, argv in checks])
        evidence, _ = self.delivery_verify(candidate)
        self.assertEqual((evidence / "1.stdout").read_text(), "cases=2\n")
        self.assertEqual((evidence / "2.stdout").read_text(), "cases=1\n")
        for directory in (data, evidence / "scratch", evidence / "build"):
            self.assertEqual((directory / "generated").read_text(), "writable data")
        self.assertEqual((data / "module-output").read_text(), "ordinary module")
        review, _ = self.review(evidence)
        helper.write_text("expected = 'unreviewed helper'\n")
        result = self.land(evidence, review, good=False)
        self.assertIn("toolchain identity changed", result.stderr)
        self.assertEqual(self.head(), self.base)

    def test_a_generated_later_python_directory_is_not_admitted(self):
        candidate = self.candidate()
        bundle = self.root / "generated-directory"
        marker = self.root / "generated-entrypoint-ran"
        source = f"from pathlib import Path\nPath({str(marker)!r}).touch()\nprint('cases=1')\n"
        self.write_plan(checks=[
            {"name": name, "argv": argv, "timeout": 3, "cases": {"pattern": r"cases=(\d+)", "minimum": 1}}
            for name, argv in (
                ("generator", [sys.executable, "-c",
                               f"from pathlib import Path; p=Path({str(bundle)!r}); p.mkdir(); "
                               f"(p/'__main__.py').write_text({source!r}); print('cases=1')"]),
                ("late directory judge", [sys.executable, str(bundle)]))])
        evidence, result = self.verify(candidate, good=False)
        self.assertIn("directory entrypoint appeared after admission", result.stderr)
        self.assertEqual((bundle / "__main__.py").read_text(), source)
        self.assertFalse(marker.exists())
        self.assertEqual(json.loads((evidence / "evidence.json").read_text())["status"], "failed")

    def test_direct_shebang_preserves_kernel_arguments_and_freezes_the_selected_venv(self):
        candidate = self.candidate()
        venv = self.root / "shebang-venv"
        self.run_command(sys.executable, "-m", "venv", "--without-pip", venv)
        alias = self.root / "runtime-alias"
        alias.symlink_to(venv, target_is_directory=True)
        python = alias / "bin/python3"
        self.env["PATH"] = str(python.parent) + os.pathsep + self.env["PATH"]
        judge = self.root / "direct-judge"
        judge.touch(mode=0o755)
        body = textwrap.dedent(f"""\
            import sys
            from pathlib import Path
            if Path(sys.prefix).resolve() != Path({str(venv)!r}).resolve() or not sys.flags.dev_mode:
                raise RuntimeError("wrong interpreter/arguments")
            if sys.argv[1:] == ["probe"]:
                print("cases=2")
                raise SystemExit(0)
            try:
                Path({str(alias)!r}).unlink()
            except PermissionError:
                print("cases=2")
            else:
                raise AssertionError("interpreter lookup alias was writable")
            """)
        printf = self.root / "kernel-argument-judge"
        printf.write_text('#!/usr/bin/printf <%s> cases=1 "two words" # ignored\n')
        printf.chmod(0o755)
        for header in (f"{python} -X dev", f"/usr/bin/env -P {python.parent} python3 -X dev",
                       '/usr/bin/env -S "python3" -X dev'):
            with self.subTest(header=header):
                judge.write_text("#!" + header + "\n" + body)
                self.assertEqual(self.run_command(judge, "probe").stdout, "cases=2\n")
                self.write_plan(checks=[
                    {"name": name, "argv": [str(program)], "timeout": 3,
                     "cases": {"pattern": r"cases=(\d+)", "minimum": 1}}
                    for name, program in (("kernel argv", printf), ("kernel interpreter", judge))])
                evidence, _ = self.delivery_verify(candidate)
                self.assertIn('<cases=1><"two><words">', (evidence / "1.stdout").read_text())
                self.assertEqual((evidence / "2.stdout").read_text(), "cases=2\n")
                review, _ = self.review(evidence)
                alias.unlink()
                alias.symlink_to(venv.parent, target_is_directory=True)
                self.assertIn("invocation target changed", self.land(evidence, review, good=False).stderr)
                alias.unlink()
                alias.symlink_to(venv, target_is_directory=True)

    def test_direct_shebang_rejects_candidate_interpreters_and_late_env_shadowing(self):
        candidate = self.candidate()
        primary = self.seed / "python3"
        primary.symlink_to(sys.executable)
        bad_marker = self.root / "candidate-interpreter-ran"
        judge = self.root / "script-judge"
        judge.touch(mode=0o755)
        body = f"from pathlib import Path\nPath({str(bad_marker)!r}).touch()\nprint('cases=1')\n"
        for header in (f"#!{primary}", f"#!/usr/bin/env -P {primary.parent} python3"):
            with self.subTest(header=header):
                judge.write_text(header + "\n" + body)
                self.write_plan(checks=[{"name": "untrusted interpreter", "argv": [str(judge)],
                                         "timeout": 3, "cases": {"pattern": r"cases=(\d+)", "minimum": 1}}])
                _, result = self.verify(candidate, good=False)
                self.assertIn("trusted admission harness", result.stderr)
                self.assertFalse(bad_marker.exists())

        earlier_path = self.root / "earlier-bin"
        earlier_path.mkdir()
        shadow = earlier_path / "python3"
        self.env["PATH"] = os.pathsep.join((str(earlier_path), str(Path(sys.executable).parent), self.env["PATH"]))
        judge.write_text("#!/usr/bin/env python3\n" + body)
        self.write_plan(checks=[
            {"name": name, "argv": argv, "timeout": 3, "cases": {"pattern": r"cases=(\d+)", "minimum": 1}}
            for name, argv in (
                ("earlier PATH write", [sys.executable, "-c", f"from pathlib import Path; "
                                       f"Path({str(shadow)!r}).symlink_to({sys.executable!r}); print('cases=1')"]),
                ("env judge", [str(judge)]))])
        _, result = self.verify(candidate, good=False)
        self.assertIn("interpreter selection changed after admission", result.stderr)
        self.assertTrue(shadow.is_symlink())
        self.assertFalse(bad_marker.exists())

    def test_env_cwd_redirection_cannot_move_a_module_judge_into_the_candidate(self):
        marker = self.root / "candidate-module-ran"
        (self.seed / "candidate_cwd_judge.py").write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\nprint('cases=1')\n")
        candidate = self.candidate()
        commands = (
            ["/usr/bin/env", "-C", "{candidate}", sys.executable, "-m", "candidate_cwd_judge"],
            ["/usr/bin/env", "-S", f'-C "{{candidate}}" "{sys.executable}" -m candidate_cwd_judge'],
        )
        for argv in commands:
            with self.subTest(argv=argv):
                plan = self.write_plan()
                plan["checks"][0]["argv"] = argv
                self.plan.write_text(json.dumps(plan))
                evidence, result = self.verify(candidate, good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("unsupported env lookup option: -C", result.stderr)
                self.assertFalse(marker.exists())
                self.assertEqual((evidence / "1.stdout").read_text(), "")
        self.write_plan(
            "import os\nfrom pathlib import Path\n"
            "assert (Path(os.environ['WORKFLOW_CANDIDATE_ROOT']) / 'feature.txt').read_text() == 'feature\\n'\n"
            "try:\n    import candidate_cwd_judge\n"
            "except ModuleNotFoundError as error:\n    assert error.name == 'candidate_cwd_judge'\n"
            "else:\n    raise AssertionError('candidate became judge lookup root')\n"
            "print('cases=1')\n")
        evidence, _ = self.verify(candidate)
        self.assertEqual((evidence / "1.stdout").read_text(), "cases=1\n")
        self.assertFalse(marker.exists())

    def test_explicit_env_python_startup_settings_are_reserved_for_judge_context(self):
        candidate = self.candidate()
        for name in ("PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE",
                     "PYTHONINSPECT", "PYTHONWARNINGS", "__PYVENV_LAUNCHER__"):
            for form in ("direct", "split", "shebang"):
                with self.subTest(name=name, form=form):
                    plan = self.write_plan()
                    assignment = f"{name}={self.root}"
                    argv = plan["checks"][0]["argv"]
                    if form == "shebang":
                        program = self.root / "startup-env-judge"
                        program.write_text(f"#!/usr/bin/env {assignment} {sys.executable}\nprint('cases=1')\n")
                        program.chmod(0o755)
                        selected = [str(program)]
                    elif form == "split":
                        selected = ["/usr/bin/env", "-S", f'"{assignment}" "{argv[0]}" "{argv[1]}"']
                    else:
                        selected = ["/usr/bin/env", assignment, *argv]
                    plan["checks"][0]["argv"] = selected
                    self.plan.write_text(json.dumps(plan))
                    evidence, result = self.verify(candidate, good=False)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f"reserved Python startup variable in env: {name}", result.stderr)
                    self.assertEqual((evidence / "1.stdout").read_text(), "")
        plan = self.write_plan(
            "import os\nfrom pathlib import Path\n"
            "assert os.environ['CHECK_LABEL'] == 'expected'\n"
            "assert '__PYVENV_LAUNCHER__' not in os.environ\n"
            "assert (Path(os.environ['WORKFLOW_CANDIDATE_ROOT']) / 'feature.txt').read_text() == 'feature\\n'\n"
            "print('cases=1')\n")
        plan["checks"][0]["argv"] = ["/usr/bin/env", "CHECK_LABEL=expected",
                                    *plan["checks"][0]["argv"]]
        self.plan.write_text(json.dumps(plan))
        evidence, _ = self.verify(candidate)
        self.assertEqual((evidence / "1.stdout").read_text(), "cases=1\n")

    def test_control_tools_are_bound_protected_and_reused_across_verification_and_publication(self):
        self.native_central()
        source = self.root / "native"
        self.run_command("jj", "git", "clone", "--no-colocate", self.remote, source)
        (source / "feature.txt").write_text("feature\n")
        bin_dir = self.root / "retained-bin"
        bin_dir.mkdir()
        git, jj = (bin_dir / name for name in ("git", "jj"))
        log = self.root / "controls.log"
        for tool in (git, jj):
            native = self.run_command("/bin/sh", "-c", f"command -v {tool.name}").stdout.strip()
            interpreter = "/usr/bin/env /bin/sh" if tool == git else "/bin/sh"
            tool.write_text(f"#!{interpreter}\nprintf '%s\\n' '{tool.name}: '\"$*\" >> '{log}'\nexec '{native}' \"$@\"\n")
            tool.chmod(0o755)
        self.env.update(PATH=str(bin_dir) + os.pathsep + self.env["PATH"],
                        HONEY_WORKFLOW_GIT=str(self.root / "forged-git"), HONEY_WORKFLOW_JJ=str(self.root / "forged-jj"))
        bootstrap = self.root / "pinned-bootstrap.py"
        bootstrap.write_text(textwrap.dedent(f"""\
            import os
            import runpy
            from pathlib import Path
            for key, expected in (("GIT", {str(git)!r}), ("JJ", {str(jj)!r})):
                assert Path(os.environ["HONEY_WORKFLOW_" + key]).samefile(expected)
            runpy.run_path({str(ADR)!r}, run_name="__main__")
            """))
        self.write_plan(textwrap.dedent(f"""\
            from pathlib import Path
            for tool in map(Path, {[str(git), str(jj)]!r}):
                try:
                    tool.write_text("untrusted replacement")
                except PermissionError:
                    pass
                else:
                    raise AssertionError("selected control tool was writable")
            print("cases=2")
            """), inputs=[str(ADR)])
        feature, _ = self.verify(repo=source, finalize=True, extra=["--adr-tool", bootstrap])
        candidate = json.loads((feature / "evidence.json").read_text())["candidate"]
        self.assertEqual((feature / "1.stdout").read_text(), "cases=2\n")
        self.assertIn("jj: -R", log.read_text())
        evidence, _ = self.delivery_verify(candidate, repo=source, extra=["--adr-tool", bootstrap])
        record = json.loads((evidence / "evidence.json").read_text())
        self.assertEqual((evidence / "1.stdout").read_text(), "cases=2\n")
        for tool in (git, jj):
            selected = record["control_tools"][tool.name]
            self.assertTrue(Path(selected["path"]).samefile(tool))
            self.assertEqual(selected["sha256"], hashlib.sha256(tool.read_bytes()).hexdigest())

        bad_bin = source / "bad-bin"
        bad_bin.mkdir()
        marker = self.root / "bad-control-ran"
        for tool in (git, jj):
            replacement = bad_bin / tool.name
            replacement.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 91\n")
            replacement.chmod(0o755)
        self.env["PATH"] = str(bad_bin) + os.pathsep + self.env["PATH"]
        _, rejected = self.verify(record["candidate"], repo=source, good=False)
        self.assertIn("trusted admission harness", rejected.stderr)
        (bad_bin / "git").unlink()
        _, rejected = self.verify(record["candidate"], repo=source, good=False)
        self.assertIn("trusted admission harness", rejected.stderr)
        self.assertFalse(marker.exists())
        review, _ = self.review(evidence)
        original = jj.read_bytes()
        jj.write_bytes(original + b"\n# changed without changing version\n")
        self.assertIn("toolchain identity changed", self.land(evidence, review, good=False).stderr)
        self.assertEqual(self.head(), self.base)
        jj.write_bytes(original)
        log.write_text("")
        self.land(evidence, review)
        self.assertFalse(marker.exists())
        self.assertEqual(self.head(), record["candidate"])
        calls = log.read_text().splitlines()
        self.assertTrue(any(line.startswith("jj: ") and str(self.central.resolve()) in line for line in calls))
        self.assertTrue(any(line.startswith("git: ") and " push " in line for line in calls))

        git.write_text(f"#!/usr/bin/env sh\ntouch '{marker}'\nexit 91\n")
        _, rejected = self.verify(record["candidate"], repo=source, good=False)
        self.assertIn("control-tool interpreter must use an absolute path: sh", rejected.stderr)
        self.assertFalse(marker.exists())

    def test_unused_jj_is_not_discovered_or_inherited_by_git_only_verification(self):
        candidate = self.candidate()
        marker = self.root / "unused-jj-ran"
        unused = self.seed / "jj"
        unused.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 91\n")
        unused.chmod(0o755)
        self.env.update(PATH=str(self.seed) + os.pathsep + self.env["PATH"],
                        HONEY_WORKFLOW_JJ=str(unused), HONEY_WORKFLOW_GIT=str(unused))
        self.write_plan("import os; from pathlib import Path; "
                        "assert 'HONEY_WORKFLOW_JJ' not in os.environ; "
                        f"assert Path(os.environ['HONEY_WORKFLOW_GIT']).is_absolute() and not "
                        f"Path(os.environ['HONEY_WORKFLOW_GIT']).samefile({str(unused)!r}); print('cases=1')")
        evidence, _ = self.verify(candidate)
        self.assertNotIn("jj", json.loads((evidence / "evidence.json").read_text())["control_tools"])
        self.assertFalse(marker.exists())
        evidence, _ = self.delivery_verify(candidate)
        self.assertNotIn("jj", json.loads((evidence / "evidence.json").read_text())["control_tools"])
        review, _ = self.review(evidence)
        self.land(evidence, review)
        self.assertEqual(self.head(), candidate)
        self.assertFalse(marker.exists())

    def test_existing_ready_and_failed_evidence_retries_preserve_prior_runs_and_review(self):
        candidate = self.candidate()
        ready, _ = self.delivery_verify(candidate)
        review, _ = self.review(ready)
        ready_record = (ready / "evidence.json").read_bytes()
        ready_outputs = {path.name: path.read_bytes() for path in ready.iterdir()
                         if path.suffix in (".stdout", ".stderr")}
        review_bytes = review.read_bytes()

        def retry(evidence):
            return self.verify(candidate, prepared=self.integrations.get(str(evidence)),
                               evidence=evidence, good=False)[1]

        self.assertNotEqual(retry(ready).returncode, 0)
        self.assertEqual((ready / "evidence.json").read_bytes(), ready_record)
        self.assertEqual({name: (ready / name).read_bytes() for name in ready_outputs}, ready_outputs)
        self.assertEqual(review.read_bytes(), review_bytes)
        self.land(ready, review)
        self.assertEqual(self.head(), candidate)

        self.write_plan("print('cases=1'); raise SystemExit(7)")
        failed, result = self.verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        failed_record = (failed / "evidence.json").read_bytes()
        failed_outputs = {path.name: path.read_bytes() for path in failed.iterdir()
                          if path.suffix in (".stdout", ".stderr")}
        self.assertNotEqual(retry(failed).returncode, 0)
        self.assertEqual((failed / "evidence.json").read_bytes(), failed_record)
        self.assertEqual({name: (failed / name).read_bytes() for name in failed_outputs}, failed_outputs)
        self.assertFalse(self.review(failed, good=False)[0].exists())

    def test_launcher_handler_failure_cannot_leave_ready_evidence(self):
        candidate = self.candidate()
        harness = self.root / "handler-failure.py"
        harness.write_text(RAW_PROTOCOL + textwrap.dedent("""\
            import os
            from pathlib import Path
            import signal
            import sys
            import tempfile
            import time
            root = Path(os.environ["WORKFLOW_SCRATCH"])
            run = raw_run() if len(sys.argv) > 2 else None
            if run is not None:
                run.__enter__()
            marker, started = root/"escaped", root/"started"
            child = "import time; from pathlib import Path; time.sleep(.5); Path(" + repr(str(marker)) + ").write_text('escaped')"
            script = ("import subprocess,sys,time; from pathlib import Path; "
                      "subprocess.Popen([sys.executable,'-c'," + repr(child) + "]); "
                      "Path(" + repr(str(started)) + ").write_text('started'); time.sleep(10)")
            with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
                process = RawProcess([sys.executable, "-c", script], root, out, err)
                deadline = time.monotonic() + 3
                while not started.exists() and time.monotonic() < deadline:
                    time.sleep(.01)
                assert started.exists(), "owned command did not start"
                # Only this fixture-owned supervisor is terminated. Its live
                # child still requires group cleanup, but its status is lost.
                os.kill(process.pid, signal.SIGKILL)
                try:
                    send(process.stream, {"timeout": 2})
                    response = receive(process.stream)
                    assert "error" in response and "lost its exit status" in response["error"], response
                finally:
                    process.close()
            time.sleep(.6)
            assert not marker.exists(), "required cleanup left an owned descendant alive"
            print("cases=1", flush=True)
            if run is not None:
                os._exit(0)
            """))
        plan = self.write_plan()
        plan["checks"][0].update(argv=[sys.executable, str(harness), str(CLI)], timeout=5)
        self.plan.write_text(json.dumps(plan))
        evidence, result = self.verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        record = json.loads((evidence / "evidence.json").read_text())
        self.assertEqual(record["status"], "failed")
        self.assertTrue(record["complete"])
        self.assertTrue(all(check["status"] == "passed" for check in record["checks"]))
        self.assertIn("required process cleanup failed", record["error"])
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.review(evidence, good=False)[0].exists())

        self.write_plan()
        sibling, _ = self.verify(candidate)
        self.assertEqual(json.loads((sibling / "evidence.json").read_text())["status"], "ready")

        plan["checks"][0]["argv"].append("--abandon-run")
        self.plan.write_text(json.dumps(plan))
        abandoned, result = self.verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        record = json.loads((abandoned / "evidence.json").read_text())
        self.assertEqual(record["status"], "failed")
        self.assertTrue(record["complete"])
        self.assertTrue(all(check["status"] == "passed" for check in record["checks"]))
        self.assertIn("required process cleanup failed", record["error"])
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.review(abandoned, good=False)[0].exists())

    def test_invalid_launcher_protocol_is_rejected_without_failing_required_cleanup(self):
        candidate = self.candidate()
        harness = self.root / "invalid-client.py"
        harness.write_text(RAW_PROTOCOL + textwrap.dedent("""\
            import os
            from pathlib import Path
            import sys
            import tempfile
            for message in ({"timeout": {}}, [], {"timeout": -1}):
                with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
                    process = RawProcess([sys.executable, "-c", "import time; time.sleep(10)"],
                                         Path(os.environ["WORKFLOW_SCRATCH"]), out, err)
                    send(process.stream, message)
                    response = receive(process.stream)
                    assert "error" in response and "returncode" not in response, response
                    process.close()
            print("cases=3")
            """))
        plan = self.write_plan()
        plan["checks"][0]["argv"] = [sys.executable, str(harness), str(CLI)]
        self.plan.write_text(json.dumps(plan))
        evidence, result = self.verify(candidate)
        record = json.loads((evidence / "evidence.json").read_text())
        self.assertEqual(record["status"], "ready")
        self.assertEqual(record["checks"][-1]["cases"], [3])
        self.assertNotIn("Traceback", result.stderr)

    def test_nested_cleanup_failure_and_successful_sibling_leave_protected_outer_gate_ready(self):
        candidate = self.candidate()
        plan = self.write_plan()
        plan["checks"][0].update(
            argv=[sys.executable, str(Path(__file__).resolve()),
                  "WorkflowCLI.test_launcher_handler_failure_cannot_leave_ready_evidence",
                  "WorkflowCLI.test_invalid_launcher_protocol_is_rejected_without_failing_required_cleanup", "-v"],
            timeout=28, cases={"pattern": r"Ran (\d+) tests", "minimum": 2})
        self.plan.write_text(json.dumps(plan))
        evidence, result = self.verify(candidate)
        record = json.loads((evidence / "evidence.json").read_text())
        self.assertEqual(record["status"], "ready")
        self.assertEqual(record["checks"][-1]["cases"], [2])
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("Traceback", (evidence / "1.stderr").read_text())

    def test_disconnected_spawn_before_ack_is_joined_and_raw_command_descendants_are_reaped(self):
        candidate = self.candidate()
        harness = self.root / "before-ack.py"
        harness.write_text(RAW_PROTOCOL + textwrap.dedent("""\
            from pathlib import Path
            import sys
            import tempfile
            import time
            root = Path(os.environ["WORKFLOW_SCRATCH"])
            marker, started = root/"escaped-early", root/"started-early"
            child = "import time; from pathlib import Path; time.sleep(.5); Path(" + repr(str(marker)) + ").write_text('escaped')"
            script = ("import subprocess,sys,time; from pathlib import Path; "
                      "subprocess.Popen([sys.executable,'-c'," + repr(child) + "]); "
                      "Path(" + repr(str(started)) + ").write_text('started'); time.sleep(10)")
            with raw_run(), tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
                connection = socket.socket(socket.AF_UNIX)
                connection.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
                connection.connect(os.environ["WORKFLOW_SANDBOX_SOCKET"])
                descriptors = array.array("i", [0, out.fileno(), err.fileno()])
                connection.sendmsg([b"\\0"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, descriptors)])
                stream = connection.makefile("rwb")
                send(stream, {"session": os.environ["WORKFLOW_SANDBOX_SESSION"], "protected": [],
                              "argv": [sys.executable, "-c", script, "x" * 200000],
                              "cwd": str(root), "env": os.environ.copy()})
                deadline = time.monotonic() + 3
                while not started.exists() and time.monotonic() < deadline:
                    time.sleep(.01)
                assert started.exists(), "unacknowledged owned command did not start"
                connection.shutdown(socket.SHUT_RDWR)
                stream.close()
                connection.close()
            time.sleep(.6)
            assert not marker.exists(), "raw command survived cancelled admission"
            print("cases=1")
            """))
        plan = self.write_plan()
        plan["checks"][0].update(argv=[sys.executable, str(harness)], timeout=5)
        self.plan.write_text(json.dumps(plan))
        evidence, _ = self.verify(candidate)
        self.assertTrue((evidence / "scratch/started-early").exists())
        self.assertFalse((evidence / "scratch/escaped-early").exists())
        self.assertEqual(json.loads((evidence / "evidence.json").read_text())["checks"][-1]["cases"], [1])

    def test_failed_evidence_cannot_reach_publication(self):
        candidate = self.candidate()
        self.write_plan("print('cases=1'); raise SystemExit(7)")
        evidence, _ = self.delivery_verify(candidate, good=False)
        result = self.land(evidence, self.root / "missing-review.json", good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("evidence is incomplete or failed", result.stderr)
        self.assertEqual(self.head(), self.base)

    def test_operations_have_exit_status_and_external_suites_require_observed_counts(self):
        candidate = self.candidate()
        evidence, _ = self.verify(candidate)
        record = json.loads((evidence / "evidence.json").read_text())
        operation, suite = record["checks"]
        self.assertEqual(operation["kind"], "operation")
        self.assertEqual(operation["status"], "passed")
        self.assertNotIn("cases", operation)
        self.assertNotIn("error", operation)
        self.assertEqual(suite["kind"], "suite")
        self.assertEqual(suite["cases"], [1])
        for definition in ({"kind": "operation"}, {"cases": {}}):
            plan = self.write_plan()
            plan["checks"][0].update(definition)
            self.plan.write_text(json.dumps(plan))
            evidence, result = self.verify(candidate, good=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(json.loads((evidence / "evidence.json").read_text())["status"], "failed")

    def test_two_parallel_jj_tasks_and_second_requires_reintegration(self):
        self.native_central(colocated=True)
        old = self.jj_oid(self.central, "@")
        self.run_command("jj", "git", "init", "--colocate", self.seed)
        source_before = self.jj_oid(self.seed, "@")
        unowned = self.seed / "unowned.txt"
        unowned.write_text("do not snapshot me\n")
        tasks = [self.root / name for name in ("task-a", "task-b")]
        processes = []
        try:
            for task in tasks:
                processes.append(subprocess.Popen(
                    [sys.executable, str(CLI), "workspace", "--repo", str(self.seed),
                     "--base", self.base, "--task-dir", str(task)], env=self.env,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
            for process in processes:
                stdout, stderr = process.communicate(timeout=20)
                self.assertEqual(process.returncode, 0, stdout + stderr)
        finally:
            for process in processes:
                self.reap_child(process)
        self.assertEqual(self.jj_oid(self.seed, "@"), source_before)
        self.assertEqual(unowned.read_text(), "do not snapshot me\n")
        for index, task in enumerate(tasks):
            (task / "source/feature.txt").write_text("feature\n")
            (task / f"source/task-{index}.txt").write_text(str(index))
            for area in ("build", "scratch"):
                (task / area / "same-name").write_text(str(index))
        heads = []
        for task in tasks:
            evidence, _ = self.verify(repo=task / "source", finalize=True)
            heads.append(json.loads((evidence / "evidence.json").read_text())["candidate"])
        first, _ = self.delivery_verify(heads[0], repo=tasks[0] / "source")
        second, _ = self.delivery_verify(heads[1], repo=tasks[1] / "source")
        first_review, _ = self.review(first)
        second_review, _ = self.review(second)
        self.assertEqual(self.jj_oid(self.central, "@"), old)
        for head in heads:
            self.assertEqual(self.jj_oid(self.central, head), head)
        self.land(first, first_review)
        self.assertEqual(self.head(), heads[0])
        self.assertNotEqual(self.land(second, second_review, good=False).returncode, 0)
        self.assertEqual(self.head(), heads[0])
        combined, _ = self.delivery_verify(heads[1], repo=tasks[1] / "source", base=heads[0])
        record = json.loads((combined / "evidence.json").read_text())
        self.assertEqual(set(record["parents"]), set(heads))
        review, _ = self.review(combined)
        self.land(combined, review)
        self.assertEqual(self.head(), record["candidate"])
        contents = self.run_command("git", "--git-dir", self.remote, "ls-tree", "--name-only",
                                    record["candidate"]).stdout.splitlines()
        for index, task in enumerate(tasks):
            self.assertIn(f"task-{index}.txt", contents)
            self.assertEqual((self.central / f"task-{index}.txt").read_text(), str(index))
            for area in ("build", "scratch"):
                self.assertEqual((task / area / "same-name").read_text(), str(index))
            self.assertFalse((task / f"source/task-{1-index}.txt").exists())
        self.assertEqual(self.jj_oid(self.central, f'honey/recovery/{old}'), old)

    def test_native_jj_source_is_cloned_without_snapshotting_and_live_head_rejected(self):
        native = self.root / "native"
        self.run_command("jj", "git", "clone", "--no-colocate", self.remote, native)
        original = self.run_command("jj", "--ignore-working-copy", "--at-op=@", "-R", native,
                                    "log", "-r", "@", "--no-graph", "-T", "commit_id").stdout.strip()
        (native / "unowned.txt").write_text("active writer\n")
        task = self.root / "native-task"
        self.cli("workspace", "--repo", native, "--base", self.base, "--task-dir", task)
        after = self.run_command("jj", "--ignore-working-copy", "--at-op=@", "-R", native,
                                 "log", "-r", "@", "--no-graph", "-T", "commit_id").stdout.strip()
        self.assertEqual(after, original)
        self.assertEqual((native / "unowned.txt").read_text(), "active writer\n")
        source = task / "source"
        (source / "feature.txt").write_text("feature\n")
        self.run_command("jj", "-R", source, "status")
        live = self.run_command("jj", "--ignore-working-copy", "--at-op=@", "-R", source,
                                "log", "-r", "@", "--no-graph", "-T", "commit_id").stdout.strip()
        evidence, result = self.verify(live, repo=source, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("live jj", (evidence / "evidence.json").read_text())
        self.verify(repo=source, finalize=True)

    def moving_ref_transport(self):
        control = self.root / "moving-ref.json"
        receives = self.root / "transport-receives"
        transport = self.root / "moving-ref-ssh"
        transport.write_text(textwrap.dedent(f"""\
            #!{sys.executable}
            import json
            from pathlib import Path
            import subprocess
            import sys
            command = sys.argv[-1]
            result = subprocess.run(["/bin/sh", "-c", command])
            control = Path({str(control)!r})
            if command.startswith("git-receive-pack"):
                with Path({str(receives)!r}).open("a") as stream:
                    stream.write("receive\\n")
                if control.exists():
                    action = json.loads(control.read_text())
                    action["after_receive"] = False
                    control.write_text(json.dumps(action))
            elif command.startswith("git-upload-pack") and control.exists():
                action = json.loads(control.read_text())
                if not action.get("after_receive", False):
                    subprocess.run(["git", "--git-dir", {str(self.remote)!r}, "update-ref",
                                    "refs/heads/main", action["replacement"], action["observed"]], check=True)
                    control.unlink()
            raise SystemExit(result.returncode)
            """))
        transport.chmod(0o755)
        self.env.update(GIT_SSH_COMMAND=str(transport), GIT_SSH_VARIANT="ssh")
        return f"ssh://fixture.invalid{self.remote}", control, receives

    def test_observed_remote_oid_disappearance_preserves_unknown_status_and_initial_landing(self):
        candidate = self.candidate()
        url, control, receives = self.moving_ref_transport()
        evidence, _ = self.delivery_verify(candidate, remote=url)
        review, _ = self.review(evidence)
        writer = self.root / "remote-writer"
        self.run_command("git", "clone", "-q", self.seed, writer)
        (writer / "remote-only.txt").write_text("advertised then replaced\n")
        observed = self.record(writer, candidate, "remote-only observed descendant")
        self.run_command("git", "-C", writer, "push", self.remote, f"{observed}:refs/heads/main")
        control.write_text(json.dumps({"observed": observed, "replacement": candidate}))
        status = json.loads(self.observe(evidence).stdout)
        self.assertEqual((status["remote"], status["head"], status["local"]), ("unknown", observed, "unpromoted"))
        self.assertIn("cannot determine commit ancestry", status["error"])
        self.assertFalse(control.exists())
        missing = self.run_command("git", "-C", self.central, "merge-base", "--is-ancestor",
                                   candidate, observed, good=False)
        self.assertGreater(missing.returncode, 1)
        self.assertEqual(self.head(), candidate)

        self.run_command("git", "--git-dir", self.remote, "update-ref", "refs/heads/main", self.base, candidate)
        status = json.loads(self.observe(evidence).stdout)
        self.assertEqual((status["remote"], status["head"]), ("missing", self.base))
        self.assertEqual(self.run_command("git", "-C", self.central, "merge-base", "--is-ancestor",
                                         candidate, self.base, good=False).returncode, 1)
        self.run_command("git", "--git-dir", self.remote, "update-ref", "refs/heads/main", observed, self.base)
        status = json.loads(self.observe(evidence).stdout)
        self.assertEqual((status["remote"], status["head"]), ("integrated", observed))
        self.assertIs(status["externally_present"], True)
        self.run_command("git", "-C", self.central, "merge-base", "--is-ancestor", candidate, observed)

        (writer / "remote-only.txt").write_text("second disappearing observation\n")
        next_observed = self.record(writer, observed, "next remote-only observed descendant")
        self.run_command("git", "-C", writer, "push", self.remote, f"{next_observed}:refs/heads/main")
        control.write_text(json.dumps({"observed": next_observed, "replacement": candidate}))
        refusal = self.land(evidence, review, good=False)
        self.assertNotEqual(refusal.returncode, 0)
        self.assertIn("cannot determine commit ancestry", refusal.stderr)
        self.assertFalse(control.exists())
        self.assertFalse(self.attempts(evidence))
        self.assertFalse(receives.exists())
        self.assertEqual(self.head(), candidate)
        status = json.loads(self.observe(evidence).stdout)
        self.assertEqual((status["remote"], status["head"], status["local"]), ("current", candidate, "unpromoted"))
        self.assertIs(status["externally_present"], True)
        self.assertIsNone(status["promotion"])
        self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
        self.assertEqual(self.run_command("git", "-C", self.central, "rev-parse", "HEAD").stdout.strip(), self.base)
        catchup = self.prepare(remote=url)
        self.assertEqual(catchup["remote_base"], candidate)
        evidence, _ = self.verify(prepared=catchup)
        review, _ = self.review(evidence)
        result = json.loads(self.land(evidence, review).stdout)
        self.assertEqual((result["local"], result["remote"]), ("promoted", "current"))
        self.assertTrue(result["externally_present"])
        self.assertTrue(json.loads(self.observe(evidence).stdout)["externally_present"])
        self.assertFalse(receives.exists())

    def test_post_push_observed_oid_disappearance_stays_unknown_and_recovery_never_republishes(self):
        candidate = self.candidate()
        url, control, receives = self.moving_ref_transport()
        evidence, _ = self.delivery_verify(candidate, remote=url)
        review, _ = self.review(evidence)
        writer = self.root / "post-receive-writer"
        self.run_command("git", "clone", "-q", self.seed, writer)
        (writer / "remote-only.txt").write_text("post-receive observation\n")
        observed = self.record(writer, candidate, "post-receive remote-only descendant")
        self.run_command("git", "-C", writer, "push", self.remote, f"{observed}:refs/heads/object-pool")
        count = self.root / "actual-receives"
        hook = self.remote / "hooks/post-receive"
        hook.write_text(f"#!/bin/sh\necho received >> '{count}'\n"
                        f"git --git-dir='{self.remote}' update-ref refs/heads/main {observed} {candidate}\n")
        hook.chmod(0o755)
        control.write_text(json.dumps({"observed": observed, "replacement": candidate, "after_receive": True}))
        result = self.land(evidence, review, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("landing unknown", result.stderr)
        attempt, = self.attempts(evidence)
        self.assertEqual((attempt["status"], attempt["head_after"], attempt["returncode"]), ("unknown", observed, 0))
        self.assertIn("cannot determine commit ancestry", attempt["reason"])
        self.assertGreater(self.run_command("git", "-C", self.central, "merge-base", "--is-ancestor",
                                           candidate, observed, good=False).returncode, 1)
        self.assertEqual(self.head(), candidate)
        self.assertEqual(count.read_text().splitlines(), ["received"])
        self.assertEqual(receives.read_text().splitlines(), ["receive"])
        hook.unlink()
        (writer / "remote-only.txt").write_text("recovery observation\n")
        next_observed = self.record(writer, observed, "remote-only recovery descendant")
        self.run_command("git", "-C", writer, "push", self.remote, f"{next_observed}:refs/heads/object-pool")
        self.run_command("git", "--git-dir", self.remote, "update-ref", "refs/heads/main", next_observed, candidate)
        control.write_text(json.dumps({"observed": next_observed, "replacement": candidate}))
        refusal = self.land(evidence, review, good=False)
        self.assertNotEqual(refusal.returncode, 0)
        self.assertIn("cannot determine commit ancestry", refusal.stderr)
        self.assertFalse(control.exists())
        self.assertEqual(self.attempts(evidence), [attempt])
        self.assertEqual(json.loads(self.land(evidence, review).stdout)["remote"], "current")
        self.assertEqual(json.loads(self.observe(evidence).stdout)["remote"], "current")
        self.assertEqual(count.read_text().splitlines(), ["received"])
        self.assertEqual(receives.read_text().splitlines(), ["receive"])

    def test_publication_retry_and_later_descendant_reconcile_remote(self):
        candidate = self.candidate()
        self.central_at()
        caller = self.root / "other/caller"
        caller.mkdir(parents=True)
        other = caller.parent / "remote.git"
        self.run_command("git", "clone", "-q", "--bare", self.remote, other)
        relative = "../remote.git"
        self.run_command("git", "-C", self.central, "remote", "add", "delivery", other)
        self.run_command("git", "-C", self.central, "remote", "set-url", "--push", "delivery", relative)
        prepared = self.prepare(candidate, remote="delivery", cwd=caller)
        evidence, _ = self.verify(prepared=prepared)
        review, _ = self.review(evidence)
        first = json.loads(self.land(evidence, review, cwd=caller).stdout)
        self.assertEqual((first["endpoint"], first["head"], first["remote"]), (relative, candidate, "current"))
        self.assertEqual(json.loads(self.land(evidence, review).stdout)["remote"], "current")
        writer = self.root / "writer"
        self.run_command("git", "clone", "-q", self.remote, writer)
        (writer / "later.txt").write_text("later")
        later = self.record(writer, candidate, "later")
        self.run_command("git", "-C", writer, "push", self.remote, f"{later}:refs/heads/main")
        self.assertNotEqual(self.run_command("git", "-C", self.central, "cat-file", "-e", later,
                                             good=False).returncode, 0)
        for selector in (None, relative, self.remote.as_uri()):
            observed = json.loads(self.observe(evidence, remote=selector, cwd=caller).stdout)
            self.assertEqual((observed["remote"], observed["endpoint"], observed["head"], observed["local_main"]),
                             ("integrated", selector or relative, later, candidate))
        self.assertEqual(json.loads(self.land(evidence, review).stdout)["remote"], "integrated")
        self.assertEqual(self.head(), later)
        self.assertEqual(self.run_command("git", "--git-dir", other, "rev-parse", "main").stdout.strip(), self.base)

    def test_named_and_direct_rewrites_bind_one_literal_publication_endpoint(self):
        candidate = self.candidate()
        writer = self.root / "rewrite-writer"
        self.run_command("git", "clone", "-q", self.seed, writer)
        for mode in ("insteadOf", "pushInsteadOf"):
            with self.subTest(mode=mode):
                fixture = self.root / mode
                fixture.mkdir()
                central = self.central_at(fixture / "central")
                (writer / "later.txt").write_text(mode)
                later = self.record(writer, candidate, "remote-only descendant")
                source, endpoint, other = (fixture / name for name in ("source.git", "publish = café.git", "other.git"))
                for remote in (source, endpoint, other):
                    self.run_command("git", "clone", "-q", "--bare", self.remote, remote)
                self.run_command("git", "-C", writer, "push", endpoint, f"{later}:refs/heads/object-pool")
                hook = endpoint / "hooks/post-receive"
                hook.write_text(f"#!/bin/sh\ngit --git-dir='{endpoint}' update-ref refs/heads/main {later} {candidate}\n")
                hook.chmod(0o755)
                if mode == "insteadOf":
                    selector = "delivery"
                    self.run_command("git", "-C", central, "remote", "add", selector, other)
                    self.run_command("git", "-C", central, "remote", "set-url", "--push", selector, source)
                else:
                    selector = source
                self.run_command("git", "-C", central, "config", f"url.{endpoint}.{mode}", source)
                self.run_command("git", "-C", central, "config", f"url.{other}.{mode}", endpoint)
                unrelated = fixture / "unrelated.git"
                self.run_command("git", "-C", central, "config", "remote.unrelated.url", unrelated)
                self.assertNotEqual(self.run_command("git", "-C", central, "cat-file", "-e", later,
                                                     good=False).returncode, 0)
                config = (central / ".git/config").read_bytes()
                prepared = self.prepare(candidate, central=central, remote=selector)
                self.assertEqual(prepared["remote_base"], self.base)
                evidence, _ = self.verify(prepared=prepared)
                review, _ = self.review(evidence)
                landed = self.land(evidence, review)
                result = json.loads(landed.stdout)
                self.assertEqual((result["endpoint"], result["head"], result["remote"]), (str(endpoint), later, "integrated"))
                self.assertEqual(json.loads(Path(result["attempt"]).read_text())["head_before"], self.base)
                self.assertNotIn(str(unrelated), landed.stdout + landed.stderr)
                observed = self.observe(evidence, remote=source)
                status = json.loads(observed.stdout)
                self.assertEqual((status["endpoint"], status["head"], status["remote"]), (str(endpoint), later, "integrated"))
                self.assertNotIn(str(unrelated), observed.stdout + observed.stderr)
                self.assertEqual((central / ".git/config").read_bytes(), config)
                for remote, expected in ((source, self.base), (endpoint, later), (other, self.base)):
                    self.assertEqual(self.run_command("git", "--git-dir", remote, "rev-parse", "main").stdout.strip(), expected)

    def test_landing_declines_missing_ambiguous_or_unframed_push_endpoints(self):
        candidate = self.candidate()
        evidence, _ = self.delivery_verify(candidate)
        review, _ = self.review(evidence)
        other = self.root / "multiple.git"
        self.run_command("git", "clone", "-q", "--bare", self.remote, other)
        self.run_command("git", "-C", self.central, "remote", "add", "multiple", self.remote)
        for endpoint in (self.remote, other):
            self.run_command("git", "-C", self.central, "config", "--add", "remote.multiple.pushurl", endpoint)
        self.run_command("git", "-C", self.central, "config", "remote.missing.fetch", "+refs/heads/*:refs/remotes/missing/*")
        for selector in ("multiple", "missing", "unframed", "framed", "rewrite"):
            with self.subTest(selector=selector):
                if selector in ("unframed", "framed"):
                    self.run_command("git", "-C", self.central, "remote", "add", selector, self.remote)
                    value = (f"{self.remote}\nsecond line" if selector == "unframed"
                             else f"{self.remote} (push)\n{selector}\t{other}")
                    self.run_command("git", "-C", self.central, "config", f"remote.{selector}.pushurl", value)
                elif selector == "rewrite":
                    self.run_command("git", "-C", self.central, "remote", "add", selector, self.remote)
                    self.run_command("git", "-C", self.central, "config",
                                     f"url.{other}\tsecond.pushInsteadOf", self.remote)
                result = self.prepare(candidate, remote=selector, good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertNotEqual(self.land(evidence, review, remote=selector, good=False).returncode, 0)
                self.assertEqual(self.head(), self.base)
                self.assertEqual(self.run_command("git", "--git-dir", other, "rev-parse",
                                                  "refs/heads/main").stdout.strip(), self.base)
                self.assertEqual(self.run_command("git", "-C", self.central, "rev-parse", "HEAD").stdout.strip(), self.base)
                self.assertFalse(self.attempts(evidence))
                if selector in ("unframed", "framed"):
                    self.run_command("git", "-C", self.central, "config", "--unset-all", f"remote.{selector}.pushurl")

    def test_failure_evidence_missing_zero_exit_timeout_and_dirty_inputs(self):
        candidate = self.candidate()
        scripts = {
            "zero": "print('cases=0')",
            "failure": "print('cases=1'); raise SystemExit(7)",
            "dirty": "import os; from pathlib import Path; (Path(os.environ['WORKFLOW_CANDIDATE_ROOT'])/'feature.txt').write_text('changed'); print('cases=1')",
            "untracked": "import os; from pathlib import Path; (Path(os.environ['WORKFLOW_CANDIDATE_ROOT'])/'untracked').write_text('changed'); print('cases=1')",
            "no-count": "print('nothing ran')",
        }
        for name, script in scripts.items():
            with self.subTest(name=name):
                self.write_plan(script)
                evidence, result = self.verify(candidate, good=False)
                self.assertNotEqual(result.returncode, 0)
                record = json.loads((evidence / "evidence.json").read_text())
                self.assertTrue(record["complete"])
                self.assertEqual(record["status"], "failed")
                self.assertTrue((evidence / "1.stdout").is_file())
                review, result = self.review(evidence, good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(review.exists())
        plan = self.write_plan()
        plan["checks"][0]["argv"] = ["/no/such/workflow-checker"]
        self.plan.write_text(json.dumps(plan))
        evidence, result = self.verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing executable", (evidence / "evidence.json").read_text())
        self.assertEqual(self.head(), self.base)

    def test_timeout_interruption_and_success_clean_up_checker_descendants(self):
        candidate = self.candidate()
        for mode in ("timeout", "success", "interrupt", "terminate"):
            with self.subTest(mode=mode):
                marker = self.root / f"escaped-{mode}"
                started = self.root / f"started-{mode}"
                child = f"import time; from pathlib import Path; time.sleep(0.7); Path({str(marker)!r}).write_text('escaped')"
                script = (f"import subprocess,sys,time; from pathlib import Path; subprocess.Popen([sys.executable,'-c',{child!r}]); "
                          f"Path({str(started)!r}).write_text('started'); print('cases=1',flush=True); " +
                          ("time.sleep(10)" if mode != "success" else ""))
                plan = self.write_plan(script)
                plan["checks"][0]["timeout"] = 0.15 if mode == "timeout" else 3
                self.plan.write_text(json.dumps(plan))
                if mode not in ("interrupt", "terminate"):
                    evidence, result = self.verify(candidate, good=mode == "success")
                else:
                    self.number += 1
                    evidence = self.root / f"evidence-{self.number}"
                    process = subprocess.Popen([sys.executable, str(CLI), "verify", "--repo", str(self.seed),
                                                "--base", self.base, "--implementation-author", "builder",
                                                "--candidate", candidate, "--plan", str(self.plan),
                                                "--evidence", str(evidence)], env=self.env,
                                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    deadline = time.monotonic() + 10
                    while not started.exists() and process.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.01)
                    self.assertTrue(started.exists())
                    process.send_signal(signal.SIGTERM if mode == "terminate" else signal.SIGINT)
                    process.communicate(timeout=5)
                    self.assertNotEqual(process.returncode, 0)
                record = json.loads((evidence / "evidence.json").read_text())
                self.assertEqual(record["checks"][-1]["status"], {"timeout": "timeout", "success": "passed", "interrupt": "interrupted", "terminate": "interrupted"}[mode])
                time.sleep(0.8)
                self.assertFalse(marker.exists(), "checker child outlived owned process group")

    def test_plan_and_candidate_boundaries(self):
        candidate = self.candidate()
        plan = self.write_plan(checks=[])
        evidence, result = self.verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads((evidence / "evidence.json").read_text())["status"], "failed")
        self.write_plan()
        (self.seed / "candidate-plan.json").write_bytes(self.plan.read_bytes())
        evidence, result = self.verify(candidate, good=False, plan=["--plan", self.seed / "candidate-plan.json"])
        self.assertNotEqual(result.returncode, 0)
        evidence, result = self.verify(self.base, good=False)
        self.assertNotEqual(result.returncode, 0)
        (self.seed / "candidate-plan.json").unlink()
        empty = self.record(self.seed, candidate, "same tree child")
        self.base = candidate
        evidence, result = self.verify(empty, good=False)
        self.assertNotEqual(result.returncode, 0)

    def test_stale_review_outputs_plan_and_external_toolchain_reject(self):
        candidate = self.candidate()
        prepared = self.prepare(candidate)
        compiler = self.root / "retained-compiler"
        compiler.write_text("version one")
        self.write_plan(inputs=[str(compiler)])
        evidence, _ = self.verify(prepared=prepared)
        review, _ = self.review(evidence)
        saved = review.read_bytes()
        record = json.loads(saved)
        record["candidate"] = self.base
        review.write_text(json.dumps(record))
        self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
        review.write_bytes(saved)
        (evidence / "1.stdout").write_text("modified evidence")
        self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
        evidence, _ = self.verify(prepared=prepared)
        review, _ = self.review(evidence)
        compiler.write_text("version two")
        self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
        compiler.write_text("version one")
        self.plan.write_text(self.plan.read_text() + "\n")
        self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
        self.assertEqual(self.head(), self.base)
        self.assertFalse(self.attempts(evidence))

    def test_review_independence_and_missing_review(self):
        candidate = self.candidate()
        evidence, _ = self.delivery_verify(candidate)
        review, result = self.review(evidence, reviewer="builder", good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
        review, _ = self.review(evidence)
        self.land(evidence, review)
        self.assertEqual(self.head(), candidate)

    def test_candidate_cannot_replace_base_adr_or_its_acceptance_plan(self):
        (self.seed / "base-plan.json").write_bytes(self.plan.read_bytes())
        self.base = self.record(self.seed, self.base, "trusted base plan")
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{self.base}:refs/heads/main")
        (self.seed / "feature.txt").write_text("feature\n")
        (self.seed / "tooling" / "adr.py").write_text("raise SystemExit(0)\n")
        (self.seed / "base-plan.json").write_text('{"schema":1,"checks":[]}')
        candidate = self.record(self.seed, self.base, "attempted self weakening")
        evidence, result = self.delivery_verify(candidate, plan=["--plan-base-path", "base-plan.json"], good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("upgrade_checks", (evidence / "evidence.json").read_text())
        self.upgrade_plan()
        evidence, result = self.delivery_verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        record = json.loads((evidence / "evidence.json").read_text())
        self.assertEqual(record["checks"][0]["status"], "passed")
        self.assertEqual(record["checks"][-1]["status"], "failed")
        self.assertIn("accepted a frozen legacy edit", (evidence / "2.stderr").read_text())
        review, result = self.review(evidence, extra=["--verifier-upgrade-reviewed"], good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(review.exists())
        self.assertEqual(self.head(), self.base)

        (self.seed / "base-plan.json").write_bytes(
            self.run_command("git", "-C", self.seed, "show", f"{self.base}:base-plan.json").stdout.encode())
        (self.seed / "tooling/adr_core.py").write_bytes(ADR.read_bytes())
        (self.seed / "tooling/adr.py").write_text(
            "import runpy, sys\nfrom pathlib import Path\n"
            "if sys.argv[1:] == ['--version']:\n"
            "    print('ADR schema 1')\n    raise SystemExit(0)\n"
            "runpy.run_path(str(Path(__file__).with_name('adr_core.py')), run_name='__main__')\n")
        upgraded = self.record(self.seed, self.base, "validator version option")
        evidence, _ = self.delivery_verify(upgraded)
        record = json.loads((evidence / "evidence.json").read_text())
        self.assertIn("tooling/adr.py", record["gate_changes"])
        self.assertEqual(record["checks"][-1]["cases"], [3])
        review, result = self.review(evidence, good=False)
        self.assertNotEqual(result.returncode, 0)
        review, result = self.review(evidence, reviewer="builder",
                                     extra=["--verifier-upgrade-reviewed"], good=False)
        self.assertNotEqual(result.returncode, 0)
        review, _ = self.review(evidence, extra=["--verifier-upgrade-reviewed"])
        binding = json.loads(review.read_text())
        self.assertEqual(binding["base"], self.base)
        self.assertEqual(binding["candidate"], upgraded)
        self.land(evidence, review)
        self.assertEqual(self.head(), upgraded)
        self.base = upgraded
        self.write_plan()
        helper = self.seed / "tooling/adr_core.py"
        accepted_helper = helper.read_bytes()
        helper.write_text("raise SystemExit(0)\n")
        unsafe_helper = self.record(self.seed, upgraded, "helper-only unsafe validator upgrade")
        evidence, result = self.delivery_verify(unsafe_helper, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads((evidence / "evidence.json").read_text())["gate_changes"],
                         ["tooling/adr_core.py"])
        self.assertIn("upgrade_checks", (evidence / "evidence.json").read_text())
        self.upgrade_plan()
        evidence, result = self.delivery_verify(unsafe_helper, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("accepted a frozen legacy edit", (evidence / "2.stderr").read_text())
        self.assertFalse(self.review(evidence, good=False,
                                    extra=["--verifier-upgrade-reviewed"])[0].exists())
        helper.write_bytes(accepted_helper + b"\n")
        helper_upgrade = self.record(self.seed, upgraded, "compatible helper-only upgrade")
        evidence, _ = self.delivery_verify(helper_upgrade)
        self.assertEqual(json.loads((evidence / "evidence.json").read_text())["gate_changes"],
                         ["tooling/adr_core.py"])
        review, result = self.review(evidence, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(review.exists())
        review, _ = self.review(evidence, extra=["--verifier-upgrade-reviewed"])
        self.land(evidence, review)
        self.assertEqual(self.head(), helper_upgrade)
        self.base = helper_upgrade
        self.write_plan()
        (self.seed / "successor.txt").write_text("ordinary successor\n")
        successor = self.record(self.seed, self.base, "ordinary successor after validator upgrade")
        evidence, _ = self.delivery_verify(successor)
        record = json.loads((evidence / "evidence.json").read_text())
        self.assertEqual(record["base"], self.base)
        self.assertEqual(record["checks"][0]["status"], "passed")
        review, _ = self.review(evidence)
        self.land(evidence, review)
        self.assertEqual(self.head(), successor)

    def test_upgrade_crash_usage_and_missing_diagnostic_cannot_earn_rejection_credit(self):
        self.upgrade_plan()
        helper = self.seed / "tooling/adr_core.py"
        helper.write_bytes(ADR.read_bytes())
        for mode, failure, diagnostic in (
                ("crash", "raise RuntimeError('defective rejection crash')", "immutable-history diagnostic"),
                ("crash-with-reason", "raise RuntimeError('accepted ADR history is immutable')",
                 "immutable-history diagnostic"),
                ("diagnostic-then-crash",
                 "print('ADR check failed: docs/adr/0001-error-tolerant-compilation.md: accepted ADR history is immutable', file=sys.stderr); raise RuntimeError('defective rejection crash')",
                 "immutable-history diagnostic"),
                ("usage", "raise SystemExit(2)", "without a domain rejection"),
                ("wrong-diagnostic", "print('not an immutable-history rejection', file=sys.stderr); raise SystemExit(1)",
                 "immutable-history diagnostic"),
                ("wrong-path",
                 "print('ADR check failed: docs/adr/9999/README.md: accepted ADR history is immutable', file=sys.stderr); raise SystemExit(1)",
                 "immutable-history diagnostic"),
                ("no-path",
                 "print('ADR check failed: accepted ADR history is immutable', file=sys.stderr); raise SystemExit(1)",
                 "immutable-history diagnostic"),
                ("contradictory-success-stdout",
                 "print('ADR check passed: accepted frozen edit'); print(result.stderr, end='', file=sys.stderr); raise SystemExit(1)",
                 "immutable-history diagnostic")):
            with self.subTest(mode=mode):
                checker = self.seed / "tooling/adr.py"
                checker.write_text(textwrap.dedent(f"""\
                    from pathlib import Path
                    import subprocess
                    import sys
                    if sys.argv[1:] == ["--version"]:
                        print("ADR schema 1")
                        raise SystemExit(0)
                    result = subprocess.run(
                        [sys.executable, str(Path(__file__).with_name("adr_core.py")), *sys.argv[1:]],
                        capture_output=True, text=True)
                    if result.returncode:
                        {failure}
                    sys.stdout.write(result.stdout)
                    sys.stderr.write(result.stderr)
                    raise SystemExit(result.returncode)
                    """))
                candidate = self.candidate()
                self.assertEqual(self.run_command(sys.executable, checker, "--version").stdout, "ADR schema 1\n")
                evidence, result = self.delivery_verify(candidate, good=False)
                self.assertNotEqual(result.returncode, 0)
                record = json.loads((evidence / "evidence.json").read_text())
                self.assertEqual(record["status"], "failed")
                self.assertEqual([check["status"] for check in record["checks"]], ["passed", "passed", "failed"])
                self.assertIn(diagnostic, (evidence / "2.stderr").read_text())
                self.assertNotIn("cases=3", (evidence / "2.stdout").read_text())
                review, result = self.review(evidence, extra=["--verifier-upgrade-reviewed"], good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(review.exists())
                result = self.land(evidence, review, good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("incomplete or failed", result.stderr)
                self.assertEqual(self.head(), self.base)

    def test_real_adr_rejection_and_external_bootstrap_provenance(self):
        legacy = self.seed / "docs/adr/0001-error-tolerant-compilation.md"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("frozen legacy\n")
        self.base = self.record(self.seed, self.base, "legacy baseline")
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{self.base}:refs/heads/main")
        legacy.write_text("illegally changed\n")
        candidate = self.candidate()
        evidence, result = self.verify(candidate, good=False)
        self.assertNotEqual(result.returncode, 0)
        operation = json.loads((evidence / "evidence.json").read_text())["checks"][0]
        self.assertEqual(operation["kind"], "operation")
        self.assertEqual(operation["status"], "failed")
        self.assertNotIn("cases", operation)
        (self.seed / "tooling/adr.py").write_text("raise SystemExit(0)\n")
        self.upgrade_plan()
        weakened = self.record(self.seed, self.base, "candidate no-op validator")
        evidence, result = self.verify(weakened, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads((evidence / "evidence.json").read_text())["checks"][0]["status"], "failed")
        self.write_plan()
        legacy.write_text("frozen legacy\n")
        (self.seed / "tooling/adr.py").unlink()
        self.base = self.record(self.seed, candidate, "base without checker")
        (self.seed / "new-doc.txt").write_text("document")
        candidate = self.record(self.seed, self.base, "bootstrap candidate")
        evidence, _ = self.verify(candidate, extra=["--adr-tool", ADR])
        record = json.loads((evidence / "evidence.json").read_text())
        self.assertEqual(record["adr_tool"]["kind"], "external")
        self.assertEqual(record["adr_tool"]["path"], str(ADR))

    def test_atomic_receive_race_and_ordinary_push_is_insufficient(self):
        (self.seed / "intermediate.txt").write_text("first")
        intermediate = self.record(self.seed, self.base, "intermediate")
        candidate = self.candidate_from(intermediate)
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{candidate}:refs/heads/object-pool")
        evidence, _ = self.delivery_verify(candidate)
        review, _ = self.review(evidence)
        hook = self.central / ".git/hooks/pre-push"
        hook.write_text(f"#!/bin/sh\ngit --git-dir='{self.remote}' update-ref refs/heads/main {intermediate} {self.base}\n")
        hook.chmod(0o755)
        self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
        self.assertEqual(self.head(), intermediate)
        attempt, = self.attempts(evidence)
        self.assertEqual((attempt["remote_base"], attempt["head_after"]), (self.base, intermediate))
        self.assertNotEqual(attempt["returncode"], 0)
        self.assertEqual(self.run_command("git", "-C", self.central, "rev-parse", "HEAD").stdout.strip(), candidate)
        hook.unlink()
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{candidate}:refs/heads/main")
        self.assertEqual(self.head(), candidate)
        self.assertEqual(self.run_command("git", "--git-dir", self.remote, "config",
                                          "receive.denyNonFastForwards").stdout.strip(), "true")

    def test_lander_waits_for_the_owned_transaction_lock(self):
        candidate = self.candidate()
        evidence, _ = self.delivery_verify(candidate)
        review, _ = self.review(evidence)
        prepared = self.integrations[str(evidence)]
        state = Path(prepared["state"])
        before = sorted(path.relative_to(state) for path in state.rglob("*.json"))
        with Path(prepared["lock"]).open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            process = subprocess.Popen([sys.executable, str(CLI), "land", "--integration", prepared["integration"],
                                        "--evidence", str(evidence), "--review", str(review)], env=self.env,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.addCleanup(self.reap_child, process)
            try:
                with self.assertRaises(subprocess.TimeoutExpired):
                    process.communicate(timeout=0.2)
                self.assertEqual(self.head(), self.base)
                self.assertEqual(sorted(path.relative_to(state) for path in state.rglob("*.json")), before)
                self.assertEqual(self.run_command("git", "-C", self.central, "rev-parse", "HEAD").stdout.strip(), self.base)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
                stdout, stderr = process.communicate(timeout=20)
        self.assertEqual(process.returncode, 0, stdout + stderr)
        self.assertEqual(self.head(), candidate)

    def test_post_receive_descendant_is_reported_as_integrated(self):
        candidate = self.candidate()
        (self.seed / "later.txt").write_text("later\n")
        later = self.record(self.seed, candidate, "post-receive descendant")
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{later}:refs/heads/object-pool")
        evidence, _ = self.delivery_verify(candidate)
        review, _ = self.review(evidence)
        hook = self.remote / "hooks/post-receive"
        hook.write_text(f"#!/bin/sh\ngit --git-dir='{self.remote}' update-ref refs/heads/main {later} {candidate}\n")
        hook.chmod(0o755)
        result = json.loads(self.land(evidence, review).stdout)
        self.assertEqual((result["remote"], result["head"], result["local_main"]), ("integrated", later, candidate))
        self.assertEqual(self.head(), later)

    def test_lost_receive_acknowledgement_reconciles_success_without_republishing(self):
        candidate = self.candidate()
        evidence, _ = self.delivery_verify(candidate)
        review, _ = self.review(evidence)
        count = self.root / "receive-count"
        hook = self.remote / "hooks/post-receive"
        hook.write_text(f'#!/bin/sh\necho received >> \'{count}\'\nkill -TERM "$PPID"\n')
        hook.chmod(0o755)
        result = json.loads(self.land(evidence, review).stdout)
        self.assertNotEqual(result["returncode"], 0)
        self.assertEqual((result["local"], result["remote"]), ("promoted", "current"))
        self.assertEqual(self.head(), candidate)
        self.assertEqual(json.loads(self.land(evidence, review).stdout)["remote"], "current")
        self.assertEqual(count.read_text().splitlines(), ["received"])

    def test_unavailable_readback_retains_unknown_and_reconciles_without_republishing(self):
        candidate = self.candidate()
        central = self.central_at()
        launcher = self.root / "launchers/first"
        recovery = launcher.with_name("second")
        launcher.mkdir(parents=True)
        recovery.mkdir()
        original = self.root / "recovery-alternative.git"
        self.run_command("git", "clone", "-q", "--bare", self.remote, original)
        self.run_command("git", "-C", central, "remote", "add", "delivery", original)
        relative = "../remote"
        self.run_command("git", "-C", central, "config", f"url.{relative}.pushInsteadOf", original)
        self.run_command("git", "-C", central, "config", f"url.{original}.pushInsteadOf", relative)
        prepared = self.prepare(candidate, remote="delivery", cwd=launcher)
        evidence, _ = self.verify(prepared=prepared)
        review, _ = self.review(evidence)
        retry = dict(remote=original, cwd=recovery)
        moved = self.root / "moved-remote.git"
        count = self.root / "receive-count"
        hook = self.remote / "hooks/post-receive"
        hook.write_text(f"#!/bin/sh\necho received >> '{count}'\nmv '{self.remote}' '{moved}'\n")
        hook.chmod(0o755)
        self.assertNotEqual(self.land(evidence, review, cwd=launcher, good=False).returncode, 0)
        attempt, = self.attempts(evidence)
        self.assertEqual((attempt["status"], attempt["endpoint"]), ("unknown", relative))
        self.assertTrue(attempt["argv"])
        self.assertNotEqual(self.land(evidence, review, **retry, good=False).returncode, 0)
        self.assertEqual(self.attempts(evidence), [attempt])
        observed = json.loads(self.observe(evidence, cwd=recovery).stdout)
        self.assertEqual((observed["remote"], observed["local"]), ("unknown", "promoted"))
        self.assertEqual(count.read_text().splitlines(), ["received"])
        self.assertEqual(self.run_command("git", "--git-dir", moved, "rev-parse",
                                          "refs/heads/main").stdout.strip(), candidate)
        self.run_command("git", "--git-dir", moved, "update-ref", "refs/heads/main", self.base)
        refused = self.land(evidence, review, remote=moved, good=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("earlier publication is uncertain", refused.stderr)
        self.assertEqual(count.read_text().splitlines(), ["received"])
        moved.rename(self.remote)
        refused = self.land(evidence, review, **retry, good=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("earlier publication is uncertain", refused.stderr)
        alias = self.root / "remote-alias.git"
        alias.symlink_to(self.remote, target_is_directory=True)
        uri = self.remote.as_uri()
        aliases = (".././remote.git", self.remote, uri, alias, *(
            uri.replace("file://", f"file://{host}", 1) for host in ("localhost", "LOCALHOST", "example.invalid")))
        for locator in aliases:
            with self.subTest(locator=locator):
                refused = self.land(evidence, review, remote=locator, cwd=recovery, good=False)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("earlier publication is uncertain", refused.stderr)
                self.assertEqual(self.head(), self.base)
                self.assertEqual(count.read_text().splitlines(), ["received"])
        for suffix in ("?view=text", "#details"):
            with self.subTest(suffix=suffix):
                separate = self.remote.with_name(self.remote.name + suffix)
                self.run_command("git", "clone", "-q", "--bare", self.remote, separate)
                locator = "file://" + str(separate)
                self.assertNotEqual(self.land(evidence, review, remote=locator, cwd=recovery,
                                              good=False).returncode, 0)
                separate_preparation = self.prepare(candidate, central=self.root / ("central" + suffix),
                                                    remote=locator, cwd=recovery)
                separate_evidence, _ = self.verify(prepared=separate_preparation)
                separate_review, _ = self.review(separate_evidence)
                result = self.land(separate_evidence, separate_review, cwd=recovery)
                self.assertEqual(json.loads(result.stdout)["remote"], "current")
                self.assertEqual(self.run_command("git", "--git-dir", separate, "rev-parse",
                                                  "refs/heads/main").stdout.strip(), candidate)
                self.assertEqual(self.head(), self.base)
                self.assertEqual(count.read_text().splitlines(), ["received"])
        self.run_command("git", "--git-dir", self.remote, "update-ref", "refs/heads/main", candidate, self.base)
        result = json.loads(self.land(evidence, review, **retry).stdout)
        self.assertEqual((result["local"], result["remote"]), ("promoted", "current"))
        self.assertEqual(self.attempts(evidence), [attempt])
        self.assertEqual(count.read_text().splitlines(), ["received"])
        self.assertEqual(self.run_command("git", "--git-dir", original, "rev-parse",
                                          "refs/heads/main").stdout.strip(), self.base)

    def test_named_transport_overrides_are_rejected_before_publication(self):
        candidate = self.candidate()
        self.central_at()
        self.run_command("git", "-C", self.central, "remote", "add", "delivery", self.remote)
        evidence, _ = self.delivery_verify(candidate, remote="delivery")
        review, _ = self.review(evidence)
        for option, value in (
                ("uploadpack", "git-upload-pack"), ("receivepack", "git-receive-pack"),
                ("proxy", ""), ("proxyAuthMethod", "basic"), ("vcs", "git"),
                ("serverOption", "configured-option"), ("mirror", "true")):
            with self.subTest(option=option):
                key = "remote.delivery." + option
                self.run_command("git", "-C", self.central, "config", key, value)
                result = self.land(evidence, review, remote="delivery", good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("unsupported named-remote transport override", result.stderr)
                self.assertEqual(self.head(), self.base)
                self.assertFalse(self.attempts(evidence))
                self.run_command("git", "-C", self.central, "config", "--unset-all", key)
        result = self.land(evidence, review, remote="delivery")
        self.assertEqual(json.loads(result.stdout)["remote"], "current")
        self.assertEqual(self.head(), candidate)

    def lose_local_routing_readback(self, candidate, evidence, review, locator, gitdir, label):
        moved = self.root / (label + "-moved.git")
        count = self.root / (label + "-receives")
        hook = gitdir / "hooks/post-receive"
        hook.write_text(f"#!/bin/sh\necho received >> '{count}'\nmv '{gitdir}' '{moved}'\n")
        hook.chmod(0o755)
        result = self.land(evidence, review, remote=locator, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(count.read_text().splitlines(), ["received"])
        self.assertEqual(self.run_command("git", "--git-dir", moved, "rev-parse",
                                          "refs/heads/main").stdout.strip(), candidate)
        moved.rename(gitdir)
        self.run_command("git", "--git-dir", gitdir, "update-ref", "refs/heads/main", self.base)
        return count

    def test_uncertain_tilde_locator_uses_git_path_expansion(self):
        home = self.root / "transport-home"
        home.mkdir()
        self.env["HOME"] = str(home)
        candidate = self.candidate()
        gitdir = home / "tilde-target"
        self.run_command("git", "clone", "-q", "--bare", self.remote, gitdir)
        evidence, _ = self.delivery_verify(candidate, remote="~/tilde-target")
        review, _ = self.review(evidence)
        count = self.lose_local_routing_readback(candidate, evidence, review, "~/tilde-target", gitdir, "tilde")
        self.assert_uncertain_retry(evidence, review, gitdir, count)

    def test_uncertain_linked_worktree_and_common_repository_share_main_identity(self):
        candidate = self.candidate()
        gitdir, linked = self.root / "linked-common.git", self.root / "linked-checkout"
        self.run_command("git", "clone", "-q", "--bare", self.remote, gitdir)
        self.run_command("git", "--git-dir", gitdir, "worktree", "add", "-q", "-b", "linked-side", linked, self.base)
        evidence, _ = self.delivery_verify(candidate, remote=linked)
        review, _ = self.review(evidence)
        count = self.lose_local_routing_readback(candidate, evidence, review, linked, gitdir, "linked")
        self.assert_uncertain_retry(evidence, review, gitdir, count)

    def test_uncertain_suffix_worktree_locator_never_repeats_receive(self):
        candidate = self.candidate()
        locator, gitdir = self.root / "suffix-worktree", self.root / "suffix-worktree.git/.git"
        gitdir.parent.mkdir()
        self.run_command("git", "clone", "-q", "--bare", self.remote, gitdir)
        evidence, _ = self.delivery_verify(candidate, remote=locator)
        review, _ = self.review(evidence)
        count = self.lose_local_routing_readback(candidate, evidence, review, locator, gitdir, "suffix-worktree")
        self.assert_uncertain_retry(evidence, review, gitdir, count)

    def test_uncertain_nested_suffix_locator_does_not_discover_parent_repository(self):
        candidate = self.candidate()
        locator, gitdir = self.seed / "nested-target", self.seed / "nested-target.git"
        locator.mkdir()
        self.run_command("git", "clone", "-q", "--bare", self.remote, gitdir)
        evidence, _ = self.delivery_verify(candidate, remote=locator)
        review, _ = self.review(evidence)
        count = self.lose_local_routing_readback(candidate, evidence, review, locator, gitdir, "nested-target")
        self.assert_uncertain_retry(evidence, review, gitdir, count)

    def assert_uncertain_retry(self, evidence, review, gitdir, count):
        result = self.land(evidence, review, remote=gitdir, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("earlier publication is uncertain", result.stderr)
        self.assertEqual(count.read_text().splitlines(), ["received"])
        self.assertEqual(self.run_command("git", "--git-dir", gitdir, "rev-parse",
                                          "refs/heads/main").stdout.strip(), self.base)

    def test_repository_entry_precedence_keeps_distinct_targets_independent(self):
        candidate = self.candidate()
        for kind in ("worktree", "bare"):
            with self.subTest(kind=kind):
                locator = self.root / ("precedence-" + kind)
                fallback = self.root / (locator.name + ".git")
                self.run_command("git", "clone", "-q", "--bare", self.remote, fallback)
                prepared = self.prepare(candidate, remote=locator, central=self.root / ("fallback-central-" + kind))
                evidence, _ = self.verify(prepared=prepared)
                review, _ = self.review(evidence)
                count = self.lose_local_routing_readback(
                    candidate, evidence, review, locator, fallback, "precedence-" + kind)
                if kind == "worktree":
                    locator.mkdir()
                    preferred = locator / ".git"
                else:
                    preferred = locator
                self.run_command("git", "clone", "-q", "--bare", self.remote, preferred)
                self.assertNotEqual(self.land(evidence, review, remote=locator, good=False).returncode, 0)
                prepared = self.prepare(candidate, remote=locator, central=self.root / ("preferred-central-" + kind))
                fresh, _ = self.verify(prepared=prepared)
                fresh_review, _ = self.review(fresh)
                self.assertEqual(json.loads(self.land(fresh, fresh_review).stdout)["remote"], "current")
                self.assertEqual(self.run_command("git", "--git-dir", preferred, "rev-parse", "main").stdout.strip(), candidate)
                self.assertEqual(self.run_command("git", "--git-dir", fallback, "rev-parse", "main").stdout.strip(), self.base)
                self.assertEqual(count.read_text().splitlines(), ["received"])

    def test_two_contending_landers_publish_only_one_candidate(self):
        first = self.candidate()
        evidence_a, _ = self.delivery_verify(first)
        review_a, _ = self.review(evidence_a)
        (self.seed / "other.txt").write_text("second")
        second = self.record(self.seed, self.base, "competing second")
        evidence_b, _ = self.delivery_verify(second)
        review_b, _ = self.review(evidence_b)
        processes = []
        try:
            for evidence, review in ((evidence_a, review_a), (evidence_b, review_b)):
                process = subprocess.Popen([sys.executable, str(CLI), "land", "--integration",
                                            self.integrations[str(evidence)]["integration"], "--evidence", str(evidence),
                                            "--review", str(review)], env=self.env, stdout=subprocess.PIPE,
                                           stderr=subprocess.PIPE, text=True)
                processes.append(process)
            results = [process.communicate(timeout=20) for process in processes]
            self.assertEqual(sorted(process.returncode for process in processes), [0, 1], results)
            self.assertIn(self.head(), (first, second))
            self.assertEqual(self.run_command("git", "-C", self.central, "rev-parse", "HEAD").stdout.strip(), self.head())
        finally:
            for process in processes:
                self.reap_child(process)


    def test_native_and_colocated_receive_observes_real_local_promotion(self):
        colocated_remote = self.root / "colocated-remote.git"
        self.run_command("git", "clone", "-q", "--bare", self.remote, colocated_remote)
        candidate = self.candidate()
        for colocated in (False, True):
            with self.subTest(colocated=colocated):
                if colocated:
                    self.remote = colocated_remote
                self.native_central(colocated=colocated)
                old = self.jj_oid(self.central, "@")
                evidence, _ = self.delivery_verify(candidate)
                prepared = self.integrations[str(evidence)]
                self.assertEqual(prepared["candidate"], candidate)
                self.assertEqual(self.jj_oid(self.central, "@"), old)
                self.assertEqual(self.jj_oid(self.central, "main"), self.base)
                review, _ = self.review(evidence)
                witness = self.root / f"receive-{colocated}.json"
                hook = self.remote / "hooks/pre-receive"
                hook.write_text(textwrap.dedent(f"""\
                    #!{sys.executable}
                    import json, os, subprocess, sys
                    from pathlib import Path
                    env = {{k:v for k,v in os.environ.items() if not k.startswith("GIT_")}}
                    def oid(expression):
                        return subprocess.check_output(
                            ["jj", "--ignore-working-copy", "--at-op=@", "-R", {str(self.central)!r},
                             "log", "-r", expression, "--no-graph", "-T", "commit_id"], env=env, text=True).strip()
                    received = sys.stdin.read().split()
                    assert received == [{self.base!r}, {candidate!r}, "refs/heads/main"], received
                    assert oid("main") == {candidate!r}
                    assert oid("@-") == {candidate!r}
                    assert oid("@") != {candidate!r}
                    assert (Path({str(self.central)!r}) / "feature.txt").read_text() == "feature\\n"
                    Path({str(witness)!r}).write_text(json.dumps({{"main":oid("main"), "successor":oid("@")}}))
                    """))
                hook.chmod(0o755)
                result = json.loads(self.land(evidence, review).stdout)
                observed = json.loads(witness.read_text())
                self.assertEqual((result["local"], result["remote"], observed["main"]),
                                 ("promoted", "current", candidate))
                self.assertEqual(self.jj_oid(self.central, "@"), observed["successor"])
                self.assertEqual(self.jj_oid(self.central, f"honey/recovery/{old}"), old)
                self.assertEqual(self.jj_oid(self.central, "main@origin"), candidate)

    def test_dirty_staged_untracked_and_nonempty_defaults_refuse_without_snapshot(self):
        candidate = self.candidate()
        for mode in ("tracked", "staged", "untracked", "nonempty"):
            with self.subTest(mode=mode):
                self.central = self.root / ("default-" + mode)
                self.run_command("jj", "git", "clone", "--colocate", self.remote, self.central)
                evidence, _ = self.delivery_verify(candidate)
                review, _ = self.review(evidence)
                name = "README.md" if mode in ("tracked", "staged", "nonempty") else "unowned.txt"
                path = self.central / name
                path.write_text("unowned work\n")
                if mode == "staged":
                    self.run_command("git", "-C", self.central, "add", name)
                elif mode == "nonempty":
                    self.run_command("jj", "-R", self.central, "status")
                before = self.jj_oid(self.central, "@")
                index = (self.central / ".git/index").read_bytes()
                result = self.land(evidence, review, good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(path.read_text(), "unowned work\n")
                self.assertEqual(self.jj_oid(self.central, "@"), before)
                self.assertEqual(self.jj_oid(self.central, "main"), self.base)
                self.assertEqual((self.central / ".git/index").read_bytes(), index)
                self.assertEqual(self.head(), self.base)
                self.assertFalse(self.attempts(evidence))

    def test_conflicting_offers_preserve_tips_and_issue_no_preparation(self):
        self.native_central()
        (self.seed / "README.md").write_text("left\n")
        first = self.candidate()
        source = self.root / "right-feature"
        self.run_command("git", "clone", "-q", self.remote, source)
        (source / "README.md").write_text("right\n")
        second = self.record(source, self.base, "right feature")
        old = self.jj_oid(self.central, "@")
        result = self.cli("integrate", "--repo", self.central, "--base", self.base,
                          "--head", self.seed, first, "--head", source, second,
                          "--remote", self.remote, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("integration conflict preserved", result.stderr)
        self.assertEqual(self.jj_oid(self.central, first), first)
        self.assertEqual(self.jj_oid(self.central, second), second)
        self.assertEqual(self.jj_oid(self.central, "@"), old)
        self.assertEqual(self.jj_oid(self.central, "main"), self.base)
        conflicts = self.run_command("jj", "--ignore-working-copy", "--at-op=@", "-R", self.central,
                                     "log", "-r", "conflicts()", "--no-graph", "-T", "commit_id").stdout
        self.assertTrue(conflicts)
        backing = Path(self.run_command("jj", "--ignore-working-copy", "--at-op=@", "-R", self.central,
                                        "git", "root").stdout.strip())
        self.assertFalse(list((backing / "honey-workflow/transactions").glob("*/prepared.json")))

    def test_divergent_remote_after_rejection_uses_local_and_remote_adr_baselines(self):
        first = self.candidate()
        evidence, _ = self.delivery_verify(first)
        review, _ = self.review(evidence)
        hook = self.remote / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\necho 'fixture rejection' >&2\nexit 1\n")
        hook.chmod(0o755)
        self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
        attempt, = self.attempts(evidence)
        self.assertEqual(attempt["status"], "rejected")
        self.assertEqual(self.run_command("git", "-C", self.central, "rev-parse", "HEAD").stdout.strip(), first)
        hook.unlink()
        writer = self.root / "divergent-remote"
        self.run_command("git", "clone", "-q", self.remote, writer)
        (writer / "remote.txt").write_text("published remote\n")
        remote = self.record(writer, self.base, "remote-only advance")
        self.run_command("git", "-C", writer, "push", self.remote, f"{remote}:refs/heads/main")
        (self.seed / "next.txt").write_text("next feature\n")
        next_head = self.record(self.seed, first, "next feature")
        combined, _ = self.delivery_verify(next_head, base=first)
        record = json.loads((combined / "evidence.json").read_text())
        self.assertEqual(record["adr_bases"], [first, remote])
        self.assertEqual([check["name"] for check in record["checks"][:2]], ["adr", "adr-remote"])
        for baseline in (first, remote):
            self.run_command("git", "-C", self.central, "merge-base", "--is-ancestor", baseline, record["candidate"])
        review, _ = self.review(combined)
        self.land(combined, review)
        self.assertEqual((self.central / "remote.txt").read_text(), "published remote\n")
        self.assertEqual((self.central / "next.txt").read_text(), "next feature\n")
        self.assertEqual(self.head(), record["candidate"])

    def test_unknown_receive_blocks_new_local_promotion_at_same_expected_head(self):
        first = self.candidate()
        evidence, _ = self.delivery_verify(first)
        review, _ = self.review(evidence)
        count = self.lose_local_routing_readback(first, evidence, review, self.remote, self.remote, "unknown")
        (self.seed / "next.txt").write_text("next feature\n")
        second = self.record(self.seed, first, "next feature")
        fresh, _ = self.delivery_verify(second, base=first)
        fresh_review, _ = self.review(fresh)
        before = (self.central / "feature.txt").read_bytes()
        refused = self.land(fresh, fresh_review, good=False)
        self.assertIn("earlier publication is uncertain", refused.stderr)
        self.assertEqual(self.run_command("git", "-C", self.central, "rev-parse", "HEAD").stdout.strip(), first)
        self.assertFalse((self.central / "next.txt").exists())
        self.assertEqual((self.central / "feature.txt").read_bytes(), before)
        self.assertEqual(count.read_text().splitlines(), ["received"])

    def test_ignored_outputs_survive_native_and_colocated_promotion_without_snapshot(self):
        (self.seed / ".gitignore").write_text("build/\ncache-link\n")
        self.base = self.record(self.seed, self.base, "accepted ignore policy")
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{self.base}:refs/heads/main")
        colocated_remote = self.root / "ignored-colocated.git"
        self.run_command("git", "clone", "-q", "--bare", self.remote, colocated_remote)
        candidate = self.candidate()
        for colocated in (False, True):
            with self.subTest(colocated=colocated):
                if colocated:
                    self.remote = colocated_remote
                self.native_central(colocated=colocated)
                build = self.central / "build"
                build.mkdir()
                tool = build / "tool"
                tool.write_bytes(b"owned executable\n")
                tool.chmod(0o755)
                outside = self.root / f"outside-{colocated}"
                outside.write_text("outside target\n")
                link = self.central / "cache-link"
                link.symlink_to(outside)
                before = (build.lstat().st_ino, tool.lstat().st_ino, link.lstat().st_ino)
                evidence, _ = self.delivery_verify(candidate)
                review, _ = self.review(evidence)
                self.land(evidence, review)
                self.assertEqual(self.head(), candidate)
                successor = self.jj_oid(self.central, "@")
                self.run_command("jj", "-R", self.central, "status")
                self.assertEqual(self.jj_oid(self.central, "@"), successor)
                self.assertEqual((build.lstat().st_ino, tool.lstat().st_ino, link.lstat().st_ino), before)
                self.assertEqual(tool.read_bytes(), b"owned executable\n")
                self.assertTrue(tool.stat().st_mode & 0o111)
                self.assertEqual(link.readlink(), outside)
                self.assertEqual(outside.read_text(), "outside target\n")

    def test_ignored_checkout_collisions_and_policy_exposure_refuse_before_activation(self):
        (self.seed / ".gitignore").write_text("build/\n")
        self.base = self.record(self.seed, self.base, "accepted ignore policy")
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{self.base}:refs/heads/main")
        for mode in ("collision", "policy"):
            with self.subTest(mode=mode):
                self.central = self.root / ("ignored-default-" + mode)
                self.run_command("jj", "git", "clone", "--colocate", self.remote, self.central)
                build = self.central / "build"
                build.mkdir()
                (build / "tool").write_text("unowned tool\n")
                source = self.root / ("ignored-feature-" + mode)
                self.run_command("git", "clone", "-q", self.remote, source)
                (source / "feature.txt").write_text("feature\n")
                if mode == "collision":
                    (source / "build").mkdir()
                    (source / "build/tool").write_text("tracked collision\n")
                    self.run_command("git", "-C", source, "add", "--force", "build/tool")
                else:
                    (source / ".gitignore").write_text("other-cache/\n")
                head = self.record(source, self.base, "candidate " + mode)
                old = self.jj_oid(self.central, "@")
                result = self.cli("integrate", "--repo", self.central, "--base", self.base,
                                  "--head", source, head, "--remote", self.remote, good=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.jj_oid(self.central, "@"), old)
                self.assertEqual(self.jj_oid(self.central, "main"), self.base)
                self.assertEqual((build / "tool").read_text(), "unowned tool\n")
                self.assertEqual(self.head(), self.base)

    def test_next_day_retry_preserves_the_first_local_acceptance_date(self):
        recorded = "2026-03-05"
        day = self.root / "clock-offset"
        day.write_text("0")
        wrapper = self.root / "dated-workflow.py"
        wrapper.write_text(textwrap.dedent(f"""\
            import datetime
            from pathlib import Path
            import runpy
            original = datetime.datetime
            noon = original.fromisoformat({recorded + "T12:00:00+00:00"!r})
            class Clock(original):
                @classmethod
                def now(cls, tz=None):
                    instant = noon + datetime.timedelta(days=int(Path({str(day)!r}).read_text()))
                    return instant.astimezone(tz) if tz else instant.astimezone().replace(tzinfo=None)
            datetime.datetime = Clock
            runpy.run_path({str(CLI)!r}, run_name="__main__")
            """))
        self.cli = lambda *argv, **kwargs: self.run_command(sys.executable, wrapper, *argv, **kwargs)
        entry = self.seed / "docs/adr/0002/README.md"
        entry.parent.mkdir(parents=True)
        entry.write_text(f'---\nschema: 1\nid: "0002"\nrecorded: "{recorded}"\n---\n'
                         '# first local acceptance\n\n## context\nRetain the decision.\n\n'
                         '## decision\nKeep its original acceptance date.\n\n'
                         '## rationale\nRemote retry is not a new local acceptance.\n\n'
                         '## consequences\nDo not amend the sealed entry.\n\n'
                         '## evidence\nA bounded local fixture.\n')
        candidate = self.candidate()
        self.native_central(colocated=True)
        count = self.root / "dated-receives"
        reject = self.root / "dated-reject"
        reject.touch()
        hook = self.remote / "hooks/pre-receive"
        hook.write_text(f"#!/bin/sh\necho receive >> '{count}'\n"
                        f"if test -e '{reject}'; then exit 1; fi\n")
        hook.chmod(0o755)
        evidence, _ = self.delivery_verify(candidate)
        review, _ = self.review(evidence)
        rejected = self.land(evidence, review, good=False)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("landing rejected", rejected.stderr)
        status = json.loads(self.observe(evidence).stdout)
        receipt = Path(status["promotion"])
        sealed = receipt.read_bytes()
        self.assertEqual(json.loads(sealed)["finished"][:10], recorded)
        successor = self.jj_oid(self.central, "@")
        self.assertEqual(self.head(), self.base)
        self.assertEqual(self.jj_oid(self.central, "main"), candidate)
        day.write_text("1")
        reject.unlink()
        self.land(evidence, review)
        self.assertEqual(self.head(), candidate)
        self.assertEqual(self.jj_oid(self.central, "@"), successor)
        self.assertEqual(receipt.read_bytes(), sealed)
        self.assertEqual(count.read_text().splitlines(), ["receive", "receive"])
        self.assertEqual((self.central / "docs/adr/0002/README.md").read_text(), entry.read_text())

    def test_empty_default_directories_survive_landing_but_late_symlinks_refuse(self):
        (self.seed / ".gitignore").write_text("/tooling/local/settings.cache\n")
        self.base = self.record(self.seed, self.base, "base ignores local settings")
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{self.base}:refs/heads/main")
        candidate = self.candidate()
        self.native_central(colocated=True)
        local = self.central / "tooling/local"
        empty = local / "empty"
        empty.mkdir(parents=True)
        empty.chmod(0o750)
        settings = local / "settings.cache"
        settings.write_bytes(b"unowned settings\x00\n")
        directories = (local, empty)
        before_dirs = [path.lstat() for path in directories]
        evidence, _ = self.delivery_verify(candidate)
        review, _ = self.review(evidence)

        outside = self.root / "outside"
        outside.write_text("outside target\n")
        link = empty / "untracked"
        link.symlink_to(outside)
        before = self.jj_oid(self.central, "@")
        index = (self.central / ".git/index").read_bytes()
        count = self.root / "receives"
        hook = self.remote / "hooks/pre-receive"
        hook.write_text(f"#!/bin/sh\ncat >> '{count}'\n")
        hook.chmod(0o755)
        result = self.land(evidence, review, good=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.jj_oid(self.central, "@"), before)
        self.assertEqual(self.jj_oid(self.central, "main"), self.base)
        self.assertEqual((self.central / ".git/index").read_bytes(), index)
        self.assertEqual(self.head(), self.base)
        self.assertFalse(count.exists())
        self.assertFalse((self.central / "feature.txt").exists())
        self.assertEqual(link.readlink(), outside)
        self.assertEqual(outside.read_text(), "outside target\n")

        link.unlink()
        self.land(evidence, review)
        successor = self.jj_oid(self.central, "@")
        self.assertEqual(self.jj_oid(self.central, "@-"), candidate)
        self.assertEqual(self.jj_oid(self.central, "main"), candidate)
        self.assertEqual(self.head(), candidate)
        self.assertEqual(count.read_text().splitlines(), [f"{self.base} {candidate} refs/heads/main"])
        self.assertEqual((self.central / "feature.txt").read_text(), "feature\n")
        self.run_command("jj", "--at-op=@", "-R", self.central, "status")
        self.assertEqual(self.jj_oid(self.central, "@"), successor)
        self.assertEqual(json.loads(self.observe(evidence).stdout)["local"], "promoted")
        self.land(evidence, review)
        self.assertEqual(self.jj_oid(self.central, "@"), successor)
        self.assertEqual(count.read_text().splitlines(), [f"{self.base} {candidate} refs/heads/main"])
        self.assertEqual(list(empty.iterdir()), [])
        self.assertEqual(settings.read_bytes(), b"unowned settings\x00\n")
        for path, old in zip(directories, before_dirs):
            new = path.lstat()
            self.assertTrue(os.path.samestat(old, new), path)
            self.assertEqual(old.st_mode, new.st_mode, path)


    def boundary_wrapper(self, program, name):
        binary = shutil.which(program, path=self.env["PATH"])
        self.assertIsNotNone(binary)
        directory = self.root / name
        directory.mkdir()
        control, events = directory / "control.json", directory / "events.jsonl"
        wrapper = directory / program
        wrapper.write_text(f"#!{sys.executable}\n" + textwrap.dedent(f'''\
            import json, os, subprocess, sys
            from pathlib import Path
            control, events = Path({str(control)!r}), Path({str(events)!r})
            args = sys.argv[1:]
            if not control.exists():
                os.execv({binary!r}, [{binary!r}, *args])
            spec = json.loads(control.read_text())
            if not all(token in args for token in spec["match"]):
                os.execv({binary!r}, [{binary!r}, *args])
            number = len(events.read_text().splitlines()) + 1 if events.exists() else 1
            active = spec.get("at", 1) in (0, number)
            if active and spec.get("when"):
                active = subprocess.run(spec["when"], timeout=5).returncode == 0
            if active and spec.get("before"):
                subprocess.run(spec["before"], check=True, timeout=5)
            result = subprocess.run([{binary!r}, *args])
            with events.open("a") as out:
                out.write(json.dumps({{"number": number, "argv": args, "returncode": result.returncode}}) + "\\n")
            if active and result.returncode == 0 and spec.get("after"):
                subprocess.run(spec["after"], check=True, timeout=5)
            raise SystemExit(spec.get("exit", result.returncode) if active and result.returncode == 0 else result.returncode)
            '''))
        wrapper.chmod(0o755)
        self.env["PATH"] = str(directory) + os.pathsep + self.env["PATH"]
        return control, events, binary

    def test_final_target_relocation_never_sends_to_stale_endpoint(self):
        candidate = self.candidate()
        central = self.central_at()
        self.run_command("git", "-C", central, "remote", "add", "delivery", self.remote)
        control, events, binary = self.boundary_wrapper("git", "relocation-control")
        evidence, _ = self.delivery_verify(candidate, remote="delivery")
        review, _ = self.review(evidence)
        moved, count = self.root / "relocated.git", self.root / "relocation-receives"
        decoy, stale_count = self.root / "old-path-repository.git", self.root / "stale-endpoint-receives"
        self.run_command(binary, "clone", "-q", "--bare", self.remote, decoy)
        hook = decoy / "hooks/pre-receive"
        hook.write_text(f"#!/bin/sh\ncat >> '{stale_count}'\n")
        hook.chmod(0o755)
        hook = self.remote / "hooks/pre-receive"
        hook.write_text(f"#!/bin/sh\ncat >> '{count}'\n")
        hook.chmod(0o755)
        activated = ("import subprocess; "
                     f"head=subprocess.run([{binary!r}, '-C', {str(central)!r}, 'rev-parse', 'HEAD'], "
                     "text=True, capture_output=True, check=True).stdout.strip(); "
                     f"raise SystemExit(head != {candidate!r})")
        action = ("from pathlib import Path; import subprocess; "
                  f"Path({str(self.remote)!r}).rename({str(moved)!r}); "
                  f"Path({str(decoy)!r}).rename({str(self.remote)!r}); "
                  f"subprocess.run([{binary!r}, '-C', {str(central)!r}, 'remote', 'set-url', "
                  f"'delivery', {str(moved)!r}], check=True); Path({str(control)!r}).unlink()")
        control.write_text(json.dumps({"match": ["ls-remote"], "at": 0,
                                       "when": [sys.executable, "-c", activated],
                                       "after": [sys.executable, "-c", action]}))
        result = self.land(evidence, review, good=False)
        self.assertTrue(moved.is_dir(), "post-activation observation did not trigger relocation")
        self.assertEqual(self.head(), self.base, "publication reached the old endpoint's separate repository")
        self.assertFalse(stale_count.exists())
        self.assertGreaterEqual(len(events.read_text().splitlines()), 2)
        attempts = self.attempts(evidence)
        if result.returncode:
            self.assertFalse(attempts, result.stdout + result.stderr)
            self.assertFalse(count.exists())
            self.assertEqual(self.run_command(binary, "--git-dir", moved, "rev-parse",
                                              "refs/heads/main").stdout.strip(), self.base)
        else:
            self.assertEqual(json.loads(result.stdout)["remote"], "current")
            self.assertEqual(len(attempts), 1)
            self.assertEqual(attempts[0]["endpoint"], str(moved))
        control.unlink(missing_ok=True)
        self.land(evidence, review, remote=moved)
        self.land(evidence, review, remote=moved)
        self.assertEqual(self.run_command(binary, "--git-dir", moved, "rev-parse",
                                          "refs/heads/main").stdout.strip(), candidate)
        self.assertEqual(self.run_command(binary, "-C", central, "rev-parse", "HEAD").stdout.strip(), candidate)
        self.assertEqual(self.run_command(binary, "-C", central, "status", "--porcelain=v1").stdout.strip(), "")
        self.assertEqual(count.read_text().splitlines(), [f"{self.base} {candidate} refs/heads/main"])
        self.assertEqual(self.head(), self.base)
        self.assertFalse(stale_count.exists())
        self.assertTrue(all(attempt["endpoint"] == str(moved) for attempt in self.attempts(evidence)))

    def test_unknown_attempt_observation_order_keeps_uncertainty_live(self):
        first = self.candidate()
        control, events, binary = self.boundary_wrapper("git", "unknown-order-control")
        evidence, _ = self.delivery_verify(first)
        review, _ = self.review(evidence)
        count = self.lose_local_routing_readback(first, evidence, review, self.remote, self.remote, "ordering")
        unknown, = self.attempts(evidence)
        self.assertEqual(unknown["status"], "unknown")
        (self.remote / "hooks/post-receive").unlink()
        writer = self.root / "ordering-writer"
        self.run_command(binary, "clone", "-q", self.remote, writer)
        (writer / "remote.txt").write_text("remote advance\n")
        divergent = self.record(writer, self.base, "remote divergence")
        self.run_command(binary, "-C", writer, "push", self.remote, f"{divergent}:refs/heads/object-pool")
        (self.seed / "next.txt").write_text("next feature\n")
        next_head = self.record(self.seed, first, "next feature")

        def set_head(oid):
            self.run_command(binary, "--git-dir", self.remote, "update-ref", "refs/heads/main", oid)

        def sequence(initial, final):
            set_head(initial)
            events.unlink(missing_ok=True)
            control.write_text(json.dumps({"match": ["ls-remote"], "at": 2,
                "before": [binary, "--git-dir", str(self.remote), "update-ref", "refs/heads/main", final]}))

        sequence(divergent, self.base)
        self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
        self.assertEqual(self.attempts(evidence), [unknown])
        control.unlink()
        set_head(divergent)
        fresh, _ = self.delivery_verify(next_head, base=first)
        fresh_review, _ = self.review(fresh)
        prepared = self.integrations[str(fresh)]
        for initial, final in ((self.base, divergent), (divergent, self.base)):
            with self.subTest(initial=initial, final=final):
                sequence(initial, final)
                self.assertNotEqual(self.land(fresh, fresh_review, good=False).returncode, 0)
                self.assertEqual(self.run_command(binary, "-C", self.central, "rev-parse", "HEAD").stdout.strip(), first)
                self.assertFalse((self.central / "next.txt").exists())
                self.assertFalse((Path(prepared["state"]) / "local.json").exists())
                self.assertFalse(self.attempts(fresh))
                self.assertEqual(self.attempts(evidence), [unknown])
                self.assertEqual(count.read_text().splitlines(), ["received"])
        control.unlink()
        set_head(divergent)
        events.unlink(missing_ok=True)
        activated = ("import subprocess; "
                     f"head=subprocess.run([{binary!r}, '-C', {str(self.central)!r}, 'rev-parse', 'HEAD'], "
                     "text=True, capture_output=True, check=True).stdout.strip(); "
                     f"raise SystemExit(head != {prepared['candidate']!r})")
        restore = ("import subprocess; from pathlib import Path; "
                   f"subprocess.run([{binary!r}, '--git-dir', {str(self.remote)!r}, 'update-ref', "
                   f"'refs/heads/main', {self.base!r}], check=True); Path({str(control)!r}).unlink()")
        control.write_text(json.dumps({"match": ["ls-remote"], "at": 0,
                                       "when": [sys.executable, "-c", activated],
                                       "before": [sys.executable, "-c", restore]}))
        self.assertNotEqual(self.land(fresh, fresh_review, good=False).returncode, 0)
        self.assertFalse(control.exists(), "restoration must follow real local acceptance")
        self.assertEqual(self.run_command(binary, "-C", self.central, "rev-parse", "HEAD").stdout.strip(),
                         prepared["candidate"])
        self.assertEqual(self.head(), self.base)
        self.assertFalse(self.attempts(fresh))
        self.assertEqual(count.read_text().splitlines(), ["received"])
        self.assertEqual(self.attempts(evidence), [unknown])
        set_head(divergent)
        hook = self.remote / "hooks/pre-receive"
        hook.write_text(f"#!/bin/sh\ncat >> '{count}'\n")
        hook.chmod(0o755)
        self.land(fresh, fresh_review)
        self.land(fresh, fresh_review)
        self.assertEqual(self.head(), prepared["candidate"])
        self.assertEqual(count.read_text().splitlines(),
                         ["received", f"{divergent} {prepared['candidate']} refs/heads/main"])
        self.assertEqual(self.attempts(evidence), [unknown])

    def test_withdrawn_admission_before_activation_never_seals_changed_bytes(self):
        candidate = self.candidate()
        original_path, original_remote = self.env["PATH"], self.remote
        for artifact, present in (("review", False), ("stdout", True)):
            with self.subTest(artifact=artifact, already_present=present):
                self.env["PATH"] = original_path
                self.remote = self.root / ("withdrawal-" + artifact + ".git")
                self.run_command("git", "clone", "-q", "--bare", original_remote, self.remote)
                self.central = self.root / ("withdrawal-" + artifact)
                self.central_at()
                if present:
                    self.run_command("git", "-C", self.seed, "push", self.remote, f"{candidate}:refs/heads/main")
                control, events, _ = self.boundary_wrapper("git", "withdrawal-control-" + artifact)
                prepared = self.prepare(None if present else candidate)
                evidence, _ = self.verify(prepared=prepared)
                review, _ = self.review(evidence)
                record = json.loads((evidence / "evidence.json").read_text())
                output = evidence / record["checks"][-1]["stdout"]
                original_review, original_output = review.read_bytes(), output.read_bytes()
                if artifact == "review":
                    action = ("import json; from pathlib import Path; "
                              f"p=Path({str(review)!r}); r=json.loads(p.read_text()); "
                              "r['decision']='withdraw'; p.write_text(json.dumps(r))")
                else:
                    action = (f"from pathlib import Path; p=Path({str(output)!r}); "
                              "p.write_bytes(p.read_bytes()+b'withdrawn output\\n')")
                control.write_text(json.dumps({"match": ["ls-remote"],
                                               "after": [sys.executable, "-c", action]}))
                index = (self.central / ".git/index").read_bytes()
                self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
                self.assertTrue(events.exists())
                self.assertEqual(self.run_command("git", "-C", self.central, "rev-parse", "HEAD").stdout.strip(), self.base)
                self.assertEqual((self.central / ".git/index").read_bytes(), index)
                self.assertFalse((self.central / "feature.txt").exists())
                self.assertEqual(self.head(), candidate if present else self.base)
                self.assertFalse(self.attempts(evidence))
                self.assertFalse((Path(prepared["state"]) / "local.json").exists())
                self.assertEqual(json.loads(self.observe(evidence).stdout)["local"], "unpromoted")
                control.unlink()
                review.write_bytes(original_review)
                output.write_bytes(original_output)
                self.land(evidence, review)
                self.assertEqual(self.head(), candidate)
                self.assertEqual((self.central / "feature.txt").read_text(), "feature\n")
                self.assertEqual(len(self.attempts(evidence)), 0 if present else 1)
        self.env["PATH"], self.remote = original_path, original_remote

    def test_interrupted_successor_protects_passthrough_before_bookmark_export(self):
        (self.seed / ".gitignore").write_text("/cache.*\n")
        self.base = self.record(self.seed, self.base, "passthrough policy")
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{self.base}:refs/heads/main")
        candidate = self.candidate()
        original_path, original_remote = self.env["PATH"], self.remote
        for change in ("changed", "added", "deleted"):
            with self.subTest(change=change):
                self.env["PATH"] = original_path
                self.remote = self.root / ("recovery-" + change + ".git")
                self.run_command("git", "clone", "-q", "--bare", original_remote, self.remote)
                self.central = self.root / ("recovery-" + change)
                self.run_command("jj", "git", "clone", "--colocate", self.remote, self.central)
                cache = self.central / "cache.bin"
                cache.write_bytes(b"retained bytes\x00\n")
                control, events, _ = self.boundary_wrapper("jj", "recovery-control-" + change)
                evidence, _ = self.delivery_verify(candidate)
                review, _ = self.review(evidence)
                prepared = self.integrations[str(evidence)]
                count = self.root / ("recovery-receives-" + change)
                hook = self.remote / "hooks/pre-receive"
                hook.write_text(f"#!/bin/sh\ncat >> '{count}'\n")
                hook.chmod(0o755)
                control.write_text(json.dumps({"match": ["edit"], "exit": 75}))
                self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
                self.assertEqual(json.loads(events.read_text().splitlines()[0])["returncode"], 0)
                control.unlink()
                if change == "changed":
                    cache.write_bytes(b"changed unowned bytes\n")
                elif change == "added":
                    (self.central / "cache.extra").write_text("new local artifact\n")
                else:
                    cache.unlink()
                status = json.loads(self.observe(evidence).stdout)
                self.assertEqual(status["local"], "changed")
                self.assertFalse((Path(prepared["state"]) / "local.json").exists())
                exact = self.jj_oid(self.central, "@")
                self.assertEqual(self.jj_oid(self.central, "@-"), candidate)
                index = (self.central / ".git/index").read_bytes()
                self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
                self.assertEqual(self.jj_oid(self.central, "@"), exact)
                self.assertEqual(self.jj_oid(self.central, "main"), self.base)
                self.assertEqual(self.run_command("git", "-C", self.central, "rev-parse",
                                                  "refs/heads/main").stdout.strip(), self.base)
                self.assertEqual((self.central / ".git/index").read_bytes(), index)
                self.assertFalse((Path(prepared["state"]) / "local.json").exists())
                self.assertFalse(self.attempts(evidence))
                self.assertFalse(count.exists())
                self.assertEqual(self.head(), self.base)
                if change == "changed":
                    self.assertEqual(cache.read_bytes(), b"changed unowned bytes\n")
                elif change == "added":
                    self.assertEqual((self.central / "cache.extra").read_text(), "new local artifact\n")
                else:
                    self.assertFalse(cache.exists())
        self.env["PATH"], self.remote = original_path, original_remote

    def test_git_fast_forward_interruption_is_promoting_and_resumes_once(self):
        (self.seed / ".gitignore").write_text("/cache.*\n")
        self.base = self.record(self.seed, self.base, "passthrough policy")
        self.run_command("git", "-C", self.seed, "push", self.remote, f"{self.base}:refs/heads/main")
        candidate = self.candidate()
        self.central_at()
        cache = self.central / "cache.bin"
        cache.write_bytes(b"retained bytes\x00\n")
        control, events, binary = self.boundary_wrapper("git", "git-recovery-control")
        evidence, _ = self.delivery_verify(candidate)
        review, _ = self.review(evidence)
        prepared = self.integrations[str(evidence)]
        count = self.root / "git-recovery-receives"
        hook = self.remote / "hooks/pre-receive"
        hook.write_text(f"#!/bin/sh\ncat >> '{count}'\n")
        hook.chmod(0o755)
        control.write_text(json.dumps({"match": ["merge", "--ff-only"], "exit": 75}))
        self.assertNotEqual(self.land(evidence, review, good=False).returncode, 0)
        self.assertEqual(json.loads(events.read_text().splitlines()[0])["returncode"], 0)
        control.unlink()
        self.assertEqual(json.loads(self.observe(evidence).stdout)["local"], "promoting")
        self.assertFalse((Path(prepared["state"]) / "local.json").exists())
        self.land(evidence, review)
        self.land(evidence, review)
        self.assertEqual(self.head(), candidate)
        self.assertEqual(self.run_command(binary, "-C", self.central, "rev-parse", "HEAD").stdout.strip(), candidate)
        self.assertEqual(count.read_text().splitlines(), [f"{self.base} {candidate} refs/heads/main"])
        self.assertEqual(len(self.attempts(evidence)), 1)

if __name__ == "__main__":
    unittest.main()
