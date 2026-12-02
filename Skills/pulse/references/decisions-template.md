---
created: 2026-02-17
last_edited: 2026-12-02
version: 1.0
provenance: n5os-ode foundation port 2026-12
---

# Decisions Log Template

Placed in each build folder as `DECISIONS.md`. Records the owner's engagement with technical decisions.

---

```markdown
---
created: {{DATE}}
build_slug: {{SLUG}}
---

# Decisions Log: {{TITLE}}

Tracks technical decisions the owner engaged with during this build.

## Decision Points

### DP-1: {{QUESTION}}
- **Date:** {{DATE}}
- **Context:** {{WHY_THIS_DECISION_MATTERS}}
- **Options Considered:**
  1. **{{OPTION_A}}** — {{TRADEOFF_A}}
  2. **{{OPTION_B}}** — {{TRADEOFF_B}}
  3. **{{OPTION_C}}** — {{TRADEOFF_C}} *(if applicable)*
- **Owner's Choice:** {{CHOICE}}
- **Owner's Reasoning:** {{OWNER_REASONING}}
- **Concepts Involved:** {{CONCEPTS}}
- **Dialogue Rounds:** {{N}}
- **Understanding Evidence:** {{WHAT_OWNER_DEMONSTRATED}}

<!-- Repeat for each Decision Point -->
```
