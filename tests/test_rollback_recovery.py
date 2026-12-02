"""Rollback lifecycle and interruption regressions, separated to retain the 45s suite guard."""
import copy
import json
from unittest.mock import patch
import unittest

import test_profiles as fixtures

io, layers, ROOT, COMPANY = fixtures.io, fixtures.layers, fixtures.ROOT, fixtures.COMPANY


class RollbackRecoveryTests(unittest.TestCase):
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

    def test_rollback_restores_only_matching_preimages(self):
        self.install(); previous = (self.target / "README.md").read_bytes()
        source = self.copied_source(); self.modify_release(source)
        self.cli("--update", source=source); generation = self.state()["generation"]
        before = self.snapshot()
        result = self.cli("--update", "--rollback", generation, "--dry-run")
        self.assertEqual(self.snapshot(), before)
        self.cli("--update", "--rollback", generation, "--confirm-plan", result["plan_sha256"])
        self.assertEqual((self.target / "README.md").read_bytes(), previous)
        self.cli("--update", source=source); generation = self.state()["generation"]
        (self.target / "README.md").write_text("local edit after install")
        self.cli("--update", "--rollback", generation, "--dry-run", success=False)
        self.assertEqual((self.target / "README.md").read_text(), "local edit after install")

    def test_pack_removal_rollback_checks_retained_additions(self):
        self.save_profile(COMPANY)
        pack = self.pack(True)
        self.install("--pack", str(pack))
        preview = self.cli("--update", "--remove-pack", "--dry-run")
        self.cli("--update", "--remove-pack", "--confirm-plan", preview["plan_sha256"])
        generation = self.state()["generation"]
        preview = self.cli("--update", "--rollback", generation, "--dry-run")
        guide = self.target / "Company/Packs/company-pack/guide.md"
        original = guide.read_bytes()
        guide.write_bytes(b"Locally revised private procedure.\n")
        before = self.snapshot()
        result = self.cli("--update", "--rollback", generation,
                          "--confirm-plan", preview["plan_sha256"], success=False)
        self.assertIn("file/Company/Packs/company-pack/guide.md", result["conflicted"])
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.target / ".ode/pack.json").exists())
        guide.write_bytes(original)
        self.cli("--update", "--rollback", generation, "--confirm-plan", preview["plan_sha256"])
        self.assertTrue((self.target / ".ode/pack.json").exists())
        self.assertEqual(self.state()["owned"]["file/Company/Packs/company-pack/guide.md"],
                         io.stamp(guide.read_bytes(), guide.stat().st_mode & 0o777))

    def test_legacy_migration_rollback_restores_preimages_and_resumes_finalization(self):
        io.sync(self.args(profile=None), self.receipt())
        original = (self.target / "CODEX.md").read_bytes()
        preview = self.cli("--update", "--migrate", "--profile", str(self.profile), "--dry-run")
        self.cli("--update", "--migrate", "--profile", str(self.profile), "--confirm-plan", preview["plan_sha256"])
        generation = self.state()["generation"]
        preview = self.cli("--update", "--rollback", generation, "--dry-run")
        write = io.Tree.write
        def interrupted(tree, name, data, mode=0o600, create_only=False):
            write(tree, name, data, mode, create_only)
            if name == ".ode/manifest.json" and io.decode(data)["schema"] == 2:
                raise OSError("synthetic legacy finalization interruption")
        with patch.object(io.Tree, "write", interrupted):
            with self.assertRaisesRegex(OSError, "legacy finalization"):
                layers.rollback(self.args(update=True, profile=None, rollback=generation,
                                          confirm_plan=preview["plan_sha256"]), self.receipt())
        self.cli("--update", "--rollback", generation)
        self.assertEqual(self.state()["schema"], 2)
        self.assertEqual((self.target / "CODEX.md").read_bytes(), original)
        self.assertFalse((self.target / ".ode/profile.json").exists())
        self.assertFalse((self.target / ".ode/rollback.json").exists())

    def test_interrupted_local_rollback_resumes_verified_progress(self):
        self.install()
        source = self.copied_source()
        self.modify_release(source)
        for checkpoint in ("README.md", ".ode/manifest.json"):
            with self.subTest(checkpoint=checkpoint):
                self.cli("--update", source=source)
                generation = self.state()["generation"]
                preview = self.cli("--update", "--rollback", generation, "--dry-run")
                original = io.Tree.write
                def interrupted(tree, name, data, mode=0o600, create_only=False):
                    original(tree, name, data, mode, create_only)
                    if name == checkpoint:
                        raise OSError("synthetic rollback interruption")
                with patch.object(io.Tree, "write", interrupted):
                    with self.assertRaisesRegex(OSError, "rollback interruption"):
                        layers.rollback(self.args(update=True, profile=None, rollback=generation,
                                                  confirm_plan=preview["plan_sha256"]), self.receipt())
                before = self.snapshot()
                self.cli("--update", success=False)
                self.cli("--update", "--rollback", generation, "--dry-run")
                self.assertEqual(self.snapshot(), before)
                self.cli("--update", "--rollback", generation)
                self.assertEqual((self.target / "README.md").read_bytes(), (ROOT / "README.md").read_bytes())
                self.assertFalse((self.target / ".ode/rollback.json").exists())

    def test_rollback_successive_interruptions_preserve_progress(self):
        self.save_profile(COMPANY)
        pack = self.pack(True)
        source = self.copied_source()
        self.modify_release(source, "README.md", b"Updated README.\n")
        self.modify_release(source, "CHANGELOG.md", b"Updated CHANGELOG.\n")
        scenarios = [
            ["CHANGELOG.md", "README.md", ".ode/profile.json", ".ode/pack.json", ".ode/manifest.json"],
            ["pending-first", "CHANGELOG.md", "recovered-first", "README.md", "metadata-pending-profile",
             ".ode/profile.json", "metadata-verified-profile", ".ode/pack.json", "metadata-verified-pack",
             ".ode/manifest.json"],
        ]
        for index, checkpoints in enumerate(scenarios):
            with self.subTest(scenario=index):
                self.target = self.tmp / ("target-" + str(index))
                self.install("--pack", str(pack))
                self.cli("--update", source=source)
                generation = self.state()["generation"]
                preview = self.cli("--update", "--rollback", generation, "--dry-run")
                for checkpoint in checkpoints:
                    write = io.Tree.write
                    def interrupted(tree, name, data, mode=0o600, create_only=False):
                        write(tree, name, data, mode, create_only)
                        match = name == checkpoint
                        if name == ".ode/rollback.json":
                            value = io.decode(data)
                            if checkpoint == "pending-first":
                                match = value["pending"] == "file/CHANGELOG.md"
                            elif checkpoint == "recovered-first":
                                match = "file/CHANGELOG.md" in value["verified"] and value["pending"] is None
                            elif checkpoint.startswith("metadata-pending-"):
                                match = value["metadata"]["pending"] == checkpoint.removeprefix("metadata-pending-")
                            elif checkpoint.startswith("metadata-verified-"):
                                match = (checkpoint.removeprefix("metadata-verified-") in value["metadata"]["verified"]
                                         and value["metadata"]["pending"] is None)
                        if match:
                            raise OSError("synthetic successive interruption at " + checkpoint)
                    with patch.object(io.Tree, "write", interrupted):
                        with self.assertRaisesRegex(OSError, "synthetic successive"):
                            layers.rollback(self.args(update=True, profile=None, rollback=generation,
                                                      confirm_plan=preview["plan_sha256"]), self.receipt())
                self.cli("--update", "--rollback", generation)
                self.assertEqual((self.target / "README.md").read_bytes(), (ROOT / "README.md").read_bytes())
                self.assertEqual((self.target / "CHANGELOG.md").read_bytes(), (ROOT / "CHANGELOG.md").read_bytes())
                self.assertFalse((self.target / ".ode/rollback.json").exists())

    def test_rollback_refuses_private_metadata_drift(self):
        self.save_profile(COMPANY)
        pack = self.pack(True)
        self.install("--pack", str(pack))
        source = self.copied_source()
        self.modify_release(source)
        self.cli("--update", source=source)
        generation = self.state()["generation"]
        preview = self.cli("--update", "--rollback", generation, "--dry-run")
        for name, field, changed in [("profile", "timezone", "Europe/Paris"), ("pack", "release", "local-edit")]:
            with self.subTest(metadata=name):
                path = self.target / (".ode/" + name + ".json")
                original = path.read_bytes()
                value = io.decode(original)
                value[field] = changed
                path.write_bytes(io.encoded(value))
                before = self.snapshot()
                for flags in [["--dry-run"], ["--confirm-plan", preview["plan_sha256"]]]:
                    result = self.cli("--update", "--rollback", generation, *flags, success=False)
                    self.assertIn("metadata/" + name, result["conflicted"])
                    self.assertEqual(self.snapshot(), before)
                path.write_bytes(original)

    def test_rollback_recovery_preserves_unrecognized_metadata_drift(self):
        self.save_profile(COMPANY)
        pack = self.pack(True)
        self.install("--pack", str(pack))
        changed = copy.deepcopy(COMPANY)
        changed["timezone"] = "Europe/Paris"
        self.save_profile(changed)
        spec_path = pack / "pack.json"
        spec = io.decode(spec_path.read_bytes())
        spec["release"] = "two"
        spec_path.write_bytes(io.encoded(spec))
        preview = self.cli("--update", "--profile", str(self.profile), "--change-profile", "--pack", str(pack), "--dry-run")
        self.cli("--update", "--profile", str(self.profile), "--change-profile", "--pack", str(pack),
                 "--confirm-plan", preview["plan_sha256"])
        generation = self.state()["generation"]
        preview = self.cli("--update", "--rollback", generation, "--dry-run")
        write = io.Tree.write
        def interrupted(tree, name, data, mode=0o600, create_only=False):
            write(tree, name, data, mode, create_only)
            if name == ".ode/profile.json":
                raise OSError("synthetic profile metadata interruption")
        with patch.object(io.Tree, "write", interrupted):
            with self.assertRaisesRegex(OSError, "metadata interruption"):
                layers.rollback(self.args(update=True, profile=None, rollback=generation,
                                          confirm_plan=preview["plan_sha256"]), self.receipt())
        for name, field, changed_value in [("profile", "timezone", "Asia/Tokyo"), ("pack", "release", "local-edit")]:
            path = self.target / (".ode/" + name + ".json")
            original = path.read_bytes()
            value = io.decode(original)
            value[field] = changed_value
            path.write_bytes(io.encoded(value))
            before = self.snapshot()
            for flags in [["--dry-run"], []]:
                result = self.cli("--update", "--rollback", generation, *flags, success=False)
                self.assertIn("metadata/" + name, result["conflicted"])
                self.assertEqual(self.snapshot(), before)
            path.write_bytes(original)
        self.cli("--update", "--rollback", generation)
        self.assertEqual(io.decode((self.target / ".ode/profile.json").read_bytes()), COMPANY)
        self.assertEqual(io.decode((self.target / ".ode/pack.json").read_bytes())["release"], "one")
        self.assertFalse((self.target / ".ode/rollback.json").exists())

    def test_uncertain_remote_rollback_is_held_without_resend(self):
        original = io.Adapter.request
        def offline_command(adapter, operation, key, **fields):
            return original(io.Adapter(adapter.root, None), operation, key, **fields)
        args = self.args(adapter="command", adapter_command="/synthetic/adapter", maintenance=True)
        with patch.object(io.Adapter, "request", offline_command):
            layers.sync(args, self.receipt())
        source = self.copied_source()
        rules_path = source / "installer/rules.json"
        rules = io.decode(rules_path.read_bytes())
        rules["safety"]["instruction"] += " Confirm the concrete action."
        rules_path.write_bytes(io.encoded(rules))
        manifest_path = source / "installer/manifest.json"
        manifest = io.decode(manifest_path.read_bytes())
        manifest["rules_sha256"] = io.digest(io.encoded(rules))
        manifest_path.write_bytes(io.encoded(manifest))
        args.update = True; args.profile = None
        with patch.object(io, "SOURCE", source), patch.object(io.Adapter, "request", offline_command):
            layers.sync(args, self.receipt())
        args.rollback = self.state()["generation"]
        args.dry_run = True
        preview = self.receipt()
        with patch.object(io.Adapter, "request", offline_command):
            layers.rollback(args, preview)
        args.dry_run = False; args.confirm_plan = preview["plan_sha256"]
        writes = []
        def uncertain(adapter, operation, key, **fields):
            if operation == "put":
                writes.append(key)
                raise OSError("uncertain remote rollback")
            return offline_command(adapter, operation, key, **fields)
        with patch.object(io.Adapter, "request", uncertain):
            with self.assertRaisesRegex(OSError, "uncertain remote"):
                layers.rollback(args, self.receipt())
            retried = self.receipt()
            layers.rollback(args, retried)
        self.assertEqual(writes, ["rule/safety"])
        self.assertTrue(any("unconfirmed remote rollback" in item["error"] for item in retried["failed"]))


if __name__ == "__main__":
    unittest.main()
