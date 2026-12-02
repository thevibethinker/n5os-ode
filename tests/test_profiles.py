"""Adversarial offline acceptance for private profiles and layered installations."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ode_install as io
import ode_layers as layers
import ode_profiles as profiles

PERSONAL = {"schema_version": 1, "kind": "personal", "owner": {"name": "Mira Vale", "handle": "miravale"}, "timezone": "UTC"}
COMPANY = {"schema_version": 1, "kind": "company", "company": {"name": "Hazel Lantern"},
           "owner": {"name": "Nia Moss", "handle": "niamoss", "member_id": "nia"}, "timezone": "America/Chicago",
           "members": [{"id": "nia", "name": "Nia Moss"}, {"id": "eli", "name": "Eli Fern"}],
           "accounts": [], "approvers": []}


class ProfileTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        self.target = self.tmp / "target"
        self.profile = self.tmp / "profile.json"
        self.save_profile(PERSONAL)

    def save_profile(self, value):
        self.profile.write_bytes(io.encoded(value))
        self.profile.chmod(0o600)

    def cli(self, *flags, success=True, source=ROOT, target=None):
        command = [sys.executable, str(source / "scripts/ode_install.py"), "--target", str(target or self.target), "--adapter", "offline", *flags]
        result = subprocess.run(command, capture_output=True, text=True, env={**os.environ, "ZO_ASK_DISABLED": "1"})
        self.assertEqual(result.returncode == 0, success, result.stdout[-1500:] + result.stderr)
        return json.loads(result.stdout)

    def install(self, *flags):
        return self.cli("--profile", str(self.profile), *flags)

    def state(self):
        return json.loads((self.target / ".ode/manifest.json").read_bytes())

    def snapshot(self):
        return {str(p.relative_to(self.target)): (p.read_bytes(), p.stat().st_mode & 0o777)
                for p in self.target.rglob("*") if p.is_file()}

    def pack(self, override=False):
        root = self.tmp / "pack"
        root.mkdir(exist_ok=True)
        content = b"Private company procedure.\n"
        (root / "guide.md").write_bytes(content)
        value = {"schema": 1, "id": "company-pack", "release": "one", "files": [
            {"path": "Company/Packs/company-pack/guide.md", "source": "guide.md",
             "sha256": io.digest(content), "mode": 0o600}], "overrides": []}
        if override:
            data = (ROOT / "N5/config/preferences.json").read_bytes()
            value["overrides"] = [{"key": "file/N5/config/preferences.json", "field": "response_style", "owner": "core",
                                   "source_sha256": io.digest(data), "value": "detailed"}]
        (root / "pack.json").write_bytes(io.encoded(value))
        return root

    def copied_source(self):
        source = self.tmp / "source"
        shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        return source

    def modify_release(self, source, name="README.md", data=b"Updated documentation.\n"):
        (source / name).write_bytes(data)
        manifest = source / "installer/manifest.json"
        spec = json.loads(manifest.read_bytes())
        spec["version"] = "test-next"
        spec["files"][name]["sha256"] = io.digest(data)
        manifest.write_bytes(io.encoded(spec))

    def test_strict_profiles(self):
        self.assertEqual(profiles.parse(io.encoded(PERSONAL)), PERSONAL)
        self.assertEqual(profiles.validate(COMPANY), COMPANY)
        bad = []
        for key, value in [("schema_version", True), ("timezone", "Invalid/Zone"), ("extra", 1), ("kind", None)]:
            item = copy.deepcopy(PERSONAL); item[key] = value; bad.append(item)
        for name in ["", "Mira\nVale", "<script>", "Mira\u202eVale", "{{ode.kind}}", "A" * 81]:
            item = copy.deepcopy(PERSONAL); item["owner"]["name"] = name; bad.append(item)
        for update in [lambda p: p["members"].append(p["members"][0]),
                       lambda p: p["owner"].update(member_id="unknown"),
                       lambda p: p.update(accounts=[{"alias": "email", "permitted_members": ["eli"]}]),
                       lambda p: p.update(accounts=[{"alias": "email", "permitted_members": ["eli"]}],
                                          approvers=[{"account": "email", "members": ["nia"]}])]:
            item = copy.deepcopy(COMPANY); update(item); bad.append(item)
        for item in bad:
            with self.subTest(item=item):
                with self.assertRaises((ValueError, TypeError)): profiles.validate(item)
        for data in [b'{"kind":"personal","kind":"company"}', b'\xff', b' ' * 65537]:
            with self.assertRaises(ValueError): profiles.parse(data)

    def test_missing_profile_and_permissions_zero_writes(self):
        self.assertTrue(self.cli(success=False)["failed"])
        self.assertFalse(self.target.exists())
        self.profile.chmod(0o644)
        self.assertTrue(self.cli("--profile", str(self.profile), success=False)["failed"])
        self.assertFalse(self.target.exists())
        self.profile.chmod(0o600)
        alias = self.tmp / "alias.json"; alias.symlink_to(self.profile)
        self.cli("--profile", str(alias), success=False)
        self.assertFalse(self.target.exists())

    def test_personal_install_update_and_preview(self):
        source_before = (ROOT / "CODEX.md").read_bytes()
        preview = self.cli("--profile", str(self.profile), "--dry-run")
        self.assertFalse(self.target.exists())
        result = self.install()
        self.assertEqual(set(preview["planned"]), set(result["installed"]))
        self.assertEqual(self.state()["schema"], 3)
        self.assertIn("Mira Vale", (self.target / "CODEX.md").read_text())
        self.assertNotIn("{{ode", (self.target / "CODEX.md").read_text())
        self.assertEqual((self.target / ".ode/profile.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.target / ".ode").stat().st_mode & 0o777, 0o700)
        self.assertEqual((ROOT / "CODEX.md").read_bytes(), source_before)
        before = self.snapshot()
        self.cli("--update", "--dry-run")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.cli("--update")["installed"], [])
        self.assertEqual(self.snapshot(), before)

    def test_company_pack_survives_update(self):
        self.save_profile(COMPANY)
        pack = self.pack(True)
        result = self.install("--pack", str(pack))
        self.assertFalse((self.target / "Personal").exists())
        self.assertTrue((self.target / "Company/AGENTS.md").is_file())
        self.assertTrue((self.target / "Company/Packs/company-pack/guide.md").is_file())
        self.assertEqual(json.loads((self.target / "N5/config/preferences.json").read_bytes())["response_style"], "detailed")
        source = self.copied_source(); self.modify_release(source)
        self.cli("--update", source=source)
        self.assertEqual((self.target / "Company/Packs/company-pack/guide.md").read_bytes(), b"Private company procedure.\n")
        self.assertEqual(json.loads((self.target / "N5/config/preferences.json").read_bytes())["response_style"], "detailed")
        self.assertNotIn("Nia Moss", json.dumps(result))
        self.assertNotIn("Hazel Lantern", json.dumps(result))

    def test_conflict_preflight_preserves_all_files(self):
        self.install()
        (self.target / "README.md").write_text("local edit")
        before = self.snapshot()
        source = self.copied_source(); self.modify_release(source, "CHANGELOG.md")
        result = self.cli("--update", source=source, success=False)
        self.assertIn("file/README.md", result["conflicted"])
        self.assertEqual(self.snapshot(), before)

    def test_copied_target_and_symlink_rejected(self):
        self.install()
        other = self.tmp / "copy"; shutil.copytree(self.target, other)
        self.cli("--update", target=other, success=False)
        (self.target / "README.md").unlink()
        (self.target / "README.md").symlink_to(self.profile)
        original = self.profile.read_bytes()
        self.cli("--update", success=False)
        self.assertEqual(self.profile.read_bytes(), original)

    def test_pack_namespace_and_undeclared_override(self):
        self.save_profile(COMPANY); pack = self.pack(True)
        initial = (pack / "pack.json").read_bytes()
        for path in ["../escape", "N5/prefs/system/profile-authority.md", "Company/Packs/other/x"]:
            spec = json.loads(initial); spec["files"][0]["path"] = path
            (pack / "pack.json").write_bytes(io.encoded(spec))
            self.cli("--profile", str(self.profile), "--pack", str(pack), success=False)
            self.assertFalse(self.target.exists())
        for field in ["instruction", "approval", "__class__"]:
            spec = json.loads(initial); spec["overrides"][0]["field"] = field
            (pack / "pack.json").write_bytes(io.encoded(spec))
            self.cli("--profile", str(self.profile), "--pack", str(pack), success=False)
            self.assertFalse(self.target.exists())

    def test_override_base_change_requires_rebase(self):
        self.save_profile(COMPANY); pack = self.pack(True); self.install("--pack", str(pack))
        source = self.copied_source(); self.modify_release(source, "N5/config/preferences.json", b'{"response_style":"concise","other":"new"}\n')
        before = self.snapshot()
        result = self.cli("--update", source=source, success=False)
        self.assertIn("stale override", result["failed"][0]["error"])
        self.assertEqual(self.snapshot(), before)

    def test_pack_removal_preview_confirmation_and_retention(self):
        self.save_profile(COMPANY); pack = self.pack(True); self.install("--pack", str(pack))
        before = self.snapshot()
        result = self.cli("--update", "--remove-pack", "--dry-run")
        self.assertEqual(self.snapshot(), before)
        self.cli("--update", "--remove-pack", success=False)
        result = self.cli("--update", "--remove-pack", "--confirm-plan", result["plan_sha256"])
        self.assertIn("file/Company/Packs/company-pack/guide.md", result["retired"])
        self.assertTrue((self.target / "Company/Packs/company-pack/guide.md").exists())
        self.assertEqual(json.loads((self.target / "N5/config/preferences.json").read_bytes())["response_style"], "concise")
        self.assertFalse((self.target / ".ode/pack.json").exists())

    def test_profile_change_needs_matching_preview(self):
        self.install(); value = copy.deepcopy(PERSONAL); value["owner"]["name"] = "Tara Reed"; self.save_profile(value)
        before = self.snapshot()
        self.cli("--update", "--profile", str(self.profile), success=False)
        result = self.cli("--update", "--profile", str(self.profile), "--change-profile", "--dry-run")
        self.assertEqual(self.snapshot(), before)
        self.cli("--update", "--profile", str(self.profile), "--change-profile", "--confirm-plan", result["plan_sha256"])
        self.assertIn("Tara Reed", (self.target / "CODEX.md").read_text())

    def test_fake_owner_and_extra_slot_fail_before_target(self):
        source = self.copied_source()
        self.modify_release(source, "CODEX.md", (source / "CODEX.md").read_bytes().replace(b"{{ode.owner.name}}", b"Unknown Name"))
        self.cli("--profile", str(self.profile), source=source, success=False)
        self.assertFalse(self.target.exists())
        self.modify_release(source, "README.md", b"{{ode.secret}}\n")
        self.cli("--profile", str(self.profile), source=source, success=False)
        self.assertFalse(self.target.exists())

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

    def args(self, **changes):
        value = dict(target=str(self.target), adapter="offline", adapter_command=None, zo_namespace=None,
                     dry_run=False, update=False, profile=str(self.profile), change_profile=False, migrate=False,
                     pack=None, remove_pack=False, confirm_plan=None, maintenance=False, rollback=None)
        value.update(changes)
        return argparse.Namespace(**value)

    def receipt(self):
        return {key: [] for key in ("installed", "skipped", "conflicted", "failed")}

    def test_legacy_migration_is_explicit_and_copied_binding_refused(self):
        io.sync(self.args(profile=None), self.receipt())
        self.assertEqual(self.state()["schema"], 2)
        before = self.snapshot()
        self.cli("--update", "--profile", str(self.profile), success=False)
        preview = self.cli("--update", "--migrate", "--profile", str(self.profile), "--dry-run")
        self.assertEqual(self.snapshot(), before)
        copy_target = self.tmp / "copy"; shutil.copytree(self.target, copy_target)
        self.cli("--update", "--migrate", "--profile", str(self.profile), "--dry-run", target=copy_target, success=False)
        self.cli("--update", "--migrate", "--profile", str(self.profile), "--confirm-plan", preview["plan_sha256"])
        self.assertEqual(self.state()["schema"], 3)
        self.assertIn("Mira Vale", (self.target / "CODEX.md").read_text())
        histories = [json.loads(path.read_bytes()) for path in (self.target / ".ode/generations").glob("*.json")]
        self.assertTrue(any(value["previous_state"]["schema"] == 2 for value in histories))

    def test_pending_legacy_operations_and_retired_rules_hold_migration(self):
        io.sync(self.args(profile=None), self.receipt())
        state = self.state(); state["pending"]["rule/safety"] = state["owned"]["rule/safety"]
        manifest = self.target / ".ode/manifest.json"; manifest.write_bytes(io.encoded(state))
        before = self.snapshot()
        self.cli("--update", "--migrate", "--profile", str(self.profile), "--dry-run", success=False)
        self.assertEqual(self.snapshot(), before)
        state["pending"] = {}
        legacy = io.encoded({"condition": "always", "instruction": "legacy rule"})
        (self.target / ".ode/offline/rule/legacy.json").write_bytes(legacy)
        state["owned"]["rule/legacy"] = io.stamp(legacy, 0o600); manifest.write_bytes(io.encoded(state))
        result = self.cli("--update", "--migrate", "--profile", str(self.profile), "--dry-run", success=False)
        self.assertTrue(any("retired host rule" in item["error"] for item in result["failed"]))

    def test_interrupted_local_install_resumes_without_false_success(self):
        original = io.Tree.write
        tripped = False
        def fail_after_write(tree, name, data, mode=0o600, create_only=False):
            nonlocal tripped
            original(tree, name, data, mode, create_only)
            if name == "README.md" and not tripped:
                tripped = True
                raise OSError("synthetic interruption")
        with patch.object(io.Tree, "write", fail_after_write):
            with self.assertRaisesRegex(OSError, "synthetic"):
                layers.sync(self.args(), self.receipt())
        self.assertIsNone(self.state()["version"])
        self.assertTrue(self.state()["pending"])
        result = self.cli("--update")
        self.assertFalse(result["failed"])
        self.assertFalse(self.state()["pending"])
        self.assertFalse((self.target / ".ode/transaction.json").exists())

    def test_uncertain_remote_write_does_not_repeat(self):
        self.install()
        state = self.state(); state["binding"] = "/synthetic/adapter"; state["adapter"] = "command"
        state["pending"]["rule/safety"] = io.stamp(b'"unknown remote result"', 0o600)
        (self.target / ".ode/manifest.json").write_bytes(io.encoded(state))
        operations = []
        def request(adapter, operation, key, **fields):
            operations.append(operation)
            if operation != "get": raise AssertionError("uncertain mutation retried")
            return json.loads((self.target / (".ode/offline/" + key + ".json")).read_bytes())
        receipt = self.receipt(); before = self.snapshot()
        with patch.object(io.Adapter, "request", request):
            layers.sync(self.args(update=True, profile=None, adapter="command", adapter_command="/synthetic/adapter", maintenance=True), receipt)
        self.assertTrue(receipt["failed"])
        self.assertEqual(set(operations), {"get"})
        self.assertEqual(self.snapshot(), before)

    def test_structured_renderer_and_plain_contexts(self):
        segment = {"path": ["owner"], "text": "{{ode.owner.name}}", "slots": ["{{ode.owner.name}}"]}
        self.assertEqual(json.loads(profiles.structured(b'{"owner":"{{ode.owner.name}}"}', "json", [segment], PERSONAL)), {"owner": "Mira Vale"})
        self.assertIn(b"Mira Vale", profiles.structured(b'owner: "{{ode.owner.name}}"\n', "yaml", [segment], PERSONAL))
        for data in [b'owner: A\nowner: B\n', b'owner: &name X\nother: *name\n', b'owner: !!str X\n', b'owner: A\n---\nowner: B\n']:
            with self.assertRaises(ValueError): profiles.structured(data, "yaml", [segment], PERSONAL)
        with self.assertRaises(ValueError):
            profiles.structured(b'{"owner":"A","owner":"B"}', "json", [segment], PERSONAL)
        for text, line in [("````\n```\n{{ode.owner.name}}\n", 2),
                           ("<!--\n{{ode.owner.name}}\n-->\n", 1),
                           (":::directive\n{{ode.owner.name}}\n", 1),
                           ("[{{ode.owner.name}}](example)\n", 0),
                           ("    {{ode.owner.name}}\n", 0)]:
            with self.assertRaises(ValueError): profiles.plain_segment(text.splitlines(keepends=True), line)


if __name__ == "__main__":
    unittest.main()
