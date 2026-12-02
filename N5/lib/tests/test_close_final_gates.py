"""Final acceptance gates against isolated repositories; no network endpoints."""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from N5.lib.close import engine, git_ops
from N5.lib.close.safety import CloseError, file_state, git, load, save
from N5.lib.tests.test_unified_close import repo, build_fixture, changed_case, run_close


@pytest.mark.parametrize('failure', ['missing', 'failed', 'empty'])
def test_canonical_integration_results_required(repo: Path, failure: str) -> None:
    manifest, baseline = build_fixture(repo, 'build')
    target = repo / 'N5/builds/fixture/INTEGRATION_RESULTS.json'
    if failure == 'missing':
        if target.exists():
            target.unlink()
    elif failure == 'failed':
        save(target, {'slug': 'fixture', 'total': 1, 'passed': 0, 'failed': 1, 'all_passed': False, 'results': [{'passed': False}]})
    else:
        save(target, {'slug': 'fixture', 'total': 0, 'passed': 0, 'failed': 0, 'all_passed': True, 'results': []})
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'blocked', result


def test_named_remote_push_destination_drift_rejected(repo: Path) -> None:
    remote = repo / 'remote.git'
    other = repo / 'other.git'
    git(repo, 'init', '--bare', str(remote))
    git(repo, 'init', '--bare', str(other))
    old = git(repo, 'rev-parse', 'HEAD').decode().strip()
    git(repo, 'remote', 'add', 'origin', str(remote))
    git(repo, 'push', 'origin', 'HEAD:refs/heads/main')
    manifest, baseline = changed_case(repo)
    result = run_close(repo, manifest, baseline)
    approval = {'remote': 'origin', 'destination': str(remote), 'branch': 'main', 'old_remote': old,
                'commits': [result['git']['commit']['commit']], 'authorization': 'fixture approved destination'}
    git(repo, 'remote', 'set-url', '--push', 'origin', str(other))
    with pytest.raises(CloseError, match='destination'):
        git_ops.push(repo, approval, repo / 'N5/runtime/push.json')
    assert not (repo / 'N5/runtime/push.json').exists()


@pytest.mark.parametrize('old_status', ['active', 'paused', 'complete', 'reopened'])
def test_local_record_state_preserved_except_authorized_fields(repo: Path, old_status: str) -> None:
    from N5.lib.close import actions
    path = repo / 'record.json'
    save(path, {'status': old_status, 'project_status': 'active', 'owner': 'fixture'})
    (repo / 'writer.md').write_text('Current local expected-value record writer, fixture only.')
    action = {'id': 'record', 'kind': 'json-fields', 'path': 'record.json', 'domain': 'tasks',
              'expected': file_state(repo, 'record.json'), 'fields': {'status': {'old': old_status, 'new': 'complete'}},
              'writer_status': 'active', 'authority': 'fixture specific record resolved',
              'writer_contract': {'path': 'writer.md', 'sha256': file_state(repo, 'writer.md')['sha256']}}
    actions.apply(repo, action, {'record.json'}, [], repo / 'N5/runtime/record-action.json')
    assert load(path) == {'status': 'complete', 'project_status': 'active', 'owner': 'fixture'}
    conflicted = copy.deepcopy(action)
    conflicted['fields']['status']['old'] = 'conflicting-status'
    conflicted['expected'] = file_state(repo, 'record.json')
    with pytest.raises(CloseError):
        actions.prepare(repo, conflicted, {'record.json'}, [])


def test_local_record_reconciled_readback_and_committed(repo: Path) -> None:
    import json
    import sys
    from N5.lib.tests.test_unified_close import case
    from N5.lib.close.safety import digest
    save(repo / 'record.json', {'status': 'active', 'project_status': 'active'})
    (repo / 'writer.md').write_text('Current authorized fixture-local writer.')
    git(repo, 'add', 'record.json', 'writer.md')
    git(repo, 'commit', '-m', 'fixture record baseline')
    manifest, baseline = case(repo, ['record.json'])
    final_bytes = (json.dumps({'status': 'complete', 'project_status': 'active'}, indent=2) + '\n').encode()
    manifest['actions'] = [{'id': 'record', 'kind': 'json-fields', 'path': 'record.json', 'domain': 'tasks',
                            'expected': file_state(repo, 'record.json'), 'fields': {'status': {'old': 'active', 'new': 'complete'}},
                            'writer_status': 'active', 'authority': 'fixture approved resolved task',
                            'writer_contract': {'path': 'writer.md', 'sha256': file_state(repo, 'writer.md')['sha256']}}]
    manifest['reconciliation']['tasks'].update({'applicable': True, 'required': True, 'status': 'updated',
                                               'writer_status': 'active', 'authority': 'fixture approved record',
                                               'evidence': [{'path': 'record.json', 'sha256': digest(final_bytes)}]})
    manifest['tests'] = [{'argv': [sys.executable, '-B', '-c', "import json; assert json.load(open('record.json')) == {'status': 'complete', 'project_status': 'active'}"],
                          'timeout_seconds': 5, 'read_only': True, 'authorization': 'fixture readback assertion'}]
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'complete', result
    assert result['reconciliation']['tasks']['status'] == 'updated'
    assert git(repo, 'show', 'HEAD:record.json') == final_bytes
