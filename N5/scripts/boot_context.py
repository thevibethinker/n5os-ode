#!/usr/bin/env python3
"""Emit minimal policy paths for explicit domains; never infer intent or run actions."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "N5" / "config" / "boot_manifest.json"
LOG = logging.getLogger(__name__)
SESSION_REQUIRED_DOMAINS = {"build", "debug", "debugging", "pulse", "close", "drop"}
SESSION_OPTIONAL_DOMAINS = {"research", "writing", "strategy"}


def load_manifest() -> dict:
    """Load and validate configuration before returning any routing result."""
    with MANIFEST.open("r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("kernel"), str):
        raise ValueError("Manifest requires a kernel path")
    for section in ("routers", "domain_aliases"):
        values = manifest.get(section, {})
        if not isinstance(values, dict):
            raise ValueError(f"Manifest {section} must be an object")
        for key, items in values.items():
            if not isinstance(key, str) or not isinstance(items, list) or not items:
                raise ValueError(f"Manifest {section} entries must be nonempty lists")
            if not all(isinstance(item, str) and item for item in items):
                raise ValueError(f"Manifest {section} entries must contain nonempty strings")
    for path in [manifest["kernel"], *(p for items in manifest.get("routers", {}).values() for p in items)]:
        parts = Path(path).parts
        if Path(path).is_absolute() or ".." in parts:
            raise ValueError(f"Manifest paths must be relative to the workspace: {path}")
    return manifest


def unique_paths(paths: Iterable[str]) -> list[str]:
    """Deduplicate while retaining policy load order."""
    return list(dict.fromkeys(paths))


def expand_domains(manifest: dict, domains: list[str]) -> list[str]:
    """Expand the single-level alias contract without guessing intent."""
    aliases = manifest.get("domain_aliases", {})
    expanded: list[str] = []
    for domain in domains:
        expanded.extend(aliases.get(domain, [domain]))
    return unique_paths(expanded)


def session_state_decision(lane: str, blast: str, domains: set[str]) -> str:
    """Preserve the continuity decision contract."""
    if domains & SESSION_REQUIRED_DOMAINS or blast == "large":
        return "required"
    if lane == "commit" and blast == "medium":
        return "optional"
    if domains & SESSION_OPTIONAL_DOMAINS:
        return "optional"
    return "skip"


def existing_files(paths: list[str]) -> tuple[list[str], list[str]]:
    """Reject missing or non-file policy targets."""
    existing: list[str] = []
    missing: list[str] = []
    for path in paths:
        if (ROOT / path).is_file():
            existing.append(path)
        else:
            missing.append(path)
    return existing, missing


def main() -> int:
    """Return success only when every explicit domain and policy path resolves."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", action="append", default=[], help="Explicit domain, repeatable.")
    parser.add_argument("--lane", choices=["explore", "commit"], default="explore")
    parser.add_argument("--blast", choices=["small", "medium", "large"], default="small")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    parser.add_argument("--dry-run", action="store_true", help="Compatibility flag; all runs are read-only.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    try:
        manifest = load_manifest()
    except (OSError, UnicodeError, ValueError) as exc:
        LOG.error("Cannot load boot manifest: %s", exc)
        if args.json:
            print(json.dumps({"error": str(exc), "files": [], "missing": [], "unknown_domains": []}))
        return 1
    requested_domains = args.domain or ["navigation"]
    expanded_domains = expand_domains(manifest, requested_domains)
    routers = manifest.get("routers", {})
    unknown = [domain for domain in expanded_domains if not routers.get(domain)]
    paths = [manifest["kernel"]]
    for domain in expanded_domains:
        paths.extend(routers.get(domain, []))
    existing, missing = existing_files(unique_paths(paths))
    state = session_state_decision(args.lane, args.blast, set(requested_domains + expanded_domains))
    output = {
        "lane": args.lane,
        "blast_radius": args.blast,
        "requested_domains": requested_domains,
        "expanded_domains": expanded_domains,
        "session_state": state,
        "files": existing,
        "missing": missing,
        "unknown_domains": unknown,
    }
    if args.json:
        print(json.dumps(output, indent=2))
    else:
        print(f"lane: {args.lane}\nblast_radius: {args.blast}\nsession_state: {state}")
        for label, items in (("files", existing), ("missing", missing), ("unknown_domains", unknown)):
            if label == "files" or items:
                print(f"{label}:")
                for item in items:
                    print(f"  - {item}")
    if unknown:
        LOG.warning("Unmapped domain(s): %s; select a specific supported domain or inspect local guidance", ", ".join(unknown))
    if missing:
        LOG.warning("Missing policy file(s): %s", ", ".join(missing))
    return 1 if missing or unknown else 0


if __name__ == "__main__":
    sys.exit(main())
