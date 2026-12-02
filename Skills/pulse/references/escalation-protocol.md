---
created: 2026-01-24
last_edited: 2026-12-02
version: 3.0
provenance: n5os-ode foundation port 2026-12
---

# Escalation Protocol

Pulse surfaces escalations through `STATUS.md` and `RECOVERY_LOG.jsonl` only.
It records escalation state only in files/logs/status output. The operator reviews build state by reading
`STATUS.md`, `RECOVERY_LOG.jsonl`, validation artifacts, and terminal output.

## Escalation Events

| Event | Severity | STATUS.md / Log Line |
|-------|----------|----------------|
| Build started | INFO | `[PULSE] Build {slug} STARTED. {n} Drops queued.` |
| Build complete | INFO | `[PULSE] Build {slug} COMPLETE. {n}/{n} Drops. Ready for review.` |
| Drop failed Filter | HIGH | `[PULSE] {slug} D{x.y} FAILED: {reason}. Review needed.` |
| Drop dead (15min) | HIGH | `[PULSE] {slug} D{x.y} DEAD. No response in 15min. Forensics spawned.` |
| All Drops in Stream dead | CRITICAL | `[PULSE] {slug} Stream {n} DEAD. Build halted. Intervention required.` |
| Build blocked | CRITICAL | `[PULSE] {slug} BLOCKED. No Drops can advance. Human needed.` |
| Learning Drop ready | INFO | `[LEARN] {slug} L{x.y} ready: {concept}. Open when ready.` |
| Wave Review | INFO | `[REVIEW] {slug} Wave {n} complete. Quick review ready.` |
| Decision Point | INFO | `[DECIDE] {slug} DP-{n}: {question}. Options ready.` |

## Recovery Events (Smart Sentinel)

| Event | Severity | STATUS.md / Log Line |
|-------|----------|----------------|
| Drop auto-retried (R1/R2) | INFO | `[RECOVERY] {slug} {drop_id} auto-retried ({n}/{max})` |
| Drop retry exhausted | HIGH | `[RECOVERY] {slug} {drop_id} retries exhausted — needs manual review` |
| Drop needs AI judgment (R3) | HIGH | `[RECOVERY] {slug} {drop_id} content error — needs judgment` |
| Wave death (R4) | CRITICAL | `[RECOVERY] {slug} BLOCKED — all Wave {wave} drops failed` |
| Build stale (R5) | HIGH | `[RECOVERY] {slug} stale — no progress in >{n} min` |

### Recovery vs Escalation

All events are logged to `RECOVERY_LOG.jsonl` and surfaced in `STATUS.md`.
There are no outbound notifications — the operator reviews `STATUS.md` to see
escalation-level events (R3, R4, R5, retry exhausted). Auto-retries (R1, R2)
are logged quietly and only stand out once they exhaust.

## Log Message Guidelines

1. **Be terse.** Keep STATUS.md lines scannable.
2. **Include slug and drop_id.** The operator needs to know what to look at.
3. **Include actionable info.** What needs to be done?
4. **No spam.** Batch multiple events if they occur within 60 seconds.

## Batching Rules

If multiple events occur within 60 seconds:
```
[PULSE] {slug} BATCH:
- D1.1 FAILED: reason
- D1.2 DEAD
- D1.3 COMPLETE
Review needed.
```

## Do Not Escalate

- Drop completed successfully (logged, not surfaced as escalations)
- Drop spawned (logged, not surfaced as escalations)
- Routine tick with no state change
- Learning Drop completion (deposit captures this)
- Understanding bank updates (logged, not escalated)

## Implementation

Outbound notification delivery was removed on 2026-06-15. Future escalation should remain log/file/status based unless a new channel is explicitly designed, reviewed, and approved.
Escalation state is not pushed anywhere — it lives entirely in:

- `N5/builds/{slug}/STATUS.md` — current build state and escalation lines
- `N5/builds/{slug}/RECOVERY_LOG.jsonl` — append-only recovery action log

## Owner's Response Options

When the owner receives an escalation, they can:

1. **Check STATUS.md** — Refresh `N5/builds/{slug}/STATUS.md` in Zo
2. **Manual intervention** — Open new conversation, paste failed Drop brief, debug
3. **Stop build** — `python3 Skills/pulse/scripts/pulse.py stop {slug}`
4. **Resume** — `python3 Skills/pulse/scripts/pulse.py resume {slug}`
5. **Ignore** — If non-critical, let Pulse continue

## Forensics on Dead Drop

When a Drop is marked dead (15min timeout):
1. Forensics worker spawns automatically
2. Forensics checks the Drop's conversation workspace
3. Forensics writes report to `deposits/{drop_id}_forensics.json`
4. Report includes: last known state, any partial artifacts, likely cause
