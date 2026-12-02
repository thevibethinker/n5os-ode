---
created: 2026-12-02
last_edited: 2026-12-02
version: 2.0
provenance: ode-core generic reference repair
---
# File creation

Read `POLICY.md`, the target directory's policy and applicable protection markers
before writing. Choose an existing project location from `WORKSPACE_MAP.md`.
Temporary work belongs in the conversation workspace. Declare durable outputs
and their intended destination before creating them.

Inspect any existing destination and relevant source before editing. Preserve
source inputs; write transformed versions separately. Check the actual resolved
path, parent directories, symlinks, permissions and conflicting writers. The
shipped protection check is:

```bash
python3 N5/scripts/n5_protect.py check <target-path>
```

It checks protection, not every placement or overwrite risk. There is no bundled
automatic sandbox-path validator. Apply these checks explicitly; never claim
that a missing tool validated a write. Runtime and temporary directories do not
bypass privacy, approval or preservation rules.

Use `N5/SESSION_STATE_POLICY.md` to decide whether state tracking is needed.
For tracked builds, record artifact scope in the approved brief and close
manifest. Do not force session-state creation for an otherwise small edit.

Use a dry run for bulk or destructive transformations. Read back changed bytes
and run appropriate checks. Follow `N5/prefs/system/preservation-policy.md` for
moves/removals and `Skills/close/SKILL.md` for final artifact dispositions.
