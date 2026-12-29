"""Check rejected selfhost CLI inputs only; these tools are never compiler acceptance."""

import argparse
import os
from pathlib import Path
import sys

from installation import put, run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('temporary', type=Path)
    args = parser.parse_args()
    root = args.temporary.resolve()
    repository = root / 'repository'
    for directory in ('source', 'std', 'ffi'):
        (repository / directory).mkdir(parents=True)
    orchestrator = put(root, 'adopting-orchestrator', '#!/bin/sh\nexit 61\n', 0o755)
    script = Path(__file__).with_name('selfhost.py')
    cases = (
        (root / 'escaping retained', 'retained executable escapes its distribution'),
        (root / 'same-identity retained', 'retained compiler is the adopting orchestrator by filesystem identity'),
        (repository / 'build/generated retained', 'build outputs are not retained compilers'),
    )
    for index, (retained, diagnostic) in enumerate(cases):
        for directory in ('bin', 'std', 'ffi'):
            (retained / directory).mkdir(parents=True)
        executable = retained / 'bin/honey'
        if index == 0:
            executable.symlink_to(orchestrator)
        elif index == 1:
            os.link(orchestrator, executable)
        else:
            put(retained, 'bin/honey', '#!/bin/sh\nexit 62\n', 0o755)
        workspace = root / f'empty acceptance workspace {index}'
        result = run([sys.executable, script, '--compiler', orchestrator,
                      '--repository', repository, '--retained', retained, '--workspace', workspace],
                     cwd=root, ok=False)
        assert result.returncode and diagnostic in result.stderr, result.stderr
        assert not (workspace / 'compiler checkout').exists(), 'invalid retained input reached compiler preparation'

    recipe_pin = root / 'recipe retained'
    expected_pin = root / 'verifier expected retained'
    recipe_pin.mkdir()
    expected_pin.mkdir()
    output = root / 'empty distribution'
    capture = root / 'unread capture'
    output.mkdir()
    capture.mkdir()
    driver = Path(__file__).resolve().parents[2] / 'tooling/compiler_distribution.py'
    result = run([sys.executable, driver, 'assemble', capture, recipe_pin, output, '--release'],
                 cwd=root, env={**os.environ, 'HONEY_VERIFY_BOOTSTRAP_PIN': str(expected_pin)}, ok=False)
    assert result.returncode and 'bootstrap pin mismatch' in result.stderr, result.stderr
    assert str(recipe_pin) in result.stderr and str(expected_pin) in result.stderr, result.stderr
    assert not any(output.iterdir()), 'a mismatched recipe pin reached distribution preparation'


if __name__ == '__main__':
    main()
