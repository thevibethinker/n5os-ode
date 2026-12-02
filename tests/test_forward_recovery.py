"""Forward installation recovery fault matrix and private metadata preservation."""
import copy
import unittest
from unittest.mock import patch

import test_profiles as fixtures

COMPANY = fixtures.COMPANY
io = fixtures.io
layers = fixtures.layers


class ForwardRecoveryTests(unittest.TestCase):
    setUp = fixtures.ProfileTests.setUp
    save_profile = fixtures.ProfileTests.save_profile
    cli = fixtures.ProfileTests.cli
    install = fixtures.ProfileTests.install
    state = fixtures.ProfileTests.state
    snapshot = fixtures.ProfileTests.snapshot
    pack = fixtures.ProfileTests.pack
    copied_source = fixtures.ProfileTests.copied_source
    modify_release = fixtures.ProfileTests.modify_release
    args = fixtures.ProfileTests.args
    receipt = fixtures.ProfileTests.receipt

    def test_forward_recovery_preserves_unknown_private_metadata(self):
        self.save_profile(COMPANY)
        pack = self.pack(True)
        cases = [("profile", "timezone", "Europe/Paris"), ("pack", "release", "unapproved"),
                 ("manifest", "unexpected", True)]
        for name, field, value in cases:
            with self.subTest(metadata=name):
                self.target = self.tmp / ("target-" + name)
                write = io.Tree.write
                def interrupted(tree, path, data, mode=0o600, create_only=False):
                    write(tree, path, data, mode, create_only)
                    if path == ".ode/" + name + ".json" and (name != "manifest" or io.decode(data)["generation"]):
                        raise OSError("synthetic forward metadata interruption")
                with patch.object(io.Tree, "write", interrupted):
                    with self.assertRaisesRegex(OSError, "metadata interruption"):
                        layers.sync(self.args(pack=str(pack)), self.receipt())
                path = self.target / (".ode/" + name + ".json")
                content = io.decode(path.read_bytes())
                content[field] = value
                path.write_bytes(io.encoded(content))
                before = self.snapshot()
                self.cli("--update", "--dry-run", success=False)
                self.assertEqual(self.snapshot(), before)
                self.cli("--update", success=False)
                self.assertEqual(self.snapshot(), before)

    def test_forward_successive_payload_and_metadata_interruptions(self):
        self.save_profile(COMPANY)
        pack = self.pack(True)
        checkpoints = ["bootstrap", "initial-manifest", "payload-pending", "AGENTS.md", "payload-recovered",
                       "CODEX.md", "metadata-pending-profile", ".ode/profile.json", "metadata-verified-profile",
                       ".ode/pack.json", "metadata-verified-pack", "generation", "metadata-verified-generation",
                       "final-manifest", "metadata-verified-manifest"]
        for index, checkpoint in enumerate(checkpoints):
            write = io.Tree.write
            def interrupted(tree, path, data, mode=0o600, create_only=False):
                write(tree, path, data, mode, create_only)
                match = path == checkpoint
                if path == ".ode/transaction.json":
                    value = io.decode(data)
                    if checkpoint == "bootstrap":
                        match = not (self.target / ".ode/manifest.json").exists()
                    elif checkpoint.startswith("metadata-pending-"):
                        match = value["metadata"]["pending"] == checkpoint.removeprefix("metadata-pending-")
                    elif checkpoint.startswith("metadata-verified-"):
                        match = (checkpoint.removeprefix("metadata-verified-") in value["metadata"]["verified"]
                                 and value["metadata"]["pending"] is None)
                elif path == ".ode/manifest.json":
                    value = io.decode(data)
                    if checkpoint == "initial-manifest":
                        match = not value["owned"] and not value["pending"]
                    elif checkpoint == "payload-pending":
                        match = bool(value["pending"])
                    elif checkpoint == "payload-recovered":
                        match = "file/AGENTS.md" in value["owned"] and not value["pending"]
                    elif checkpoint == "final-manifest":
                        match = value["generation"] is not None
                elif checkpoint == "generation":
                    match = path.startswith(".ode/generations/")
                if match:
                    raise OSError("synthetic forward interruption at " + checkpoint)
            args = self.args() if index == 0 else self.args(update=True, profile=None)
            if index == 0:
                args.pack = str(pack)
            with patch.object(io.Tree, "write", interrupted):
                with self.assertRaisesRegex(OSError, "forward interruption"):
                    layers.sync(args, self.receipt())
            before = self.snapshot()
            self.cli("--update", "--dry-run")
            self.assertEqual(self.snapshot(), before)
        self.cli("--update")
        self.assertFalse((self.target / ".ode/transaction.json").exists())
        self.assertFalse(self.state()["pending"])
        self.assertEqual(io.decode((self.target / ".ode/profile.json").read_bytes()), COMPANY)
        self.assertEqual(self.cli("--update")["installed"], [])

    def test_forward_pending_manifest_drift_is_refused(self):
        self.save_profile(COMPANY)
        pack = self.pack(True)
        write = io.Tree.write
        def interrupted(tree, path, data, mode=0o600, create_only=False):
            write(tree, path, data, mode, create_only)
            if path == ".ode/manifest.json" and io.decode(data)["pending"]:
                raise OSError("synthetic pending interruption")
        with patch.object(io.Tree, "write", interrupted):
            with self.assertRaisesRegex(OSError, "pending interruption"):
                layers.sync(self.args(pack=str(pack)), self.receipt())
        path = self.target / ".ode/manifest.json"
        original = path.read_bytes()
        transaction = io.decode((self.target / ".ode/transaction.json").read_bytes())
        mutations = [lambda state: state.update(version="unapproved"),
                     lambda state: state["owned"].update({"file/foreign.md": io.stamp(b"unapproved", 0o644)}),
                     lambda state: state.update(pending={"file/README.md": transaction["result"]["owned"]["file/README.md"]})]
        for mutate in mutations:
            state = io.decode(original)
            mutate(state)
            path.write_bytes(io.encoded(state))
            before = self.snapshot()
            self.cli("--update", success=False)
            self.assertEqual(self.snapshot(), before)
        path.write_bytes(original)
        self.cli("--update")

    def test_forward_profile_and_pack_are_rechecked_under_lock(self):
        self.save_profile(COMPANY)
        pack = self.pack(True)
        self.install("--pack", str(pack))
        for name, field, changed in [("profile", "timezone", "Europe/Paris"), ("pack", "release", "unapproved")]:
            path = self.target / (".ode/" + name + ".json")
            original = path.read_bytes()
            bind = layers.binding_and_adapter
            calls = 0
            expected = None
            def changed_before_lock(args, tree):
                nonlocal calls, expected
                calls += 1
                if calls == 2:
                    value = io.decode(original)
                    value[field] = changed
                    path.write_bytes(io.encoded(value))
                    expected = self.snapshot()
                return bind(args, tree)
            with patch.object(layers, "binding_and_adapter", changed_before_lock):
                with self.assertRaisesRegex(ValueError, "before lock"):
                    layers.sync(self.args(update=True, profile=None), self.receipt())
            self.assertEqual(self.snapshot(), expected)
            path.write_bytes(original)

    def test_forward_migration_resumes_after_transaction_creation(self):
        io.sync(self.args(profile=None), self.receipt())
        preview = self.cli("--update", "--migrate", "--profile", str(self.profile), "--dry-run")
        write = io.Tree.write
        def interrupted(tree, path, data, mode=0o600, create_only=False):
            write(tree, path, data, mode, create_only)
            if path == ".ode/transaction.json":
                raise OSError("synthetic migration transaction interruption")
        with patch.object(io.Tree, "write", interrupted):
            with self.assertRaisesRegex(OSError, "transaction interruption"):
                layers.sync(self.args(update=True, migrate=True, confirm_plan=preview["plan_sha256"]), self.receipt())
        self.assertEqual(self.state()["schema"], 2)
        self.cli("--update")
        self.assertEqual(self.state()["schema"], 3)
        self.assertFalse((self.target / ".ode/transaction.json").exists())

    def test_forward_private_metadata_cannot_advance_before_its_phase(self):
        self.save_profile(COMPANY)
        pack = self.pack(True)
        self.install("--pack", str(pack))
        profile = copy.deepcopy(COMPANY)
        profile["timezone"] = "Europe/Paris"
        self.save_profile(profile)
        spec_path = pack / "pack.json"
        spec = io.decode(spec_path.read_bytes())
        spec["release"] = "two"
        spec_path.write_bytes(io.encoded(spec))
        source = self.copied_source()
        self.modify_release(source)
        preview = self.cli("--update", "--profile", str(self.profile), "--change-profile", "--pack", str(pack),
                           "--dry-run", source=source)
        write = io.Tree.write
        def interrupted(tree, path, data, mode=0o600, create_only=False):
            write(tree, path, data, mode, create_only)
            if path == ".ode/manifest.json" and io.decode(data)["pending"]:
                raise OSError("synthetic pre-payload interruption")
        with patch.object(io, "SOURCE", source), patch.object(io.Tree, "write", interrupted):
            with self.assertRaisesRegex(OSError, "pre-payload"):
                layers.sync(self.args(update=True, change_profile=True, pack=str(pack),
                                      confirm_plan=preview["plan_sha256"]), self.receipt())
        for name, field, values in [("profile", "timezone", ["Asia/Tokyo", "Europe/Paris"]),
                                     ("pack", "release", ["unapproved", "two"])]:
            path = self.target / (".ode/" + name + ".json")
            original = path.read_bytes()
            for value in values:
                changed = io.decode(original)
                changed[field] = value
                path.write_bytes(io.encoded(changed))
                before = self.snapshot()
                self.cli("--update", source=source, success=False)
                self.assertEqual(self.snapshot(), before)
            path.write_bytes(original)
        external_profile = self.profile.read_bytes()
        self.cli("--update", source=source)
        self.assertEqual(self.profile.read_bytes(), external_profile)
        self.assertEqual(io.decode((self.target / ".ode/profile.json").read_bytes()), profile)
        self.assertEqual(io.decode((self.target / ".ode/pack.json").read_bytes())["release"], "two")


if __name__ == "__main__":
    unittest.main()
