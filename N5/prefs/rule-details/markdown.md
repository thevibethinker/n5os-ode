---
created: 2026-09-08
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# markdown

## Trigger

Always, when creating a markdown document.

## Required behavior

Include YAML frontmatter:

```yaml
---
created: YYYY-MM-DD
last_edited: YYYY-MM-DD
version: X.Y
provenance: <conversation_id or agent_id>
---
```

The `provenance` field traces which conversation or agent generated the file. Files published outside the workspace should carry a public-safe provenance (a project or release name), not a private conversation identifier.
