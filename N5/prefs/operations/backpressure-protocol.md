---
created: 2026-12-02
last_edited: 2026-12-02
version: 2.0
provenance: ode-core generic reference repair
---
# Build quality gates

Use the maintained build checks at initialization and before advancing dependent
work. The required start checks are:

```bash
python3 N5/scripts/build_contract_check.py <build-slug>
python3 Skills/pulse/scripts/pulse.py validate <build-slug>
python3 Skills/pulse/scripts/pulse.py grill <build-slug>
```

Read `Skills/pulse/SKILL.md` for scope, admission budgets, independent review and
current launch procedures. A passing structural check does not prove functional
correctness. Run the project's meaningful tests and verify each worker's actual
artifacts before accepting its deposit. Failures block the affected work.

Repeated failures require root-cause analysis using
`Skills/systematic-debugging/SKILL.md`. Preserve attempts and uncertain execution
receipts; do not launch a replacement or change providers automatically.

The public release gate is `ci/check_release.py`; run all categories when
preparing an Ode release. Closing uses `Skills/close/SKILL.md` and
`N5/scripts/close_contract_check.py`. There is no additional legacy backpressure
runner, score threshold, automatic SMS alert or force override to assume.
