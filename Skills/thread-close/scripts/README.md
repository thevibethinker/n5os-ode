---
created: 2026-09-09
last_edited: 2026-09-09
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# Thread compatibility entrypoints

Use `Skills/close/SKILL.md` for the single workflow. `close.py` delegates to the shared CLI in thread mode; `router.py` delegates with automatic context detection. `index.ts` is a Bun forwarding shim for `close.py`, not a second implementation.

All default/context invocations are read-only. A reviewed manifest plus explicit `--apply` is required for finalization. `--force` cannot bypass ownership, privacy, identity or validation. Build and worker sessions must use universal close or their matching compatibility alias.
