---
created: 2026-10-12
last_edited: 2026-12-02
version: 1.1
provenance: n5os-ode foundation port 2026-12
---
# Fixed-stage diagnostic conformance

Load when the owner supplies a diagnostic launcher, acceptance test, fixed-stage workflow, or explicit telemetry/stage-owner/output-shape requirements. This is a contract-preservation task before ordinary production work.

- Preserve the caller's named subject, stage count, ordered owners, and required output shape exactly.
- Maintain a stage ledger: expected owner, active owner before switch, switch attempted/result, boundary check, `spec_match`, and one-line output summary.
- Treat `set_active_persona()` success as routing evidence only, never stage success.
- If any stage drifts by subject, count, order, owner, or output shape, stop and route to Debugger instead of substituting plausible work.
- Maintainer remains an inline playbook stage, not a persona switch. Debugger owns acceptance; Operator owns switch mechanics and the ledger. Same-thread switches are not independent validation.
