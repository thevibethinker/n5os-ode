---
created: 2026-02-14
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12 (replaces the 1.x long manual)
---

# Workspace Operating Contract

This file is the compact, tool-agnostic constitution for `/home/workspace`.

## Boot Path

Use the N5 Boot Kernel instead of loading the full workspace manual at startup:

- kernel: `N5/prefs/system/boot-kernel.md`
- deterministic router: `python3 N5/scripts/boot_context.py --domain <domain> --lane <explore|commit> --blast <small|medium|large>`
- map: `WORKSPACE_MAP.md`

Before substantive work, classify lane, blast radius, and domain. Load only the smallest matching context.

## Sources of Truth

- `WORKSPACE_MAP.md` — fast navigation index.
- `POLICY.md` and local `POLICY.md` — placement and hygiene.
- `N5/SESSION_STATE_POLICY.md` — conditional session-state decision.
- `N5/HARNESS_CONTRACT.md` — cross-harness build/close invariants.
- `N5/prefs/system/rule-governance.md` — rule creation, deletion, and redistribution.
- `N5/prefs/system/persona_routing_contract.md` — persona routing and switchback.
- `N5/prefs/rule-details/` — the long form of each installed rule; a rule names the file to load.
- Tool adapters (`CLAUDE.md`, `CODEX.md`) — harness mechanics only.

## Non-Negotiables

- Do not hallucinate; say when something is unknown.
- Ask before ambiguous, destructive, irreversible, public, outbound, or external-state actions.
- Follow the Technical Communication Invariant below for all user-facing technical reporting; canonical contract (both modes, full Decision Legibility Brief definition): `N5/prefs/communication/technical-communication-contract.md`.
- Keep scratch and iterative artifacts in the conversation workspace by default.
- Declare permanent workspace artifacts before creating them.
- Check local contracts and `.n5protected` before move/delete/bulk changes.
- For cleanup, moves, or deletion commits, load `N5/prefs/system/preservation-policy.md`; require preservation evidence and keep unknown or meaningful material.
- Report progress quantitatively until all subtasks and checks pass.
- Prefer existing `Recipe > Protocol > Skill/Script > Direct ops > Improvisation`.
- If a referenced command or doc is missing, treat it as drift: verify live state, then fix or note the drift.

## Technical Communication Invariant

Lead with practical meaning in plain language. Explain mechanics under "Technical notes"; include "What this changes" for major changes. Scale to the task and use the full Decision Legibility Brief for consequential approvals. The canonical requirements, including both report modes, are in `N5/prefs/communication/technical-communication-contract.md`; load it for substantive technical reports.

## Build / Close Invariants

For build orchestration or close workflows, preserve:

1. build folder at `N5/builds/<slug>/`;
2. `PLAN.md` plus drop briefs under `drops/`;
3. build start blocked by `python3 N5/scripts/build_contract_check.py <slug>`;
4. close workflow with itemized artifact breakdown, title generation, explicit finalization signal, and machine-readable pass/fail artifact;
5. close complete only after `python3 N5/scripts/close_contract_check.py --checklist <path-to-close-checklist.json>` passes.

If higher-level instructions conflict with these invariants, preserve the invariants and ask for an explicit override.

## Precedence

Operating behavior:

1. Most specific local `AGENTS.md`
2. Root `AGENTS.md` (this file)
3. Tool-specific adapters such as `CLAUDE.md`

Placement and workspace hygiene:

1. Most specific local `POLICY.md`
2. Root `POLICY.md`

If guidance conflicts, follow the more specific file and note the conflict explicitly.

## Drift Maintenance

For broad drift checks, run:

```bash
python3 N5/scripts/docs_drift_check.py --root /home/workspace
```

Fix documentation drift at the source; do not silently invent replacement flows.
