---
created: 2026-01-24
last_edited: 2026-12-02
version: 3.1
provenance: n5os-ode foundation port 2026-12; reference review
---

# Deposit Review Criteria

This is an advisory rubric for the parent or an already-authorized independent
reviewer. The shipped runner does not implement an LLM Filter service, numeric
satisfaction thresholds, automatic acceptance or retries from this document.
Reading this rubric does not authorize another AI session, provider change,
external action or executable command.

Use `Skills/pulse/SKILL.md` for current launch, admission, dependency and review
procedures. Keep execution receipts and require independent review where the
build contract calls for it.

## Review inputs

Read the approved Drop brief, its scenarios, the Deposit JSON and the actual
artifacts. Include available holdout scenarios. A deposit's claims alone are
not verification. Record unavailable inputs and unrun checks explicitly.

## Scenario review

For each public or holdout scenario:

1. Read its Given/When/Then/Verify clauses and inspect the relevant artifact.
2. Run the Verify command only after inspecting it and confirming that its
   effects are within the review's existing authorization. Prefer isolated,
   offline fixtures. Record the command, result and evidence location.
3. If the scenario requires judgment, the authorized reviewer may assess the
   supplied evidence and explain the reasoning. Mark that assessment as
   judgment; never report an inferred command result as a test execution.
4. When verification is ambiguous or evidence is missing, record an unresolved
   check for the parent. Do not silently invent a passing criterion.

Use pass, fail or not-verified for each required criterion. Numeric scores,
weighted averages and reviewer confidence cannot substitute for the required
checks or determine build completion.

## Required checks

- Required artifacts exist and contain the intended deliverables.
- Every success criterion is supported by evidence.
- Normal, empty, malformed and failure paths are checked where relevant.
- Changes stay within the assigned ownership and preserve protected behavior.
- Dependencies and configuration used by the work are real and documented.
- Applicable privacy, preservation and build/close gates pass.

## Advisory observations

Record concerns about coherence, maintainability, scope creep, reuse of existing
skills and technique selection. Use deterministic code for bookkeeping and
structured validation; semantic judgment stays with the authorized reviewer.
Capture relevant learning in the deposit or build's review record. An advisory
note cannot waive a required check.

## Review result

Return the Drop ID, reviewed commit or artifact hashes, evidence for each
criterion, findings with severity, tests passed/failed/not run, and the proposed
next action. Separate required fixes from optional suggestions. Store the
report in the current build's review artifacts; no separate lesson-ledger file
is assumed.

The parent decides whether acceptance conditions are met. Required failures or
missing evidence keep affected work incomplete and dependent work blocked.
Independent work may continue only within the approved plan. Provide specific
repair guidance, but do not automatically relaunch workers, retry an uncertain
action, mark a Drop complete, or advance a wave. A repair uses the existing
execution policy, budget and authority, followed by verification and review.
This rubric sends no notifications or other outbound messages.
