---
name: build-close
description: Compatibility alias for universal close in verified build mode. Retains deposit synthesis and build identity checks.
compatibility: Created for Zo Computer
created: 2026-09-09
last_edited: 2026-09-09
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# Build Close — compatibility alias

Read and follow `Skills/close/SKILL.md`. Build synthesis is a mode of the shared workflow, not a separate policy.

`python3 Skills/build-close/scripts/close.py --slug example --dry-run` gathers context. A complete manifest additionally requires the owning orchestrator conversation, terminal successful metadata, completed deposits, and verified canonical finalization evidence. `--force` does not bypass those checks. Partial/failed builds remain partial/failed.

Synthesize decisions, learnings and concerns once across deposits; preserve meaningful BUILD_CLOSE/BUILD_AAR content and provenance. Proposed positions route to the knowledge review in the close manifest, never to legacy position stores. Content uses the canonical Content Library workflow.

For learning-mode builds, aggregate concepts exercised and application questions into the build review. Understanding-bank changes require current writer authority and evidence; never infer demonstrated mastery from a completed drop. Treat unresolved learning updates as explicit proposed reconciliation, not automatic endorsement.

The owning orchestrator may commit only its validated owned changeset. No implicit push or GitHub writes. The old Python synthesis helper remains summary-only compatibility, not evidence of build finalization.
