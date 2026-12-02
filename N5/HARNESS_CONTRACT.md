---
created: 2026-04-23
last_edited: 2026-12-02
version: 1.2
provenance: n5os-ode foundation port 2026-12
---
# N5 Harness Contract

This file is the shared operating contract for Zo, Claude Code, and Codex.

Use it as the cross-harness source of truth for how to work inside this workspace.

## Design Goal
Preserve capability. Reduce always-on context.

The system should keep the same operational quality while loading only the guidance relevant to the current lane.

## Shared Load Order

Follow the boot path in `AGENTS.md` and `N5/prefs/system/boot-kernel.md`. Load this cross-harness contract for builds, closes, or harness changes, not every ordinary conversation. Reuse already-loaded guidance.

## Lane Model
Declare the current lane before substantive work:
- `explore` — ideation, optioning, ambiguous research, lightweight reasoning
- `commit` — implementation, file mutation, deployment, close claims, irreversible changes

Also declare blast radius:
- `small` — 3 files or fewer, reversible, low coupling
- `medium` — 4-10 files, cross-module effects
- `large` — more than 10 files or higher rollback cost

## Shared Defaults

Apply `AGENTS.md` for safety, placement, progress and execution precedence. Shared multi-file code changes require dependency review; rule redistribution follows `N5/prefs/system/rule-governance.md`.

## Required Invariants

Safety, honesty and placement are governed by `AGENTS.md` and local `POLICY.md`. The additional cross-harness guarantees follow.

### Build and close invariants
- Preserve Pulse and close contract checks
- Do not bypass build/close invariants just because docs are being slimmed
- Use the appropriate skill/protocol when entering build, close, or drop workflows
- Run Maintainer checkpoints after plan/init, after meaningful build waves, and during close/finalization when the worktree has materially changed

## When to Load Specialized Guidance

### Build / orchestration
Load `Skills/pulse/SKILL.md`

### Cleanup / git / commit hygiene
Load `Documents/System/Maintainer-Playbook.md`. For cleanup, moves or deletion commits, also load `N5/prefs/system/preservation-policy.md`.

### Repeated bugs / second-principles debugging
Load `Skills/systematic-debugging/SKILL.md`

### Debug logging
If `DEBUG_LOG.jsonl` exists, load `N5/prefs/operations/debug-logging-auto-behavior.md`

### Sites / web apps
Load local site docs and staging conventions under `Sites/`

### Research
Work under `Research/`; apply the Researcher persona methodology (`N5/personas/researcher.md`)

### Scheduled agents
Load `N5/prefs/operations/scheduled-task-protocol.md` before creating, reactivating, deleting or significantly editing a scheduled agent

### Rule governance
Load `N5/prefs/system/rule-governance.md` before creating, deleting, or redistributing rules.

## Adapter Rule
Harness adapters should stay thin.

They may add:
- harness-specific mechanics
- harness-specific session tooling
- harness-specific shortcuts

They should not duplicate:
- workspace constitution
- map/index content
- session-state policy
- large operational manuals

## Migration Intent
This contract intentionally relocates high-frequency guidance out of always-on prompt space and into shared docs. If behavior appears to drift, fix the shared docs or adapters rather than re-expanding the global rule layer.
