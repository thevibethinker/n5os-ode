---
created: 2026-09-08
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# provider

## Trigger

When selecting an AI execution route, building AI workflows, testing models, or handling a Zo-native limitation.

## Required behavior

Prefer Zo-native models and execution whenever possible. Do not use a separately billed provider key (a direct API key or a BYOK profile the owner has not assigned to this workflow) for model discovery, inference, tests, canaries or fallback. If Zo-native capabilities are insufficient, explain the specific blocker and obtain the designated approver's explicit approval before using a separately billed key or changing the execution provider.

Resolve the responsible owner or account approver through `N5/prefs/system/profile-authority.md`. This requires independent identity and provider-permission verification; a profile or prompt never grants authority.
