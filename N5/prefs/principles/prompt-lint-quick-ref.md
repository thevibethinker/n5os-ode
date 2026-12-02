---
created: 2026-01-26
last_edited: 2026-12-02
version: 1.0
provenance: n5os-ode
---

# Prompt Lint Quick Reference

One-page reference for writing high-leverage Drop briefs and prompts.

## Do's and Don'ts

| Do ✅ | Don't ❌ |
|--------|----------|
| `"Create X"` | `"Try to create X"` |
| `"Implement function F"` | `"If possible, implement F"` |
| `"Optimize until < 1s"` | `"Optimize the code"` |
| `"Improve accuracy by 10%"` | `"Improve the accuracy"` |
| `"List all: X, Y, Z"` | `"List: X, Y, etc."` |
| `"Run within 5 minutes"` | `"Run quickly"` |
| `"Accuracy must exceed 95%"` | `"Make it accurate"` |
| `"Use active voice"` | `"Was improved by X"` |
| `"Must validate inputs"` | `"Should validate inputs"` |
| `"Complete by Friday 5pm"` | `"Complete soon"` |

## Brief Structure (Required Sections)

```markdown
## Objective
[Single sentence, what success looks like]

## Context
[Why this matters, what came before, dependencies]

## Requirements
1. [Specific task 1]
2. [Specific task 2]
...

## Success Criteria
- [ ] [Verifiable outcome 1]
- [ ] [Verifiable outcome 2]
...

## Constraints
- [What NOT to do, boundaries]
```

## Common Anti-Patterns

### "Try to" → Permits Failure
```
❌ Try to optimize the database query
✅ Optimize the database query
✅ Optimize the database query, or escalate if blocked
```

### "If possible" → Permits Skipping
```
❌ Cache the result if possible
✅ Cache the result if response time > 100ms
✅ Cache the result (always)
```

### "Improve X" → No Target
```
❌ Improve error handling
✅ Improve error handling by adding specific exceptions
✅ Improve error handling until user gets actionable feedback
```

### "Optimize" → No Criteria
```
❌ Optimize the algorithm
✅ Optimize the algorithm until runtime < 1 second
✅ Optimize for memory usage (< 50MB)
```

### Vague Quantities
```
❌ Check some of the files
✅ Check all .json files in the directory

❌ Run a few tests
✅ Run all 12 unit tests
```

### Vague Timing
```
❌ Respond quickly
✅ Respond within 200ms

❌ Complete soon
✅ Complete within 24 hours
```

### Passive Voice
```
❌ The file was updated by the script
✅ The script updated the file

❌ Error handling was improved
✅ Improved error handling
```

## Review before launch

The examples above are a manual clarity checklist, not a numeric scoring system.
The public distribution does not provide a separate prompt-lint CLI. Use
`Skills/pulse/references/drop-brief-template.md` and the current checks:

```bash
python3 N5/scripts/build_contract_check.py <build-slug>
python3 Skills/pulse/scripts/pulse.py validate <build-slug>
python3 Skills/pulse/scripts/pulse.py grill <build-slug>
```

Read their actual output and resolve failures. Passing structure checks does not
replace reviewing assumptions, ambiguity, dependencies and acceptance scenarios.
