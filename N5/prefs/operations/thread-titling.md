---
created: 2025-10-16
last_edited: 2026-10-13
version: 3.0
provenance: n5os-ode foundation port 2026-12 (supersedes v1.0 single-emoji, date-first schema)
---

# Thread Titling

Close titles are **composed by code, never hand-written**, so every model produces the same shape. Vocabulary: `N5/config/emoji-legend.json`. Renderer and validator: `N5/lib/close/title.py`. The close engine rejects any manifest title that does not validate.

## Format

```
{state} {type} {content} {Entity}: {outcome} · {YYYY-MM-DD}
```

The sidebar shows about 22 characters, so the emojis plus the first word of Entity must identify the thread. The date is last because it is the least useful thing to see in a narrow sidebar; it is the latest checkpoint date in the owner's timezone.

```bash
python3 -m N5.lib.close.title compose --state complete --content repair \
  --entity "Recipe Box" --outcome "dashboard + diary shipped"
# ✅ 🛠️ Recipe Box: dashboard + diary shipped · 2026-10-13
python3 -m N5.lib.close.title validate "<title>"
python3 -m N5.lib.close.title legend
```

## Slots

| Slot | Options |
|---|---|
| State | ✅ complete · 🚧 in_progress · ⏸️ paused (waiting on something) · ‼️ critical action pending · ❌ failed |
| Type | 📌 normal (implied, **omitted**) · 🌲 evergreen · 🔗 linked · 🐙 orchestrator · 👷🏽‍♂️ worker |
| Content | 🏗️ build · 🛠️ repair · 🔎 research · 📊 data · ✍️ content · 🪞 reflection · 🗂️ organize · 📝 planning · 💬 comms · 🕸️ site · 🪵 log · 🤳 social |

No other emoji anywhere in the title — no per-project emoji.

## Evergreen 🌲

A continuous thread (tutor course, long-running project room) never closes. Each close is a checkpoint: state is 🚧, ⏸️, ‼️ or ❌, never ✅, and the trailing date moves to the latest checkpoint so the title reads as last-touched.

## Sentence construction

- **Entity** (≤24 chars): stable project name, the same every time — `Recipe Box`, `Garden Planner`, `Inbox Parser`. Pulse orchestrators/workers use the build title from `N5/builds/<slug>/meta.json`; research threads use the Research category or item name. 🔗 series end the entity with `#N`.
- **Outcome** (≤48 chars): what changed in the work, as a short phrase — `diary shipped, live checks pending`. Describe the work, never the close: words like close/closed/closure/reverified/receipt/checker are rejected.

| Drifted | Composed |
|---|---|
| `2026-10-13 \| ✅ 🛠️ 🍽️ Recipe Box closure reverified` | `✅ 🛠️ Recipe Box: impl done, live checks pending · 2026-10-13` |
| `2026-10-13 \| 🚧 🛠️ 📋 Inbox parser recovery, inbox streamlining and cap raise` | `🚧 🛠️ Inbox Parser: recovery, list cleanup, cap raise · 2026-10-13` |
| `Oct 13 \| ✅ 🔧 🤖 Pulse In-Worker Helper Review` | `✅ 🏗️ Pulse: in-worker helper review · 2026-10-13` |

## Reply requirement

Every close reply starts with the composed title alone in a fenced code block so the owner can copy it into the thread name.
