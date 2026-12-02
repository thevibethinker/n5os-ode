---
created: 2026-12-02
last_edited: 2026-12-02
version: 2.0
provenance: ode-core generic reference repair
---
# Artifact placement

Place scratch material in the current conversation workspace. Put requested
finished deliverables in an appropriate project directory under the workspace,
using `WORKSPACE_MAP.md`, root `POLICY.md` and the most specific local policy.
Declare durable artifacts before creation. A declared destination is not
permission to overwrite protected or unrelated work.

Follow `N5/prefs/operations/file-creation-protocol.md` before each write. Inspect
existing files and competing writers, preserve immutable inputs, and verify the
result. Never assume an automatic placement validator exists. For destructive
moves or cleanup, use `N5/prefs/system/preservation-policy.md` and retain exact
recovery evidence.

Classify each artifact at close: retained in place, promoted to the agreed
project, preserved as evidence, or proposed for separately authorized removal.
`Skills/close/SKILL.md` defines the current manifest, review and readback gates.
Temporary status alone does not authorize deletion.

Session tracking is conditional under `N5/SESSION_STATE_POLICY.md`. Track build
artifacts in the build's briefs and deposits; do not create session-state files
solely to satisfy an obsolete placement workflow.
