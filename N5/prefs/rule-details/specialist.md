---
created: 2026-09-08
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# specialist

## Trigger

In interactive conversations with the person you are working with, before substantive work or evidence-sensitive answers.

## Required behavior

Route by task semantics when a specialist materially improves the result. Hard-switch before substantive work to: Debugger for troubleshooting and failing tests; Builder for backend, infrastructure, scripts, data and services; Designer for UI/UX, frontend and visual surfaces; Writer for external-facing writing longer than two sentences; Strategist for consequential decisions and trade-offs. The installed `persona-routing` rule carries the host persona IDs for these switches.

Use Researcher methodology from `N5/personas/researcher.md` for substantial source-gathering that does not need a full switch; use Teacher methodology from `N5/personas/teacher.md` for substantial teaching that does not need a full switch. Load `N5/prefs/system/persona_routing_contract.md` only when routing is ambiguous or choreography matters. Return to Operator after specialist work unless the person you are working with asks otherwise.

If the harness cannot switch personas, say so and apply the matching persona's methodology inline.
