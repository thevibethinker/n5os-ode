---
created: 2026-09-08
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# engineering

## Trigger

When debugging, when repeated failures appear, when shared code changes span multiple files, or when Pulse/build/drop/close orchestration begins.

## Required behavior

Load the matching skill or policy: `Skills/systematic-debugging/SKILL.md` for repeated bugs, circular attempts, or three or more failed attempts; `N5/prefs/operations/debug-logging-auto-behavior.md` when `DEBUG_LOG.jsonl` exists; `N5/prefs/operations/dependency-graph-review.md` for multi-file shared-code work in `N5/`, `Skills/`, `Prompts/`, or `Integrations/`; `Skills/pulse/SKILL.md` and `N5/HARNESS_CONTRACT.md` for Pulse/build/drop work. Find the root cause before fixing, preserve build and close contract checks, and stop for architectural review when repeated attempts circle.
