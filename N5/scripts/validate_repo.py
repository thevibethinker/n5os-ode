#!/usr/bin/env python3
"""
Validate n5OS-Ode repo for completeness and consistency.

Usage:
  python3 N5/scripts/validate_repo.py [--verbose] [--scope broad|pr]
"""
import sys
import re
from pathlib import Path
import py_compile
import argparse
import json
import hashlib
import stat


PR_PYTHON_PATHS = (
    "N5/lib",
    "N5/scripts",
    "Skills/pulse/scripts",
)

PR_MARKDOWN_PATHS = (
    "README.md",
    "CHANGELOG.md",
    "AGENTS.md",
    "N5/HARNESS_CONTRACT.md",
    "N5/SESSION_STATE_POLICY.md",
    "Skills/pulse/SKILL.md",
)


def rel_path(path, root):
    return str(path.relative_to(root)).replace("\\", "/")


def is_top_level_script(path, root):
    try:
        rel = path.relative_to(root)
    except ValueError:
        return False
    return len(rel.parts) == 3 and rel.parts[0] == "N5" and rel.parts[1] == "scripts"


def iter_pr_python_files(root):
    seen = set()
    for prefix in PR_PYTHON_PATHS:
        base = root / prefix
        if not base.exists():
            continue
        if prefix == "N5/scripts":
            candidates = sorted(p for p in base.glob("*.py") if p.is_file())
        else:
            candidates = sorted(p for p in base.rglob("*.py") if p.is_file())
        for path in candidates:
            key = path.resolve()
            if key in seen:
                continue
            seen.add(key)
            yield path


def iter_pr_markdown_files(root):
    for rel in PR_MARKDOWN_PATHS:
        path = root / rel
        if path.exists() and path.is_file():
            yield path

def validate_installation(root, manifest):
    """Check deployed file integrity against this installation's recorded baseline."""
    try:
        if manifest.resolve() != manifest:
            raise ValueError("invalid installation manifest location")
        state = json.loads(manifest.read_bytes())
        info = root.stat()
        identity = {"path": str(root), "device": info.st_dev, "inode": info.st_ino}
        if state["schema"] not in {2, 3} or state["target"] != identity or state["pending"]:
            raise ValueError("invalid target binding or incomplete install")
        if state["schema"] == 3:
            profile = manifest.parent / "profile.json"
            if (manifest.parent / "transaction.json").exists() or (manifest.parent / "rollback.json").exists():
                raise ValueError("installation transaction not completed")
            if profile.resolve() != profile or stat.S_IMODE(profile.stat().st_mode) != 0o600 or stat.S_IMODE(manifest.parent.stat().st_mode) != 0o700:
                raise ValueError("private installation metadata permissions")
            data = (json.dumps(json.loads(profile.read_bytes()), sort_keys=True, separators=(",", ":")) + "\n").encode()
            if hashlib.sha256(data).hexdigest() != state["profile_sha256"]:
                raise ValueError("profile differs from installed generation")
        files = {key[5:]: stamp for key, stamp in state["owned"].items() if key.startswith("file/")}
        required = {"AGENTS.md", "CLAUDE.md", "CODEX.md", "POLICY.md", "WORKSPACE_MAP.md",
                    "Documents/System/Maintainer-Playbook.md", "N5/HARNESS_CONTRACT.md",
                    "N5/SESSION_STATE_POLICY.md"}
        if not required <= files.keys():
            raise ValueError("installation baseline lacks required contracts")
        for name, expected in files.items():
            path = root / name
            if (Path(name).is_absolute() or ".." in Path(name).parts or path.resolve() != path
                    or not path.is_file() or stat.S_IMODE(path.stat().st_mode) != expected["mode"]
                    or hashlib.sha256(path.read_bytes()).hexdigest() != expected["sha256"]):
                raise ValueError(f"installed file differs from baseline: {name}")
    except (KeyError, OSError, TypeError, ValueError) as exc:
        print(f"Installation verification failed: {exc}")
        return 1
    print(f"Verified {len(files)} installed files against the recorded baseline.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Validate n5OS-Ode repository")
    parser.add_argument("--verbose", action="store_true", help="Verbose output")
    parser.add_argument(
        "--scope",
        choices=("broad", "pr"),
        default="broad",
        help="Validation scope. Use 'pr' for CI PR gates and 'broad' for repository drift audits.",
    )
    args = parser.parse_args()
    
    # Script is at N5/scripts/, repo root is 2 levels up
    root = Path(__file__).resolve().parent.parent.parent
    manifest = root / ".ode" / "manifest.json"
    if manifest.parent.exists() or manifest.parent.is_symlink():
        return validate_installation(root, manifest)
    exceptions = set()
    inventory = root / "ci" / "ownership.json"
    if inventory.is_file():
        for entry in json.loads(inventory.read_text())["reference_exceptions"]:
            if entry["reason"].strip():
                exceptions.update((source, entry["target"]) for source in entry["sources"])
    errors = []
    warnings = []
    
    if args.scope == "pr":
        py_files = list(iter_pr_python_files(root))
        md_files = list(iter_pr_markdown_files(root))
    else:
        py_files = sorted(root.rglob("*.py"))
        md_files = list(root.rglob("*.md")) + list(root.rglob("*.prompt.md"))

    # 1. Check Python syntax
    for pf in py_files:
        try:
            py_compile.compile(str(pf), doraise=True)
        except Exception as e:
            errors.append(f"Python syntax: {pf}: {e}")
    
    # 2. Check for file references in markdown/prompts
    file_ref_re = re.compile(r"`file '([^']+)'`")
    # Build set of relative paths from root
    existing = {str(p.relative_to(root)).replace('\\', '/') for p in root.rglob('*') if p.is_file()}
    
    RUNTIME_PATH_PREFIXES = {
        'Personal/', 'Documents/', 'Knowledge/', 'Records/',
        'N5/builds/', 'N5/schemas/', 'N5/learnings/', 'N5/config/pulse_control',
        'Skills/pulse-interview/',
    }
    
    for md_file in md_files:
        try:
            txt = md_file.read_text(errors="ignore")
        except Exception:
            continue
        
        for m in file_ref_re.finditer(txt):
            ref = m.group(1)
            if ref.startswith('/'):
                continue
            ref_norm = ref.lstrip('./')
            if '<' in ref_norm or ref_norm == '...':
                continue
            if ref_norm.startswith('path/to/'):
                continue
            if ref_norm.endswith('/'):
                continue
            if any(ref_norm.startswith(p) for p in RUNTIME_PATH_PREFIXES):
                continue
            if ref_norm not in existing and (rel_path(md_file, root), ref) not in exceptions:
                warnings.append(f"Missing file ref: {md_file.relative_to(root)}: {ref}")
    
    # 3. Check markdown links
    link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
    for md_file in md_files:
        if md_file.suffix != ".md":
            continue
        try:
            txt = md_file.read_text(errors="ignore")
        except Exception:
            continue
        
        for m in link_re.finditer(txt):
            url = m.group(1).strip()
            if url.startswith(('http://', 'https://', '#', 'mailto:')):
                continue
            url = url.split('#', 1)[0]
            if not url:
                continue
            
            try:
                target = (md_file.parent / url).resolve()
                rel = str(target.relative_to(root)).replace('\\', '/')
            except ValueError:
                continue
            
            if rel not in existing and (rel_path(md_file, root), url) not in exceptions:
                warnings.append(f"Missing link target: {md_file.relative_to(root)}: {url}")
    
    # 4. Check for the repository placeholder (skip self to avoid false positive)
    placeholder_pattern = "PROJECT" + "_REPO"  # Split to avoid self-match
    placeholder_files = py_files if args.scope == "pr" else root.rglob("*.py")
    for pf in placeholder_files:
        if pf.name == "validate_repo.py":
            continue  # Skip self
        try:
            txt = pf.read_text(errors="ignore")
        except Exception:
            continue
        if placeholder_pattern in txt:
            warnings.append(f"Placeholder {placeholder_pattern} found in: {pf.relative_to(root)}")
    
    # Report
    warnings = list(dict.fromkeys(warnings))
    
    print("=" * 70)
    print("n5OS-Ode Repository Validation")
    print("=" * 70)
    print(f"Scope: {args.scope}")
    print()
    
    if errors:
        print(f"❌ ERRORS ({len(errors)}):")
        for e in errors:
            print(f"  {e}")
        print()
    
    if warnings:
        print(f"⚠️  WARNINGS ({len(warnings)}):")
        for w in warnings:
            print(f"  {w}")
        print()
    
    if not errors and not warnings:
        print("✅ All checks passed!")
        print()
    
    py_count = len(py_files)
    md_count = len(md_files)
    print(f"📊 Summary:")
    print(f"  Python files: {py_count}")
    print(f"  Markdown files: {md_count}")
    print()
    
    return 1 if errors or warnings else 0

if __name__ == "__main__":
    sys.exit(main())

