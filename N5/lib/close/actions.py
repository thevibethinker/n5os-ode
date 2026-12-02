"""Expected-value local housekeeping with durable, no-blind-retry journals."""
from __future__ import annotations

from pathlib import Path

from .safety import CloseError, atomic, digest, file_state, fingerprint, load, protected, safe_path, save, scan


def approval_matches(action: dict, approvals: list[dict]) -> bool:
    return any(a.get('action') == fingerprint(action) and a.get('authorization') for a in approvals)


def prepare(root: Path, action: dict, owned: set[str], approvals: list[dict]) -> dict[str, bytes | None]:
    kind = action.get('kind')
    relative = action.get('path', '')
    path = safe_path(root, relative)
    if relative not in owned:
        raise CloseError('Action path is not session-owned')
    if file_state(root, relative) != action.get('expected'):
        raise CloseError(f'Expected-value mismatch: {relative}')
    approved = approval_matches(action, approvals)
    if protected(root, relative) and not approved:
        raise CloseError(f'Protected action needs exact approval: {relative}')
    if kind == 'replace':
        if path.suffix != '.md':
            raise CloseError('Automatic reference correction is Markdown-only')
        old, new = action.get('old'), action.get('new')
        if not isinstance(old, str) or not old or not isinstance(new, str):
            raise CloseError('Nonempty expected text and replacement required')
        text = path.read_text()
        if text.count(old) != 1:
            raise CloseError('Expected reference must occur exactly once')
        changes = {relative: text.replace(old, new, 1).encode()}
    elif kind == 'json-fields':
        if action.get('domain') not in {'session', 'project', 'builds', 'tasks'}:
            raise CloseError('Unsupported direct JSON record domain; use canonical writer')
        if action.get('writer_status') != 'active' or not action.get('authority') or not action.get('writer_contract'):
            raise CloseError('Current active local writer contract and authority required')
        contract = action['writer_contract']
        if file_state(root, contract['path'])['sha256'] != contract['sha256']:
            raise CloseError('Writer contract drift')
        data = load(path)
        for key, change in action.get('fields', {}).items():
            if key not in data or data[key] != change['old']:
                raise CloseError('Record changed/reopened since analysis')
            data[key] = change['new']
        if not action.get('fields'):
            raise CloseError('No record fields specified')
        import json
        changes = {relative: (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode()}
    elif kind == 'move':
        if not approved:
            raise CloseError('Move needs exact grouped approval')
        destination = action.get('destination', '')
        target = safe_path(root, destination)
        if destination not in owned or target.exists():
            raise CloseError('Move destination must be owned, absent and non-overwriting')
        if protected(root, destination) and not approved:
            raise CloseError('Protected destination')
        changes = {relative: None, destination: path.read_bytes()}
        for link in action.get('links', []):
            prepared = prepare(root, {**link, 'kind': 'replace'}, owned, approvals)
            if set(prepared) & set(changes):
                raise CloseError('Overlapping link correction')
            changes.update(prepared)
    else:
        raise CloseError('Unsupported mutation; retain a grouped proposal')
    for name, content in changes.items():
        if content is not None and scan(content, bool(action.get('privacy_authorization'))):
            raise CloseError(f'Safety scan blocked proposed output: {name}')
    return changes


def apply(root: Path, action: dict, owned: set[str], approvals: list[dict], journal: Path) -> dict:
    if journal.exists():
        previous = load(journal)
        if previous.get('action') != fingerprint(action):
            raise CloseError('Action journal belongs to different input')
        if previous['status'] == 'complete' and all(file_state(root, p) == s for p, s in previous['after'].items()):
            return previous
        raise CloseError('Interrupted/changed action: reconcile or explicitly roll back, never retry')
    changes = prepare(root, action, owned, approvals)
    before = {p: file_state(root, p) for p in changes}
    backups = {p: safe_path(root, p).read_bytes().hex() if safe_path(root, p).exists() else None for p in changes}
    receipt = {'action': fingerprint(action), 'status': 'prepared', 'before': before, 'backup_hex': backups,
               'expected_after': {p: digest(b) if b is not None else None for p, b in changes.items()}}
    save(journal, receipt)
    for relative, content in sorted(changes.items(), key=lambda item: item[1] is None):
        if file_state(root, relative) != before[relative]:
            raise CloseError('Concurrent edit before action write')
        path = safe_path(root, relative)
        if content is None:
            path.unlink()
        else:
            atomic(path, content)
            if before[relative]['mode'] is not None:
                path.chmod(before[relative]['mode'])
    receipt['after'] = {p: file_state(root, p) for p in changes}
    if any(s['sha256'] != receipt['expected_after'][p] for p, s in receipt['after'].items()):
        raise CloseError('Action readback failed')
    receipt['status'] = 'complete'
    save(journal, receipt)
    return receipt


def rollback(root: Path, journal: Path, dry_run: bool = True) -> dict:
    record = load(journal)
    if record.get('status') == 'rolled-back':
        return {'status': 'unchanged'}
    for relative, expected in record['expected_after'].items():
        observed = file_state(root, relative)
        if observed != record['before'][relative] and observed['sha256'] != expected:
            raise CloseError('Rollback would overwrite a subsequent edit')
    if dry_run:
        return {'status': 'preview', 'paths': list(record['before'])}
    for relative, original in record['backup_hex'].items():
        path = safe_path(root, relative)
        if original is None:
            if path.exists():
                path.unlink()
        else:
            atomic(path, bytes.fromhex(original))
            path.chmod(record['before'][relative]['mode'])
        if file_state(root, relative) != record['before'][relative]:
            raise CloseError('Rollback readback failed')
    record['status'] = 'rolled-back'
    save(journal, record)
    return {'status': 'rolled-back', 'paths': list(record['before'])}
