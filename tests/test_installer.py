import argparse
import hashlib
import os
import importlib.util
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ode_install", ROOT / "scripts/ode_install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class LegacyInstallerTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        self.target = self.tmp / "target"

    def run_cli(self, *flags, success=True, source=ROOT, target=None, adapter="offline"):
        harness = """import sys,json,argparse
sys.path.insert(0,sys.argv.pop(1))
import ode_install as m
p=argparse.ArgumentParser()
p.add_argument('--target');p.add_argument('--adapter');p.add_argument('--adapter-command');p.add_argument('--zo-namespace')
p.add_argument('--update',action='store_true');p.add_argument('--dry-run',action='store_true')
r={k:[] for k in ('installed','skipped','conflicted','failed')}
try:m.sync(p.parse_args(),r)
except Exception as e:r['failed'].append({'key':'installation','error':str(e)})
print(json.dumps(r));sys.exit(int(bool(r['failed'] or r['conflicted'])))
"""
        cmd = [sys.executable, "-c", harness, str(source / "scripts"), "--target",
               str(target or self.target), "--adapter", adapter, *flags]
        result = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stdout[-800:] + result.stderr)
        return json.loads(result.stdout)

    def manifest(self):
        return json.loads((self.target / ".ode/manifest.json").read_bytes())

    def test_install_update_readback_and_conflict(self):
        receipt = self.run_cli()
        state = self.manifest()
        self.assertEqual(state["owned"], receipt["verified"])
        self.assertEqual(set(state["owned"]), set(receipt["installed"]))
        for key, value in state["owned"].items():
            if key.startswith("file/"):
                data = (self.target / key[5:]).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), value["sha256"])
        self.assertTrue(all((self.target / name).is_file() for name in installer.ROOT_CONTRACTS))
        self.assertEqual(len(list((self.target / ".ode/offline/rule").glob("*.json"))), 13)
        self.assertEqual(len(list((self.target / ".ode/offline/persona").glob("*.json"))), 11)
        repeat = self.run_cli("--update")
        self.assertEqual(repeat["installed"], [])
        self.assertEqual(set(repeat["skipped"]), set(state["owned"]))
        manifest = self.target / ".ode/manifest.json"
        before = manifest.stat().st_mtime_ns
        self.run_cli("--update")
        self.assertEqual(before, manifest.stat().st_mtime_ns)
        for kind in ("rule", "persona"):
            (self.target / f".ode/offline/{kind}/local.json").write_text('"local"')
        (self.target / "AGENTS.md").write_text("local edit")
        (self.target / "CODEX.md").unlink()
        conflict = self.run_cli("--update", success=False)
        self.assertEqual(set(conflict["conflicted"]), {"file/AGENTS.md", "file/CODEX.md"})
        self.assertEqual(state, self.manifest())
        self.assertEqual((self.target / "AGENTS.md").read_text(), "local edit")
        self.assertFalse((self.target / "CODEX.md").exists())
        for kind in ("rule", "persona"):
            self.assertEqual((self.target / f".ode/offline/{kind}/local.json").read_text(), '"local"')

    def test_unowned_and_retired(self):
        self.target.mkdir()
        (self.target / "CODEX.md").write_bytes((ROOT / "CODEX.md").read_bytes())
        receipt = self.run_cli(success=False)
        self.assertIn("file/CODEX.md", receipt["conflicted"])
        self.assertNotIn("file/CODEX.md", self.manifest()["owned"])
        manifest = self.target / ".ode/manifest.json"
        state = self.manifest()
        path = self.target / "old"
        path.write_text("retired content")
        with installer.open_tree(self.target) as tree:
            state["owned"]["file/old"] = tree.file_stamp("old")
        manifest.write_text(json.dumps(state))
        receipt = self.run_cli("--update", success=False)
        self.assertEqual(receipt["retired"], ["file/old"])
        self.assertEqual(path.read_text(), "retired content")

    def test_partial_then_resume(self):
        self.target.mkdir()
        trap = self.target / "N5"
        trap.symlink_to(self.tmp)
        result = self.run_cli(success=False)
        self.assertTrue(result["installed"])
        self.assertTrue(result["failed"])
        self.assertIsNone(self.manifest()["version"])
        trap.unlink()
        retry = self.run_cli("--update")
        self.assertTrue(retry["skipped"])
        self.assertTrue(retry["installed"])
        self.assertEqual(self.manifest()["version"], retry["version"])

    def test_overlap_traversal_symlink_and_invalid_state(self):
        for target in (ROOT, ROOT / "scratch", ROOT.parent, self.tmp / ".." / "target"):
            self.assertTrue(self.run_cli(target=target, success=False)["failed"])
        self.target.mkdir()
        (self.target / ".ode").symlink_to(self.tmp)
        self.assertTrue(self.run_cli(success=False)["failed"])
        (self.target / ".ode").unlink()
        (self.target / ".ode").mkdir()
        path = self.target / ".ode/manifest.json"
        path.symlink_to(self.tmp / "escape")
        self.assertTrue(self.run_cli("--update", success=False)["failed"])
        self.assertFalse((self.tmp / "escape").exists())
        path.unlink()
        for payload in ('{', '{"schema":1,"schema":1}', json.dumps({
                "schema": 1, "adapter": "offline", "version": "1", "pending": {},
                "owned": {"file/../escape": {"sha256": "0" * 64, "mode": 420}}})):
            path.write_text(payload)
            self.assertTrue(self.run_cli("--update", success=False)["failed"])
            self.assertEqual(path.read_text(), payload)

    def test_source_tamper_traversal_and_symlink(self):
        source = self.tmp / "source"
        shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns(".git"))
        manifest = source / "installer/manifest.json"
        initial = manifest.read_bytes()
        for location in ("../escape", "/etc/passwd", "nonexistent"):
            data = json.loads(initial)
            data["files"]["CODEX.md"]["source"] = location
            manifest.write_text(json.dumps(data))
            self.assertTrue(self.run_cli(source=source, success=False)["failed"])
            self.assertFalse(self.target.exists())
        manifest.write_bytes(initial)
        (source / "AGENTS.md").unlink()
        (source / "AGENTS.md").symlink_to(ROOT / "AGENTS.md")
        self.assertTrue(self.run_cli(source=source, success=False)["failed"])
        self.assertFalse(self.target.exists())

    def test_changed_release_updates_owned_file_only(self):
        self.run_cli()
        source = self.tmp / "source"
        shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns(".git"))
        text = b"updated content\n"
        (source / "CODEX.md").write_bytes(text)
        path = source / "installer/manifest.json"
        data = json.loads(path.read_bytes())
        data["version"] = "test-update"
        data["files"]["CODEX.md"]["sha256"] = hashlib.sha256(text).hexdigest()
        path.write_text(json.dumps(data))
        result = self.run_cli("--update", source=source)
        self.assertEqual(result["installed"], ["file/CODEX.md"])
        self.assertEqual((self.target / "CODEX.md").read_bytes(), text)
        self.assertEqual(self.manifest()["version"], "test-update")
        self.assertEqual(self.run_cli("--update", source=source)["installed"], [])

    def test_transport_rejects_wrong_key_and_readback(self):
        adapter = installer.Adapter(self.tmp, "/fake/test-adapter")
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 0, b'{"ok":true,"key":"rule/other","value":null}')):
            with self.assertRaises(ValueError):
                adapter.request("get", "rule/one")
        executable = self.tmp / "fake-adapter"
        executable.write_text("#!/usr/bin/env python3\nimport sys,json\nr=json.load(sys.stdin)\n"
                              "print(json.dumps(dict(ok=True,key=r['key'],value=None)))\n")
        executable.chmod(0o700)
        result = self.run_cli("--adapter-command", str(executable), adapter="command", success=False)
        self.assertEqual(result["failed"][0]["error"], "readback mismatch")
        self.assertTrue(self.manifest()["pending"])
        self.assertIsNone(self.manifest()["version"])

    def test_zo_calls_and_exact_readback_using_synthetic_transport(self):
        module_spec = importlib.util.spec_from_file_location("ode_zo_adapter", ROOT / "scripts/ode_zo_adapter.py")
        module = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(module)
        adapter = module.ZoAdapter("fixture", "example")
        personas, rules, calls = [], [], []

        def call(tool, args):
            calls.append(tool)
            if tool == "list_personas":
                return {"content": [{"type": "text", "text": repr([
                    f"id={r['id']!r} name={r['name']!r} prompt={r['prompt']!r} model=None" for r in personas])}]}
            if tool == "list_rules":
                return {"content": [{"type": "text", "text": repr([
                    f"id={r['id']!r} condition={r['condition']!r} instruction={r['instruction']!r} "
                    "created_at='2026-01-01' updated_at='2026-01-02'" for r in rules])}]}
            if tool == "create_persona":
                personas.append({"id": "one", **args})
            elif tool == "create_rule":
                rules.append({"id": "two", **args})
            elif tool == "edit_rule":
                self.assertEqual(args["rule_id"], rules[0]["id"])
                rules[0].update({k: v for k, v in args.items() if k != "rule_id"})
            else:
                self.fail(tool)
            return {}

        adapter.call = call
        persona = {"name": "Builder", "body": "A user's prompt."}
        adapter.request("put", "persona/builder", expected=None, value=persona)
        self.assertEqual(adapter.request("get", "persona/builder"), persona)
        with self.assertRaisesRegex(ValueError, "cannot replace"):
            adapter.request("put", "persona/builder", expected=persona, value={**persona, "body": "changed"})
        rule = {"condition": "", "instruction": "Use [PERSONA_ID_BUILDER]."}
        adapter.request("put", "rule/persona-routing", expected=None, value=rule)
        self.assertIn("[one]", rules[0]["instruction"])
        self.assertEqual(adapter.request("get", "rule/persona-routing"), rule)
        changed = {**rule, "condition": "when building"}
        adapter.request("put", "rule/persona-routing", expected=rule, value=changed)
        self.assertEqual(adapter.request("get", "rule/persona-routing"), changed)
        with self.assertRaisesRegex(ValueError, "changed before write"):
            adapter.request("put", "rule/persona-routing", expected=rule, value=rule)
        rules.append({**rules[0], "id": "three"})
        with self.assertRaisesRegex(ValueError, "duplicate stable"):
            adapter.request("get", "rule/persona-routing")
        self.assertEqual(calls.count("create_persona"), 1)
        self.assertEqual(calls.count("create_rule"), 1)
        self.assertEqual(calls.count("edit_rule"), 1)

    def test_preview_and_copied_ownership_manifest(self):
        preview = self.run_cli("--dry-run")
        self.assertFalse(self.target.exists())
        self.assertTrue(preview["planned"])
        self.assertEqual(preview["installed"], [])
        receipt = self.run_cli()
        self.assertEqual(set(receipt["installed"]), set(preview["planned"]))
        other = self.tmp / "other"
        other.mkdir()
        shutil.copytree(self.target / ".ode", other / ".ode")
        shutil.copyfile(ROOT / "CODEX.md", other / "CODEX.md")
        self.assertTrue(self.run_cli("--update", target=other, success=False)["failed"])
        self.assertEqual(set(x.name for x in other.iterdir()), {".ode", "CODEX.md"})
        (self.target / "CODEX.md").write_text("edited")
        before = (self.target / ".ode/manifest.json").read_bytes()
        preview = self.run_cli("--update", "--dry-run", success=False)
        self.assertEqual(preview["conflicted"], ["file/CODEX.md"])
        self.assertFalse(preview["installed"])
        self.assertEqual(before, (self.target / ".ode/manifest.json").read_bytes())

    def test_directory_substitution_does_not_follow_symlink(self):
        self.target.mkdir()
        folder = self.target / "subdir"
        folder.mkdir()
        outside = self.tmp / "outside"
        outside.mkdir()
        original_replace = os.replace

        def swap_directory(*args, **kwargs):
            folder.rename(self.target / "renamed")
            folder.symlink_to(outside)
            return original_replace(*args, **kwargs)

        with installer.open_tree(self.target) as tree:
            with patch.object(os, "replace", side_effect=swap_directory):
                tree.write("subdir/probe", b"sample")
            with self.assertRaises(OSError):
                tree.read("subdir/probe")
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual((self.target / "renamed/probe").read_bytes(), b"sample")

    def test_metadata_only_change_leaves_persona_prompt_untouched(self):
        self.run_cli()
        persona = self.target / ".ode/offline/persona/operator.json"
        before = persona.read_bytes()
        body = json.loads(before)["body"]
        self.assertTrue(body.startswith("# Operator"))
        registry = json.loads((ROOT / "N5/personas/registry.json").read_bytes())
        self.assertEqual(len(body), next(r["char_count"] for r in registry if r["slug"] == "operator"))
        source = self.tmp / "source"
        shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns(".git"))
        name = "N5/personas/operator.md"
        path = source / name
        text = path.read_text()
        edited = re.sub(r"^version: .*$", "version: 'metadata-only-test'", text, count=1, flags=re.M)
        self.assertNotEqual(text, edited)
        path.write_text(edited)
        manifest = source / "installer/manifest.json"
        state = json.loads(manifest.read_bytes())
        state["files"][name]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest.write_text(json.dumps(state))
        self.assertEqual(self.run_cli("--update", source=source)["installed"], ["file/" + name])
        self.assertEqual(before, persona.read_bytes())

    def test_uncertain_remote_edit_stops_until_exact_readback(self):
        self.target.mkdir()
        info = self.target.stat()
        resource = "rule/fixture"
        old = {"instruction": "before"}
        new = {"instruction": "after"}
        path = self.target / ".ode/manifest.json"
        path.parent.mkdir()
        command = "/fixture/adapter"
        state = {"schema": 2, "target": {"path": str(self.target), "device": info.st_dev, "inode": info.st_ino},
                 "binding": command, "adapter": "command", "version": "v1",
                 "owned": {resource: installer.stamp(installer.encoded(old), 0o600)},
                 "pending": {resource: installer.stamp(installer.encoded(new), 0o600)}}
        path.write_bytes(installer.encoded(state))
        args = argparse.Namespace(target=str(self.target), update=True, dry_run=False, adapter="command",
                                  adapter_command=command, zo_namespace=None)
        for current, expect_failure in [(old, True), (new, False)]:
            receipt = {key: [] for key in ("failed", "skipped", "conflicted", "installed")}
            with patch.object(installer, "package", return_value=("v2", {}, {resource: new})), patch.object(
                    installer.Adapter, "request", return_value=current) as transport:
                installer.sync(args, receipt)
            transport.assert_called_once_with("get", resource)
            self.assertEqual(bool(receipt["failed"]), expect_failure)
            if expect_failure:
                self.assertEqual(self.manifest(), state)
            else:
                self.assertEqual(self.manifest()["pending"], {})
                self.assertEqual(self.manifest()["version"], "v2")

    def test_zo_preview_and_apply_refuse_before_journaling(self):
        module_spec = importlib.util.spec_from_file_location("ode_zo_adapter", ROOT / "scripts/ode_zo_adapter.py")
        module = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(module)
        self.target.mkdir()
        info = self.target.stat()
        old = {"name": "Builder", "body": "old"}
        new = {**old, "body": "new"}
        key = "persona/builder"
        zo = module.ZoAdapter("fixture", "example")
        path = self.target / ".ode/manifest.json"
        path.parent.mkdir()
        state = {"schema": 2, "target": {"path": str(self.target), "device": info.st_dev, "inode": info.st_ino},
                 "binding": zo.binding, "adapter": "zo", "version": "v1", "pending": {}, "owned": {}}
        for owned, reason in [(False, "unowned"), (True, "cannot replace")]:
            body = old["body"]
            if owned:
                state["owned"][key] = installer.stamp(installer.encoded(old), 0o600)
                body += zo.marker(key)
            path.write_bytes(installer.encoded(state))
            for dry in (True, False):
                args = argparse.Namespace(target=str(self.target), update=True, dry_run=dry, adapter="zo",
                                          adapter_command=None, zo_namespace="example")
                receipt = {k: [] for k in ("failed", "skipped", "conflicted", "installed")}
                with patch.dict(sys.modules, {"ode_zo_adapter": module}), patch.object(
                        module, "ZoAdapter", return_value=zo), patch.object(
                        installer, "package", return_value=("v2", {}, {key: new})), patch.object(
                        zo, "records", return_value=[{"id": "one", "name": "Builder", "prompt": body}]), patch.object(
                        zo, "call", side_effect=AssertionError("unexpected host mutation")):
                    installer.sync(args, receipt)
                self.assertIn(reason, receipt["failed"][0]["error"])
                self.assertEqual(receipt["planned"], [])
                self.assertEqual(path.read_bytes(), installer.encoded(state))


if __name__ == "__main__":
    unittest.main()
