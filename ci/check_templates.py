"""Check canonical registered identity locations without writing a rendered tree."""
import json
from pathlib import Path
import sys


def check(root: Path) -> None:
    sys.path.insert(0, str(root / "scripts"))
    import ode_install as io
    import ode_profiles as profiles
    example = {"schema_version": 1, "kind": "personal", "owner": {"name": "Mira Vale", "handle": "miravale"}, "timezone": "UTC"}
    with io.open_tree(root) as tree:
        version, files, objects = io.package(tree)
        profiles.render(version, files, objects, tree, example)
        registry = io.decode(tree.read("installer/templates.json"))
    declared = {key[5:] for key in registry["entries"] if key.startswith("file/")}
    technical = {"scripts/ode_profiles.py", "ci/check_templates.py", "ci/verify_install.py", "installer/templates.json",
                 "tests/test_foundation.py", "tests/test_profiles.py"}
    for path in root.rglob("*"):
        if not path.is_file() or ".git" in path.parts or path.suffix not in {".md", ".py", ".json", ".yaml", ".yml", ".sh"}:
            continue
        relative = str(path.relative_to(root))
        text = path.read_text(errors="replace")
        if "{{ode" in text and relative not in declared | technical:
            raise ValueError("profile syntax outside a registered or reviewed technical location: " + relative)
        if relative in technical:
            allowed = set(profiles.SLOTS)
            if relative in {"tests/test_profiles.py", "ci/check_templates.py"}:
                allowed.add("{{ode.secret}}")
            if set(profiles.TOKEN.findall(text)) - allowed:
                raise ValueError("unknown technical profile slot: " + relative)


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
