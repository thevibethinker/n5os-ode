"""Unified close transaction: scoped evidence, reversible actions, local commit and truthful receipt."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import actions, git_ops
from .safety import CloseError, atomic, file_state, fingerprint, git_state, identifier, load, run, safe_path, save, scan

DOMAINS = ('session', 'project', 'builds', 'tasks', 'knowledge', 'content_library', 'crm')
DISPOSITIONS = {'updated', 'unchanged', 'not-applicable', 'proposed', 'pending-approval', 'unavailable', 'failed'}
SIGNALS = {'thread': 'conversation-closed', 'drop': 'worker-deposit-complete', 'build': 'build-close-verified'}


def evidence(root: Path, refs: list[dict]) -> list[dict]:
    """Verify content-bound local readback evidence; never dereference external URLs."""
    for ref in refs:
        if not ref.get('sha256') or file_state(root, ref['path'])['sha256'] != ref['sha256']:
            raise CloseError('Missing or changed evidence file')
    return refs


def build_binding(root: Path, manifest: dict) -> dict:
    context, build = manifest['context'], manifest.get('build')
    if context == 'thread':
        if build:
            raise CloseError('Thread cannot carry build finalization; use the owning build mode')
        return {'status': 'not-applicable'}
    if not isinstance(build, dict):
        raise CloseError('Explicit build identity required')
    slug = identifier(build['slug'])
    relative = f'N5/builds/{slug}/meta.json'
    if file_state(root, relative)['sha256'] != build.get('meta_sha256'):
        raise CloseError('Build identity/state changed')
    meta = load(safe_path(root, relative))
    if context == 'drop':
        drop = identifier(build['drop_id'])
        assigned = meta.get('drops', {}).get(drop, {})
        if assigned.get('conversation_id') != manifest['session']:
            raise CloseError('Worker identity does not match assigned drop')
        return {'status': 'parent-unchanged', 'slug': slug, 'drop_id': drop, 'meta_sha256': build['meta_sha256']}
    if meta.get('orchestrator_convo_id') != manifest['session']:
        raise CloseError('Only owning orchestrator may close build')
    if meta.get('status') not in {'complete', 'closed', 'finalized'}:
        raise CloseError('Build is active/partial/failed; finalize actual work first')
    if not meta.get('drops') or any(d.get('status') not in {'complete', 'completed', 'done'} for d in meta['drops'].values()):
        raise CloseError('Build has missing or incomplete drops')
    for drop in meta['drops']:
        identifier(drop)
        deposit = load(safe_path(root, f'N5/builds/{slug}/deposits/{drop}.json'))
        if deposit.get('status') != 'complete' or deposit.get('drop_id') != drop:
            raise CloseError('Missing/incomplete build deposit')
    if not build.get('finalization_evidence'):
        raise CloseError('Verified build finalization evidence required')
    evidence(root, build['finalization_evidence'])
    final_path = f'N5/builds/{slug}/FINALIZATION.json'
    if final_path not in {ref['path'] for ref in build['finalization_evidence']}:
        raise CloseError('Canonical FINALIZATION.json evidence required')
    final = load(safe_path(root, final_path))
    integration = final.get('integration_tests') or {}
    verification = final.get('verification') or {}
    if (final.get('slug') != slug or final.get('success') is not True or verification.get('passed') is not True
            or integration.get('passed') is not True or type(integration.get('executed')) is not int
            or integration['executed'] < 1):
        raise CloseError('Build finalization failed or executed no integration tests')
    test_path = f'N5/builds/{slug}/INTEGRATION_RESULTS.json'
    if test_path not in {ref['path'] for ref in build['finalization_evidence']}:
        raise CloseError('Canonical integration results evidence required')
    tests = load(safe_path(root, test_path))
    rows = tests.get('results')
    if (tests.get('slug') != slug or tests.get('all_passed') is not True
            or type(tests.get('total')) is not int or tests['total'] != integration['executed']
            or tests.get('passed') != tests['total'] or tests.get('failed') != 0
            or not isinstance(rows, list) or len(rows) != tests['total']
            or any(not isinstance(row, dict) or row.get('passed') is not True for row in rows)):
        raise CloseError('Integration results are missing, empty or failed')
    return {'status': 'verified-closed', 'slug': slug, 'meta_sha256': build['meta_sha256'],
            'finalization_evidence': build['finalization_evidence']}


def validate_manifest(root: Path, manifest: dict, baseline: dict) -> None:
    """Reject ambiguity before any action, including incomplete domain assessments."""
    if manifest.get('version') != 2 or baseline.get('version') != 2:
        raise CloseError('Version 2 manifest and scope required')
    identifier(manifest['session'])
    if manifest['session'] != baseline['session'] or manifest['context'] not in SIGNALS:
        raise CloseError('Session/context mismatch')
    if manifest.get('tier') not in (1, 2, 3) or not manifest.get('title', '').strip() or not manifest.get('summary', '').strip():
        raise CloseError('Tier, title and semantic summary required')
    from .title import TitleError, validate as validate_title
    try:
        validate_title(manifest['title'])
    except TitleError as exc:
        raise CloseError(f'Title must come from N5/lib/close/title.py compose: {exc}') from exc
    if not isinstance(manifest.get('privacy_review'), dict) or not manifest['privacy_review'].get('authorization'):
        raise CloseError('Current-thread privacy review and authority reference required')
    if not manifest.get('placement_review', {}).get('reason'):
        raise CloseError('Local placement/protection contract assessment required')
    if not manifest.get('scope_review', {}).get('exclusive') is True or not manifest['scope_review'].get('evidence'):
        raise CloseError('Explicit exclusive ownership assessment required; dirty status is not ownership')
    artifact_paths = [a['path'] for a in manifest['artifacts']]
    if len(artifact_paths) != len(set(artifact_paths)) or set(artifact_paths) != set(baseline['files']):
        raise CloseError('Itemized artifacts must exactly cover declared ownership scope')
    for artifact in manifest['artifacts']:
        safe_path(root, artifact['path'])
        if artifact.get('classification') not in {'deliverable', 'scratch', 'runtime', 'superseded', 'source'} or not artifact.get('disposition') or not artifact.get('reason'):
            raise CloseError('Every artifact needs classification, disposition and reason')
    if set(manifest['expected']) != set(baseline['files']):
        raise CloseError('Expected states must cover all owned artifacts')
    for domain in DOMAINS:
        row = manifest.get('reconciliation', {}).get(domain)
        if not isinstance(row, dict) or row.get('status') not in DISPOSITIONS:
            raise CloseError(f'Missing domain disposition: {domain}')
        if not isinstance(row.get('required'), bool) or not isinstance(row.get('applicable'), bool) or not all(row.get(k) for k in ('reason', 'writer_status', 'authority')):
            raise CloseError(f'Incomplete requiredness/writer assessment: {domain}')
        if not row['applicable'] and (row['required'] or row['status'] != 'not-applicable'):
            raise CloseError('Not-applicable domain cannot be required or updated')
        if row['applicable'] and row['status'] == 'not-applicable':
            raise CloseError('Applicable domain needs concrete disposition')
        if row['status'] == 'updated' and (row['writer_status'] != 'active' or not row.get('evidence')):
            raise CloseError('Updated domain needs active writer and readback evidence')
        if row['status'] not in {'updated', 'unchanged', 'not-applicable'} and not all(row.get(k) for k in ('next_action', 'owner')):
            raise CloseError('Pending domain needs next action and owner')
    if set(manifest['reconciliation']) != set(DOMAINS):
        raise CloseError('Unexpected reconciliation domain')
    action_ids = [identifier(a['id']) for a in manifest.get('actions', [])]
    if len(action_ids) != len(set(action_ids)):
        raise CloseError('Duplicate action IDs')
    for command in manifest.get('tests', []):
        if command.get('read_only') is not True or not command.get('authorization'):
            raise CloseError('Test command requires reviewed read-only contract and authority')
        if not isinstance(command.get('argv'), list) or not command['argv']:
            raise CloseError('Test argv required, not shell text')
        if not 0 < command.get('timeout_seconds', 0) <= 3600:
            raise CloseError('Explicit bounded test timeout required')
    if manifest.get('git', {}).get('push') is not False:
        raise CloseError('Push is a separately authorized operation, not implicit close work')
    if manifest['context'] == 'drop' and manifest['git'].get('commit'):
        raise CloseError('Worker cannot commit')
    if manifest['context'] == 'drop':
        for action in manifest.get('actions', []):
            if action.get('domain') == 'builds' or '/meta.json' in action.get('path', ''):
                raise CloseError('Worker cannot mutate parent build state')


def privacy(root: Path, manifest: dict, states: dict) -> dict:
    """Inspect only exact owned bytes and generated semantic output; log no matches."""
    allow = bool(manifest['privacy_review'].get('allow_contact_data'))
    findings = []
    for relative, state in states.items():
        if state['sha256'] is not None:
            if scan(safe_path(root, relative).read_bytes(), allow):
                findings.append(relative)
    if scan(json.dumps(manifest, ensure_ascii=False).encode(), allow):
        findings.append('generated-output')
    if findings:
        raise CloseError('Privacy/secret scan blocked: ' + ', '.join(findings))
    return {'files': states, 'output_fingerprint': fingerprint(manifest), 'findings': 0,
            'scanner': 'bounded-patterns-plus-current-thread-review-not-exhaustive'}


def execute(root: Path, manifest: dict, baseline: dict, dry_run: bool = True) -> dict:
    """Run one deterministic close; previews write nothing and uncertain mutations never retry."""
    started = time.monotonic()
    root = root.resolve()
    validate_manifest(root, manifest, baseline)
    if scan(json.dumps(manifest, ensure_ascii=False).encode(), bool(manifest['privacy_review'].get('allow_contact_data'))):
        return {'version': 2, 'session': manifest['session'], 'status': 'blocked', 'mode': 'dry-run' if dry_run else 'apply',
                'finalization': 'not-finalized', 'error': 'Generated manifest failed safety scan; sensitive input omitted; no output written',
                'elapsed_seconds': round(time.monotonic() - started, 6)}
    request_id = fingerprint({'manifest': manifest, 'baseline': baseline})
    session_dir = f"N5/runtime/close/{manifest['session']}"
    relative_dir = f"{session_dir}/{request_id}"
    result_path = safe_path(root, relative_dir + '/result.json')
    work = result_path.parent
    if result_path.exists() and not dry_run:
        previous = load(result_path)
        from .checker import verify_result
        if previous.get('request_id') == request_id and all(verify_result(root, previous).values()):
            return previous
        raise CloseError('Prior close exists but is partial/stale; inspect evidence, do not blindly retry')
    result: dict[str, Any] = {k: manifest[k] for k in ('session', 'context', 'tier', 'title', 'summary', 'artifacts', 'reconciliation')}
    result.update({'version': 2, 'request_id': request_id, 'status': 'partial', 'mode': 'dry-run' if dry_run else 'apply',
                   'input_manifest': manifest, 'scope_before': baseline, 'stages': {}, 'actions': [], 'proposals': [],
                   'outputs': [], 'finalization': 'not-finalized', 'started_at': datetime.now(timezone.utc).isoformat()})
    states = dict(manifest['expected'])

    def stage(name: str, operation: Callable[[], Any]) -> Any:
        tick = time.monotonic()
        try:
            value = operation()
            result['stages'][name] = {'status': 'passed', 'seconds': round(time.monotonic() - tick, 6), 'evidence': value}
            return value
        except (CloseError, OSError, ValueError, KeyError, TypeError) as exc:
            result['stages'][name] = {'status': 'failed', 'seconds': round(time.monotonic() - tick, 6), 'error': str(exc)}
            raise CloseError(f'{name}: {exc}') from exc

    def reconcile(domain: str) -> dict:
        row = manifest['reconciliation'][domain]
        evidence(root, row.get('evidence', []))
        if row['required'] and row['status'] not in {'updated', 'unchanged'}:
            raise CloseError(f"Required reconciliation {row['status']}: {domain}; {row['reason']}")
        return row

    lock = None
    acquired = False
    try:
        if not dry_run:
            work.mkdir(parents=True, exist_ok=True)
            lock = safe_path(root, session_dir + '/run.lock')
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            acquired = True
        if not dry_run:
            for path in (root / session_dir).glob('*/commit.json'):
                if load(path).get('status') != 'complete':
                    raise CloseError('Uncertain prior session commit; reconcile journal before new request')
            for path in (root / session_dir).glob('*/action-*.json'):
                if load(path).get('status') not in {'complete', 'rolled-back'}:
                    raise CloseError('Uncertain prior session action; reconcile journal before new request')
        stage('scope', lambda: git_ops.validate_scope(root, baseline, states))
        result['git'] = stage('git-assessment', lambda: git_ops.inspect(root))
        result['build'] = stage('build-identity', lambda: build_binding(root, manifest))
        stage('placement', lambda: evidence(root, manifest['placement_review'].get('evidence', [])))
        stage('privacy', lambda: privacy(root, manifest, states))
        owned = set(baseline['files'])
        prepared: set[str] = set()
        predicted = dict(states)
        blocked = False
        for action in manifest.get('actions', []):
            try:
                changes = actions.prepare(root, action, owned, manifest.get('approvals', []))
                if prepared & set(changes):
                    raise CloseError('Overlapping actions need a single coherent action')
                prepared.update(changes)
                for path, content in changes.items():
                    from .safety import digest
                    predicted[path] = {'sha256': digest(content) if content is not None else None,
                                       'mode': (states[path]['mode'] or 0o600) if content is not None else None}
            except (CloseError, OSError, ValueError, KeyError) as exc:
                result['proposals'].append({'id': action['id'], 'action': action, 'fingerprint': fingerprint(action), 'reason': str(exc)})
                blocked = True
        if blocked:
            raise CloseError('Grouped action preview requires approval/correction; no actions applied')
        if dry_run:
            for domain in DOMAINS:
                if manifest['reconciliation'][domain]['status'] != 'updated':
                    stage('reconcile-' + domain, lambda d=domain: reconcile(d))
            result['status'] = 'preview'
            result['preview_actions'] = manifest.get('actions', [])
        else:
            for action in manifest.get('actions', []):
                journal_relative = relative_dir + '/action-' + action['id'] + '.json'
                journal = safe_path(root, journal_relative)
                stage('action-' + action['id'], lambda a=action, j=journal: (
                    actions.apply(root, a, owned, manifest.get('approvals', []), j),
                    {'path': str(j.relative_to(root)), 'sha256': file_state(root, str(j.relative_to(root)))['sha256']})[1])
                result['actions'].append({'id': action['id'], 'journal': journal_relative})
            if any(file_state(root, p) != state for p, state in predicted.items()):
                raise CloseError('Unexpected content/mode after actions; do not adopt concurrent changes')
            states = predicted
            stage('scope-after-actions', lambda: git_ops.validate_scope(root, baseline, states))
            stage('privacy-after-actions', lambda: privacy(root, manifest, states))
            changed = any(s != baseline['files'][p]['before'] for p, s in states.items())
            if changed and not manifest.get('tests'):
                raise CloseError('Changed artifacts require content-bound validation commands')
            for i, command in enumerate(manifest.get('tests', [])):
                def test(cmd: dict = command) -> dict:
                    response = run(cmd['argv'], root, cmd['timeout_seconds'], {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
                    return {'argv': cmd['argv'], 'returncode': response.returncode, 'inputs': states,
                            'stdout_sha256': fingerprint(response.stdout.hex()), 'stderr_sha256': fingerprint(response.stderr.hex())}
                stage('test-' + str(i), test)
            stage('scope-after-tests', lambda: git_ops.validate_scope(root, baseline, states))
            for domain in DOMAINS:
                stage('reconcile-' + domain, lambda d=domain: reconcile(d))
            stage('privacy-final', lambda: privacy(root, manifest, states))
            stage('build-final-readback', lambda: build_binding(root, manifest))
            result['files_after'] = states
            if changed and manifest['context'] != 'drop':
                if manifest['git'].get('commit') is not True or not manifest['git'].get('authorization'):
                    raise CloseError('Owned changes need authorized local commit or explicit Git blocker')
                result['git']['commit'] = stage('commit', lambda: git_ops.commit(root, baseline, states, manifest['git']['message'], work / 'commit.json'))
            else:
                result['git']['commit'] = {'status': 'not-applicable' if manifest['context'] == 'drop' else 'unchanged', 'commit': None, 'paths': []}
            result['git_after'] = git_state(root)
            if manifest['context'] == 'drop':
                build = manifest['build']
                destination = safe_path(root, f"N5/builds/{build['slug']}/deposits/{build['drop_id']}.json")
                deposit = {'drop_id': build['drop_id'], 'conversation_id': manifest['session'], 'status': 'complete',
                           'summary': manifest['summary'], 'artifacts': [a['path'] for a in manifest['artifacts']], 'request_id': request_id,
                           'decisions': manifest.get('decisions', []), 'learnings': manifest.get('learnings', []),
                           'concerns': manifest.get('concerns', []), 'concepts_exercised': manifest.get('concepts_exercised', []),
                           'expected_build_meta': build['meta_sha256']}
                if destination.exists() and load(destination) != deposit:
                    raise CloseError('Existing worker deposit differs; no overwrite')
                save(destination, deposit)
                result['outputs'].append({'path': str(destination.relative_to(root)), 'sha256': file_state(root, str(destination.relative_to(root)))['sha256']})
            date = datetime.now(timezone.utc).date().isoformat()
            body = f"---\ncreated: {date}\nlast_edited: {date}\nversion: 2.0\nprovenance: {manifest['session']}\n---\n\n# {manifest['title']}\n\n{manifest['summary']}\n\n## Artifacts\n"
            body += ''.join(f"- `{a['path']}` — {a['disposition']}: {a['reason']}\n" for a in manifest['artifacts']) or '- No durable artifacts.\n'
            body += '\n## Reconciliation\n' + ''.join(f"- {d}: {row['status']} — {row['reason']}\n" for d, row in manifest['reconciliation'].items())
            for name, content in [('CLOSE_OUTPUT.md', body.encode()), ('CLOSE_TITLE.txt', (manifest['title'] + '\n').encode())]:
                path = safe_path(root, relative_dir + '/' + name)
                atomic(path, content)
                result['outputs'].append({'path': str(path.relative_to(root)), 'sha256': file_state(root, str(path.relative_to(root)))['sha256']})
            result['status'] = 'complete'
            result['finalization'] = SIGNALS[manifest['context']]
            from .checker import verify_result
            checks = verify_result(root, result)
            if not all(checks.values()):
                raise CloseError('Independent readback failed: ' + ', '.join(k for k, v in checks.items() if not v))
    except (CloseError, OSError, ValueError, KeyError, TypeError) as exc:
        result['status'] = 'partial' if result.get('actions') or result.get('git', {}).get('commit', {}).get('commit') else 'blocked'
        result['finalization'] = 'not-finalized'
        result['error'] = str(exc)
    finally:
        result['elapsed_seconds'] = round(time.monotonic() - started, 6)
        result['interactive_latency'] = 'unverified-tools-only'
        if not dry_run and acquired and lock is not None and lock.exists():
            save(result_path, result)
            save(work / 'close-checklist.json', {'version': 2, 'root': str(root), 'result': str(result_path.relative_to(root)),
                                                'sha256': file_state(root, str(result_path.relative_to(root)))['sha256']})
            lock.unlink()
    result['result_path'] = str(result_path) if not dry_run else None
    return result
