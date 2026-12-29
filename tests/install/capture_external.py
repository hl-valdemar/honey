"""Exercise broad captures, native cwd, and an external tool's sibling dependency."""

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import sys

from installation import configure, project, put, run


def consume(capture, output, orchestrator, original, invocation_cwd, project_root):
    value = json.loads((capture / 'capture.json').read_text())
    assert value['version'] == 1
    frozen = Path(value['root'])
    cwd = Path(value['cwd'])
    compiler = Path(value['compiler'])
    assert compiler.samefile(original), 'configured external wrapper was relocated away from its sibling'
    assert not capture.resolve().is_relative_to(project_root.resolve()), 'capture owner is inside a scanned project tree'
    assert not list(frozen.rglob('capture.json')), 'broad input copied earlier capture owners'
    if invocation_cwd.is_relative_to(project_root):
        assert cwd == frozen / invocation_cwd.relative_to(project_root), 'native cwd lost its project-relative position'
    else:
        assert cwd == invocation_cwd, 'explicit external cwd was not preserved'
    llvm = output / 'app.ll'
    llvm.write_text(run([orchestrator, 'emit-llvm', value['source'], '--project', value['discovery_root']],
                        cwd=cwd).stdout)
    executable = output / 'replayed'
    run([compiler, '-target', value['target'], *value['arguments'], llvm, '-o', executable], cwd=cwd)
    result = run([executable], cwd=output)
    assert not result.stdout and not result.stderr
    assert not (project_root / 'build/app').exists(), 'capture compiled its subject'
    (output / 'verified').write_text('external sibling and native cwd verified\n')
    (output / 'capture-owner').write_text(str(capture.resolve()))


def exercise(compiler, repository, temporary):
    root = project(temporary / 'external native project', repository)
    put(root, 'source/main.hon', 'answer c_func() c_int\nmain proc() i32 { return i32(answer()) - 42 }\n')
    put(root, 'native/answer.c', 'int answer(void) { return CAPTURE_CWD_MARKER; }\n')
    # The invocation starts below the project root, so cwd cannot be replaced with root.
    project_cwd = root / 'invocation'
    put(project_cwd, 'native/config.h', '#define CAPTURE_CWD_MARKER 42\n')
    external_cwd = temporary / 'external native cwd'
    put(external_cwd, 'native/config.h', '#define CAPTURE_CWD_MARKER 42\n')
    clang = shutil.which('clang')
    assert clang, 'capture replay requires clang'
    # Deliberately keep this external tool under the project prefix. Origin, not a
    # system-directory whitelist, determines whether its resolved path stays external.
    wrapper = put(root, 'toolchain/compiler-wrapper',
                  '#!/bin/sh\nexec "$(dirname "$0")/compiler-sibling" "$@"\n', 0o755)
    sibling = put(root, 'toolchain/compiler-sibling',
                  '#!/bin/sh\nprintf "invoked\\n" >> "$0.count"\nexec ' + shlex.quote(clang) + ' "$@"\n', 0o755)
    script = Path(__file__).resolve()
    literal = lambda path: json.dumps(str(path), ensure_ascii=False)
    body = '''    try build.project(b, { tools = { clang = build.external(WRAPPER) } })
    src :: try build.source(b, {
        name = "app", root = build.tree("source"),
        native = { inputs = &[build.file("native/answer.c")], includes = &[build.tree(".")], flags = &["-include", "native/config.h"] },
    })
    app :: try build.executable(b, { name = "app", source = src })
    frozen :: try build.capture(b, { name = "broad", executable = app })
    _ = try build.generate(b, {
        name = "verified", default = true, outputs = &["verified", "capture-owner"],
        command = { tool = build.external("python3"), args = &[
            build.path(build.file(SCRIPT)), build.arg("consume"), build.path(build.capture_ref(frozen)),
            build.destination(), build.path(build.file(ORCHESTRATOR)), build.path(build.file(WRAPPER)),
            build.arg(CWD), build.path(build.tree(".")),
        ] },
    })
'''
    for index, cwd in enumerate((project_cwd, external_cwd, project_cwd)):
        configure(root, body.replace('WRAPPER', literal(wrapper)).replace('SCRIPT', literal(script))
                  .replace('ORCHESTRATOR', literal(compiler)).replace('CWD', literal(cwd)))
        run([compiler, 'build', '--project', root, '--debug' if index == 0 else '--release'], cwd=cwd)
        output = root / 'build/verified'
        assert (output / 'verified').read_text() == 'external sibling and native cwd verified\n'
        assert not os.path.lexists((output / 'capture-owner').read_text()), 'completed invocation retained its private capture'
        assert Path(str(sibling) + '.count').read_text(), 'external native wrapper never executed its sibling'


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'consume':
        consume(*map(Path, sys.argv[2:]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('compiler', type=Path)
    parser.add_argument('repository', type=Path)
    parser.add_argument('temporary', type=Path)
    args = parser.parse_args()
    exercise(args.compiler.resolve(), args.repository.resolve(), args.temporary.resolve())


if __name__ == '__main__':
    main()
