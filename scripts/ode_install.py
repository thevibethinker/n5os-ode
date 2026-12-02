"""Install a versioned Ode package. All writes require an explicit target and adapter."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1]
ROOT_CONTRACTS = {"AGENTS.md", "CLAUDE.md", "CODEX.md", "POLICY.md", "WORKSPACE_MAP.md",
                  "Documents/System/Maintainer-Playbook.md", "N5/HARNESS_CONTRACT.md",
                  "N5/SESSION_STATE_POLICY.md"}
KEY = re.compile(r"(rule|persona)/[a-z][a-z0-9-]*")
HASH = re.compile(r"[a-f0-9]{64}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def decode(data):
    return json.loads(data, object_pairs_hook=unique)


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def relative(name):
    require(isinstance(name, str) and name and "\\" not in name, "invalid path")
    path = PurePosixPath(name)
    require(not path.is_absolute() and str(path) == name and
            all(part not in {"..", ".", ".git", ".ode"} for part in path.parts)
            and path.parts, "unsafe or reserved path")
    return name


def safe(path):
    """Reject symlinks throughout a path and non-directory ancestors."""
    for part in (*reversed(path.parents), path):
        require(not part.is_symlink(), f"symlink at {part.name}")
        if part != path and part.exists():
            require(part.is_dir(), f"non-directory ancestor {part.name}")
    return path


def read(path):
    safe(path)
    if not path.exists():
        return None
    require(path.is_file(), f"expected regular file at {path.name}")
    return path.read_bytes()


def write(path, data, mode=0o600):
    safe(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        name = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            os.fchmod(temp.fileno(), mode)
            os.fsync(temp.fileno())
            os.replace(name, path)
        finally:
            name.unlink(missing_ok=True)


def stamp(data, mode):
    return {"sha256": digest(data), "mode": mode}


def file_stamp(path):
    data = read(path)
    return None if data is None else stamp(data, stat.S_IMODE(path.stat().st_mode))


def validate_stamp(value):
    require(isinstance(value, dict) and set(value) == {"sha256", "mode"}
            and isinstance(value["sha256"], str) and HASH.fullmatch(value["sha256"])
            and type(value["mode"]) is int and 0 <= value["mode"] <= 0o777,
            "invalid content stamp")


def package():
    spec = decode(read(SOURCE / "installer/manifest.json"))
    require(spec["schema"] == 1 and isinstance(spec["version"], str) and spec["version"],
            "invalid package version")
    files = {}
    for name, item in spec["files"].items():
        path = SOURCE / relative(item["source"])
        data = read(path)
        require(data is not None and digest(data) == item["sha256"] and
                item["mode"] in {0o644, 0o755}, f"invalid package entry {name}")
        files[relative(name)] = (data, item["mode"])
    require(ROOT_CONTRACTS <= files.keys(), "missing root contracts")
    rules = decode(read(SOURCE / "installer/rules.json"))
    require(digest(encoded(rules)) == spec["rules_sha256"], "rules checksum mismatch")
    objects = {}
    for key, rule in rules.items():
        require(isinstance(rule["instruction"], str) and rule["instruction"].strip()
                and isinstance(rule["condition"], str), "invalid rule")
        objects["rule/" + key] = rule
    registry = decode(files["N5/personas/registry.json"][0])
    for item in registry:
        key = "persona/" + item["slug"]
        require(key not in objects and item["file"] == item["slug"] + ".md",
                "invalid or duplicate persona key")
        body = files["N5/personas/" + item["file"]][0].decode()
        objects[key] = {"name": item["name"], "body": body}
    require(all(KEY.fullmatch(key) for key in objects), "invalid resource key")
    return spec["version"], files, objects


class Adapter:
    def __init__(self, root, command):
        self.root = root
        self.command = command

    def request(self, op, key, **fields):
        if self.command:
            payload = {"operation": op, "key": key, **fields}
            proc = subprocess.run([self.command], input=encoded(payload), capture_output=True,
                                  timeout=30, check=True)
            response = decode(proc.stdout)
            require(response["key"] == key and response["ok"] is True, "adapter rejected request")
            return response["value"]
        path = self.root / "offline" / (key + ".json")
        data = read(path)
        value = None if data is None else decode(data)
        if op == "put":
            require(value == fields["expected"], "resource changed before write")
            value = fields["value"]
            write(path, encoded(value))
        return value


@contextmanager
def locked(target):
    target.mkdir(parents=True, exist_ok=True)
    fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def sync(args, receipt):
    version, files, objects = package()
    require(".." not in Path(args.target).parts, "parent components in target")
    target = safe(Path(args.target).absolute())
    require(target != SOURCE and SOURCE not in target.parents and target not in SOURCE.parents,
            "target overlaps source checkout")
    command = args.adapter_command
    require((args.adapter == "command") == bool(command), "command adapter needs an executable")
    if command:
        require(Path(command).is_absolute(), "use absolute adapter executable")
    binding = command if command else args.adapter
    zo = None
    if args.adapter == "zo":
        from ode_zo_adapter import ZoAdapter
        zo = ZoAdapter(os.environ.get("ZO_CLIENT_IDENTITY_TOKEN"), args.zo_namespace)
        binding = zo.binding
    else:
        require(not args.zo_namespace, "Zo namespace requires Zo adapter")
    receipt.update(version=version, adapter=args.adapter, verified={})
    with locked(target):
        meta = safe(target / ".ode")
        manifest = safe(meta / "manifest.json")
        raw = read(manifest)
        if raw is None:
            require(not args.update and not meta.exists(), "missing installation manifest or occupied metadata directory")
            state = {"schema": 1, "adapter": args.adapter, "binding": binding, "version": None, "owned": {}, "pending": {}}
        else:
            require(args.update, "target already initialized; use --update")
            state = decode(raw)
        require(state["schema"] == 1 and state["adapter"] == args.adapter and state["binding"] == binding and
                isinstance(state["owned"], dict) and isinstance(state["pending"], dict)
                and (state["version"] is None or isinstance(state["version"], str)), "invalid target manifest")
        for entries in (state["owned"], state["pending"]):
            for key, value in entries.items():
                if key.startswith("file/"):
                    relative(key[5:])
                else:
                    require(KEY.fullmatch(key), "invalid manifest key")
                validate_stamp(value)
        if raw is None:
            write(manifest, encoded(state))
        adapter = zo or Adapter(meta, command)
        entries = {"file/" + key: value for key, value in files.items()}
        entries.update({key: (encoded(value), 0o600) for key, value in sorted(objects.items())})
        for key, (data, mode) in entries.items():
            desired = stamp(data, mode)
            file = key.startswith("file/")
            try:
                if file:
                    path = target / key[5:]
                    current = file_stamp(path)
                else:
                    value = adapter.request("get", key)
                    current = None if value is None else stamp(encoded(value), mode)
                owned = state["owned"].get(key)
                pending = state["pending"].get(key)
                if pending and current == pending:
                    owned = state["owned"][key] = pending
                    del state["pending"][key]
                    write(manifest, encoded(state))
                if pending and args.adapter != "offline" and current != pending and key not in state["owned"] and not file:
                    raise ValueError("unconfirmed remote create; reconcile the host before retrying")
                if current != owned:
                    receipt["conflicted"].append(key)
                    continue
                if current == desired:
                    receipt["verified"][key] = desired
                    receipt["skipped"].append(key)
                    continue
                state["pending"][key] = desired
                write(manifest, encoded(state))
                if file:
                    require(file_stamp(path) == current, "file changed before write")
                    write(path, data, mode)
                    observed = file_stamp(path)
                else:
                    adapter.request("put", key, expected=value, value=objects[key])
                    observed = stamp(encoded(adapter.request("get", key)), mode)
                require(observed == desired, "readback mismatch")
                state["owned"][key] = desired
                del state["pending"][key]
                write(manifest, encoded(state))
                receipt["verified"][key] = desired
                receipt["installed"].append(key)
            except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError, HTTPException) as error:
                receipt["failed"].append({"key": key, "error": str(error)})
                break
        receipt["retired"] = sorted((state["owned"].keys() | state["pending"].keys()) - entries.keys())
        if not receipt["conflicted"] and not receipt["failed"] and state["version"] != version:
            state["version"] = version
            write(manifest, encoded(state))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True)
    parser.add_argument("--adapter", required=True, choices=["offline", "command", "zo"])
    parser.add_argument("--adapter-command")
    parser.add_argument("--zo-namespace")
    parser.add_argument("--update", action="store_true")
    args = parser.parse_args()
    receipt = {key: [] for key in ("installed", "skipped", "conflicted", "failed")}
    try:
        sync(args, receipt)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError, HTTPException) as error:
        receipt["failed"].append({"key": "installation", "error": str(error)})
    print(json.dumps(receipt, sort_keys=True))
    return int(bool(receipt["conflicted"] or receipt["failed"]))


if __name__ == "__main__":
    raise SystemExit(main())
