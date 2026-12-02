"""Bounded read-only privacy audit; no workspace-wide Git scan or automatic marking."""
from pathlib import Path
from .safety import CloseError, identifier, scan


def audit_conversation(convo_id: str, auto_mark: bool = False) -> dict:
    """Scan conversation text only. Report counts, never sensitive matched text."""
    try:
        identifier(convo_id)
        if auto_mark:
            raise CloseError('Automatic protection writes require a separately approved action')
        root = Path('/home/.z/workspaces') / convo_id
        if not root.is_dir() or root.is_symlink():
            raise CloseError('Conversation workspace missing or unsafe')
        findings, count, size = 0, 0, 0
        for path in root.rglob('*'):
            if path.is_symlink():
                raise CloseError('Symlink requires explicit canonical artifact review')
            if path.is_file() and path.suffix in {'.md', '.py', '.json', '.ts', '.txt'}:
                size += path.stat().st_size
                count += 1
                if count > 500 or size > 8 * 1024 * 1024:
                    raise CloseError('Conversation exceeds ordinary privacy budget; explicit long path required')
                findings += bool(scan(path.read_bytes()))
        return {'status': 'error' if findings else 'complete', 'files': count, 'finding_files': findings,
                'scope': 'conversation-only', 'scanner': 'patterns-not-exhaustive'}
    except (CloseError, OSError, ValueError) as exc:
        return {'status': 'error', 'reason': str(exc)}
