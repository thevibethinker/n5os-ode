---
created: 2026-12-02
last_edited: 2026-12-02
version: 2.0
provenance: ode-core generic reference repair
---
# Executing recipes and skills

Resolve the requested recipe or skill to a current local file and read its
instructions before executing. Check that each referenced tool exists, its help
matches the planned arguments and the action is authorized. Missing dependencies
are an explicit blocker for that step, not evidence that an action ran.

Prefer existing maintained workflows: `Skills/close/SKILL.md` for close,
`Skills/pulse/SKILL.md` for approved build orchestration, and
`N5/prefs/system/boot-kernel.md` for context loading. Meeting processing belongs
to a separately installed and configured private pack.

Use read-only inspection and dry runs before mutations. Keep inputs immutable,
record receipts and verify actual outputs. For messages, schedules, publishing
or services, follow `N5/prefs/operations/external-action-routing.md`; a recipe
name grants no additional authority. No bundled recipe registry is required.
