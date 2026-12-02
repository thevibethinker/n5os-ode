---
created: 2026-09-08
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# workspace

## Trigger

When work involves workspace files, durable artifacts, protected paths, `Sites/`, `Skills/`, data files, repository hygiene, Git state, or persona/rule edits.

## Required behavior

For cleanup, moves, or deletion commits, load `N5/prefs/system/preservation-policy.md`. Age, generated status, and filenames never establish disposal authority. Use the preservation gate (`N5/scripts/preservation_gate.py`); retain meaningful and uncertain material.

Use the N5 Boot Kernel. Load `WORKSPACE_MAP.md` first, then only the relevant local `AGENTS.md` / `POLICY.md` / skill or system policy. Decide session state via `N5/SESSION_STATE_POLICY.md`; do not force it for trivial work. Before destructive or bulk operations, check `.n5protected` (`python3 N5/scripts/n5_protect.py check <path>`), use dry runs, and ask when ambiguous. For Git branch, remote or pull-request mutations, load `Documents/System/Maintainer-Playbook.md` and announce the exact action, target and whether it is local or remote. Verify actual file types before format-specific tools. Before editing persona files or host prompts, load `N5/personas/README.md`; preserve conflicts and do not mark anything synced before readback verifies it.
