---
created: 2026-03-17
last_edited: 2026-12-02
version: 2.1
provenance: n5os-ode foundation port 2026-12
---

# Root Workspace Policy

Only the folders and files below belong at the workspace root. Anything else is misplaced. A more specific local `POLICY.md` governs inside its own folder.

## Allowed Top-Level Directories

| Directory | Purpose | Install profile |
|-----------|---------|-----------------|
| `Company/` | Shared company records, company contract and namespaced private pack files | company |
| `Documents/` | Documents, drafts, deliverables and system references | all |
| `Integrations/` | Integration-specific code, adapters and service glue | all |
| `Knowledge/` | Curated knowledge artifacts | all |
| `Lists/` | Managed list-style databases and list policies | all |
| `N5/` | N5OS scripts, configs, data, builds and system docs | all |
| `Projects/` | Project folders that are not sites, skills, research or builds | all |
| `Prompts/` | Reusable prompt artifacts and prompt contracts | all |
| `Records/` | Processed records (meetings, projects) | all |
| `Research/` | Research artifacts and investigations | all |
| `Scratch/` | Ephemeral scratch work | all |
| `Services/` | Managed service notes and service-local material | all |
| `Sites/` | Canonical website and web app projects | all |
| `Skills/` | Reusable workflows and local integrations | all |
| `Trash/` | Items removed but kept for recovery | all |
| `Personal/` | The owner's personal files and records | personal |
| `docs/` | Ode reference documentation installed with the release | all |
| `scripts/` | Ode utility scripts installed with the release | all |
| `.ode/` | Installer state: installed manifest, receipts and stamps (do not edit by hand) | all |

`Personal/` belongs to a personal installation and is omitted from company installs. On a shared company machine, keep company business records under `Company/`; every member who can use the machine may be able to read them. Core operating documents and tooling retain their declared paths above. The company contract governs within `Company/`, and private pack files stay within `Company/Packs/`.

## Allowed Top-Level Files

| File | Purpose |
|------|---------|
| `AGENTS.md` | Shared workspace constitution |
| `CLAUDE.md` | Claude Code adapter |
| `CODEX.md` | Codex adapter |
| `POLICY.md` | This file |
| `WORKSPACE_MAP.md` | Fast navigation index |
| `SOUL.md` | Workspace identity and tone, filled in during personalization |
| `README.md` | Repository readme |
| `CHANGELOG.md` | Ode release notes |
| `BOOTLOADER.prompt.md` | Ode setup prompt |
| `PERSONALIZE.prompt.md` | Ode personalization prompt |
| `WALKTHROUGH.prompt.md` | Ode guided tour |
| `LICENSE` | Repository license |
| `.n5protected` | Protection marker |
| `.gitignore` | Git ignore rules |

## Rules

1. **No loose files at root.** Scripts → `N5/scripts/`. Data → the matching domain folder. Company business documents and records → `Company/`; other documents → `Documents/`.
2. **No new top-level directories** without explicit permission from the owner.
3. **No temp/working files at root.** Use `Scratch/` or the conversation workspace for ephemeral work.
4. **Conversation artifacts stay in conversation workspaces**, not at root.
5. **Before creating anything at the root,** list the root (`ls -la`) and check this table.

## Enforcement

No automatic audit ships with Ode. Placement is checked by the session that creates the file and during maintainer cleanup (`Documents/System/Maintainer-Playbook.md`).
