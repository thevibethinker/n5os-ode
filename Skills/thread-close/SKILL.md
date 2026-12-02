---
name: thread-close
description: Compatibility alias for universal close in ordinary conversation mode. Use close as the single workflow.
compatibility: Created for Zo Computer
created: 2026-09-09
last_edited: 2026-09-09
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# Thread Close — compatibility alias

Read and follow `Skills/close/SKILL.md`. This alias owns no separate workflow or policy.

`python3 Skills/thread-close/scripts/close.py --convo-id con_example --dry-run` delegates to the same shared CLI with thread identity validation. The historical router path also delegates to universal close.

Preserve ordinary title, summary, artifact dispositions and versioned checklist. Local session-scoped commits are authorized by close; push still needs separate authorization. Active builds are not finalized by conversation closure. Legacy `core.write_thread_close_output` writes summary artifacts only and is not evidence of a complete close.
