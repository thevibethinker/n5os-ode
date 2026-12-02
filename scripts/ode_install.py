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
import secrets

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


DIR = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW


@contextmanager
def directory(start, parts, create=False):
    """Walk exclusively from pinned descriptors. Missing paths yield None."""
    fd = os.dup(start) if start is not None else None
    try:
        for part in parts:
            require(part not in {"", ".", ".."} and "/" not in part, "invalid path component")
            if fd is None:
                break
            try:
                child = os.open(part, DIR, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    os.close(fd)
                    fd = None
                    break
                try:
                    os.mkdir(part, mode=0o755, dir_fd=fd)
                except FileExistsError:
                    pass
                child = os.open(part, DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        if fd is not None:
            os.close(fd)


class Tree:
    def __init__(self, fd):
        self.fd = fd

    def read_file(self, name, max_size=None):
        parts = Path(name).parts
        with directory(self.fd, parts[:-1]) as parent:
            if parent is None:
                return None, None
            try:
                fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            except FileNotFoundError:
                return None, None
            with os.fdopen(fd, "rb") as stream:
                mode = os.fstat(fd).st_mode
                require(stat.S_ISREG(mode), f"expected regular file at {name}")
                if max_size is not None:
                    require(os.fstat(fd).st_size <= max_size, "input exceeds size limit")
                data = stream.read() if max_size is None else stream.read(max_size + 1)
                require(max_size is None or len(data) <= max_size, "input exceeds size limit")
                return data, stat.S_IMODE(mode)

    def read(self, name, max_size=None):
        return self.read_file(name, max_size)[0]

    def file_stamp(self, name):
        data, mode = self.read_file(name)
        return None if data is None else stamp(data, mode)

    def write(self, name, data, mode=0o600, create_only=False):
        parts = Path(name).parts
        with directory(self.fd, parts[:-1], create=True) as parent:
            temp = ".ode-tmp-" + secrets.token_hex(16)
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fchmod(fd, mode)
                    os.fsync(fd)
                if create_only:
                    os.link(temp, parts[-1], src_dir_fd=parent, dst_dir_fd=parent,
                            follow_symlinks=False)
                else:
                    os.replace(temp, parts[-1], src_dir_fd=parent, dst_dir_fd=parent)
                os.fsync(parent)
            finally:
                try:
                    os.unlink(temp, dir_fd=parent)
                except FileNotFoundError:
                    pass


@contextmanager
def open_tree(path, create=False):
    anchor = os.open("/", DIR)
    try:
        with directory(anchor, path.parts[1:], create=create) as fd:
            yield Tree(fd)
    finally:
        os.close(anchor)


def stamp(data, mode):
    return {"sha256": digest(data), "mode": mode}


def validate_stamp(value):
    require(isinstance(value, dict) and set(value) == {"sha256", "mode"}
            and isinstance(value["sha256"], str) and HASH.fullmatch(value["sha256"])
            and type(value["mode"]) is int and 0 <= value["mode"] <= 0o777,
            "invalid content stamp")


def package(source):
    spec = decode(source.read("installer/manifest.json"))
    require(spec["schema"] == 1 and isinstance(spec["version"], str) and spec["version"],
            "invalid package version")
    files = {}
    for name, item in spec["files"].items():
        data = source.read(relative(item["source"]))
        require(data is not None and digest(data) == item["sha256"] and
                item["mode"] in {0o644, 0o755}, f"invalid package entry {name}")
        files[relative(name)] = (data, item["mode"])
    require(ROOT_CONTRACTS <= files.keys(), "missing root contracts")
    rules = decode(source.read("installer/rules.json"))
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
        header, separator, prompt = body.partition("\n---\n")
        require(header.startswith("---\n") and separator and prompt.strip(), "invalid persona frontmatter")
        objects[key] = {"name": item["name"], "body": prompt}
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
        path = ".ode/offline/" + key + ".json"
        data = self.root.read(path)
        value = None if data is None else decode(data)
        if op == "put":
            require(value == fields["expected"], "resource changed before write")
            value = fields["value"]
            self.root.write(path, encoded(value), create_only=data is None)
        return value


def sync(args, receipt):
    with open_tree(SOURCE) as source:
        version, files, objects = package(source)
    require(".." not in Path(args.target).parts, "parent components in target")
    target = Path(args.target).absolute()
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
    receipt.update(version=version, adapter=args.adapter, verified={}, planned=[], dry_run=args.dry_run)
    with open_tree(target, create=not args.dry_run and not args.update) as tree:
        identity = None
        if tree.fd is not None:
            fcntl.flock(tree.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            info = os.fstat(tree.fd)
            identity = {"path": str(target), "device": info.st_dev, "inode": info.st_ino}
        manifest = ".ode/manifest.json"
        raw = tree.read(manifest)
        if raw is None:
            with directory(tree.fd, [".ode"]) as meta:
                require(not args.update and meta is None, "missing installation manifest or occupied metadata directory")
            state = {"schema": 2, "target": identity, "adapter": args.adapter, "binding": binding,
                     "version": None, "owned": {}, "pending": {}}
        else:
            require(args.update, "target already initialized; use --update")
            state = decode(raw)
        require(state["schema"] == 2 and state["target"] == identity and state["adapter"] == args.adapter and state["binding"] == binding and
                isinstance(state["owned"], dict) and isinstance(state["pending"], dict)
                and (state["version"] is None or isinstance(state["version"], str)), "invalid target manifest")
        for entries in (state["owned"], state["pending"]):
            for key, value in entries.items():
                if key.startswith("file/"):
                    relative(key[5:])
                else:
                    require(KEY.fullmatch(key), "invalid manifest key")
                validate_stamp(value)
        if raw is None and not args.dry_run:
            tree.write(manifest, encoded(state), create_only=True)
        adapter = zo or Adapter(tree, command)
        entries = {"file/" + key: value for key, value in files.items()}
        entries.update({key: (encoded(value), 0o600) for key, value in sorted(objects.items())})
        for key, (data, mode) in entries.items():
            desired = stamp(data, mode)
            file = key.startswith("file/")
            try:
                if file:
                    path = key[5:]
                    current = tree.file_stamp(path)
                else:
                    value = adapter.request("get", key)
                    current = None if value is None else stamp(encoded(value), mode)
                owned = state["owned"].get(key)
                pending = state["pending"].get(key)
                if pending and current == pending:
                    owned = state["owned"][key] = pending
                    del state["pending"][key]
                    if not args.dry_run:
                        tree.write(manifest, encoded(state))
                if pending and args.adapter != "offline" and current != pending and not file:
                    raise ValueError("unconfirmed remote operation; reconcile the host before retrying")
                if current != owned:
                    receipt["conflicted"].append(key)
                    continue
                if current == desired:
                    receipt["verified"][key] = desired
                    receipt["skipped"].append(key)
                    continue
                if zo and not file:
                    adapter.request("check", key, expected=value, value=objects[key],
                                    planned=receipt["planned"] if args.dry_run else ())
                if args.dry_run:
                    receipt["planned"].append(key)
                    continue
                state["pending"][key] = desired
                tree.write(manifest, encoded(state))
                if file:
                    require(tree.file_stamp(path) == current, "file changed before write")
                    tree.write(path, data, mode, create_only=current is None)
                    observed = tree.file_stamp(path)
                else:
                    adapter.request("put", key, expected=value, value=objects[key])
                    observed = stamp(encoded(adapter.request("get", key)), mode)
                require(observed == desired, "readback mismatch")
                state["owned"][key] = desired
                del state["pending"][key]
                tree.write(manifest, encoded(state))
                receipt["verified"][key] = desired
                receipt["installed"].append(key)
            except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError, HTTPException) as error:
                receipt["failed"].append({"key": key, "error": str(error)})
                break
        receipt["retired"] = sorted((state["owned"].keys() | state["pending"].keys()) - entries.keys())
        if not args.dry_run and not receipt["conflicted"] and not receipt["failed"] and state["version"] != version:
            state["version"] = version
            tree.write(manifest, encoded(state))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True)
    parser.add_argument("--adapter", required=True, choices=["offline", "command", "zo"])
    parser.add_argument("--adapter-command")
    parser.add_argument("--zo-namespace")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--profile", help="private JSON profile, required for a new installation")
    parser.add_argument("--change-profile", action="store_true")
    parser.add_argument("--migrate", action="store_true", help="preview migration from a bound schema-2 install")
    parser.add_argument("--pack", help="private pack source directory")
    parser.add_argument("--remove-pack", action="store_true")
    parser.add_argument("--confirm-plan", help="fingerprint from a reviewed preview")
    parser.add_argument("--maintenance", action="store_true", help="acknowledge exclusive host maintenance access")
    parser.add_argument("--rollback", help="generation identifier to reverse; additions are retained")
    args = parser.parse_args()
    receipt = {key: [] for key in ("installed", "skipped", "conflicted", "failed")}
    try:
        import ode_layers
        if args.rollback:
            ode_layers.rollback(args, receipt)
        else:
            ode_layers.sync(args, receipt)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError, HTTPException) as error:
        receipt["failed"].append({"key": "installation", "error": str(error)})
    print(json.dumps(receipt, sort_keys=True))
    return int(bool(receipt["conflicted"] or receipt["failed"]))


if __name__ == "__main__":
    raise SystemExit(main())
