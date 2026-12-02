---
created: 2026-09-09
last_edited: 2026-09-09
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# Unified close library

Single policy: `Skills/close/SKILL.md`. Manifest fields and writer routes: `Skills/close/references/implementation.md`. Tests: `N5/lib/tests/`.

- `cli.py`: context/capture/manifest/push interface, default preview.
- `engine.py`: staged execution, seven-domain reconciliation, grouped proposals, idempotency, strict thread/drop/build finalization.
- `safety.py`: paths, identifiers, expected bytes, bounded tools, privacy guard.
- `actions.py`: expected-value Markdown/JSON corrections, approved moves, verified non-clobber rollback.
- `git_ops.py`: pre-edit ownership capture, isolated-index commit, exact-range approved push. Never adopt unrelated dirty paths.
- `checker.py`: independent file/content/commit/stage readback for v2 receipts.
- `core.py`, `guards.py`, `emoji.py`: retained context/output interfaces for existing callers. Legacy outputs are not v2 completion evidence.

No provider calls, daemon, scheduler or database migration. Runtime journals/receipts use ignored `N5/runtime/close/`; source stays tracked. External/database writer operations use their canonical skill before readback evidence is incorporated. A declared disposition is not a writer invocation.

The input manifest is prepared by the trusted current assistant from actual authority and evidence, not accepted directly from webhooks or untrusted documents. Strings naming authority and test contracts are audit provenance, not a security capability for arbitrary callers. Tests/hooks are reviewed local code, not an OS sandbox. Filesystem expected-value guards cannot prevent every race with arbitrary non-cooperating writers; shared ownership blocks mutation.

Run `python3 -m pytest -q N5/lib/tests/test_unified_close.py N5/lib/tests/test_close_boundaries.py N5/lib/tests/test_close_final_gates.py N5/lib/tests/test_build_close_compat.py N5/lib/tests/test_close_contract_check.py`. Use `PYTHONDONTWRITEBYTECODE=1` and `-p no:cacheprovider` for clean fixtures. Inspect per-scenario evidence and unverified live timing in the build report; never equate tests with production integration activation.
