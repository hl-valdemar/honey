"""Validate an append-only ADR ledger between two immutable Git commits."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import unicodedata
from urllib.parse import unquote, urlsplit

try:
    import html5lib
    from html5lib.constants import namespaces, tokenTypes
    from markdown_it import MarkdownIt
    from markdown_it.common.utils import normalizeReference
except ImportError:
    print('ADR tooling failed: install tooling/requirements.txt with this Python interpreter',
          file=sys.stderr)
    raise SystemExit(2)


_ROOT = 'docs/adr'
_LEGACY = f'{_ROOT}/0001-error-tolerant-compilation.md'
_ID = re.compile(r'[0-9]{4,}\Z')
_SHA = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})\Z')
_SECTIONS = {'context', 'decision', 'rationale', 'consequences', 'evidence'}


class ValidationError(ValueError):
    """The selected commits do not satisfy the ADR ledger contract."""


class ToolingError(RuntimeError):
    """A required control program could not be selected or executed."""


def _control_program(name):
    selected = os.environ.get(f'HONEY_WORKFLOW_{name.upper()}')
    if selected is None:
        selected = shutil.which(name)
        if selected is not None:
            selected = os.path.join(os.getcwd(), selected)
    if (not selected or not Path(selected).is_absolute()
            or not Path(selected).is_file() or not os.access(selected, os.X_OK)):
        raise ToolingError(f'{name}: select an absolute executable control program')
    # Preserve the invocation path: resolving a symlink can change tool semantics.
    return selected


@dataclass(frozen=True)
class _Object:
    mode: str
    kind: str
    oid: str


@dataclass(frozen=True)
class _Record:
    identity: str
    path: str
    predecessor: str | None


class _Repository:
    def __init__(self, root):
        root = Path(root).resolve()
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith('GIT_')}
        self.env['GIT_GRAFT_FILE'] = os.devnull
        self.git_program = _control_program('git')
        if (root / '.jj').is_dir():
            command = [_control_program('jj'), '--ignore-working-copy', '--at-op=@',
                       '--repository', str(root), 'git', 'root']
        else:
            command = [self.git_program, '-C', str(root), 'rev-parse', '--absolute-git-dir']
        try:
            self.directory = self._run(command).decode().strip()
        except (ValidationError, UnicodeError) as error:
            raise ToolingError(str(error)) from error
        if not Path(self.directory).is_absolute() or not Path(self.directory).is_dir():
            raise ToolingError('control program did not return an absolute Git directory')

    def _run(self, argv):
        try:
            result = subprocess.run(argv, env=self.env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, check=False)
        except OSError as error:
            raise ToolingError(str(error)) from error
        if result.returncode:
            raise ValidationError(result.stderr.decode(errors='replace').strip()
                                  or f'{argv[0]} exited {result.returncode}')
        return result.stdout

    def git(self, *args):
        return self._run([self.git_program, '--no-replace-objects',
                          f'--git-dir={self.directory}', *args])

    def tree(self, commit):
        if not _SHA.fullmatch(commit):
            raise ValidationError('base and candidate must be full lowercase Git commit IDs')
        if self.git('cat-file', '-t', commit).strip() != b'commit':
            raise ValidationError(f'{commit} is not a commit')
        resolved = self.git('rev-parse', '--verify', commit + '^{commit}').strip().decode('ascii')
        if resolved != commit:
            raise ValidationError('base and candidate must be full lowercase Git commit IDs')
        objects = {}
        for entry in self.git('ls-tree', '-r', '-t', '-z', '--full-tree', commit).split(b'\0'):
            if not entry:
                continue
            metadata, name = entry.split(b'\t', 1)
            mode, kind, oid = metadata.decode('ascii').split()
            path = name.decode('utf-8', errors='surrogateescape')
            if path.startswith(_ROOT + '/') and any(0xDC80 <= ord(char) <= 0xDCFF for char in path):
                raise ValidationError('ADR paths must be UTF-8')
            objects[path] = _Object(mode, kind, oid)
        return objects

    def text(self, obj, path):
        try:
            return self.git('cat-file', 'blob', obj.oid).decode('utf-8')
        except UnicodeDecodeError as error:
            raise ValidationError(f'{path}: document must be UTF-8') from error


def _metadata(text, path, identity):
    lines = text.splitlines()
    if not lines or lines[0] != '---':
        raise ValidationError(f'{path}: missing frontmatter')
    try:
        end = lines.index('---', 1)
    except ValueError as error:
        raise ValidationError(f'{path}: unterminated frontmatter') from error
    values = {}
    allowed = {'schema', 'id', 'recorded', 'decided', 'revises', 'supersedes'}
    for line in lines[1:end]:
        match = re.fullmatch(r'([a-z]+):[ \t]+([^\r\n]+?)[ \t]*', line)
        if not match:
            raise ValidationError(f'{path}: expected one scalar metadata field per line')
        key, value = match.groups()
        if key not in allowed or key in values:
            raise ValidationError(f'{path}: unknown or duplicate metadata key {key}')
        if key == 'schema':
            if value != '1':
                raise ValidationError(f'{path}: unsupported schema')
        else:
            quoted = re.fullmatch(r'([\'"])([^\'"\\]*)\1', value)
            if not quoted:
                raise ValidationError(f'{path}: {key} must be a quoted string')
            value = quoted[2]
        values[key] = value
    if not {'schema', 'id', 'recorded'} <= values.keys():
        raise ValidationError(f'{path}: schema, id and recorded are required')
    if values['id'] != identity:
        raise ValidationError(f'{path}: id must match its containing folder')
    for key in ('recorded', 'decided'):
        if key in values:
            try:
                if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', values[key]):
                    raise ValueError()
                date.fromisoformat(values[key])
            except ValueError as error:
                raise ValidationError(f'{path}: invalid {key} date') from error
    if values.get('decided', values['recorded']) > values['recorded']:
        raise ValidationError(f'{path}: decided must not be after recorded')
    if 'revises' in values and 'supersedes' in values:
        raise ValidationError(f'{path}: only one predecessor is allowed')
    predecessor = values.get('revises', values.get('supersedes'))
    if predecessor is not None and not _ID.fullmatch(predecessor):
        raise ValidationError(f'{path}: predecessor must be a padded decimal ID')
    return _Record(identity, path, predecessor), '\n'.join(lines[end + 1:])


@dataclass(frozen=True)
class _ReferenceUse:
    target: str
    is_hyperlink: bool


@dataclass
class _Document:
    headings: list[tuple[int, str]]
    references: list[_ReferenceUse]
    anchors: set[str]
    errors: list[str]
    base_href: str | None


def _undefined_reference(state, silent):
    if silent:
        return False
    start = state.pos
    if state.src[start:start + 2] == '![':
        start += 1
    elif state.src[start] != '[':
        return False
    end = state.md.helpers.parseLinkLabel(state, start, True)
    if end < 0 or state.src[end + 1:end + 2] != '[':
        return False
    reference_end = state.md.helpers.parseLinkLabel(state, end + 1)
    if reference_end < 0:
        return False
    label = state.src[end + 2:reference_end] or state.src[start + 1:end]
    key = normalizeReference(label)
    if key not in state.env.get('references', {}):
        state.env.setdefault('undefined_refs', []).append(key)
    return False


def _inline_text(tokens):
    return ''.join(
        token.content if token.type in ('text', 'code_inline') else
        ' ' if token.type in ('softbreak', 'hardbreak') else
        _inline_text(token.children or []) if token.type == 'image' else ''
        for token in tokens)


_TEMPLATE_CONTENT = ('honey', 'template-content', 'urn:honey:adr:parser')


class _TemplateTokens:
    """Retain inert-source provenance even if HTML5 tree repair reparents nodes."""

    def __init__(self, tokenizer, tree):
        self.tokenizer = tokenizer
        self.tree = tree

    def __getattr__(self, name):
        return getattr(self.tokenizer, name)

    @property
    def state(self):
        return self.tokenizer.state

    @state.setter
    def state(self, value):
        self.tokenizer.state = value

    def __iter__(self):
        inert_depth = 0
        for token in self.tokenizer:
            start = token['type'] == tokenTypes['StartTag']
            closes_html_template = False
            if token['type'] == tokenTypes['EndTag'] and token['name'] == 'template':
                nearest = next((element for element in reversed(self.tree.openElements)
                                if element.name == 'template'), None)
                closes_html_template = nearest is None or nearest.namespace == namespaces['html']
            if start and inert_depth:
                token['data'][_TEMPLATE_CONTENT] = ''
            # Foreign element lifetime belongs to the tree builder, not a
            # second lexical stack that cannot observe implicit SVG closure.
            yield token
            if (start and token['name'] == 'template'
                    and token.get('namespace', namespaces['html']) == namespaces['html']):
                inert_depth += 1
            elif closes_html_template and inert_depth:
                inert_depth -= 1


class _HTML5Parser(html5lib.HTMLParser):
    def mainLoop(self):
        # html5lib 1.1 does not implement template insertion modes. Preserve
        # source scope as well as tree scope without interpreting HTML text.
        tokenizer = self.tokenizer
        self.tokenizer = _TemplateTokens(tokenizer, self.tree)
        try:
            super().mainLoop()
        finally:
            self.tokenizer = tokenizer


_ASCII_WHITESPACE = ' \t\n\f\r'
_SRCSET_INTEGER = re.compile(r'[0-9]+\Z')
_SRCSET_FLOAT = re.compile(r'-?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z')


def _srcset_urls(value):
    """Yield candidates from WHATWG HTML's "Parsing a srcset attribute".

    https://html.spec.whatwg.org/multipage/images.html#parsing-a-srcset-attribute
    Keep URL commas and the descriptor tokenizer's parenthesis state; only
    candidates accepted by the descriptor parser name image resources.
    """
    position = 0
    length = len(value)
    while position < length:
        while position < length and (value[position] in _ASCII_WHITESPACE or value[position] == ','):
            position += 1
        if position == length:
            return
        start = position
        while position < length and value[position] not in _ASCII_WHITESPACE:
            position += 1
        url = value[start:position]
        descriptors = []
        if url.endswith(','):
            url = url.rstrip(',')
        else:
            current = []
            state = 'descriptor'
            while position < length:
                char = value[position]
                if state == 'parens':
                    current.append(char)
                    if char == ')':
                        state = 'descriptor'
                elif char in _ASCII_WHITESPACE:
                    if current:
                        descriptors.append(''.join(current))
                        current.clear()
                    state = 'after'
                elif state == 'after':
                    state = 'descriptor'
                    continue
                elif char == ',':
                    position += 1
                    break
                else:
                    current.append(char)
                    if char == '(':
                        state = 'parens'
                position += 1
            if current:
                descriptors.append(''.join(current))
        width = density = height = False
        for descriptor in descriptors:
            number, suffix = descriptor[:-1], descriptor[-1]
            if suffix in ('w', 'h') and _SRCSET_INTEGER.fullmatch(number) and number.strip('0'):
                if density or (width if suffix == 'w' else height):
                    break
                if suffix == 'w':
                    width = True
                else:
                    height = True
            elif suffix == 'x' and _SRCSET_FLOAT.fullmatch(number) and float(number) >= 0:
                if width or density or height:
                    break
                density = True
            else:
                break
        else:
            if not height or width:
                yield url


def _single_url(value):
    yield value


# Existing single-URL attributes retain their ledger-wide validation scope.
# Additional resource fields apply only to the HTML elements defining them.
_RESOURCE_ATTRIBUTES = {
    'href': (None, _single_url),
    'src': (None, _single_url),
    '{http://www.w3.org/1999/xlink}href': (None, _single_url),
    'srcset': (frozenset(f'{{{namespaces["html"]}}}{tag}' for tag in ('img', 'source')),
               _srcset_urls),
    'imagesrcset': (frozenset((f'{{{namespaces["html"]}}}link',)), _srcset_urls),
    'poster': (frozenset((f'{{{namespaces["html"]}}}video',)), _single_url),
    'data': (frozenset((f'{{{namespaces["html"]}}}object',)), _single_url),
}


def _html(text):
    # Parse one complete document, including the renderer's output, so raw-text
    # state crosses Markdown token boundaries. Scripting mode makes noscript
    # text inert; parsing never executes scripts or fetches resource targets.
    root = _HTML5Parser().parse(text, scripting=True)
    html = '{http://www.w3.org/1999/xhtml}'
    svg = '{http://www.w3.org/2000/svg}'
    xlink_href = '{http://www.w3.org/1999/xlink}href'
    references = []
    anchors = set()
    base_href = None
    pending = [root]
    while pending:
        element = pending.pop()
        pending.extend(reversed(element))
        # Inspect each token's provenance, not its repaired parent: formatting
        # reconstruction can put genuine outside content under an inert node.
        # This namespace is parser-owned; HTML source cannot forge it.
        if f'{{{_TEMPLATE_CONTENT[2]}}}{_TEMPLATE_CONTENT[1]}' in element.attrib:
            continue
        for key, value in element.attrib.items():
            if element.tag == html + 'base' and key == 'href':
                if base_href is None:
                    base_href = value
                continue
            resource = _RESOURCE_ATTRIBUTES.get(key)
            if resource is not None:
                tags, urls = resource
                if tags is None or element.tag in tags:
                    hyperlink = (
                        key == 'href' and element.tag in (html + 'a', html + 'area')
                        or element.tag == svg + 'a' and (
                            key == 'href' or key == xlink_href and 'href' not in element.attrib))
                    references.extend(_ReferenceUse(url, hyperlink) for url in urls(value))
            elif key == 'id' or (element.tag == html + 'a' and key == 'name'):
                anchors.add(value)
    return _Document([], references, anchors, [], base_href)


def _markdown(text):
    parser = MarkdownIt('commonmark', {'inline_definitions': True})
    # Tokenize all schemes; repository policy, not renderer safety, rejects file URLs.
    parser.validateLink = lambda url: True
    parser.inline.ruler.after('image', 'undefined_reference', _undefined_reference)
    parser.renderer.rules['definition'] = lambda tokens, index, options, env: ''
    environment = {}
    tokens = parser.parse(text, environment)
    headings = []
    references = []
    definitions = set()
    errors = []
    counts = {}
    for index, token in enumerate(tokens):
        if token.type == 'heading_open':
            heading = _inline_text(tokens[index + 1].children or [])
            headings.append((int(token.tag[1:]), heading))
            slug = ''.join(char for char in heading.lower()
                           if char in '-_ ' or unicodedata.category(char)[0] in 'LN')
            slug = slug.replace(' ', '-')
            count = counts.get(slug, 0)
            counts[slug] = count + 1
            # IDs participate in the same HTML parse as every other anchor.
            # A heading consumed as raw text must not create a fragment target.
            token.attrSet('id', slug if count == 0 else f'{slug}-{count}')
        if token.type == 'definition':
            if token.meta['id'] in definitions:
                errors.append(f'duplicate link reference {token.meta["label"]}')
            definitions.add(token.meta['id'])
            references.append(_ReferenceUse(token.meta['url'], False))
    parsed = _html(parser.renderer.render(tokens, parser.options, environment))
    parsed.headings = headings
    parsed.references.extend(references)
    errors.extend(f'undefined link reference {label.casefold()}'
                  for label in environment.get('undefined_refs', []))
    parsed.errors.extend(errors)
    return parsed


_ROOT_OBJECT = _Object('040000', 'tree', '')


@dataclass(frozen=True)
class _URLReference:
    scheme: str
    path: str
    fragment: str
    is_external: bool


@dataclass(frozen=True)
class _LocalURL:
    segments: tuple[str, ...]
    is_directory: bool = False


@dataclass(frozen=True)
class _DocumentURL:
    source: str
    local_base: _LocalURL | None

    @classmethod
    def from_document(cls, source: str, base_href: str | None) -> _DocumentURL:
        local_base = _LocalURL(tuple(source.split('/')))
        if base_href is not None:
            url = _split_url(base_href, source)
            # HTML retains the fallback URL for these base schemes. Later
            # base elements still do not participate.
            if url.scheme not in ('data', 'javascript'):
                local_base = _resolve_local_url(url, local_base, base_href, source)
        return cls(source, local_base)


_URL_C0_SPACE = ''.join(chr(value) for value in range(33))


def _split_url(target: str, source: str) -> _URLReference:
    normalized = target.strip(_URL_C0_SPACE).replace('\t', '').replace('\r', '').replace('\n', '')
    try:
        url = urlsplit(normalized)
    except ValueError as error:
        raise ValidationError(f'{source}: invalid link {target!r}') from error
    if (url.scheme == 'file'
            or (len(url.scheme) == 1 and unquote(url.path).startswith(('/', '\\')))):
        raise ValidationError(f'{source}: filesystem links are not repository links')
    return _URLReference(url.scheme, url.path, url.fragment,
                         bool(url.scheme or url.netloc or normalized.startswith('//')))


def _resolve_local_url(
        url: _URLReference, base: _LocalURL | None, target: str, source: str) -> _LocalURL | None:
    if url.is_external:
        return None
    try:
        segments = [unquote(part, errors='strict') for part in url.path.split('/')]
    except UnicodeError as error:
        raise ValidationError(f'{source}: invalid UTF-8 link: {target}') from error
    path = '/'.join(segments)
    if path.startswith('/') or '\\' in path or '\x00' in path:
        raise ValidationError(f'{source}: link escapes repository: {target}')
    if base is None or not url.path:
        return base

    resolved = list(base.segments if base.is_directory else base.segments[:-1])
    last = len(segments) - 1
    for index, part in enumerate(segments):
        if part == '..':
            if not resolved:
                raise ValidationError(f'{source}: link escapes repository: {target}')
            resolved.pop()
        elif part != '.' and (part or index != last):
            resolved.append(part)
    return _LocalURL(tuple(resolved), segments[-1] in ('', '.', '..'))


def _link_target(target, context: _DocumentURL, tree, document):
    source = context.source
    url = _split_url(target, source)
    local = _resolve_local_url(url, context.local_base, target, source)
    if local is None:
        return None
    parts = []
    for segment in local.segments:
        for part in segment.split('/'):
            if part == '..':
                if not parts:
                    raise ValidationError(f'{source}: link escapes repository: {target}')
                parts.pop()
            elif part not in ('', '.'):
                parts.append(part)
    destination = '/'.join(parts)
    obj = _ROOT_OBJECT
    for index in range(1, len(parts) + 1):
        obj = tree.get('/'.join(parts[:index]))
        if obj is None or obj.kind not in ('blob', 'tree') or obj.mode == '120000':
            raise ValidationError(f'{source}: missing or unsafe local link: {target}')
    if local.is_directory and obj.kind != 'tree':
        raise ValidationError(f'{source}: directory-form URL has no directory: {target}')
    if url.fragment:
        if obj.kind == 'tree':
            destination = f'{destination}/README.md'.lstrip('/')
            obj = tree.get(destination)
        if obj is None or obj.kind != 'blob' or obj.mode == '120000':
            raise ValidationError(f'{source}: fragment has no document: {target}')
        if unquote(url.fragment) not in document(destination).anchors:
            raise ValidationError(f'{source}: missing local anchor: {target}')
    return destination


def _ledger(tree):
    records = {}
    numbers = {'1'}
    if _ROOT in tree and tree[_ROOT].kind != 'tree':
        raise ValidationError(f'{_ROOT}: ADR root must be a directory')
    for path, obj in tree.items():
        if not path.startswith(_ROOT + '/'):
            continue
        remainder = path[len(_ROOT) + 1:]
        if obj.mode == '120000' or obj.kind not in ('blob', 'tree'):
            raise ValidationError(f'{path}: ADRs cannot contain symlinks or submodules')
        if '/' in remainder:
            continue
        if remainder in ('README.md', 'template.md', Path(_LEGACY).name):
            if obj.kind != 'blob':
                raise ValidationError(f'{path}: expected a regular document')
            continue
        if obj.kind != 'tree' or not _ID.fullmatch(remainder):
            raise ValidationError(f'{path}: entries must use padded decimal folders')
        numeric = remainder.lstrip('0') or '0'
        if numeric in numbers:
            raise ValidationError(f'{path}: duplicate or reserved numeric identity')
        numbers.add(numeric)
        main = f'{path}/README.md'
        if main not in tree or tree[main].kind != 'blob':
            raise ValidationError(f'{path}: README.md is required')
        records[remainder] = main
    return records


def check(repo, base, candidate):
    """Raise ValidationError on an invalid ledger; read only the named commits.

    Same-candidate follow-ups are ordered by their predecessor dependencies,
    never by numeric ID. No ADR is required for unrelated source changes.
    """
    repository = _Repository(repo)
    old = repository.tree(base)
    new = repository.tree(candidate)
    repository.git('merge-base', '--is-ancestor', base, candidate)
    for path, obj in old.items():
        if path == _LEGACY or (path.startswith(_ROOT + '/') and
                              '/' not in path[len(_ROOT) + 1:] and obj.kind == 'tree'):
            if new.get(path) != obj:
                raise ValidationError(f'{path}: accepted ADR history is immutable')
    if _LEGACY in new and _LEGACY not in old:
        raise ValidationError(f'{_LEGACY}: legacy record cannot be introduced anew')
    old_entries = _ledger(old)
    new_entries = _ledger(new)
    records = {}
    bodies = {}
    for identity, path in new_entries.items():
        record, body = _metadata(repository.text(new[path], path), path, identity)
        records[identity] = record
        bodies[path] = body
    documents = {}

    def document(path):
        if path not in documents:
            text = bodies[path] if path in bodies else repository.text(new[path], path)
            if Path(path).suffix.lower() in ('.html', '.htm'):
                documents[path] = _html(text)
            else:
                documents[path] = _markdown(text)
        return documents[path]

    nodes = set(records)
    if _LEGACY in new:
        nodes.add('0001')
    successors = {}
    for identity, record in records.items():
        predecessor = record.predecessor
        if predecessor is None:
            continue
        if predecessor not in nodes:
            raise ValidationError(f'{record.path}: missing predecessor {predecessor}')
        if predecessor in successors:
            raise ValidationError(f'{record.path}: stale predecessor or competing successors for {predecessor}')
        successors[predecessor] = identity
    visited = set()
    for identity in records:
        chain = set()
        cursor = identity
        while cursor in records and cursor not in visited:
            if cursor in chain:
                raise ValidationError(f'{records[cursor].path}: predecessor cycle')
            chain.add(cursor)
            cursor = records[cursor].predecessor
        visited.update(chain)
    for identity in new_entries.keys() - old_entries.keys():
        record = records[identity]
        headings = document(record.path).headings
        if sum(level == 1 for level, _ in headings) != 1:
            raise ValidationError(f'{record.path}: exactly one H1 title is required')
        sections = {title for level, title in headings if level == 2}
        required = _SECTIONS | ({'changes from predecessor'} if record.predecessor else set())
        if not required <= sections:
            raise ValidationError(f'{record.path}: missing required sections: {sorted(required - sections)}')
        predecessor_linked = False
        prefix = str(PurePosixPath(record.path).parent) + '/'
        for path, obj in new.items():
            if not path.startswith(prefix) or obj.kind != 'blob':
                continue
            suffix = Path(path).suffix.lower()
            if suffix not in ('.md', '.markdown', '.html', '.htm'):
                continue
            parsed = document(path)
            if parsed.errors:
                raise ValidationError(f'{path}: {parsed.errors[0]}')
            context = _DocumentURL.from_document(path, parsed.base_href)
            for reference in parsed.references:
                destination = _link_target(reference.target, context, new, document)
                if path == record.path and record.predecessor and reference.is_hyperlink:
                    expected = _LEGACY if record.predecessor == '0001' else records[record.predecessor].path
                    predecessor_linked |= destination == expected
        if record.predecessor and not predecessor_linked:
            raise ValidationError(f'{record.path}: link to predecessor README is required')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest='command', required=True)
    command = subparsers.add_parser('check', help='compare accepted base with candidate')
    command.add_argument('--repo', required=True, type=Path)
    command.add_argument('--base', required=True)
    command.add_argument('--candidate', required=True)
    args = parser.parse_args(argv)
    try:
        check(args.repo, args.base, args.candidate)
    except ToolingError as error:
        print(f'ADR tooling failed: {error}', file=sys.stderr)
        return 2
    except (ValidationError, UnicodeError) as error:
        print(f'ADR check failed: {error}', file=sys.stderr)
        return 1
    print(f'ADR check passed: {args.base} -> {args.candidate}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
