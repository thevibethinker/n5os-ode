---
created: 2026-12-02
last_edited: 2026-12-02
version: 2.0
provenance: ode-core generic reference repair
---
# Digest creation

Define the audience, source accounts, date range/timezone, exclusions, output
format, cadence and delivery destination before implementation. Inspect existing
skills and jobs first. Use `N5/prefs/operations/planning_prompt.md` for substantial
work and `N5/prefs/principles/principles_index.yaml` for engineering principles.

Separate capture, deterministic filtering and bookkeeping from semantic work.
Batch compatible inputs and skip empty or unchanged runs. Preserve raw inputs,
source provenance, coverage limits and replayable receipts. New mutating tools
need dry-run, meaningful exit codes and normal, empty, malformed, permission and
retry/error checks. Do not retry uncertain external effects automatically.

Read `N5/prefs/rule-details/economy.md` before any background design or execution.
No AI session is implied by a mechanical schedule. Scripted model work uses the
shared `N5/lib/zo_ask.py` admission controls and the configured model route.

Prepare a local sample output and test it against agreed acceptance criteria.
Record what was checked, failed or left unverified. Use actual supported tool
schemas for scheduling; this document does not ship a digest generator, command
registry or example schedule. Do not create a second job for delivery when the
approved workflow can do both in one run.

Scheduling and delivery require explicit target/account/destination authority
under `N5/prefs/operations/external-action-routing.md` and
`N5/prefs/operations/scheduled-task-protocol.md`. Verify the actual next run and
delivery receipt when authorized. Never infer send permission from permission
to generate a local digest. Keep private sources out of public outputs.

Document the installed script, configuration, schedule identifier, destination,
provenance and test limits in its project. Close through `Skills/close/SKILL.md`.
