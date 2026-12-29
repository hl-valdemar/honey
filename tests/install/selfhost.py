"""Run the full retained-distribution compiler installation acceptance explicitly.

This is deliberately separate from the fast installation suite. It never substitutes
an active launcher or a tiny stand-in for the retained compiler distribution.
"""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import shlex

from installation import configure, locator, put, recipe, run, state


def fingerprint(root):
    result = {}
    for path in sorted(root.rglob('*')):
        name = str(path.relative_to(root))
        if path.is_symlink():
            result[name] = ('link', os.readlink(path))
        elif path.is_file():
            result[name] = (path.stat().st_mode, hashlib.sha256(path.read_bytes()).hexdigest())
    return result


def require_retained(compiler, repository, retained, workspace):
    executable = retained / 'bin/honey'
    assert executable.is_file() and os.access(executable, os.X_OK), 'retain an executable bin/honey'
    resolved = executable.resolve(strict=True)
    assert resolved.is_relative_to(retained.resolve()), 'retained executable escapes its distribution'
    assert not resolved.samefile(compiler), 'retained compiler is the adopting orchestrator by filesystem identity'
    assert not resolved.is_relative_to((repository / 'build').resolve()), 'build outputs are not retained compilers'
    assert not resolved.is_relative_to(workspace.resolve()), 'fixture-generated candidates are not retained compilers'
    assert (retained / 'std').is_dir() and (retained / 'ffi').is_dir(), 'retain matching libraries'


def acceptance(compiler, repository, retained, workspace, mode):
    require_retained(compiler, repository, retained, workspace)
    before_pin = fingerprint(retained)
    original_compiler = hashlib.sha256(compiler.read_bytes()).hexdigest()
    checkout = workspace / 'compiler checkout'
    checkout.mkdir()
    for package in ('source', 'std', 'ffi'):
        shutil.copytree(repository / package, checkout / package,
                        ignore=shutil.ignore_patterns('*.test.hon', '*.test.bro'))
    put(checkout, 'native/dependency.h', 'enum { NATIVE_MARKER = 42 };\n')
    put(checkout, 'native/cwd-required.h', '#define HONEY_CAPTURE_CWD_MARKER 42\n')
    native_compiler = shutil.which('clang')
    assert native_compiler, 'native acceptance requires clang'
    wrapper = put(checkout, 'toolchain/compiler-wrapper',
                  '#!/bin/sh\nexec "$(dirname "$0")/compiler-sibling" "$@"\n', 0o755)
    sibling = put(checkout, 'toolchain/compiler-sibling',
                  '#!/bin/sh\nprintf "invoked\\n" >> "$0.count"\nexec ' +
                  shlex.quote(native_compiler) + ' "$@"\n', 0o755)
    native_llvm = 'define i32 @snapshot_native_marker() {\nentry:\n    ret i32 42\n}\n'
    native_input = put(checkout, 'stage1.ll', native_llvm)
    put(checkout, 'ffi/__c_types/vendored.hon', 'VendoredRecord :: c_struct { value c_int }\n')
    put(checkout, 'ffi/vendored/vendored.hon', 'vendored__c_types :: import "@ffi/__c_types"\nVendoredRecord :: alias vendored__c_types.VendoredRecord\n')
    shared = workspace / 'external shared package'
    put(shared, 'shared.hon', 'answer proc() c_int { return 42 }\n')
    (checkout / 'shared').symlink_to(shared, target_is_directory=True)
    put(checkout, 'producer.sh', r'''set -eu
test ! -e "$0.count"
printf '1\n' > "$0.count"
cp -R "$2/." "$1/"
printf 'enum { BOOTSTRAP_MARKER = 42 };\ntypedef struct BootstrapRecord { int value; } BootstrapRecord;\nint bootstrap_test(void);\n' > "$1/bootstrap.h"
printf 'import "@ffi/bootstrap_bindings"\nimport "@ffi/vendored"\nshared :: import "@shared"\nbootstrap_marker :: bootstrap_bindings.BOOTSTRAP_MARKER\nsnapshot_native_marker c_func() c_int\nbootstrap_records proc() bool {\n    private :: bootstrap_bindings.BootstrapRecord{ value = 40 }\n    ordinary :: vendored.VendoredRecord{ value = 2 }\n    return private.value + ordinary.value == shared.answer()\n}\n' > "$1/bootstrap_marker.hon"
printf 'import "@std/testing"\nimport "@ffi/bootstrap_bindings"\nbootstrap_binding test {\n    try testing.expect(bootstrap_marker == 42)\n    try testing.expect(bootstrap_bindings.bootstrap_test() == 42)\n    try testing.expect(bootstrap_records())\n    try testing.expect(snapshot_native_marker() == 42)\n}\n' > "$1/bootstrap_marker.test.hon"
printf '#if HONEY_CAPTURE_CWD_MARKER != 42\n#error missing native cwd header\n#endif\n#include "bootstrap.h"\n#include "dependency.h"\n#include <stdio.h>\n#include <stdlib.h>\nint bootstrap_test(void) { FILE *f = fopen(getenv("INSTALL_TEST_MARKER"), "w"); if (!f) return -1; fputs("tested", f); fputc(10, f); fclose(f); return NATIVE_MARKER; }\n' > "$1/bootstrap.c"
''')
    put(checkout, 'gate.sh', 'set -eu\ntest ! -e "$0.count"\nprintf "gated\\n" > "$0.count"\n')
    put(checkout, 'unrelated/failure.test.hon', 'import "@std/testing"\nunrelated_failure test { try testing.expect(false) }\n')
    driver = repository / 'tooling/compiler_distribution.py'
    assert driver.is_file(), driver
    # JSON string quoting is also valid for these Honey path literals.
    import json
    driver_ref = json.dumps(str(driver))
    retained_ref = json.dumps(str(retained))
    body = '''    generated :: try build.generate(b, {
        name = "compiler-source", outputs = &["bootstrap_marker.hon", "bootstrap_marker.test.hon", "bootstrap.h", "bootstrap.c"],
        inputs = &[build.tree("source"), build.file("producer.sh")],
        command = { tool = build.external("/bin/sh"), args = &[build.path(build.file("producer.sh")), build.destination(), build.path(build.tree("source"))] },
    })
    bindings :: try build.translate_c(b, { name = "bootstrap_bindings", headers = &[build.output(generated, "bootstrap.h")], selection = .all{} })
    src :: try build.source(b, { name = "compiler", root = build.artifact(generated), bindings = &[bindings], native = { includes = &[build.tree("native")], inputs = &[build.output(generated, "bootstrap.c"), build.file("stage1.ll")], flags = &["-include", "native/cwd-required.h"] } })
    unrelated :: try build.source(b, { name = "unrelated", root = build.tree("unrelated") })
    _ = try build.test_suite(b, { name = "unrelated-failure", source = unrelated })
    _ = try build.check(b, { name = "unrelated-command", command = { tool = build.external("honey_missing_unused_check") } })
    gate :: try build.check(b, { name = "compiler-gate", command = { tool = build.external("/bin/sh"), args = &[build.path(build.file("gate.sh"))] } })
    compiler :: try build.executable(b, { name = "honey-stage1", source = src, checks = &[gate] })
    _ = try build.generate(b, { name = "default-files", default = true, outputs = &["unused"], command = { tool = build.external("must-not-run-during-install") } })
    frozen :: try build.capture(b, { name = "compiler-inputs", executable = compiler })
'''
    distribution = f'''    retained :: build.tree({retained_ref})
    driver :: build.file({driver_ref})
    distribution :: try build.generate(b, {{
        name = "compiler-distribution", outputs = &["bin/honey"], inputs = &[build.capture_ref(frozen), retained, driver],
        command = {{ tool = build.external("python3"), args = &[
            build.path(driver), build.arg("assemble"), build.path(build.capture_ref(frozen)), build.path(retained), build.destination(), build.mode(),
        ] }},
    }})
    try build.install(b, {{
        name = "honey-stage1", default = true, version = "selfhost-fixture",
        payload = &[{{ source = build.artifact(distribution), destination = "." }}], entrypoint = "bin/honey",
        validate = &[{{ tool = build.external("python3"), args = &[
            .path{{driver}}, .text{{"accept"}}, .candidate_path{{"."}}, .path{{build.capture_ref(frozen)}}, .workspace{{}}, .mode{{}},
        ], timeout_seconds = 1800 }}],
    }})'''
    body = '    try build.project(b, { tools = { clang = build.external(' + json.dumps(str(wrapper)) + ') } })\n' + body
    configure(checkout, body + distribution)
    prefix = workspace / 'user prefix'
    marker = workspace / 'selected-source-tested'
    env = dict(os.environ, INSTALL_TEST_MARKER=str(marker))

    def install(orchestrator):
        return run([orchestrator, 'install', '--project', checkout, '--prefix', prefix, mode],
                   cwd=checkout, env=env, timeout=1800)

    def prepared_once():
        assert (checkout / 'producer.sh.count').read_text() == '1\n'
        assert (checkout / 'gate.sh.count').read_text() == 'gated\n'
        assert marker.read_text() == 'tested\n', 'candidate source acceptance did not execute generated native/FFI test'
        assert not (checkout / 'ffi/bootstrap_bindings').exists(), 'private bindings leaked into project ffi'
        assert Path(str(sibling) + '.count').read_text(), 'external native wrapper never reached its sibling'
        (checkout / 'producer.sh.count').unlink()
        (checkout / 'gate.sh.count').unlink()
        marker.unlink()

    install(compiler)
    prepared_once()
    first = locator(prefix, 'honey-stage1')
    assert (first / 'std/build/build.hon').is_file()
    assert (first / 'ffi/bootstrap_bindings').is_dir()
    assert (first / 'ffi/vendored').is_dir()
    launcher = prefix / 'bin/honey-stage1'
    external = workspace / 'external compiler'
    shutil.copytree(checkout / 'build/compiler-source', external)
    put(external, 'build.hon', '')
    config = checkout / 'build.hon'
    config.write_text(config.read_text().replace('root = build.artifact(generated)', 'root = build.tree("../external compiler")'))
    install(launcher)
    prepared_once()
    second = locator(prefix, 'honey-stage1')
    assert second != first and locator(prefix, 'honey-stage1', 'previous') == first
    assert native_input.read_text() == native_llvm
    assert (first / 'bin/honey').is_file(), 'upgrade removed previous compiler'
    before_failure = state(prefix, 'honey-stage1')
    # This negative tool is not selfhost acceptance: it deterministically rejects the real
    # retained-emission phase after capture, with matching libraries and an existing executable.
    rejecting = workspace / 'rejecting retained distribution'
    for library in ('std', 'ffi'):
        shutil.copytree(retained / library, rejecting / library, symlinks=True)
        assert fingerprint(rejecting / library) == fingerprint(retained / library)
    rejection_marker = workspace / 'retained-emission-rejected'
    put(rejecting, 'bin/honey',
        '#!/bin/sh\nset -eu\ntest "$1" = emit-llvm\ntest -e "$2"\n'
        'printf "retained-emission-rejected\\n" > ' + shlex.quote(str(rejection_marker)) +
        '\nprintf "fixture retained emission rejected\\n" >&2\nexit 87\n', 0o755)
    config.write_text(config.read_text().replace(retained_ref, json.dumps(str(rejecting))))
    failed = run([compiler, 'install', '--project', checkout, '--prefix', prefix, mode],
                 cwd=checkout, env=env, ok=False, timeout=1800)
    assert failed.returncode and 'fixture retained emission rejected' in failed.stdout + failed.stderr
    assert rejection_marker.read_text() == 'retained-emission-rejected\n', 'retained rejection executable never ran'
    assert (checkout / 'producer.sh.count').read_text() == '1\n'
    assert (checkout / 'gate.sh.count').read_text() == 'gated\n'
    assert not marker.exists(), 'negative retained emission unexpectedly reached staged source acceptance'
    assert state(prefix, 'honey-stage1') == before_failure, 'rejected retained emission changed active or previous'
    # Corrupt only the newer disposable compiler. Rollback must use no candidate code or configuration.
    (second / 'bin/honey').write_text('broken compiler payload\n')
    run([first / 'bin/honey', 'install', '--rollback', 'honey-stage1', '--prefix', prefix], cwd=workspace, env=env)
    assert locator(prefix, 'honey-stage1') == first and locator(prefix, 'honey-stage1', 'previous') == second
    application = workspace / 'installed project'
    run([launcher, 'new', application], cwd=workspace)
    run([launcher, 'build', application, mode], cwd=workspace)
    native = run([application / 'build/app'], cwd=workspace)
    assert native.returncode == 0 and not native.stdout and not native.stderr
    interpreted = run([launcher, 'run', application / 'source'], cwd=workspace)
    assert interpreted.returncode == 0 and not interpreted.stdout and not interpreted.stderr
    unregistered = run([launcher, 'install', '--project', application, '--prefix', prefix], cwd=workspace, ok=False)
    assert unregistered.returncode == 2, 'new projects implicitly registered installation'
    configure(application, '''    src :: try build.source(b, { name = "app", root = build.tree("source") })
    app :: try build.executable(b, { name = "app", source = src })
''' + recipe(name='app', source='build.artifact(app)', destination='bin/app', entrypoint='bin/app', mode='preserve_execute'))
    run([launcher, 'install', '--project', application, '--prefix', prefix, mode], cwd=workspace, timeout=300)
    run([prefix / 'bin/app'], cwd=workspace)
    assert fingerprint(retained) == before_pin, 'retained supporting distribution changed'
    assert hashlib.sha256(compiler.read_bytes()).hexdigest() == original_compiler, 'orchestrator changed'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--repository', type=Path, required=True)
    parser.add_argument('--retained', type=Path, required=True)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--mode', choices=['debug', 'release'], default='release')
    args = parser.parse_args()
    args.workspace.mkdir(parents=True, exist_ok=True)
    assert not any(args.workspace.iterdir()), 'acceptance workspace must be empty'
    acceptance(args.compiler.resolve(), args.repository.resolve(), args.retained.resolve(),
               args.workspace.resolve(), '--' + args.mode)


if __name__ == '__main__':
    main()
