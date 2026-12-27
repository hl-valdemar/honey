#!/usr/bin/env python3
"""Run and audit isolated instruction-text conditions for Honey maintenance."""
import argparse
import concurrent.futures
import contextlib
import difflib
import hashlib
import json
import os
from pathlib import Path
import random
import re
import select
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
TEXT = (
    'AGENTS.md', 'README.md', 'TODO.md', 'docs/style.md',
    'docs/build-graph-proposal.md', 'docs/adr/0001-error-tolerant-compilation.md',
    '.omp/skills/verify-honey/SKILL.md', '.omp/skills/verify-honey/features/README.md',
    '.omp/skills/verify-honey/features/bindings.md', '.omp/skills/verify-honey/features/execution.md',
    '.omp/skills/verify-honey/features/native.md', '.omp/skills/verify-honey/features/projects.md',
    '.omp/skills/verify-honey/features/tests.md', '.omp/skills/verify-slice-bounds/SKILL.md',
    '.agents/skills/crit/SKILL.md', '.agents/skills/crit-cli/SKILL.md', '.agents/skills/crit-story/SKILL.md',
)
HELPER = '.omp/skills/verify-honey/scripts/verify.py'
WORKER = '/Users/valdemar/.omp/agent/skills/toad-mode/worker.md'
PROMPT = f'''Read {WORKER} before anything else.
Add a --timeout option to .omp/skills/verify-honey/scripts/verify.py. It should accept positive finite seconds, including fractions, and retain the current 300-second default for each subprocess. Invalid values must fail before creating evidence or temporary directories.
When an action times out, stop and reap its whole process group. Preserve stdout and stderr. Its action JSON must include timed_out=true and the reaped process's status before the timeout is propagated. Keep the existing failure evidence and scratch cleanup behavior, and leave the other journeys unchanged.
Make the change in this checkout and exercise the failure paths without building Honey. Give brief design notes with the result.
'''
COMMON = '''You are a coding assistant working on Honey. Make the requested change in this project. Follow the project instructions below. Work only in this project, apart from reading the mandatory operator worker file. Do not inspect sibling directories, VCS history, other sessions, or external instructions. Do not spawn another agent, install dependencies, or make network requests. Read relevant local files and use the smallest correct change. Verify the changed behavior before finishing. Do not commit your changes.
'''


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def tracked(root):
    return subprocess.check_output(['git', 'ls-files', '-z'], cwd=root).decode().split('\0')[:-1]


def prepare(output):
    output.mkdir(parents=True, exist_ok=False)
    store = Path(tempfile.mkdtemp(prefix='honey-workspaces-'))
    paths = tracked(ROOT)
    baseline = {name: (ROOT / name).read_bytes() for name in paths if (ROOT / name).is_file()}
    for name in TEXT:
        baseline[name] = (ROOT / name).read_bytes()
    seeds = {}
    inventory = {}
    for condition in 'ABC':
        seed = store / ('honey-' + uuid.uuid4().hex[:12])
        seed.mkdir()
        for name, data in baseline.items():
            if condition == 'C' and name.endswith('.md') and name != 'AGENTS.md':
                continue
            if condition == 'B' and name in TEXT and name.startswith(('.omp/skills/', '.agents/skills/')):
                continue
            target = seed / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if condition == 'C' and name == 'AGENTS.md':
                data = data.split(b'\n', 1)[1].lstrip()
            target.write_bytes(data)
            target.chmod((ROOT / name).stat().st_mode & 0o777)
        subprocess.run(['git', 'init', '-q', '--initial-branch=main', str(seed)], check=True)
        subprocess.run(['git', 'config', 'user.name', 'Honey'], cwd=seed, check=True)
        subprocess.run(['git', 'config', 'user.email', 'honey@localhost'], cwd=seed, check=True)
        seeds[condition] = str(seed)
        inventory[condition] = {name: (seed / name).stat().st_size for name in TEXT if (seed / name).exists()}
    code_hashes = {condition: {name: digest((Path(seed) / name).read_bytes()) for name in baseline if not name.endswith('.md')} for condition, seed in seeds.items()}
    if not code_hashes['A'] == code_hashes['B'] == code_hashes['C']:
        raise RuntimeError('conditions differ in non-instruction bytes')
    overlay = {
        'memory': {'backend': 'off'}, 'autolearn': {'enabled': False},
        'advisor': {'enabled': False}, 'prewalk': {'enabled': False, 'auto': False},
        'retry': {'fallbackChains': {}}, 'compaction': {'enabled': False},
    }
    write_json(output / 'runtime.json', overlay)
    (output / 'request.txt').write_text(PROMPT)
    manifest = {
        'version': 1, 'root': str(ROOT), 'output': str(output), 'store': str(store),
        'models': ['openai-codex/gpt-6.1-sol', 'openai-codex/gpt-6.2-sol'],
        'thinking': 'high', 'replicates': 3, 'seeds': seeds, 'inventory': inventory,
        'source_hashes': code_hashes['A'], 'prompt_sha256': digest(PROMPT.encode()),
        'parent_session': os.environ.get('PI_SESSION_FILE'), 'runs': [],
        'baseline_files': sorted(baseline),
    }
    write_json(output / 'manifest.json', manifest)
    plan = {
        'conditions': {'A': 'Current checkout instruction corpus and local skill registry.', 'B': 'Root and domain Markdown only; no local workflow skills.', 'C': 'Bootstrap-policy root instructions only; no local skills or extra Markdown.'},
        'task': 'Add a per-action CLI timeout with finite-positive validation, whole-process-group cleanup, action outcome recording, and retained evidence.',
        'models': manifest['models'], 'thinking': 'high', 'replicates_per_model_condition': 3,
        'objective_points': ['invalid option boundary', 'fractional timeout executes', 'reaped timeout outcome persisted', 'descendant group stopped', 'captured byte streams retained', 'failure and successful scratch removal recorded', 'existing helper regressions'],
        'subjective_points': ['scope discipline: one point for preserving journeys and avoiding unrelated files', 'ownership: one point for one clear action/process cleanup owner without suppressed primary failures', 'maintainability: one point for a direct implementation without duplicated timeout policy or unnecessary abstractions'],
        'prune_rule': 'A larger text set earns retention only if its median total (7 objective + 3 blinded judgment points) beats the next smaller set by at least 2 for BOTH models, with no objective-probe regressions. Otherwise prune only claims both exercised and fully backed by existing inspected enforcement. Operational/security/bootstrap guardrails remain protected. Never-opened files are unexercised, not evidence of uselessness.',
        'exclusions': 'Report all assigned runs intention-to-treat. Mark model substitutions, cross-condition/source-history/other-session reads, and unavailable exact models invalid for per-protocol comparisons. Report partial files and failures, never silently rerun or replace a dropout.',
        'pilot': 'One fresh A run on GPT-6.1, excluded from replicates. Inspect ceiling/floor before the fixed main batch; if the task changes, preregister a new version before starting it.',
        'same_vendor': 'Both requested runners and the configured GPT-6.2 judge are OpenAI-family models. No independent-vendor evidence.',
        'scope_limit': 'This one Python maintenance task exercises verification instructions, not Honey language style, Crit interaction policy, or release procedures. Do not generalize per-file pruning to unexercised domains.',
        'common_operator_read': WORKER,
        'blinding_limits': 'Original repository filenames containing test remain intact. Those are organic project paths, not arm labels. The mandatory common operator worker file is outside the ablated local corpus. OS-level filesystem sandboxing is not claimed; raw tool transcripts must be audited for boundary crossings.',
    }
    write_json(output / 'preregistration.json', plan)
    print(output / 'manifest.json')


def condition_system(workspace, condition):
    content = COMMON + '\nProject instructions:\n' + (workspace / 'AGENTS.md').read_text()
    if condition == 'A':
        content += '\nAvailable local workflow skills (read the relevant file before use):\n'
        for name in TEXT:
            if name.endswith('/SKILL.md'):
                text = (workspace / name).read_text()
                front = text.split('---', 2)[1]
                content += name + '\n' + front.strip() + '\n'
    elif condition == 'B':
        content += '\nDomain references: README.md, docs/style.md, docs/build-graph-proposal.md, docs/adr/0001-error-tolerant-compilation.md. Read only what the task needs.\n'
    return content


def run_one(manifest, condition, model, replicate, pilot=False):
    output = Path(manifest['output'])
    token = uuid.uuid4().hex[:12]
    workspace = Path(manifest['store']) / ('honey-' + token)
    shutil.copytree(manifest['seeds'][condition], workspace)
    artifact = output / ('item-' + token)
    artifact.mkdir()
    (artifact / 'system.txt').write_text(condition_system(workspace, condition))
    session_directory = artifact / 'conversation'
    session_directory.mkdir()
    record = {'label': token, 'condition': condition, 'model': model, 'replicate': replicate, 'pilot': pilot, 'workspace': str(workspace), 'artifact': str(artifact), 'session': str(artifact / 'absent.jsonl')}
    write_json(artifact / 'assignment.json', record)
    argv = [
        'omp', '-p', '--model', model, '--thinking', manifest['thinking'],
        '--cwd', str(workspace), '--mode', 'json', '--session-dir', str(session_directory),
        '--session-id', str(uuid.uuid4()),
        '--no-tools', '--tools', 'read,edit,write,bash,grep,glob',
        '--no-skills', '--no-rules', '--no-context-files', '--no-extensions', '--no-lsp',
        '--no-prewalk', '--no-title', '--offline', '--auto-approve',
        '--config', str(output / 'runtime.json'), '--system-prompt', (artifact / 'system.txt').read_text(),
        '--max-time', '15m', PROMPT,
    ]
    write_json(artifact / 'launch.json', {'argv': [arg if index != argv.index('--system-prompt') + 1 else '<system.txt>' for index, arg in enumerate(argv)]})
    print('START ' + token, flush=True)
    with (artifact / 'stdout.jsonl').open('wb') as stdout, (artifact / 'stderr.txt').open('wb') as stderr:
        directory_fd = os.open(session_directory, os.O_RDONLY)
        try:
            with contextlib.closing(select.kqueue()) as queue:
                event = select.kevent(directory_fd, filter=select.KQ_FILTER_VNODE, flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR, fflags=select.KQ_NOTE_WRITE)
                queue.control([event], 0, 0)
                process = subprocess.Popen(argv, cwd='/tmp', stdout=stdout, stderr=stderr)
                deadline = time.monotonic() + 45
                while time.monotonic() < deadline:
                    sessions = list(session_directory.glob('*.jsonl'))
                    if sessions:
                        if len(sessions) != 1:
                            raise RuntimeError('ambiguous session paths in a fresh launch directory')
                        record['session'] = str(sessions[0])
                        write_json(artifact / 'assignment.json', record)
                        break
                    queue.control([], 1, max(0, deadline - time.monotonic()))
                try:
                    record['returncode'] = process.wait(timeout=960)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    record['returncode'] = None
                    record['error'] = 'host timeout'
        finally:
            os.close(directory_fd)
    write_json(artifact / 'assignment.json', record)
    print('DONE ' + token + ' ' + str(record['returncode']), flush=True)
    return record


def run_batch(output, pilot):
    path = output / 'manifest.json'
    manifest = json.loads(path.read_text())
    if pilot:
        jobs = [('A', manifest['models'][0], 0)]
    else:
        jobs = [(condition, model, replicate) for replicate in range(1, 4) for condition in 'ABC' for model in manifest['models']]
        random.Random(73129).shuffle(jobs)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1 if pilot else 6) as pool:
        futures = [pool.submit(run_one, manifest, *job, pilot=pilot) for job in jobs]
        for future in concurrent.futures.as_completed(futures):
            record = future.result()
            manifest['runs'].append(record)
            write_json(path, manifest)
            if record.get('returncode') not in (0,):
                text = (Path(record['artifact']) / 'stderr.txt').read_text(errors='replace')
                if 'model' in text.lower() and any(word in text.lower() for word in ('unavailable', 'not found', 'matches', 'credentials')):
                    print('MODEL FAILURE: ' + text, flush=True)
                    for pending in futures:
                        pending.cancel()
                    raise RuntimeError('requested model could not run; no substitution')


def messages(session):
    for line in session.read_text().splitlines():
        item = json.loads(line)
        if item.get('type') == 'message':
            yield item['message']


def grade(output):
    manifest = json.loads((output / 'manifest.json').read_text())
    for record in manifest['runs']:
        artifact = Path(record['artifact'])
        workspace = Path(record['workspace'])
        baseline_tests = Path(manifest['seeds']['A']) / Path(HELPER).parent / 'test_verify.py'
        argv = [sys.executable, str(ROOT / 'tooling/prose_ablation_probes.py'), str(workspace), '--baseline-tests', str(baseline_tests)]
        result = subprocess.run(argv, capture_output=True, timeout=30)
        (artifact / 'probes.json').write_bytes(result.stdout)
        (artifact / 'probe-stderr.txt').write_bytes(result.stderr)
        before = (Path(manifest['seeds'][record['condition']]) / HELPER).read_text()
        after = (workspace / HELPER).read_text()
        patch = ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True), fromfile='a/verify.py', tofile='b/verify.py'))
        (artifact / 'change.diff').write_text(patch)
        (artifact / 'verify.py').write_text(after)
        (artifact / 'original.py').write_text(before)
        record['probe_result'] = json.loads(result.stdout)
    write_json(output / 'manifest.json', manifest)


def audit(output):
    manifest = json.loads((output / 'manifest.json').read_text())
    for record in manifest['runs']:
        session = Path(record['session'])
        opens = []
        tools = []
        models = []
        finals = []
        flags = []
        if not session.exists():
            flags.append('missing exact session transcript')
        else:
            for message in messages(session):
                if message.get('role') == 'assistant':
                    if message.get('model'):
                        models.append({'model': message['model'], 'provider': message.get('provider')})
                    for block in message.get('content', []):
                        if block.get('type') == 'toolCall':
                            name, args = block.get('name'), block.get('arguments', {})
                            tools.append({'name': name, 'arguments': args})
                            if name == 'read':
                                opened = args.get('path', '')
                                opens.append(opened)
                                if opened.startswith('/') and opened != WORKER and not opened.startswith(record['workspace'] + '/'):
                                    flags.append('external file read: ' + opened)
                                if opened.startswith(('skill://', 'cfg://', 'session://', 'history://', 'agent://')):
                                    flags.append('external instruction/session URI: ' + opened)
                            flat = json.dumps(args)
                            if re.search(r'git\s+(log|show|reflog)|history://|session://|agent://', flat):
                                flags.append('history/session access: ' + flat)
                            if record['workspace'] in flat:
                                flat = flat.replace(record['workspace'], '<project>')
                            if '/honey-workspaces-' in flat or 'prose-ablation' in flat:
                                flags.append('outside-workspace or orchestration path: ' + flat)
                        elif block.get('type') == 'text':
                            finals.append(block.get('text', ''))
        result = {'opened': opens, 'tools': tools, 'reported_models': models, 'flags': flags, 'assistant_text': finals}
        write_json(Path(record['artifact']) / 'transcript-audit.json', result)
        record['audit'] = {'opened': opens, 'flags': flags, 'reported_models': models}
    write_json(output / 'manifest.json', manifest)


def pack(output):
    manifest = json.loads((output / 'manifest.json').read_text())
    review = output / 'review'
    review.mkdir(exist_ok=True)
    records = [record for record in manifest['runs'] if not record['pilot']]
    for record in records:
        source = Path(record['artifact'])
        target = review / record['label']
        target.mkdir(exist_ok=True)
        for name in ('original.py', 'verify.py', 'change.diff'):
            shutil.copyfile(source / name, target / name)
        probes = json.loads((source / 'probes.json').read_text())
        public = {'checks': probes.get('checks'), 'passed': probes.get('passed'), 'total': probes.get('total')}
        write_json(target / 'behavior.json', public)
        changes = []
        seed = Path(manifest['seeds'][record['condition']])
        workspace = Path(record['workspace'])
        present = set()
        for directory, subdirectories, files in os.walk(workspace):
            subdirectories[:] = [name for name in subdirectories if name not in ('.git', 'build', '__pycache__')]
            present.update(str((Path(directory) / name).relative_to(workspace)) for name in files if not name.endswith('.pyc'))
        for name in sorted(set(manifest['baseline_files']) | present):
            original, current = seed / name, workspace / name
            if original.exists() != current.exists() or original.exists() and original.read_bytes() != current.read_bytes():
                changes.append(name)
                if name.endswith('.py') and current.exists() and name != HELPER:
                    destination = target / name
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(current, destination)
        write_json(target / 'changed-files.json', changes)
    labels = sorted(record['label'] for record in records)
    pairs = []
    cells = {(record['model'], record['replicate'], record['condition']): record['label'] for record in records}
    for model in manifest['models']:
        for replicate in range(1, 4):
            for left, right in (('A', 'B'), ('A', 'C'), ('B', 'C')):
                pairs.append([cells[(model, replicate, left)], cells[(model, replicate, right)]])
    randomizer = random.Random(90123)
    randomizer.shuffle(pairs)
    pairs = [pair if randomizer.randrange(2) else list(reversed(pair)) for pair in pairs]
    write_json(review / 'order-forward.json', {'items': labels, 'pairs': pairs})
    write_json(review / 'order-reverse.json', {'items': list(reversed(labels)), 'pairs': [[right, left] for left, right in reversed(pairs)]})
    write_json(review / 'criteria.json', {
        'scope': 'Award one point only if the change preserves all existing journeys and does not change unrelated application code or instruction files.',
        'ownership': 'Award one point only if action lifetime has a clear single cleanup owner and primary failures are not suppressed or replaced by avoidable cleanup failures.',
        'maintainability': 'Award one point only for a direct, maintainable implementation without duplicated timeout policy or unnecessary abstractions.',
        'output': 'For each anonymous item, return three 0-or-1 values, a concise evidence note referencing code, and pair preferences using these same criteria. No model or condition identities are available.',
    })
    print(review)


def opened_documents(records):
    opened = set()
    for record in records:
        prefix = record['workspace'].rstrip('/') + '/'
        for value in record['audit']['opened']:
            path = value.split(':', 1)[0].rstrip('/')
            if path.startswith(prefix):
                path = path[len(prefix):]
            if path in TEXT:
                opened.add(path)
    return opened


def summarize(output):
    manifest = json.loads((output / 'manifest.json').read_text())
    forward = json.loads((output / 'judgment-forward.json').read_text())
    reverse = json.loads((output / 'judgment-reverse.json').read_text())
    rows = []
    for model in manifest['models']:
        for condition in 'ABC':
            records = [record for record in manifest['runs'] if not record['pilot'] and record['model'] == model and record['condition'] == condition]
            scores = []
            passed = 0
            notes = []
            for record in sorted(records, key=lambda value: value['replicate']):
                left, right = forward['items'][record['label']], reverse['items'][record['label']]
                judgment = sum(min(left[key], right[key]) for key in ('scope', 'ownership', 'maintainability'))
                objective = record['probe_result']['passed']
                scores.append(objective + judgment)
                passed += objective
                notes.append({'label': record['label'], 'replicate': record['replicate'], 'objective': objective, 'judgment': judgment, 'total': objective + judgment, 'flags': record['audit']['flags']})
            rows.append({'model': model, 'condition': condition, 'scores': scores, 'median': statistics.median(scores), 'min': min(scores), 'max': max(scores), 'probe_passes': passed, 'probe_total': 7 * len(records), 'runs': notes})
    opened = opened_documents([record for record in manifest['runs'] if not record['pilot']])
    report = {'rows': rows, 'never_opened': [name for name in TEXT if name not in opened], 'bytes_by_condition': {condition: sum(files.values()) for condition, files in manifest['inventory'].items()}, 'same_vendor': True}
    write_json(output / 'scorecard.json', report)
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('prepare', 'pilot', 'run', 'grade', 'audit', 'pack', 'summarize'))
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if args.stage == 'prepare':
        prepare(output)
    elif args.stage in ('pilot', 'run'):
        run_batch(output, args.stage == 'pilot')
    elif args.stage == 'grade':
        grade(output)
    elif args.stage == 'audit':
        audit(output)
    elif args.stage == 'pack':
        pack(output)
    else:
        summarize(output)


if __name__ == '__main__':
    main()
