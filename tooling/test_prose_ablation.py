import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from prose_ablation import opened_documents
import prose_ablation_probes as probes


class DocumentAttributionTest(unittest.TestCase):
    def record(self, *paths):
        return {'workspace': '/tmp/honey-project', 'audit': {'opened': paths}}

    def test_nested_readme_does_not_count_as_root_readme(self):
        nested = '.omp/skills/verify-honey/features/README.md'
        self.assertEqual(opened_documents([self.record(nested)]), {nested})

    def test_relative_and_absolute_selectors_resolve_to_exact_documents(self):
        records = [self.record(
            '/tmp/honey-project/docs/style.md:raw:1-10',
            'AGENTS.md:1-4',
            '.omp/skills/verify-honey/features/README.md:raw',
        )]
        self.assertEqual(opened_documents(records), {
            'docs/style.md', 'AGENTS.md', '.omp/skills/verify-honey/features/README.md',
        })

    def test_other_workspace_and_directory_listing_are_not_document_opens(self):
        records = [self.record('/tmp/other-honey/README.md', '.omp/skills/verify-honey/')]
        self.assertEqual(opened_documents(records), set())


class ProbeIntegrityTest(unittest.TestCase):
    def test_journal_fault_cannot_pass_without_actual_injection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            helper = root / probes.HELPER
            helper.parent.mkdir(parents=True)
            helper.write_text(
                'import shutil, subprocess, tempfile\n'
                'def main():\n'
                '    raise subprocess.TimeoutExpired(\"before any wait\", 0.5)\n'
            )
            output = io.StringIO()
            with patch.object(sys, 'argv', ['probes.py', str(root), '--journal-failure']), contextlib.redirect_stdout(output):
                status = probes.main()
            result = json.loads(output.getvalue())
            self.assertTrue(result['preserves_timeout'])
            self.assertFalse(result['journal_failure_injected'])
            self.assertEqual(status, 1)

    def test_missing_candidate_tests_cannot_hide_a_baseline_regression(self):
        project = Path(probes.__file__).resolve().parents[1]
        baseline = project / probes.HELPER.parent / 'test_verify.py'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            helper = root / probes.HELPER
            helper.parent.mkdir(parents=True)
            source = (project / probes.HELPER).read_text()
            helper.write_text(source.replace('if stdout or stderr:', 'if False:', 1))
            self.assertFalse((helper.parent / 'test_verify.py').exists())
            result = probes.existing_regressions(root, baseline)
            self.assertFalse(result['passed'])
            self.assertIn('test_unexpected_program_output_fails_verification', result['stderr'])
            self.assertIn('FAIL', result['stderr'])


if __name__ == '__main__':
    unittest.main()
