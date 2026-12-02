"""Independently compare a fresh offline installation with its release payload."""
import hashlib
import base64
import json
from pathlib import Path
import stat
import re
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
    if load(regular(target, ".ode/manifest.json")).get("schema") == 3:
        return verify_profile(source, target, receipt_path)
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


def verify_profile(source, target, receipt_path):
    """Reconstruct rendered bytes independently from declared source and private snapshots."""
    spec = load(regular(source, "installer/manifest.json"))
    registry_path = regular(source, "installer/templates.json")
    require(digest(registry_path.read_bytes()) == spec["templates_sha256"], "template registry mismatch")
    registry = load(registry_path)
    profile_path = regular(target, ".ode/profile.json")
    require(stat.S_IMODE(profile_path.stat().st_mode) == 0o600 and
            stat.S_IMODE((target / ".ode").stat().st_mode) == 0o700, "private metadata permissions")
    profile = load(profile_path)
    mapping = {"{{ode.owner.name}}": profile["owner"]["name"], "{{ode.owner.handle}}": profile["owner"]["handle"],
               "{{ode.timezone}}": profile["timezone"], "{{ode.kind}}": profile["kind"]}
    payload = {}
    for name, item in spec["files"].items():
        data = regular(source, item["source"]).read_bytes()
        require(digest(data) == item["sha256"], "source payload mismatch")
        if profile["kind"] == "company" and name.startswith("Personal/"):
            continue
        key = "file/" + name
        if key in registry["entries"]:
            declaration = registry["entries"][key]
            require(declaration["sha256"] == digest(data), "template declaration mismatch")
            if declaration["format"] == "markdown":
                lines = data.decode().splitlines(keepends=True)
                for segment in declaration["segments"]:
                    require(lines[segment["line"]] == segment["text"], "prose segment mismatch")
                    lines[segment["line"]] = re.sub(r"\{\{ode\.[^{}]*\}\}", lambda match: mapping[match[0]], segment["text"])
                data = "".join(lines).encode()
            else:
                require(declaration["format"] == "json", "independent verifier does not support this template format")
                value = json.loads(data)
                for segment in declaration["segments"]:
                    field = value
                    for component in segment["path"][:-1]: field = field[component]
                    require(field[segment["path"][-1]] == segment["text"], "scalar template mismatch")
                    field[segment["path"][-1]] = re.sub(r"\{\{ode\.[^{}]*\}\}", lambda match: mapping[match[0]], segment["text"])
                data = encoded(value)
        require(b"{{ode" not in data, "surviving profile slot")
        payload[key] = (data, item["mode"])
    if profile["kind"] == "company":
        data = regular(source, "installer/company_contract.md").read_bytes()
        require(digest(data) == spec["company_contract_sha256"], "company contract mismatch")
        payload["file/Company/AGENTS.md"] = (data, 0o644)
    rules = load(regular(source, "installer/rules.json"))
    require(digest(encoded(rules)) == spec["rules_sha256"], "rule checksum mismatch")
    objects = {"rule/" + key: value for key, value in rules.items()}
    for entry in json.loads(payload["file/N5/personas/registry.json"][0]):
        body = payload["file/N5/personas/" + entry["file"]][0].decode().partition("\n---\n")[2]
        objects["persona/" + entry["slug"]] = {"name": entry["name"], "body": body}
    payload.update({key: (encoded(value), 0o600) for key, value in objects.items()})
    pack_path = target / ".ode/pack.json"
    if pack_path.exists():
        pack = load(regular(target, ".ode/pack.json"))
        for item in pack["files"]:
            data = base64.b64decode(item["data"], validate=True)
            require(digest(data) == item["sha256"] and item["path"].startswith("Company/Packs/" + pack["id"] + "/"), "pack content mismatch")
            payload["file/" + item["path"]] = (data, item["mode"])
        for item in pack["overrides"]:
            data, mode = payload[item["key"]]
            require(digest(data) == item["source_sha256"] and item["owner"] == "core", "pack shadow baseline mismatch")
            require(any(rule["key"] == item["key"] and rule["field"] == item["field"] and item["value"] in rule["values"]
                        for rule in registry["overrides"]), "undeclared pack field")
            value = json.loads(data); value[item["field"]] = item["value"]
            payload[item["key"]] = (encoded(value), mode)
    expected, delivered = {}, set()
    for key, (data, mode) in payload.items():
        path = key[5:] if key.startswith("file/") else ".ode/offline/" + key + ".json"
        actual = regular(target, path)
        require(actual.read_bytes() == data and stat.S_IMODE(actual.stat().st_mode) == mode, "rendered readback mismatch: " + key)
        expected[key] = {"sha256": digest(data), "mode": mode}; delivered.add(path)
    state = load(regular(target, ".ode/manifest.json")); receipt = load(receipt_path)
    info = target.stat()
    require(target.resolve() == target and state["target"] == {"path": str(target), "device": info.st_dev, "inode": info.st_ino}
            and state["adapter"] == state["binding"] == "offline", "target binding mismatch")
    require(state["version"] == receipt["version"] == spec["version"] and state["pending"] == {}
            and state["profile_sha256"] == digest(encoded(profile)), "generation mismatch")
    require(state["owned"] == receipt["verified"] == expected, "ownership/readback mismatch")
    require(not any(receipt[key] for key in ("failed", "conflicted", "planned", "retired")), "incomplete install")
    metadata = {".ode/manifest.json", ".ode/profile.json", ".ode/generations/" + state["generation"] + ".json"}
    if pack_path.exists(): metadata.add(".ode/pack.json")
    actual = {str(p.relative_to(target)) for p in target.rglob("*") if p.is_symlink() or not p.is_dir()}
    require(actual == delivered | metadata, "unexpected target contents")


if __name__ == "__main__":
    verify(*(Path(arg) for arg in sys.argv[1:]))
