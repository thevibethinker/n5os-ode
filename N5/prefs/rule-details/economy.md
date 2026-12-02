---
created: 2026-09-08
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# economy

## Trigger

When designing or running background workflows, message or task processing, or child-session (`/zo/ask`) fan-out.

## Required behavior

Minimize paid child sessions: use deterministic code for polling, parsing, bookkeeping and validation; batch compatible model work and skip unchanged or empty inputs. Preserve source privacy and action-approval boundaries. Do not launch extra workers merely to plan, report status, or test when local inspection or offline fixtures suffice. State planned live-call counts and distinguish call attempts from measured billing.

## Deterministic-first gate

Before choosing an AI session, a model call, or a new automation for any background, scheduled, or pipeline step, first check whether plain code can do it: a script, a service, or a scheduled job without a model. Use a model only when the step needs judgment that rules cannot express, and say which deterministic option was considered and why it was insufficient.

Exception: classification tasks may stay semantic; a classifier is not a reason to build a rule engine.

## Launch admission and uncertain execution

Do not spawn extra AI sessions unless the owner explicitly requests delegation or an existing workflow has a fixed documented budget. Every scripted `/zo/ask` must use `N5/lib/zo_ask.py` (`ask` or `admitted_attempt`); defer uncovered calls. Never bypass a cap with raw HTTP, new caller names, alternate credentials or recursive workers. No automatic relaunch after uncertain execution. Model routing and caps: `N5/prefs/operations/zo-ask-model.md`.
