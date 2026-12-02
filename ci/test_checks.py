"""Exercise the production CLI against a disposable Git index."""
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

    def test_typescript_import(self):
        self.put("module.ts", 'import "absent-dependency-for-release-test";')
        self.gate("imports", False, "module.ts: import failed")
        (self.root / "module.ts").write_text("export const value: number = 1;")
        self.gate("imports", True)

    def test_malformed_data(self):
        self.put("broken.json", "{")
        self.gate("formats", False, "broken.json: malformed")

    def test_failed_suite(self):
        self.put("test_sample.py", "raise AssertionError('expected')")
        self.gate("suites", False, "test suite exit")
        (self.root / "test_sample.py").write_text("assert True")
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
        self.gate("scratch", True)

if __name__ == "__main__":
    unittest.main()
