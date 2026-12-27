#!/usr/bin/env python3
"""Exercise verification-helper timeout behavior without building Honey."""
import argparse
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
HELPER = Path('.omp/skills/verify-honey/scripts/verify.py')


def load_helper(path):
    spec = importlib.util.spec_from_file_location('honey_drive', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def invalid_options(path):
    outcomes = []
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        helper = root / HELPER
        helper.parent.mkdir(parents=True)
        helper.write_bytes(path.read_bytes())
        for value in ('0', '-1', 'nan', 'inf', '-inf', 'abc'):
            result = subprocess.run(
                [sys.executable, str(helper), 'execution', '--timeout=' + value],
                capture_output=True, timeout=5,
            )
            outcomes.append(result.returncode == 2 and not (root / 'build').exists())
    return all(outcomes)


def drive_timeout(path, journal_failure=False):
    module = load_helper(path)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for package in ('source', 'std', 'ffi'):
            (root / package).mkdir()
        bootstrap = root / 'bundle/build/honey'
        bootstrap.parent.mkdir(parents=True)
        for relative in ('std/build/build.hon', 'std/mem/mem.hon', 'ffi/c/stdio.hon'):
            target = bootstrap.parent.parent / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('')
        descendant = root / 'descendant.pid'
        marker = root / 'descendant-finished'
        ready = root / 'ready'
        os.mkfifo(ready)
        bootstrap.write_text(
            '#!/bin/sh\n'
            'echo started stdout\n'
            'echo started stderr >&2\n'
            f'(sleep 1.5; echo escaped > {str(marker)!r}) &\n'
            f'echo \"$!\" > {str(descendant)!r}\n'
            f'echo ready > {str(ready)!r}\n'
            'sleep 10\n'
        )
        bootstrap.chmod(0o755)
        original_mkdtemp = tempfile.mkdtemp
        created = {}

        def allocate(*args, **kwargs):
            if kwargs.get('prefix') == 'honey-verify-':
                kwargs['dir'] = root
                kind = 'scratch'
            else:
                kind = 'evidence'
            result = original_mkdtemp(*args, **kwargs)
            created[kind] = Path(result)
            return result

        error = None
        injected = False
        fixture_ready = False
        real_wait = subprocess.Popen.wait

        def observed_wait(process, timeout=None):
            nonlocal injected, fixture_ready
            if timeout is not None and not fixture_ready:
                if not select.select([ready_fd], [], [], 5)[0] or os.read(ready_fd, 64) != b'ready\n':
                    raise RuntimeError('timeout fixture did not become ready')
                fixture_ready = True
            try:
                return real_wait(process, timeout=timeout)
            except subprocess.TimeoutExpired:
                if journal_failure:
                    action = created['evidence'] / 'launch-stage1.json'
                    action.unlink()
                    action.mkdir()
                    injected = True
                raise

        started = time.monotonic()
        with contextlib.ExitStack() as resources:
            ready_fd = os.open(ready, os.O_RDWR | os.O_NONBLOCK)
            resources.callback(os.close, ready_fd)
            with patch.object(subprocess.Popen, 'wait', observed_wait), patch.object(module, '__file__', str(root / HELPER)), \
                 patch.object(module.shutil, 'which', return_value=str(bootstrap)), \
                 patch.object(module.tempfile, 'mkdtemp', side_effect=allocate), \
                 patch.object(sys, 'argv', [str(root / HELPER), 'execution', '--timeout', '0.5']), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                try:
                    module.main()
                except BaseException as caught:
                    error = caught
        elapsed = time.monotonic() - started
        evidence = created.get('evidence')
        record = {}
        streams = False
        failure = False
        clean = False
        if evidence is not None:
            record_path = evidence / 'launch-stage1.json'
            if record_path.is_file():
                record = json.loads(record_path.read_text())
            streams = all(
                (evidence / ('launch-stage1.' + stream)).exists()
                and ('started ' + stream) in (evidence / ('launch-stage1.' + stream)).read_text()
                for stream in ('stdout', 'stderr')
            )
            failure = (evidence / 'result.txt').exists() and (evidence / 'result.txt').read_text().startswith('FAIL:')
            clean = (
                'scratch' in created and not created['scratch'].exists()
                and (evidence / 'cleanup.txt').exists()
            )
        time.sleep(1.6)
        descendant_stopped = descendant.exists() and not marker.exists()
        if descendant.exists():
            try:
                os.kill(int(descendant.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass
        return {
            'fractional_timeout': isinstance(error, subprocess.TimeoutExpired) and elapsed < 3,
            'timeout_record': record.get('timed_out') is True and isinstance(record.get('status'), int) and record['status'] != 0,
            'process_group': descendant_stopped,
            'retained_streams': streams,
            'failure_cleanup': failure and clean,
            'observed_exception': type(error).__name__ if error is not None else None,
            'action_record': record,
            'observed_streams': {stream: (evidence / ('launch-stage1.' + stream)).read_text() if evidence is not None and (evidence / ('launch-stage1.' + stream)).exists() else None for stream in ('stdout', 'stderr')},
            'descendant_started': descendant.exists(),
            'journal_failure_injected': injected,
            'fixture_ready': fixture_ready,
            'preserves_timeout': isinstance(error, subprocess.TimeoutExpired),
        }


def existing_regressions(root, baseline_tests=None):
    if baseline_tests is None:
        baseline_tests = Path(__file__).resolve().parents[1] / HELPER.parent / 'test_verify.py'
    with tempfile.TemporaryDirectory() as directory:
        project = Path(directory)
        scripts = project / HELPER.parent
        scripts.mkdir(parents=True)
        (scripts / 'verify.py').write_bytes((root / HELPER).read_bytes())
        (scripts / 'test_verify.py').write_bytes(baseline_tests.read_bytes())
        result = subprocess.run(
            [sys.executable, '-m', 'unittest', 'discover', '-s', str(scripts), '-p', 'test_verify.py', '-v'],
            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'},
            cwd=project, capture_output=True, timeout=15,
        )
    return {'passed': result.returncode == 0, 'stdout': result.stdout.decode(errors='replace'), 'stderr': result.stderr.decode(errors='replace')}


def probe(root, baseline_tests=None):
    path = root / HELPER
    result = drive_timeout(path)
    result['invalid_options'] = invalid_options(path)
    result['regressions'] = existing_regressions(root, baseline_tests)
    result['checks'] = {key: result[key] for key in ('invalid_options', 'fractional_timeout', 'timeout_record', 'process_group', 'retained_streams', 'failure_cleanup')}
    result['checks']['existing_regressions'] = result['regressions']['passed']
    result['passed'] = sum(result['checks'].values())
    result['total'] = len(result['checks'])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--journal-failure', action='store_true', help='run an exploratory journal-write fault, outside the frozen score')
    parser.add_argument('--baseline-tests', type=Path, help='trusted baseline test file, never taken from the candidate checkout')
    args = parser.parse_args()
    try:
        result = drive_timeout(args.root.resolve() / HELPER, journal_failure=True) if args.journal_failure else probe(args.root.resolve(), args.baseline_tests)
    except Exception as error:
        result = {'error': f'{type(error).__name__}: {error}', 'passed': 0, 'total': 7, 'checks': {}}
    print(json.dumps(result, indent=2))
    if args.journal_failure:
        required = ('journal_failure_injected', 'preserves_timeout', 'descendant_started', 'process_group', 'failure_cleanup')
        return 0 if all(result.get(field) for field in required) else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
