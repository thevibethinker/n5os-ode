"""Session-scoped Git operations; never use or clear unrelated index entries."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .safety import CloseError, digest, file_state, fingerprint, git, git_state, load, run, safe_path, save


def capture(root: Path, session: str, paths: list[str]) -> dict:
    state = git_state(root)
    if len(paths) != len(set(paths)):
        raise CloseError('Duplicate ownership path')
    files = {}
    for relative in paths:
        current = file_state(root, relative)
        changed = git(root, 'status', '--porcelain=v1', '--untracked-files=all', '--', relative)
        files[relative] = {'before': current, 'eligible': not bool(changed)}
    return {'version': 2, 'session': session, 'git': state, 'files': files}


def validate_scope(root: Path, baseline: dict, expected: dict) -> dict:
    now = git_state(root)
    if now != baseline['git']:
        raise CloseError('Repository HEAD, branch, index or location changed since ownership capture')
    if not set(expected).issubset(baseline['files']):
        raise CloseError('Missing ownership baseline')
    for relative, state in expected.items():
        owned = baseline['files'][relative]
        if owned.get('eligible') is not True:
            raise CloseError(f'Preexisting dirty/shared path: {relative}')
        if file_state(root, relative) != state:
            raise CloseError(f'Content/mode changed after preparation: {relative}')
    return now


def inspect(root: Path) -> dict:
    state = git_state(root)
    upstream = run(['git', 'for-each-ref', '--format=%(upstream:short)', f"refs/heads/{state['branch']}"], root).stdout.decode().strip()
    state.update({'upstream': upstream or None, 'remote_state': 'unknown-not-fetched',
                  'pull_request': 'unknown-not-queried', 'push': 'not-authorized'})
    return state


def commit(root: Path, baseline: dict, expected: dict, message: str, journal: Path) -> dict:
    if journal.exists():
        prior = load(journal)
        if (prior.get('status') == 'complete' and prior.get('request') == fingerprint({'baseline': baseline, 'expected': expected, 'message': message})
                and git(root, 'rev-parse', 'HEAD').decode().strip() == prior.get('commit')
                and all(file_state(root, p) == s for p, s in expected.items())):
            return prior
        raise CloseError('Uncertain prior commit; inspect journal and HEAD, do not retry')
    before = validate_scope(root, baseline, expected)
    if not baseline.get('branch_review', {}).get('suitable') or baseline['branch_review'].get('branch') != before['branch'] or not baseline['branch_review'].get('authority'):
        raise CloseError('Current branch needs explicit Git-governance suitability assessment')
    if not message.strip():
        raise CloseError('Commit message required')
    changed = {p: s for p, s in expected.items() if s != baseline['files'][p]['before']}
    if not changed:
        return {'status': 'unchanged', 'commit': None, 'paths': []}
    if journal.exists():
        prior = load(journal)
        if prior.get('status') == 'complete' and git(root, 'rev-parse', 'HEAD').decode().strip() == prior['commit']:
            return prior
        raise CloseError('Uncertain prior commit; inspect journal and HEAD, do not retry')
    directory = Path(before['git_dir'])
    lock = directory / 'index.lock'
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    ref_updated = False
    try:
        os.close(fd)
        with tempfile.TemporaryDirectory(prefix='n5-close-') as temp:
            index = Path(temp) / 'index'
            env = {**os.environ, 'GIT_INDEX_FILE': str(index), 'GIT_LITERAL_PATHSPECS': '1'}
            git(root, 'read-tree', before['head'], env=env)
            git(root, 'add', '-A', '--', *changed, env=env)
            tree = git(root, 'write-tree', env=env).decode().strip()
            actual = set(git(root, 'diff-tree', '--no-commit-id', '--name-only', '-r', '-z', before['head'], tree, env=env).decode().strip('\0').split('\0'))
            if actual != set(changed):
                raise CloseError('Proposed commit tree has unexpected paths')
            for relative, expected_state in changed.items():
                if expected_state['sha256'] is not None:
                    blob = git(root, 'show', f'{tree}:{relative}', env=env)
                    if digest(blob) != expected_state['sha256']:
                        raise CloseError('Git filter or normalization changed validated bytes')
            hookpath = run(['git', 'rev-parse', '--git-path', 'hooks'], root).stdout.decode().strip()
            hooks = Path(hookpath) if Path(hookpath).is_absolute() else root / hookpath
            hook_evidence = {}
            message_path = Path(temp) / 'message'
            message_path.write_text(message)
            for name, arguments in [('pre-commit', []), ('prepare-commit-msg', [str(message_path), 'message']), ('commit-msg', [str(message_path)]), ('post-commit', [])]:
                hook = hooks / name
                if not hook.exists() or not os.access(hook, os.X_OK):
                    continue
                reviewed = baseline.get('hook_review', {}).get(name, {})
                if (reviewed.get('sha256') != digest(hook.read_bytes()) or reviewed.get('path') != str(hook.resolve())
                        or not reviewed.get('authority') or reviewed.get('no_external_writes') is not True):
                    raise CloseError(f'Executable {name} hook needs content-bound review; never bypass it')
                if name == 'post-commit':
                    continue
                response = run([str(hook), *arguments], root, 30, env)
                hook_evidence[name] = {'sha256': reviewed['sha256'], 'returncode': response.returncode}
                if git(root, 'write-tree', env=env).decode().strip() != tree or message_path.read_text() != message:
                    raise CloseError('Hook changed validated tree/message; revalidate before committing')
            config_lines = git(root, 'config', '--list').decode().lower().splitlines()
            if any(line in {'commit.gpgsign=true', 'commit.gpgsign=yes', 'commit.gpgsign=1'} for line in config_lines):
                raise CloseError('Signed commit policy requires the approved signing workflow')
            old_index = directory / 'index'
            if (digest(old_index.read_bytes()) if old_index.exists() else None) != before['index']:
                raise CloseError('Index race before commit')
            if git(root, 'rev-parse', 'HEAD').decode().strip() != before['head'] or git(root, 'symbolic-ref', '--short', 'HEAD').decode().strip() != before['branch']:
                raise CloseError('HEAD/branch race before commit')
            if any(file_state(root, p) != s for p, s in expected.items()):
                raise CloseError('File race before commit')
            save(journal, {'status': 'prepared', 'tree': tree, 'parent': before['head'], 'paths': sorted(changed)})
            oid = git(root, 'commit-tree', tree, '-p', before['head'], '-m', message).decode().strip()
            save(journal, {'status': 'prepared', 'tree': tree, 'parent': before['head'], 'commit': oid, 'paths': sorted(changed)})
            copied = Path(temp) / 'real-index'
            if old_index.exists():
                copied.write_bytes(old_index.read_bytes())
            realenv = {**os.environ, 'GIT_INDEX_FILE': str(copied), 'GIT_LITERAL_PATHSPECS': '1'}
            if not copied.exists():
                git(root, 'read-tree', before['head'], env=realenv)
            git(root, 'reset', '-q', '--no-refresh', oid, '--', *changed, env=realenv)
            lock.write_bytes(copied.read_bytes())
            if (git(root, 'symbolic-ref', '--short', 'HEAD').decode().strip() != before['branch']
                    or any(file_state(root, p) != s for p, s in expected.items())):
                raise CloseError('Branch/content race at commit boundary')
            git(root, 'update-ref', f"refs/heads/{before['branch']}", oid, before['head'])
            ref_updated = True
            os.replace(lock, old_index)
            post_hook = hooks / 'post-commit'
            if post_hook.exists() and os.access(post_hook, os.X_OK):
                review = baseline['hook_review']['post-commit']
                if digest(post_hook.read_bytes()) != review['sha256']:
                    raise CloseError('Post-commit hook changed; commit exists, reconcile before retry')
                response = run([str(post_hook)], root, 30, env)
                hook_evidence['post-commit'] = {'sha256': review['sha256'], 'returncode': response.returncode}
            result = {'status': 'complete', 'commit': oid, 'parent': before['head'], 'paths': sorted(changed), 'hooks': hook_evidence,
                      'request': fingerprint({'baseline': baseline, 'expected': expected, 'message': message})}
            save(journal, result)
            if git(root, 'rev-parse', 'HEAD').decode().strip() != oid:
                raise CloseError('HEAD changed during commit readback; reconcile')
            return result
    finally:
        if lock.exists() and not ref_updated:
            lock.unlink()


def push(root: Path, approval: dict, journal: Path, dry_run: bool = True) -> dict:
    required = {'remote', 'destination', 'branch', 'old_remote', 'commits', 'authorization'}
    if not required.issubset(approval) or not approval['authorization']:
        raise CloseError('Exact push authorization, destination, old remote and commits required')
    remote, branch = approval['remote'], approval['branch']
    if remote.startswith('-') or not branch or branch.startswith('-'):
        raise CloseError('Unsafe remote or branch')
    git(root, 'check-ref-format', f'refs/heads/{branch}')
    configured = git(root, 'remote').decode().splitlines()
    destinations = git(root, 'remote', 'get-url', '--push', '--all', remote).decode().splitlines() if remote in configured else [remote]
    if destinations != [approval['destination']]:
        raise CloseError('Push destination changed or has multiple targets')
    current = git_state(root)
    if not approval['commits'] or current['head'] != approval['commits'][-1]:
        raise CloseError('Approved tip is not current HEAD')
    observed = git(root, 'ls-remote', '--refs', approval['destination'], f'refs/heads/{branch}').decode().strip()
    remote_oid = observed.split()[0] if observed else None
    if remote_oid != approval['old_remote']:
        raise CloseError('Remote changed since approval')
    if remote_oid:
        git(root, 'merge-base', '--is-ancestor', remote_oid, current['head'])
        commits = git(root, 'rev-list', '--reverse', f"{remote_oid}..{current['head']}").decode().splitlines()
    else:
        commits = git(root, 'rev-list', '--reverse', current['head']).decode().splitlines()
    if commits != approval['commits']:
        raise CloseError('Push includes unapproved commits')
    result = {'status': 'preview', 'approval_fingerprint': fingerprint(approval), 'commits': commits}
    if dry_run:
        return result
    if journal.exists():
        raise CloseError('Prior push attempt exists: reconcile remote; no automatic retry')
    save(journal, {**result, 'status': 'prepared'})
    git(root, 'push', '--', remote, f"{current['head']}:refs/heads/{branch}")
    verified = git(root, 'ls-remote', '--refs', approval['destination'], f'refs/heads/{branch}').decode().split()
    if not verified or verified[0] != current['head']:
        raise CloseError('Push outcome uncertain; reconcile remote')
    result['status'] = 'complete'
    save(journal, result)
    return result
