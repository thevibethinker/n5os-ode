---
created: 2025-10-15
last_edited: 2026-12-02
version: 6.0
provenance: n5os-ode foundation port 2026-12
---
# Conversation end

Closing a conversation, a Pulse worker or a finished build is one workflow with one front door: `Skills/close/SKILL.md`. That skill owns the contract, the three modes (thread, drop, build), the manifest, the local commit and the final checker (`python3 N5/scripts/close_contract_check.py --checklist <path> --json`).

The tiered conversation-end scripts this file used to describe no longer exist. `python3 N5/scripts/conversation_end_router.py --convo-id <id>` still recommends a tier from workspace signals; it is advisory and changes nothing.

Thread titles follow `N5/prefs/operations/thread-titling.md` and are composed by `python3 -m N5.lib.close.title compose`.
