"""Adversarial fixtures for the approved close contract; never touch production repositories."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from N5.lib.close import actions, checker, cli, core, engine, git_ops, guards
from N5.lib.close.safety import CloseError, file_state, fingerprint, git, git_state, load, safe_path, save


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, 'init', '-b', 'main')
    git(tmp_path, 'config', 'user.name', 'Close Fixture')
    git(tmp_path, 'config', 'user.email', 'fixture@invalid.test')
    (tmp_path / '.gitignore').write_text('N5/runtime/\n')
    (tmp_path / 'owned.md').write_text('old reference\n')
    (tmp_path / 'unrelated.md').write_text('unchanged\n')
    git(tmp_path, 'add', '.')
    git(tmp_path, 'commit', '-m', 'fixture')
    return tmp_path


def case(root: Path, paths: list[str] | None = None) -> tuple[dict, dict]:
    baseline = git_ops.capture(root, 'con_fixture', paths or [])
    baseline['branch_review'] = {'suitable': True, 'branch': baseline['git']['branch'], 'authority': 'fixture reviewed live-system trunk policy'}
    manifest = {'version': 2, 'session': 'con_fixture', 'context': 'thread', 'tier': 1,
                'title': '✅ 🗂️ Fixture: verified outcome · 2026-09-09', 'summary': 'Verified fixture outcome.',
                'scope_review': {'exclusive': True, 'evidence': 'fixture owns isolated repository'},
                'placement_review': {'reason': 'fixture-specific placement assessed', 'evidence': []},
                'privacy_review': {'authorization': 'fixture current-thread review', 'allow_contact_data': False},
                'artifacts': [{'path': p, 'classification': 'source', 'disposition': 'retain', 'reason': 'canonical fixture'} for p in paths or []],
                'expected': {p: file_state(root, p) for p in paths or []},
                'reconciliation': {d: {'applicable': False, 'required': False, 'status': 'not-applicable',
                                      'reason': 'no relevant fixture work', 'writer_status': 'not-applicable', 'authority': 'no writes'} for d in engine.DOMAINS},
                'tests': [], 'actions': [], 'approvals': [],
                'git': {'commit': True, 'push': False, 'message': 'fixture close', 'authorization': 'approved local session commit'}}
    return manifest, baseline


def changed_case(root: Path) -> tuple[dict, dict]:
    manifest, baseline = case(root, ['owned.md'])
    (root / 'owned.md').write_text('new reference\n')
    manifest['expected']['owned.md'] = file_state(root, 'owned.md')
    manifest['tests'] = [{'argv': [sys.executable, '-B', '-c', "from pathlib import Path; assert Path('owned.md').read_text() == 'new reference\\n'"],
                          'timeout_seconds': 10, 'read_only': True, 'authorization': 'reviewed fixture assertion'}]
    return manifest, baseline


def run_close(root: Path, manifest: dict, baseline: dict) -> dict:
    return engine.execute(root, manifest, baseline, dry_run=False)


def test_A1_noop_complete_and_readback(repo: Path) -> None:
    manifest, baseline = case(repo)
    before = git_state(repo)
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'complete', result
    assert all(checker.verify_result(repo, result).values())
    assert result['finalization'] == 'conversation-closed'
    assert git_state(repo) == before
    assert result['git']['push'] == 'not-authorized'
    assert result['build'] == {'status': 'not-applicable'}


def test_A2_G1_mixed_index_exact_commit(repo: Path) -> None:
    (repo / 'unrelated.md').write_text('staged foreign\n')
    git(repo, 'add', 'unrelated.md')
    (repo / 'unrelated.md').write_text('unstaged foreign\n')
    (repo / 'foreign-new.md').write_text('foreign untracked\n')
    before_index = git(repo, 'ls-files', '--stage', '--', 'unrelated.md')
    manifest, baseline = changed_case(repo)
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'complete', result
    assert git(repo, 'ls-files', '--stage', '--', 'unrelated.md') == before_index
    assert (repo / 'unrelated.md').read_text() == 'unstaged foreign\n'
    assert (repo / 'foreign-new.md').read_text() == 'foreign untracked\n'
    assert result['git']['commit']['paths'] == ['owned.md']
    assert git(repo, 'show', 'HEAD:owned.md') == b'new reference\n'
    assert git(repo, 'diff', '--cached', '--', 'owned.md') == b''


@pytest.mark.parametrize('path', ['../escape', '/etc/passwd', '.git/config', 'a/../b', 'bad\nname'])
def test_A3_unsafe_paths(repo: Path, path: str) -> None:
    with pytest.raises(CloseError):
        safe_path(repo, path)


def test_A3_symlink_nested_and_shell_metacharacters(repo: Path) -> None:
    (repo / 'escape').symlink_to('/tmp')
    with pytest.raises(CloseError):
        safe_path(repo, 'escape/anything')
    (repo / 'nested').mkdir()
    (repo / 'nested' / '.git').mkdir()
    with pytest.raises(CloseError):
        safe_path(repo, 'nested/a.md')
    from N5.lib.close.safety import identifier
    with pytest.raises(CloseError):
        identifier('con_a;touch bad')
    path = 'literal;name.md'
    manifest, baseline = case(repo, [path])
    assert path in baseline['files']


def test_A3_missing_baseline_and_preexisting_dirty(repo: Path) -> None:
    manifest, baseline = case(repo)
    manifest['expected']['other.md'] = {'sha256': None, 'mode': None}
    with pytest.raises(CloseError):
        run_close(repo, manifest, baseline)
    (repo / 'owned.md').write_text('previous work')
    manifest, baseline = case(repo, ['owned.md'])
    assert run_close(repo, manifest, baseline)['status'] == 'blocked'


@pytest.mark.parametrize('race', ['content', 'head', 'index', 'branch'])
def test_A3_G2_races_block_commit(repo: Path, race: str) -> None:
    manifest, baseline = changed_case(repo)
    if race == 'content':
        (repo / 'owned.md').write_text('raced')
    elif race == 'head':
        git(repo, 'commit', '--allow-empty', '-m', 'foreign')
    elif race == 'index':
        (repo / 'unrelated.md').write_text('foreign')
        git(repo, 'add', 'unrelated.md')
    else:
        git(repo, 'symbolic-ref', 'HEAD', 'refs/heads/other')
        git(repo, 'update-ref', 'refs/heads/other', baseline['git']['head'])
    head = git(repo, 'rev-parse', 'HEAD')
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'blocked'
    assert git(repo, 'rev-parse', 'HEAD') == head


@pytest.mark.parametrize('failure', ['test', 'timeout', 'privacy', 'authority', 'branch'])
def test_G2_E2_required_failures(repo: Path, failure: str) -> None:
    manifest, baseline = changed_case(repo)
    if failure == 'test':
        manifest['tests'][0]['argv'] = [sys.executable, '-c', 'raise SystemExit(9)']
    elif failure == 'timeout':
        manifest['tests'][0].update({'argv': [sys.executable, '-c', 'import time; time.sleep(1)'], 'timeout_seconds': 0.02})
    elif failure == 'privacy':
        (repo / 'owned.md').write_text('private person contact 000-12-3456')
        manifest['expected']['owned.md'] = file_state(repo, 'owned.md')
    elif failure == 'authority':
        manifest['git']['authorization'] = ''
    else:
        baseline['branch_review']['suitable'] = False
    head = git(repo, 'rev-parse', 'HEAD')
    result = run_close(repo, manifest, baseline)
    assert result['status'] in {'blocked', 'partial'}, result
    assert result['finalization'] == 'not-finalized'
    assert git(repo, 'rev-parse', 'HEAD') == head
    assert not all(checker.verify_result(repo, result).values())


def replacement(root: Path, kind: str = 'replace') -> dict:
    return {'id': 'repair-link', 'kind': kind, 'path': 'owned.md', 'expected': file_state(root, 'owned.md'),
            'old': 'old reference', 'new': 'new reference'}


def test_H1_reversible_correction(repo: Path) -> None:
    manifest, baseline = case(repo, ['owned.md'])
    manifest['actions'] = [replacement(repo)]
    manifest['tests'] = [{'argv': [sys.executable, '-c', 'pass'], 'timeout_seconds': 10, 'read_only': True, 'authorization': 'fixture'}]
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'complete', result
    journal = repo / result['actions'][0]['journal']
    assert actions.rollback(repo, journal)['status'] == 'preview'
    assert (repo / 'owned.md').read_text() == 'new reference\n'
    assert actions.rollback(repo, journal, dry_run=False)['status'] == 'rolled-back'
    assert (repo / 'owned.md').read_text() == 'old reference\n'


def test_H2_grouped_preview_no_writes(repo: Path) -> None:
    manifest, baseline = case(repo, ['owned.md', 'new.md'])
    action = {'id': 'move-note', 'kind': 'move', 'path': 'owned.md', 'expected': file_state(repo, 'owned.md'), 'destination': 'new.md', 'links': []}
    manifest['actions'] = [action]
    before = git_state(repo)
    result = engine.execute(repo, manifest, baseline, dry_run=True)
    assert result['status'] == 'blocked' and len(result['proposals']) == 1
    assert not (repo / 'N5/runtime').exists()
    assert (repo / 'owned.md').exists() and not (repo / 'new.md').exists()
    assert git_state(repo) == before


def test_H3_approved_move_and_no_clobber_rollback(repo: Path) -> None:
    action = {'id': 'move-note', 'kind': 'move', 'path': 'owned.md', 'expected': file_state(repo, 'owned.md'), 'destination': 'new.md', 'links': []}
    owned = {'owned.md', 'new.md'}
    approvals = [{'action': fingerprint(action), 'authorization': 'explicit move approval fixture'}]
    journal = repo / 'N5/runtime/action.json'
    result = actions.apply(repo, action, owned, approvals, journal)
    assert result['status'] == 'complete'
    assert not (repo / 'owned.md').exists() and (repo / 'new.md').read_text() == 'old reference\n'
    assert actions.apply(repo, action, owned, approvals, journal) == result
    (repo / 'new.md').write_text('newer external edit')
    with pytest.raises(CloseError, match='subsequent'):
        actions.rollback(repo, journal, dry_run=False)


def test_H4_protected_reference_proposed(repo: Path) -> None:
    (repo / '.n5protected').write_text(json.dumps({'protected_paths': ['owned.md']}))
    with pytest.raises(CloseError, match='Protected'):
        actions.prepare(repo, replacement(repo), {'owned.md'}, [])


@pytest.mark.parametrize('domain', engine.DOMAINS)
def test_R1_required_unavailable_blocks(repo: Path, domain: str) -> None:
    manifest, baseline = case(repo)
    manifest['reconciliation'][domain].update({'applicable': True, 'required': True, 'status': 'unavailable', 'next_action': 'reconcile with current writer', 'owner': 'session'})
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'blocked', result
    assert 'Required reconciliation' in result['error']


def test_R1_optional_unavailable_and_missing_assessment(repo: Path) -> None:
    manifest, baseline = case(repo)
    manifest['reconciliation']['crm'].update({'applicable': True, 'status': 'unavailable', 'next_action': 'review identity', 'owner': 'session'})
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'complete', result
    manifest['reconciliation'].pop('tasks')
    with pytest.raises(CloseError, match='domain'):
        run_close(repo, manifest, baseline)


def test_R2_record_expected_values_writer_authority(repo: Path) -> None:
    (repo / 'record.json').write_text(json.dumps({'status': 'active', 'other': 'retain'}))
    (repo / 'writer.md').write_text('fixture active local writer contract')
    action = {'id': 'record', 'kind': 'json-fields', 'domain': 'tasks', 'path': 'record.json',
              'expected': file_state(repo, 'record.json'), 'fields': {'status': {'old': 'active', 'new': 'complete'}},
              'writer_status': 'active', 'authority': 'explicit fixture local record',
              'writer_contract': {'path': 'writer.md', 'sha256': file_state(repo, 'writer.md')['sha256']}}
    result = actions.apply(repo, action, {'record.json'}, [], repo / 'N5/runtime/record.json')
    assert result['status'] == 'complete'
    assert load(repo / 'record.json') == {'status': 'complete', 'other': 'retain'}
    with pytest.raises(CloseError, match='Expected-value'):
        actions.prepare(repo, action, {'record.json'}, [])


def test_R3_R4_no_false_updated_or_inactive_writer(repo: Path) -> None:
    manifest, baseline = case(repo)
    manifest['reconciliation']['knowledge'].update({'applicable': True, 'status': 'updated', 'writer_status': 'inactive'})
    with pytest.raises(CloseError, match='Updated domain'):
        run_close(repo, manifest, baseline)
    action = {'id': 'bad', 'kind': 'send-email', 'path': 'owned.md', 'expected': file_state(repo, 'owned.md')}
    with pytest.raises(CloseError, match='Unsupported mutation'):
        actions.prepare(repo, action, {'owned.md'}, [])


def test_E3_repeated_close_no_duplicate_commit(repo: Path) -> None:
    manifest, baseline = changed_case(repo)
    first = run_close(repo, manifest, baseline)
    assert first['status'] == 'complete', first
    second = run_close(repo, manifest, baseline)
    assert first['git']['commit'] == second['git']['commit']
    assert first['request_id'] == second['request_id']
    (repo / 'owned.md').write_text('changed again')
    with pytest.raises(CloseError, match='Prior close'):
        run_close(repo, manifest, baseline)


def test_E3_interrupted_action_not_retried(repo: Path) -> None:
    action = replacement(repo)
    journal = repo / 'N5/runtime/interrupted.json'
    save(journal, {'action': fingerprint(action), 'status': 'prepared'})
    with pytest.raises(CloseError, match='Interrupted'):
        actions.apply(repo, action, {'owned.md'}, [], journal)


def test_E4_preview_no_writes(repo: Path) -> None:
    manifest, baseline = changed_case(repo)
    before = git_state(repo)
    result = engine.execute(repo, manifest, baseline)
    assert result['status'] == 'preview'
    assert git_state(repo) == before
    assert not (repo / 'N5/runtime').exists()


@pytest.mark.parametrize('identity', ['con_native', 'cc_fixture', 'codex_fixture'])
def test_E4_tier_identity_adapter(monkeypatch: pytest.MonkeyPatch, identity: str) -> None:
    monkeypatch.setattr(guards, 'load_session_state', lambda _: {'tier_override': 2})
    monkeypatch.setattr(core, 'gather_thread_context', lambda _: {'tier': 1, 'artifacts': []})
    observed = cli.context(identity, None, None, 3)
    assert observed['tier'] == 3 and observed['convo_id'] == identity
    assert observed['mode'] == 'context-only'


def build_fixture(root: Path, context: str) -> tuple[dict, dict]:
    manifest, baseline = case(root)
    manifest['context'] = context
    manifest['git']['commit'] = context != 'drop'
    folder = root / 'N5/builds/fixture'
    (folder / 'deposits').mkdir(parents=True)
    meta = {'status': 'in_progress' if context == 'drop' else 'finalized', 'orchestrator_convo_id': 'con_fixture',
            'drops': {'D1': {'status': 'complete', 'conversation_id': 'con_fixture'}}}
    save(folder / 'meta.json', meta)
    manifest['build'] = {'slug': 'fixture', 'meta_sha256': file_state(root, 'N5/builds/fixture/meta.json')['sha256']}
    if context == 'drop':
        manifest['build']['drop_id'] = 'D1'
    else:
        save(folder / 'deposits/D1.json', {'drop_id': 'D1', 'status': 'complete'})
        save(folder / 'FINALIZATION.json', {'slug': 'fixture', 'success': True, 'verification': {'passed': True}, 'integration_tests': {'passed': True, 'executed': 1}})
        save(folder / 'INTEGRATION_RESULTS.json', {'slug': 'fixture', 'total': 1, 'passed': 1, 'failed': 0, 'all_passed': True, 'results': [{'passed': True}]})
        manifest['build']['finalization_evidence'] = [{'path': f'N5/builds/fixture/{name}', 'sha256': file_state(root, f'N5/builds/fixture/{name}')['sha256']} for name in ['FINALIZATION.json', 'INTEGRATION_RESULTS.json']]
    return manifest, baseline


def test_E4_worker_deposits_no_commit_or_parent_update(repo: Path) -> None:
    manifest, baseline = build_fixture(repo, 'drop')
    meta = (repo / 'N5/builds/fixture/meta.json').read_bytes()
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'complete', result
    assert result['finalization'] == 'worker-deposit-complete'
    assert (repo / 'N5/builds/fixture/meta.json').read_bytes() == meta
    assert git(repo, 'rev-parse', 'HEAD').decode().strip() == baseline['git']['head']
    assert load(repo / 'N5/builds/fixture/deposits/D1.json')['status'] == 'complete'


def test_E4_build_real_identity_required(repo: Path) -> None:
    manifest, baseline = build_fixture(repo, 'build')
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'complete', result
    manifest['build']['meta_sha256'] = 'wrong'
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'blocked'


def test_E5_checker_rejects_assertion_and_tampering(repo: Path) -> None:
    manifest, baseline = case(repo)
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'complete', result
    altered = copy.deepcopy(result)
    altered['stages']['privacy-final']['evidence']['files'] = {'fake': {}}
    assert not all(checker.verify_result(repo, altered).values())
    altered = copy.deepcopy(result)
    altered['finalization'] = 'build-close-verified'
    assert not all(checker.verify_result(repo, altered).values())
    assert not all(checker.verify_checklist({'version': 2, 'root': str(repo), 'result': 'missing', 'sha256': 'assertion'}).values())


def test_G4_push_exact_range_local_remote_only(repo: Path, tmp_path: Path) -> None:
    remote = tmp_path / 'remote.git'
    subprocess.run(['git', 'init', '--bare', str(remote)], check=True, capture_output=True)
    old = git(repo, 'rev-parse', 'HEAD').decode().strip()
    git(repo, 'push', str(remote), 'HEAD:refs/heads/main')
    manifest, baseline = changed_case(repo)
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'complete', result
    oid = result['git']['commit']['commit']
    approval = {'remote': str(remote), 'destination': str(remote), 'branch': 'main', 'old_remote': old, 'commits': [oid], 'authorization': 'fixture exact destination/range'}
    journal = repo / 'N5/runtime/push.json'
    assert git_ops.push(repo, approval, journal)['status'] == 'preview'
    bad = {**approval, 'commits': [old, oid]}
    with pytest.raises(CloseError, match='unapproved'):
        git_ops.push(repo, bad, journal)
    assert git_ops.push(repo, approval, journal, dry_run=False)['status'] == 'complete'
    with pytest.raises(CloseError):
        git_ops.push(repo, approval, journal, dry_run=False)


def test_E2_permission_denied(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest, baseline = case(repo)
    def denied(*args: object, **kwargs: object) -> None:
        raise PermissionError('fixture denied')
    monkeypatch.setattr(git_ops, 'inspect', denied)
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'blocked' and 'denied' in result['error']


def test_E3_foreign_run_lock_not_removed_or_overwritten(repo: Path) -> None:
    manifest, baseline = case(repo)
    request = fingerprint({'manifest': manifest, 'baseline': baseline})
    folder = repo / f'N5/runtime/close/con_fixture/{request}'
    folder.mkdir(parents=True)
    lock = folder.parent / 'run.lock'
    lock.write_bytes(b'foreign active execution')
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'blocked'
    assert lock.read_bytes() == b'foreign active execution'
    assert not (folder / 'result.json').exists()


def test_E4_failed_finalization_cannot_pass(repo: Path) -> None:
    manifest, baseline = build_fixture(repo, 'build')
    save(repo / 'N5/builds/fixture/FINALIZATION.json', {'slug': 'fixture', 'success': False})
    manifest['build']['finalization_evidence'][0]['sha256'] = file_state(repo, 'N5/builds/fixture/FINALIZATION.json')['sha256']
    assert run_close(repo, manifest, baseline)['status'] == 'blocked'


def test_G2_filtered_commit_content_not_silently_changed(repo: Path) -> None:
    (repo / '.gitattributes').write_text('owned.md filter=transform\n')
    git(repo, 'config', 'filter.transform.clean', 'sed s/new/altered/g')
    manifest, baseline = changed_case(repo)
    before = git(repo, 'rev-parse', 'HEAD')
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'blocked', result
    assert git(repo, 'rev-parse', 'HEAD') == before


def test_E2_sensitive_manifest_never_written(repo: Path) -> None:
    manifest, baseline = case(repo)
    manifest['summary'] = 'contact 000-12-3456 must not leak'
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'blocked'
    assert '000-12-3456' not in json.dumps(result)
    assert not (repo / 'N5/runtime').exists()


def test_E3_new_request_cannot_skip_uncertain_session_commit(repo: Path) -> None:
    manifest, baseline = case(repo)
    save(repo / 'N5/runtime/close/con_fixture/previous/commit.json', {'status': 'prepared'})
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'blocked' and 'Uncertain prior session' in result['error']


def test_E4_worker_parent_mutation_blocked(repo: Path) -> None:
    manifest, baseline = build_fixture(repo, 'drop')
    manifest['actions'] = [{'id': 'bad-parent', 'domain': 'builds', 'path': 'N5/builds/fixture/meta.json'}]
    with pytest.raises(CloseError, match='parent build'):
        run_close(repo, manifest, baseline)
