"""Release checks for the ported foundation: boot routing, startup budgets and owner slots."""
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_SLOTS = {"{{ode.owner.name}}", "{{ode.owner.handle}}", "{{ode.timezone}}", "{{ode.kind}}"}
SLOT = re.compile(r"\{\{\s*ode\.[^}]*\}\}")


def tracked():
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True)
    if out.returncode == 0 and out.stdout:
        return [p for p in out.stdout.decode().split("\0") if p]
    return [str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts]


class BootRoutingTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((ROOT / "N5/config/boot_manifest.json").read_text())

    def test_every_route_names_an_existing_file(self):
        paths = [self.manifest["kernel"]]
        for domain, items in self.manifest["routers"].items():
            paths.extend(items)
        for path in paths:
            self.assertTrue((ROOT / path).is_file(), path)

    def test_aliases_point_at_routers(self):
        for alias, targets in self.manifest["domain_aliases"].items():
            for target in targets:
                self.assertIn(target, self.manifest["routers"], alias)

    def test_router_resolves_every_domain(self):
        domains = [*self.manifest["routers"], *self.manifest["domain_aliases"]]
        for domain in domains:
            result = subprocess.run([sys.executable, str(ROOT / "N5/scripts/boot_context.py"),
                                     "--domain", domain, "--json"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, domain + result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["missing"], [], domain)
            for path in report["files"]:
                self.assertTrue((ROOT / path).is_file(), path)

    def test_unknown_domain_fails(self):
        result = subprocess.run([sys.executable, str(ROOT / "N5/scripts/boot_context.py"),
                                 "--domain", "personal", "--json"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["unknown_domains"], ["personal"])


class StartupCoherenceTests(unittest.TestCase):
    def test_startup_check_passes(self):
        result = subprocess.run([sys.executable, str(ROOT / "N5/scripts/startup_coherence_check.py")],
                                capture_output=True, text=True)
        report = json.loads(result.stdout)
        self.assertEqual(report["problems"], [])
        self.assertEqual(result.returncode, 0)


class OwnerSlotTests(unittest.TestCase):
    def test_only_declared_slots_appear(self):
        for name in tracked():
            path = ROOT / name
            if path.suffix not in {".md", ".json", ".yaml", ".yml", ".txt"} or name.startswith(("tests/", "ci/")):
                continue
            for token in SLOT.findall(path.read_text(errors="replace")):
                self.assertIn(token, ALLOWED_SLOTS, f"{name}: {token}")


if __name__ == "__main__":
    unittest.main()
