"""Independent v2 receipt readback; legacy boolean checks stay at the old boundary."""
from __future__ import annotations

from pathlib import Path

from .safety import CloseError, file_state, fingerprint, git, git_state, load, safe_path


def verify_result(root: Path, result: dict) -> dict[str, bool]:
    """Recompute scope, artifact, stage and context evidence instead of trusting summary booleans."""
    from .engine import DOMAINS, SIGNALS, build_binding, evidence, privacy, validate_manifest
    checks = {'version': result.get('version') == 2, 'production': result.get('mode') == 'apply',
              'completed': result.get('status') == 'complete', 'manifest': False, 'stages': False,
              'artifacts': False, 'outputs': False, 'git': False, 'reconciliation': False, 'context': False}
    try:
        manifest, baseline = result['input_manifest'], result['scope_before']
        validate_manifest(root, manifest, baseline)
        checks['manifest'] = result['request_id'] == fingerprint({'manifest': manifest, 'baseline': baseline}) and all(
            result.get(k) == manifest.get(k) for k in ('session', 'context', 'tier', 'title', 'summary', 'artifacts', 'reconciliation'))
        required = {'scope', 'git-assessment', 'build-identity', 'placement', 'privacy', 'scope-after-actions',
                    'privacy-after-actions', 'scope-after-tests', 'privacy-final', 'build-final-readback'}
        required.update('reconcile-' + d for d in DOMAINS)
        required.update('action-' + a['id'] for a in manifest.get('actions', []))
        required.update('test-' + str(i) for i in range(len(manifest.get('tests', []))))
        stages = result['stages']
        checks['stages'] = required.issubset(stages) and all(s.get('status') == 'passed' and isinstance(s.get('seconds'), (int, float)) and s['seconds'] >= 0 and 'evidence' in s for s in stages.values())
        after = result['files_after']
        checks['artifacts'] = set(after) == set(baseline['files']) and all(file_state(root, p) == s for p, s in after.items())
        for row in result.get('actions', []):
            journal = load(safe_path(root, row['journal']))
            action = next(a for a in manifest['actions'] if a['id'] == row['id'])
            if journal.get('status') != 'complete' or journal.get('action') != fingerprint(action):
                checks['stages'] = False
            evidence(root, [stages['action-' + row['id']]['evidence']])
            if not all(after.get(p) == s for p, s in journal['after'].items()):
                checks['artifacts'] = False
        changed = any(s != baseline['files'][p]['before'] for p, s in after.items())
        if changed and not manifest.get('tests'):
            checks['stages'] = False
        for i, command in enumerate(manifest.get('tests', [])):
            observed = stages['test-' + str(i)]['evidence']
            if observed.get('returncode') != 0 or observed.get('argv') != command['argv'] or observed.get('inputs') != after:
                checks['stages'] = False
        privacy(root, manifest, after)
        if stages['privacy-final']['evidence'].get('files') != after or stages['privacy-final']['evidence'].get('output_fingerprint') != fingerprint(manifest):
            checks['stages'] = False
        evidence(root, manifest['placement_review'].get('evidence', []))
        outputs = result['outputs']
        evidence(root, outputs)
        markdown = next(o for o in outputs if o['path'].endswith('/CLOSE_OUTPUT.md'))
        text = safe_path(root, markdown['path']).read_text()
        checks['outputs'] = text.startswith('---\n') and result['title'] in text and result['summary'] in text and all(a['path'] in text for a in manifest['artifacts'])
        checks['git'] = git_state(root) == result['git_after'] and result['git'].get('push') == 'not-authorized'
        commit = result['git']['commit']
        if changed and result['context'] != 'drop':
            oid = commit.get('commit', '')
            actual = set(filter(None, git(root, 'diff-tree', '--no-commit-id', '--name-only', '-r', '-z', oid).decode().split('\0')))
            wanted = {p for p, s in after.items() if s != baseline['files'][p]['before']}
            checks['git'] &= commit.get('status') == 'complete' and actual == wanted and oid == result['git_after']['head'] and commit['parent'] == baseline['git']['head']
        else:
            checks['git'] &= result['git_after']['head'] == baseline['git']['head']
        checks['reconciliation'] = True
        for row in result['reconciliation'].values():
            evidence(root, row.get('evidence', []))
            if row['required'] and row['status'] not in {'updated', 'unchanged'}:
                checks['reconciliation'] = False
        bound = build_binding(root, manifest)
        checks['context'] = result.get('finalization') == SIGNALS[result['context']] and result.get('build') == bound
        if result['context'] == 'drop':
            deposit = load(safe_path(root, f"N5/builds/{bound['slug']}/deposits/{bound['drop_id']}.json"))
            checks['context'] &= deposit.get('request_id') == result['request_id'] and deposit.get('conversation_id') == result['session'] and deposit.get('status') == 'complete'
    except (CloseError, OSError, KeyError, ValueError, TypeError, StopIteration):
        checks['readback'] = False
    return checks


def verify_checklist(checklist: dict) -> dict[str, bool]:
    """Validate a file-bound v2 checklist, returning machine-readable checks on any failure."""
    checks = {'result_bound': False}
    try:
        root = Path(checklist['root']).resolve()
        path = safe_path(root, checklist['result'])
        checks['result_bound'] = checklist.get('sha256') == file_state(root, checklist['result'])['sha256'] and bool(checklist.get('sha256'))
        checks.update(verify_result(root, load(path)))
    except (CloseError, OSError, KeyError, ValueError, TypeError):
        checks['readback'] = False
    return checks
