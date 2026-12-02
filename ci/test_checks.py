"""Exercise the production CLI against a disposable Git index."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

GATE = Path(__file__).with_name("check_release.py").resolve()

class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        (self.root / "ci").mkdir()
        self.config = {"owners": {"core": ["ci/ownership.json"]},
                       "reference_exceptions": [], "generic_exceptions": []}

    def put(self, name, content, owned=True):
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_text(content)
        if owned:
            self.config["owners"]["core"].append(name)

    def gate(self, name, passes, message=None):
        (self.root / "ci/ownership.json").write_text(json.dumps(self.config))
        subprocess.run(["git", "-C", self.root, "add", "-A"], check=True)
        out = subprocess.run([sys.executable, GATE, name, "--root", self.root],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0 if passes else 1, out.stdout + out.stderr)
        if message:
            self.assertIn(message, out.stdout)

    def test_new_and_duplicate_file(self):
        self.gate("ownership", True)
        self.put("unmapped", "", owned=False)
        self.gate("ownership", False, "unowned unmapped")
        self.config["owners"]["core"].append("unmapped")
        self.config["owners"]["docs"] = ["unmapped"]
        self.gate("ownership", False, "multiple owners")

    def test_missing_target(self):
        self.put("readme.md", "[Guide](guide.md)")
        self.gate("references", False, "missing guide.md")
        self.put("guide.md", "guide")
        self.gate("references", True)

    def test_command_and_exception_scope(self):
        cmd = "python3 " + "absent.py"
        self.put("readme.md", cmd)
        self.config["reference_exceptions"] = [
            {"target": "absent.py", "sources": ["readme.md"], "reason": "Synthetic external tool"}]
        self.gate("references", True)
        self.put("other.md", cmd)
        self.gate("references", False, "other.md")

    def test_unreviewed_reference_exceptions_fail(self):
        self.put("readme.md", "python3 " + "absent.py")
        item = {"target": "absent.py", "sources": ["readme.md"], "reason": ""}
        self.config["reference_exceptions"] = [item]
        for reason in ["dependency remains unresolved", "the link remains unresolved",
                       "Named workflow input is absent at this path in the baseline release.",
                       "TODO", "review pending", "unknown"]:
            with self.subTest(reason=reason):
                item["reason"] = reason
                self.gate("references", False, "unreviewed exception")
        item["reason"] = "Synthetic external executable name in a disposable reference-gate fixture."
        self.gate("references", True)

    def test_flagged_script_and_unrelated_basename(self):
        self.put("docs/readme.md", "python3 -u " + "./absent.py")
        self.gate("references", False, "missing ./absent.py")
        self.put("docs/absent.py", "")
        self.put("other/guide.md", "")
        self.put("docs/readme.md", "Read `guide.md`", owned=False)
        self.gate("references", False, "missing guide.md")
        self.put("docs/guide.md", "")
        self.gate("references", True)

    def test_generic_leak(self):
        self.put("example.txt", "con_" + "a" * 16)
        self.gate("privacy", False, "id:conversation")
        (self.root / "example.txt").write_text("safe")
        self.gate("privacy", True)

    def test_python_import(self):
        self.put("module.py", "import deliberately_absent_package")
        self.gate("imports", False, "module.py: import failed")
        (self.root / "module.py").write_text("import sys")
        self.gate("imports", True)

    def test_test_module_may_import_its_runner(self):
        self.put("test_runner_dep.py", "import pytest\ndef test_ok(): assert True")
        self.gate("imports", True)
        (self.root / "test_runner_dep.py").write_text("import pytest\nimport deliberately_absent_package")
        self.gate("imports", False, "test_runner_dep.py: import failed")

    def test_typescript_import(self):
        self.put("module.ts", 'import "absent-dependency-for-release-test";')
        self.gate("imports", False, "module.ts: import failed")
        (self.root / "module.ts").write_text("export const value: number = 1;")
        self.gate("imports", True)

    def test_malformed_data(self):
        self.put("broken.json", "{")
        self.gate("formats", False, "broken.json: malformed")

    def test_failed_suite(self):
        self.gate("suites", False, "no test suites")
        self.put("test_sample.py", "import unittest\nclass Case(unittest.TestCase):\n"
                                   "    def test_failure(self): self.fail('expected')")
        self.gate("suites", False, "test suite exit 1")
        (self.root / "test_sample.py").write_text("def test_pytest(): assert False")
        self.gate("suites", False, "test suite exit 1")
        (self.root / "test_sample.py").write_text("assert True")
        self.gate("suites", False, "test suite exit 5")
        (self.root / "test_sample.py").write_text("def test_ok(): assert True")
        self.gate("suites", True)

    def test_history_rewrite(self):
        def git(*args):
            return subprocess.check_output(["git", "-C", self.root, "-c", "user.name=Fixture",
                                            "-c", "user.email=fixture@example.test", *args],
                                           text=True).strip()
        git("commit", "-q", "--allow-empty", "-m", "base")
        before = git("rev-parse", "HEAD")
        git("commit", "-q", "--allow-empty", "-m", "next")
        script = GATE.with_name("check_history.sh")
        after = git("rev-parse", "HEAD")
        self.assertEqual(subprocess.call(["bash", script, before, after], cwd=self.root), 0)
        self.assertNotEqual(subprocess.call(["bash", script, after, before], cwd=self.root), 0)

    def test_offline_install(self):
        self.put("install.sh", "exit 17")
        self.gate("scratch", False, "exit 17")
        (self.root / "install.sh").write_text("exit 0")
        self.gate("scratch", False)
        receipt = {"installed": ["AGENTS.md"], "skipped": [], "conflicted": [], "failed": []}
        (self.root / "install.sh").write_text(
            'mkdir -p "$2"; touch "$2/AGENTS.md"; echo ' + "'" + json.dumps(receipt) + "'")
        self.gate("scratch", False)

    def test_release_payload_and_receipt(self):
        from verify_install import CONTRACTS
        payload = {name: name + "\n" for name in CONTRACTS}
        payload["N5/personas/registry.json"] = "[]"
        payload["N5/scripts/validate_repo.py"] = "assert True"
        entries = {}
        for name, body in payload.items():
            self.put(name, body)
            entries[name] = {"source": name, "sha256": hashlib.sha256(body.encode()).hexdigest(),
                             "mode": 0o644}
        self.put("installer/rules.json", "{}")
        self.put("installer/manifest.json", json.dumps(
            {"schema": 1, "version": "fixture", "files": entries,
             "rules_sha256": hashlib.sha256(b"{}\n").hexdigest()}))
        script = """import json, os, pathlib, shutil, sys
root = pathlib.Path(sys.argv[1])
root.mkdir()
owned = {}
for name, entry in json.loads(pathlib.Path('installer/manifest.json').read_text())['files'].items():
    dest = root / name
    dest.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(entry['source'], dest)
    dest.chmod(entry['mode'])
    owned['file/' + name] = {key: entry[key] for key in ('mode', 'sha256')}
state = dict(schema=2, target=dict(path=str(root), device=root.stat().st_dev, inode=root.stat().st_ino),
             version='fixture', adapter='offline', binding='offline', owned=owned, pending={})
(root / '.ode').mkdir()
(root / '.ode/manifest.json').write_text(json.dumps(state))
receipt = dict(installed=list(owned), verified=owned, conflicted=[], failed=[], planned=[],
               retired=[], skipped=[], dry_run=False, adapter='offline', version='fixture')
"""
        self.put("fixture.py", script + "print(json.dumps(receipt))")
        self.put("install.sh", 'python3 fixture.py "$2"')
        self.gate("scratch", True)
        for change in ("(root / 'CODEX.md').write_text('')", "(root / 'CODEX.md').chmod(0o755)",
                       "receipt['verified'].pop('file/AGENTS.md')",
                       "(root / '.ode/manifest.json').write_text('{}')"):
            (self.root / "fixture.py").write_text(script + change + "\nprint(json.dumps(receipt))")
            self.gate("scratch", False)

if __name__ == "__main__":
    unittest.main()
