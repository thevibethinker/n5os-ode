"""Bounded, fail-closed primitives shared by every close mode."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any


class CloseError(RuntimeError):
    """An action is unsafe or cannot be verified."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(value: Any) -> str:
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False).encode())


def identifier(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,159}', value):
        raise CloseError('Unsafe identifier')
    return value


def unique(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise CloseError(f'Duplicate JSON key: {key}')
        result[key] = value
    return result


def load(path: Path) -> dict:
    value = json.loads(path.read_text(), object_pairs_hook=unique)
    if not isinstance(value, dict):
        raise CloseError('Expected JSON object')
    return value


def atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise CloseError('Refusing symlink output')
    fd, tmp = tempfile.mkstemp(prefix='.close-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def save(path: Path, value: dict) -> None:
    atomic(path, (json.dumps(value, indent=2, ensure_ascii=False) + '\n').encode())


def safe_path(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or any(ord(c) < 32 for c in relative):
        raise CloseError('Invalid path')
    parts = Path(relative).parts
    if Path(relative).is_absolute() or any(p in {'.', '..', '.git'} for p in parts):
        raise CloseError('Path must be repository-relative without traversal or .git')
    root = root.resolve()
    path = root
    for index, part in enumerate(parts):
        path = path / part
        if path.is_symlink():
            raise CloseError(f'Symlink path refused: {relative}')
        if index < len(parts) - 1 and (path / '.git').exists():
            raise CloseError(f'Nested repository refused: {relative}')
    if not path.resolve().is_relative_to(root):
        raise CloseError('Path escapes repository')
    if path.exists() and not path.is_file():
        raise CloseError(f'Expected regular file: {relative}')
    return path


def file_state(root: Path, relative: str) -> dict:
    path = safe_path(root, relative)
    if not path.exists():
        return {'sha256': None, 'mode': None}
    if path.stat().st_size > 8 * 1024 * 1024:
        raise CloseError(f'File exceeds ordinary-close inspection budget: {relative}; use explicit long path')
    return {'sha256': digest(path.read_bytes()), 'mode': path.stat().st_mode & 0o777}


def run(argv: list[str], root: Path, timeout: float = 15, env: dict | None = None) -> subprocess.CompletedProcess:
    if not argv or not all(isinstance(x, str) and '\x00' not in x for x in argv):
        raise CloseError('Invalid argv')
    try:
        result = subprocess.run(argv, cwd=root, env=env, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise CloseError('Command timed out; reconcile possible effects before retry') from exc
    if result.returncode:
        raise CloseError(f'Command failed: {argv[0]} (exit {result.returncode})')
    return result


def git(root: Path, *args: str, env: dict | None = None) -> bytes:
    configured = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0', 'GIT_LITERAL_PATHSPECS': '1', **(env or {})}
    return run(['git', *args], root, env=configured).stdout


def git_state(root: Path) -> dict:
    top = Path(git(root, 'rev-parse', '--show-toplevel').decode().strip()).resolve()
    if top != root.resolve():
        raise CloseError('Repository root mismatch')
    directory = Path(git(root, 'rev-parse', '--absolute-git-dir').decode().strip())
    for name in ['MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'index.lock']:
        if (directory / name).exists():
            raise CloseError(f'Repository operation active: {name}')
    head = git(root, 'rev-parse', 'HEAD').decode().strip()
    branch = git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD').decode().strip()
    index = directory / 'index'
    return {'head': head, 'branch': branch, 'index': digest(index.read_bytes()) if index.exists() else None,
            'git_dir': str(directory), 'root': str(root.resolve())}


def protected(root: Path, relative: str) -> bool:
    path = safe_path(root, relative)
    current = path.parent
    while current.is_relative_to(root.resolve()):
        marker = current / '.n5protected'
        if marker.exists():
            if current != root.resolve():
                return True
            data = load(marker)
            for item in data.get('protected_paths', []):
                name = item if isinstance(item, str) else item.get('path', '')
                if name and (relative == name or relative.startswith(name.rstrip('/') + '/')):
                    return True
        if current == root.resolve():
            break
        current = current.parent
    return False


SECRET_PATTERNS = [
    re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
    re.compile(rb'\b(?:sk-(?:proj-)?[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{25,}|AKIA[0-9A-Z]{16})\b'),
    re.compile(rb'(?i)(?:api[_-]?key|password|secret|access[_-]?token)\s*[:=]\s*[\"\'][^\"\'\s]{16,}[\"\']'),
]
PII_PATTERNS = [re.compile(rb'\b\d{3}-\d{2}-\d{4}\b'), re.compile(rb'\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b')]


def scan(data: bytes, allow_contact_data: bool = False) -> list[str]:
    findings = []
    if any(p.search(data) for p in SECRET_PATTERNS):
        findings.append('possible-secret')
    if not allow_contact_data and any(p.search(data) for p in PII_PATTERNS):
        findings.append('possible-personal-data')
    return findings
