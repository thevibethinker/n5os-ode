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


STATE_KEYS = {"schema", "target", "binding", "adapter", "version", "owned", "pending"}
PROFILE_STATE_KEYS = STATE_KEYS | {"generation", "profile_sha256", "layers", "contributors"}
FORWARD_PHASES = ["profile", "pack", "generation", "manifest"]
PAYLOAD_JOURNAL = ".ode/payload.json"


def generation_record(transaction: dict) -> dict:
    return {key: value for key, value in transaction.items() if key not in {"metadata", "payload_journal"}}


class PayloadWrites:
    """Construct only the requested manifest boundary, not every historical snapshot."""
    def __init__(self, transaction):
        self.initial = transaction["initial_state"]
        self.result = transaction["result"]
        self.order = transaction["order"]

    def __len__(self):
        return 1 + 3 * len(self.order)

    def state_at(self, expected, count):
        expected = dict(expected)
        if count == 0:
            return expected
        state = copy.deepcopy(self.initial)
        for index, key in enumerate(self.order):
            pending_step, payload_step, settled_step = 1 + 3 * index, 2 + 3 * index, 3 + 3 * index
            stamp = self.result["owned"][key]
            if count > payload_step:
                expected[key] = stamp
            if count > settled_step:
                state["owned"][key] = stamp
            elif count > pending_step:
                state["pending"] = {key: stamp}
        expected["metadata/manifest"] = io.encoded(state)
        return expected

    def __getitem__(self, index):
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError(index)
        if index > 0 and (index - 1) % 3 == 1:
            key = self.order[(index - 1) // 3]
            return key, self.result["owned"][key]
        return "metadata/manifest", self.state_at({}, index + 1)["metadata/manifest"]


def forward_payload_model(transaction: dict) -> tuple[dict, PayloadWrites]:
    """Each entry is one write, with progress stored independently of its target."""
    previous = transaction["previous_state"]
    initial = transaction["initial_state"]
    expected = dict(initial["owned"])
    for key, prior in transaction["preimages"].items():
        key_valid(key)
        before = current_stamp(unpacked(prior))
        io.require(before == initial["owned"].get(key), "preimage disagrees with initial ownership")
        expected[key] = before
    expected["metadata/manifest"] = None if previous is None else io.encoded(previous)
    for key in transaction["order"]:
        io.require(key in transaction["preimages"], "missing approved payload preimage")
    return expected, PayloadWrites(transaction)


def phase_state(expected: dict, steps: list, progress: dict) -> dict:
    """Settled writes have one allowed value; only the pending write has two."""
    profiles.exact(progress, {"verified", "pending"}, "write progress")
    count, pending = progress["verified"], progress["pending"]
    io.require(type(count) is int and 0 <= count <= len(steps) and type(pending) is bool
               and (not pending or count < len(steps)), "invalid write progress")
    if isinstance(steps, PayloadWrites):
        expected = steps.state_at(expected, count)
    else:
        expected = dict(expected)
        for key, after in steps[:count]:
            expected[key] = after
    allowed = {key: (value,) for key, value in expected.items()}
    if pending:
        key, after = steps[count]
        allowed[key] = (expected[key], after)
    return allowed


def ordered_progress(verified: list, pending, order: list, label: str) -> None:
    io.require(type(verified) is list and verified == order[:len(verified)]
               and (pending is None or (len(verified) < len(order) and pending == order[len(verified)])),
               "invalid " + label + " progress")


def rollback_progress(journal: dict, order: list) -> None:
    ordered_progress(journal["verified"], journal["pending"], order, "rollback payload")
    metadata = journal["metadata"]
    ordered_progress(metadata["verified"], metadata["pending"], ["profile", "pack", "manifest"], "rollback metadata")
    if metadata["verified"] or metadata["pending"]:
        io.require(journal["verified"] == order and journal["pending"] is None,
                   "rollback metadata advanced before payload completion")


def payload_progress(tree: io.Tree, transaction: dict, steps: list) -> dict:
    raw, mode = tree.read_file(PAYLOAD_JOURNAL)
    phase = transaction["payload_journal"]
    io.require(phase in {"creating", "active", "removing"}, "invalid payload journal phase")
    if phase == "creating":
        io.require(transaction["metadata"] == {"verified": [], "pending": None},
                   "metadata advanced before payload journal creation")
    if phase == "removing":
        io.require(transaction["metadata"] == {"verified": FORWARD_PHASES, "pending": None},
                   "payload journal cleanup before final verification")
    if raw is None:
        if phase == "removing":
            return {"verified": len(steps), "pending": False}
        io.require(phase == "creating", "missing payload progress journal")
        return {"verified": 0, "pending": False}
    io.require(mode == 0o600, "payload journal permissions must be private")
    journal = io.decode(raw)
    profiles.exact(journal, {"id", "plan_sha256", "verified", "pending"}, "payload journal")
    io.require(journal["id"] == transaction["id"] and journal["plan_sha256"] == transaction["plan_sha256"],
               "payload journal binding mismatch")
    progress = {key: journal[key] for key in ("verified", "pending")}
    if phase == "creating":
        io.require(progress == {"verified": 0, "pending": False}, "payload advanced before journal creation")
    if phase == "removing":
        io.require(progress == {"verified": len(steps), "pending": False}, "unfinished payload cleanup")
    return progress


def validate_forward(tree: io.Tree, transaction: dict, state: dict, raw: bytes | None,
                     adapter=None, model=None) -> dict:
    """Accept only recorded payload progress and journaled private metadata transitions."""
    with io.directory(tree.fd, [".ode"]) as metadata_fd:
        io.require(metadata_fd is not None and stat.S_IMODE(os.fstat(metadata_fd).st_mode) == 0o700,
                   "forward metadata directory permissions must be private")
    io.require(tree.read_file(".ode/transaction.json")[1] == 0o600,
               "forward transaction permissions must be private")
    io.require(raw is None or tree.read_file(".ode/manifest.json")[1] == 0o600,
               "forward manifest permissions must be private")
    profiles.exact(transaction, {"schema", "plan_sha256", "id", "profile", "pack", "remove_pack",
                                 "preimages", "previous_state", "previous_profile", "previous_pack",
                                 "initial_state", "result", "order", "metadata", "payload_journal"}, "forward transaction")
    io.require(type(transaction["schema"]) is int and transaction["schema"] == 2
               and re.fullmatch(r"[a-f0-9]{24}", transaction["id"]), "unsupported forward transaction")
    initial, result, metadata = transaction["initial_state"], transaction["result"], transaction["metadata"]
    profiles.exact(initial, PROFILE_STATE_KEYS, "initial ownership state")
    profiles.exact(result, PROFILE_STATE_KEYS, "result ownership state")
    io.require(initial["schema"] == result["schema"] == 3 and not initial["pending"]
               and not result["pending"] and result["generation"] == transaction["id"]
               and all(initial[key] == result[key] == state[key] for key in ("target", "binding", "adapter")),
               "forward transaction binding mismatch")
    order = transaction["order"]
    io.require(type(order) is list and all(type(key) is str for key in order)
               and len(set(order)) == len(order) and set(order) <= result["owned"].keys(),
               "invalid forward payload order")
    profiles.exact(metadata, {"verified", "pending"}, "forward metadata progress")
    ordered_progress(metadata["verified"], metadata["pending"], FORWARD_PHASES, "forward metadata")
    previous = transaction["previous_state"]
    if previous is not None:
        profiles.exact(previous, STATE_KEYS if previous.get("schema") == 2 else PROFILE_STATE_KEYS,
                       "previous ownership state")
        baseline = copy.deepcopy(previous)
        if baseline["schema"] == 2:
            baseline.update(schema=3, generation=None, profile_sha256=None, layers=[], contributors={})
        io.require(initial == baseline, "initial state disagrees with approved previous state")
    else:
        io.require(not initial["owned"] and initial["version"] is None and initial["generation"] is None
                   and initial["profile_sha256"] is None and not initial["layers"] and not initial["contributors"],
                   "invalid fresh installation baseline")
    expected, steps = forward_payload_model(transaction) if model is None else model
    progress = payload_progress(tree, transaction, steps)
    allowed = phase_state(expected, steps, progress)
    if metadata["verified"] or metadata["pending"]:
        io.require(progress == {"verified": len(steps), "pending": False},
                   "metadata advanced before payload completion")
    before_manifest = steps[-1][1]
    allowed["metadata/manifest"] = ((io.encoded(result),) if "manifest" in metadata["verified"] else
                                    (before_manifest, io.encoded(result)) if metadata["pending"] == "manifest" else
                                    allowed["metadata/manifest"])
    io.require(raw in allowed["metadata/manifest"], "forward manifest snapshot drift")
    if adapter is not None:
        for key, values in allowed.items():
            if key != "metadata/manifest":
                io.require(current_stamp(observe(tree, adapter, key)) in values, "forward payload drift: " + key)
    snapshots = {
        "profile": (None if transaction["previous_profile"] is None else io.encoded(transaction["previous_profile"]),
                    io.encoded(transaction["profile"])),
        "pack": (None if transaction["previous_pack"] is None else io.encoded(transaction["previous_pack"]),
                 None if transaction["pack"] is None else io.encoded(transaction["pack"])),
        "generation": (None, io.encoded(generation_record(transaction))),
        "manifest": (None, io.encoded(result)),
    }
    if previous is not None:
        validate_snapshots(previous, snapshots["profile"][0], snapshots["pack"][0])
    validate_snapshots(result, snapshots["profile"][1], snapshots["pack"][1])
    for name, (before, after) in snapshots.items():
        if name == "manifest":
            continue
        path = ".ode/generations/" + transaction["id"] + ".json" if name == "generation" else ".ode/" + name + ".json"
        observed, mode = tree.read_file(path)
        io.require(observed is None or mode == 0o600, "forward metadata file permissions must be private")
        allowed = (after,) if name in metadata["verified"] else (before, after) if metadata["pending"] == name else (before,)
        io.require(observed in allowed, "forward " + name + " snapshot drift")
    return snapshots


def load_state(tree: io.Tree, args, identity: dict | None, binding: str,
               rollback_recovery: bool = False) -> tuple[dict, bytes | None]:
    raw = tree.read(".ode/manifest.json")
    transaction_raw = tree.read(".ode/transaction.json")
    transaction = io.decode(transaction_raw) if transaction_raw else None
    io.require(transaction is not None or tree.read(PAYLOAD_JOURNAL) is None, "orphaned payload journal")
    if raw is None:
        if transaction is not None:
            state = copy.deepcopy(transaction["initial_state"])
            io.require(args.update and transaction["previous_state"] is None
                       and state["target"] == identity and state["binding"] == binding
                       and state["adapter"] == args.adapter and not state["owned"] and not state["pending"],
                       "invalid initial transaction recovery")
            return state, None
        with io.directory(tree.fd, [".ode"]) as fd:
            io.require(not args.update and fd is None, "missing manifest or occupied metadata")
        return {"schema": 3, "target": identity, "binding": binding, "adapter": args.adapter,
                "version": None, "owned": {}, "pending": {}, "generation": None,
                "profile_sha256": None, "layers": [], "contributors": {}}, None
    io.require(args.update, "target already initialized; use --update")
    state = io.decode(raw)
    profiles.exact(state, STATE_KEYS if state.get("schema") == 2 else PROFILE_STATE_KEYS, "ownership manifest")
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
            io.require(not state["pending"] and ((args.migrate and args.profile) or
                       (transaction is not None and transaction["previous_state"] == state)),
                       "legacy install requires --migrate --profile and resolved pending operations")
            state.update(schema=3, generation=None, profile_sha256=None, layers=[], contributors={})
    else:
        io.require(not args.migrate or (transaction is not None and transaction["previous_state"] is not None
                   and transaction["previous_state"]["schema"] == 2), "installation already migrated")
    if io.decode(raw)["schema"] == 3 or rollback_recovery or transaction is not None:
        with io.directory(tree.fd, [".ode"]) as fd:
            io.require(fd is not None and stat.S_IMODE(os.fstat(fd).st_mode) == 0o700,
                       "metadata directory permissions must be private")
        for name in ("manifest.json", "profile.json", "pack.json", "transaction.json", "payload.json", "rollback.json"):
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


def finish_forward(tree: io.Tree, adapter, transaction: dict, effective: dict, args, receipt: dict) -> None:
    """Resume exactly the journaled write, then advance one durable boundary at a time."""
    raw = tree.read(".ode/manifest.json")
    state = io.decode(raw) if raw is not None else transaction["initial_state"]
    expected, steps = forward_payload_model(transaction)
    model = (expected, steps)
    validate_forward(tree, transaction, state, raw, adapter, model)
    progress = payload_progress(tree, transaction, steps)
    receipt.update(verified={}, planned=[], skipped=[])
    for key, value in effective.items():
        if current_stamp(observe(tree, adapter, key)) == io.stamp(*value):
            receipt["verified"][key] = io.stamp(*value)
            receipt["skipped"].append(key)
        else:
            receipt["planned"].append(key)
    receipt["retired"] = sorted(transaction["result"]["owned"].keys() - effective.keys())
    if progress["pending"]:
        key, after = steps[progress["verified"]]
        if not key.startswith(("file/", "metadata/")) and args.adapter != "offline":
            if current_stamp(observe(tree, adapter, key)) != after:
                receipt["failed"].append({"key": key, "error": "unconfirmed remote operation; reconcile before retry"})
    if args.dry_run or receipt["failed"] or receipt["conflicted"]:
        return

    def save_progress():
        tree.write(PAYLOAD_JOURNAL, io.encoded({"id": transaction["id"], "plan_sha256": transaction["plan_sha256"],
                                              **progress}))

    if transaction["payload_journal"] == "creating":
        save_progress()
        transaction["payload_journal"] = "active"
        tree.write(".ode/transaction.json", io.encoded(transaction))
    expected = steps.state_at(expected, progress["verified"])
    while progress["verified"] < len(steps):
        key, after = steps[progress["verified"]]
        before = expected[key]
        metadata_write = key == "metadata/manifest"
        observed = tree.read(".ode/manifest.json") if metadata_write else current_stamp(observe(tree, adapter, key))
        io.require(observed in ((before, after) if progress["pending"] else (before,)),
                   "entry changed before forward mutation: " + key)
        progress["pending"] = True
        save_progress()
        if observed != after:
            if metadata_write:
                tree.write(".ode/manifest.json", after, create_only=before is None)
            else:
                data, mode = effective[key]
                if key.startswith("file/"):
                    tree.write(key[5:], data, mode, create_only=before is None)
                else:
                    prior = unpacked(transaction["preimages"][key])[0]
                    adapter.request("put", key, expected=None if prior is None else io.decode(prior), value=io.decode(data))
        observed = tree.read(".ode/manifest.json") if metadata_write else current_stamp(observe(tree, adapter, key))
        io.require(observed == after, "forward write readback mismatch")
        expected[key] = after
        progress.update(verified=progress["verified"] + 1, pending=False)
        save_progress()
        if not metadata_write:
            receipt["verified"][key] = after
            receipt["installed"].append(key)
    metadata = transaction["metadata"]
    for name in FORWARD_PHASES:
        current_raw = tree.read(".ode/manifest.json")
        snapshots = validate_forward(tree, transaction, io.decode(current_raw), current_raw, model=model)
        if name in metadata["verified"]:
            continue
        metadata["pending"] = name
        tree.write(".ode/transaction.json", io.encoded(transaction))
        path = ".ode/generations/" + transaction["id"] + ".json" if name == "generation" else ".ode/" + name + ".json"
        desired = snapshots[name][1]
        if desired is None:
            remove_metadata(tree, name + ".json")
        else:
            tree.write(path, desired)
        io.require(tree.read(path) == desired, "forward metadata readback mismatch")
        metadata["verified"].append(name)
        metadata["pending"] = None
        tree.write(".ode/transaction.json", io.encoded(transaction))
    current_raw = tree.read(".ode/manifest.json")
    validate_forward(tree, transaction, io.decode(current_raw), current_raw, adapter, model)
    transaction["payload_journal"] = "removing"
    tree.write(".ode/transaction.json", io.encoded(transaction))
    remove_metadata(tree, "payload.json")
    current_raw = tree.read(".ode/manifest.json")
    validate_forward(tree, transaction, io.decode(current_raw), current_raw, adapter, model)
    remove_metadata(tree, "transaction.json")
    receipt["planned"] = []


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
            payload_raw = initial.read(PAYLOAD_JOURNAL)
            transaction = io.decode(txn_raw) if txn_raw else None
            if transaction is not None:
                validate_forward(initial, transaction, state, raw)
            remove_pack = args.remove_pack
            if transaction:
                saved_removal = transaction.get("remove_pack", transaction["pack"] is None
                                                and transaction["previous_pack"] is not None)
                io.require(type(saved_removal) is bool and (not args.remove_pack or saved_removal)
                           and (not saved_removal or not args.pack),
                           "unfinished plan differs; reconcile before changing plan")
                remove_pack = saved_removal
            stored = profiles.parse(saved_profile) if saved_profile else None
            if transaction is None and stored is not None and state["profile_sha256"]:
                io.require(io.digest(saved_profile) == state["profile_sha256"], "profile snapshot drift")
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
                                and pack_layers[0]["manifest_sha256"] == io.digest(pack_raw))),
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
    profile_bytes = io.encoded(supplied)
    layers = [{"id": "core", "release": version, "manifest_sha256": io.digest(spec_bytes)}]
    if pack is not None:
        layers.append({"id": pack["id"], "release": pack["release"], "manifest_sha256": io.digest(io.encoded(pack))})
    receipt.update(version=version, adapter=args.adapter, dry_run=args.dry_run, verified={}, planned=[],
                   retired=[], plan_sha256=plan_hash)
    special = remove_pack or changed_profile or args.migrate
    if transaction:
        io.require(transaction["plan_sha256"] == plan_hash, "unfinished plan differs; reconcile before changing plan")
        expected_result = copy.deepcopy(transaction["initial_state"])
        expected_result["owned"].update(desired_stamps)
        expected_result.update(pending={}, version=version, generation=transaction["id"],
                               profile_sha256=io.digest(profile_bytes), layers=layers, contributors=contributors)
        io.require(transaction["result"] == expected_result and transaction["order"] ==
                   [key for key in effective if transaction["initial_state"]["owned"].get(key) != desired_stamps[key]]
                   and set(transaction["preimages"]) == set(effective),
                   "forward transaction result disagrees with the approved source plan")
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
        io.require(locked_raw == raw and tree.read(".ode/profile.json") == saved_profile
                   and tree.read(".ode/pack.json") == pack_raw
                   and tree.read(".ode/transaction.json") == txn_raw
                   and tree.read(PAYLOAD_JOURNAL) == payload_raw, "installation changed before lock")
        state = locked_state
        if transaction is not None:
            finish_forward(tree, adapter, transaction, effective, args, receipt)
            return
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
        if not changes and transaction is None and not special and state.get("version") == version and state.get("profile_sha256") == io.digest(profile_bytes) and state.get("layers") == layers and not state["pending"]:
            return
        private_meta(tree)
        if transaction is None:
            io.require(not state["pending"], "pending payload has no transaction; reconcile before continuing")
            transaction = {"schema": 2, "plan_sha256": plan_hash, "id": secrets.token_hex(12), "profile": supplied,
                           "pack": pack, "remove_pack": remove_pack, "preimages": before,
                           "previous_state": io.decode(raw) if raw else None,
                           "previous_profile": stored, "previous_pack": io.decode(pack_raw) if pack_raw else None,
                           "initial_state": copy.deepcopy(state), "order": changes,
                           "metadata": {"verified": [], "pending": None}, "payload_journal": "creating"}
            result = copy.deepcopy(state)
            result["owned"].update(desired_stamps)
            result.update(pending={}, version=version, generation=transaction["id"],
                          profile_sha256=io.digest(profile_bytes), layers=layers, contributors=contributors)
            transaction["result"] = result
            tree.write(".ode/transaction.json", io.encoded(transaction), create_only=True)
        receipt["planned"] = []
        finish_forward(tree, adapter, transaction, effective, args, receipt)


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
        generation_path = ".ode/generations/" + args.rollback + ".json"
        saved, saved_mode = tree.read_file(generation_path)
        io.require(saved is not None and saved_mode == 0o600, "generation unavailable or not private")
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
            ordered_progress(metadata["verified"], metadata["pending"], ["profile", "pack", "manifest"],
                             "rollback metadata")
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
            order = [key for key in sorted(keys) if generation["preimages"].get(key) is not None
                     and current_stamp(unpacked(generation["preimages"][key])) != result["owned"].get(key)]
            rollback_progress(journal, order)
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
            elif key in journal["verified"]:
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
        for name, (before_bytes, desired_bytes) in snapshots.items():
            if name in metadata["verified"]:
                continue
            observed = tree.read(".ode/" + name + ".json")
            io.require(observed in ((before_bytes, desired_bytes) if metadata["pending"] == name else (before_bytes,)),
                       "rollback metadata changed before mutation")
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
        for key, expected in previous["owned"].items():
            io.require(current_stamp(observe(tree, adapter, key)) == expected, "rollback cleanup payload drift")
        for name, (_, desired_bytes) in snapshots.items():
            actual = tree.read_file(".ode/" + name + ".json")
            io.require(actual == (desired_bytes, None if desired_bytes is None else 0o600),
                       "rollback cleanup metadata drift")
        io.require(tree.read_file(generation_path) == (saved, 0o600), "rollback generation changed before cleanup")
        remove_metadata(tree, "rollback.json")
        receipt["planned"] = []
