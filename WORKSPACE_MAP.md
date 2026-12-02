---
created: 2026-04-27
last_edited: 2026-12-02
version: 2.1
provenance: n5os-ode foundation port 2026-12
---
# Workspace Map

Navigation for `/home/workspace`. Load only guidance needed for the current task. Every path below ships with Ode; the release checks fail if one goes missing.

## Operating Docs

| Need | Start Here |
|---|---|
| Minimal startup / ingress check | `N5/prefs/system/boot-kernel.md` |
| Deterministic boot routing | `python3 N5/scripts/boot_context.py --domain <domain> --lane <explore|commit> --blast <small|medium|large>` |
| Shared workspace contract | `AGENTS.md` |
| Folder placement and root hygiene | `POLICY.md` |
| Maintainer cleanup, git hygiene, ignore/protection, commit cadence | `Documents/System/Maintainer-Playbook.md` |
| Preservation before cleanup or deletion | `N5/prefs/system/preservation-policy.md` |
| Cross-harness operating contract | `N5/HARNESS_CONTRACT.md` |
| Session-state decision | `N5/SESSION_STATE_POLICY.md` |
| Rule creation, deletion, and redistribution | `N5/prefs/system/rule-governance.md` |
| Rule long forms | `N5/prefs/rule-details/` |
| Persona routing | `N5/prefs/system/persona_routing_contract.md` |
| Technical reporting | `N5/prefs/communication/technical-communication-contract.md` |
| External actions (messages, calendars, services, publishing) | `N5/prefs/operations/external-action-routing.md` |
| Child AI sessions and background model calls | `N5/prefs/operations/zo-ask-model.md` |
| Claude Code adapter | `CLAUDE.md` |
| Codex adapter | `CODEX.md` |
| Workspace identity / tone | `SOUL.md` |

## Core N5 Systems

| System | Key Paths |
|---|---|
| Pulse builds | `N5/builds/`, `Skills/pulse/SKILL.md`, `Skills/pulse/scripts/pulse.py` |
| Build checks | `N5/scripts/build_contract_check.py` |
| Close | `Skills/close/SKILL.md`, `N5/scripts/close_contract_check.py`, `N5/lib/close/` |
| Personas | `N5/personas/README.md`, `N5/personas/registry.json` |
| Startup budget check | `python3 N5/scripts/startup_coherence_check.py` |
| Cognition / retrieval (optional) | `N5/cognition/` |

## Protocol Pointers

Load specialized protocols only when needed.

| Domain | File |
|---|---|
| Think-Plan-Execute | `N5/prefs/operations/planning_prompt.md` |
| Recipe execution | `N5/prefs/operations/recipe-execution-guide.md` |
| File creation | `N5/prefs/operations/file-creation-protocol.md` |
| Artifact placement | `N5/prefs/operations/artifact-placement.md` |
| File protection | `N5/prefs/system/file-protection.md` |
| Folder policy | `N5/prefs/system/folder-policy.md` |
| Scheduled tasks | `N5/prefs/operations/scheduled-task-protocol.md` |
| Digest creation | `N5/prefs/operations/digest-creation-protocol.md` |
| Thread closure triggers | `N5/prefs/operations/thread-closure-triggers.md` |
| Backpressure | `N5/prefs/operations/backpressure-protocol.md` |
| Refactoring | `N5/prefs/operations/refactoring-protocol.md` |
| Debug logging | `N5/prefs/operations/debug-logging-auto-behavior.md` |

## Workspace Roots

See `POLICY.md` for the allowed top-level folders and files for personal and company installs.

Company installations place business records in the Company namespace and private pack files beneath Company/Packs. The installer adds the company contract there and omits Personal. Core operating documents keep their declared locations.

## Common Commands

```bash
python3 N5/scripts/boot_context.py --domain workspace --lane commit --blast small
python3 N5/scripts/build_contract_check.py <slug>
python3 N5/scripts/docs_drift_check.py --root /home/workspace
```

Verify targets; restore a missing map from Git.
