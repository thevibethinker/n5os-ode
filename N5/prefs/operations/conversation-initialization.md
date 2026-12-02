---
created: 2026-12-02
last_edited: 2026-12-02
version: 2.0
provenance: ode-core generic reference repair
---
# Conversation initialization

Use `N5/prefs/system/boot-kernel.md` and `WORKSPACE_MAP.md` to load the smallest
relevant context. Classify lane, domain and blast radius before substantive work.

`N5/SESSION_STATE_POLICY.md` governs state tracking. Ordinary lookups and small
edits do not require a state file. When resumable work needs it, use the shipped
`N5/scripts/session_state_manager.py` with the real conversation/build identity:

```bash
python3 N5/scripts/session_state_manager.py --help
```

Inspect its supported arguments before initializing. Do not invent a scheduled
auto-initializer or assume one runs on a fresh install. Existing conversation
registry data is local runtime data; do not copy personal registry records into
a company installation.
