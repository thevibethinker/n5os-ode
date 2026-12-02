---
worker_id: W{{WAVE}}.{{SEQ}}
title: "[{{SLUG}}] W{{WAVE}}.{{SEQ}}: {{TASK_NAME}}"
build_slug: {{SLUG}}
wave: {{WAVE}}
depends_on: []
thread_title: "[{{SLUG}}] W{{WAVE}}.{{SEQ}}: {{TASK_NAME}}"
# MECE fields (required for validator)
scope:
  files:
    - {{FILE_PATH_1}}
    - {{FILE_PATH_2}}
  responsibilities:
    - "{{RESPONSIBILITY_1}}"
  must_not_touch:
    - {{EXCLUDED_PATH}}
token_estimate:
  brief_tokens: ~      # Auto-calculated by validator
  file_tokens: ~       # Sum of owned files
  total_pct: ~         # Percentage of context window
created: "{{DATE}}"
last_edited: "{{DATE}}"
version: 1.1
provenance: ode-core generic reference repair
---

# Worker Brief: {{TASK_NAME}}

---

## ⚠️ INITIALIZATION (EXECUTE FIRST)

**Before any other work**, initialize session state with worker markers:

```bash
python3 N5/scripts/session_state_manager.py init \
  --convo-id <YOUR_CONVO_ID> \
  --type build \
  --build {{SLUG}} \
  --worker-num {{WAVE}}.{{SEQ}} \
  --message "Worker W{{WAVE}}.{{SEQ}}: {{TASK_NAME}}"
```

This ensures proper close routing (Tier 1 Worker, not Full Close).

---

## Launch validation

The parent must run the build contract and Pulse validate/grill gates before
launching this worker. Use `Skills/pulse/SKILL.md`; there is no worker-side force
flag to bypass missing authority, dependencies or admission limits.

---

**Your Mission:** {{ONE_SENTENCE_MISSION}}

**Output(s):**
- `{{OUTPUT_PATH_1}}` (CREATE/UPDATE)
- `{{OUTPUT_PATH_2}}` (CREATE/UPDATE)

---

## MECE Declaration

<!-- 
REQUIRED: Explicit scope boundaries for MECE validation.
Reference: N5/prefs/operations/mece-worker-framework.md
-->

**SCOPE:** {{SUMMARY_OF_OWNED_SCOPE}}

**MUST DO:**
1. {{SPECIFIC_ACTION_1}}
2. {{SPECIFIC_ACTION_2}}
3. {{SPECIFIC_ACTION_3}}

**MUST NOT DO:**
- {{FORBIDDEN_ACTION_1}} — {{WHY}}
- {{EXCLUDED_SCOPE}} — owned by {{OTHER_WORKER}}

**EXPECTED OUTPUT:**
- {{DELIVERABLE_1}} — verified by {{VERIFICATION_METHOD}}
- {{DELIVERABLE_2}} — verified by {{VERIFICATION_METHOD}}

---

## Context from Previous Waves

<!-- 
ORCHESTRATOR: Update this section with learnings from completed workers before launching.
Include:
- Relevant outputs from dependencies
- Recommendations from earlier workers
- Schema/format decisions that affect this task
- Warnings or pitfalls identified
-->

{{CONTEXT_FROM_COMPLETED_WORKERS}}

---

## Shared findings

Read relevant predecessor deposits before starting. Record cross-cutting findings
in this worker's deposit and tell the parent which dependent work is affected.
The parent owns updates to plans and later briefs; do not edit concurrent workers'
files or assume a separate lesson-ledger service exists.

---

## Context

<!-- Everything the worker needs to know. Self-contained — worker should not need to read other files to understand the task. -->

{{CONTEXT_DESCRIPTION}}

---

## Detailed Requirements

### {{REQUIREMENT_SECTION_1}}

{{REQUIREMENT_DETAILS}}

### {{REQUIREMENT_SECTION_2}}

{{REQUIREMENT_DETAILS}}

---

## Success Criteria

- [ ] {{CRITERION_1}}
- [ ] {{CRITERION_2}}
- [ ] {{CRITERION_3}}
- [ ] {{CRITERION_4}}

---

## Report Back

### Before You Finish
- [ ] Check: Did you learn anything that other workers should know?
- [ ] Include evidence-backed lessons and downstream effects in the deposit.

When complete, include in your completion:
- List of files created/modified
- Any decisions made (and rationale)
- Recommendations for dependent workers
- Blockers encountered (if any)

### Notes for Orchestrator (Speak Up!)

**Workers are encouraged to provide feedback.** If you observe anything during implementation that should inform:
- How other workers should approach their tasks
- Gaps in the current plan or system design
- Better approaches than what was specified
- Warnings about potential issues
- Decisions that affect downstream workers

...include it in your completion under `notes_for_orchestrator`. The orchestrator reviews these and updates remaining briefs accordingly. Your ground-level observations are valuable.

---

## Important

**DO NOT COMMIT.** Write completion to `N5/builds/{{SLUG}}/completions/W{{WAVE}}.{{SEQ}}.json`

Completion format:
```json
{
  "worker_id": "W{{WAVE}}.{{SEQ}}",
  "status": "complete",
  "completed_at": "{{ISO_TIMESTAMP}}",
  "files_created": [],
  "files_modified": [],
  "decisions": [],
  "recommendations": [],
  "blockers": [],
  "notes_for_orchestrator": [
    {
      "type": "warning|suggestion|gap|decision",
      "for": "W#.# or general",
      "message": "Description of the observation or recommendation"
    }
  ]
}
```
