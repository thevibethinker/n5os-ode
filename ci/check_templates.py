"""Check canonical registered identity locations without writing a rendered tree."""
import json
import hashlib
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
    technical = json.loads((root / "ci/template_technical_locations.json").read_text())
    io.require(type(technical) is dict and set(technical) == {"schema", "locations"}
               and type(technical["schema"]) is int and technical["schema"] == 1
               and type(technical["locations"]) is list, "invalid technical template declarations")
    expected = {}
    for item in technical["locations"]:
        io.require(type(item) is dict and set(item) == {"file", "line", "context_sha256"},
                   "invalid technical template location")
        key = (io.relative(item["file"]), item["line"])
        io.require(type(key[1]) is int and key[1] > 0 and key not in expected
                   and type(item["context_sha256"]) is str and io.HASH.fullmatch(item["context_sha256"]),
                   "invalid or duplicate technical template location")
        expected[key] = item["context_sha256"]
    observed = {}
    for path in root.rglob("*"):
        if not path.is_file() or ".git" in path.parts or path.suffix not in {".md", ".py", ".json", ".yaml", ".yml", ".sh"}:
            continue
        relative = str(path.relative_to(root))
        if relative in declared:
            continue
        lines = path.read_text(errors="replace").splitlines(keepends=True)
        for index, line in enumerate(lines):
            if "{{ode" in line:
                key = (relative, index + 1)
                context = "".join(lines[max(0, index - 2):index + 3]).encode()
                observed[key] = hashlib.sha256(context).hexdigest()
    io.require(observed == expected, "technical template locations changed or undeclared syntax appeared")


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
