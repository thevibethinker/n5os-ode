---
created: 2026-12-02
last_edited: 2026-12-02
version: 2.0
provenance: ode-core generic reference repair
---
# Closure triggers

For “close”, “wrap up”, or “done for now”, use `Skills/close/SKILL.md` in the
current conversation, worker or build mode. `Skills/thread-close/SKILL.md` and
`Skills/drop-close/SKILL.md` are compatibility entry points. Follow the close
contract and explicit finalization gate; closing a worker never completes its
parent build.

For “export”, “AAR”, or “continue in a new thread”, prepare the requested summary
or handoff through the same close workflow. Preserve unresolved tasks and
verification limits. An export request alone does not authorize publishing,
external messaging or marking unfinished work complete.

There is no separate required recipe database or legacy thread-export command
in the base distribution. Read the current close skill instead of reconstructing
an absent legacy launcher.
