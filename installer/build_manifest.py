"""Refresh the release manifest from tracked public payload files in this checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DIRS = {"Documents", "N5", "Skills", "Personal", "Prompts", "Knowledge", "Records",
        "Lists", "docs", "scripts"}
PLUMBING = {"scripts/ode_install.py", "scripts/ode_zo_adapter.py", "scripts/ode_profiles.py", "scripts/ode_layers.py"}
ROOT_FILES = {"AGENTS.md", "CLAUDE.md", "CODEX.md", "POLICY.md", "WORKSPACE_MAP.md", "SOUL.md",
              "BOOTLOADER.prompt.md", "PERSONALIZE.prompt.md", "WALKTHROUGH.prompt.md",
              "README.md", "CHANGELOG.md", "LICENSE", ".gitignore"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    files = {}
    index = subprocess.check_output(["git", "ls-files", "--stage", "-z"], cwd=ROOT)
    for row in index.decode().split("\0"):
        if not row:
            continue
        metadata, name = row.split("\t", 1)
        if name in PLUMBING or (name not in ROOT_FILES and name.split("/")[0] not in DIRS):
            continue
        mode, _, stage = metadata.split()
        path = ROOT / name
        if stage != "0" or mode not in {"100644", "100755"} or path.resolve() != path:
            raise ValueError(f"unsupported release entry {name}")
        item = {"mode": int(mode[-3:], 8), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "source": name}
        files[name] = item
        if name.startswith("N5/templates/configs/") and name.endswith(".template"):
            dest = "N5/config/" + path.name.removesuffix(".template")
            if dest in files:
                raise ValueError(f"config collision at {dest}")
            files[dest] = item
    rules = json.loads((ROOT / "installer/rules.json").read_text())
    data = (json.dumps(rules, sort_keys=True, separators=(",", ":")) + "\n").encode()
    manifest = {"schema": 1, "version": args.version, "files": files,
                "rules_sha256": hashlib.sha256(data).hexdigest(),
                "templates_sha256": hashlib.sha256((ROOT / "installer/templates.json").read_bytes()).hexdigest(),
                "company_contract_sha256": hashlib.sha256((ROOT / "installer/company_contract.md").read_bytes()).hexdigest()}
    (ROOT / "installer/manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
