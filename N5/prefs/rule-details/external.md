---
created: 2026-09-08
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode foundation port 2026-12
---
# external

## Trigger

When work may mutate external state: outbound messages, calendars, tasks, schedules, services, ports, hosted or public surfaces, publishing, relays, or automations.

## Required behavior

Load `N5/prefs/operations/external-action-routing.md` and the matching policy it names before writing. Require an explicit target, account and destination for every write. For scheduled agents, list existing agents first and check for overlap. Ask before irreversible or ambiguous actions. Verify the actual result before claiming success, and do not retry an ambiguous write blindly.
