# N5OS Environment — Claude Code Adapter

**Owner:** {{ode.owner.name}} · **System:** N5OS on Zo Computer

The shared workspace contract is imported below, so this adapter never restates it. Edit `AGENTS.md` when the contract changes; this file follows automatically.

@AGENTS.md

This file adds Claude Code harness mechanics only. For startup, navigation, protocol pointers, and the Technical Communication Invariant, use `AGENTS.md` and `WORKSPACE_MAP.md`.

---

Keep the explicit `@AGENTS.md` import: it avoids depending on harness fallback behavior in interactive and headless sessions. Do not copy the shared contract here.

## Claude-only mechanics

- **Session context:** use conversation-local `SESSION_STATE.md` only when `N5/SESSION_STATE_POLICY.md` requires it.
- **Session close:** use the `close` skill (`Skills/close/SKILL.md`), which covers conversation, Pulse-worker, and verified-build modes. Ode ships no Claude Code hooks and no automatic session logging.
- **MCP servers:** Ode ships no MCP server of its own. If you connect Zo's MCP server to Claude Code, its tools act on your Zo; treat every write through it as an external-state action under `AGENTS.md`. Protected-path checks are manual per `AGENTS.md` and `N5/prefs/system/file-protection.md` — there is no protection MCP tool.
- **Nested `AGENTS.md` files are not auto-loaded** by this harness. When working inside a folder that has its own `AGENTS.md`, read it before substantive work.
- **Opt-in only:** never add mandatory or blocking instructions to this file that fire on common keywords such as "build", "create", or "implement". Rules here affect every Claude Code session in this workspace, including unattended workers.

---

## Reporting check

Before substantive technical reports, apply `N5/prefs/communication/technical-communication-contract.md`. Verify that the opening explains practical meaning, mechanics are explained accessibly under "Technical notes", and major changes include implications under "What this changes". Optional deterministic check: `python3 N5/scripts/tech_comm_acceptance.py check REPORT.md --major`.
