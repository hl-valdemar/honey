import contextlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import verify


class VerificationGuardTest(unittest.TestCase):
    def test_optimized_python_fails_before_allocating_evidence(self):
        for flags, optimization in ((["-O"], ""), (["-OO"], ""), ([], "1"), ([], "2")):
            with self.subTest(flags=flags, optimization=optimization), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                helper = root / ".omp/skills/verify-honey/scripts/verify.py"
                helper.parent.mkdir(parents=True)
                shutil.copyfile(verify.__file__, helper)
                result = subprocess.run(
                    [sys.executable, *flags, str(helper), "execution"],
                    env={**os.environ, "PYTHONOPTIMIZE": optimization},
                    cwd=root, capture_output=True, timeout=5,
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, b"")
                self.assertIn(b"verification requires assertions", result.stderr)
                self.assertFalse((root / "build").exists())

    def test_unexpected_program_output_fails_verification(self):
        for stdout, stderr in ((b"unexpected output\n", b""), (b"", b"unexpected diagnostic\n")):
            with self.subTest(stdout=stdout, stderr=stderr):
                with self.assertRaisesRegex(RuntimeError, "expected empty stdout and stderr"):
                    verify.require_silent(stdout, stderr)


class StartupCleanupTest(unittest.TestCase):
    def test_initial_record_failure_removes_scratch_and_preserves_evidence(self):
        allocate = tempfile.mkdtemp
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            created = {}

            def mkdtemp(*args, **kwargs):
                if kwargs.get("prefix") == "honey-verify-":
                    kwargs["dir"] = root
                    kind = "scratch"
                else:
                    kind = "evidence"
                path = Path(allocate(*args, **kwargs))
                created[kind] = path
                if kind == "evidence":
                    (path / "run.json").mkdir()
                return str(path)

            helper = root / ".omp/skills/verify-honey/scripts/verify.py"
            with patch.object(verify, "__file__", str(helper)), patch.object(verify.tempfile, "mkdtemp", mkdtemp), patch.object(sys, "argv", [str(helper), "execution"]), contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(IsADirectoryError):
                    verify.main()

            self.assertFalse(created["scratch"].exists())
            evidence = created["evidence"]
            self.assertTrue((evidence / "run.json").is_dir())
            self.assertIn("FAIL: IsADirectoryError:", (evidence / "result.txt").read_text())
            self.assertIn(str(created["scratch"]), (evidence / "cleanup.txt").read_text())


if __name__ == "__main__":
    unittest.main()
