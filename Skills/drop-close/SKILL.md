---
name: drop-close
description: Compatibility alias for universal close in Pulse worker mode. Keeps deposit identity and the no-worker-commit boundary.
compatibility: Created for Zo Computer
created: 2026-09-09
last_edited: 2026-09-09
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# Drop Close — compatibility alias

Read and follow `Skills/close/SKILL.md`. Worker behavior is an internal mode of that workflow, not a separate policy.

`python3 Skills/drop-close/scripts/close.py --convo-id con_example --dry-run` delegates to the shared CLI. Explicit dry-run is honored. `--status partial|failed|blocked` is context/deposit status, never permission to finalize incomplete work.

A worker writes its assigned structured deposit with summary, artifacts, decisions, learnings, concerns and concepts exercised. Preserve build slug, drop ID and conversation identity. Do not commit, push, mutate parent build metadata, run build-wide synthesis or finalize the parent. Existing legacy deposit helper is retained for Pulse failure/partial reports with identity and non-overwrite validation; a deposit alone is not a passing version 2 worker-close receipt.
