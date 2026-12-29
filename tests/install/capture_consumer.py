"""Replay two live public capture descriptors without compiling their subject node."""

import json
import os
from pathlib import Path
import subprocess
import sys


def run(argv, cwd):
    result = subprocess.run([str(x) for x in argv], cwd=cwd, text=True,
                            capture_output=True, timeout=30)
    assert result.returncode == 0, (argv, result.returncode, result.stdout, result.stderr)
    return result


def capture_inside_project(capture, project):
    return capture.resolve().is_relative_to(project.resolve())


def main():
    first, second, output, orchestrator, mode, project = map(Path, sys.argv[1:])
    assert str(mode) in ('--debug', '--release')
    captures = [first, second]
    assert first.resolve() != second.resolve(), 'named captures must retain independent owners'
    descriptors = [json.loads((capture / 'capture.json').read_text()) for capture in captures]
    for index, value in enumerate(descriptors):
        assert value['version'] == 1 and value['name'] == 'app'
        assert value['target'] and isinstance(value['arguments'], list)
        root = Path(value['root'])
        source = Path(value['source'])
        discovery = Path(value['discovery_root'])
        compiler = Path(value['compiler'])
        cwd = Path(value['cwd'])
        assert root.is_dir() and discovery.is_dir() and compiler.is_file()
        assert cwd == root, 'project-local invocation cwd was not projected into the frozen root'
        assert not capture_inside_project(captures[index], project)
        assert not list(root.rglob('capture.json')), 'broad native input captured earlier capture history'
        assert source.is_file() and '# first' in source.read_text()
        assert (root / 'std').is_dir() and (root / 'ffi/generated').is_dir()
        assert 'first' in run([compiler], output).stdout, 'project-built native tool lost its frozen executable'
        emitted = run([orchestrator, 'emit-llvm', source, '--project', discovery, str(mode)], cwd)
        llvm = output / f'capture-{index}.ll'
        llvm.write_text(emitted.stdout)
        executable = output / f'capture-{index}'
        run([compiler, '-target', value['target'], *value['arguments'], llvm, '-o', executable], cwd)
        run([executable], output)
    # The first descriptor still works after replaying the second owner.
    assert 'first' in run([descriptors[0]['compiler']], output).stdout
    assert (project / 'generate.sh.count').read_text() == 'once\n'
    assert (project / 'gate.sh.count').read_text() == 'once\n'
    assert not (project / 'build/app').exists(), 'capture compiled its subject executable'
    assert not (project / 'ffi/generated').exists(), 'capture exported private generated bindings'
    (output / 'verified').write_text('both frozen captures replayed\n')
    (output / 'captures.json').write_text(json.dumps([str(path.resolve()) for path in captures]))


if __name__ == '__main__':
    if sys.argv[1] == '--check-cleanup':
        for directory in json.loads(Path(sys.argv[2]).read_text()):
            assert not os.path.lexists(directory), 'capture owner survived its completed invocation'
    else:
        main()
