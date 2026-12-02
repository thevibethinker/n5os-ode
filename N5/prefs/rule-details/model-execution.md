---
created: 2026-09-08
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# model-execution

## Trigger

When spawning or scripting `/zo/ask` child sessions.

## Required behavior

Load `N5/prefs/operations/zo-ask-model.md` before choosing an execution route. It owns workflow overrides, parent inheritance, admission caps and failure handling. Preserve its provider boundaries. Do not duplicate model IDs, effort settings or fallback chains in rules, personas or skill instructions; keep them in configuration.
