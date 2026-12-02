---
name: pulse
description: |
  Automated build orchestration system. Spawns headless Zo workers (Drops) in parallel Waves,
  monitors health, gates completed Deposits on an independent helper review, and handles dead Drops.
  Supports sequential Streams within Waves. Replaces manual Build Orchestrator for unattended execution.
metadata:
  author: n5os-ode
  created: 2026-01-24
  last_edited: 2026-12-02
  version: 2.3
  provenance: n5os-ode foundation port 2026-12
created: 2026-12-02
last_edited: 2026-12-02
version: 1.1
provenance: ode-core generic reference repair
---

# Pulse: Automated Build Orchestration

## Launch policy

Plan in the current session; execute approved Drops through the guarded Pulse runner. Model names are installation configuration. A build's `execution_model` in `meta.json` wins, then `ZO_ASK_MODEL_NAME`, then `execution_model` in `config/pulse_v2_config.json`, then `ZO_ASK_DEFAULT_MODEL`; the shipped `inherit` omits the model so Zo uses the account default. `planning_model` records the planning session's model and is not used to launch. Decompose only when independent work justifies separate sessions; batch related tasks. Workers may not spawn further AI workers.

## In-worker helpers and review gate

Workers may start up to 3 harness-native helpers (Claude Code Agent/Task, Codex `spawn_agent`, or equivalent): an optional read-only explorer, a required fresh reviewer, and a re-reviewer after fixes. Helpers never start helpers, `/zo/ask`, CLI agent sessions or external actions; models without a helper tool review inline and say so. A `complete` deposit from a Drop stamped `review_protocol` passes only with a valid `reviews/<drop>.json` whose file hashes match (`scripts/pulse_helpers.py`). Mechanical downstream impacts update pending briefs automatically; scope impacts set `plan_hold` until `pulse_helpers.py release`. An optional Telegram summary per Drop that changed the plan goes to the owner when `helper_review.notify` is true (default false). Config: `helper_review` in `config/pulse_v2_config.json`; build meta `helper_review: "off"` disables. Details: `references/helper-review-protocol.md`.

All automated worker requests use the shared admission ledger: 50 attempts/day aggregate, 12/day for Pulse workers and 2/day for planning (defaults; `N5/config/zo_ask_budget.json` overrides). Default simultaneous Pulse launches are 2 per build. One transport attempt per worker invocation; no automatic recovery retry or fallback to the host model. Failed/uncertain executions require operator review before an explicit retry. Budget refusal leaves work incomplete; do not bypass it. Automatic AI sentinel creation and tidying swarms are disabled. Run mechanical checks and review evidence in the current session.

These settings supersede automatic-recovery examples below. Old `meta.model` values are ignored; an explicit `execution_model` is the workflow override. Native scheduled root sessions and raw transports not using the shared gate are outside the enforced count. See `N5/prefs/operations/zo-ask-model.md`.

## Overview

Pulse orchestrates complex builds by:
1. **Spawning Drops** (workers) via `/zo/ask` API (or generating launchers for manual Drops)
2. **Monitoring** for deposits, timeouts, failures
3. **Gating** deposits on mechanical validators and an independent helper review
4. **Checkpoint verification** at strategic quality gates
5. **Surfacing issues** via STATUS.md and recovery logs (the only optional notification is the helper-review summary)
6. **Finalizing** with safety checks, integration tests, and learning harvest

## Terminology (Flow Metaphor)

| Term | Meaning |
|------|---------|
| **Build** | The complete orchestrated work |
| **Wave** | Parallel execution round — a hard barrier; Wave N+1 cannot start until all blocking Drops in Wave N are complete |
| **Stream** | Sequential workflow within a Wave — Drops in a Stream run in order (D1.1 → D1.2 → D1.3) |
| **Drop** | Individual worker/task — one conversation's worth of context |
| **Checkpoint** | Strategic quality gate verifying cross-Drop consistency |
| **Deposit** | Worker's completion report (JSON in `deposits/`) |
| **Review gate** | Independent helper review a `complete` deposit must pass |
| **Dredge** | Forensics worker for dead Drops |
| **Launcher** | Generated markdown file for manual Drops with paste-ready prompt |
| **Jettison** | Connected-but-independent build spawned as tangent off-ramp |
| **Lineage** | Parent-child relationship graph between builds |

### Execution Model

```
Wave 1 (barrier)
├── Stream 1: D1.1 → D1.2 → D1.3  (sequential)
├── Stream 2: D2.1 → D2.2         (sequential, parallel to Stream 1)
└── Stream 3: D3.1                (parallel to Streams 1 & 2)

    ↓ (all blocking Drops in Wave 1 must complete)

Wave 2 (barrier)
├── Stream 1: D1.4 → D1.5
└── Stream 2: D2.3
```

- **Waves are hard barriers**: No Drop from Wave 2 spawns until all blocking Drops in Wave 1 are complete.
- **Streams are sequential**: Within a stream, D1.2 waits for D1.1 to complete.
- **Streams run in parallel**: D1.1 and D2.1 can run simultaneously (same Wave, different Streams).

## Quick Start

```bash
# Contract gate (required before start)
python3 N5/scripts/build_contract_check.py <slug>

# Validate plan before starting (recommended)
python3 Skills/pulse/scripts/pulse.py validate <slug>

# Stress-test build assumptions before starting
python3 Skills/pulse/scripts/pulse.py grill <slug>

# Check build status
python3 Skills/pulse/scripts/pulse.py status <slug>

# Start automated orchestration
python3 Skills/pulse/scripts/pulse.py start <slug>

# Manual tick (for testing)
python3 Skills/pulse/scripts/pulse.py tick <slug>

# Render worker implementation notes
python3 Skills/pulse/scripts/pulse.py notes <slug>

# Review worker deviations before adapting later waves
python3 Skills/pulse/scripts/pulse.py review-wave <slug>

# Accept a flagged quality-gate result after evidence review (only with an installed adapter; see "Optional quality-gate adapter")
python3 Skills/pulse/scripts/pulse.py approve-quality <slug> <drop_id> --actor '<reviewer>' --reason '<evidence-based reason>'

# Stop gracefully
python3 Skills/pulse/scripts/pulse.py stop <slug>

# Resume stopped build
python3 Skills/pulse/scripts/pulse.py resume <slug>

# Post-build finalization
python3 Skills/pulse/scripts/pulse.py finalize <slug>

# Launch a manual Drop (prints launcher content)
python3 Skills/pulse/scripts/pulse.py launch <slug> <drop_id>

# Retry a failed Drop (reset + update brief)
python3 Skills/pulse/scripts/pulse.py retry <slug> <drop_id> --reason "Why it failed"

# Create jettison (off-ramp build)
pulse jettison "<task>" [--from <parent>] [--type <type>]

# View build lineage DAG
pulse lineage [<slug>] [--format tree|json]
```

## Required Contract Gate

Before starting any Pulse build, both checks must pass:

```bash
python3 N5/scripts/build_contract_check.py <slug>
python3 Skills/pulse/scripts/pulse.py validate <slug>
python3 Skills/pulse/scripts/pulse.py grill <slug>
```

If either command fails, do not run `start` yet. Fix missing artifacts first (`PLAN.md`, `meta.json`, and drop briefs in `drops/`).

## Grill Gate

`grill` is the pre-build interrogation gate. It has broad latitude to inspect
the build folder, referenced workspace paths, existing skills, architecture
patterns, validators, and graph-risk output. It should auto-answer anything the
workspace can answer and ask only for real orchestrator decisions: authority,
priority, product intent, irreversible scope, or unresolved path/contract drift.

The report is written to:

```bash
N5/builds/<slug>/artifacts/GRILL_GATE.md
N5/builds/<slug>/artifacts/grill_gate.json
```

Use the report to fix the plan and briefs before `start`. If `grill` exits
non-zero, treat that as a "do not start yet" signal unless the owner explicitly
overrides it.

## Implementation Notes

Workers must report deterministic implementation-note fields in their deposit.
Pulse records the fields into locked append-only JSONL and renders Markdown for
the orchestrator:

```bash
N5/builds/<slug>/implementation_notes.jsonl
N5/builds/<slug>/IMPLEMENTATION_NOTES.md
```

Workers do not directly edit `IMPLEMENTATION_NOTES.md`; concurrent Markdown
append is collision-prone. Deposits should include:

- `files_touched`: exact workspace-relative files created or modified.
- `plan_deviations`: changes from assigned plan, brief, task order, or success criteria.
- `schema_deviations`: changes to data shapes, deposit formats, config keys, API contracts, or compatibility behavior.
- `assumption_changes`: assumptions made, invalidated, or discovered during execution.
- `scope_deviations`: out-of-brief work or extra files touched because the brief was incomplete.
- `collision_risks`: files, interfaces, or decisions likely to conflict with parallel Drops.
- `followup_required`: concrete orchestrator actions needed before later waves proceed.

Examples:

- Plan deviation: "Implemented locked JSONL notes instead of direct Markdown append because concurrent workers can collide."
- Schema deviation: "Added optional `collision_risks[]` to deposits; older deposits remain valid with empty defaults."
- Assumption change: "Assumed all target files existed; discovered a referenced review script is missing."
- Scope deviation: "Touched `pulse.py` routing in addition to the notes module so operators can render notes."
- Collision risk: "D2 and D4 both modify `Skills/pulse/scripts/pulse.py`; orchestrator should sequence router edits."
- Follow-up required: "Review this before spawning Wave 2 because D3 depends on the new deposit fields."

The orchestrator owns adaptation. Workers may read prior notes for context and
propose plan updates in `followup_required`, but they should not independently
rewrite future plans. The orchestrator reviews `IMPLEMENTATION_NOTES.md`, then
updates `PLAN.md`, Drop briefs, sequencing, or status centrally.

## Plan Validation

**Principle (from Theo):** Plans are context vehicles, not spec documents. An incomplete plan means the model will guess, and guessing compounds errors across Drops.

Before starting any build, validate the plan is complete:

```bash
python3 Skills/pulse/scripts/pulse.py validate <slug>
```

The validator checks for:
- **Unfilled placeholders** (`{{PLACEHOLDER}}`, `TODO:`, etc.)
- **Missing required sections** (Objective, Open Questions, Phase 1, Success Criteria)
- **Empty sections** (headers without content)
- **Missing Scenarios** — Drop briefs without a `## Scenarios` section get warnings
- **Spec completeness** — Drops with `spawn_mode: auto` but `spec_completeness: partial|ambiguous` get warnings
- **Warnings** (unchecked open questions, stale plans >14 days)

A build should NOT start until validation passes. The `start` command does NOT enforce this automatically — you must run `validate` first.

**Pre-build workflow (mandatory):**
1. Run spec-writing skill to extract scenarios from intent (`Skills/spec-writing/SKILL.md`)
2. Run pulse-interview to decompose into Streams/Drops
3. Architect creates plan with scenarios distributed into Drop briefs
4. Optionally write holdout scenarios in `holdout_scenarios/`
5. Validate plan
6. Start build

## Design Context Integration (teach-impeccable)

For builds with frontend/design work, the validator checks for `.impeccable.md` in the target project directory. This is a **soft gate** — it recommends but does not block.

**How it works:**
1. `validate` scans Drop titles and briefs for design/frontend keywords (ui, layout, styling, component, aesthetic, etc.)
2. If design work is detected, it looks for `Sites/` path references in the plan and briefs
3. It checks whether `.impeccable.md` exists in the referenced project directory
4. Reports a recommendation in the `🎨 Design Context` section of the validation output

**If `.impeccable.md` is missing:**
Run `Skills/teach-impeccable/SKILL.md` on the target project before briefing design Drops. This captures brand personality, aesthetic direction, and design principles in a persistent file that can be injected into Drop briefs.

**If `.impeccable.md` exists:**
Inject its content into design-related Drop briefs as shared context so all workers have the same aesthetic guardrails.

**Not a blocker:** Builds can proceed without design context. The recommendation surfaces during `validate` so you can make an informed choice.

## Required Graph Review For Refactor Drops

If a Drop will modify shared code in `N5/`, `Skills/`, `Prompts/`, or `Integrations/`, the brief should include a graph-review pre-check using `file 'N5/prefs/operations/dependency-graph-review.md'`.

Minimum sequence:

```bash
python3 Skills/codebase-graph/scripts/query.py index
python3 Skills/codebase-graph/scripts/query.py review <target>
```

If the review is `HIGH`, also run:

```bash
python3 Skills/codebase-graph/scripts/query.py rdeps <target>
```

Use the result to narrow scope or split the work into staged Drops before editing a shared hub.

## Retry Failed Drops

**Principle (from Theo):** If output is bad, don't keep appending corrections. Revert and restart with corrected input.

When a Drop fails or produces bad output:

```bash
# Reset Drop and optionally explain why
python3 Skills/pulse/scripts/pulse.py retry <slug> <drop_id> --reason "Missed the auth requirements"
```

The retry command:
1. Archives the old deposit (preserves history)
2. Resets Drop status to `pending`
3. Appends retry context to the brief (if `--reason` provided)
4. Increments retry counter

This gives the model a clean slate with better context rather than compounding errors by appending fix requests to a polluted history.

## Manual Drops & Launchers

Some Drops need human oversight — close prompting control, high-risk changes, or work requiring the owner's judgment.

### spawn_mode Options

| Mode | Behavior | Use When |
|------|----------|----------|
| `auto` (default) | Pulse spawns via `/zo/ask` headless | Standard automated execution |
| `manual` | Pulse generates launcher, waits for the owner to execute | High-risk, requires judgment, voice-sensitive |

### Automatic Recommendation

If a Drop's `spawn_mode` is not explicitly set, Pulse analyzes the brief and recommends:
- **Manual** if brief contains: "preferences", "voice protocol", "HITL", "requires owner review", "brand voice", "ask the owner", "judgment", "sensitive"
- **Auto** otherwise

The recommendation is stored as `spawn_recommendation` and applied if no explicit mode is set.

### Manual Drop Workflow

1. **Tick detects ready Drop with `spawn_mode: manual`**
2. **Launcher generated** at `N5/builds/<slug>/launchers/<drop_id>.md`
3. **Status set to `awaiting_manual`**
4. **STATUS.md updated** with:
   ```
   ## Awaiting Manual (1)
   - [ ] D1.2 → run: `python3 Skills/pulse/scripts/pulse.py launch <slug> D1.2`
   ```
5. **The owner runs the launch command** (or opens launcher file directly)
6. **The owner pastes prompt into new thread**, executes, writes deposit
7. **Next tick detects deposit**, runs Filter, advances

### Launcher File Format

```markdown
# Launcher: my-build / D1.2

## Paste into a new thread

```text
Load and execute: file 'N5/builds/my-build/drops/D1.2-voice-sensitive-task.md'

When complete, write deposit to:
file 'N5/builds/my-build/deposits/D1.2.json'
```

## After you finish

- Confirm the deposit exists at the path above.
- Then run:
  - `python3 Skills/pulse/scripts/pulse.py tick my-build`
  - (or run periodic tick via your scheduler of choice)
```

## blocking Field (Non-Blocking Drops)

By default, all Drops are **blocking** — the next Wave cannot start until they complete.

Set `blocking: false` on a Drop to make it **non-blocking**:
- The Drop still runs and is tracked
- But it does NOT hold up Wave advancement
- Useful for: logging, notifications, optional enrichment, async cleanup

```json
{
  "drops": {
    "D1.1": { "name": "Core work", "wave": "W1", "blocking": true },
    "D1.2": { "name": "Send notification", "wave": "W1", "blocking": false }
  }
}
```

Wave 2 can start once D1.1 completes, even if D1.2 is still running.

**STATUS.md** explicitly surfaces non-blocking Drops so nothing is silently left behind.

## meta.json Structure (v3)

```json
{
  "schema_version": 3,
  "slug": "my-build",
  "title": "Build Title",
  "build_type": "code_build",
  "status": "pending",
  "model": "inherit",
  "model_policy": "inherit_parent_conversation_unless_explicitly_overridden",
  "launch_mode": "orchestrated|manual|jettison",
  "delegate_only": false,
  "first_wins": false,
  "hypothesis_group": [],
  "broadcasts": [],
  "task_pool": {
    "enabled": false,
    "tasks": [],
    "max_concurrent_claims": 4,
    "worker_drops": []
  },
  
  "waves": {
    "W1": ["D1.1", "D1.2", "D2.1"],
    "W2": ["D1.3", "D2.2"]
  },
  "active_wave": "W1",
  
  "drops": {
    "D1.1": {
      "name": "Task name",
      "stream": 1,
      "order": 1,
      "depends_on": [],
      "spawn_mode": "auto",
      "blocking": true,
      "status": "pending"
    },
    "D1.2": {
      "name": "Voice-sensitive task",
      "stream": 1,
      "order": 2,
      "spawn_mode": "manual",
      "blocking": true,
      "status": "pending"
    }
  },
  
  "lineage": {
    "parent_type": "build|jettison|conversation|null",
    "parent_ref": "slug or convo_id",
    "parent_conversation": "convo_id",
    "moment": "description",
    "branched_at": "ISO timestamp"
  }
}
```

`model: "inherit"` means Pulse should use the current/parent Zo UI model for spawned Drops. Set a concrete model only for an explicit workflow override, and surface that override in `meta.json`, drop frontmatter, or the CLI invocation.

<!-- VERSIONING / MIGRATION NOTE -->

### Legacy Compatibility

Builds with `currents` or `current_stream`/`total_streams` (schema v1/v2) still work:
- Pulse normalizes them in-memory
- No migration required for old builds
- New builds should use `waves` schema

## Build Folder Structure

```
N5/builds/<slug>/
├── meta.json           # Build state (status, drops, waves)
├── STATUS.md           # Human-readable progress dashboard
├── BUILD_LESSONS.json  # Build-specific learnings
├── INTEGRATION_TESTS.json  # Test definitions
├── INTEGRATION_RESULTS.json  # Test results
├── FINALIZATION.json   # Post-build report
├── drops/              # Drop briefs
│   ├── D1.1-task-a.md
│   ├── D1.2-voice-task.md
│   └── D2.1-combine.md
├── deposits/           # Completion reports
│   ├── D1.1.json
│   ├── D1.1_filter.json
│   └── D1.1_forensics.json  (if dead)
├── launchers/          # Manual drop launchers (auto-generated)
│   └── D1.2.md
├── holdout_scenarios/  # Hidden acceptance scenarios (not visible to workers)
│   └── D1.1_holdouts.yaml
├── context/            # Pyramid summary context files (for large builds)
│   ├── overview.md
│   └── D1.1-context.md
└── artifacts/          # Build outputs
```

## Jettison Launch Mode

Jettisons are **off-ramp builds** — when you hit a tangent worth pursuing without derailing your current thread.

Jettison is not automatically a Git branch. Use the existing conversation workspace or `N5/builds/<slug>/` for exploratory work by default. Create a Git branch only when the jettison will change shared source, runtime behavior, `Sites/`, deployed skills, schema/data contracts, public/canonical outputs, or another risky surface that needs isolated review.

Before creating or switching a branch/worktree for Pulse or jettison work, run:

```bash
python3 N5/scripts/n5_git_context_check.py --intent "<build or jettison intent>"
```

Respect the disposition: `main-ok` stays on `main`, `branch-required` uses a scoped feature branch, `worktree-required` uses a separate worktree, and `blocked` pauses until dirty state is classified.

### When to Use

- Debugging issue surfaces mid-build that needs isolated investigation
- Interesting idea emerges that deserves its own exploration
- Current task has a prerequisite that should be handled separately
- You want to branch off without losing the parent context

### Command Syntax

```bash
# Basic jettison
pulse jettison "fix the rate limiting issue"

# Explicit parent build
pulse jettison "debug the API" --from adhd-todo-research

# Explicit type (overrides auto-detection)
pulse jettison "explore gamification approaches" --type research

# Custom moment description
pulse jettison "handle auth edge case" --moment "Discovered during D1.2 execution"
```

### Type Auto-Detection

| Keywords | Detected Type |
|----------|---------------|
| fix, bug, debug, error, refactor | `code_build` |
| research, explore, investigate, analyze | `research` |
| draft, write, content, blog, email | `content` |
| plan, design, architect, strategy | `planning` |
| (default) | `code_build` |

## Tick Runner (No Sentinel Dependency)

Pulse does not require a Sentinel agent. Orchestration runs directly via `start`, `tick`, and `status`.

### Recommended Operation

```bash
# Start one build
python3 Skills/pulse/scripts/pulse.py start <slug>

# Run periodic ticks from scheduler/cron if desired
python3 Skills/pulse/scripts/pulse.py tick <slug>

# Inspect progress
python3 Skills/pulse/scripts/pulse.py status <slug>
```

### Optional Scheduler Pattern

If you want unattended progression, schedule:

```bash
python3 Skills/pulse/scripts/pulse.py tick <slug>
```

every 3-5 minutes using your own scheduler.

### Recovery Behavior

Pulse recovery is handled in the orchestration loop:

- dead/failed drops are assessed during tick cycles
- retry counts are tracked in `meta.json`
- recovery actions are logged to `N5/builds/<slug>/RECOVERY_LOG.jsonl`

## Drop Heartbeats (Mid-Flight Progress)

**Problem this solves:** A Drop's deposit only appears when it *finishes*. Because
each Drop is one long blocking `/zo/ask` call, the orchestrator otherwise has no
signal between spawn and deposit — a Drop silently churning at minute 40 looks
identical to one that hung at minute 3. Liveness had to be inferred from process
PID + disk writes, and the only hard backstop is the 45-minute spawn timeout.

Heartbeats add a real progress channel. Each worker periodically reports where it
is; the orchestrator surfaces that in `STATUS.md` and warns when a Drop goes quiet.

### Worker side

The spawn prompt instructs every auto-spawned Drop to emit heartbeats. A worker
reports progress by running:

```bash
python3 Skills/pulse/scripts/pulse.py heartbeat <slug> <drop_id> \
  --pct <0-100> --phase "<short current step>" --note "<optional detail>"
```

It overwrites one small file at `N5/builds/<slug>/heartbeats/<drop_id>.json`
(atomic write). Cheap, never commits, never blocks. Workers should ping once at
start and at each meaningful step boundary (at least every ~5 minutes).

### Orchestrator side

Every `tick` reads heartbeats and:

- **STATUS.md → Running** shows each Drop's latest progress, e.g.
  `D3 (since 09:25) — 40% · writing chapel page (♥ 2m ago)`, or
  `D4 (since 09:00) — no heartbeat yet (41m since spawn)`. STATUS.md is refreshed
  every tick while any Drop is in flight (not only on state-change ticks), so the
  progress line and age counters stay current during quiet, healthy runs.
- **`pulse status <slug>`** prints a live `In progress (heartbeats)` block for
  running Drops and regenerates STATUS.md on demand.
- **Stall warning (warning-only):** if a Drop's heartbeat goes stale
  (> `DEFAULT_HEARTBEAT_STALE_SECONDS`, default 10 min) — or a heartbeat-enabled
  Drop emits none past the grace window (`DEFAULT_HEARTBEAT_GRACE_SECONDS`,
  default 8 min) — a `stall_warning` is logged to `RECOVERY_LOG.jsonl` and
  `stall_suspected` is stamped on the Drop. This is a **notice**, not a kill:
  the 45-minute spawn timeout remains the only hard backstop, so a Drop in a
  long legitimate tool call is never murdered on a heartbeat gap.

### Safety / compatibility

- **Absence of a heartbeat is neutral.** Drops spawned before this protocol (or
  that never emit) show "no heartbeat yet" and are never stall-flagged — existing
  PID/timeout recovery is unchanged for them.
- Warnings fire only on the **rising edge** (once per stall), so `RECOVERY_LOG`
  is not spammed while a Drop stays quiet.
- Reads are fully defensive: a missing or corrupt heartbeat file returns neutral
  and can never crash a tick.

## Parallel-wave suite-count audit caveat

Suite counts captured while parallel Drops are still writing are historical observations, not reproducible final-state evidence. A later Drop can add, remove, or modify tests before the Wave settles. Auditors must verify the integrated final tree and report its final-state suite result; do not treat differing mid-write counts from individual deposits as a regression by themselves.

## Lessons

The system-wide learnings store and its CLI are retired. Record lessons where they are used: the Drop deposit's `learnings` field (broadcast to later Drops), `DECISIONS.md` for decisions, and the build's after-action review at close.

## Optional quality-gate adapter

`scripts/pulse.py` can consult an evidence quality gate when a build sets `quality_gate.mode` in `meta.json`. This distribution ships no adapter, so keep the mode `off` (the default). Without an adapter, `shadow` records an `observe_error` and lets completions through, and `enforce` holds every completion in `quality_hold` (fail-closed). An installation that adds an adapter provides a `pulse_quality_gate` module beside `scripts/pulse.py` with `validate_completion(workspace, build_dir, drop_id, brief, transport=None, *, cached_only=False)`; `approve-quality` then records a managing-thread review of a flagged result.

## Forward Broadcast

Drops can share findings with subsequent Drops via the `broadcast` field in deposits.

### How It Works

1. Drop includes `broadcast` string in deposit JSON
2. Pulse collects all broadcasts from completed Drops
3. New Drops receive a "## Broadcasts from Prior Drops" section in their brief

### Deposit Schema

```json
{
  "drop_id": "D1.1",
  "status": "complete",
  "broadcast": "Auth tokens expire after 30 min—don't cache beyond that",
  ...
}
```

### Injected Format

```markdown
## Broadcasts from Prior Drops

These findings were shared by earlier Drops in this build:

- **D1.1:** Auth tokens expire after 30 min—don't cache beyond that
```

### Best Practices

- Keep broadcasts short (~500 chars max)
- Broadcast discoveries that affect other Drops
- Don't broadcast obvious things already in briefs

## Hypothesis Racing

For debugging or exploration builds where you want to test multiple theories in parallel.

### Enabling

In `meta.json`:

```json
{
  "first_wins": true,
  "hypothesis_group": ["D1.1", "D1.2", "D1.3"]  // optional
}
```

### Verdict Field

Racing Drops include `verdict` in their deposit:

```json
{
  "drop_id": "D1.2",
  "status": "complete",
  "verdict": "confirmed",
  "summary": "Theory confirmed: rate limit is client-side"
}
```

Valid verdicts: `confirmed`, `rejected`, `inconclusive`

### Behavior

- When a Drop deposits `verdict: "confirmed"`, other Drops in the race are marked `superseded`
- Superseded Drops are not spawned (if pending) or ignored (if running)
- Wave can advance once winner confirms — superseded Drops don't block

### Use Cases

- Debugging with multiple theories
- A/B testing approaches
- Finding the first working solution among alternatives

## Delegate-Only Mode

Prevents the orchestrator from directly editing code, keeping all work in Drops.

### Enabling

In `meta.json`:

```json
{
  "delegate_only": true
}
```

### Constraints

When enabled, the orchestrator:
- **MAY**: Run pulse.py commands, read files, create/modify briefs, retry Drops
- **MUST NOT**: Edit source files, run application code, "fix" issues directly

### Why Use It

- Clear provenance (every change has a Drop source)
- Prevents long-build confusion
- Better audit trail

See `file 'Skills/pulse/references/delegate-only-mode.md'` for full details.

## Task Pool (Dynamic Claiming)

For builds with many similar tasks, Drops can claim work from a shared pool.

### Enabling

In `meta.json`:

```json
{
  "task_pool": {
    "enabled": true,
    "tasks": [
      {"id": "T001", "type": "enrich", "target": "file1.json", "status": "pending"},
      {"id": "T002", "type": "enrich", "target": "file2.json", "status": "pending"}
    ],
    "max_concurrent_claims": 4,
    "worker_drops": ["D1.1", "D1.2", "D1.3", "D1.4"]
  }
}
```

### Task States

- `pending` — Available for claiming
- `claimed` — Assigned to a Drop
- `complete` — Finished successfully
- `failed` — Failed, may be re-claimable

### Claiming

Pool workers claim tasks atomically (file-locked to prevent races):

```python
task = claim_task(slug, drop_id)
if task is None:
    # Pool exhausted, exit
```

### Use Cases

- Processing batches of similar items
- Parallelizing uniform work without pre-planning assignments
- Variable-duration tasks where fast Drops should grab more work

## Integration Tests

```bash
# Generate tests from artifacts
python3 Skills/pulse/scripts/pulse_integration_test.py generate <slug>

# Run tests
python3 Skills/pulse/scripts/pulse_integration_test.py run <slug>

# Add custom test
python3 Skills/pulse/scripts/pulse_integration_test.py add <slug> \
  --type file_exists \
  --name "Check output" \
  --config '{"path": "Sites/mysite/dist/index.html"}'
```

Test types: `file_exists`, `file_contains`, `command`, `http`, `service_running`

## Safety Layer

```bash
# Pre-build checks
python3 Skills/pulse/scripts/pulse_safety.py pre-check <slug>

# Verify artifacts after build
python3 Skills/pulse/scripts/pulse_safety.py verify <slug>

# Create git snapshot
python3 Skills/pulse/scripts/pulse_safety.py snapshot <slug>

# Restore from snapshot
python3 Skills/pulse/scripts/pulse_safety.py restore <slug>
```

## Scripts

| Script | Purpose |
|--------|---------|
| `scripts/pulse.py` | Main orchestrator (start, tick, stop, finalize, launch, notes, review-wave) |
| `scripts/pulse_common.py` | Shared paths, config, parsing utilities |
| `scripts/pulse_helpers.py` | Helper-review gate, plan amendments, holds and releases |
| `scripts/pulse_cc.py` | Claude Code planning adapter (init, plan, execute preview) |
| `scripts/pulse_plan_validator.py` | Plan and brief validation (`pulse.py validate`) |
| `scripts/pulse_grill.py` | Pre-build interrogation (`pulse.py grill`) |
| `scripts/pulse_code_validator.py` | Mechanical artifact checks on deposits |
| `scripts/pulse_implementation_notes.py` | Deviation fields and implementation notes |
| `scripts/pulse_safety.py` | Pre-build checks, artifact verification, snapshots |
| `scripts/pulse_integration_test.py` | Post-build integration tests |
| `scripts/sentinel.py` | Optional scheduled tick runner |

Launches go through `N5/lib/zo_ask.py`, the shared admission ledger; policy in `N5/prefs/operations/zo-ask-model.md`.

## Related Files

- `file 'Skills/spec-writing/SKILL.md'` — Pre-build scenario extraction skill
- `file 'Skills/spec-writing/references/scenario-patterns.md'` — Common scenario patterns by build type
- `file 'Skills/pulse/references/holdout-scenarios-template.md'` — Holdout scenario convention
- `file 'Skills/pulse/references/pyramid-summary-template.md'` — Multi-resolution context files
- `file 'Skills/pulse/references/helper-review-protocol.md'` — Helper review and plan amendments
- `file 'N5/config/understanding_bank.json'` — Concept levels for learning-engaged builds

## Learning-Engaged Build Mode

When `build_mode: "learning"` in meta.json (the default):

### Orchestrator Responsibilities

1. **Generate Learning Landscape** — During planning, read `N5/config/understanding_bank.json` and analyze plan concepts against the owner's levels. Flag Decision Points and tag Drops.

2. **Present Decision Points** — Before launching Drops that involve flagged decisions:
   - Present the question in plain language
   - Offer 2-3 options with tradeoffs explained at the owner's level
   - Include a recommendation with reasoning
   - Lead with the question that sharpens the owner's own POV (the assumption doing the most work, the trade-off not yet priced, the option not yet considered), then pause for their answer; multi-round Socratic dialogue is the default, not opt-in
   - Log resolved decisions to `DECISIONS.md` in the build folder
   - A Decision Point the owner has resolved is settled: workers and later waves do not re-ask it

3. **Spawn Learning Drops** — When the owner says "I want to deep dive into X":
   - Create an L-prefix Drop brief using `references/learning-drop-template.md`
   - The Learning Drop is always manual spawn
   - It never blocks the build — other Drops continue
   - When the owner completes the Learning Drop, integrate conclusions into subsequent briefs

4. **Generate Wave Reviews** — At wave boundaries:
   - Summarize what was accomplished
   - List concepts the owner was exposed to
   - Ask ONE Socratic question testing the most important concept
   - The owner can opt to deep dive (spawns Learning Drop) or continue

5. **Default Manual Spawn** — Pedagogical Drops use `spawn_mode: manual`. The owner opens them in new threads. Mechanical Drops (tagged in Learning Landscape) can be auto-spawned with the owner's approval.

### Rush Mode Override

The owner can override learning mode at any scope:
- **Per-Drop:** "Run D1.2 headless"
- **Per-Wave:** "Auto-spawn wave 2"
- **Per-Build:** `build_mode: "rush"` in meta.json, or the owner says "rush mode"

Rush mode reverts to Pulse v2 behavior: auto-spawn, no Decision Points, no Wave Reviews. Rush mode is not required for the delegated-worker exemption or an explicit skip, partial answers plus go-ahead, or stop from the owner. Imperative wording or urgency alone does not imply a skip. Worker delegation alone changes neither spawn authorization nor learning-mode scheduling.

### Understanding Bank Integration

- **Read at plan time:** Architect reads `N5/config/understanding_bank.json` to calibrate Learning Landscape
- **Update at build close:** Pedagogical AAR updates concept levels based on the owner's demonstrated understanding
- **Updated by Learning Drops:** L-prefix deposits include `understanding_update` assessments

## Delegated-worker exemption

Delegated-worker exemption: Pulse Drops and other delegated subthreads execute their bounded brief directly, without Socratic interviews or waiting for the owner. Inherit settled intent and constraints; inspect facts, state safe assumptions, and return material ambiguities or blockers to the parent. The parent owns any new dialogue with the owner. Do safe unblocked work and stop the blocked portion rather than guessing. This grants no new approval, external-action authority, scope, or permission to spawn. A persona switch in an interactive conversation is not delegation; an explicitly requested live learning dialogue is interactive. This clarification takes precedence over broad dialogue wording for delegated workers only.
