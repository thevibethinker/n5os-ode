---
created: 2026-07-03
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12
---

# Persona files

`N5/personas/` is the source of truth for Ode's eleven persona prompts. Host personas on Zo are installed from these files.

## Files

- `registry.json` maps each persona's stable key (`slug`) to its prompt file, display name and version. The `id` field is a routing token such as `PERSONA_ID_BUILDER`, not a host ID.
- `*.md` files hold one persona each: editorial front matter, then the prompt body. Only the body (everything after the closing `---`) is sent to the host.
- `.snapshots/` is reserved for local backups.

## How personas reach the host

The installer (`bash install.sh --target DIR --adapter zo --zo-namespace NAME`) creates each persona from its body and records a stamp per key (`persona/<slug>`). Front-matter edits alone never change the host prompt. Routing tokens in installed rules are bound to the created host IDs.

Zo's persona editor merges edits rather than replacing a prompt exactly. The installer therefore refuses to update an existing host persona and reports it for reconciliation; it never deletes and recreates a persona. To reconcile: compare the host prompt with the file body, decide which content to keep, edit one side so they match, and confirm by reading the host prompt back. Do not mark a persona synced before that readback.

## Editing workflow

1. Edit the body in the file. Keep `name`, `slug` and `char_count` (body length in characters) consistent with `registry.json`.
2. Run the offline checks below.
3. Apply the change on the host by hand or through a supported exact edit, then read it back.

## Checks

```bash
python3 N5/scripts/persona_sync.py check
python3 N5/scripts/persona_sync.py --self-test
python3 N5/scripts/startup_coherence_check.py
```

`persona_sync.py export`, `diff` and `push` need a live host and real persona IDs; Ode installs do not need them.
