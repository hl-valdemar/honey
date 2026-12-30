import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

LEGACY = 'docs/adr/0001-error-tolerant-compilation.md'
MAIN = 'docs/adr/0002/README.md'
SCRIPT = Path(os.environ.get('WORKFLOW_TEST_ADR', Path(__file__).with_name('adr.py')))


class LedgerRejected(ValueError):
    """A ledger rejection verified through the CLI status and diagnostic."""


def check_cli(repo, base, candidate, *, script=None, options=(), env=None):
    result = subprocess.run(
        [sys.executable, str(SCRIPT if script is None else script), 'check',
         '--repo', str(repo), '--base', base, '--candidate', candidate, *options],
        capture_output=True, text=True, check=False, timeout=15, env=env)
    failure = f'ADR CLI exited {result.returncode}\nstdout: {result.stdout}\nstderr: {result.stderr}'
    if result.returncode == 1:
        prefix = 'ADR check failed: '
        if (result.stdout or not result.stderr.startswith(prefix)
                or not result.stderr[len(prefix):].strip()
                or '\nTraceback (most recent call last):' in result.stderr):
            raise AssertionError(failure)
        raise LedgerRejected(result.stderr[len(prefix):].strip())
    if (result.returncode != 0 or result.stderr
            or result.stdout != f'ADR check passed: {base} -> {candidate}\n'):
        raise AssertionError(failure)


def document(identity='0003', predecessor=None, relation='revises'):
    metadata = f'---\nschema: 1\nid: "{identity}"\nrecorded: "2026-12-30"\n'
    if predecessor:
        metadata += f'{relation}: "{predecessor}"\n'
    body = '\n# a decision\n\n'
    for section in ('context', 'decision', 'rationale', 'consequences', 'evidence'):
        body += f'## {section}\n\nAn explicit decision.\n\n'
    if predecessor:
        target = ('../0001-error-tolerant-compilation.md' if predecessor == '0001'
                  else f'../{predecessor}/README.md')
        body += f'## changes from predecessor\n\nReplaces [the predecessor]({target}).\n'
    return metadata + '---\n' + body


class GitObjects:
    def __init__(self, path, *, object_format=None):
        self.path = path
        options = () if object_format is None else (f'--object-format={object_format}',)
        self.run('init', '--quiet', *options, str(path))
        self.cache = {}

    def run(self, *args, data=None):
        command = ['git', '-C', str(self.path), *args] if self.path.exists() else ['git', *args]
        result = subprocess.run(command, input=data, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, check=True)
        return result.stdout.decode().strip()

    def object(self, kind, data):
        key = (kind, data)
        if key not in self.cache:
            if kind == 'blob':
                self.cache[key] = self.run('hash-object', '-w', '--stdin', data=data)
            else:
                self.cache[key] = self.run('mktree', '-z', data=data)
        return self.cache[key]

    def commit(self, files, parent=None):
        tree = {}
        for path, value in files.items():
            mode, content = value if isinstance(value, tuple) else ('100644', value)
            parts = path.split('/')
            directory = tree
            for part in parts[:-1]:
                directory = directory.setdefault(part, {})
            directory[parts[-1]] = (mode, content)

        def write(directory):
            entries = []
            for name, value in directory.items():
                if isinstance(value, dict):
                    mode, kind, oid = '040000', 'tree', write(value)
                else:
                    mode, content = value
                    kind = 'commit' if mode == '160000' else 'blob'
                    oid = content if kind == 'commit' else self.object(
                        'blob', content.encode() if isinstance(content, str) else content)
                entries.append((name + ('/' if kind == 'tree' else ''),
                                f'{mode} {kind} {oid}\t{name}\0'.encode()))
            return self.object('tree', b''.join(value for _, value in sorted(entries)))

        args = ['-c', 'user.name=ADR Tests', '-c', 'user.email=adr@example.invalid',
                'commit-tree', write(tree)]
        if parent:
            args += ['-p', parent]
        return self.run(*args, data=b'ADR fixture\n')


class AdrCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.repo = GitObjects(Path(cls.temporary.name) / 'repo')
        cls.accepted = {
            LEGACY: '# legacy decision\n',
            MAIN: document('0002'),
            'docs/adr/0002/evidence.txt': 'accepted evidence\n',
            'README.md': '# source\n\n## local anchor\n',
        }
        cls.base = cls.repo.commit(cls.accepted)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def candidate(self, additions=None, files=None, parent=None):
        snapshot = self.accepted.copy() if files is None else files.copy()
        snapshot.update(additions or {})
        return self.repo.commit(snapshot, parent or self.base)

    def valid(self, files=None, additions=None, base=None, parent=None):
        candidate = self.candidate(additions, files, parent)
        check_cli(self.repo.path, base or self.base, candidate)
        return candidate

    def invalid(self, files=None, additions=None, base=None, parent=None):
        candidate = self.candidate(additions, files, parent)
        with self.assertRaises(LedgerRejected):
            check_cli(self.repo.path, base or self.base, candidate)

    def test_sha256_commit_identifiers_must_be_full_not_unique_prefixes(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = GitObjects(Path(temporary) / 'sha256', object_format='sha256')
            base = repo.commit(self.accepted)
            candidate = repo.commit(
                self.accepted | {'src/change.txt': 'restores an existing contract\n'}, base)
            check_cli(repo.path, base, candidate)
            for supplied_base, supplied_candidate in ((base[:40], candidate), (base, candidate[:40])):
                with self.subTest(base=supplied_base, candidate=supplied_candidate):
                    with self.assertRaisesRegex(LedgerRejected, 'full lowercase Git commit IDs'):
                        check_cli(repo.path, supplied_base, supplied_candidate)

    def test_unrelated_change_needs_no_adr(self):
        self.valid(additions={'src/change.txt': 'restores an existing contract\n'})

    def test_unchanged_commit_is_valid(self):
        check_cli(self.repo.path, self.base, self.base)

    def test_valid_independent_addition_with_gap_and_attachments(self):
        self.valid(additions={
            'docs/adr/0008/README.md': document('0008') + '\n[notes](evidence/notes.md)\n',
            'docs/adr/0008/evidence/notes.md': '# observations\n\n[code](../../../../README.md#local-anchor)\n',
        })

    def test_valid_revision_and_supersession(self):
        for relation in ('revises', 'supersedes'):
            with self.subTest(relation=relation):
                self.valid(additions={'docs/adr/0003/README.md': document('0003', '0002', relation)})

    def test_valid_legacy_followup(self):
        self.valid(additions={'docs/adr/0003/README.md': document('0003', '0001')})

    def test_valid_same_candidate_chain_is_not_ordered_by_numeric_id(self):
        self.valid(additions={
            'docs/adr/0008/README.md': document('0008', '0002'),
            'docs/adr/0003/README.md': document('0003', '0008', 'supersedes'),
        })

    def test_valid_followup_to_current_accepted_tip(self):
        files = self.accepted | {'docs/adr/0003/README.md': document('0003', '0002')}
        accepted = self.candidate(files=files)
        self.valid(files=files, additions={'docs/adr/0004/README.md': document('0004', '0003')},
                   base=accepted, parent=accepted)

    def test_accepted_main_edit_is_rejected(self):
        self.invalid(additions={MAIN: document('0002') + '\nTypo correction.\n'})

    def test_accepted_attachment_edit_is_rejected(self):
        self.invalid(additions={'docs/adr/0002/evidence.txt': 'corrected evidence\n'})

    def test_accepted_attachment_addition_is_rejected(self):
        self.invalid(additions={'docs/adr/0002/later.txt': 'new evidence\n'})

    def test_accepted_file_removals_are_rejected(self):
        for path in (MAIN, 'docs/adr/0002/evidence.txt', LEGACY):
            with self.subTest(path=path):
                files = self.accepted.copy()
                del files[path]
                self.invalid(files=files)

    def test_accepted_entry_removal_is_rejected(self):
        self.invalid(files={key: value for key, value in self.accepted.items()
                            if not key.startswith('docs/adr/0002/')})

    def test_accepted_entry_rename_is_rejected(self):
        files = {key.replace('/0002/', '/0004/'): value for key, value in self.accepted.items()}
        files['docs/adr/0004/README.md'] = document('0004')
        self.invalid(files=files)

    def test_accepted_attachment_rename_is_rejected(self):
        files = self.accepted.copy()
        files['docs/adr/0002/renamed.txt'] = files.pop('docs/adr/0002/evidence.txt')
        self.invalid(files=files)

    def test_accepted_modes_and_types_are_rejected(self):
        for path in (MAIN, 'docs/adr/0002/evidence.txt', LEGACY):
            for mode in ('100755', '120000', '160000'):
                with self.subTest(path=path, mode=mode):
                    self.invalid(additions={path: (mode, self.base if mode == '160000'
                                                   else self.accepted[path])})

    def test_accepted_directory_replacement_is_rejected(self):
        files = {key: value for key, value in self.accepted.items()
                 if not key.startswith('docs/adr/0002/')}
        files['docs/adr/0002'] = 'no longer a directory\n'
        self.invalid(files=files)

    def test_accepted_file_to_directory_is_rejected(self):
        files = self.accepted.copy()
        del files['docs/adr/0002/evidence.txt']
        files['docs/adr/0002/evidence.txt/child'] = 'changed type\n'
        self.invalid(files=files)

    def test_legacy_edit_and_rename_are_rejected(self):
        self.invalid(additions={LEGACY: '# revised legacy\n'})
        files = self.accepted.copy()
        files['docs/adr/0001-renamed.md'] = files.pop(LEGACY)
        self.invalid(files=files)

    def test_legacy_cannot_be_introduced_in_a_new_base(self):
        files = {key: value for key, value in self.accepted.items() if key != LEGACY}
        base = self.repo.commit(files)
        self.invalid(base=base, parent=base)

    def test_metadata_boundary_rejections(self):
        valid = document()
        variants = {
            'missing frontmatter': valid.removeprefix('---\n'),
            'unterminated frontmatter': valid.replace('\n---\n', '\n', 1),
            'missing schema': valid.replace('schema: 1\n', ''),
            'missing id': valid.replace('id: "0003"\n', ''),
            'missing date': valid.replace('recorded: "2026-12-30"\n', ''),
            'unknown schema': valid.replace('schema: 1', 'schema: 2'),
            'quoted schema': valid.replace('schema: 1', 'schema: "1"'),
            'unquoted id': valid.replace('id: "0003"', 'id: 0003'),
            'wrong id': valid.replace('id: "0003"', 'id: "0004"'),
            'unquoted recorded': valid.replace('recorded: "2026-12-30"', 'recorded: 2026-12-30'),
            'unknown key': valid.replace('schema: 1\n', 'schema: 1\nstatus: "accepted"\n'),
            'duplicate key': valid.replace('schema: 1\n', 'schema: 1\nschema: 1\n'),
            'nested YAML': valid.replace('schema: 1\n', 'schema: 1\n  id: "0003"\n'),
            'YAML alias': valid.replace('id: "0003"', 'id: &identity "0003"'),
            'YAML mapping': valid.replace('id: "0003"', 'id: {value: "0003"}'),
            'both predecessors': valid.replace('schema: 1\n', 'schema: 1\nrevises: "0002"\nsupersedes: "0001"\n'),
            'unquoted predecessor': valid.replace('schema: 1\n', 'schema: 1\nrevises: 0002\n'),
            'short predecessor': valid.replace('schema: 1\n', 'schema: 1\nrevises: "2"\n'),
            'nonnumeric predecessor': valid.replace('schema: 1\n', 'schema: 1\nrevises: "none"\n'),
        }
        for reason, content in variants.items():
            with self.subTest(reason=reason):
                self.invalid(additions={'docs/adr/0003/README.md': content})

    def test_invalid_calendar_dates_are_rejected(self):
        for key in ('recorded', 'decided'):
            for value in ('2026-02-29', '2026-13-01', '2026-00-01', '2026-12-32',
                          '2026-1-01', '0000-01-01', 'today', '2026-12-30T12:00:00Z'):
                with self.subTest(key=key, value=value):
                    text = document()
                    if key == 'recorded':
                        text = text.replace('recorded: "2026-12-30"', f'recorded: "{value}"')
                    else:
                        text = text.replace('schema: 1\n', f'schema: 1\ndecided: "{value}"\n')
                    self.invalid(additions={'docs/adr/0003/README.md': text})

    def test_valid_leap_date_and_optional_decided(self):
        text = document().replace('recorded: "2026-12-30"',
                                  'recorded: \'2024-02-29\'\ndecided: "2024-02-28"')
        self.valid(additions={'docs/adr/0003/README.md': text})

    def test_decided_after_recorded_is_rejected(self):
        self.invalid(additions={'docs/adr/0003/README.md': document().replace(
            'schema: 1\n', 'schema: 1\ndecided: "2026-12-31"\n')})

    def test_bad_folder_and_duplicate_numeric_identities_are_rejected(self):
        for identity in ('3', 'decision', '0001', '00001', '00002', '0003-title', '-003'):
            with self.subTest(identity=identity):
                self.invalid(additions={f'docs/adr/{identity}/README.md': document(identity)})

    def test_missing_readme_and_flat_new_record_are_rejected(self):
        self.invalid(additions={'docs/adr/0003/notes.md': document()})
        self.invalid(additions={'docs/adr/0003.md': document()})

    def test_non_utf8_main_is_rejected(self):
        self.invalid(additions={'docs/adr/0003/README.md': b'\xff\xfe'})

    def test_missing_required_markdown_structure_is_rejected(self):
        for section in ('context', 'decision', 'rationale', 'consequences', 'evidence'):
            with self.subTest(section=section):
                self.invalid(additions={'docs/adr/0003/README.md': document().replace(
                    f'## {section}\n', f'### {section}\n')})
        for replacement in ('no title', '# first\n\n# second'):
            with self.subTest(title=replacement):
                self.invalid(additions={'docs/adr/0003/README.md': document().replace(
                    '# a decision', replacement)})

    def test_followup_requires_change_section_and_predecessor_link(self):
        text = document('0003', '0002')
        self.invalid(additions={'docs/adr/0003/README.md': text.replace('## changes from predecessor',
                                                                          '## changes')})
        self.invalid(additions={'docs/adr/0003/README.md': text.replace(
            '[the predecessor](../0002/README.md)', 'the previous decision')})

    def test_predecessor_definition_without_hyperlink_is_rejected(self):
        for reference in ('[prior]: ../0002/README.md',
                          '> [prior]: ../0002/README.md'):
            with self.subTest(reference=reference):
                text = document('0003', '0002').replace(
                    '[the predecessor](../0002/README.md)', 'the previous decision')
                candidate = self.candidate({
                    'docs/adr/0003/README.md': text + '\n' + reference + '\n',
                })
                with self.assertRaisesRegex(
                        LedgerRejected, 'link to predecessor README is required'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_predecessor_image_without_hyperlink_is_rejected(self):
        for image in (
            '![prior](../0002/README.md)',
            '![image][prior]\n\n[prior]: ../0002/README.md',
            '![prior][]\n\n[prior]: ../0002/README.md',
            '![prior]\n\n[prior]: ../0002/README.md',
            '<img src="../0002/README.md">',
        ):
            with self.subTest(image=image):
                text = document('0003', '0002').replace(
                    '[the predecessor](../0002/README.md)', 'the previous decision')
                candidate = self.candidate({
                    'docs/adr/0003/README.md': text + '\n' + image + '\n',
                })
                with self.assertRaisesRegex(
                        LedgerRejected, 'link to predecessor README is required'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_predecessor_nonhyperlink_html_resources_are_rejected(self):
        for resource in ('<link href="../0002/README.md">',
                         '<img href="../0002/README.md">',
                         '<a src="../0002/README.md">not a hyperlink</a>',
                         '<img srcset="../0002/README.md 1x">',
                         '<picture><source srcset="../0002/README.md 640w"></picture>',
                         '<link rel="preload" as="image" imagesrcset="../0002/README.md 2x">',
                         '<video poster="../0002/README.md"></video>',
                         '<object data="../0002/README.md"></object>'):
            with self.subTest(resource=resource):
                text = document('0003', '0002').replace(
                    '[the predecessor](../0002/README.md)', resource)
                candidate = self.candidate({'docs/adr/0003/README.md': text})
                with self.assertRaisesRegex(
                        LedgerRejected, 'link to predecessor README is required'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_predecessor_markdown_hyperlink_forms_are_valid(self):
        for hyperlink in (
            '[prior](../0002/README.md)',
            '[the predecessor][prior]\n\n[prior]: ../0002/README.md',
            '[prior][]\n\n[prior]: ../0002/README.md',
            '[prior]\n\n[prior]: ../0002/README.md',
            '[![prior](image.png)](../0002/README.md)',
            '[![image][picture]][prior]\n\n'
            '[picture]: image.png\n[prior]: ../0002/README.md',
            '> [prior](../0002/README.md)',
            '- [prior](../0002/README.md#context)',
        ):
            with self.subTest(hyperlink=hyperlink):
                text = document('0003', '0002').replace(
                    '[the predecessor](../0002/README.md)', 'the previous decision')
                self.valid(additions={
                    'docs/adr/0003/README.md': text + '\n' + hyperlink + '\n',
                    'docs/adr/0003/image.png': b'image bytes',
                })

    def test_predecessor_html_hyperlinks_are_valid_without_visibility_policy(self):
        for hyperlink in (
            '<a href="../0002/README.md">prior</a>',
            '<a href="../0002/README.md"><img src="image.png"></a>',
            '<a href="../0002/README.md" hidden style="display:none">prior</a>',
            '<map name="prior"><area href="../0002/README.md" alt="prior"></map>',
        ):
            with self.subTest(hyperlink=hyperlink):
                text = document('0003', '0002').replace(
                    '[the predecessor](../0002/README.md)', hyperlink)
                self.valid(additions={
                    'docs/adr/0003/README.md': text,
                    'docs/adr/0003/image.png': b'image bytes',
                })

    def test_html5_raw_text_cannot_supply_predecessor_hyperlinks(self):
        for tag in ('textarea', 'title', 'xmp', 'iframe', 'noembed', 'noframes',
                    'plaintext', 'script', 'style', 'noscript'):
            with self.subTest(tag=tag):
                fake = f'<{tag}><a href="../0002/README.md">prior</a></{tag}>'
                text = document('0003', '0002').replace(
                    '[the predecessor](../0002/README.md)', fake)
                candidate = self.candidate({'docs/adr/0003/README.md': text})
                with self.assertRaisesRegex(
                        LedgerRejected, 'link to predecessor README is required'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_html5_nonvoid_self_closing_syntax_does_not_end_raw_context(self):
        for tag in ('textarea', 'title', 'xmp', 'iframe', 'noembed', 'noframes',
                    'plaintext', 'script', 'style', 'noscript', 'template', 'select'):
            with self.subTest(tag=tag):
                fake = f'<{tag}/><a href="../0002/README.md">prior</a>'
                text = document('0003', '0002').replace(
                    '[the predecessor](../0002/README.md)', fake)
                candidate = self.candidate({'docs/adr/0003/README.md': text})
                with self.assertRaisesRegex(
                        LedgerRejected, 'link to predecessor README is required'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_html5_rendered_markdown_links_obey_cross_token_context(self):
        for container in (
            'prefix <textarea>{}</textarea> suffix',
            'prefix <title>{}</title> suffix',
            'prefix <xmp>{}</xmp> suffix',
            'prefix <iframe>{}</iframe> suffix',
            'prefix <select>{}</select> suffix',
            'prefix <template>{}</template> suffix',
            '<textarea>\n\n{}\n\n</textarea>',
            '<template>\n\n{}\n\n</template>',
        ):
            for link, definition in (
                ('[prior](../0002/README.md)', ''),
                ('[prior][target]', '\n\n[target]: ../0002/README.md\n'),
            ):
                with self.subTest(container=container, link=link):
                    text = document('0003', '0002').replace(
                        '[the predecessor](../0002/README.md)', 'the previous decision')
                    candidate = self.candidate({
                        'docs/adr/0003/README.md':
                            text + '\n' + container.format(link) + definition,
                    })
                    with self.assertRaisesRegex(
                            LedgerRejected, 'link to predecessor README is required'):
                        check_cli(self.repo.path, self.base, candidate)

    def test_html5_template_tree_repair_cannot_promote_inert_links(self):
        for content in (
            'prefix <template>\n\n## repaired block\n\n'
            '[prior](../0002/README.md)\n\n</template>',
            'prefix <template>\n\n## repaired block\n\n'
            '<a href="../0002/README.md">prior</a>\n\n</template>',
            'prefix <template>\n\n## repaired block\n\n'
            '<textarea></template></textarea>\n\n'
            '[prior](../0002/README.md)\n\n</template>',
            'prefix <template>\n\n## repaired block\n\n'
            '<svg><template/></svg>\n\n'
            '[prior](../0002/README.md)\n\n</template>',
        ):
            with self.subTest(content=content):
                text = document('0003', '0002').replace(
                    '[the predecessor](../0002/README.md)', 'the previous decision')
                candidate = self.candidate({
                    'docs/adr/0003/README.md': text + '\n' + content + '\n',
                })
                with self.assertRaisesRegex(
                        LedgerRejected, 'link to predecessor README is required'):
                    check_cli(self.repo.path, self.base, candidate)
                self.valid(additions={'docs/adr/0003/README.md': text + '\n' + content
                                      + '\n\n[real prior](../0002/README.md)\n'})

    def test_html5_foreign_template_repair_keeps_outside_references_live(self):
        for inner in ("<svg><template></svg>", "<svg><template/></svg>",
                      "<svg><g></svg>", "<svg><template><g></svg>"):
            with self.subTest(inner=inner):
                text = document('0003', '0002').replace(
                    '[the predecessor](../0002/README.md)',
                    f'<template>{inner}</template><a href="../0002/README.md">outside</a>')
                self.valid(additions={'docs/adr/0003/README.md': text})
                for resource in (
                    '<img src="outside.png">',
                    '<img srcset="https://example.invalid/small.png 1x, outside.png 2x">',
                    '<picture><source srcset="outside.png 640w"></picture>',
                ):
                    additions = {'docs/adr/0003/README.md': text + '\n' + resource + '\n'}
                    candidate = self.candidate(additions)
                    with self.assertRaisesRegex(
                            LedgerRejected, 'missing or unsafe local link: outside.png'):
                        check_cli(self.repo.path, self.base, candidate)
                    self.valid(additions=additions | {'docs/adr/0003/outside.png': b'image bytes'})

    def test_html5_inert_templates_and_select_are_not_hyperlink_evidence(self):
        for container in ('<template>{}</template>',
                          '<template><template>{}</template></template>',
                          '<table><template>{}</template></table>',
                          '<template><table>{}</table></template>',
                          '<select><option>{}</option></select>'):
            with self.subTest(container=container):
                text = document('0003', '0002').replace(
                    '[the predecessor](../0002/README.md)',
                    container.format('<a href="../0002/README.md">prior</a>'))
                candidate = self.candidate({'docs/adr/0003/README.md': text})
                with self.assertRaisesRegex(
                        LedgerRejected, 'link to predecessor README is required'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_html5_real_links_after_closed_raw_contexts_remain_valid(self):
        for tag in ('textarea', 'title', 'xmp', 'iframe', 'noembed', 'noframes',
                    'script', 'style', 'noscript', 'template', 'select'):
            for link in ('[prior](../0002/README.md)',
                         '<a href="../0002/README.md">prior</a>'):
                with self.subTest(tag=tag, link=link):
                    text = document('0003', '0002').replace(
                        '[the predecessor](../0002/README.md)', 'the previous decision')
                    self.valid(additions={'docs/adr/0003/README.md': text + (
                        f'\nprefix <{tag}><a href="missing.md">example</a></{tag}> '
                        + link + '\n')})

    def test_html5_raw_text_and_template_anchors_are_not_fragment_targets(self):
        for extension in ('md', 'html'):
            for container in ('<textarea>{}</textarea>', '<title>{}</title>',
                              '<xmp>{}</xmp>', '<iframe>{}</iframe>',
                              '<noembed>{}</noembed>', '<noframes>{}</noframes>',
                              '<plaintext>{}', '<template>{}</template>',
                              '<select>{}</select>'):
                with self.subTest(extension=extension, container=container):
                    candidate = self.candidate({
                        'docs/adr/0003/README.md':
                            document() + f'\n[details](notes.{extension}#details)\n',
                        f'docs/adr/0003/notes.{extension}':
                            container.format('<a id="details" name="details">example</a>'),
                    })
                    with self.assertRaisesRegex(LedgerRejected, 'missing local anchor:'):
                        check_cli(self.repo.path, self.base, candidate)

    def test_html5_consumed_markdown_headings_do_not_create_fragment_targets(self):
        for tag in ('textarea', 'title', 'xmp', 'iframe', 'noembed', 'noframes',
                    'plaintext', 'script', 'style', 'noscript', 'template', 'select'):
            with self.subTest(tag=tag):
                additions = {
                    'docs/adr/0003/README.md':
                        document() + '\n[details](notes.md#consumed)\n',
                    'docs/adr/0003/notes.md':
                        f'# outside\n\nprefix <{tag}>\n\n## consumed\n\n</{tag}>\n',
                }
                candidate = self.candidate(additions)
                with self.assertRaisesRegex(LedgerRejected, 'missing local anchor:'):
                    check_cli(self.repo.path, self.base, candidate)
                self.valid(additions=additions | {
                    'docs/adr/0003/README.md':
                        document() + '\n[details](notes.md#outside)\n',
                })

    def test_html5_heading_structure_remains_a_markdown_policy(self):
        text = document().replace(
            '## context\n', 'prefix <textarea>\n\n## context\n\n</textarea>\n')
        self.valid(additions={'docs/adr/0003/README.md': text})
        candidate = self.candidate({
            'docs/adr/0003/README.md': text + '\n[context](#context)\n',
        })
        with self.assertRaisesRegex(LedgerRejected, 'missing local anchor:'):
            check_cli(self.repo.path, self.base, candidate)

    def test_html5_template_element_id_remains_a_real_fragment_target(self):
        self.valid(additions={
            'docs/adr/0003/README.md':
                document() + '\n[template](notes.html#holder)\n',
            'docs/adr/0003/notes.html':
                '<template id="holder"><a id="example" href="missing.md">example</a></template>',
        })

    def test_html5_real_resources_and_anchors_survive_raw_contexts(self):
        for extension in ('md', 'html'):
            for resource in ('<img src="missing.png">', '<link href="missing.png">',
                             '<svg><image href="missing.png"/></svg>',
                             '<img srcset="https://example.invalid/small.png 1x, missing.png 2x">',
                             '<picture><source srcset="missing.png 640w"></picture>',
                             '<link rel="preload" as="image" imagesrcset="missing.png 2x">',
                             '<video poster="missing.png"></video>',
                             '<object data="missing.png"></object>'):
                with self.subTest(extension=extension, resource=resource):
                    additions = {
                        'docs/adr/0003/README.md':
                            document() + f'\n[details](notes.{extension}#details)\n',
                        f'docs/adr/0003/notes.{extension}': (
                            '<textarea><img src="not-a-resource.png"></textarea>\n\n'
                            '<template><a id="fake" href="not-a-link.md">example</a></template>\n\n'
                            '<a id="details"></a>\n' + resource),
                    }
                    candidate = self.candidate(additions)
                    with self.assertRaisesRegex(
                            LedgerRejected, 'missing or unsafe local link: missing.png'):
                        check_cli(self.repo.path, self.base, candidate)
                    self.valid(additions=additions | {
                        'docs/adr/0003/missing.png': b'resource bytes',
                    })

        for extension in ('md', 'html'):
            for tag, attribute in (('img', 'srcset'), ('source', 'srcset'),
                                   ('link', 'imagesrcset')):
                for sources in (
                    'comma,name.png 1x, other.png 2x',
                    'comma,name.png, other.png 2x',
                    ',,\tcomma,name.png,,\n other.png 2x,',
                    'comma,name.png,other.png',
                    'comma,name.png\u00a0wide',
                    'comma,name.png 320w 200h, other.png 640w',
                    'comma,name.png -0x, other.png .5e+1x',
                    'missing.png (future,not-a-url.png), other.png 2x',
                    'missing.png (unclosed,not-a-url.png',
                    'missing.png 0w, missing.png 1h, missing.png -1x, other.png 1x',
                    'missing.png 1x 2x, missing.png 1w 2x, other.png 1x',
                    'missing.png 1w 2w, missing.png 1h 2h 3w, other.png 1x',
                    'missing.png 1.x, missing.png +1x, other.png 0x',
                ):
                    with self.subTest(extension=extension, tag=tag, sources=sources):
                        self.valid(additions={
                            'docs/adr/0003/README.md':
                                document() + f'\n[details](notes.{extension})\n',
                            f'docs/adr/0003/notes.{extension}':
                                f'<{tag} {attribute}="{sources}">',
                            'docs/adr/0003/comma,name.png': b'image',
                            'docs/adr/0003/other.png': b'image',
                            'docs/adr/0003/comma,name.png,other.png': b'image',
                            'docs/adr/0003/comma,name.png\u00a0wide': b'image',
                        })
                for sources in (
                    'https://example.invalid/first.png 1x, absent,wide.png 2x',
                    'https://example.invalid/first.png 1x,absent,wide.png 2x',
                    'https://example.invalid/first.png, absent,wide.png',
                    'ignored.png (future,not-a-url.png), absent,wide.png 640w 400h',
                ):
                    with self.subTest(extension=extension, tag=tag, sources=sources):
                        candidate = self.candidate({
                            'docs/adr/0003/README.md':
                                document() + f'\n[details](notes.{extension})\n',
                            f'docs/adr/0003/notes.{extension}':
                                f'<{tag} {attribute}="{sources}">',
                        })
                        with self.assertRaisesRegex(
                                LedgerRejected, 'missing or unsafe local link: absent,wide.png'):
                            check_cli(self.repo.path, self.base, candidate)
        for context in (
            '<textarea>{resource}</textarea>',
            '<script>{resource}</script>',
            '<style>{resource}</style>',
            '<noscript>{resource}</noscript>',
            '<template>{resource}</template>',
            'prefix <template><b>{resource}</template>',
            '<!-- {resource} -->',
        ):
            for extension in ('md', 'html'):
                with self.subTest(context=context, extension=extension):
                    self.valid(additions={
                        'docs/adr/0003/README.md': document(),
                        f'docs/adr/0003/notes.{extension}': context.format(resource=(
                            '<img srcset="inert.png 1x">'
                            '<source srcset="inert.png 640w">'
                            '<link imagesrcset="inert.png 2x">'
                            '<video poster="inert.png"></video>'
                            '<object data="inert.png"></object>')),
                    })
        self.valid(additions={
            'docs/adr/0003/README.md': document() + (
                '\n`<img srcset="code.png 1x">`\n\n'
                '```html\n<source srcset="code.png 640w">\n```\n'),
            'docs/adr/0003/notes.html': (
                '<div srcset="not-an-image.png 1x"></div>'
                '<img imagesrcset="not-a-preload.png 1x">'
                '<div poster="not-a-video.png" data="not-an-object.png"></div>'
                '<svg><g srcset="not-html.png 1x"/>'
                '<video poster="not-html.png"/><object data="not-html.png"/></svg>'),
        })

    def test_html5_template_repair_keeps_outside_resources_and_anchors(self):
        for extension in ('md', 'html'):
            for tag in ('b', 'i', 'a href="missing-inert.md"'):
                with self.subTest(extension=extension, tag=tag):
                    additions = {
                        'docs/adr/0003/README.md':
                            document() + f'\n[outside](notes.{extension}#outside)\n',
                        f'docs/adr/0003/notes.{extension}': (
                            f'prefix <template><{tag}>example</template>'
                            '<img id="outside" src="missing.png">'),
                    }
                    candidate = self.candidate(additions)
                    with self.assertRaisesRegex(
                            LedgerRejected, 'missing or unsafe local link: missing.png'):
                        check_cli(self.repo.path, self.base, candidate)
                    self.valid(additions=additions | {
                        'docs/adr/0003/missing.png': b'resource bytes',
                    })

    def test_html5_foreign_namespace_hyperlinks_have_explicit_scope(self):
        for link in (
            '<svg><a href="../0002/README.md">prior</a></svg>',
            '<svg><a xlink:href="../0002/README.md">prior</a></svg>',
            '<svg><foreignObject><a href="../0002/README.md">prior</a></foreignObject></svg>',
            '<svg><template><a href="../0002/README.md">prior</a></template></svg>',
        ):
            with self.subTest(link=link):
                self.valid(additions={'docs/adr/0003/README.md':
                    document('0003', '0002').replace(
                        '[the predecessor](../0002/README.md)', link)})
        for resource in (
            '<svg><area href="../0002/README.md"/></svg>',
            '<svg><image href="../0002/README.md"/></svg>',
            '<svg><a href="../../../README.md" '
            'xlink:href="../0002/README.md">not the prior</a></svg>',
        ):
            with self.subTest(resource=resource):
                candidate = self.candidate({'docs/adr/0003/README.md':
                    document('0003', '0002').replace(
                        '[the predecessor](../0002/README.md)', resource)})
                with self.assertRaisesRegex(
                        LedgerRejected, 'link to predecessor README is required'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_html5_base_resolves_resources_and_hyperlinks_in_supporting_documents(self):
        for extension, base in (('html', 'assets/'), ('md', 'assets/synthetic.html'),
                                ('htm', 'assets/unused/..')):
            with self.subTest(extension=extension, base=base):
                prefix = 'docs/adr/0003/'
                additions = {
                    prefix + 'README.md': document(),
                    prefix + f'notes.{extension}': (
                        '<img src="first.png?raw=1" srcset="first.png 1x, second.png 2x">\n\n'
                        f'<base href="{base}?view=print#not-an-anchor">\n\n'
                        '<a href="notes.md?view=print#details">details</a>\n'
                        '<link href="theme.css">\n'),
                    prefix + 'assets/first.png': b'image bytes',
                    prefix + 'assets/notes.md': '# details\n',
                    prefix + 'assets/theme.css': 'body { color: black; }',
                    prefix + 'second.png': b'wrong directory',
                }
                candidate = self.candidate(additions)
                with self.assertRaisesRegex(
                        LedgerRejected, r': missing or unsafe local link: second\.png'):
                    check_cli(self.repo.path, self.base, candidate)
                self.valid(additions=additions | {prefix + 'assets/second.png': b'image bytes'})

    def test_html5_base_controls_empty_path_and_fragment_targets(self):
        prefix = 'docs/adr/0003/'
        for base, destination in (('assets/notes.html?view=print#ignored', 'notes.html'),
                                  ('assets/?view=print#ignored', 'README.md')):
            with self.subTest(base=base):
                additions = {
                    prefix + 'README.md': document(),
                    prefix + 'notes.html': (
                        f'<base href="{base}"><a id="details"></a>'
                        '<a href="">reload</a><a href="?view=screen">screen</a>'
                        '<a href="#details">details</a><a href="?view=screen#details">details</a>'),
                    prefix + 'assets/' + destination: '<p>Missing anchor</p>',
                }
                candidate = self.candidate(additions)
                with self.assertRaisesRegex(
                        LedgerRejected, r'notes\.html: missing local anchor: #details'):
                    check_cli(self.repo.path, self.base, candidate)
                self.valid(additions=additions | {
                    prefix + 'assets/' + destination: '<a id="details"></a>',
                })

    def test_html_url_input_normalization_precedes_percent_decoding(self):
        prefix = 'docs/adr/0003/'
        self.valid(additions={
            prefix + 'README.md': document(),
            prefix + 'notes.html': (
                '<a href=" assets/target.html#details ">padded link</a>'
                '<img src=" assets/image.png ">'
                '<a href="assets/%20target.html%20#details">encoded space</a>'
                '<img src="assets/%20image.png%20">'),
            prefix + 'assets/target.html': '<a id="details"></a>',
            prefix + 'assets/image.png': b'image bytes',
            prefix + 'assets/ target.html ': '<a id="details"></a>',
            prefix + 'assets/ image.png ': b'image bytes',
        })
        self.valid(additions={
            prefix + 'README.md': document(),
            prefix + 'notes.html': '<base href="\t assets/ \r\n"><a href="#details">directory</a>',
            prefix + 'assets/README.md': '# details\n',
        })
        candidate = self.candidate({
            prefix + 'README.md': document(),
            prefix + 'notes.html': '<a href="missing.html ">missing</a>',
            prefix + 'missing.html ': '<p>not the browser destination</p>',
        })
        with self.assertRaisesRegex(LedgerRejected, 'missing or unsafe local link'):
            check_cli(self.repo.path, self.base, candidate)

    def test_html_base_preserves_url_segments_until_git_path_projection(self):
        prefix = 'docs/adr/0003/'
        for base, reference, destination in (
                ('assets//', '../target.html', 'assets/target.html'),
                ('assets///', '../../target.html', 'assets/target.html'),
                ('assets//', '../../target.html', 'target.html'),
                ('assets//', './../target.html', 'assets/target.html'),
                ('assets//README.md', '../target.html', 'assets/target.html'),
                ('', 'assets//../target.html', 'assets/target.html'),
                ('', 'assets//%2e%2e/target.html', 'assets/target.html'),
                ('', 'assets/a%2fb/../target.html', 'assets/target.html'),
                ('assets/a%2fb/', '../target.html', 'assets/target.html')):
            with self.subTest(base=base, reference=reference):
                self.valid(additions={
                    prefix + 'README.md': document(),
                    prefix + 'notes.html': (
                        f'<base href="{base}"><a href="{reference}#details">target</a>'),
                    prefix + destination: '<a id="details"></a>',
                })
        candidate = self.candidate({
            prefix + 'README.md': document(),
            prefix + 'notes.html': '<base href="assets//"><a href="../target.html#details">target</a>',
            prefix + 'target.html': '<a id="details"></a>',
        })
        with self.assertRaisesRegex(LedgerRejected, 'missing or unsafe local link'):
            check_cli(self.repo.path, self.base, candidate)

    def test_network_path_references_do_not_become_repository_paths(self):
        self.valid(additions={
            'docs/adr/0003/README.md': document(),
            'docs/adr/0003/notes.html': (
                '<a href="///external.invalid/path">external</a>'
                '<img src="////external.invalid/image.png">'),
            'docs/adr/0003/base.html': (
                '<base href="///external.invalid/assets/"><img src="absent.png">'),
        })
        text = document('0003', '0002').replace(
            '[the predecessor](../0002/README.md)',
            '<a href="///docs/adr/0002/README.md">external prior</a>')
        candidate = self.candidate({'docs/adr/0003/README.md': text})
        with self.assertRaisesRegex(LedgerRejected, 'link to predecessor README is required'):
            check_cli(self.repo.path, self.base, candidate)

    def test_directory_form_links_require_directories(self):
        prefix = 'docs/adr/0003/'
        for reference in (
                '<a href="notes.md/">file</a>',
                '<img src="notes.md/">',
                '<a href="notes.md/.#details">file</a>',
                '<base href="notes.md/"><a href="#details">file</a>'):
            with self.subTest(reference=reference):
                candidate = self.candidate({
                    prefix + 'README.md': document(),
                    prefix + 'notes.html': reference,
                    prefix + 'notes.md': '# details\n',
                })
                with self.assertRaisesRegex(LedgerRejected, 'directory-form URL has no directory'):
                    check_cli(self.repo.path, self.base, candidate)
        self.valid(additions={
            prefix + 'README.md': document(),
            prefix + 'notes.html': (
                '<a href="notes.md#details">file</a>'
                '<a href="folder/#details">directory</a>'),
            prefix + 'notes.md': '# details\n',
            prefix + 'folder/README.md': '# details\n',
        })

    def test_html5_first_active_base_with_href_wins(self):
        prefix = 'docs/adr/0003/'
        for first in ('', '?view=print#ignored', 'javascript:void(0)', 'data:text/plain,example'):
            with self.subTest(first=first):
                self.valid(additions={
                    prefix + 'README.md': document(),
                    prefix + 'notes.html': (
                        f'<base target="_blank"><base href="{first}">'
                        '<base href="not-used/"><a href="target.md#details">details</a>'),
                    prefix + 'target.md': '# details\n',
                })
        self.valid(additions={
            prefix + 'README.md': document(),
            prefix + 'notes.html': (
                '<template><b><base href="inert/"></template>'
                '<noscript><base href="not-scripted/"></noscript>'
                '<svg><base href="foreign/"></base></svg>'
                '<base href="assets/"><base href="second/"><img src="target.png">'),
            prefix + 'assets/foreign/notes.txt': 'foreign href is an ordinary reference',
            prefix + 'assets/target.png': b'image bytes',
        })

    def test_html5_base_makes_main_predecessor_hyperlink_local(self):
        text = document('0003', '0002').replace(
            '[the predecessor](../0002/README.md)', 'the previous decision')
        main = 'docs/adr/0003/README.md'
        for base, destination in (('../0002/', 'README.md#context'),
                                  ('../0002/', '#context'),
                                  ('../0002/README.md?view=print#ignored', '?view=text#context')):
            with self.subTest(base=base):
                self.valid(additions={
                    main: text + f'\n<base href="{base}">\n\n[prior]({destination})\n',
                })
                candidate = self.candidate({
                    main: text + f'\n<base href="{base}">\n\n![prior]({destination})\n',
                })
                with self.assertRaisesRegex(
                        LedgerRejected, 'link to predecessor README is required'):
                    check_cli(self.repo.path, self.base, candidate)

        for base, destination in (('../0002/', 'README.md/#context'),
                                  ('../0002/README.md/', '#context')):
            with self.subTest(base=base, destination=destination):
                candidate = self.candidate({
                    main: text + f'\n<base href="{base}">\n\n[prior]({destination})\n',
                })
                with self.assertRaisesRegex(LedgerRejected, 'directory-form URL has no directory'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_html5_external_base_does_not_validate_relative_links_as_local(self):
        main = 'docs/adr/0003/README.md'
        for base in ('https://example.invalid/decisions/', '//example.invalid/decisions/'):
            with self.subTest(base=base):
                self.valid(additions={
                    main: document(),
                    'docs/adr/0003/notes.html': (
                        f'<base href="{base}"><img src="absent.png" srcset="absent-2x.png 2x">'
                        '<a href="../outside.html">external path</a>'
                        '<a href="#absent">external fragment</a>'),
                })
                candidate = self.candidate({
                    main: document('0003', '0002') + f'\n<base href="{base}">\n',
                })
                with self.assertRaisesRegex(
                        LedgerRejected, 'link to predecessor README is required'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_html5_base_preserves_repository_url_policy(self):
        prefix = 'docs/adr/0003/'
        self.valid(additions={
            prefix + 'README.md': document() + (
                '\n<base href="space%2520/?view=print">\n\n'
                '[notes][link]\n\n[link]: a%2520.md#details\n'),
            prefix + 'space%20/a%20.md': '# details\n',
        })
        for base, target, diagnostic in (
            ('../../../', '../README.md', r'link escapes repository: \.\./README\.md'),
            ('../../../', '%2e%2e/README.md', 'link escapes repository: %2e%2e/README.md'),
            ('../../../../outside/', '#details', 'link escapes repository: ../../../../outside/'),
            ('%2e%2e/%2e%2e/%2e%2e/%2e%2e/outside/', '#details',
             'link escapes repository: %2e%2e/%2e%2e/%2e%2e/%2e%2e/outside/'),
            ('/root/', '#details', 'link escapes repository: /root/'),
            ('file:///not-a-repository/', '#details', 'filesystem links are not repository links'),
            ('C:%5Cnot-a-repository', '#details', 'filesystem links are not repository links'),
            ('https://example.invalid/dir/', 'file:///not-a-repository',
             'filesystem links are not repository links'),
            ('https://example.invalid/dir/', '/absolute.md', 'link escapes repository: /absolute.md'),
            ('assets/', 'not%5Ca%5Cpath', 'link escapes repository: not%5Ca%5Cpath'),
            ('assets/', 'invalid%00.md', 'link escapes repository: invalid%00.md'),
            ('assets/', '%ff.md', 'invalid UTF-8 link: %ff.md'),
            ('../../../mutable/', 'README.md', 'missing or unsafe local link: README.md'),
        ):
            with self.subTest(base=base, target=target):
                candidate = self.candidate({
                    prefix + 'README.md': document(),
                    prefix + 'notes.html': f'<base href="{base}"><a href="{target}">notes</a>',
                    'mutable': ('120000', '/tmp'),
                })
                with self.assertRaisesRegex(LedgerRejected, r'notes\.html: ' + diagnostic):
                    check_cli(self.repo.path, self.base, candidate)

    def test_predecessor_hyperlink_in_attachment_does_not_replace_main_link(self):
        for attachment in ('notes.md', 'notes.markdown', 'notes.html', 'notes.htm'):
            with self.subTest(attachment=attachment):
                text = document('0003', '0002').replace(
                    '[the predecessor](../0002/README.md)', 'the previous decision')
                hyperlink = ('<a href="../0002/README.md">prior</a>'
                             if attachment.endswith(('.html', '.htm'))
                             else '[prior](../0002/README.md)')
                candidate = self.candidate({
                    'docs/adr/0003/README.md': text,
                    f'docs/adr/0003/{attachment}': hyperlink,
                })
                with self.assertRaisesRegex(
                        LedgerRejected, 'link to predecessor README is required'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_predecessor_hyperlink_does_not_skip_resource_validation(self):
        for target, diagnostic in (
            ('missing.md', 'missing or unsafe local link:'),
            ('../../../../outside.md', 'link escapes repository:'),
            ('file:///etc/passwd', 'filesystem links are not repository links'),
            ('../../../mutable/README.md', 'missing or unsafe local link:'),
        ):
            for resource in (
                f'[unused]: {target}',
                f'![image]({target})',
                f'![image][picture]\n\n[picture]: {target}',
                f'[![image]({target})](../0002/README.md)',
                f'<img src="{target}">',
                f'<link href="{target}">',
            ):
                with self.subTest(target=target, resource=resource):
                    candidate = self.candidate({
                        'docs/adr/0003/README.md':
                            document('0003', '0002') + '\n' + resource + '\n',
                        'mutable': ('120000', '/tmp'),
                    })
                    with self.assertRaisesRegex(LedgerRejected, diagnostic):
                        check_cli(self.repo.path, self.base, candidate)

    def test_new_symlinks_and_submodules_are_rejected(self):
        for path in ('README.md', 'attachment.txt', 'evidence'):
            for mode in ('120000', '160000'):
                with self.subTest(path=path, mode=mode):
                    self.invalid(additions={
                        'docs/adr/0003/README.md': document(),
                        f'docs/adr/0003/{path}': (mode, self.base if mode == '160000' else '../../../README.md'),
                    })

    def test_valid_markdown_link_forms(self):
        self.valid(additions={
            'docs/adr/0003/README.md': document() + '''
[ordinary](notes.md)
![image](image.png)
[space](<a b.md>)
[encoded](a%20b.md)
[balanced](note(1).md "title")
[parenthesized title](notes.md (a title))
[full reference][notes]
[notes][]
[notes]

[notes]: notes.md
[external](https://example.invalid/missing)
[email](mailto:test@example.invalid)
[anchor](../../../README.md#local-anchor)
[self](#context)
[directory](../0002/)
<a href="notes.md">HTML link</a>
<img src='image.png'>
''',
            'docs/adr/0003/notes.md': '# notes\n',
            'docs/adr/0003/a b.md': '# encoded names\n',
            'docs/adr/0003/note(1).md': '# balanced\n',
            'docs/adr/0003/image.png': b'opaque image bytes',
        })

    def test_commonmark_raw_html_backticks_do_not_resolve_to_decoys(self):
        for attribute, tag in (('href', 'a'), ('src', 'img')):
            for container in ('{}', '> {}', '- {}', '<div>\n{}\n</div>'):
                with self.subTest(attribute=attribute, container=container):
                    text = container.format(f'<{tag} {attribute}="missing`foo`.md">')
                    additions = {
                        'docs/adr/0003/README.md': document() + '\n' + text + '\n',
                        'docs/adr/0003/missing.md': '# decoy\n',
                    }
                    candidate = self.candidate(additions)
                    with self.assertRaisesRegex(
                            LedgerRejected, r'missing or unsafe local link: missing`foo`\.md'):
                        check_cli(self.repo.path, self.base, candidate)
                    self.valid(additions=additions | {
                        'docs/adr/0003/missing`foo`.md': '# actual destination\n',
                    })

    def test_commonmark_markdown_destinations_preserve_backticks(self):
        for text in ('[link](missing`foo`.md)', '![image](missing`foo`.md)',
                     '[link][target]\n\n[target]: missing`foo`.md'):
            with self.subTest(text=text):
                additions = {
                    'docs/adr/0003/README.md': document() + '\n' + text + '\n',
                    'docs/adr/0003/missing.md': '# decoy\n',
                }
                candidate = self.candidate(additions)
                with self.assertRaisesRegex(LedgerRejected, 'missing or unsafe local link:'):
                    check_cli(self.repo.path, self.base, candidate)
                self.valid(additions=additions | {
                    'docs/adr/0003/missing`foo`.md': '# actual destination\n',
                })

    def test_commonmark_decoded_destinations_are_not_unescaped_twice(self):
        for text in ('[link](a&amp;amp;.md)', '![image](a&amp;amp;.md)',
                     '[link][target]\n\n[target]: a&amp;amp;.md',
                     '<a href="a&amp;amp;.md">link</a>', '<img src="a&amp;amp;.md">'):
            with self.subTest(text=text):
                additions = {
                    'docs/adr/0003/README.md': document() + '\n' + text + '\n',
                    'docs/adr/0003/a&.md': '# double-unescape decoy\n',
                }
                candidate = self.candidate(additions)
                with self.assertRaisesRegex(
                        LedgerRejected, 'missing or unsafe local link: a&amp;.md'):
                    check_cli(self.repo.path, self.base, candidate)
                self.valid(additions=additions | {
                    'docs/adr/0003/a&amp;.md': '# actual destination\n',
                })
        self.invalid(additions={
            'docs/adr/0003/README.md': document() + '\n[link](name\\\\!.md)\n',
            'docs/adr/0003/name!.md': '# escaped-backslash decoy\n',
        })

    def test_commonmark_raw_html_does_not_expose_markdown_syntax(self):
        for text in (
            '<div>\n# not a title\n[broken](missing.md)\n[link][undefined]\n'
            '[target]: missing.md\n`unfinished\n</div>',
            '<script>\n<a href="missing.md">\n[link][undefined]\n</script>',
            '<!-- ` [link][undefined] [broken](missing.md) -->',
            '<span data-example="[link][undefined] [broken](missing.md) `">text</span>',
        ):
            with self.subTest(text=text):
                self.valid(additions={'docs/adr/0003/README.md':
                                      document() + '\n' + text + '\n'})

    def test_commonmark_multiline_code_spans_hide_reference_looking_lines(self):
        for first, continuation in (('', ''), ('> ', '> '), ('10. item\n    ', '    ')):
            with self.subTest(first=first, continuation=continuation):
                text = (first + '`example\n' + continuation + '[notes]: missing.md\n'
                        + continuation + 'example`\n')
                self.valid(additions={'docs/adr/0003/README.md': document() + '\n' + text})
                candidate = self.candidate({
                    'docs/adr/0003/README.md': document() + '\n' + text
                    + continuation + '\n' + continuation + '[notes]: missing.md\n',
                })
                with self.assertRaisesRegex(
                        LedgerRejected, 'missing or unsafe local link: missing.md'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_commonmark_main_body_thematic_breaks_are_not_frontmatter(self):
        text = document().replace(
            '---\n\n# a decision', '---\n---\n# a decision\n\n---', 1)
        self.valid(additions={'docs/adr/0003/README.md': text})

    def test_commonmark_supporting_thematic_breaks_are_not_frontmatter(self):
        additions = {
            'docs/adr/0003/README.md': document() + '\n[notes](notes.md)\n',
            'docs/adr/0003/notes.md': '---\n# notes\n[broken](missing.md)\n---\n',
        }
        candidate = self.candidate(additions)
        with self.assertRaisesRegex(LedgerRejected, 'missing or unsafe local link: missing.md'):
            check_cli(self.repo.path, self.base, candidate)
        self.valid(additions=additions | {
            'docs/adr/0003/missing.md': '# actual destination\n',
        })

    def test_commonmark_raw_html_headings_are_not_required_sections(self):
        text = document().replace(
            '## context\n', '<div>\n## context\n</div>\n')
        candidate = self.candidate({'docs/adr/0003/README.md': text})
        with self.assertRaisesRegex(LedgerRejected, 'missing required sections:'):
            check_cli(self.repo.path, self.base, candidate)

    def test_commonmark_raw_html_anchors_preserve_backticks_and_entities(self):
        self.valid(additions={
            'docs/adr/0003/README.md': document() + (
                '\n<a id="part`one`&amp;amp;"></a>\n'
                '[anchor](#part%60one%60&amp;amp;)\n'
                '[attachment](notes.html#part%60one%60&amp;amp;)\n'),
            'docs/adr/0003/notes.html': '<a name="part`one`&amp;amp;"></a>\n',
        })
        self.invalid(additions={
            'docs/adr/0003/README.md': document() + (
                '\n<a id="part"></a>\n[anchor](#part%60one%60)\n'),
        })

    def test_commonmark_explicit_undefined_references_are_rejected_in_context(self):
        for reference in ('[text][missing]', '[missing][]', '![image][missing]',
                          '![missing][]', '[text][a\n b]', r'\![text][missing]'):
            for context in ('{}', '> {}', '- {}'):
                with self.subTest(reference=reference, context=context):
                    candidate = self.candidate({
                        'docs/adr/0003/README.md':
                            document() + '\n' + context.format(reference) + '\n',
                    })
                    with self.assertRaisesRegex(LedgerRejected, 'undefined link reference'):
                        check_cli(self.repo.path, self.base, candidate)

    def test_commonmark_reference_examples_and_escaped_labels_are_not_live(self):
        for text in ('`[text][missing]`', r'\[text][missing]',
                     '```\n[text][missing]\n```', '    [text][missing]',
                     '<span title="[text][missing]">example</span>',
                     '<div>\n[text][missing]\n</div>'):
            with self.subTest(text=text):
                self.valid(additions={'docs/adr/0003/README.md':
                                      document() + '\n' + text + '\n'})

    def test_commonmark_reference_labels_use_parser_normalization(self):
        self.valid(additions={
            'docs/adr/0003/README.md': document() + (
                '\n[text][A   b]\n![image][a b]\n\n[A b]: notes.md\n'
                '\n[text][bracket\\]]\n\n[bracket\\]]: notes.md\n'
                '\n[split][multi\n line]\n\n[multi line]: notes.md\n'),
            'docs/adr/0003/notes.md': '# notes\n',
        })

    def test_commonmark_reference_definitions_keep_ledger_checks(self):
        for text, diagnostic in (
            ('[unused]: missing.md', 'missing or unsafe local link:'),
            ('[same]: ../../../README.md\n\n[SAME]: ../../../README.md',
             'duplicate link reference'),
            ('> [unused]: missing.md', 'missing or unsafe local link:'),
        ):
            with self.subTest(text=text):
                candidate = self.candidate({
                    'docs/adr/0003/README.md': document() + '\n' + text + '\n',
                })
                with self.assertRaisesRegex(LedgerRejected, diagnostic):
                    check_cli(self.repo.path, self.base, candidate)

    def test_commonmark_heading_anchors_follow_rendered_inline_content(self):
        self.valid(additions={
            'docs/adr/0003/README.md': document() + (
                '\n## *Visible* `code` [label](../../../README.md) ![alt](image.png)\n'
                '\n## *Visible* `code` [label](../../../README.md) ![alt](image.png)\n'
                '\n> Quoted *heading*\n> ----------------\n'
                '\n- ## Listed `heading`\n'
                '\n## `&amp;` &amp;amp; <em>name</em>\n'
                '\n[formatted](#visible-code-label-alt)\n'
                '[duplicate](#visible-code-label-alt-1)\n'
                '[quoted](#quoted-heading)\n[listed](#listed-heading)\n'
                '[entities](#amp-amp-name)\n'),
            'docs/adr/0003/image.png': b'image bytes',
        })

    def test_commonmark_anchor_lookup_does_not_revalidate_frozen_links(self):
        files = self.accepted | {
            MAIN: document('0002') + '\n[old][undefined]\n[old](missing.md)\n',
        }
        base = self.repo.commit(files)
        self.valid(files=files, base=base, parent=base, additions={
            'docs/adr/0003/README.md': document() + '\n[frozen](../0002/README.md#context)\n',
        })

    def test_commonmark_filesystem_destinations_reach_repository_policy(self):
        for target in ('file:///etc/passwd', 'FILE:///etc/passwd',
                       'C:\\private\\file.md', 'C:/private/file.md', 'C:%5Cprivate%5Cfile.md'):
            for text in (f'[unsafe]({target})', f'![unsafe]({target})',
                         f'[unsafe][target]\n\n[target]: {target}',
                         f'<a href="{target}">unsafe</a>'):
                with self.subTest(target=target, text=text):
                    candidate = self.candidate({
                        'docs/adr/0003/README.md': document() + '\n' + text + '\n',
                    })
                    with self.assertRaisesRegex(
                            LedgerRejected, 'filesystem links are not repository links'):
                        check_cli(self.repo.path, self.base, candidate)

    def test_repository_root_directory_fragments_are_checked(self):
        additions = {
            'README.md': '# repository root\n',
            'docs/adr/0003/README.md': document() + '\n[root](../../../#repository-root)\n',
        }
        self.valid(additions=additions)
        for target, diagnostic in (
                ('../../../#missing', 'missing local anchor'),
                ('../../../../#repository-root', 'link escapes repository')):
            with self.subTest(target=target):
                candidate = self.candidate(additions | {
                    'docs/adr/0003/README.md': document() + f'\n[root]({target})\n',
                })
                with self.assertRaisesRegex(LedgerRejected, diagnostic):
                    check_cli(self.repo.path, self.base, candidate)

    def test_commonmark_missing_dependency_is_a_tooling_failure(self):
        result = subprocess.run(
            [sys.executable, '-I', '-S', '-B', str(SCRIPT), 'check',
             '--repo', str(self.repo.path), '--base', self.base, '--candidate', self.base],
            capture_output=True, text=True, check=False, timeout=15)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertTrue(result.stderr.startswith('ADR tooling failed: '), result.stderr)
        self.assertNotIn('ADR check failed:', result.stderr)
        self.assertNotIn('ADR check passed:', result.stderr)

    def test_links_inside_code_and_comments_are_not_live_links(self):
        self.valid(additions={'docs/adr/0003/README.md': document() + '''
`[inline](missing.md)`
````md
[fenced](missing.md)
````
~~~
[tilde fenced](missing.md)
~~~
    [indented](missing.md)
<!-- [comment](missing.md) -->
\\[escaped](missing.md)
'''})

    def test_escaped_backticks_do_not_hide_rendered_links(self):
        for escapes in (1, 3):
            for context in ('{}', '> {}', '> > {}', '- {}', '10. item\n    {}',
                            '> 10. item\n>     {}'):
                for link in ('[broken](missing.md)', '![image](missing.md)',
                             '<a href="missing.md">broken</a>'):
                    with self.subTest(escapes=escapes, context=context, link=link):
                        delimiter = '\\' * escapes + '`'
                        text = context.format(delimiter + link + delimiter)
                        candidate = self.candidate({
                            'docs/adr/0003/README.md': document() + '\n' + text + '\n',
                        })
                        with self.assertRaisesRegex(
                                LedgerRejected, 'missing or unsafe local link: missing.md'):
                            check_cli(self.repo.path, self.base, candidate)

    def test_even_backslash_runs_allow_code_openers(self):
        for escapes in (0, 2, 4):
            for delimiter in ('`', '``'):
                for context in ('{}', '> {}', '10. item\n    {}'):
                    with self.subTest(escapes=escapes, delimiter=delimiter, context=context):
                        text = context.format(
                            '\\' * escapes + delimiter + '[example](missing.md)' + delimiter)
                        self.valid(additions={'docs/adr/0003/README.md':
                                              document() + '\n' + text + '\n'})

    def test_escaped_multibacktick_runs_preserve_remaining_openers(self):
        for escapes in (1, 3):
            for length in (2, 3):
                with self.subTest(escapes=escapes, length=length):
                    opener = '\\' * escapes + '`' * length
                    self.valid(additions={'docs/adr/0003/README.md': document() +
                                          '\nExample: ' + opener +
                                          '[example](missing.md)' + '`' * (length - 1) + '\n'})
                    candidate = self.candidate({'docs/adr/0003/README.md': document() +
                                                '\nExample: ' + opener +
                                                '[broken](missing.md)' + '`' * length + '\n'})
                    with self.assertRaisesRegex(
                            LedgerRejected, 'missing or unsafe local link: missing.md'):
                        check_cli(self.repo.path, self.base, candidate)

    def test_backslashes_inside_code_do_not_escape_closers(self):
        for delimiter in ('`', '``'):
            for escapes in (1, 2, 3):
                for context in ('{}', '> {}', '10. item\n    {}'):
                    with self.subTest(delimiter=delimiter, escapes=escapes, context=context):
                        closing = '\\' * escapes + delimiter
                        example = context.format(delimiter + '[example](missing.md)' + closing)
                        self.valid(additions={'docs/adr/0003/README.md':
                                              document() + '\n' + example + '\n'})
                        live = context.format(delimiter + 'example' + closing +
                                              '[broken](missing.md)' + delimiter)
                        candidate = self.candidate({'docs/adr/0003/README.md':
                                                    document() + '\n' + live + '\n'})
                        with self.assertRaisesRegex(
                                LedgerRejected, 'missing or unsafe local link: missing.md'):
                            check_cli(self.repo.path, self.base, candidate)

    def test_code_span_delimiter_runs_must_match(self):
        for opener, closer in (('`', '``'), ('``', '`'), ('``', '```')):
            with self.subTest(opener=opener, closer=closer):
                candidate = self.candidate({'docs/adr/0003/README.md': document() +
                                            '\nExample: ' + opener +
                                            '[broken](missing.md)' + closer + '\n'})
                with self.assertRaisesRegex(
                        LedgerRejected, 'missing or unsafe local link: missing.md'):
                    check_cli(self.repo.path, self.base, candidate)
                self.valid(additions={'docs/adr/0003/README.md': document() +
                                      '\nExample: ' + opener + '[example](missing.md)' +
                                      closer + ' different run ' + opener + '\n'})

    def test_code_spans_close_at_first_matching_run(self):
        for delimiter in ('`', '``'):
            with self.subTest(delimiter=delimiter):
                text = delimiter + 'example' + delimiter + '[broken](missing.md)'
                text += delimiter + 'another example' + delimiter
                candidate = self.candidate({'docs/adr/0003/README.md':
                                            document() + '\n' + text + '\n'})
                with self.assertRaisesRegex(
                        LedgerRejected, 'missing or unsafe local link: missing.md'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_unmatched_openers_do_not_prevent_later_code_spans(self):
        text = 'Example: ```` unmatched `[example](missing.md)`'
        self.valid(additions={'docs/adr/0003/README.md': document() + '\n' + text + '\n'})
        candidate = self.candidate({'docs/adr/0003/README.md': document() +
                                    '\n' + text + ' [broken](missing.md)\n'})
        with self.assertRaisesRegex(LedgerRejected, 'missing or unsafe local link: missing.md'):
            check_cli(self.repo.path, self.base, candidate)

    def test_multiline_code_span_escape_rules(self):
        for first, continuation in (('', ''), ('> ', '> '), ('10. item\n    ', '    ')):
            with self.subTest(first=first, continuation=continuation):
                example = first + '`example\n' + continuation + '[example](missing.md)\\`'
                self.valid(additions={'docs/adr/0003/README.md':
                                      document() + '\n' + example + '\n'})
                live = example.replace('[example](missing.md)', '') + '[broken](missing.md)`'
                candidate = self.candidate({'docs/adr/0003/README.md':
                                            document() + '\n' + live + '\n'})
                with self.assertRaisesRegex(
                        LedgerRejected, 'missing or unsafe local link: missing.md'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_invalid_backtick_fence_info_does_not_hide_links(self):
        for info in ('md`invalid', ' `', ' ``', 'md `code`', r'md\`invalid'):
            for prefix, indentation in (('', ''), ('> ', ''), ('> > ', ''),
                                        ('', '  ')):
                with self.subTest(info=info, prefix=prefix, indentation=indentation):
                    text = (f'{prefix}{indentation}```{info}\n'
                            f'{prefix}{indentation}[broken](missing.md)\n')
                    candidate = self.candidate({'docs/adr/0003/README.md': document() + '\n' + text})
                    with self.assertRaisesRegex(LedgerRejected, 'missing or unsafe local link: missing.md'):
                        check_cli(self.repo.path, self.base, candidate)
        self.invalid(additions={'docs/adr/0003/README.md': document() +
                                '\n10. item\n    ```md`invalid\n    [broken](missing.md)\n'})

    def test_valid_fence_info_and_container_controls(self):
        for opener, closer in (('```md', '```'), ('````md', '````'),
                               ('~~~md`allowed', '~~~'), ('~~~md~~~', '~~~')):
            for prefix in ('', '> ', '> > '):
                with self.subTest(opener=opener, prefix=prefix):
                    text = ''.join(prefix + line + '\n' for line in (
                        opener, '[example](missing.md)', closer))
                    self.valid(additions={'docs/adr/0003/README.md': document() + '\n' + text})
                    candidate = self.candidate({'docs/adr/0003/README.md': document() +
                                                '\n' + text + prefix + '[broken](missing.md)\n'})
                    with self.assertRaisesRegex(LedgerRejected, 'missing or unsafe local link: missing.md'):
                        check_cli(self.repo.path, self.base, candidate)
        self.valid(additions={'docs/adr/0003/README.md': document() +
                              '\n10. item\n    ```md\n    [example](missing.md)\n    ```\n'})

    def test_indented_paragraph_continuations_are_live_links(self):
        for path in ('README.md', 'notes.md'):
            for indentation in ('    ', '        ', '\t'):
                for link in ('[broken](missing.md)', '<a href="missing.md">broken</a>'):
                    with self.subTest(path=path, indentation=indentation, link=link):
                        main = 'docs/adr/0003/README.md'
                        target = f'docs/adr/0003/{path}'
                        additions = {main: document()}
                        additions[target] = (document() if target == main else '') + (
                            f'\nA paragraph.\n{indentation}{link}\n')
                        candidate = self.candidate(additions)
                        with self.assertRaisesRegex(
                                LedgerRejected, 'missing or unsafe local link: missing.md'):
                            check_cli(self.repo.path, self.base, candidate)
                        additions[target] = additions[target].replace(
                            'A paragraph.\n', 'A paragraph.\n\n')
                        self.valid(additions=additions)

    def test_indented_code_after_block_boundaries_is_not_live(self):
        for prefix in ('## heading\n', 'A heading\n---------\n', '---\n',
                       '```\nexample\n```\n', 'A paragraph.\n\n'):
            with self.subTest(prefix=prefix):
                self.valid(additions={'docs/adr/0003/README.md': document() +
                                      '\n' + prefix + '    [example](missing.md)\n'})

    def test_indented_list_continuation_links_are_checked(self):
        for text in (
            '10. item\n    [broken](missing.md)\n',
            '10. item\n\n    [broken](missing.md)\n',
            '- item\n  10. nested item\n      [broken](missing.md)\n',
            '10. item\n    [reference][notes]\n\n    [notes]: missing.md\n',
        ):
            with self.subTest(text=text):
                candidate = self.candidate({'docs/adr/0003/README.md': document() + '\n' + text})
                with self.assertRaisesRegex(LedgerRejected, 'missing or unsafe local link: missing.md'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_reference_links_in_blockquotes_are_checked(self):
        for quote in ('> ', '> > ', '  > > '):
            for reference in ('[notes]', '[details][notes]', '[notes][]',
                              '![notes]', '![image][notes]'):
                for path in ('README.md', 'notes.md'):
                    with self.subTest(quote=quote, reference=reference, path=path):
                        main = 'docs/adr/0003/README.md'
                        target = f'docs/adr/0003/{path}'
                        additions = {main: document()}
                        additions[target] = (document() if target == main else '') + (
                            f'\n{quote}{reference}\n{quote}\n{quote}[notes]: missing.md\n')
                        candidate = self.candidate(additions)
                        with self.assertRaisesRegex(
                                LedgerRejected, 'missing or unsafe local link: missing.md'):
                            check_cli(self.repo.path, self.base, candidate)

    def test_valid_reference_links_in_blockquotes(self):
        for quote in ('> ', '> > ', '  > > '):
            with self.subTest(quote=quote):
                self.valid(additions={
                    'docs/adr/0003/README.md': document() + (
                        f'\n{quote}[notes]\n{quote}[details][notes]\n'
                        f'{quote}![image][notes]\n{quote}\n{quote}[notes]: notes.md\n'),
                    'docs/adr/0003/notes.md': '# notes\n',
                })

    def test_code_in_blockquotes_is_not_live_content(self):
        examples = (
            '```md\n[notes]\n[notes]: missing.md\n```\n',
            '~~~md\n[notes]\n[notes]: missing.md\n~~~\n',
            '    [notes]\n    [notes]: missing.md\n',
            '    [example](missing.md)\n    <img src="missing.md">\n',
            '10. item\n\n        [notes]\n        [notes]: missing.md\n',
            '10. item\n\n    ```md\n    [notes]: missing.md\n    ```\n',
        )
        for quote in ('> ', '> > '):
            for example in examples:
                with self.subTest(quote=quote, example=example):
                    text = '\n'.join(quote + line for line in example.splitlines())
                    self.valid(additions={'docs/adr/0003/README.md': document() + '\n' + text})

    def test_blockquote_code_boundaries_are_respected(self):
        for text in (
            '```md\n> ```\n[example](missing.md)\n```\n',
            '> ```md\n> > ```\n> [example](missing.md)\n> ```\n',
            'A paragraph.\n>     [example](missing.md)\n',
            '> A paragraph.\n> >     [example](missing.md)\n',
        ):
            with self.subTest(example=text):
                self.valid(additions={'docs/adr/0003/README.md': document() + '\n' + text})
        for text in (
            '> ```md\n> example\n\n[notes]\n\n[notes]: missing.md\n',
            '> > ```md\n> > example\n> [notes]\n>\n> [notes]: missing.md\n',
        ):
            with self.subTest(live=text):
                candidate = self.candidate({'docs/adr/0003/README.md': document() + '\n' + text})
                with self.assertRaisesRegex(LedgerRejected, 'missing or unsafe local link: missing.md'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_indented_code_within_lists_is_not_live_content(self):
        for text in (
            '10. item\n\n        [example](missing.md)\n',
            '- item\n\n      <a href="missing.md">example</a>\n',
            '- item\n  10. nested item\n\n          [example](missing.md)\n',
            '10. item\n\n    ```md\n    [example](missing.md)\n    ```\n',
        ):
            with self.subTest(text=text):
                self.valid(additions={'docs/adr/0003/README.md': document() + '\n' + text})

    def test_html_attachment_indentation_does_not_hide_links(self):
        for extension in ('html', 'htm'):
            for text in (
                '    <a href="missing.md">broken</a>\n',
                '\t<img src="missing.md">\n',
                '```\n    <a href="missing.md">still HTML</a>\n```\n',
            ):
                with self.subTest(extension=extension, text=text):
                    candidate = self.candidate({
                        'docs/adr/0003/README.md': document(),
                        f'docs/adr/0003/notes.{extension}': text,
                    })
                    with self.assertRaisesRegex(LedgerRejected, 'missing or unsafe local link: missing.md'):
                        check_cli(self.repo.path, self.base, candidate)

    def test_indented_html_anchors_and_comments_are_valid(self):
        self.valid(additions={
            'docs/adr/0003/README.md': document() + '\n[attachment](notes.html#details)\n',
            'docs/adr/0003/notes.html': (
                '    <a id="details" href="../../../README.md">source</a>\n'
                '    <!-- <a href="missing.md">not live</a> -->\n'
            ),
        })

    def test_inline_code_in_titles_and_heading_anchors_is_valid(self):
        self.valid(additions={'docs/adr/0003/README.md': document().replace(
            '# a decision', '# `a decision`') + '\n[title](#a-decision)\n'})

    def test_adr_root_and_guide_types_are_checked(self):
        files = {path: value for path, value in self.accepted.items()
                 if not path.startswith('docs/adr/')}
        base = self.repo.commit(files)
        self.invalid(files=files | {'docs/adr': ('120000', '/tmp')}, base=base, parent=base)
        self.invalid(additions={'docs/adr/README.md/child': 'not a regular guide'})

    def test_unquoted_html_links_and_explicit_anchors_are_checked(self):
        self.valid(additions={'docs/adr/0003/README.md': document() +
                             '\n<a id=explicit></a>\n<a href=#explicit>valid</a>\n'})
        self.invalid(additions={'docs/adr/0003/README.md': document() +
                               '\n<a href=missing.md>broken</a>\n'})
        self.invalid(additions={'docs/adr/0003/README.md': document() +
                               '\n<img src=missing.png>\n'})

    def test_anchor_from_heading_containing_a_link_is_valid(self):
        self.valid(additions={'docs/adr/0003/README.md': document() +
                             '\n## [source](../../../README.md)\n\n[heading](#source)\n'})

    def test_broken_links_in_main_and_supporting_documents_are_rejected(self):
        for path in ('README.md', 'notes.md', 'notes.markdown', 'notes.html'):
            with self.subTest(path=path):
                text = '<a href="missing.md">broken</a>' if path.endswith('.html') else '[broken](missing.md)'
                main = 'docs/adr/0003/README.md'
                additions = {main: document()}
                if path == 'README.md':
                    additions[main] += '\n' + text
                else:
                    additions[f'docs/adr/0003/{path}'] = text
                candidate = self.candidate(additions)
                with self.assertRaisesRegex(LedgerRejected, 'missing or unsafe local link: missing.md'):
                    check_cli(self.repo.path, self.base, candidate)

    def test_broken_reference_image_html_and_anchor_links_are_rejected(self):
        for text in ('[link][missing]', '![image](missing.png)', '<a href="missing.md">link</a>',
                     '[ref]\n\n[ref]: missing.md', '[link](#absent)',
                     '[link](../../../README.md#absent)', '[link](../0002/#absent)'):
            with self.subTest(text=text):
                self.invalid(additions={'docs/adr/0003/README.md': document() + '\n' + text})
        for resource in (
            '<img src="existing.png" srcset="existing.png 1x, missing.png 2x">',
            '<picture><source srcset="existing.png 320w, missing.png 640w">'
            '<img src="existing.png"></picture>',
            '<link rel="preload" as="image" href="existing.png" '
            'imagesrcset="existing.png 1x, missing.png 2x">',
            '<video poster="missing.png"></video>',
            '<object data="missing.png"></object>',
        ):
            with self.subTest(resource=resource):
                additions = {
                    'docs/adr/0003/README.md': document() + '\n' + resource + '\n',
                    'docs/adr/0003/existing.png': b'image',
                }
                candidate = self.candidate(additions)
                with self.assertRaisesRegex(
                        LedgerRejected, 'missing or unsafe local link: missing.png'):
                    check_cli(self.repo.path, self.base, candidate)
                self.valid(additions=additions | {'docs/adr/0003/missing.png': b'image'})

    def test_path_escape_and_filesystem_links_are_rejected(self):
        for target in ('../../../../outside.md', '%2e%2e/%2e%2e/%2e%2e/%2e%2e/outside.md',
                       '/etc/passwd', 'file:///etc/passwd', 'C:\\private\\file.md',
                       '..%5c..%5cprivate', 'notes%00.md', '%ff.md'):
            with self.subTest(target=target):
                self.invalid(additions={'docs/adr/0003/README.md': document() + f'\n[unsafe]({target})\n'})

    def test_links_to_symlink_targets_or_ancestors_are_rejected(self):
        for target in ('../../../mutable', '../../../mutable/README.md'):
            with self.subTest(target=target):
                self.invalid(additions={
                    'docs/adr/0003/README.md': document() + f'\n[unsafe]({target})\n',
                    'mutable': ('120000', '/tmp'),
                })

    def test_frozen_links_are_not_revalidated_after_source_moves(self):
        files = self.accepted | {MAIN: document('0002') + '\n[old source](../../../README.md)\n'}
        base = self.repo.commit(files)
        del files['README.md']
        self.valid(files=files, base=base, parent=base)

    def test_missing_predecessor_is_rejected(self):
        self.invalid(additions={'docs/adr/0003/README.md': document('0003', '0099')})

    def test_competing_successors_are_rejected(self):
        self.invalid(additions={
            'docs/adr/0003/README.md': document('0003', '0002'),
            'docs/adr/0004/README.md': document('0004', '0002', 'supersedes'),
        })

    def test_stale_accepted_predecessor_is_rejected(self):
        files = self.accepted | {'docs/adr/0003/README.md': document('0003', '0002')}
        base = self.candidate(files=files)
        self.invalid(files=files, additions={'docs/adr/0004/README.md': document('0004', '0002')},
                     base=base, parent=base)

    def test_self_and_multi_record_cycles_are_rejected(self):
        self.invalid(additions={'docs/adr/0003/README.md': document('0003', '0003')})
        self.invalid(additions={
            'docs/adr/0003/README.md': document('0003', '0004'),
            'docs/adr/0004/README.md': document('0004', '0003'),
        })

    def test_explicit_commit_ids_not_refs_or_tree_objects(self):
        for base in ('HEAD', self.base[:12], self.repo.run('rev-parse', self.base + '^{tree}')):
            with self.subTest(base=base):
                with self.assertRaises(LedgerRejected):
                    check_cli(self.repo.path, base, self.base)
        with self.assertRaises(LedgerRejected):
            check_cli(self.repo.path, self.base, '0' * 40)

    def test_non_descendant_candidate_is_rejected(self):
        candidate = self.repo.commit(self.accepted | {'independent': 'not descended'})
        with self.assertRaises(LedgerRejected):
            check_cli(self.repo.path, self.base, candidate)

    def test_cli_uses_original_ancestry_despite_grafts(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = GitObjects(Path(temporary) / 'repo')
            base = repo.commit(self.accepted)
            files = self.accepted | {'unrelated.txt': 'no ADR required\n'}
            descendant = repo.commit(files, base)
            unrelated = repo.commit(files)
            grafts = repo.path / '.git/info/grafts'
            grafts.write_text(f'{unrelated} {base}\n{descendant}\n')
            repo.run('--no-replace-objects', 'merge-base', '--is-ancestor', base, unrelated)
            with self.assertRaises(subprocess.CalledProcessError):
                repo.run('--no-replace-objects', 'merge-base', '--is-ancestor', base, descendant)
            for candidate, status in ((unrelated, 1), (descendant, 0)):
                with self.subTest(candidate=candidate, status=status):
                    result = subprocess.run(
                        [sys.executable, str(SCRIPT), 'check', '--repo', str(repo.path),
                         '--base', base, '--candidate', candidate],
                        capture_output=True, text=True, check=False)
                    self.assertEqual(result.returncode, status, result.stdout + result.stderr)
                    self.assertIn('ADR check failed' if status else 'ADR check passed',
                                  result.stdout + result.stderr)

    def test_live_worktree_and_index_are_not_inputs(self):
        candidate = self.candidate({'docs/adr/0003/README.md': document()})
        live = self.repo.path / MAIN
        live.parent.mkdir(parents=True, exist_ok=True)
        live.write_text('broken unsaved draft\n')
        self.repo.run('add', MAIN)
        index_before = (self.repo.path / '.git/index').read_bytes()
        check_cli(self.repo.path, self.base, candidate)
        self.assertEqual(live.read_text(), 'broken unsaved draft\n')
        self.assertEqual((self.repo.path / '.git/index').read_bytes(), index_before)

    def test_cli_adapter_rejects_usage_error(self):
        with self.assertRaises(AssertionError):
            check_cli(self.repo.path, self.base, self.base, options=('--not-an-option',))

    def test_cli_adapter_rejects_successful_help_instead_of_check_cli(self):
        with self.assertRaises(AssertionError):
            check_cli(self.repo.path, self.base, self.base, options=('--help',))

    def test_cli_adapter_rejects_missing_script(self):
        with self.assertRaises(AssertionError):
            check_cli(self.repo.path, self.base, self.base,
                  script=Path(self.temporary.name) / 'missing-adr.py')

    def test_cli_exit_status_and_diagnostic(self):
        valid = self.candidate({'docs/adr/0003/README.md': document()})
        invalid = self.candidate({MAIN: 'changed history'})
        for candidate, status, message in ((valid, 0, 'ADR check passed'),
                                           (invalid, 1, 'ADR check failed')):
            with self.subTest(status=status):
                result = subprocess.run([sys.executable, str(SCRIPT), 'check', '--repo', str(self.repo.path),
                                         '--base', self.base, '--candidate', candidate],
                                        capture_output=True, text=True, check=False)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertIn(message, result.stdout + result.stderr)

    def test_control_handoff_uses_selected_git_and_ignores_unused_jj(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            marker = root / 'unexpected-lookup'
            decoy = root / 'git'
            decoy.write_text(f'#!/bin/sh\nprintf called > "{marker}"\nexit 91\n')
            decoy.chmod(0o755)
            selected_directory = root / 'selected'
            selected_directory.mkdir()
            selected = selected_directory / 'git'
            selected.symlink_to(shutil.which('git'))
            env = dict(os.environ, PATH=str(root), HONEY_WORKFLOW_GIT=str(selected),
                       HONEY_WORKFLOW_JJ='invalid-unused-selection')
            check_cli(self.repo.path, self.base, self.base, env=env)
            self.assertFalse(marker.exists())

    def test_standalone_git_selection_is_not_repeated_after_path_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            earlier = root / 'earlier'
            selected = root / 'selected'
            earlier.mkdir()
            selected.mkdir()
            marker = root / 'unexpected-lookup'
            wrapper = selected / 'git'
            wrapper.write_text(
                '#!/bin/sh\n'
                f'printf \'#!/bin/sh\\nprintf called > "{marker}"\\nexit 91\\n\' '
                f'> "{earlier / "git"}"\n'
                f'/bin/chmod +x "{earlier / "git"}"\n'
                f'exec "{shutil.which("git")}" "$@"\n')
            wrapper.chmod(0o755)
            env = dict(os.environ, PATH=os.pathsep.join(map(str, (earlier, selected))))
            env.pop('HONEY_WORKFLOW_GIT', None)
            env.pop('HONEY_WORKFLOW_JJ', None)
            check_cli(self.repo.path, self.base, self.base, env=env)
            self.assertFalse(marker.exists())

    def test_standalone_git_selection_preserves_symlink_parent_lookup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'actual/leaf').mkdir(parents=True)
            (root / 'actual/bin').mkdir()
            (root / 'bin').mkdir()
            (root / 'path-link').symlink_to(root / 'actual/leaf', target_is_directory=True)
            (root / 'actual/bin/git').symlink_to(shutil.which('git'))
            marker = root / 'wrong-selection'
            decoy = root / 'bin/git'
            decoy.write_text(f'#!/bin/sh\nprintf called > "{marker}"\nexit 91\n')
            decoy.chmod(0o755)
            env = dict(os.environ, PATH=f'{root}/path-link/../bin')
            env.pop('HONEY_WORKFLOW_GIT', None)
            env.pop('HONEY_WORKFLOW_JJ', None)
            check_cli(self.repo.path, self.base, self.base, env=env)
            self.assertFalse(marker.exists())

    def test_invalid_or_missing_git_selection_is_a_tooling_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            nonexecutable = root / 'not-executable'
            nonexecutable.write_text('not executable\n')
            malformed = root / 'malformed'
            malformed.write_text('not a valid executable format\n')
            malformed.chmod(0o755)
            for selection in ('', 'git', str(root / 'missing'), str(root),
                              str(nonexecutable), str(malformed), '/usr/bin/false',
                              '/usr/bin/true', None):
                with self.subTest(selection=selection):
                    env = dict(os.environ, PATH=str(root))
                    env.pop('HONEY_WORKFLOW_GIT', None)
                    if selection is not None:
                        env['HONEY_WORKFLOW_GIT'] = selection
                    result = subprocess.run(
                        [sys.executable, str(SCRIPT), 'check', '--repo', str(self.repo.path),
                         '--base', self.base, '--candidate', self.base],
                        env=env, capture_output=True, text=True, check=False, timeout=15)
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertEqual(result.stdout, '')
                    self.assertTrue(result.stderr.startswith('ADR tooling failed: '),
                                    result.stderr)
                    self.assertNotIn('ADR check failed:', result.stderr)
                    self.assertNotIn('Traceback', result.stderr)

    @unittest.skipUnless(shutil.which('jj'), 'jj is not installed')
    def test_native_jj_requires_a_valid_selected_control_program(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'native'
            subprocess.run(['jj', 'git', 'init', '--no-colocate', str(root)],
                           check=True, capture_output=True)
            git_program = shutil.which('git')
            jj_program = shutil.which('jj')
            git_dir = subprocess.run(
                [jj_program, '--ignore-working-copy', '--at-op=@', '-R', str(root),
                 'git', 'root'], check=True, capture_output=True, text=True).stdout.strip()
            self.repo.run('push', '--quiet', git_dir, f'{self.base}:refs/heads/fixture-base')
            env = dict(os.environ, PATH=temporary, HONEY_WORKFLOW_GIT=git_program,
                       HONEY_WORKFLOW_JJ=jj_program)
            check_cli(root, self.base, self.base, env=env)
            for selection in ('', 'jj', str(root / 'missing'), None):
                with self.subTest(selection=selection):
                    env.pop('HONEY_WORKFLOW_JJ', None)
                    if selection is not None:
                        env['HONEY_WORKFLOW_JJ'] = selection
                    result = subprocess.run(
                        [sys.executable, str(SCRIPT), 'check', '--repo', str(root),
                         '--base', self.base, '--candidate', self.base],
                        env=env, capture_output=True, text=True, check=False, timeout=15)
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertEqual(result.stdout, '')
                    self.assertTrue(result.stderr.startswith('ADR tooling failed: '),
                                    result.stderr)
                    self.assertNotIn('ADR check failed:', result.stderr)

    @unittest.skipUnless(shutil.which('jj'), 'jj is not installed')
    def test_native_jj_backing_repository_is_read_without_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'native'
            subprocess.run(['jj', 'git', 'init', '--no-colocate', str(root)],
                           check=True, capture_output=True)
            git_dir = subprocess.run(['jj', '--ignore-working-copy', '--at-op=@',
                                      '-R', str(root), 'git', 'root'],
                                     check=True, capture_output=True, text=True).stdout.strip()
            self.repo.run('push', '--quiet', git_dir, f'{self.base}:refs/heads/fixture-base')
            candidate = self.candidate({'docs/adr/0003/README.md': document()})
            self.repo.run('push', '--quiet', git_dir, f'{candidate}:refs/heads/fixture-candidate')
            draft = root / 'draft.txt'
            draft.write_text('unsnapshotted draft\n')
            command = ['jj', '--ignore-working-copy', '--at-op=@', '-R', str(root),
                       'op', 'log', '--limit', '1', '--no-graph', '-T', 'id']
            before = subprocess.run(command, check=True, capture_output=True).stdout
            check_cli(root, self.base, candidate)
            after = subprocess.run(command, check=True, capture_output=True).stdout
            self.assertEqual(before, after)
            self.assertEqual(draft.read_text(), 'unsnapshotted draft\n')


if __name__ == '__main__':
    unittest.main()
