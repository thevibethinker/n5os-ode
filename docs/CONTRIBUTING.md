---
created: 2026-01-18
last_edited: 2026-12-02
version: 1.0
provenance: n5os-ode
---

# Contributing to N5OS Ode

## Getting Started

1. Fork the repository
2. Clone to your Zo workspace
3. Run the bootloader: `@BOOTLOADER.prompt.md`

## Development Guidelines

### File Changes

- All markdown files need YAML frontmatter (created, last_edited, version, provenance)
- Scripts should have `--help` support
- Test changes locally before committing

### Code Style

- Python: Follow PEP 8
- Markdown: Use consistent heading levels

### Commit Messages

Format: `<type>: <description>`

Types:
- `feat` — New feature
- `fix` — Bug fix
- `docs` — Documentation
- `refactor` — Code restructure
- `chore` — Maintenance

### Pull Requests

1. Create a feature branch
2. Make changes
3. Run `python3 N5/scripts/validate_repo.py`
4. Submit PR with description

## Synchronization and publication

Inspect the current branch, remote state and local diff before integrating
changes. Do not pull over conflicting local work. Run the release checks:

```bash
python3 ci/check_release.py all
python3 ci/test_checks.py
```

A passing gate does not authorize a public push. Review the scoped diff and
configured identity, and obtain any required publication approval. Do not rewrite
history or reset local work as routine recovery; preserve evidence and use an
explicitly approved recovery plan.
