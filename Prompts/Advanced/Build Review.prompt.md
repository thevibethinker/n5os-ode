---
created: 2026-12-02
last_edited: 2026-12-02
version: 2.0
provenance: ode-core generic reference repair
---
# Review an approved build

Read the build's current plan, metadata, briefs, deposits, review results and
actual changed files. Confirm the intended outcome and current authorization.
Use `Skills/pulse/SKILL.md` as the single orchestration entry point.

1. Run `N5/scripts/build_contract_check.py` and the Pulse validate/grill checks.
2. Compare each deposit's claims to its artifacts and test receipts. Keep failed,
   skipped and unverified checks visible.
3. Have an independent reviewer inspect consequential changes within the approved
   worker budget. Do not create extra workers from a worker session.
4. Reconcile contradictions and update the plan before dependent work starts.
5. Follow `Skills/close/SKILL.md` for final integration, acceptance and explicit
   build finalization. Never equate a prepared brief with a completed action.

Start or resume workers only through authorized Pulse execution. All scripted
model calls must use `N5/lib/zo_ask.py` admission. A timeout is uncertain execution;
retain its receipt and reconcile before any retry. No detached ad-hoc launcher,
provider switch, outbound message or publication is authorized by this prompt.
