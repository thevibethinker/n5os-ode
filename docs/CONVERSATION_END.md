---
created: 2025-10-15
last_edited: 2026-12-02
version: 3.0
provenance: n5os-ode foundation port 2026-12
---
# Conversation End

N5OS closes work through one skill, `Skills/close/SKILL.md`, with three modes:

| Mode | Detected from | What it does |
|---|---|---|
| Thread | Ordinary conversation | Reconciles notes and records, composes the title, commits validated session-owned files locally |
| Drop | `drop_id` or `worker_id` in session state | Writes the worker's deposit; never commits or changes the parent build |
| Build | `build_slug` in session state, or `--slug` | Requires the orchestrator, completed deposits and finalization; commits the build's validated files |

## How it runs

1. **Capture scope** before editing: `python3 Skills/close/scripts/router.py --convo-id <id> --capture <paths> --scope <scope.json> --apply`. Only files captured before they changed are eligible for the automatic commit.
2. **Write one manifest** describing the title, summary, every artifact and the seven reconciliation domains (session, project, builds, tasks, knowledge, content library, CRM). Field reference: `Skills/close/references/implementation.md`.
3. **Preview, then apply**: the same router with `--manifest <manifest.json> --dry-run`, then `--apply`.
4. **Check**: `python3 N5/scripts/close_contract_check.py --checklist <request>/close-checklist.json --json`. Only a passing version 2 result is a complete close.

The library lives in `N5/lib/close/` (`N5/lib/close/cli.py` is the entry point; `N5/lib/close/engine.py` executes the manifest; `N5/lib/close/git_ops.py` makes the local commit and the optional, separately approved push). Tests live in `N5/lib/tests/`. `thread-close`, `drop-close` and `build-close` remain as compatibility aliases for older callers.

Titles follow `N5/prefs/operations/thread-titling.md`.
