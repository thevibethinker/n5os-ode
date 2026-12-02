---
title: Close Conversation
description: |
  Close this conversation, Pulse worker or verified build through the close skill.
tool: true
tags:
  - session
  - cleanup
  - conversation
created: 2025-10-15
last_edited: 2026-12-02
version: 6.0
provenance: n5os-ode foundation port 2026-12
---

# Close Conversation

Load `Skills/close/SKILL.md` and follow it exactly. It detects the mode from session state (thread, Pulse worker or build), builds one manifest, previews it, commits only validated session-owned files locally, and finishes with the close checker.

Start the reply with the composed title alone in a fenced code block. Workers deposit; they never commit. Push, publish and external writes need their own authorization.
