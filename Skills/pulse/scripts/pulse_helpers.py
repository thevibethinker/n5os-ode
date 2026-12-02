#!/usr/bin/env python3
"""Pulse in-worker helper protocol: independent review gate and plan reconciliation.

A Pulse worker may start a small number of harness-native helpers (Claude Code
Agent/Task, Codex spawn_agent, or an equivalent).  One reviewer helper is
required per completed Drop.  The reviewer reports defects and the effects of
the Drop on not-yet-started Drops.  Pulse then:

1. refuses a ``complete`` deposit unless the review file is well formed, covers
   every touched file, matches those files' current hashes, and has no open
   critical/high defect;
2. applies *mechanical* plan amendments to briefs of Drops still ``pending``;
3. holds Drops affected by *scope* changes until the owner releases them;
4. optionally sends the owner one Telegram summary per source Drop that changed
   the plan (off unless ``helper_review.notify`` is true).

Models without a helper tool perform the review inline and record
``reviewer_mode: inline``; the gate accepts that and the summary flags it.

CLI (used by workers before depositing, and by operators):
    pulse_helpers.py stamp  <slug> <drop_id> --files a,b   # record file hashes in the review
    pulse_helpers.py check  <slug> <drop_id>               # run the deposit gate locally
    pulse_helpers.py release <slug> [<drop_id>] --actor owner --reason "..."
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

PROTOCOL_VERSION = "helper-review.v1"
DEFAULT_MAX_HELPERS = 3
BLOCKING_SEVERITIES = ("critical", "high")
VALID_SEVERITIES = ("critical", "high", "medium", "low")
VALID_MODES = ("helper", "inline")
VALID_VERDICTS = ("pass", "fixed", "issues_remaining")
TELEGRAM_CONFIRMATION = "Telegram message sent successfully"

log = logging.getLogger("pulse_helpers")

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _workspace() -> Path:
    from pulse_common import WORKSPACE
    return Path(WORKSPACE)


def helper_policy(meta: Optional[dict] = None) -> dict:
    """Return the effective helper policy: config defaults overlaid by build meta."""
    try:
        from pulse_common import load_config
        cfg = dict(load_config().get("helper_review") or {})
    except Exception as exc:  # config is optional; defaults are safe
        log.warning("helper_review config unavailable: %s", exc)
        cfg = {}
    override = (meta or {}).get("helper_review")
    if isinstance(override, dict):
        cfg.update(override)
    elif override in (False, "off"):
        cfg["enabled"] = False
    return {
        "enabled": bool(cfg.get("enabled", True)),
        "max_helpers": int(cfg.get("max_helpers", DEFAULT_MAX_HELPERS)),
        "notify": bool(cfg.get("notify", False)),
    }


def review_path(build_dir: Path, drop_id: str) -> Path:
    return Path(build_dir) / "reviews" / f"{drop_id}.json"


def pending_downstream(meta: dict, drop_id: str) -> list[str]:
    """Drops that have not started and could therefore be amended."""
    drops = meta.get("drops") or {}
    if not isinstance(drops, dict):
        return []
    return sorted(d for d, info in drops.items()
                  if d != drop_id and isinstance(info, dict) and info.get("status") == "pending")


def render_protocol(slug: str, drop_id: str, build_dir: Path, meta: dict,
                    brief_paths: dict[str, str]) -> str:
    """Worker-facing instructions. Harness-agnostic by design."""
    policy = helper_policy(meta)
    rpath = review_path(build_dir, drop_id)
    downstream = pending_downstream(meta, drop_id)
    if downstream:
        ds_lines = "\n".join(f"  - {d}: {brief_paths.get(d, '(brief not found)')}" for d in downstream)
    else:
        ds_lines = "  - (none — skip downstream analysis and use an empty downstream_impacts list)"
    return f"""**HELPERS AND INDEPENDENT REVIEW (required before a `complete` deposit — {PROTOCOL_VERSION}):**
You may start at most {policy['max_helpers']} helpers for this Drop, using your harness's native helper tool
(Claude Code: Agent/Task; Codex: spawn_agent; otherwise the equivalent). Roles:
- Explorer (optional, read-only): investigate the codebase and return a short summary.
- Reviewer (required): a fresh helper that has NOT seen your reasoning. Give it only: the brief path, the
  list of files you touched, the downstream brief paths below, and
  `Skills/pulse/references/helper-review-protocol.md`. It reads; it does not edit.
- Re-reviewer (only if the first review found defects you then fixed).
Helpers must not start helpers, `/zo/ask` calls, `codex exec`/`claude` CLI sessions, or any other AI session,
and must not send, publish, or write outside this workspace. You apply every fix yourself.
If your harness has no helper tool, do the review yourself as a separate pass after re-reading the brief,
and record `"reviewer_mode": "inline"`. Never claim helper mode you did not use.

Downstream Drops not yet started (the reviewer judges how your work affects them):
{ds_lines}

Review file: {rpath}  (schema in the protocol reference). After the final fix and before the deposit run:
```
python3 Skills/pulse/scripts/pulse_helpers.py stamp {slug} {drop_id} --files <comma-separated files_touched>
python3 Skills/pulse/scripts/pulse_helpers.py check {slug} {drop_id} --files <same list>
```
Do not edit touched files after `stamp`; the gate rejects hash mismatches. Open critical/high defects mean
your deposit status must be `partial` or `blocked`, not `complete`.
Mechanical downstream impacts (renamed paths, changed signatures, new file locations) are applied to the
pending briefs automatically; scope impacts pause the affected Drops for the owner. Classify honestly.
"""


def _sha256(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve(rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else _workspace() / p


def _rel(path_str: str) -> str:
    p = Path(path_str)
    try:
        return str(p.resolve().relative_to(_workspace().resolve())) if p.is_absolute() else str(p)
    except ValueError:
        return str(p)


def stamp_review(build_dir: Path, drop_id: str, files: list[str]) -> dict:
    """Record current hashes of the touched files in the review file."""
    path = review_path(build_dir, drop_id)
    if not path.exists():
        raise FileNotFoundError(f"Review file missing: {path}")
    review = json.loads(path.read_text())
    stamped = []
    for f in files:
        f = f.strip()
        if not f:
            continue
        stamped.append({"path": _rel(f), "sha256": _sha256(_resolve(f))})
    review["reviewed_files"] = stamped
    review["stamped_at"] = _now()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(review, indent=2))
    tmp.replace(path)
    return review


def validate_review(build_dir: Path, drop_id: str, deposit: dict,
                    policy: Optional[dict] = None) -> tuple[bool, str, Optional[dict]]:
    """Deterministic deposit gate. Returns (ok, reason, review)."""
    policy = policy or helper_policy()
    path = review_path(build_dir, drop_id)
    if not path.exists():
        return False, f"review file missing at {path}", None
    try:
        review = json.loads(path.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        return False, f"review file unreadable: {exc}", None
    if not isinstance(review, dict):
        return False, "review file is not a JSON object", None
    if review.get("drop_id") != drop_id:
        return False, f"review drop_id {review.get('drop_id')!r} != {drop_id!r}", review
    mode = review.get("reviewer_mode")
    if mode not in VALID_MODES:
        return False, f"reviewer_mode must be one of {VALID_MODES}", review
    try:
        used = int(review.get("helpers_used", 0))
    except (TypeError, ValueError):
        return False, "helpers_used must be an integer", review
    if used > policy["max_helpers"]:
        return False, f"helpers_used {used} exceeds limit {policy['max_helpers']}", review
    if mode == "helper" and used < 1:
        return False, "reviewer_mode 'helper' requires helpers_used >= 1", review
    if review.get("verdict") not in VALID_VERDICTS:
        return False, f"verdict must be one of {VALID_VERDICTS}", review

    defects = review.get("defects", [])
    impacts = review.get("downstream_impacts", [])
    if not isinstance(defects, list) or not isinstance(impacts, list):
        return False, "defects and downstream_impacts must be lists", review
    for d in defects:
        if not isinstance(d, dict) or d.get("severity") not in VALID_SEVERITIES:
            return False, "each defect needs a valid severity", review
        if d.get("status") not in ("fixed", "open"):
            return False, "each defect needs status 'fixed' or 'open'", review
    open_blocking = [d for d in defects if d["status"] == "open" and d["severity"] in BLOCKING_SEVERITIES]
    if open_blocking:
        return False, f"{len(open_blocking)} open critical/high defect(s)", review
    for i in impacts:
        if not isinstance(i, dict) or i.get("kind") not in ("mechanical", "scope"):
            return False, "each downstream impact needs kind 'mechanical' or 'scope'", review
        if not str(i.get("description", "")).strip():
            return False, "each downstream impact needs a description", review

    reviewed = {r.get("path"): r.get("sha256") for r in review.get("reviewed_files", []) if isinstance(r, dict)}
    touched = [_rel(f) for f in (deposit.get("files_touched") or []) if isinstance(f, str) and f.strip()]
    if touched and not reviewed:
        return False, "review not stamped (run pulse_helpers.py stamp)", review
    missing = [f for f in touched if f not in reviewed]
    if missing:
        return False, f"review does not cover touched file(s): {', '.join(missing[:5])}", review
    changed = [f for f in touched if reviewed.get(f) != _sha256(_resolve(f))]
    if changed:
        return False, f"file(s) changed after review stamp: {', '.join(changed[:5])}", review
    return True, "ok", review


def _review_digest(review: dict) -> str:
    return hashlib.sha256(json.dumps(review, sort_keys=True).encode()).hexdigest()[:16]


def apply_amendments(build_dir: Path, meta: dict, source_drop: str, review: dict,
                     find_brief) -> dict:
    """Apply mechanical amendments and scope holds. Mutates meta. Idempotent per review."""
    build_dir = Path(build_dir)
    digest = _review_digest(review)
    ledger = meta.setdefault("plan_amendments", {})
    if ledger.get(source_drop, {}).get("review_digest") == digest:
        return {"source_drop": source_drop, "already_applied": True, "applied": [], "noted": [],
                "held": [], "skipped": []}

    drops = meta.get("drops") or {}
    result: dict[str, Any] = {"source_drop": source_drop, "reviewer_mode": review.get("reviewer_mode"),
                              "defects_fixed": sum(1 for d in review.get("defects", []) if d.get("status") == "fixed"),
                              "applied": [], "noted": [], "held": [], "skipped": []}
    log_path = build_dir / "amendments" / "LOG.jsonl"
    backups = build_dir / "amendments" / "backups"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    for impact in review.get("downstream_impacts", []):
        target = impact.get("drop_id")
        desc = str(impact.get("description", "")).strip()
        entry = {"target": target, "description": desc}
        if impact.get("kind") == "scope":
            hold = {"source_drop": source_drop, "description": desc, "held_at": _now()}
            if target and target in drops and drops[target].get("status") == "pending":
                drops[target]["plan_hold"] = hold
                result["held"].append(entry)
            else:
                # No pending Drop to pause (unnamed, unknown, or already started): pause the build.
                meta["plan_hold"] = {**hold, "description": f"{target + ': ' if target else ''}{desc}"}
                result["held"].append({**entry, "target": "(whole build)"})
            continue

        if not target or target not in drops or drops[target].get("status") != "pending":
            result["skipped"].append({**entry, "reason": "target missing or already started"})
            continue
        try:
            brief = Path(find_brief(target))
        except FileNotFoundError:
            result["skipped"].append({**entry, "reason": "target brief not found"})
            continue
        text = brief.read_text()
        backups.mkdir(parents=True, exist_ok=True)
        backup = backups / f"{target}.{stamp}.{source_drop}.md"
        if not backup.exists():
            backup.write_text(text)
        find, replace = impact.get("find"), impact.get("replace")
        if isinstance(find, str) and find and isinstance(replace, str) and text.count(find) == 1:
            new_text = text.replace(find, replace, 1)
            result["applied"].append(entry)
        else:
            header = "## Plan Amendments from Prior Drops"
            note = f"- **From {source_drop} (mechanical):** {desc}\n"
            if header in text:
                new_text = text.rstrip("\n") + "\n" + note
            else:
                new_text = text.rstrip("\n") + f"\n\n{header}\n\n{note}"
            result["noted"].append(entry)
        tmp = brief.with_suffix(".md.tmp")
        tmp.write_text(new_text)
        tmp.replace(brief)

    if any(result[k] for k in ("applied", "noted", "held", "skipped")):
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a") as f:
            f.write(json.dumps({"at": _now(), "review_digest": digest, **result}) + "\n")
    ledger[source_drop] = {"review_digest": digest, "at": _now(),
                           "counts": {k: len(result[k]) for k in ("applied", "noted", "held", "skipped")}}
    return result


def summary_text(slug: str, result: dict) -> Optional[str]:
    """Telegram summary; None when the Drop changed nothing downstream."""
    if result.get("already_applied") or not any(result.get(k) for k in ("applied", "noted", "held", "skipped")):
        return None
    lines = [f"Pulse {slug}: {result['source_drop']} finished and updated the plan."]
    mode = result.get("reviewer_mode")
    lines.append(f"Review: {'independent helper' if mode == 'helper' else 'inline (no helper tool)'}; "
                 f"{result.get('defects_fixed', 0)} defect(s) fixed before handoff.")
    for label, key in (("Applied", "applied"), ("Added as note", "noted")):
        for e in result.get(key, []):
            lines.append(f"• {label} → {e['target']}: {e['description']}")
    for e in result.get("held", []):
        lines.append(f"• PAUSED for you → {e['target']}: {e['description']}")
    for e in result.get("skipped", []):
        lines.append(f"• Not applied → {e.get('target') or '?'}: {e['description']} ({e['reason']})")
    if result.get("held"):
        lines.append(f"Release with: python3 Skills/pulse/scripts/pulse_helpers.py release {slug} <drop_id> --actor owner --reason \"...\"")
    lines.append(f"Log: N5/builds/{slug}/amendments/LOG.jsonl")
    return "\n".join(lines)


def send_telegram(message: str) -> None:
    """Send to the owner via Zo's send_telegram_message tool; raise unless delivery is confirmed.

    No recipient is named; the tool documents that an empty recipient delivers to the account's
    own connected Telegram. Unverified against a live account in this distribution."""
    import requests
    token = (os.environ.get("ZO_CLIENT_IDENTITY_TOKEN") or "").strip()
    if not token:
        raise RuntimeError("ZO_CLIENT_IDENTITY_TOKEN not set")
    response = requests.post(
        "https://api.zo.computer/mcp",
        headers={"Authorization": token if token.startswith("Bearer ") else f"Bearer {token}",
                 "content-type": "application/json", "accept": "application/json"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
              "params": {"name": "send_telegram_message",
                         "arguments": {"message": message}}},
        timeout=20,
    )
    if response.status_code != 200:
        raise RuntimeError(f"http_{response.status_code}")
    result = (response.json() or {}).get("result") or {}
    content = result.get("content") or []
    if result.get("isError") or not content or content[0].get("text") != TELEGRAM_CONFIRMATION:
        raise RuntimeError("unverified_delivery")


def notify(slug: str, meta: dict, result: dict, sender=send_telegram) -> Optional[dict]:
    """Send the summary once per source Drop. Delivery failure never fails the tick."""
    message = summary_text(slug, result)
    if not message:
        return None
    entry = meta.setdefault("plan_amendments", {}).setdefault(result["source_drop"], {})
    if entry.get("notified") == "sent":
        return None
    if not helper_policy(meta)["notify"] or os.environ.get("PULSE_DISABLE_NOTIFY") == "1":
        entry["notified"] = "disabled"
        return {"status": "disabled"}
    try:
        sender(message)
        entry["notified"] = "sent"
        entry["notified_at"] = _now()
        return {"status": "sent"}
    except Exception as exc:
        entry["notified"] = "failed"
        entry["notify_error"] = str(exc)[:200]
        log.warning("plan summary delivery failed: %s", exc)
        return {"status": "failed", "error": str(exc)[:200]}


def release_hold(meta: dict, drop_id: Optional[str], actor: str, reason: str) -> list[str]:
    """Clear a scope hold. Mutates meta; returns what was released."""
    released = []
    record = {"released_by": actor, "reason": reason, "released_at": _now()}
    if drop_id:
        info = (meta.get("drops") or {}).get(drop_id)
        if not info or not info.get("plan_hold"):
            raise ValueError(f"{drop_id} has no plan hold")
        info.setdefault("plan_hold_history", []).append({**info.pop("plan_hold"), **record})
        released.append(drop_id)
    else:
        if not meta.get("plan_hold"):
            raise ValueError("build has no plan hold")
        meta.setdefault("plan_hold_history", []).append({**meta.pop("plan_hold"), **record})
        released.append("(whole build)")
    return released


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(description="Pulse helper review protocol")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stamp"); s.add_argument("slug"); s.add_argument("drop_id")
    s.add_argument("--files", required=True, help="comma-separated workspace-relative files_touched")
    c = sub.add_parser("check"); c.add_argument("slug"); c.add_argument("drop_id")
    c.add_argument("--files", help="override files_touched (default: from deposit if present)")
    r = sub.add_parser("release"); r.add_argument("slug"); r.add_argument("drop_id", nargs="?")
    r.add_argument("--actor", required=True); r.add_argument("--reason", required=True)
    r.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)

    from pulse_common import PATHS
    build_dir = Path(PATHS.build(args.slug))
    if not build_dir.exists():
        print(f"Build not found: {build_dir}", file=sys.stderr)
        return 2

    if args.cmd == "stamp":
        try:
            review = stamp_review(build_dir, args.drop_id, args.files.split(","))
        except (FileNotFoundError, json.JSONDecodeError) as exc:
            print(f"stamp failed: {exc}", file=sys.stderr)
            return 1
        missing = [r["path"] for r in review["reviewed_files"] if r["sha256"] is None]
        print(f"Stamped {len(review['reviewed_files'])} file(s) in {review_path(build_dir, args.drop_id)}")
        if missing:
            print(f"Note: not present on disk (recorded as deleted): {', '.join(missing)}")
        return 0

    if args.cmd == "check":
        deposit: dict = {}
        dep_path = build_dir / "deposits" / f"{args.drop_id}.json"
        if args.files is not None:
            deposit["files_touched"] = [f for f in args.files.split(",") if f.strip()]
        elif dep_path.exists():
            deposit = json.loads(dep_path.read_text())
        else:
            review_file = review_path(build_dir, args.drop_id)
            if review_file.exists():
                deposit["files_touched"] = [r.get("path") for r in json.loads(review_file.read_text()).get("reviewed_files", [])]
        meta = json.loads((build_dir / "meta.json").read_text()) if (build_dir / "meta.json").exists() else {}
        ok, reason, _ = validate_review(build_dir, args.drop_id, deposit, helper_policy(meta))
        print(("PASS: " if ok else "FAIL: ") + reason)
        return 0 if ok else 1

    meta_path = build_dir / "meta.json"
    sys.path.insert(0, str(_SCRIPTS))
    from pulse import locked_meta
    if args.dry_run:
        meta = json.loads(meta_path.read_text())
        target = args.drop_id or "(whole build)"
        held = (meta.get("drops", {}).get(args.drop_id, {}) if args.drop_id else meta).get("plan_hold")
        print(f"[dry-run] would release {target}: {held}")
        return 0 if held else 1
    with locked_meta(args.slug) as meta:
        try:
            released = release_hold(meta, args.drop_id, args.actor, args.reason)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    print(f"Released: {', '.join(released)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
