---
created: 2026-07-04
last_edited: 2026-12-02
version: 1.2
provenance: n5os-ode foundation port 2026-12
---
# N5 Boot Kernel

`AGENTS.md` is the shared constitution; `WORKSPACE_MAP.md` is navigation. Do not reload either when already supplied. This kernel selects additional context; it does not repeat the constitution.

1. Classify lane (`explore` or `commit`), blast radius (`small`, `medium`, `large`), and explicit domain.
2. Run `python3 N5/scripts/boot_context.py --domain <domain> --lane <lane> --blast <blast>`. Load only returned guidance not already read, plus applicable local contracts. Supported domains and aliases are defined in `N5/config/boot_manifest.json`; common choices are workspace, code, site, research, build, debug, writing, persona, rules, cleanup and external_action. `personal` is ambiguous: choose the actual domain; do not guess.
3. Apply `N5/prefs/rule-details/ingress.md` for meaningful interactive work: ask judgment questions and pause unless the current person already settled the bounded scope or explicitly skips; external actions still require the designated approver. Workers execute their brief without interviews; this grants no extra authority or spawning permission.
4. Use the returned session-state recommendation. Load `N5/SESSION_STATE_POLICY.md` when continuity, resumability, build/close identity or debugging requires judgment beyond the route. Store required state in the conversation workspace.

Unknown domains and missing policy paths fail explicitly. Route resolution proves discovery only, never authorization or successful execution. For a simple lookup, do not turn this into a startup ritual.
