---
created: 2026-01-26
last_edited: 2026-12-02
version: 1.0
provenance: n5os-ode
---

# Prompt Engineering Principles

## Source
Derived from Jarrod Watts' approach to AI orchestration.
Inspired by his X post about beating Anthropic's kernel challenge with zero kernel knowledge.

## Core Principle: 100x Leverage

Every word in a prompt has **100x leverage** when running agentic loops.
"Vibe coding the prompt was not good enough."

When a prompt runs through a loop (like Pulse spawning Drops),:
- A vague instruction gets executed repeatedly
- Ambiguity compounds across iterations
- Quality gates fail silently
- Time and compute are wasted on dead ends

The cost of a bad prompt is multiplied by the number of agents using it.

## Anti-Patterns (Never Use)

| Pattern | Problem | Instead |
|---------|---------|---------|
| `"try to X"` | Permits failure | `"X"` or `"X, or escalate if blocked"` |
| `"if possible"` | Permits skipping | `"X unless [condition]"` or specify the condition |
| `"maybe/perhaps"` | Ambiguous intent | Be definitive or remove the speculation |
| `"improve X"` | No target to aim for | `"improve X by Y%"` or `"improve X until [metric] reaches [target]"` |
| `"optimize"` | No success criteria | `"optimize until [metric] reaches [target]"` |
| `"etc.", "and so on"` | Incomplete specification | List all items explicitly |
| `"as needed"` | Undefined trigger | Specify when action is needed |
| `"soon", "quickly"` | Vague timing | Specify timeframe: `"within 5 minutes"` |
| `"good", "better"` | Subjective quality | Define measurable criteria |
| `"some", "few", "many"` | Vague quantity | Use specific numbers |
| Passive voice (`"was improved by"`) | Unclear actor | Use active voice: `"X improved Y"` |
| `"should"` | Weak requirement | Use `"must"` for requirements |

## Required Sections in Drop Briefs

Every Drop brief must have these sections:

### 1. Objective
- **Single sentence** describing what success looks like
- Clear, measurable outcome
- Example: `"Create a CLI tool that scans deposits for contradictions"`

### 2. Context
- Why this task matters
- What came before (dependencies)
- How it fits into the larger build
- Example: `"D2.1 created impossibility detector. D2.2 needs to use it for contradiction detection."`

### 3. Requirements
- **Numbered list** of specific tasks
- Each requirement must be:
  - Measurable (you can tell if it's done)
  - Action-oriented (not `"consider X"`)
  - Unambiguous (not `"if possible"`)
- Example:
  ```
  1. Import impossibility_detector module
  2. Implement check_before_adding() function
  3. Return dict with can_add boolean
  ```

### 4. Success Criteria
- **Checklist of verifiable outcomes**
- Binary: either achieved or not
- Example:
  ```
  - [ ] Script runs without errors
  - [ ] Import test passes
  - [ ] Integration function documented
  ```

### 5. Constraints
- What NOT to do
- Boundaries and scope limits
- Example:
  ```
  - Do not modify existing detector logic
  - Do not use external APIs beyond /zo/ask
  - Must preserve existing learnings migration
  ```

## Review uncertain assumptions

Treat prior learnings as evidence with source and date, not immutable truth.
Before carrying a conclusion forward, inspect whether new evidence contradicts
it. Preserve both claims and escalate consequential ambiguity. There is no
bundled automatic expiration or contradiction-scoring service.

## Respond to stalled work

When repeated attempts make no progress, stop automatic retries. Inspect the
failure, instrument where useful, and reassess the approach with
`Skills/systematic-debugging/SKILL.md`. Notify the owning orchestrator through
the approved build channel; this policy does not authorize SMS or extra workers.

## Current build checks

Use `Skills/pulse/SKILL.md`, the build contract and Pulse validate/grill commands.
Review prompt clarity, assumptions and acceptance criteria as part of the brief.
Do not claim numeric prompt-lint scores or a running detector when no such
capability is installed. Record lessons in the Drop deposit and build decisions,
with evidence and unresolved contradictions visible to later work.
