---
created: 2026-10-13
last_edited: 2026-12-02
version: 1.0
provenance: n5os-ode foundation port 2026-12
---

# Pulse Helper Review Protocol (helper-review.v1)

Harness-agnostic. Works for Claude Code (Agent/Task tool), Codex (`spawn_agent`), and models with no helper tool (inline mode). Enforced by `Skills/pulse/scripts/pulse_helpers.py` when Pulse accepts a `complete` deposit.

## Why

The main way to save credits in Pulse is to avoid repair threads: every manual retry is a full `/zo/ask` worker. A fresh reviewer catches defects before handoff for the cost of one in-harness helper. The same pass reports how the work affects Drops that haven't started, so the plan keeps up with what was actually built.

## Limits (worker side)

- At most 3 helpers per Drop (`helper_review.max_helpers` in `Skills/pulse/config/pulse_v2_config.json`; build meta may override).
- Roles: optional read-only explorer, required reviewer, re-reviewer only after fixes.
- Helpers never start helpers, `/zo/ask`, `codex exec`/`claude` CLI sessions or other AI sessions; never send, publish or write outside the workspace; never edit files. The worker applies every fix.
- No helper tool → the worker re-reads the brief and reviews as a separate pass, recording `reviewer_mode: "inline"`. Never claim helper mode falsely.

## Reviewer instructions (pass this file to the reviewer)

You are reviewing one Pulse Drop with fresh eyes. You receive the brief path, the list of touched files, and the briefs of downstream Drops that have not started. Read them; do not edit anything.

1. **Defects.** Check the touched files against the brief's requirements and acceptance criteria. Look for wrong behavior, missing requirements, broken error paths, untested claims, invented limits, placeholders, and changes outside scope. Run read-only checks (tests, linters, `--help`, dry-runs) where useful. Report each defect with severity (`critical`, `high`, `medium`, `low`), file, description and evidence. Don't report style preferences as defects.
2. **Downstream impacts.** For each downstream brief, decide whether this Drop changed something it relies on.
   - `mechanical`: a fact the brief states is now different but the intent is unchanged, e.g. a renamed path, a moved file, a changed function signature or CLI flag, a new config key. Where possible give `find` (an exact substring that appears **once** in that brief) and `replace`; otherwise give a precise description and Pulse appends it as a note.
   - `scope`: the downstream Drop's goal, acceptance criteria, risk, external actions or dependencies need to change, or it may no longer be needed. Pulse pauses that Drop for the owner. Leave `drop_id` empty if the whole remaining plan is affected. A scope impact on a Drop that has already started, or an unknown id, pauses the whole build.
   - If unsure, classify as `scope`.
3. Return your findings to the worker in the JSON shape below.

## Review file schema

Written by the worker to `N5/builds/<slug>/reviews/<drop_id>.json`:

```json
{
  "drop_id": "D1.2",
  "reviewer_mode": "helper",
  "helpers_used": 2,
  "helper_tool": "spawn_agent",
  "verdict": "fixed",
  "defects": [
    {"severity": "high", "file": "path", "description": "...", "evidence": "...", "status": "fixed"}
  ],
  "downstream_impacts": [
    {"drop_id": "D2.1", "kind": "mechanical", "description": "Preview flag renamed to --dry-run",
     "find": "--preview", "replace": "--dry-run"},
    {"drop_id": "D2.2", "kind": "scope", "description": "API returns paged results; D2.2 must handle paging"}
  ],
  "re_reviewed": true
}
```

- `verdict`: `pass` (no defects), `fixed` (all blocking defects fixed), `issues_remaining` (only medium/low open).
- Defect `status`: `fixed` or `open`. Any open `critical`/`high` defect makes the gate fail; deposit `partial` or `blocked` instead.

Then run, after the last edit and before writing the deposit:

```bash
python3 Skills/pulse/scripts/pulse_helpers.py stamp <slug> <drop_id> --files <comma-separated files_touched>
python3 Skills/pulse/scripts/pulse_helpers.py check <slug> <drop_id> --files <same list>
```

## What Pulse does with it

| Step | Behavior |
|---|---|
| Gate | Rejects `complete` unless the review file exists, is well formed, stays within the helper limit, has no open critical/high defect, covers every `files_touched` entry, and those files' hashes still match the stamp. Failure reason starts `validation: review gate:`. |
| Mechanical amendment | Applied to briefs of Drops still `pending`: exact unique find/replace, otherwise an appended "Plan Amendments from Prior Drops" note. Original brief backed up under `amendments/backups/`. |
| Scope impact | Sets `plan_hold` on the target Drop (or the build). It won't spawn until released. |
| Summary | Optional: one Telegram message to the owner per source Drop that changed the plan, sent only when `helper_review.notify` is true (default false; `PULSE_DISABLE_NOTIFY=1` also disables it). Delivery failure never fails the tick. |
| Log | `amendments/LOG.jsonl`; idempotent per review content. |

Release a hold:

```bash
python3 Skills/pulse/scripts/pulse_helpers.py release <slug> [<drop_id>] --actor owner --reason "..." [--dry-run]
```

## Known limits

- The stamp proves no file changed after the review was recorded. It cannot prove the reviewer saw the final version; the protocol requires a re-review after fixes, and that part relies on the worker following instructions.
- Inline review is weaker than a fresh helper; summaries say which mode was used.
- Drops spawned before this protocol (no `review_protocol` in meta) are not gated.
- Already-started or launcher-generated (`ready`) Drops are never amended; their impacts are reported as "Not applied".
