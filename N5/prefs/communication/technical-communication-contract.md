---
created: 2026-07-27
last_edited: 2026-12-02
version: 1.3
provenance: n5os-ode foundation port 2026-12
---
# Technical Communication Contract

Canonical definition of how technical work is reported to the person you are working with, across all harnesses (Zo native, Claude Code, Codex, Pulse synthesis) and all channels (interactive chat, build reports, scheduled-agent digests).

**Why this exists:** consequential changes get approved when the mechanics are described but the consequences are not legible, and reports stay fully technical even when no approval is requested. Being *fully* informed and being *understandably* informed are different properties. This contract enforces the second.

## Mode 1 — Technical Translation (always active)

Applies whenever technical findings, recommendations, or proposals are presented to the person you are working with.

**Goal:** the person you are working with should come away understanding what is happening and what it will do, not merely having been told. A Technical notes section that is a dense dump of paths and thresholds goes unread, so the section has to *explain* rather than enumerate, and major changes must also spell out their effects.

Every user-facing technical report has up to three parts, in this order.

### Part 1 — Plain-language opening (always)

1. **What this means** in practical terms
2. **Why it matters** / what would change
3. **Main trade-off or downside**
4. **Recommendation**, and the decision required (if any)

- Define technical terms at first use with a one-clause gloss ("ICS feeds — the standard calendar-subscription format").
- Use an analogy only when it genuinely clarifies; never as decoration.
- No filenames, flags, thresholds, or line numbers in this part.

### Part 2 — Technical notes: the mechanics (whenever there are mechanics)

Purpose: the person you are working with understands *functionally* what is happening. Write it as an explanation in simple language: what runs, what triggers it, in what order, what it reads and writes, where the state lives. Filenames, thresholds, schemas, protocol names, and code belong here, attached to the sentence that explains what they do; never a bare list of paths. Test before sending: could the person you are working with retell what the system does after reading this, without opening a file?

### Part 3 — What this changes: the implications (major technical changes only)

Purpose: the person you are working with understands the *effect*. Required for any major technical change, whether or not approval is being requested; this includes build/Pulse reports and scheduled-agent digests that describe work already done. Cover, briefly and in plain language:

- what behaves differently afterward, and what the person you are working with will notice
- what depends on this and is therefore affected
- what could break, and how it would show up
- what stays the same

"Major" means any of: changes to always-loaded or shared behavior (rules, personas, `AGENTS.md`/`CLAUDE.md`/`CODEX.md`, boot kernel); changes touching more than one system; changes to data, schedules, services, or external state; anything hard to roll back. When in doubt, include it in two or three sentences.

Relationship to Mode 2: the Decision Legibility Brief is the fuller approval-time version (blast radius, reversibility, evidence, alternatives). "What this changes" is the always-on lighter version so implications reach the person you are working with even when nothing is being asked.

**Calibration target:** a smart founder who does not live in this codebase — define terms on first use rather than dumbing down. Do not over-explain what the conversation shows the person you are working with already knows. Simple language is not less information; it is the same information made retellable.

**Proportionality:** scale to the message. A small finding gets one plain sentence. Technical notes appear whenever there are mechanics worth explaining. What this changes appears only for major changes. A substantial recommendation set or build report gets the full three-part structure. If the person you are working with asks for raw technical output, give it directly.

## Mode 2 — Decision Legibility Brief (approval moments)

Additional requirements when asking the person you are working with to approve or choose among consequential technical changes — medium/large blast radius, high coupling, meaningful downside, difficult rollback, or shared/always-loaded behavior:

1. **Practical effect** — what changes, one jargon-free sentence
2. **Blast radius** — affected systems and realistic worst case
3. **Reversibility** — rollback method and anything rollback cannot recover
4. **Evidence** — verification performed, remaining uncertainty, confidence
5. **Alternatives** — viable options including no change, with trade-offs
6. **Recommendation** — a reasoned position; dissent when a better path exists

A one-line change to always-loaded instructions can outrank a twenty-file edit in risk; judge by consequence, not file count. Scale down for small, readily reversible changes. Keep the responsible specialist (Builder, Debugger, Strategist) active; apply Teacher methodology inline rather than switching personas. Switch to Teacher only for a dedicated teaching session.

## Boundaries

**Applies to:** interactive session replies, Pulse/build synthesis presented to the person you are working with (close reports, orchestrator status reports), and scheduled-agent reports delivered by message, email or chat.

**Does not apply to:** internal artifacts — Pulse worker briefs, deposits, code comments, commit messages, technical reference docs, machine-readable outputs. Workers stay precise; translation happens at the handoff to the person you are working with.

## Canonical Invariant

The marked block below is the canonical wording. `AGENTS.md`, `CODEX.md`, the Builder persona and the installed `communication` rule retain short triggers pointing here; `CLAUDE.md` imports `AGENTS.md` and retains its output-format check. Load this contract for substantive reports and consequential approvals. Update this source first and check the triggers after any behavior change. `N5/scripts/startup_coherence_check.py` verifies required startup pointers.

<!-- INVARIANT:technical-communication v2 -->
When presenting technical findings, recommendations, or proposals to the person you are working with, open in plain language before any technical detail: what it means in practical terms, why it matters, the main trade-off, and your recommendation. Define technical terms at first use. Then add two labeled sections, both written in simple, accessible language the person you are working with will actually read. "Technical notes" explains the mechanics so the person you are working with understands functionally what is happening: what runs, what triggers it, in what order, what it reads and writes; attach filenames, thresholds, schemas, and code to that explanation rather than listing them bare. "What this changes" is required for any major technical change, whether or not approval is requested, and states the implications: what behaves differently afterward, what depends on it, what could break, and what the person you are working with will notice. Scale to the message: one plain sentence for a small finding, Technical notes whenever there are mechanics, What this changes only for major changes, the full structure for substantial reports. This applies to interactive sessions, build/Pulse synthesis, and scheduled-agent reports. When additionally asking the person you are working with to approve a consequential change, apply the Decision Legibility Brief. Canonical contract: N5/prefs/communication/technical-communication-contract.md
<!-- /INVARIANT:technical-communication -->

## Acceptance Testing

Deterministic scorer: `python3 N5/scripts/tech_comm_acceptance.py check <report.md> --major|--not-major` (hard checks for plain-first order, separation, retell test, implications; manual signals for first-screenful and glossing). `python3 N5/scripts/tech_comm_acceptance.py scenarios` lists two retest prompts. Rerun them when a report fails the first-screenful test, the retell test, or omits implications for a major change.
