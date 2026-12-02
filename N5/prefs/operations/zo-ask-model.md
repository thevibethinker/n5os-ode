---
created: 2026-09-08
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# Child-session model routing

How scripts and workflows choose a model for child Zo sessions (`/zo/ask`) and how many they may start. This file owns routing; rules point here and do not repeat model names.

## Choosing a model

1. **Explicit workflow override.** A workflow may name its model in its own configuration. Pulse uses, in order: a build's `execution_model` in `meta.json` (or an explicit `spawn-one --model`), the `ZO_ASK_MODEL_NAME` environment variable, then `execution_model` in `Skills/pulse/config/pulse_v2_config.json` (shipped as `inherit`). Use that value exactly.
2. **Parent inheritance.** Otherwise a child inherits the parent session's model.
3. **Installation default.** Scripts that have no parent read `ZO_ASK_DEFAULT_MODEL` from the environment. If it is unset, the request omits a model and Zo uses the account default.

Never silently change provider. A separately billed provider key (BYOK or a direct API key) is used only when the owner configured it for that workflow; see `N5/prefs/rule-details/provider.md`. Model names and profile identifiers are installation-specific: keep them in configuration, not in shared instructions.

## Launch admission

Every scripted `/zo/ask` call goes through `N5/lib/zo_ask.py` (`ask` or `admitted_attempt`). The helper reserves each attempt in an append-only ledger under `N5/runtime/` before any network I/O and counts admitted attempts per UTC day. Caps come from `N5/config/zo_ask_budget.json`, then environment overrides; `python3 N5/lib/zo_ask.py report` shows today's counts:

- one shared daily cap (default 50, environment `ZO_ASK_DAILY_CAP`);
- one cap per caller name (default 3; Pulse workers 12; Pulse planning 2; a `prefix.*` key covers a family of callers); override with `ZO_ASK_CALLER_CAPS` as JSON, for example `{"my-digest": 1}`;
- `ZO_ASK_DISABLED=1` refuses every launch.

Counts include failed and interrupted attempts. They are launch counts, not money. A cap stops admission and preserves unfinished work; never bypass it with raw HTTP, a different caller name, other credentials or recursive workers.

## Failure handling

- Only a confirmed pre-execution rejection (the request was refused before any session started) is safe to report as "not run".
- Timeouts, network errors, 5xx responses, empty or malformed output are **uncertain**: the child may have run. Do not retry automatically; record the failure and leave retry to the operator.
- Do not add supervisory AI sessions to poll or validate other sessions. Use deterministic scripts.

## Effort and capability claims

Do not claim a reasoning-effort setting or a specific model snapshot was applied unless the host confirms it. A registry entry is not proof that a model is currently available.
