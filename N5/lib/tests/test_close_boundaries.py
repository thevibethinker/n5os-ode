"""Integration boundaries exercised offline against temporary repositories."""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from N5.lib.tests.test_unified_close import repo, case, changed_case, replacement, run_close
from N5.lib.close import actions, cli, core
from N5.lib.close.safety import CloseError, digest, file_state, fingerprint, git, save


@pytest.mark.parametrize('hook_status', ['pass', 'fail', 'unreviewed'])
def test_reviewed_hooks_honored(repo: Path, hook_status: str) -> None:
    hook = repo / '.git/hooks/pre-commit'
    hook.write_text('#!/bin/sh\nexit ' + ('7' if hook_status == 'fail' else '0') + '\n')
    hook.chmod(0o755)
    manifest, baseline = changed_case(repo)
    if hook_status != 'unreviewed':
        baseline['hook_review'] = {'pre-commit': {'path': str(hook), 'sha256': digest(hook.read_bytes()), 'authority': 'fixture inspected hook', 'no_external_writes': True}}
    result = run_close(repo, manifest, baseline)
    assert result['status'] == ('complete' if hook_status == 'pass' else 'blocked'), result
    if hook_status == 'pass':
        assert result['git']['commit']['hooks']['pre-commit']['returncode'] == 0
    else:
        assert git(repo, 'rev-parse', 'HEAD').decode().strip() == baseline['git']['head']


def test_concurrent_owned_edit_during_actions_rejected(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest, baseline = case(repo, ['owned.md', 'unrelated.md'])
    manifest['actions'] = [replacement(repo)]
    manifest['tests'] = [{'argv': [sys.executable, '-c', 'pass'], 'timeout_seconds': 5, 'read_only': True, 'authorization': 'fixture'}]
    original = actions.apply
    def changed_during(*args: object, **kwargs: object) -> dict:
        result = original(*args, **kwargs)
        (repo / 'unrelated.md').write_text('concurrent actor')
        return result
    monkeypatch.setattr(actions, 'apply', changed_during)
    result = run_close(repo, manifest, baseline)
    assert result['status'] == 'partial' and 'Unexpected content' in result['error']
    assert git(repo, 'rev-parse', 'HEAD').decode().strip() == baseline['git']['head']


def test_move_reconciles_links_and_rolls_back(repo: Path) -> None:
    (repo / 'unrelated.md').write_text('[note](owned.md)')
    action = {'id': 'move', 'kind': 'move', 'path': 'owned.md', 'expected': file_state(repo, 'owned.md'), 'destination': 'new.md',
              'links': [{'id': 'link', 'path': 'unrelated.md', 'expected': file_state(repo, 'unrelated.md'), 'old': '(owned.md)', 'new': '(new.md)'}]}
    journal = repo / 'N5/runtime/move.json'
    owned = {'owned.md', 'new.md', 'unrelated.md'}
    receipt = actions.apply(repo, action, owned, [{'action': fingerprint(action), 'authorization': 'fixture approved move'}], journal)
    assert receipt['status'] == 'complete'
    assert (repo / 'unrelated.md').read_text() == '[note](new.md)'
    assert actions.rollback(repo, journal, False)['status'] == 'rolled-back'
    assert (repo / 'unrelated.md').read_text() == '[note](owned.md)'
    assert (repo / 'owned.md').exists() and not (repo / 'new.md').exists()


def test_cli_capture_preview_and_v2_checker(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(['--root', str(repo), '--convo-id', 'con_fixture', '--capture', 'owned.md', '--scope', 'N5/runtime/scope.json', '--dry-run']) == 0
    assert not (repo / 'N5/runtime').exists()
    capsys.readouterr()
    manifest, baseline = case(repo)
    result = run_close(repo, manifest, baseline)
    checklist = Path(result['result_path']).parent / 'close-checklist.json'
    check = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve().parents[2] / 'scripts/close_contract_check.py'), '--checklist', str(checklist), '--json'], capture_output=True, text=True)
    assert check.returncode == 0, check.stderr + check.stdout
    assert json.loads(check.stdout)['passed'] is True




def test_legacy_privacy_failure_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / 'con_fixture'
    workspace.mkdir()
    real_path = Path
    monkeypatch.setattr(core, 'Path', lambda value: workspace if str(value) == '/home/.z/workspaces/con_fixture' else real_path(value))
    monkeypatch.setattr(core.pii, 'audit_conversation', lambda _: {'status': 'error'})
    with pytest.raises(CloseError, match='Privacy'):
        core.write_thread_close_output('con_fixture', 1, 'Fixture', 'Summary')
    assert not list(workspace.iterdir())


def test_unknown_checklist_version_rejected(repo: Path) -> None:
    path = repo / 'unknown.json'
    save(path, {'version': 99, 'title_generated': True, 'artifacts_itemized': True, 'build_folder_closed': True, 'close_artifact_written': True})
    process = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve().parents[2] / 'scripts/close_contract_check.py'), '--checklist', str(path)], capture_output=True)
    assert process.returncode == 1
