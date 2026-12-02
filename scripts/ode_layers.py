"""Profile-aware installation with preflight, private layers and recoverable generations."""
import base64
import copy
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat

import ode_install as io
import ode_profiles as profiles


def key_valid(key: str) -> None:
    if key.startswith("file/"):
        io.relative(key[5:])
    else:
        io.require(io.KEY.fullmatch(key), "invalid resource key")


def packed(data: bytes | None, mode: int | None) -> dict | None:
    return None if data is None else {"data": base64.b64encode(data).decode(), "mode": mode}


def unpacked(value: dict | None) -> tuple[bytes | None, int | None]:
    if value is None:
        return None, None
    profiles.exact(value, {"data", "mode"}, "saved content")
    io.require(type(value["mode"]) is int and 0 <= value["mode"] <= 0o777, "invalid saved mode")
    return base64.b64decode(value["data"], validate=True), value["mode"]


def entries(files: dict, objects: dict) -> dict:
    result = {"file/" + name: item for name, item in files.items()}
    result.update({key: (io.encoded(value), 0o600) for key, value in sorted(objects.items())})
    return result


def read_pack(path: str, source: Path, target: Path) -> dict:
    root = Path(path).absolute()
    io.require(".." not in root.parts and root != source and source not in root.parents
               and root not in source.parents and root != target and target not in root.parents
               and root not in target.parents, "pack overlaps source or target")
    with io.open_tree(root) as tree:
        raw = tree.read("pack.json", max_size=1048576)
        io.require(raw is not None and len(raw) <= 1048576, "invalid pack manifest")
        spec = io.decode(raw)
        profiles.exact(spec, {"schema", "id", "release", "files", "overrides"}, "pack")
        io.require(spec["schema"] == 1 and type(spec["schema"]) is int, "invalid pack version")
        profiles.identifier(spec["id"], "pack.id")
        io.require(type(spec["release"]) is str and re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", spec["release"]),
                   "invalid pack release")
        io.require(type(spec["files"]) is list and len(spec["files"]) <= 10000
                   and type(spec["overrides"]) is list and len(spec["overrides"]) <= 100,
                   "invalid pack entries")
        copied = []
        seen = set()
        total = 0
        for item in spec["files"]:
            profiles.exact(item, {"path", "source", "sha256", "mode"}, "pack file")
            path = io.relative(item["path"])
            io.require(path.startswith("Company/Packs/" + spec["id"] + "/") and path not in seen,
                       "pack path outside namespace or duplicated")
            seen.add(path)
            data = tree.read(io.relative(item["source"]), max_size=64 * 1024 * 1024 - total)
            io.require(data is not None and io.digest(data) == item["sha256"]
                       and item["mode"] in {0o600, 0o644, 0o700, 0o755}, "invalid pack file content")
            total += len(data)
            io.require(total <= 64 * 1024 * 1024, "pack exceeds local 64 MiB snapshot limit")
            copied.append({"path": path, "sha256": item["sha256"], **packed(data, item["mode"])})
        return {**spec, "files": copied}


def apply_pack(core: dict, pack: dict | None, registry: dict, source_hashes: dict) -> tuple[dict, dict]:
    effective = dict(core)
    contributors = {key: {"layer": "core", "source_sha256": source_hashes[key],
                          "rendered": io.stamp(*value)} for key, value in core.items()}
    if pack is None:
        return effective, contributors
    profiles.identifier(pack["id"], "pack.id")
    for item in pack["files"]:
        key = "file/" + io.relative(item["path"])
        io.require(item["path"].startswith("Company/Packs/" + pack["id"] + "/") and key not in effective,
                   "pack collision or namespace escape")
        data, mode = unpacked({"data": item["data"], "mode": item["mode"]})
        io.require(io.digest(data) == item["sha256"], "stored pack mismatch")
        effective[key] = (data, mode)
        contributors[key] = {"layer": pack["id"], "source_sha256": item["sha256"],
                             "rendered": io.stamp(data, mode)}
    seen = set()
    for override in pack["overrides"]:
        profiles.exact(override, {"key", "field", "owner", "source_sha256", "value"}, "pack override")
        key = override["key"]
        selector = (key, override["field"])
        io.require(selector not in seen and override["owner"] == "core" and key in core,
                   "invalid override ownership")
        seen.add(selector)
        allowed = next((entry for entry in registry["overrides"]
                        if entry["key"] == key and entry["field"] == override["field"]), None)
        io.require(allowed is not None and key.startswith("file/N5/config/")
                   and key.endswith(".json"), "undeclared customization point")
        io.require(source_hashes[key] == override["source_sha256"], "stale override source; rebase pack")
        io.require(override["value"] in allowed["values"] and type(override["value"]) is str,
                   "invalid preference value")
        data, mode = effective[key]
        value = io.decode(data)
        io.require(type(value) is dict and override["field"] in value, "invalid typed field selector")
        value[override["field"]] = override["value"]
        result = io.encoded(value)
        effective[key] = (result, mode)
        contributors[key] = {"layer": pack["id"], "underlying": "core",
                             "source_sha256": source_hashes[key], "field": override["field"],
                             "rendered": io.stamp(result, mode)}
    return effective, contributors


def observe(tree: io.Tree, adapter: io.Adapter, key: str) -> tuple[bytes | None, int | None]:
    if key.startswith("file/"):
        return tree.read_file(key[5:])
    value = adapter.request("get", key)
    return (None, None) if value is None else (io.encoded(value), 0o600)


def current_stamp(value: tuple) -> dict | None:
    return None if value[0] is None else io.stamp(*value)


def validate_snapshots(state: dict, profile: bytes | None, pack: bytes | None) -> None:
    """Bind private snapshot bytes to the ownership generation that declares them."""
    if state["schema"] == 2:
        io.require(profile is None and pack is None, "legacy generation cannot declare private snapshots")
        return
    io.require(profile is not None and io.digest(profile) == state["profile_sha256"],
               "generation profile snapshot does not match its digest")
    layers = [item for item in state["layers"] if item["id"] != "core"]
    io.require(len(layers) == (1 if pack is not None else 0)
               and (pack is None or layers[0]["manifest_sha256"] == io.digest(pack)),
               "generation pack snapshot does not match its digest")


def private_meta(tree: io.Tree) -> None:
    with io.directory(tree.fd, [".ode"], create=True) as fd:
        os.fchmod(fd, 0o700)


def remove_metadata(tree: io.Tree, name: str) -> None:
    with io.directory(tree.fd, [".ode"]) as fd:
        if fd is not None:
            try:
                os.unlink(name, dir_fd=fd)
                os.fsync(fd)
            except FileNotFoundError:
                pass


def load_state(tree: io.Tree, args, identity: dict | None, binding: str,
               rollback_recovery: bool = False) -> tuple[dict, bytes | None]:
    raw = tree.read(".ode/manifest.json")
    if raw is None:
        with io.directory(tree.fd, [".ode"]) as fd:
            io.require(not args.update and fd is None, "missing manifest or occupied metadata")
        return {"schema": 3, "target": identity, "binding": binding, "adapter": args.adapter,
                "version": None, "owned": {}, "pending": {}, "generation": None,
                "profile_sha256": None, "layers": [], "contributors": {}}, None
    io.require(args.update, "target already initialized; use --update")
    state = io.decode(raw)
    io.require(state.get("schema") in {2, 3} and state.get("target") == identity
               and state.get("binding") == binding and state.get("adapter") == args.adapter,
               "invalid target binding or schema")
    for group in (state["owned"], state["pending"]):
        io.require(type(group) is dict, "invalid ownership journal")
        for key, value in group.items():
            key_valid(key)
            io.validate_stamp(value)
    if state["schema"] == 2:
        if not rollback_recovery:
            io.require(args.migrate and args.profile and not state["pending"],
                       "legacy install requires --migrate --profile and resolved pending operations")
            state.update(schema=3, generation=None, profile_sha256=None, layers=[], contributors={})
    else:
        io.require(not args.migrate, "installation already migrated")
        with io.directory(tree.fd, [".ode"]) as fd:
            io.require(fd is not None and stat.S_IMODE(os.fstat(fd).st_mode) == 0o700,
                       "metadata directory permissions must be private")
        for name in ("manifest.json", "profile.json", "pack.json", "transaction.json", "rollback.json"):
            data, mode = tree.read_file(".ode/" + name)
            io.require(data is None or mode == 0o600, "metadata file permissions must be private")
    return state, raw


def binding_and_adapter(args, tree: io.Tree) -> tuple[str, object]:
    io.require((args.adapter == "command") == bool(args.adapter_command), "command adapter requires executable")
    if args.adapter_command:
        io.require(Path(args.adapter_command).is_absolute(), "adapter command must be absolute")
    if args.adapter == "zo":
        from ode_zo_adapter import ZoAdapter
        adapter = ZoAdapter(os.environ.get("ZO_CLIENT_IDENTITY_TOKEN"), args.zo_namespace)
        return adapter.binding, adapter
    io.require(not args.zo_namespace, "Zo namespace requires Zo adapter")
    return args.adapter_command or args.adapter, io.Adapter(tree, args.adapter_command)


def sync(args, receipt: dict) -> None:
    io.require(not (args.pack and args.remove_pack), "pack install and removal are mutually exclusive")
    target = Path(args.target).absolute()
    io.require(".." not in target.parts and target != io.SOURCE and target not in io.SOURCE.parents
               and io.SOURCE not in target.parents, "target overlaps source or uses parent components")
    if args.profile:
        profile_path = Path(args.profile).absolute()
        io.require(profile_path != target and target not in profile_path.parents,
                   "supplied profile must be outside the installation target")
    with io.open_tree(io.SOURCE) as source:
        version, files, objects = io.package(source)
        registry = io.decode(source.read("installer/templates.json"))
        spec_bytes = source.read("installer/manifest.json")
        supplied = profiles.read_private(args.profile, io.SOURCE) if args.profile else None
        new_pack = read_pack(args.pack, io.SOURCE, target) if args.pack else None
        with io.open_tree(target) as initial:
            binding, initial_adapter = binding_and_adapter(args, initial)
            identity = None
            if initial.fd is not None:
                info = os.fstat(initial.fd)
                identity = {"path": str(target), "device": info.st_dev, "inode": info.st_ino}
            state, raw = load_state(initial, args, identity, binding)
            io.require(initial.read(".ode/rollback.json") is None, "unfinished rollback requires reconciliation")
            saved_profile = initial.read(".ode/profile.json")
            txn_raw = initial.read(".ode/transaction.json")
            transaction = io.decode(txn_raw) if txn_raw else None
            remove_pack = args.remove_pack
            if transaction:
                saved_removal = transaction.get("remove_pack", transaction["pack"] is None
                                                and transaction["previous_pack"] is not None)
                io.require(type(saved_removal) is bool and (not args.remove_pack or saved_removal)
                           and (not saved_removal or not args.pack),
                           "unfinished plan differs; reconcile before changing plan")
                remove_pack = saved_removal
            stored = profiles.parse(saved_profile) if saved_profile else None
            if stored is not None and state["profile_sha256"]:
                io.require(io.digest(io.encoded(stored)) == state["profile_sha256"]
                           or transaction is not None, "profile snapshot drift")
            if supplied is None:
                supplied = profiles.validate(transaction["profile"]) if transaction else stored
            io.require(supplied is not None, "new installation requires --profile")
            changed_profile = stored is not None and supplied != stored
            io.require(stored is None or stored["kind"] == supplied["kind"],
                       "profile kind change requires a fresh target and explicit data migration")
            io.require(not changed_profile or args.change_profile or transaction is not None,
                       "profile change requires --change-profile")
            io.require(not args.change_profile or args.profile, "profile change requires explicit profile")
            if supplied["kind"] == "company":
                with io.directory(initial.fd, ["Personal"]) as personal:
                    io.require(personal is None, "company target contains Personal; reconcile privately before migration")
            pack_raw = initial.read(".ode/pack.json")
            old_pack = io.decode(pack_raw) if pack_raw else None
            if transaction is None:
                pack_layers = [item for item in state["layers"] if item["id"] != "core"]
                io.require(len(pack_layers) == (1 if old_pack else 0)
                           and (old_pack is None or (pack_layers[0]["id"] == old_pack["id"]
                                and pack_layers[0]["manifest_sha256"] == io.digest(io.encoded(old_pack)))),
                           "stored pack snapshot drift; restore its verified snapshot before updating")
            if transaction and not args.pack:
                old_pack = transaction["previous_pack"] if remove_pack else transaction["pack"]
            if remove_pack:
                io.require(old_pack is not None, "no private pack installed")
                pack = None
            else:
                pack = new_pack if new_pack else old_pack
                io.require(not new_pack or not old_pack or new_pack["id"] == old_pack["id"],
                           "remove existing pack before replacing its identity")
            io.require(pack is None or supplied["kind"] == "company", "private company pack requires company profile")
            rendered_files, rendered_objects = profiles.render(version, files, objects, source, supplied)
            core = entries(rendered_files, rendered_objects)
            original = entries(files, objects)
            source_hashes = {key: io.digest(original.get(key, value)[0]) for key, value in core.items()}
            effective, contributors = apply_pack(core, pack, registry, source_hashes)
    desired_stamps = {key: io.stamp(*value) for key, value in effective.items()}
    plan_data = {"version": version, "source_manifest": io.digest(spec_bytes), "profile": supplied,
                 "pack": pack, "desired": desired_stamps, "remove_pack": remove_pack}
    plan_hash = io.digest(io.encoded(plan_data))
    receipt.update(version=version, adapter=args.adapter, dry_run=args.dry_run, verified={}, planned=[],
                   retired=[], plan_sha256=plan_hash)
    special = remove_pack or changed_profile or args.migrate
    if transaction:
        io.require(transaction["plan_sha256"] == plan_hash, "unfinished plan differs; reconcile before changing plan")
    io.require(args.dry_run or transaction is not None or not special or args.confirm_plan == plan_hash,
               "migration, profile change or pack removal requires matching preview --confirm-plan")
    io.require(args.adapter == "offline" or args.dry_run or args.maintenance,
               "remote writes require --maintenance exclusive access acknowledgement")
    with ExitStack() as stack:
        tree = stack.enter_context(io.open_tree(target))
        if tree.fd is not None:
            fcntl.flock(tree.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        binding, adapter = binding_and_adapter(args, tree)
        info = os.fstat(tree.fd) if tree.fd is not None else None
        identity = None if info is None else {"path": str(target), "device": info.st_dev, "inode": info.st_ino}
        locked_state, locked_raw = load_state(tree, args, identity, binding)
        io.require(locked_raw == raw, "installation changed before lock")
        state = locked_state
        before = {}
        changes = []
        proposed_owned = dict(state["owned"])
        proposed_pending = dict(state["pending"])
        for key, value in effective.items():
            current = observe(tree, adapter, key)
            current_hash = current_stamp(current)
            owned, pending = proposed_owned.get(key), proposed_pending.get(key)
            if pending and current_hash == pending:
                owned = proposed_owned[key] = pending
                proposed_pending.pop(key)
            if pending and current_hash != pending and not key.startswith("file/") and args.adapter != "offline":
                receipt["failed"].append({"key": key, "error": "unconfirmed remote operation; reconcile before retry"})
                continue
            if current_hash != owned:
                receipt["conflicted"].append(key)
                continue
            before[key] = packed(*current)
            if current_hash == desired_stamps[key]:
                receipt["verified"][key] = current_hash
                receipt["skipped"].append(key)
            else:
                if args.adapter == "zo" and not key.startswith("file/"):
                    adapter.request("check", key, expected=None if current[0] is None else io.decode(current[0]),
                                    value=io.decode(value[0]), planned=receipt["planned"])
                changes.append(key)
                receipt["planned"].append(key)
        retired = sorted((state["owned"].keys() | state["pending"].keys()) - effective.keys())
        receipt["retired"] = retired
        for key in retired:
            current = current_stamp(observe(tree, adapter, key))
            if current != state["owned"].get(key) or key in state["pending"]:
                receipt["conflicted"].append(key)
            if key.startswith("rule/"):
                receipt["failed"].append({"key": key, "error": "retired host rule requires explicit reconciliation; deletion unsupported"})
        if receipt["failed"] or receipt["conflicted"] or args.dry_run:
            return
        if tree.fd is None:
            io.require(not args.update, "update target disappeared")
            tree = stack.enter_context(io.open_tree(target, create=True))
            fcntl.flock(tree.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            info = os.fstat(tree.fd)
            identity = {"path": str(target), "device": info.st_dev, "inode": info.st_ino}
            binding, adapter = binding_and_adapter(args, tree)
            state, appeared = load_state(tree, args, identity, binding)
            io.require(appeared is None, "installation appeared after preflight")
            for key in effective:
                io.require(observe(tree, adapter, key) == unpacked(before[key]),
                           "target changed after preflight")
        profile_bytes = io.encoded(supplied)
        layers = [{"id": "core", "release": version, "manifest_sha256": io.digest(spec_bytes)}]
        if pack is not None:
            layers.append({"id": pack["id"], "release": pack["release"], "manifest_sha256": io.digest(io.encoded(pack))})
        if not changes and transaction is None and not special and state.get("version") == version and state.get("profile_sha256") == io.digest(profile_bytes) and state.get("layers") == layers and not state["pending"]:
            return
        private_meta(tree)
        if raw is None:
            tree.write(".ode/manifest.json", io.encoded(state), create_only=True)
        if transaction is None:
            transaction = {"plan_sha256": plan_hash, "id": secrets.token_hex(12), "profile": supplied,
                           "pack": pack, "remove_pack": remove_pack, "preimages": before,
                           "previous_state": io.decode(raw) if raw else None,
                           "previous_profile": stored, "previous_pack": io.decode(pack_raw) if pack_raw else None}
            tree.write(".ode/transaction.json", io.encoded(transaction), create_only=True)
        state["owned"] = proposed_owned
        state["pending"] = proposed_pending
        for key in changes:
            data, mode = effective[key]
            expected = unpacked(before[key])
            io.require(observe(tree, adapter, key) == expected, "entry changed before mutation")
            state["pending"][key] = desired_stamps[key]
            tree.write(".ode/manifest.json", io.encoded(state))
            if key.startswith("file/"):
                tree.write(key[5:], data, mode, create_only=expected[0] is None)
            else:
                adapter.request("put", key, expected=None if expected[0] is None else io.decode(expected[0]), value=io.decode(data))
            io.require(current_stamp(observe(tree, adapter, key)) == desired_stamps[key], "readback mismatch")
            state["owned"][key] = desired_stamps[key]
            state["pending"].pop(key)
            tree.write(".ode/manifest.json", io.encoded(state))
            receipt["verified"][key] = desired_stamps[key]
            receipt["installed"].append(key)
        receipt["planned"] = []
        state.update(version=version, generation=transaction["id"], profile_sha256=io.digest(profile_bytes),
                     layers=layers,
                     contributors=contributors)
        tree.write(".ode/profile.json", profile_bytes)
        if pack is None:
            remove_metadata(tree, "pack.json")
        else:
            tree.write(".ode/pack.json", io.encoded(pack))
        tree.write(".ode/generations/" + transaction["id"] + ".json", io.encoded({**transaction, "result": state}), create_only=False)
        tree.write(".ode/manifest.json", io.encoded(state))
        remove_metadata(tree, "transaction.json")


def rollback(args, receipt: dict) -> None:
    """Restore verified preimages, resuming only journaled and observed local progress."""
    io.require(re.fullmatch(r"[a-f0-9]{24}", args.rollback or ""), "invalid generation identifier")
    io.require(args.update and not any((args.profile, args.pack, args.remove_pack, args.change_profile, args.migrate)),
               "rollback requires --update and cannot change a profile or pack")
    target = Path(args.target).absolute()
    io.require(".." not in target.parts and target != io.SOURCE and io.SOURCE not in target.parents
               and target not in io.SOURCE.parents, "invalid rollback target")
    with io.open_tree(target) as tree:
        io.require(tree.fd is not None, "rollback target missing")
        fcntl.flock(tree.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        info = os.fstat(tree.fd)
        identity = {"path": str(target), "device": info.st_dev, "inode": info.st_ino}
        binding, adapter = binding_and_adapter(args, tree)
        journal_name = ".ode/rollback.json"
        journal_raw = tree.read(journal_name)
        journal = io.decode(journal_raw) if journal_raw else None
        state, _ = load_state(tree, args, identity, binding, rollback_recovery=journal is not None)
        io.require(not state["pending"] and tree.read(".ode/transaction.json") is None,
                   "resolve pending installation before rollback")
        saved = tree.read(".ode/generations/" + args.rollback + ".json")
        io.require(saved is not None, "generation unavailable")
        generation = io.decode(saved)
        result = generation["result"]
        previous = copy.deepcopy(generation["previous_state"])
        io.require(previous is not None and previous.get("schema") in {2, 3}
                   and previous["target"] == identity and previous["binding"] == binding
                   and previous["adapter"] == args.adapter and not previous["pending"],
                   "initial installation without preimages needs manual reconciliation")
        plan_hash = io.digest(io.encoded({"rollback": args.rollback, "snapshot": io.digest(saved)}))
        if journal is not None:
            profiles.exact(journal, {"generation", "plan_sha256", "verified", "pending", "metadata"}, "rollback journal")
            io.require(journal["generation"] == args.rollback and journal["plan_sha256"] == plan_hash
                       and type(journal["verified"]) is list
                       and all(type(key) is str for key in journal["verified"])
                       and len(set(journal["verified"])) == len(journal["verified"])
                       and (journal["pending"] is None or type(journal["pending"]) is str),
                       "rollback journal does not match the approved generation")
            metadata = journal["metadata"]
            profiles.exact(metadata, {"verified", "pending"}, "rollback metadata journal")
            io.require(type(metadata["verified"]) is list
                       and all(type(key) is str for key in metadata["verified"])
                       and len(set(metadata["verified"])) == len(metadata["verified"])
                       and set(metadata["verified"]) <= {"profile", "pack", "manifest"}
                       and metadata["pending"] in {None, "profile", "pack", "manifest"},
                       "invalid rollback metadata progress")
        else:
            metadata = {"verified": [], "pending": None}
        retained = []
        for key, prior in generation["preimages"].items():
            key_valid(key)
            if prior is None:
                io.require(key in result["owned"], "missing retained ownership")
                previous["owned"][key] = result["owned"][key]
                retained.append(key)
        completed = state == previous
        io.require((state == result and state.get("generation") == args.rollback)
                   or (journal is not None and completed
                       and (metadata["pending"] == "manifest" or "manifest" in metadata["verified"])),
                   "only the current completed or journaled generation may be reversed")
        receipt.update(version=previous["version"], adapter=args.adapter, dry_run=args.dry_run,
                       verified={}, planned=[], retired=[], retained=retained, plan_sha256=plan_hash)
        io.require(args.dry_run or journal is not None or args.confirm_plan == plan_hash,
                   "rollback requires matching preview --confirm-plan")
        io.require(args.adapter == "offline" or args.dry_run or args.maintenance,
                   "remote rollback requires exclusive maintenance acknowledgement")
        snapshots = {
            "profile": (io.encoded(generation["profile"]), None if generation["previous_profile"] is None
                        else io.encoded(generation["previous_profile"])),
            "pack": (None if generation["pack"] is None else io.encoded(generation["pack"]),
                     None if generation["previous_pack"] is None else io.encoded(generation["previous_pack"])),
            "manifest": (io.encoded(result), io.encoded(previous)),
        }
        validate_snapshots(result, snapshots["profile"][0], snapshots["pack"][0])
        validate_snapshots(previous, snapshots["profile"][1], snapshots["pack"][1])
        for name, (before_bytes, after_bytes) in snapshots.items():
            observed = tree.read(".ode/" + name + ".json")
            if name in metadata["verified"]:
                valid = observed == after_bytes
            elif metadata["pending"] == name:
                valid = observed == before_bytes or observed == after_bytes
            else:
                valid = observed == before_bytes
            if not valid:
                receipt["conflicted"].append("metadata/" + name)
        keys = previous["owned"].keys() | generation["preimages"].keys()
        if journal is not None:
            io.require(set(journal["verified"]) <= keys
                       and (journal["pending"] is None or journal["pending"] in keys),
                       "rollback journal contains an unknown entry")
        changes = {}
        recovered = []
        for key in sorted(keys):
            key_valid(key)
            observed = observe(tree, adapter, key)
            current = current_stamp(observed)
            original_stamp = result["owned"].get(key)
            desired = unpacked(generation["preimages"][key]) if key in generation["preimages"] else (None, None)
            desired_stamp = previous["owned"].get(key)
            io.validate_stamp(desired_stamp)
            if desired[0] is not None:
                io.require(io.stamp(*desired) == desired_stamp, "preimage disagrees with previous ownership")
            if journal is None:
                valid = current == original_stamp
            elif key in journal["verified"] or completed:
                valid = current == desired_stamp
            elif journal["pending"] == key:
                if args.adapter != "offline" and not key.startswith("file/") and current != desired_stamp:
                    receipt["failed"].append({"key": key, "error": "unconfirmed remote rollback; reconcile before retry"})
                    continue
                valid = current == original_stamp or current == desired_stamp
            else:
                valid = current == original_stamp
            if not valid:
                receipt["conflicted"].append(key)
                continue
            if desired[0] is None or observed == desired:
                io.require(current == desired_stamp, "retained ownership disagrees with readback")
                receipt["verified"][key] = current
                if journal is not None and journal["pending"] == key:
                    recovered.append(key)
                continue
            if args.adapter == "zo" and not key.startswith("file/"):
                adapter.request("check", key, expected=io.decode(observed[0]), value=io.decode(desired[0]))
            changes[key] = (observed, desired)
            receipt["planned"].append(key)
        if args.dry_run or receipt["conflicted"] or receipt["failed"]:
            return
        if journal is None:
            journal = {"generation": args.rollback, "plan_sha256": plan_hash,
                       "verified": [], "pending": None, "metadata": metadata}
            tree.write(journal_name, io.encoded(journal), create_only=True)
        elif recovered:
            journal["verified"] = sorted(set(journal["verified"]) | set(recovered))
            journal["pending"] = None
            tree.write(journal_name, io.encoded(journal))
        for key, (current, desired) in changes.items():
            io.require(observe(tree, adapter, key) == current, "entry changed during rollback")
            journal["pending"] = key
            tree.write(journal_name, io.encoded(journal))
            if key.startswith("file/"):
                tree.write(key[5:], *desired)
            else:
                adapter.request("put", key, expected=io.decode(current[0]), value=io.decode(desired[0]))
            io.require(observe(tree, adapter, key) == desired, "rollback readback mismatch")
            journal["verified"].append(key)
            journal["pending"] = None
            tree.write(journal_name, io.encoded(journal))
            receipt["verified"][key] = current_stamp(desired)
            receipt["installed"].append(key)
        for key, expected in previous["owned"].items():
            io.require(current_stamp(observe(tree, adapter, key)) == expected,
                       "restored ownership readback mismatch")
        for name, (_, desired_bytes) in snapshots.items():
            if name in metadata["verified"]:
                continue
            metadata["pending"] = name
            tree.write(journal_name, io.encoded(journal))
            if desired_bytes is None:
                remove_metadata(tree, name + ".json")
            else:
                tree.write(".ode/" + name + ".json", desired_bytes)
            io.require(tree.read(".ode/" + name + ".json") == desired_bytes,
                       "rollback metadata readback mismatch")
            metadata["verified"].append(name)
            metadata["pending"] = None
            tree.write(journal_name, io.encoded(journal))
        remove_metadata(tree, "rollback.json")
        receipt["planned"] = []
