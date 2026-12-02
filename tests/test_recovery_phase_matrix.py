"""Independent small-state cross product: every journal phase versus every snapshot."""
import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import test_profiles as fixtures

io, layers = fixtures.io, fixtures.layers


class PhaseMatrixTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.target = Path(temporary.name) / "target"
        self.profile = Path(temporary.name) / "profile.json"
        context = io.open_tree(self.target, create=True)
        self.tree = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        layers.private_meta(self.tree)
        info = self.target.stat()
        old_profile = copy.deepcopy(fixtures.COMPANY)
        new_profile = copy.deepcopy(old_profile)
        new_profile["timezone"] = "Europe/Paris"
        old_pack = {"id": "company-pack", "release": "one"}
        new_pack = {"id": "company-pack", "release": "two"}
        self.old = {"file/a": b"old a", "file/b": b"old b", "file/kept": b"unchanged"}
        self.new = {"file/a": b"new a", "file/b": b"new b", "file/kept": b"unchanged"}

        def state(payload, profile, pack, version, generation):
            return {"schema": 3, "target": {"path": str(self.target), "device": info.st_dev, "inode": info.st_ino},
                    "binding": "offline", "adapter": "offline", "version": version, "generation": generation,
                    "owned": {key: io.stamp(value, 0o600) for key, value in payload.items()}, "pending": {},
                    "profile_sha256": io.digest(io.encoded(profile)),
                    "layers": [{"id": "core"}, {"id": pack["id"], "manifest_sha256": io.digest(io.encoded(pack))}],
                    "contributors": {"synthetic": version}}

        previous = state(self.old, old_profile, old_pack, "old", "1" * 24)
        result = state(self.new, new_profile, new_pack, "new", "2" * 24)
        self.tx = {"schema": 2, "plan_sha256": "a" * 64, "id": "2" * 24,
                   "profile": new_profile, "pack": new_pack, "remove_pack": False,
                   "preimages": {key: layers.packed(value, 0o600) for key, value in self.old.items()},
                   "previous_state": previous, "previous_profile": old_profile, "previous_pack": old_pack,
                   "initial_state": copy.deepcopy(previous), "result": result, "order": ["file/a", "file/b"],
                   "metadata": {"verified": [], "pending": None}, "payload_journal": "active"}
        self.generation = io.encoded(layers.generation_record(self.tx))
        self.generation_key = ".ode/generations/" + self.tx["id"] + ".json"
        self.base = {key[5:]: value for key, value in self.old.items()}
        self.base.update({".ode/manifest.json": io.encoded(previous), ".ode/profile.json": io.encoded(old_profile),
                          ".ode/pack.json": io.encoded(old_pack), self.generation_key: None})
        # This oracle is deliberately written independently of PayloadWrites/phase_state.
        a_pending = copy.deepcopy(previous)
        a_pending["pending"] = {"file/a": result["owned"]["file/a"]}
        a_done = copy.deepcopy(previous)
        a_done["owned"]["file/a"] = result["owned"]["file/a"]
        b_pending = copy.deepcopy(a_done)
        b_pending["pending"] = {"file/b": result["owned"]["file/b"]}
        payload_done = copy.deepcopy(previous)
        payload_done["owned"] = copy.deepcopy(result["owned"])
        self.steps = [(".ode/manifest.json", io.encoded(previous)),
                      (".ode/manifest.json", io.encoded(a_pending)), ("a", self.new["file/a"]),
                      (".ode/manifest.json", io.encoded(a_done)),
                      (".ode/manifest.json", io.encoded(b_pending)), ("b", self.new["file/b"]),
                      (".ode/manifest.json", io.encoded(payload_done)),
                      (".ode/profile.json", io.encoded(new_profile)), (".ode/pack.json", io.encoded(new_pack)),
                      (self.generation_key, self.generation), (".ode/manifest.json", io.encoded(result))]

    def write(self, name, data, mode=0o600):
        if data is None:
            (self.target / name).unlink(missing_ok=True)
        else:
            self.tree.write(name, data, mode)

    def forward_phase(self, count, pending, lifecycle="active", cursor=True):
        tx = copy.deepcopy(self.tx)
        tx["payload_journal"] = lifecycle
        tx["metadata"] = {"verified": layers.FORWARD_PHASES[:max(0, count - 7)],
                          "pending": layers.FORWARD_PHASES[count - 7] if pending and count >= 7 else None}
        self.write(".ode/transaction.json", io.encoded(tx))
        self.write(layers.PAYLOAD_JOURNAL, io.encoded({"id": tx["id"], "plan_sha256": tx["plan_sha256"],
                   "verified": min(count, 7), "pending": pending and count < 7}) if cursor else None)
        return tx

    def check_forward(self, tx):
        raw = self.tree.read(".ode/manifest.json")
        state = io.decode(raw) if raw is not None else tx["initial_state"]
        layers.validate_forward(self.tree, tx, state, raw, io.Adapter(self.tree, None))

    def test_forward_every_phase_rejects_every_wrong_earlier_or_later_snapshot(self):
        universe = {name: {data, None, b"unrecognized"} for name, data in self.base.items()}
        for name, data in self.steps:
            universe[name].add(data)
        for field in self.tx["result"]:
            changed = copy.deepcopy(self.tx["result"])
            changed[field] = {"foreign": True}
            universe[".ode/manifest.json"].add(io.encoded(changed))
        phases = [(count, pending, "active", True) for count in range(12)
                  for pending in ([False, True] if count < 11 else [False])]
        phases += [(0, False, "creating", False), (0, False, "creating", True),
                   (11, False, "removing", True), (11, False, "removing", False)]
        cases = 0
        for count, pending, lifecycle, cursor in phases:
            observed = dict(self.base)
            for name, data in self.steps[:count]:
                observed[name] = data
            allowed = {name: {data} for name, data in observed.items()}
            if pending:
                name, data = self.steps[count]
                allowed[name].add(data)
            for name, data in observed.items():
                self.write(name, data)
            tx = self.forward_phase(count, pending, lifecycle, cursor)
            for name, candidates in universe.items():
                for data in candidates:
                    with self.subTest(phase=(count, pending, lifecycle, cursor), path=name,
                                      candidate=io.digest(data) if data is not None else None):
                        self.write(name, data)
                        if data in allowed[name]:
                            self.check_forward(tx)
                        else:
                            with self.assertRaises((ValueError, KeyError, TypeError)):
                                self.check_forward(tx)
                        cases += 1
                self.write(name, observed[name])
        self.assertEqual(len(phases), 27)
        self.assertEqual(cases, 1107)

    def test_missing_or_misbound_payload_cursor_is_never_inferred_from_manifest(self):
        for name, data in self.base.items():
            self.write(name, data)
        tx = self.forward_phase(0, False)
        valid = self.tree.read(layers.PAYLOAD_JOURNAL)
        for malformed in [None, {"id": "3" * 24}, {"plan_sha256": "b" * 64}, {"verified": 2},
                          {"verified": True}, {"verified": -1}, {"verified": 8}, {"pending": "yes"}]:
            with self.subTest(malformed=malformed):
                value = io.decode(valid)
                if malformed is not None:
                    value.update(malformed)
                self.write(layers.PAYLOAD_JOURNAL, None if malformed is None else io.encoded(value))
                with self.assertRaises(ValueError):
                    self.check_forward(tx)
        self.write(layers.PAYLOAD_JOURNAL, valid)
        self.check_forward(tx)

    def test_rollback_every_phase_rejects_every_wrong_earlier_or_later_snapshot(self):
        base = dict(self.base)
        for name, data in self.steps:
            base[name] = data
        steps = [("a", self.old["file/a"]), ("b", self.old["file/b"]),
                 (".ode/profile.json", self.base[".ode/profile.json"]),
                 (".ode/pack.json", self.base[".ode/pack.json"]),
                 (".ode/manifest.json", self.base[".ode/manifest.json"])]
        universe = {name: {data, None, b"unrecognized"} for name, data in base.items()}
        for name, data in steps:
            universe[name].add(data)
        generation = self.tx["id"]
        plan = io.digest(io.encoded({"rollback": generation, "snapshot": io.digest(self.generation)}))
        args = fixtures.ProfileTests.args(self, update=True, profile=None, dry_run=True, rollback=generation)
        cases = 0
        for count in range(6):
            for pending in ([False, True] if count < 5 else [False]):
                observed = dict(base)
                for name, data in steps[:count]:
                    observed[name] = data
                allowed = {name: {data} for name, data in observed.items()}
                if pending:
                    name, data = steps[count]
                    allowed[name].add(data)
                for name, data in observed.items():
                    self.write(name, data)
                journal = {"generation": generation, "plan_sha256": plan,
                           "verified": ["file/a", "file/b"][:min(count, 2)],
                           "pending": ["file/a", "file/b"][count] if pending and count < 2 else None,
                           "metadata": {"verified": ["profile", "pack", "manifest"][:max(0, count - 2)],
                                        "pending": ["profile", "pack", "manifest"][count - 2]
                                        if pending and count >= 2 else None}}
                self.write(".ode/rollback.json", io.encoded(journal))
                for name, candidates in universe.items():
                    for data in candidates:
                        with self.subTest(phase=(count, pending), path=name, candidate=data):
                            self.write(name, data)
                            receipt = fixtures.ProfileTests.receipt(self)
                            try:
                                layers.rollback(args, receipt)
                                accepted = not receipt["failed"] and not receipt["conflicted"]
                            except (ValueError, KeyError, TypeError):
                                accepted = False
                            self.assertEqual(accepted, data in allowed[name])
                            cases += 1
                    self.write(name, observed[name])
        self.assertEqual(cases, 286)

    def test_forward_private_metadata_modes_are_checked_at_cleanup(self):
        actual = dict(self.base)
        for name, data in self.steps:
            actual[name] = data
        for name, data in actual.items():
            self.write(name, data)
        tx = self.forward_phase(11, False, "removing")
        self.check_forward(tx)
        names = [name for name in actual if name.startswith(".ode/")]
        names += [".ode/transaction.json", layers.PAYLOAD_JOURNAL]
        for name in names:
            with self.subTest(path=name):
                data = self.tree.read(name)
                self.write(name, data, 0o644)
                with self.assertRaises(ValueError):
                    self.check_forward(tx)
                self.write(name, data)

    def test_rollback_cursor_requires_payload_and_metadata_prefixes(self):
        valid = {"verified": ["file/a"], "pending": "file/b", "metadata": {"verified": [], "pending": None}}
        layers.rollback_progress(valid, ["file/a", "file/b"])
        for changes in [{"verified": ["file/b"]}, {"verified": ["file/a", "file/a"]},
                        {"pending": "file/a"}, {"metadata": {"verified": ["pack"], "pending": None}},
                        {"metadata": {"verified": [], "pending": "pack"}},
                        {"metadata": {"verified": [], "pending": "profile"}}]:
            journal = copy.deepcopy(valid)
            journal.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                layers.rollback_progress(journal, ["file/a", "file/b"])


if __name__ == "__main__":
    unittest.main()
