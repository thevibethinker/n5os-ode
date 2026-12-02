---
created: 2026-09-09
last_edited: 2026-09-09
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# Close entrypoints

Canonical instructions: `../SKILL.md`; manifest contract: `../references/implementation.md`.

`python3 router.py --convo-id <actual-session> --dry-run` inspects context. `bun run index.ts` forwards the same arguments to Python. No dependency installation is required for the Python path.

Capture exact ownership before editing, prepare the reviewed manifest, preview, then apply. Context output alone never closes anything. Use `--help` for the full interface. Existing thread/build/drop paths are compatibility aliases; all behavior is implemented in `N5/lib/close/`.
