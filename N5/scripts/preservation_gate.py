#!/usr/bin/env python3
"""Fail-closed evidence checks for maintenance removal and Git deletion commits."""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
LOG = logging.getLogger(__name__)
RECEIPT = ".n5-deletions.json"


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject ambiguous JSON instead of silently accepting the last key."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def decode(data: bytes) -> dict[str, Any]:
    """Load a versioned evidence object."""
    result = json.loads(data, object_pairs_hook=unique_object)
    if not isinstance(result, dict) or result.get("version") != 1:
        raise ValueError("Unsupported evidence schema")
    return result


def safe_path(root: Path, relative: str) -> Path:
    """Reject traversal, repository internals, and symlink boundaries."""
    part = Path(relative)
    if not relative or part.is_absolute() or any(p in {"..", ".git"} for p in part.parts):
        raise ValueError("Unsafe path")
    path = root / part
    if path == root or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Path escapes scope")
    for parent in [path, *path.parents]:
        if parent.is_symlink():
            raise ValueError("Symlink boundary")
        if parent == root:
            break
    return path


def protection_records(path: Path) -> dict[str, str]:
    """Fingerprint all ancestor markers; unreadable or malformed markers fail."""
    records = {}
    for parent in [path, *path.parents]:
        marker = parent / ".n5protected"
        if not parent.is_dir():
            continue
        if marker.is_symlink():
            raise ValueError("Symlink protection marker")
        if marker.exists():
            data = marker.read_bytes()
            parsed = json.loads(data, object_pairs_hook=unique_object)
            if not isinstance(parsed, dict) or parsed.get("protected") is not True:
                raise ValueError("Invalid protection marker")
            records[str(marker)] = hashlib.sha256(data).hexdigest()
    return records


def reviewed(entry: dict[str, Any], path: Path) -> None:
    """Require recorded intent, dependency review, and current protection review."""
    for key in ("authorization", "reason", "dependency_review"):
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            raise ValueError(f"Missing {key}")
    if entry.get("protection_review") != protection_records(path):
        raise ValueError("Protection review missing or stale")


def cleanup_allowed(path: Path, approvals: Path | None = None) -> bool:
    """Allow only individually approved temporary files with verified recovery copies.

    Directories and meaningful records are never eligible for legacy purging.
    This is a preflight for trusted maintenance callers, not an OS security boundary.
    """
    try:
        path = Path(os.path.abspath(path))
        relative = path.relative_to(ROOT).as_posix()
        safe_path(ROOT, relative)
        if not path.is_file():
            raise ValueError("Only regular files qualify")
        manifest = decode((approvals or ROOT / "N5/data/preservation/cleanup-approvals.json").read_bytes())
        entries = manifest.get("entries")
        if not isinstance(entries, list) or any(not isinstance(e, dict) for e in entries):
            raise ValueError("Invalid entries")
        names = [e.get("path") for e in entries]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate approval paths")
        matches = [e for e in entries if e.get("path") == relative]
        if len(matches) != 1:
            raise ValueError("No exact approval")
        entry = matches[0]
        reviewed(entry, path)
        if entry.get("role") != "reproducible-temporary" or not entry.get("reproduction"):
            raise ValueError("Not an approved reproducible temporary file")
        backup = safe_path(ROOT, entry["preserved_path"])
        if backup == path or not backup.is_file() or os.path.samefile(path, backup):
            raise ValueError("Missing independent recovery copy")
        if entry["preserved_path"] in names:
            raise ValueError("Recovery copy is also a removal candidate")
        expected = entry["sha256"]
        if any(hashlib.sha256(p.read_bytes()).hexdigest() != expected for p in (path, backup)):
            raise ValueError("Recovery copy or source changed")
        return True
    except (OSError, ValueError, TypeError, KeyError) as exc:
        LOG.warning("Retained %s: preservation evidence unavailable (%s)", path, type(exc).__name__)
        return False


def git(repo: Path, *args: str) -> bytes:
    """Execute a read-only Git query with explicit errors."""
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


def check_staged(repo: Path) -> dict[str, Any]:
    """Verify every removed index path, including Git-detected renames."""
    repo = Path(os.fsdecode(git(repo, "rev-parse", "--show-toplevel")).strip()).resolve()
    paths = [os.fsdecode(p) for p in git(repo, "diff", "--cached", "--no-renames", "--diff-filter=D", "--name-only", "-z").split(b"\0") if p]
    if not paths:
        return {"passed": True, "deletions": 0, "blocked": []}
    try:
        evidence = decode(git(repo, "show", ":" + RECEIPT))
        head = git(repo, "rev-parse", "HEAD").decode().strip()
        if evidence.get("parent") != head:
            raise ValueError("Receipt is not bound to current HEAD")
        entries = evidence["entries"]
        if not isinstance(entries, list) or any(not isinstance(e, dict) for e in entries):
            raise ValueError("Invalid entries")
        names = [e["path"] for e in entries]
        if len(names) != len(set(names)) or set(names) != set(paths):
            raise ValueError("Receipt must cover exactly the staged deletions")
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError):
        return {"passed": False, "deletions": len(paths), "blocked": paths, "reason": "Missing, stale, or invalid staged deletion receipt"}
    try:
        head_blobs = {}
        for row in git(repo, "ls-tree", "-r", "-z", "HEAD").split(b"\0"):
            if row:
                metadata, name = row.split(b"\t", 1)
                mode, kind, oid = metadata.split()
                if kind == b"blob" and mode in {b"100644", b"100755"}:
                    head_blobs[os.fsdecode(name)] = oid.decode()
        wanted = sorted({head_blobs[e["path"]] for e in entries if e.get("disposition") in {"intentional-retirement", "retained-local", "repository-transfer"}})
        originals = {}
        if wanted:
            result = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch"], input=("\n".join(wanted) + "\n").encode(), capture_output=True, check=True).stdout
            offset = 0
            for expected in wanted:
                end = result.index(b"\n", offset)
                oid, kind, size = result[offset:end].decode().split()
                size = int(size)
                content = result[end + 1:end + 1 + size]
                if oid != expected or kind != "blob" or len(content) != size:
                    raise ValueError("Incomplete historical recovery batch")
                originals[oid] = content
                offset = end + size + 2
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError):
        return {"passed": False, "deletions": len(paths), "blocked": paths, "reason": "Historical recovery batch unavailable"}
    blocked = []
    for entry in entries:
        try:
            source = safe_path(repo, entry["path"])
            reviewed(entry, source)
            disposition = entry.get("disposition", "preserved-copy")
            if disposition in {"intentional-retirement", "retained-local", "repository-transfer"}:
                old = head_blobs[entry["path"]]
                if entry.get("source_blob") != old or entry.get("recovery_commit") != head:
                    raise ValueError("Historical recovery is not bound to current HEAD")
                original = originals[old]
                actual = hashlib.sha1(b"blob " + str(len(original)).encode() + b"\0" + original).hexdigest()
                if actual != old or not entry.get("explicit_user_decision"):
                    raise ValueError("Invalid recovery content or missing user decision")
                if disposition == "intentional-retirement":
                    if source.exists() or source.is_symlink():
                        raise ValueError("Retirement applies only to already absent paths")
                else:
                    if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != entry.get("retained_sha256"):
                        raise ValueError("Retained source is absent or changed")
                    git(repo, "check-ignore", "--no-index", "--", entry["path"])
                    if disposition == "repository-transfer":
                        destination_repo = safe_path(repo, entry["destination_repo"])
                        actual_root = Path(os.fsdecode(git(destination_repo, "rev-parse", "--show-toplevel")).strip()).resolve()
                        if actual_root != destination_repo.resolve() or actual_root == repo:
                            raise ValueError("Destination is not an independent repository")
                        destination = safe_path(destination_repo, entry["destination_path"])
                        if destination != source:
                            raise ValueError("Transfer must preserve runtime location")
                        target_head = git(destination_repo, "rev-parse", "HEAD").decode().strip()
                        if target_head != entry.get("destination_commit"):
                            raise ValueError("Destination commit changed")
                        target_blob = git(destination_repo, "rev-parse", "HEAD:" + entry["destination_path"]).decode().strip()
                        if source.read_bytes() != git(destination_repo, "cat-file", "blob", target_blob):
                            raise ValueError("Destination does not preserve current bytes")
                continue
            if disposition != "preserved-copy":
                raise ValueError("Unknown disposition")
            destination = safe_path(repo, entry["preserved_path"])
            if source == destination:
                raise ValueError("Source equals destination")
            old = git(repo, "rev-parse", "HEAD:" + entry["path"]).decode().strip()
            new = git(repo, "rev-parse", ":" + entry["preserved_path"]).decode().strip()
            mode = git(repo, "ls-files", "--stage", "--", entry["preserved_path"]).split()[0]
            if entry.get("source_blob") != old or new != old or mode not in {b"100644", b"100755"}:
                raise ValueError("Preserved blob mismatch")
            if not destination.is_file() or destination.read_bytes() != git(repo, "show", ":" + entry["preserved_path"]):
                raise ValueError("Destination missing or changed on disk")
        except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError, IndexError):
            blocked.append(entry["path"])
    return {"passed": not blocked, "deletions": len(paths), "blocked": blocked}


def main() -> int:
    """Run non-mutating checks; status 1 means held, 2 means invalid invocation."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    staged = sub.add_parser("staged")
    staged.add_argument("--repo", type=Path, default=Path.cwd())
    cleanup = sub.add_parser("cleanup")
    cleanup.add_argument("path", type=Path)
    cleanup.add_argument("--approvals", type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        result = check_staged(args.repo) if args.command == "staged" else {"passed": cleanup_allowed(args.path, args.approvals)}
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        LOG.error("Preservation check failed: %s", type(exc).__name__)
        return 2
    print(json.dumps(result))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
