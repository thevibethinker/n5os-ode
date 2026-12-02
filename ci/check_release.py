"""Validate the tracked Ode distribution. Run from any checkout on Linux."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

import yaml

from privacy import FORBIDDEN_TREE_GLOBS, matches_any, scan_line_generic

MAP = "ci/ownership.json"
CLASSES = {"core", "optional skill", "installer", "docs", "test fixture", "generated"}
SUFFIXES = {".md", ".py", ".sh", ".ts", ".tsx", ".yaml", ".yml", ".json"}
ROOT_PATH = re.compile(r"(?<![\w.-])((?:N5|Skills|Documents|Prompts|Knowledge|Lists|Records|Personal|Integrations|Sites|Research|docs|scripts|tests|installer|ci)/[\w./-]+\.(?:py|md|yaml|yml|json|sh|db|sql|jsonl|ts|tsx|txt))\b")
LINK = re.compile(r"\[[^\]\n]*\]\(([^()\s]+)(?:\s+\"[^\"]*\")?\)")
COMMAND = re.compile(r"(?:^|[\s`])(?:python(?:3(?:\.\d+)?)?|bash|sh|bun(?: run)?|node)\s+((?:[\w.\-/]+)\.(?:sh|py|tsx?|js))\b")
FILE = re.compile(r"`?file ['\"]([^'\"\n]+)['\"]")

CODE_PATH = re.compile(r"`((?:[\w./-]+)\.(?:md|json|ya?ml|sh|py|ts|tsx|sql|txt))`")
SLASH_COMMAND = re.compile(r"`/([a-z][\w-]+)`")

def tracked(root):
    raw = subprocess.check_output(["git", "-C", root, "ls-files", "-z"])
    return [Path(os.fsdecode(p)) for p in raw.split(b"\0") if p]

def ownership(root, paths, config):
    if not paths:
        yield "empty distribution"
    seen = {}
    for group, names in config["owners"].items():
        if group not in CLASSES:
            yield f"unknown owner class {group}"
        for name in names:
            if name in seen:
                yield f"multiple owners for {name}"
            seen[name] = group
    files = {str(p) for p in paths}
    for name in sorted(files - seen.keys()):
        yield f"unowned {name}"
    for name in sorted(seen.keys() - files):
        yield f"absent {name}"

def references(root, paths):
    files = set(paths)
    dirs = {parent for path in paths for parent in path.parents}
    existing = files | dirs
    basenames = {path.name for path in paths}
    for p in paths:
        if p.suffix not in SUFFIXES or str(p) == MAP:
            continue
        for line in (root / p).read_text().splitlines():
            refs = set(ROOT_PATH.findall(line) + COMMAND.findall(line))
            refs.update(ref for ref in FILE.findall(line) if any(c.isalnum() for c in ref))
            if p.suffix == ".md":
                refs.update(ref for ref in CODE_PATH.findall(line)
                            if "/" in ref or ref not in basenames)
                for ref in LINK.findall(line):
                    ref = ref.split("#")[0].split("?")[0]
                    if ref and not ("://" in ref or ref.startswith(("mailto:", "//"))):
                        candidate = Path(os.path.normpath(p.parent / ref))
                        if candidate not in existing:
                            yield str(p), ref
                for command in SLASH_COMMAND.findall(line):
                    if Path(".claude/commands", command + ".md") not in files:
                        yield str(p), "/" + command
            for ref in sorted(refs):
                ref = ref.split("#")[0].split("?")[0]
                if not ref or "://" in ref or ref.startswith(("mailto:", "//")):
                    continue
                target = Path(ref.removeprefix("/home/workspace/"))
                candidates = {target, Path(os.path.normpath(p.parent / target))}
                if not candidates.intersection(existing):
                    yield str(p), ref

def dead_refs(root, paths, config):
    actual = set(references(root, paths))
    listed = set()
    for item in config["reference_exceptions"]:
        if not item["reason"].strip():
            yield f"missing reason for {item['target']}"
        for source in item["sources"]:
            listed.add((source, item["target"]))
    for source, ref in sorted(actual - listed):
        yield f"{source} references missing {ref}"
    for source, ref in sorted(listed - actual):
        yield f"obsolete exception {source} -> {ref}"

def privacy(root, paths, config):
    for path in paths:
        name = str(path)
        if matches_any(name, FORBIDDEN_TREE_GLOBS):
            yield f"{path}: forbidden file"
        data = (root / path).read_bytes()
        try:
            content = data.decode("utf-8")
            if "\0" in content:
                raise ValueError
        except ValueError:
            yield f"{path}: unscanned binary"
            continue
        for number, line in enumerate([name, *content.splitlines()]):
            for detector, _ in scan_line_generic(line):
                digest = hashlib.sha256(line.strip().encode()).hexdigest()
                if [name, detector, digest] not in config["generic_exceptions"]:
                    yield f"{path}:{number}: {detector}"

def sandbox(root, command, *, bun=False, writable=False):
    args = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/usr", "/usr", "--tmpfs", "/usr/local",
            "--ro-bind", "/etc/alternatives", "/etc/alternatives",
            "--ro-bind", "/etc/ld.so.cache", "/etc/ld.so.cache",
            "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
            "--symlink", "usr/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev",
            "--tmpfs", "/tmp", "--dir", "/tmp/home", "--setenv", "HOME", "/tmp/home",
            "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
            "--setenv", "WORKSPACE_ROOT", "/home/workspace", "--ro-bind", str(root),
            "/home/workspace", "--chdir", "/home/workspace"]
    if bun:
        binary = shutil.which("bun")
        if not binary:
            raise RuntimeError("Bun unavailable")
        args += ["--ro-bind", str(Path(binary).resolve()), "/bun"]
    if writable:
        args += ["--ro-bind", str(root), "/seed", "--tmpfs", "/home/workspace"]
        command = ["bash", "-ec", 'cp -a /seed/. /home/workspace/; exec "$@"', "probe", *command]
    return subprocess.run(args + ["--", *command], capture_output=True, timeout=45)

PY_IMPORT = """
import importlib.util, pathlib, sys
p = pathlib.Path(sys.argv.pop()).resolve()
parts = [p.stem]
base = p.parent
if p.stem == '__init__':
    parts = []
while (base / '__init__.py').is_file():
    parts.insert(0, base.name)
    base = base.parent
sys.path[:0] = [str(p.parent), str(base), str(pathlib.Path.cwd())]
name = '.'.join(parts)
spec = importlib.util.spec_from_file_location(name, p)
module = importlib.util.module_from_spec(spec)
sys.modules[name] = module
spec.loader.exec_module(module)
print('ODE_IMPORT_RETURNED')
"""

def imports(root, paths, config):
    for path in paths:
        if path.suffix not in {".py", ".ts", ".tsx", ".mts", ".cts"}:
            continue
        js = path.suffix != ".py"
        code = ["python3", "-c", PY_IMPORT, str(path)]
        if js:
            code = ["/bun", "--no-install", "-e",
                    "await import(" + json.dumps("./" + str(path)) + "); console.log('ODE_IMPORT_RETURNED')"]
        try:
            result = sandbox(root, code, bun=js, writable=True)
            if result.returncode or b"ODE_IMPORT_RETURNED" not in result.stdout.splitlines():
                lines = result.stderr.decode(errors="replace").splitlines()
                # Do not relay arbitrary module output, only dependency names and exception types.
                detail = next((m.group(0) for line in lines for m in
                               [re.search(r"No module named '[\w.]+'|Cannot find (?:module|package) '[\w@/.\-]+'|cannot import name '[\w]+' from '[\w.]+'|[\w]+ not installed", line)] if m), None)
                yield f"{path}: import failed ({detail or 'exit ' + str(result.returncode)})"
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            yield f"{path}: {type(exc).__name__}"

def scratch(root, paths, config):
    cmd = ["bash", "install.sh", "--target", "/tmp/ode", "--adapter", "offline"]
    verify = """import json, pathlib, sys
r=json.load(open('/tmp/receipt'))
assert all(isinstance(r.get(k), list) for k in ('installed','skipped','failed','conflicted'))
assert r['installed'] and not (r['failed'] or r['conflicted'])
assert pathlib.Path('/tmp/ode/AGENTS.md').is_file()
"""
    script = '"$@" >/tmp/receipt && python3 -c ' + shlex.quote(verify)
    result = sandbox(root, ["bash", "-ec", script, "scratch", *cmd])
    if result.returncode:
        yield f"offline install, receipt or required target file failed (exit {result.returncode})"

def formats(root, paths, config):
    for path in paths:
        if path.suffix in {".json", ".yaml", ".yml"}:
            try:
                parser = json.loads if path.suffix == ".json" else yaml.safe_load
                content = (root / path).read_text()
                if path.name == "tsconfig.json":
                    # Preserve quoted strings while removing JSONC comments and trailing commas.
                    token = r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*[\s\S]*?\*/|,(?=\s*[}\]])'
                    content = re.sub(token, lambda m: m[1] or " ", content)
                parser(content)
            except (ValueError, yaml.YAMLError):
                yield f"{path}: malformed {path.suffix}"
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            yield f"{path}: generated bytecode"
        if path.suffix in {".py", ".md"} and "PROJECT" + "_REPO" in (root / path).read_text():
            yield f"{path}: unresolved repository placeholder"
    for name in ("README.md", "CHANGELOG.md", "N5/prefs/context_manifest.yaml",
                 "N5/config/emoji-legend.json", "N5/config/commit_targets.json"):
        if Path(name) not in paths:
            yield f"required file absent: {name}"

def suites(root, paths, config):
    for path in paths:
        if not path.name.startswith("test_") or path.suffix != ".py" or path.parts[0] == "ci":
            continue
        if path.name == "test_installer.py":
            # Installer tests use unittest discovery.
            code = ["python3", "-m", "unittest", "discover", "-s", str(path.parent), "-p", path.name]
        else:
            code = ["python3", str(path)]
        result = sandbox(root, code, writable=True)
        if result.returncode:
            yield f"{path}: test suite exit {result.returncode}"

CHECKS = {"formats": formats, "suites": suites,"ownership": ownership, "references": dead_refs, "privacy": privacy,
          "imports": imports, "scratch": scratch}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=[*CHECKS, "all"])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    original = args.root.resolve()
    paths = tracked(original)
    failed = False
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for path in paths:
            source = original / path
            if source.resolve() != source or not source.is_file():
                parser.exit(1, f"unsafe or missing tracked file: {path}\n")
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, root / path)
        config = json.loads((root / MAP).read_text())
        for name, check in CHECKS.items():
            if args.check not in (name, "all"):
                continue
            issues = list(check(root, paths, config))
            for issue in issues:
                print(name, issue)
            print(f"{name}: {len(issues)} failure(s)")
            failed |= bool(issues)
    return int(failed)

if __name__ == "__main__":
    sys.exit(main())
