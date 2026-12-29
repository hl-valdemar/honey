"""Exercise installation through the CLI; never import compiler internals."""

import argparse
import json
import os
from pathlib import Path
import select
import shlex
import signal
import stat
import subprocess
import tempfile


def run(argv, *, cwd, env=None, ok=True, timeout=30):
    result = subprocess.run([str(x) for x in argv], cwd=cwd, env=env,
                            text=True, capture_output=True, timeout=timeout)
    if ok and result.returncode:
        raise AssertionError(f"{argv}: {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result


def put(root, name, text, mode=None):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if mode is not None:
        path.chmod(mode)
    return path


def project(root, repository):
    root.mkdir(parents=True)
    for name in ("std", "ffi"):
        (root / name).symlink_to(repository / name, target_is_directory=True)
    return root


def configure(root, body):
    put(root, "build.hon", 'import "@std/build"\nconfigure proc(b @mut build.Context) void ! build.Error {\n' + body + '\n}\n')


def recipe(name="data", source='build.tree("assets")', destination="share", *,
           entrypoint=None, mode="data", version="v1", validate="", default=True):
    entry = '' if entrypoint is None else f', entrypoint = "{entrypoint}"'
    checks = '' if not validate else f', validate = &[' + validate + ']'
    return f'''    try build.install(b, {{ name = "{name}", default = {str(default).lower()}, version = "{version}",
        payload = &[{{ source = {source}, destination = "{destination}", mode = .{mode} }}]{entry}{checks} }})'''


def locator(prefix, name, which="current"):
    return (prefix / "opt" / name / "active" / which).resolve(strict=True)


def state(prefix, name):
    current = locator(prefix, name)
    previous_path = prefix / "opt" / name / "active" / "previous"
    previous = previous_path.resolve(strict=True) if previous_path.exists() else None
    # Include bytes and permissions, not just selectors: failed validators can damage a release.
    def contents(root):
        if root is None:
            return None
        return {str(p.relative_to(root)): (p.read_bytes(), stat.S_IMODE(p.stat().st_mode))
                for p in root.rglob('*') if p.is_file()}
    return current, previous, contents(current), contents(previous)


class Installer:
    def __init__(self, compiler, repository, temporary):
        self.compiler = compiler
        self.repository = repository
        self.temporary = temporary
        self.environment = dict(os.environ)
        self.environment['PREFIX'] = str(temporary / 'ignored environment prefix')

    def install(self, root, prefix, *arguments, ok=True, timeout=30, env=None):
        return run([self.compiler, 'install', '--project', root, '--prefix', prefix, *arguments],
                   cwd=self.temporary, env=env or self.environment, ok=ok, timeout=timeout)

    def rollback(self, prefix, name):
        return run([self.compiler, 'install', '--rollback', name, '--prefix', prefix],
                   cwd=self.temporary, env=self.environment)

    def rejection(self, root, prefix, name, body):
        before = state(prefix, name)
        configure(root, body)
        result = self.install(root, prefix, ok=False)
        assert result.returncode != 0, 'invalid candidate was activated'
        assert state(prefix, name) == before, f'failure changed {name} active or previous state'


def aliases(directory, first, second):
    # Probe the destination volume, not Python's Unicode or case conversion rules.
    with tempfile.TemporaryDirectory(prefix='placement-probe-', dir=directory) as probe:
        left, right = Path(probe) / first, Path(probe) / second
        left.write_text('probe\n')
        return right.exists() and left.samefile(right)


def interrupted_lock(install, root, prefix, base):
    ready, release = root / 'lock-ready', root / 'lock-release'
    os.mkfifo(ready)
    os.mkfifo(release)
    ready_fd = os.open(ready, os.O_RDWR | os.O_NONBLOCK)
    release_fd = os.open(release, os.O_RDWR | os.O_NONBLOCK)
    put(root, 'lock-check.sh', 'set -eu\nprintf ready > "$1"\nread finish < "$2"\n')
    check = ('{ tool = build.external("/bin/sh"), args = &['
             '.path{build.file("lock-check.sh")}, .text{' + json.dumps(str(ready)) +
             '}, .text{' + json.dumps(str(release)) + '}] }')
    configure(root, recipe(validate=check))
    before = state(prefix, 'data')
    process = subprocess.Popen(
        [str(install.compiler), 'install', '--project', str(root), '--prefix', str(prefix)],
        cwd=install.temporary, env=install.environment, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try:
        assert select.select([ready_fd], [], [], 20)[0], 'installer never reached its validator'
        assert os.read(ready_fd, 5) == b'ready'
        lock = prefix / 'opt/data/.install-lock'
        try:
            lock.mkdir()
        except FileExistsError:
            pass  # An old mkdir-lock installer cannot enter while the new installer owns the slot.
        else:
            lock.rmdir()
            raise AssertionError('new installer did not hold the legacy-compatible presence lock')
        assert install.install(root, prefix, ok=False).returncode, 'concurrent new installer entered the slot'
        assert state(prefix, 'data') == before
        # Leave real owned lock state behind, rather than fabricating its private representation.
        os.kill(process.pid, signal.SIGKILL)
        os.write(release_fd, b'finish\n')
        process.communicate(timeout=20)
        assert process.returncode != 0
    finally:
        os.write(release_fd, b'finish\n')
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=20)
        os.close(ready_fd)
        os.close(release_fd)
        ready.unlink()
        release.unlink()
    assert state(prefix, 'data') == before, 'interrupted validation published a candidate'
    configure(root, base)
    install.install(root, prefix)
    assert (locator(prefix, 'data') / 'share/value').read_text() == 'second\n'
    assert not os.path.lexists(prefix / 'opt/data/.install-lock'), 'completed install retained the compatibility lock'


def fast(compiler, repository, temporary):
    install = Installer(compiler, repository, temporary)
    root = project(temporary / "game ' ; $", repository)
    prefix = temporary / "prefix ' ; $"
    put(root, 'source/main.hon', 'main proc() i32 { unreachable }\n')
    put(root, 'assets/maps/first.txt', 'static level\n', 0o775)
    put(root, 'assets/run.sh', '#!/bin/sh\nexit 19\n', 0o6755)
    put(root, 'pack.sh', 'set -eu\ntest ! -e "$0.count"\nprintf "once\\n" > "$0.count"\nprintf "generated level\\n" > "$1/levels.pak"\nprintf "%s\\n" "$2" > "$1/mode"\n')
    put(root, 'validation-location', '')
    put(root, 'validate.sh', '''set -eu
candidate=$1
workspace=$2
mode=$3
test "$PWD" != "$4"
test "$INSTALL_CHECK" = present
test -d "$workspace"
test -f "$candidate/bin/starfall"
test -x "$candidate/bin/starfall"
test "$(cat "$candidate/share/levels.pak")" = 'generated level'
test "$(cat "$candidate/share/mode")" = "$mode"
printf '%s\\n' "$candidate" > "$workspace/checked"
printf '%s\\n' "$candidate" > "$5"
''')
    game = '''    src :: try build.source(b, { name = "game", root = build.tree("source") })
    game :: try build.executable(b, { name = "starfall", source = src })
    levels :: try build.generate(b, {
        name = "levels", outputs = &["levels.pak", "mode"],
        command = { tool = build.external("/bin/sh"), args = &[build.path(build.file("pack.sh")), build.destination(), build.mode()] },
    })
    _ = try build.generate(b, { name = "unused", default = true, outputs = &["missing"], command = { tool = build.external("honey_missing_unused_tool") } })
    _ = try build.check(b, { name = "unused-check", command = { tool = build.external("honey_missing_unused_validator") } })
    payload :: &[
        build.Payload{ source = build.artifact(game), destination = "bin/starfall" },
        build.Payload{ source = build.tree("assets"), destination = "share/assets", mode = .data },
        build.Payload{ source = build.output(levels, "levels.pak"), destination = "share/levels.pak", mode = .data },
        build.Payload{ source = build.output(levels, "mode"), destination = "share/mode", mode = .data },
    ]
'''
    check = '''validate = &[{ tool = build.external("/bin/sh"), args = &[
            .path{build.file("validate.sh")}, .candidate_path{"."}, .workspace{}, .mode{}, .path{build.tree(".")}, .path{build.file("validation-location")},
        ], env = &[{ name = "INSTALL_CHECK", value = "present" }], timeout_seconds = 10 }]'''
    game_recipes = f'''    try build.install(b, {{ name = "starfall", default = true, version = "1.2.0", payload = payload, entrypoint = "bin/starfall", {check} }})
    try build.install(b, {{ name = "starfall-preview", version = "1.2.0", payload = payload, entrypoint = "bin/starfall", {check} }})'''
    configure(root, game + game_recipes)
    for name, mode in [('starfall', '--debug'), ('starfall-preview', '--release')]:
        install.install(root, prefix, '--recipe', name, mode)
        candidate = locator(prefix, name)
        assert Path((root / 'validation-location').read_text().strip()) == candidate, 'validation did not run at the final versioned path'
        assert (prefix / 'bin' / name).resolve() == candidate / 'bin/starfall'
        assert (candidate / 'share/assets/maps/first.txt').read_text() == 'static level\n'
        assert (candidate / 'share/levels.pak').read_text() == 'generated level\n'
        assert (candidate / 'share/mode').read_text() == mode + '\n'
        assert (candidate / 'bin/starfall').stat().st_mode & 0o111
        assert not (candidate / 'share/assets/run.sh').stat().st_mode & 0o7111
        assert (candidate / 'share/assets/maps').stat().st_mode & 0o100
        assert (root / 'pack.sh.count').read_text() == 'once\n'
        (root / 'pack.sh.count').unlink()
    assert not (temporary / 'ignored environment prefix').exists(), '--prefix did not override PREFIX'
    obsolete = install.install(root, prefix, '--artifact', 'starfall', ok=False)
    assert obsolete.returncode and '--recipe' in obsolete.stderr, obsolete.stderr

    data = project(temporary / 'data-only', repository)
    put(data, 'assets/value', 'first\n')
    put(data, 'assets/helper', '#!/bin/sh\nexit 0\n', 0o6741)
    base = '    try build.project(b, { tools = { clang = build.external("honey_missing_unused_native_compiler") } })\n' + recipe()
    configure(data, base)
    install.install(data, prefix)
    first = locator(prefix, 'data')
    assert (first / 'share/value').read_text() == 'first\n'
    assert not (prefix / 'bin/data').exists(), 'data-only recipe created a launcher'
    put(data, 'assets/value', 'second\n')
    install.install(data, prefix)
    second = locator(prefix, 'data')
    assert first != second and locator(prefix, 'data', 'previous') == first
    install.rollback(prefix, 'data')
    assert locator(prefix, 'data') == first and locator(prefix, 'data', 'previous') == second
    install.rollback(prefix, 'data')
    assert locator(prefix, 'data') == second
    assert (first / 'share/value').read_text() == 'first\n'

    # File modes are consumer-visible even without a launcher.
    for mode, expected in [('preserve_execute', 0o101), ('data', 0), ('executable', 0o111)]:
        configure(data, recipe(name='mode-' + mode, source='build.file("assets/helper")', destination='helper', mode=mode))
        install.install(data, prefix)
        bits = (locator(prefix, 'mode-' + mode) / 'helper').stat().st_mode
        assert bits & 0o111 == expected and not bits & 0o7000

    put(data, 'distribution.sh', 'set -eu\nmkdir -p "$1/share/nested"\nprintf "declared\\n" > "$1/value"\nprintf "undeclared asset\\n" > "$1/share/nested/asset"\nprintf "%s\\n" "$2" > "$1/mode"\n')
    distribution = '''    distribution :: try build.generate(b, {
        name = "distribution", outputs = &["value"],
        command = { tool = build.external("/bin/sh"), args = &[build.path(build.file("distribution.sh")), build.destination(), build.mode()] },
    })
'''
    configure(data, distribution + recipe(name='whole', source='build.artifact(distribution)', destination='.'))
    install.install(data, prefix)
    whole = locator(prefix, 'whole')
    assert (whole / 'share/nested/asset').read_text() == 'undeclared asset\n'
    assert (whole / 'mode').read_text() == '--release\n'

    # Invalid graph layouts must preserve an already working pair.
    for destination in ['', '/escape', '../escape', 'a/../escape', 'a//b', './share', 'a/./b']:
        install.rejection(data, prefix, 'data', recipe(destination=destination))
    for destinations in [('share', 'share'), ('share', 'share/child'), ('.', 'share')]:
        payload = ', '.join('{ source = build.tree("assets"), destination = "' + d + '" }' for d in destinations)
        install.rejection(data, prefix, 'data', '    try build.install(b, { name = "data", default = true, payload = &[' + payload + '] })')
    for index, destinations in enumerate([('Share', 'share'), ('caf\u00e9', 'cafe\u0301')]):
        name = f'volume-alias-{index}'
        configure(data, recipe(name=name))
        install.install(data, prefix)
        payload = ', '.join('{ source = build.tree("assets"), destination = "' + d + '" }' for d in destinations)
        body = '    try build.install(b, { name = "' + name + '", default = true, payload = &[' + payload + '] })'
        if aliases(prefix / 'opt', *destinations):
            install.rejection(data, prefix, name, body)
        else:
            configure(data, body)
            install.install(data, prefix)
            for destination in destinations:
                assert (locator(prefix, name) / destination / 'value').read_text() == 'second\n'
    install.rejection(data, prefix, 'data', recipe(entrypoint='share/helper'))
    install.rejection(data, prefix, 'data', recipe(entrypoint='../escape'))
    install.rejection(data, prefix, 'data', recipe(destination='share', entrypoint='missing'))
    install.rejection(data, prefix, 'data', recipe(destination='share', entrypoint='share'))
    install.rejection(data, prefix, 'data', recipe(validate='{ tool = build.external("/bin/echo"), args = &[.candidate_path{"../escape"}] }'))
    install.rejection(data, prefix, 'data', recipe(validate='{ tool = build.external("/bin/echo"), args = &[.candidate_path{"/absolute"}] }'))
    configure(data, recipe(name='entry', source='build.file("assets/helper")', destination='bin/helper', mode='executable', entrypoint='bin/helper'))
    install.install(data, prefix)
    install.rejection(data, prefix, 'entry', recipe(name='entry', source='build.file("assets/helper")', destination='other/helper', mode='executable', entrypoint='other/helper'))
    install.rejection(data, prefix, 'entry', recipe(name='entry'))
    configure(data, recipe(name='entry', source='build.file("assets/helper")', destination='bin/helper', mode='executable', entrypoint='bin/helper'))
    install.install(data, prefix)
    entry_previous = locator(prefix, 'entry', 'previous')
    (prefix / 'bin/entry').unlink()
    install.rollback(prefix, 'entry')
    assert (prefix / 'bin/entry').resolve() == entry_previous / 'bin/helper'
    slot = prefix / 'opt/data'
    authoritative = locator(prefix, 'data')
    (slot / 'active.next').symlink_to(os.readlink(slot / 'active'))
    install.rollback(prefix, 'data')
    assert locator(prefix, 'data', 'previous') == authoritative
    assert not (slot / 'active.next').is_symlink()
    lock = slot / '.install-lock'
    lock.mkdir()
    configure(data, base)
    locked_state = state(prefix, 'data')
    assert install.install(data, prefix, ok=False).returncode
    assert state(prefix, 'data') == locked_state
    lock.rmdir()
    lock.symlink_to('unknown-owner')
    assert install.install(data, prefix, ok=False).returncode
    assert lock.is_symlink() and os.readlink(lock) == 'unknown-owner'
    assert state(prefix, 'data') == locked_state
    lock.unlink()
    interrupted_lock(install, data, prefix, base)
    outsider = temporary / 'unmanaged rollback target'
    outsider.mkdir()
    sentinel = put(outsider, 'sentinel', 'do not change\n')
    record = (slot / 'active').resolve(strict=True)
    previous_link = record / 'previous'
    saved_previous = os.readlink(previous_link)
    previous_link.unlink()
    previous_link.symlink_to(outsider)
    current_before = locator(prefix, 'data')
    assert install.install(data, prefix, ok=False).returncode
    assert locator(prefix, 'data') == current_before and previous_link.resolve() == outsider
    assert sentinel.read_text() == 'do not change\n'
    previous_link.unlink()
    previous_link.symlink_to(saved_previous)
    (slot / 'active.next').symlink_to(outsider)
    assert install.install(data, prefix, ok=False).returncode
    assert (slot / 'active.next').resolve() == outsider and locator(prefix, 'data') == current_before
    (slot / 'active.next').unlink()
    install.rejection(data, prefix, 'data', recipe(source='build.file("assets/value")', destination='bin/value', entrypoint='bin/value', mode='data'))
    install.rejection(data, prefix, 'data', base + '\n' + recipe(default=False))
    install.rejection(data, prefix, 'data', base + '\n' + recipe(name='another-default'))
    configure(data, base)
    unknown_before = state(prefix, 'data')
    assert install.install(data, prefix, '--recipe', 'not-declared', ok=False).returncode
    assert state(prefix, 'data') == unknown_before
    # Malformed versions and effectful configuration remain rejected.
    for version in ['', '../escape', '1.0/other', '-option']:
        install.rejection(data, prefix, 'data', recipe(version=version))
    effect_sentinel = temporary / 'installation-executed'
    command = json.dumps('touch ' + shlex.quote(str(effect_sentinel)), ensure_ascii=False)
    effect = f'''system c_func(command ?*c_char) c_int
version proc() []u8 {{ _ = system({command}); return "v" }}
'''
    put(data, 'build.hon', 'import "@std/build"\n' + effect + 'configure proc(b @mut build.Context) void ! build.Error {\n' + recipe().replace('version = "v1"', 'version = version()') + '\n}\n')
    before = state(prefix, 'data')
    assert install.install(data, prefix, ok=False).returncode
    assert state(prefix, 'data') == before and not effect_sentinel.exists()

    # Missing inputs, failed producers, unsafe file kinds, validators, and post-check mutation.
    install.rejection(data, prefix, 'data', recipe(source='build.tree("missing")'))
    generated = '''    generated :: try build.generate(b, { name = "broken", outputs = &["value"], command = { tool = build.external("/usr/bin/false") } })\n'''
    install.rejection(data, prefix, 'data', generated + recipe(source='build.artifact(generated)'))
    (data / 'assets/link').symlink_to(temporary / 'outside')
    put(temporary, 'outside', 'outside remains\n')
    install.rejection(data, prefix, 'data', base)
    assert (temporary / 'outside').read_text() == 'outside remains\n'
    (data / 'assets/link').unlink()
    os.mkfifo(data / 'assets/pipe')
    install.rejection(data, prefix, 'data', base)
    (data / 'assets/pipe').unlink()
    install.rejection(data, prefix, 'data', recipe(validate='{ tool = build.external("/usr/bin/false") }'))
    put(data, 'mutate.sh', 'set -eu\nprintf "changed\\n" > "$1/share/value"\n')
    install.rejection(data, prefix, 'data', recipe(validate='{ tool = build.external("/bin/sh"), args = &[.path{build.file("mutate.sh")}, .candidate_path{"."}] }'))
    put(data, 'replace.sh', 'set -eu\nrm "$1/share/value"\nln -s "$2" "$1/share/value"\n')
    install.rejection(data, prefix, 'data', recipe(validate='{ tool = build.external("/bin/sh"), args = &[.path{build.file("replace.sh")}, .candidate_path{"."}, .path{build.file("../outside")}] }'))
    assert (temporary / 'outside').read_text() == 'outside remains\n'
    install.rejection(data, prefix, 'data', recipe(validate='{ tool = build.external("honey_missing_selected_validator") }'))

    # A validator can deny execution through an ACL without changing bytes or mode bits.
    acl_marker = data / 'acl-denial-ran'
    put(data, 'deny-execute.sh', '''set -eu
/bin/chmod +a "user:$(id -un) deny execute" "$1"
test ! -x "$1"
printf 'acl-denied\\n' > "$2"
''')
    install.rejection(data, prefix, 'entry', recipe(
        name='entry', source='build.file("assets/helper")', destination='bin/helper',
        mode='executable', entrypoint='bin/helper',
        validate='{ tool = build.external("/bin/sh"), args = &['
                 '.path{build.file("deny-execute.sh")}, .candidate_path{"bin/helper"}, '
                 '.text{' + json.dumps(str(acl_marker)) + '}] }'))
    assert acl_marker.read_text() == 'acl-denied\n', 'validator did not establish ACL execute denial'
    run([prefix / 'bin/entry'], cwd=temporary)

    # Failure to prepare the first launcher must not select a first current release.
    first_prefix = temporary / 'nonwritable-bin'
    (first_prefix / 'bin').mkdir(parents=True)
    configure(data, recipe(name='first-entry', source='build.file("assets/helper")',
                          destination='bin/helper', mode='executable', entrypoint='bin/helper'))
    (first_prefix / 'bin').chmod(0o555)
    try:
        assert not os.access(first_prefix / 'bin', os.W_OK), 'permission fixture requires an unelevated user'
        assert install.install(data, first_prefix, ok=False).returncode
        assert not os.path.lexists(first_prefix / 'opt/first-entry/active')
        assert not os.path.lexists(first_prefix / 'bin/first-entry')
    finally:
        (first_prefix / 'bin').chmod(0o755)
    install.install(data, first_prefix)
    assert (first_prefix / 'bin/first-entry').resolve() == locator(first_prefix, 'first-entry') / 'bin/helper'

    # A name alone never selects compiler policy.
    configure(data, recipe(name='honey'))
    install.install(data, prefix)
    assert (locator(prefix, 'honey') / 'share/value').read_text() == 'second\n'

    for obstruction in ['', 'bin', 'opt', 'opt/data', 'opt/data/active']:
        owned = temporary / ('unmanaged-' + obstruction.replace('/', '-'))
        target = temporary / ('outside-' + obstruction.replace('/', '-'))
        target.mkdir()
        sentinel = put(target, 'sentinel', 'user-owned\n')
        link = owned / obstruction
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target, target_is_directory=True)
        configure(data, recipe(source='build.file("assets/helper")', destination='bin/helper', mode='executable', entrypoint='bin/helper'))
        assert install.install(data, owned, ok=False).returncode
        assert link.is_symlink() and sentinel.read_text() == 'user-owned\n'
    unmanaged = temporary / 'unmanaged-launcher'
    sentinel = put(unmanaged, 'bin/entry', 'user executable\n')
    configure(data, recipe(name='entry', source='build.file("assets/helper")', destination='bin/helper', mode='executable', entrypoint='bin/helper'))
    assert install.install(data, unmanaged, ok=False).returncode
    assert sentinel.read_text() == 'user executable\n'
    for obstruction in ['opt/data', 'opt/data/active']:
        owned = temporary / ('unmanaged-file-' + obstruction.replace('/', '-'))
        sentinel = put(owned, obstruction, 'user-owned state\n')
        configure(data, base)
        assert install.install(data, owned, ok=False).returncode
        assert sentinel.read_text() == 'user-owned state\n'
    legacy = temporary / 'legacy-prefix'
    legacy_slot = legacy / 'opt/legacy'
    old = put(legacy_slot, '0.1-install.1/bin/legacy', '#!/bin/sh\nexit 91\n', 0o755)
    current = put(legacy_slot, '0.1-install.2/bin/legacy', '#!/bin/sh\nexit 92\n', 0o755)
    (legacy / 'bin').mkdir()
    (legacy / 'bin/legacy').symlink_to(current)
    (legacy_slot / 'previous').symlink_to(old)
    # Migration and rollback must not execute either old program.
    install.rollback(legacy, 'legacy')
    assert locator(legacy, 'legacy') == old.parent.parent
    assert locator(legacy, 'legacy', 'previous') == current.parent.parent
    assert (legacy / 'bin/legacy').resolve() == old
    configure(data, recipe(name='legacy', source='build.file("assets/helper")', destination='bin/legacy', mode='executable', entrypoint='bin/legacy'))
    install.install(data, legacy)
    assert locator(legacy, 'legacy', 'previous') == old.parent.parent
    assert old.read_text() == '#!/bin/sh\nexit 91\n' and current.read_text() == '#!/bin/sh\nexit 92\n'

    # Native compilation failure is distinct from producer and staging failures.
    before = state(prefix, 'starfall')
    put(root, 'source/main.hon', 'main proc( invalid syntax\n')
    assert install.install(root, prefix, '--recipe', 'starfall', ok=False).returncode
    assert state(prefix, 'starfall') == before


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('compiler', type=Path)
    parser.add_argument('repository', type=Path)
    parser.add_argument('temporary', type=Path)
    args = parser.parse_args()
    fast(args.compiler.resolve(), args.repository.resolve(), args.temporary.resolve())


if __name__ == '__main__':
    main()
