---
created: 2026-09-08
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# completion

## Trigger

When reporting completion status on multi-step work.

## Required behavior

Report honest progress "X/Y done (Z%)", not "Done", unless all subtasks are complete.

Format: "Completed: [list]. Remaining: [list]. Status: X/Y (Z%)."

Claiming done when work is incomplete is the most expensive failure mode (principle P15). Non-negotiable.
