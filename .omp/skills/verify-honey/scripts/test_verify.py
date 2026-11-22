import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import verify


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
                    # Exercise a real filesystem error, not a mocked write.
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
