---
created: 2026-01-24
last_edited: 2026-02-21
version: 2.0
provenance: n5os-ode
---

# Drop Brief Template

Use this template when creating Drop briefs for Pulse builds.

---

```markdown
---
drop_id: D<stream>.<seq>
build_slug: <slug>
drop_type: code  # code | debug | checkpoint | research | docs | learning
stream: <n>
depends_on: []
spawn_mode: auto  # Options: auto (default) = /zo/ask headless | manual = the owner pastes into new thread
spec_completeness: full  # full | partial | ambiguous — auto-spawn requires "full"
thread_title: "[<slug>] D<stream>.<seq>: <Task Name>"
quality_contract:
  cwd: .  # workspace root
  check_cmd: "python3 path/to/test_or_check.py"
  required:
    - check_cmd
debug_contract:
  target: path/to/file.py
  symptom: "<what is broken>"
  require_graph_review: true
  require_debug_log: true
  require_failing_test_or_probe: true
  mode: root-cause
---

# Drop Brief: <Task Name>

**Mission:** <One sentence describing the goal>

**Output:** <Specific file paths or artifacts to create>

---

## Context

<Everything the Drop needs to understand the task. Include:>
- Why this task exists
- How it fits into the larger build
- Any relevant decisions already made
- Links to reference files if needed

<IMPORTANT: Drops have NO context from the orchestrator. Everything needed must be here.>

## Technical Concepts

<!-- From the Learning Landscape. Helps the owner understand what they'll encounter. -->
| Concept | Owner's Level | Why It Matters Here |
|---------|-----------|---------------------|
| {{CONCEPT}} | {{LEVEL}} | {{RELEVANCE_TO_DROP}} |

## Decision Points in This Drop

<!-- Decisions the orchestrator should surface to the owner before/during execution -->
| ID | Question | Options | Value |
|----|----------|---------|-------|
| DP-{{N}} | {{QUESTION}} | {{COUNT}} | ★ / Medium / Low |

## Files to Read

<List files the Drop should read, with WHY each matters>

| File | Why Read It |
|------|-------------|
| `path/to/schema.py` | Shows existing data model pattern to follow |
| `path/to/similar.py` | Reference implementation — use same approach |
| `path/to/config.yaml` | Contains the flag you'll need to modify |

## Files to Modify/Create

| File | Action | What to Do |
|------|--------|------------|
| `path/to/new.py` | CREATE | New service implementing X |
| `path/to/existing.py` | UPDATE | Add Y function following pattern in similar.py |

## Files NOT to Touch

<Explicit exclusions — prevents scope creep>

- `path/to/routes.py` — Another Drop handles routing (D1.2)
- `path/to/auth.py` — Out of scope for this build
- `tests/` — Tests are a separate Drop (D2.1)

## Gene Transfusion Source (Optional)

<!-- Use when this Drop should follow an existing pattern or adapt existing code.
     Workers read the exemplar FIRST before implementing. -->

| Field | Value |
|-------|-------|
| **Exemplar** | `path/to/existing/implementation.py` |
| **Relationship** | fork / port / adapt |
| **Preserve** | <List what must stay the same: API shape, naming conventions, patterns> |
| **Modify** | <List what should change: data model, endpoint paths, business logic> |
| **Remove** | <List what to drop: deprecated features, unused code paths> |

<!-- Relationship types:
     fork  = Copy and modify (most common)
     port  = Rewrite in different language/framework but same behavior
     adapt = Use as inspiration but different enough that copying would hurt -->

## Scenarios

<!-- Behavioral acceptance criteria. Each scenario describes an observable outcome.
     Verify clauses should be executable commands when possible.
     3-5 scenarios per Drop is typical. Cover: happy path, edge cases, failure modes. -->

<!-- Auto-spawn requirement:
     If spawn_mode: auto, include at least 3 fully populated scenarios.
     Placeholder-only scenarios are treated as incomplete spec. -->

S1: <Happy path — descriptive name>
  Given: <Initial state or precondition>
  When: <Action or trigger>
  Then: <Expected observable outcome>
  Verify: <Shell command, curl, duckdb query, or "LLM: <what to check>">

S2: <Edge case — descriptive name>
  Given: ...
  When: ...
  Then: ...
  Verify: ...

S3: <Failure mode — descriptive name>
  Given: ...
  When: ...
  Then: ...
  Verify: ...

<!-- Scenarios are the PRIMARY acceptance mechanism.
     The Filter evaluates these individually with satisfaction scores.
     Additional holdout scenarios may exist that are not visible here. -->

## Drop Contracts

Use only the contract block that matches `drop_type`.

- `code` Drops should define a `quality_contract` with the local repo-native check loop.
- `debug` Drops should define a `debug_contract` with target, symptom, and required debugging evidence.
- Legacy Drops can omit these fields, but Pulse will warn so future briefs stay explicit.

## Requirements

<Detailed requirements, organized by section if complex>

### Section 1
- Requirement A
- Requirement B

### Section 2
- Requirement C

## Success Criteria

Structural checks the Filter verifies (secondary to Scenarios above).

- [ ] <Structural check — file exists, function exported, schema matches>
- [ ] <Another structural check>

## Anti-Patterns (Avoid)

<List things the Drop should NOT do>

- Don't X
- Don't Y

## Technique Selection

**Skills-First:**
Before building new functionality, check if a relevant skill exists:
```bash
find Skills -name "SKILL.md"
```
- If reusable skill exists → USE IT
- If building reusable functionality → CREATE A SKILL under `Skills/<name>/`
- One-off scripts are OK for: build-specific glue, simple file ops, throwaway validation

**LLM vs Python/Regex:**
| Task | Use LLM (`/zo/ask`) | Use Python/Regex |
|------|---------------------|------------------|
| Extract meaning from text | ✅ | ❌ |
| Classify/categorize content | ✅ | ❌ |
| Parse unstructured/natural language | ✅ | ❌ |
| Structured JSON/CSV parsing | ❌ | ✅ |
| Math/calculations | ❌ | ✅ |
| File operations | ❌ | ✅ |

**Red flags (switch to LLM):** Regex has 3+ alternations, parsing human text, pattern keeps breaking on edge cases.

Log technique decisions to BUILD_LESSONS.json for other Drops.

---

## On Completion

Write deposit to `N5/builds/<slug>/deposits/<drop_id>.json`:

```json
{
  "drop_id": "<drop_id>",
  "status": "complete",
  "timestamp": "<ISO timestamp>",
  "summary": "<One paragraph describing what was done>",
  "artifacts": [
    "<path to created file 1>",
    "<path to created file 2>"
  ],
  "decisions": [
    "<Decision made during execution>"
  ],
  "concerns": [
    "<Any concerns for the orchestrator>"
  ],
  "concepts_exercised": ["<concept1>", "<concept2>"],
  "notes_for_orchestrator": "<Anything the next Drop or orchestrator should know>"
}
```

If blocked, use status "blocked" and explain in notes_for_orchestrator.

After the deposit exists, ring Pulse's bell immediately:

```bash
python3 Skills/pulse/scripts/pulse.py ring <slug> <drop_id>
```

**DO NOT COMMIT CODE.** The orchestrator commits at build completion.
```

---

## Context Rationale Principle

> "What's the *minimum* info a smart friend needs to solve this?"
> — Theo, "AI Mistakes You're Probably Making"

The **Files to Read** and **Files NOT to Touch** sections exist because:

1. **Drops have zero context** from the orchestrator conversation
2. **Listing files isn't enough** — the Drop needs to know *why* each file matters
3. **Explicit exclusions prevent scope creep** — Drops will helpfully "fix" things they shouldn't

### Good Context Rationale
```markdown
| `auth/middleware.py` | Shows the decorator pattern — use this exact approach |
| `config/settings.yaml` | Contains feature flags you'll toggle |
```

### Bad Context Rationale (just file paths)
```markdown
- `auth/middleware.py`
- `config/settings.yaml`
```

The difference: with rationale, the Drop knows what to *look for* in each file.

---

## Stream (Sequential Chain) Variant

For Drops that must execute in sequence, add the `current_chain` field:

```yaml
---
drop_id: D1.3
current_chain: "C1"  # Part of Current C1
---
```

And ensure `meta.json` has:

```json
"currents": {
  "C1": ["D1.3", "D1.4", "D1.5"]
}
```

D1.4 won't spawn until D1.3's Deposit passes Filter.

---

## Naming Convention

| Pattern | Meaning |
|---------|---------|
| `D1.1-schema.md` | Stream 1, Drop 1: "schema" |
| `D1.2-api.md` | Stream 1, Drop 2: "api" |
| `D2.1-frontend.md` | Stream 2, Drop 1: "frontend" |
| `C1.3-auth.md` | Current chain, position 3: "auth" (sequential) |
