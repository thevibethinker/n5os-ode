"""Independently compare a fresh offline installation with its release payload."""
import hashlib
import json
from pathlib import Path
import stat
import sys

CONTRACTS = {
    "AGENTS.md", "CLAUDE.md", "CODEX.md", "POLICY.md", "WORKSPACE_MAP.md",
    "Documents/System/Maintainer-Playbook.md", "N5/HARNESS_CONTRACT.md",
    "N5/SESSION_STATE_POLICY.md",
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def load(path):
    def unique(pairs):
        result = dict(pairs)
        require(len(pairs) == len(result), "duplicate JSON key")
        return result
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def regular(root, name):
    path = root / name
    require(not Path(name).is_absolute() and ".." not in Path(name).parts and
            path.resolve() == path and path.is_file(), "invalid payload path")
    return path


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify(source, target, receipt_path):
    spec = load(regular(source, "installer/manifest.json"))
    require(spec["schema"] == 1 and CONTRACTS <= spec["files"].keys(), "missing release contracts")
    expected = {}
    delivered = set()

    def compare(key, path, data, mode):
        actual = regular(target, path)
        require(stat.S_IMODE(actual.stat().st_mode) == mode and actual.read_bytes() == data,
                "installed bytes or mode mismatch for " + key)
        expected[key] = {"sha256": digest(data), "mode": mode}
        delivered.add(path)

    for name, entry in spec["files"].items():
        data = regular(source, entry["source"]).read_bytes()
        mode = entry["mode"]
        require(mode in {0o644, 0o755} and entry["sha256"] == digest(data), "release source mismatch")
        if name in CONTRACTS:
            require(name == entry["source"] and data.strip(), "empty or substituted root contract")
        compare("file/" + name, name, data, mode)

    rules = load(regular(source, "installer/rules.json"))
    require(digest(encoded(rules)) == spec["rules_sha256"], "rule checksum mismatch")
    objects = {"rule/" + key: value for key, value in rules.items()}
    require("N5/personas/registry.json" in spec["files"], "missing persona registry")
    for entry in load(regular(target, "N5/personas/registry.json")):
        path = "N5/personas/" + entry["file"]
        require(path in spec["files"], "undeclared persona source")
        contents = regular(target, path).read_text()
        header, boundary, body = contents.partition("\n---\n")
        key = "persona/" + entry["slug"]
        require(key not in objects and header.startswith("---\n") and boundary and body.strip(),
                "invalid persona declaration")
        objects[key] = {"name": entry["name"], "body": body}
    for key, value in objects.items():
        compare(key, ".ode/offline/" + key + ".json", encoded(value), 0o600)

    state = load(regular(target, ".ode/manifest.json"))
    receipt = load(receipt_path)
    identity = target.stat()
    require(target.resolve() == target and state["schema"] == 2 and
            state["target"] == {"path": str(target), "device": identity.st_dev, "inode": identity.st_ino}
            and state["adapter"] == state["binding"] == "offline", "wrong target binding")
    require(receipt["adapter"] == "offline" and receipt["dry_run"] is False and
            receipt["version"] == state["version"] == spec["version"], "release identity mismatch")
    require(state["pending"] == {} and state["owned"] == receipt["verified"] == expected,
            "missing or dishonest ownership or verification stamp")
    require(all(receipt[k] == [] for k in ("failed", "conflicted", "skipped", "planned", "retired"))
            and sorted(receipt["installed"]) == sorted(expected), "incomplete receipt")
    actual = {str(p.relative_to(target)) for p in target.rglob("*") if p.is_symlink() or not p.is_dir()}
    require(actual == delivered | {".ode/manifest.json"}, "unexpected target contents")


if __name__ == "__main__":
    verify(*(Path(arg) for arg in sys.argv[1:]))
