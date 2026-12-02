---
created: 2026-09-11
last_edited: 2026-12-02
version: 1.2
provenance: n5os-ode foundation port 2026-12
---# Preservation and deletion policy

Preserve original inputs, processed documents, meaningful generated outputs, historical evidence, and coherent unfinished work. Preserve current service, processing, retrieval, and repair capabilities. Age, filename, completion status, identical content, and Git history alone never establish deletion intent.

## Decision procedure
1. Inventory exact paths and repository boundaries. Review local contracts and ancestor `.n5protected` markers. Unknown or malformed protection blocks removal.
2. Classify by role, not extension or folder name. Meaningful records are retained. Uncertain material stays in place. Generated deliverables are not caches.
3. For a move, verify every original byte at a preserved destination, review links/readers and processing state, and record intent and recovery before removing the source. A folder move receipt does not prove preservation of every former child.
4. For temporary artifacts, require exact approved paths, reproduction instructions, dependency review, current source digest and an independently verified recovery copy. No blanket age-based purge. Legacy cleanup cannot remove whole directories or meaningful documents.
5. Write a coherent checkpoint with evidence. Verify committed bytes, destination existence, native hooks and affected workflows. No hook bypass. Keep future work distinct from the checkpoint.
6. Unknown historical deletions remain held. Do not restore them into active processing queues or manufacture intent to make Git clean. Recovery may be prepared outside live queues when specifically scoped.

## Enforcement
`N5/scripts/preservation_gate.py` provides shared checks. Maintenance removals require an exact entry in `N5/data/preservation/cleanup-approvals.json` (version 1). No approvals are created by default. Each entry contains workspace-relative `path`, `preserved_path`, `sha256`, `role: reproducible-temporary`, `reproduction`, `authorization`, `reason`, `dependency_review`, and `protection_review` mapping absolute ancestor marker paths to their SHA-256 digests. Approval text must cite actual user authority; the checker verifies evidence consistency, not human identity. Recovery copies must not be included as removal candidates. Review candidate interactions before invoking legacy cleanup.

Deletion commits require staged `.n5-deletions.json`: version 1, `parent` equal to current HEAD, and exactly one entry per deleted source with `path`, `source_blob`, `preserved_path`, `authorization`, `reason`, `dependency_review`, and `protection_review`. The preserved destination must be a regular file with the identical Git blob in the index and identical bytes on disk. Renames are checked as deletions too. Changed/transformed documents require retaining a byte-exact original separately. Retirement without a preserved same-repository copy is deliberately held by this gate; prepare recovery first.

Ode does not install Git hooks. Run `python3 N5/scripts/preservation_gate.py staged` explicitly before deletion commits; a repository owner may add it to a pre-commit hook, preserving any existing hook body. This is workflow enforcement, not a filesystem security sandbox: direct shell operations, hook bypasses, external tools, and unintegrated application code are not intercepted. Application-internal data retention requires its own scoped integration and tests; do not patch every unlink call indiscriminately.

### Explicit owner dispositions

When the owner explicitly decides that an already-absent path was retired intentionally, that an unchanged file is deliberately kept local and excluded from Git, or that Git ownership moves in place to an independent nested repository, a staged receipt may record `intentional-retirement`, `retained-local` or `repository-transfer`. These are explicit decisions, never inferred from age, filenames or apparent duplicates.

All three require the existing exact deletion set, current parent, protection/dependency review, source blob and actual user authorization plus `explicit_user_decision` and `recovery_commit` equal to the current parent. The checker reads and hashes the historical source blob. Retirement requires disk absence; local retention requires a matching current SHA-256 and effective exclusion; repository transfer additionally binds the independent destination repository, commit and current committed bytes at the same runtime path. Historical versions remain in parent ancestry. Local retention is not independent backup, and exclusion does not remove prior sensitive history. No filesystem purge authority is added. Ordinary moves continue to require the original preserved-copy checks above.

## Retention and privacy
No automatic purge of meaningful documents, unresolved material, recovery copies, or source captures. Sensitive originals remain local and outside Git; use exact reviewed exclusions and record retention disposition. Redaction creates derivatives and never overwrites originals. A local retained copy is not proof of independent backup; report backup status separately.

## Adoption and verification
Run offline adverse scenarios before relying on the gate. Existing normal commits and any native hook checks must still work. Audit legacy maintenance callers and new repository coverage. Inventory after cleanup and record held paths explicitly. Do not equate a clean Git status with safe storage, full backup, completed processing, or working applications.
