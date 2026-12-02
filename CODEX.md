---
created: 2026-05-15
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# N5OS Environment — Codex Adapter

**Owner:** {{ode.owner.name}}
**Installation:** {{ode.kind}} · **Timezone:** {{ode.timezone}} · **Handle:** {{ode.owner.handle}}
**System:** N5OS on Zo Computer
**Boot kernel:** `file 'N5/prefs/system/boot-kernel.md'`
**Fast map:** `file 'WORKSPACE_MAP.md'`
**Shared constitution:** `file 'AGENTS.md'`
**Shared contract:** `file 'N5/HARNESS_CONTRACT.md'`
**Session-state policy:** `file 'N5/SESSION_STATE_POLICY.md'`
**Placement authority:** `file 'POLICY.md'`

This file contains Codex-specific mechanics only. For startup, use the N5 Boot Kernel and load deeper docs only when the lane/domain requires them.

---

## Shared guidance

Follow `AGENTS.md` and its boot path. Load `N5/prefs/rule-details/specialist.md` for specialist selection; use the full routing contract only for ambiguity or choreography. If persona switching is unavailable in this harness, say so and apply the matching persona's methodology inline. Shared communication requirements live in `N5/prefs/communication/technical-communication-contract.md`.

## Codex-Specific Extras

- Prefer `rg` / `rg --files` for repository search.
- Use `apply_patch` for manual text/code edits.
- Keep edits scoped and respect dirty worktrees; never revert changes you did not make unless the owner explicitly asks.
- For multi-file shared-code edits under `N5/`, `Skills/`, `Prompts/`, or `Integrations/`, review what depends on the code before editing unless the change is a trivial docs typo.
- Use `Documents/System/Maintainer-Playbook.md` for cleanup, git hygiene, ignore/protection alignment, commit cadence, and state/coherence/index checks.

---

## Frontend / Visual Work Loop

For any site, page, or UI work, do not stop at a first draft:

1. Load `Skills/frontend-design/SKILL.md`; if the project has no saved design context, run `Skills/teach-impeccable/SKILL.md` first.
2. Use real imagery rather than placeholder gradients and empty boxes.
3. Screenshot the result at desktop and mobile widths and look at it.
4. Critique against `Skills/critique/SKILL.md`, revise, and re-screenshot at least once; finish with `Skills/polish/SKILL.md`.
