#!/usr/bin/env python3
"""
Pulse: Automated Build Orchestration System

Commands:
  start <slug>     - Begin automated orchestration
  status <slug>    - Show current build status
  stop <slug>      - Gracefully stop orchestration
  resume <slug>    - Resume a stopped build
  tick <slug>      - Run single orchestration cycle (for scheduled tasks)
  finalize <slug>  - Run post-build finalization (safety, tests, learnings)
  rush <slug>      - Override learning mode to auto-spawn (per-Drop, per-Wave, or entire build)
"""

import argparse
import asyncio
import json
import os
import sys
import sqlite3
import subprocess
import time
import fcntl
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from N5.lib.zo_ask import admitted_attempt, resolve_model, ZoAskBudgetExceeded

from pulse_common import (
    PATHS,
    WORKSPACE,
    parse_drop_id,
    parse_wave_key,
    sort_wave_keys,
    get_drop_stream_order,
    RECOVERY_DEFAULTS,
    load_config,
)
import pulse_helpers
from pulse_implementation_notes import (
    DEVIATION_INSTRUCTIONS,
    record_deposit_notes,
    render_notes,
    summarize_review,
)

# Paths
BUILDS_DIR = PATHS.BUILDS
CONVERSATIONS_DB = PATHS.WORKSPACE / "N5" / "data" / "conversations.db"
SKILLS_DIR = PATHS.SCRIPTS

# Config
DEFAULT_POLL_INTERVAL = 180  # 3 minutes
DEFAULT_DEAD_THRESHOLD = 900  # 15 minutes
DEFAULT_SPAWN_TIMEOUT = 2700  # 45 minutes max for /zo/ask drop execution (long Drops run 20-35+ min; 1200s caused false-negative spawn failures)
DEFAULT_SPAWN_WORKER_TIMEOUT = 180  # max time a drop may sit in "spawning" before worker handshake
# Host allows only 5 concurrent /zo/ask requests; cap below that to leave
# headroom for interactive sessions (evidence: 429s + "All sessions busy" in spawn logs).
DEFAULT_MAX_CONCURRENT_SPAWNS = int(os.environ.get("PULSE_MAX_CONCURRENT_SPAWNS", "2"))
DEFAULT_SPAWN_RETRY_ATTEMPTS = 1
DEFAULT_SPAWN_RETRY_BACKOFF_SECONDS = 45
DEFAULT_TICK_LEASE_SECONDS = 180
DEFAULT_CIRCUIT_FAILURE_THRESHOLD = 3
DEFAULT_CIRCUIT_COOLDOWN_SECONDS = 300
# Heartbeat: mid-flight progress pings written by the worker itself.
# A running drop is "quiet" once no heartbeat has landed for this long — this is a
# WARNING signal only (surfaced in STATUS.md / RECOVERY_LOG), never an auto-kill.
# The hard kill backstop stays DEFAULT_SPAWN_TIMEOUT (45 min). Absence of any
# heartbeat is treated as neutral so legacy/non-emitting workers never false-alarm.
DEFAULT_HEARTBEAT_STALE_SECONDS = 600  # 10 min since last ping → suspected stall
DEFAULT_HEARTBEAT_GRACE_SECONDS = 480  # allow this long after spawn before expecting a first ping
ZO_API_URL = "https://api.zo.computer/zo/ask"
# Model names are installation configuration (config/pulse_v2_config.json), never code.
# None means the request omits model_name and Zo uses the account default.
DEFAULT_EXECUTION_MODEL = None
DEFAULT_PLANNING_MODEL = None
INHERIT_MODEL_TOKENS = {"", "inherit", "parent", "current", "ui", "host-default"}


def _configured_model(key: str) -> str | None:
    value = str(load_config().get(key) or "").strip()
    return None if value.lower() in INHERIT_MODEL_TOKENS else value


def resolve_spawn_model(model: str | None) -> str | None:
    """First concrete value of: the explicit or build model, ZO_ASK_MODEL_NAME, the configured
    execution model, ZO_ASK_DEFAULT_MODEL. An inherit token at any level falls through to the
    next source; None means the request omits model_name (account default)."""
    for candidate in (model, os.environ.get("ZO_ASK_MODEL_NAME"), _configured_model("execution_model")):
        value = (candidate or "").strip()
        if value.lower() not in INHERIT_MODEL_TOKENS:
            return value
    return resolve_model(None)


def _post_zo_ask(body: dict, token: str, timeout: int) -> dict:
    """One request: 30-second connection, then the configured response wait; no retry."""
    import http.client
    from urllib.parse import urlsplit

    endpoint = urlsplit(ZO_API_URL)
    if endpoint.scheme != "https" or not endpoint.hostname:
        raise RuntimeError("Zo endpoint must use HTTPS")
    connection = http.client.HTTPSConnection(endpoint.hostname, endpoint.port,
                                           timeout=min(30, timeout))
    try:
        connection.connect()
        connection.sock.settimeout(timeout)
        connection.request("POST", endpoint.path or "/", body=json.dumps(body).encode("utf-8"),
                           headers={"authorization": token, "content-type": "application/json"})
        response = connection.getresponse()
        text = response.read().decode("utf-8", "replace")
        if response.status != 200:
            raise RuntimeError(f"API returned {response.status}: {text}")
    finally:
        connection.close()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        raise RuntimeError(f"API returned non-JSON body: {text[:500]}")


def build_zo_ask_body(prompt: str, model: str | None = None) -> dict:
    """Build a /zo/ask request with an explicit execution model."""
    body = {"input": prompt}
    resolved = resolve_spawn_model(model)
    if resolved:
        body["model_name"] = resolved
    return body


def effective_build_model(meta: dict | None) -> str | None:
    """Resolve the build execution model under the current model policy."""
    meta = meta or {}
    return resolve_spawn_model(meta.get("execution_model"))


def is_explicit_provider_model(model: str | None) -> bool:
    """Return true when a concrete provider-backed override was requested."""
    resolved = resolve_spawn_model(model)
    return bool(resolved and resolved.startswith("byok:"))


def get_build_mode(meta: dict) -> str:
    """Get build mode from meta.json, defaulting to 'standard' for backward compatibility.
    Builds created with learning-engaged init will have 'learning' set explicitly."""
    return meta.get("build_mode", "standard")


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _as_aware_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalize a parsed datetime to UTC-aware so it can be safely subtracted from
    a tz-aware `now`. Naive timestamps (e.g. a hand-written heartbeat file) are
    assumed UTC rather than crashing the tick with a naive/aware subtraction."""
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


@contextmanager
def locked_meta(slug: str):
    """Lock meta.json for safe concurrent updates across tick/spawn workers."""
    meta_path = BUILDS_DIR / slug / "meta.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"Build not found: {slug}")

    with open(meta_path, "r+") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            meta = json.load(f)
            yield meta
            f.seek(0)
            f.truncate()
            json.dump(meta, f, indent=2)
            f.flush()
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _acquire_tick_lease(slug: str, lease_seconds: int = DEFAULT_TICK_LEASE_SECONDS) -> tuple[bool, str]:
    """Acquire a short lease so only one tick mutates a build at a time."""
    holder = f"{os.getpid()}:{int(datetime.now(timezone.utc).timestamp())}"
    now = datetime.now(timezone.utc)

    with locked_meta(slug) as meta:
        lease = meta.get("tick_lease", {})
        lease_holder = lease.get("holder")
        lease_expires = _parse_iso(lease.get("expires_at"))

        if lease_holder and lease_expires and lease_expires > now:
            return False, holder

        meta["tick_lease"] = {
            "holder": holder,
            "acquired_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=lease_seconds)).isoformat(),
        }
    return True, holder


def _heartbeat_tick_lease(slug: str, holder: str, lease_seconds: int = DEFAULT_TICK_LEASE_SECONDS) -> None:
    """Refresh lease TTL during longer tick operations."""
    now = datetime.now(timezone.utc)
    with locked_meta(slug) as meta:
        lease = meta.get("tick_lease", {})
        if lease.get("holder") != holder:
            return
        lease["expires_at"] = (now + timedelta(seconds=lease_seconds)).isoformat()
        lease["heartbeat_at"] = now.isoformat()
        meta["tick_lease"] = lease


def _release_tick_lease(slug: str, holder: str) -> None:
    with locked_meta(slug) as meta:
        lease = meta.get("tick_lease", {})
        if lease.get("holder") == holder:
            meta.pop("tick_lease", None)


def _spawn_circuit_open(meta: dict) -> bool:
    circuit = meta.get("spawn_circuit", {})
    if not circuit.get("open"):
        return False
    until = _parse_iso(circuit.get("open_until"))
    if not until:
        return False
    return until > datetime.now(timezone.utc)


def _set_spawn_circuit(meta: dict, reason: str) -> None:
    now = datetime.now(timezone.utc)
    meta["spawn_circuit"] = {
        "open": True,
        "open_reason": reason,
        "opened_at": now.isoformat(),
        "open_until": (now + timedelta(seconds=DEFAULT_CIRCUIT_COOLDOWN_SECONDS)).isoformat(),
    }


def _close_spawn_circuit(meta: dict) -> None:
    if "spawn_circuit" in meta:
        meta["spawn_circuit"] = {"open": False, "closed_at": datetime.now(timezone.utc).isoformat()}


def _increment_spawn_failures(meta: dict, now_iso: str) -> int:
    failures = int(meta.get("spawn_failures_consecutive", 0)) + 1
    meta["spawn_failures_consecutive"] = failures
    meta["last_spawn_failure_at"] = now_iso
    if failures >= DEFAULT_CIRCUIT_FAILURE_THRESHOLD:
        _set_spawn_circuit(meta, f"{failures} consecutive spawn failures")
    return failures


def _pid_is_running(pid: int) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False


def claim_task(slug: str, drop_id: str) -> dict | None:
    """Atomically claim a task from the pool."""
    meta_path = BUILDS_DIR / slug / "meta.json"
    
    if not meta_path.exists():
        return None
    
    with open(meta_path, "r+") as f:
        # Acquire exclusive lock
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            meta = json.load(f)
            pool = meta.get("task_pool", {})
            
            if not pool.get("enabled"):
                return None
            
            # Find first pending task
            for task in pool.get("tasks", []):
                if task["status"] == "pending":
                    task["status"] = "claimed"
                    task["claimed_by"] = drop_id
                    task["claimed_at"] = datetime.now(timezone.utc).isoformat()
                    
                    # Write back
                    f.seek(0)
                    f.truncate()
                    json.dump(meta, f, indent=2)
                    
                    return task
            
            return None  # Pool exhausted
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def update_task_status(slug: str, task_id: str, status: str, drop_id: str = None) -> bool:
    """Update a task's status in the pool."""
    meta_path = BUILDS_DIR / slug / "meta.json"
    
    if not meta_path.exists():
        return False
    
    with open(meta_path, "r+") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            meta = json.load(f)
            pool = meta.get("task_pool", {})
            
            if not pool.get("enabled"):
                return False
            
            # Find and update task
            for task in pool.get("tasks", []):
                if task["id"] == task_id:
                    old_status = task["status"]
                    task["status"] = status
                    if status in ("complete", "failed"):
                        task["completed_at"] = datetime.now(timezone.utc).isoformat()
                        if drop_id:
                            task["completed_by"] = drop_id
                    
                    # Write back
                    f.seek(0)
                    f.truncate()
                    json.dump(meta, f, indent=2)
                    
                    print(f"[TASK_POOL] Task {task_id}: {old_status} → {status}")
                    return True
            
            return False
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def get_pool_status(meta: dict) -> dict:
    """Get task pool status summary for STATUS.md."""
    pool = meta.get("task_pool", {})
    if not pool.get("enabled"):
        return None
    
    tasks = pool.get("tasks", [])
    status_counts = {
        "pending": 0,
        "claimed": 0,
        "complete": 0,
        "failed": 0
    }
    
    active_claims = []
    
    for task in tasks:
        status = task["status"]
        status_counts[status] = status_counts.get(status, 0) + 1
        
        if status == "claimed":
            claimed_at = task.get("claimed_at")
            claimed_by = task.get("claimed_by", "unknown")
            duration = ""
            if claimed_at:
                try:
                    claimed_time = datetime.fromisoformat(claimed_at.replace("Z", "+00:00"))
                    duration_min = int((datetime.now(timezone.utc) - claimed_time).total_seconds() / 60)
                    duration = f"({duration_min} min)"
                except:
                    pass
            
            active_claims.append(f"- {claimed_by} → {task['id']} {duration}")
    
    return {
        "counts": status_counts,
        "active_claims": active_claims,
        "total": len(tasks)
    }


def inject_pool_claim_instructions(brief_content: str, slug: str, drop_id: str = "UNKNOWN") -> str:
    """Inject task pool claiming instructions for pool workers."""
    pulse_scripts_path = str(WORKSPACE / "Skills" / "pulse" / "scripts")
    pool_instructions = f"""

## Task Pool Worker Instructions

You are pool worker **{drop_id}**. Your execution pattern:

1. **Claim a task** by running:
```bash
python3 -c "
import sys; sys.path.insert(0, '{pulse_scripts_path}')
from pulse import claim_task
task = claim_task('{slug}', '{drop_id}')
if task:
    print(f'CLAIMED: {{task[\"id\"]}}')
    print(f'TYPE: {{task.get(\"type\", \"unknown\")}}')
    print(f'TARGET: {{task.get(\"target\", \"unknown\")}}')
else:
    print('POOL_EXHAUSTED')
"
```

2. **Execute the claimed task** according to its type and target
3. **Mark complete** when done by running:
```bash
python3 -c "
import sys; sys.path.insert(0, '{pulse_scripts_path}')
from pulse import update_task_status
update_task_status('{slug}', 'TASK_ID_HERE', 'complete', '{drop_id}')
"
```
4. **Repeat**: Claim another task until pool is exhausted (POOL_EXHAUSTED)
5. **Deposit summary**: Write deposit with summary of ALL completed tasks

## On Pool Exhaustion

When claiming returns POOL_EXHAUSTED, write your final deposit summarizing all work completed.

"""
    
    # Insert after brief frontmatter or at beginning of content
    lines = brief_content.split('\n')
    insert_idx = 0
    
    # Skip frontmatter if present
    if lines[0].strip() == '---':
        for i, line in enumerate(lines[1:], 1):
            if line.strip() == '---':
                insert_idx = i + 1
                break
    
    lines.insert(insert_idx, pool_instructions)
    return '\n'.join(lines)


def load_meta(slug: str) -> dict:
    """Load build meta.json (retry on mid-write reads from concurrent workers)."""
    meta_path = BUILDS_DIR / slug / "meta.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"Build not found: {slug}")
    last_err = None
    for _ in range(5):
        try:
            with open(meta_path) as f:
                content = f.read()
            if not content.strip():
                raise json.JSONDecodeError("empty meta.json", content, 0)
            return json.loads(content)
        except json.JSONDecodeError as e:
            last_err = e
            time.sleep(0.2)
    raise last_err


def save_meta(slug: str, meta: dict):
    """Save build meta.json atomically."""
    meta_path = BUILDS_DIR / slug / "meta.json"
    tmp_path = meta_path.with_suffix(".json.tmp")
    with open(tmp_path, "w") as f:
        json.dump(meta, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, meta_path)


def find_drop_brief_path(slug: str, drop_id: str) -> Path:
    """Find the file path for a Drop brief in the build's drops/ folder."""
    drops_dir = BUILDS_DIR / slug / "drops"

    # Try both D and C prefixes
    for pattern in [f"{drop_id}-*.md", f"C*.md"]:
        for f in drops_dir.glob(pattern):
            if f.stem.startswith(drop_id):
                return f

    # Fallback: exact match
    for f in drops_dir.glob("*.md"):
        if f.stem.split("-")[0] == drop_id:
            return f

    raise FileNotFoundError(f"Brief not found for {drop_id}")


def ensure_launcher(slug: str, drop_id: str) -> Path:
    """Create/update a manual-launcher markdown file for a Drop and return its path."""
    brief_path = find_drop_brief_path(slug, drop_id)
    launchers_dir = BUILDS_DIR / slug / "launchers"
    launchers_dir.mkdir(parents=True, exist_ok=True)

    launcher_path = launchers_dir / f"{drop_id}.md"
    meta = load_meta(slug)
    helper_section = ""
    if pulse_helpers.helper_policy(meta)["enabled"]:
        helper_section = "\n" + pulse_helpers.render_protocol(
            slug, drop_id, BUILDS_DIR / slug, meta, _pending_brief_paths(slug, meta, drop_id))

    today = datetime.now(timezone.utc).date().isoformat()
    content = f"""---
created: {today}
last_edited: {today}
version: 1.0
provenance: pulse:{slug}
---

# Launcher: {slug} / {drop_id}

## Paste into a new thread

```text
Load and execute: file 'N5/builds/{slug}/drops/{brief_path.name}'

When complete, write deposit to:
file 'N5/builds/{slug}/deposits/{drop_id}.json'

Your deposit must include deterministic implementation-note fields:
- `files_touched`: exact workspace-relative files created or modified
- `plan_deviations`, `schema_deviations`, `assumption_changes`
- `scope_deviations`, `collision_risks`, `followup_required`

Use empty arrays when there are no entries. Do not edit `IMPLEMENTATION_NOTES.md`;
Pulse renders it from structured deposit data.
{helper_section}```

## After you finish

- Confirm the deposit exists at the path above.
- Then run:
  - `python3 Skills/pulse/scripts/pulse.py tick {slug}`
  - (or run periodic tick via your scheduler)
"""

    launcher_path.write_text(content)
    return launcher_path


def load_drop_brief(slug: str, drop_id: str) -> str:
    """Load a Drop brief from drops/ folder"""
    return find_drop_brief_path(slug, drop_id).read_text()


def get_deposit(slug: str, drop_id: str) -> Optional[dict]:
    """Get a Drop's deposit if it exists"""
    deposit_path = BUILDS_DIR / slug / "deposits" / f"{drop_id}.json"
    if not deposit_path.exists():
        return None
    try:
        with open(deposit_path) as f:
            deposit = json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        print(f"[DEPOSIT_PENDING] {drop_id}: deposit is incomplete or unreadable ({type(exc).__name__})")
        return None
    return deposit if isinstance(deposit, dict) else None


def get_filter_result(slug: str, drop_id: str) -> Optional[dict]:
    """Get Filter judgment for a Drop if it exists"""
    filter_path = BUILDS_DIR / slug / "deposits" / f"{drop_id}_filter.json"
    if filter_path.exists():
        with open(filter_path) as f:
            return json.load(f)
    return None


def _extract_json_from_text(text: str) -> Optional[dict]:
    start = text.find("{")
    end = text.rfind("}") + 1
    if start >= 0 and end > start:
        try:
            return json.loads(text[start:end])
        except json.JSONDecodeError:
            return None
    return None


def _save_validation_result(slug: str, drop_id: str, result: dict) -> None:
    path = BUILDS_DIR / slug / "deposits" / f"{drop_id}_validation.json"
    path.write_text(json.dumps(result, indent=2))


def _quality_gate_mode(meta: dict) -> str:
    config = meta.get("quality_gate", {})
    if not isinstance(config, dict):
        return "invalid"
    mode = config.get("mode", "off")
    return mode if isinstance(mode, str) and mode in ("off", "shadow", "enforce") else "invalid"


def _quality_review_pending(meta: dict, drop_ids=None) -> list[str]:
    if _quality_gate_mode(meta) != "enforce":
        return []
    drops = meta.get("drops", {})
    if not isinstance(drops, dict):
        return []
    selected = drop_ids if drop_ids is not None else drops
    pending = []
    for drop_id in selected:
        info = drops.get(drop_id)
        if not isinstance(info, dict) or info.get("status") != "complete":
            continue
        review = info.get("quality_review")
        if isinstance(review, dict) and review.get("status") == "pending":
            pending.append(drop_id)
    return pending


def _refresh_quality_reviews(slug: str, meta: dict) -> bool:
    if _quality_gate_mode(meta) != "enforce":
        return False
    drops = meta.get("drops", {})
    if not isinstance(drops, dict):
        return False
    changed = False
    for drop_id, info in drops.items():
        if not isinstance(info, dict):
            continue
        review = info.get("quality_review", {})
        if not isinstance(review, dict):
            continue
        if info.get("status") != "complete" or review.get("status") != "accepted":
            continue
        try:
            from pulse_quality_gate import validate_completion
            result = validate_completion(WORKSPACE, BUILDS_DIR / slug, drop_id,
                                         load_drop_brief(slug, drop_id), cached_only=True)
            current = (result and result.get("action") == "pass" and result.get("cached")
                       and result.get("id") == review.get("evaluation_id")
                       and result.get("request_hash") == review.get("request_hash")
                       and result.get("flags") == review.get("flags"))
        except Exception:
            current = False
        if not current:
            review["status"] = "pending"
            review["stale_reason"] = "Approved evidence changed or is unavailable"
            changed = True
            print(f"[REVIEW] {drop_id}: previous approval is stale; wave advance paused")
    return changed


async def run_validators(slug: str, drop_id: str) -> tuple[bool, dict]:
    """Run deposit validators. Mechanical is mandatory; LLM stage is optional by config."""
    config = load_config()
    validation = config.get("validation", {})
    enabled = validation.get("enabled", True)
    if not enabled:
        return True, {
            "drop_id": drop_id,
            "build_slug": slug,
            "validated_at": datetime.now(timezone.utc).isoformat(),
            "verdict": "PASS",
            "reason": "Validation disabled",
            "mechanical": None,
            "llm": None,
        }

    result = {
        "drop_id": drop_id,
        "build_slug": slug,
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "verdict": "PASS",
        "reason": "Passed validators",
        "mechanical": None,
        "llm": None,
    }

    if validation.get("code_validator_enabled", True):
        from pulse_code_validator import check_drop_artifacts

        mech_passed, mech_report = check_drop_artifacts(slug, drop_id)
        result["mechanical"] = mech_report
        if not mech_passed:
            result["verdict"] = "FAIL"
            result["reason"] = f"Code validation: {mech_report.get('critical_count', 0)} critical issues"
            return False, result

    return True, result


def _ensure_conversations_table(cursor: sqlite3.Cursor) -> None:
    """Create/upgrade conversations table if needed."""
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            type TEXT,
            status TEXT,
            created_at TEXT,
            updated_at TEXT,
            completed_at TEXT,
            build_slug TEXT,
            drop_id TEXT
        )
        """
    )
    cursor.execute("PRAGMA table_info(conversations)")
    columns = [col[1] for col in cursor.fetchall()]
    if "build_slug" not in columns:
        cursor.execute("ALTER TABLE conversations ADD COLUMN build_slug TEXT")
    if "drop_id" not in columns:
        cursor.execute("ALTER TABLE conversations ADD COLUMN drop_id TEXT")
    if "completed_at" not in columns:
        cursor.execute("ALTER TABLE conversations ADD COLUMN completed_at TEXT")


def register_drop_conversation(drop_id: str, slug: str, convo_id: str):
    """Register a Drop's conversation in conversations.db."""
    try:
        CONVERSATIONS_DB.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(CONVERSATIONS_DB)
        cursor = conn.cursor()
        _ensure_conversations_table(cursor)
        now = datetime.now(timezone.utc).isoformat()
        cursor.execute(
            """
            INSERT INTO conversations (id, type, status, created_at, updated_at, build_slug, drop_id)
            VALUES (?, 'headless_worker', 'running', ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET build_slug=?, drop_id=?, updated_at=?
            """,
            (convo_id, now, now, slug, drop_id, slug, drop_id, now),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"[WARN] register_drop_conversation skipped: {e}")


def update_drop_conversation_status(convo_id: str, status: str):
    """Update a Drop conversation's status in conversations.db"""
    if not convo_id or convo_id.startswith("unknown_"):
        return
    try:
        CONVERSATIONS_DB.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(CONVERSATIONS_DB)
        cursor = conn.cursor()
        _ensure_conversations_table(cursor)
        now = datetime.now(timezone.utc).isoformat()
        cursor.execute(
            """
            UPDATE conversations
            SET status = ?, updated_at = ?, completed_at = ?
            WHERE id = ?
            """,
            (status, now, now if status == "complete" else None, convo_id),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"[WARN] update_drop_conversation_status skipped: {e}")


def _heartbeats_dir(slug: str) -> Path:
    return BUILDS_DIR / slug / "heartbeats"


def write_heartbeat(slug: str, drop_id: str, phase: str = "", pct=None, note: str = "") -> Path:
    """Worker-side: overwrite this drop's single heartbeat file with current progress.

    Called by the `heartbeat` CLI subcommand from inside a running Drop. Atomic
    (write-temp-then-rename) so a concurrent reader never sees a half-written file.
    """
    hb_dir = _heartbeats_dir(slug)
    hb_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    try:
        pct_val = int(pct) if pct is not None and str(pct).strip() != "" else None
    except (TypeError, ValueError):
        pct_val = None
    payload = {
        "drop_id": drop_id,
        "phase": str(phase or ""),
        "pct": pct_val,
        "note": str(note or ""),
        "updated_at": now,
    }
    final = hb_dir / f"{drop_id}.json"
    tmp = hb_dir / f".{drop_id}.json.tmp"
    tmp.write_text(json.dumps(payload, indent=2))
    tmp.replace(final)
    return final


def read_heartbeat(slug: str, drop_id: str, now: Optional[datetime] = None) -> Optional[dict]:
    """Orchestrator-side: read a drop's latest heartbeat, or None if absent/corrupt.

    Defensive by design: any read/parse failure returns None (treated as neutral)
    so a bad file can never crash a tick or falsely condemn a worker.
    """
    hb_path = _heartbeats_dir(slug) / f"{drop_id}.json"
    if not hb_path.exists():
        return None
    try:
        data = json.loads(hb_path.read_text())
    except (json.JSONDecodeError, OSError):
        return None
    ts = _as_aware_utc(_parse_iso(data.get("updated_at")))
    if ts is not None:
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        data["age_seconds"] = max(0.0, (ref - ts).total_seconds())
    return data


def _heartbeat_status_line(slug: str, drop_id: str, info: dict, now: Optional[datetime] = None) -> str:
    """One-line mid-flight progress summary for a running drop (for STATUS.md)."""
    hb = read_heartbeat(slug, drop_id, now=now)
    if not hb:
        started = _as_aware_utc(_parse_iso(info.get("started_at")) or _parse_iso(info.get("spawn_requested_at")))
        if started:
            ref = now or datetime.now(timezone.utc)
            if ref.tzinfo is None:
                ref = ref.replace(tzinfo=timezone.utc)
            mins = (ref - started).total_seconds() / 60
            return f"no heartbeat yet ({mins:.0f}m since spawn)"
        return "no heartbeat yet"
    age = hb.get("age_seconds")
    age_txt = f"{age/60:.0f}m ago" if isinstance(age, (int, float)) else "?"
    pct = hb.get("pct")
    pct_txt = f"{pct}% · " if isinstance(pct, int) else ""
    phase = hb.get("phase") or hb.get("note") or "in progress"
    stale = isinstance(age, (int, float)) and age > DEFAULT_HEARTBEAT_STALE_SECONDS
    flag = " ⚠️ STALE" if stale else ""
    return f"{pct_txt}{phase} (♥ {age_txt}){flag}"


def check_heartbeat_stalls(slug: str, meta: dict, now: Optional[datetime] = None) -> list[dict]:
    """Warning-only: flag running drops whose heartbeat has gone stale.

    Returns a list of stall warnings and stamps `stall_suspected` / clears it on
    each drop's meta. Does NOT change status or kill anything — the existing spawn
    timeout remains the sole hard backstop. Absence of a heartbeat is neutral until
    the drop has been running past the grace window.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    warnings = []
    for drop_id, info in meta.get("drops", {}).items():
        if info.get("status") not in ("running", "spawning"):
            info.pop("stall_suspected", None)
            continue
        hb = read_heartbeat(slug, drop_id, now=now)
        started = _as_aware_utc(_parse_iso(info.get("started_at")) or _parse_iso(info.get("spawn_requested_at")))
        elapsed = (now - started).total_seconds() if started else 0
        suspected = False
        reason = None
        if hb is not None:
            age = hb.get("age_seconds", 0)
            if isinstance(age, (int, float)) and age > DEFAULT_HEARTBEAT_STALE_SECONDS:
                suspected = True
                last = hb.get("phase") or hb.get("note") or "?"
                reason = f"heartbeat stale {age/60:.0f}m (last: {last})"
        elif elapsed > DEFAULT_HEARTBEAT_GRACE_SECONDS:
            # No heartbeat at all, but only warn for drops that should have emitted one
            # by now AND were spawned under the heartbeat protocol.
            if info.get("heartbeat_expected"):
                suspected = True
                reason = f"no heartbeat {elapsed/60:.0f}m after spawn"
        was = bool(info.get("stall_suspected"))
        if suspected:
            info["stall_suspected"] = True
            if not was:  # only log on the rising edge to avoid RECOVERY_LOG spam
                warnings.append({"drop_id": drop_id, "reason": reason})
        else:
            info.pop("stall_suspected", None)
    return warnings


def update_status_md(slug: str, meta: dict):
    """Update STATUS.md with current progress"""
    status_path = BUILDS_DIR / slug / "STATUS.md"

    drops = meta.get("drops", {})
    complete = [d for d, info in drops.items() if info.get("status") == "complete"]
    running = [d for d, info in drops.items() if info.get("status") in ("running", "spawning")]
    awaiting_manual = [d for d, info in drops.items() if info.get("status") == "awaiting_manual"]
    ready = [d for d, info in drops.items() if info.get("status") == "ready"]
    pending = [d for d, info in drops.items() if info.get("status") == "pending"]
    superseded = [d for d, info in drops.items() if info.get("status") == "superseded"]
    dead = [d for d, info in drops.items() if info.get("status") == "dead"]
    failed = [d for d, info in drops.items() if info.get("status") == "failed"]
    quality_held = [d for d, info in drops.items() if info.get("status") == "quality_hold"]
    quality_review = _quality_review_pending(meta)

    total = len(drops)
    pct = int(len(complete) / total * 100) if total > 0 else 0

    if meta.get("waves"):
        gate_line = f"**Wave:** {meta.get('active_wave', '?')}"
    else:
        gate_line = f"**Legacy Stream Gate:** {meta.get('current_stream', '?')}/{meta.get('total_streams', '?')}"

    gate = meta.get("gate")
    gate_text = ""
    if isinstance(gate, dict) and gate.get("reason"):
        gate_text = f"\n**Gate:** {gate.get('type', 'gate')} — {gate.get('reason')}"
    holds = [(d, info["plan_hold"]) for d, info in drops.items() if info.get("plan_hold")]
    if meta.get("plan_hold"):
        holds.insert(0, ("(whole build)", meta["plan_hold"]))
    for target, hold in holds:
        release_target = "" if target == "(whole build)" else f" {target}"
        gate_text += (f"\n**Plan hold:** {target} — {hold.get('description', '')} (from {hold.get('source_drop', '?')}); "
                      f"release: `python3 Skills/pulse/scripts/pulse_helpers.py release {slug}{release_target} --actor owner --reason \"...\"`")

    ready_lines = "\n".join(
        f"- [ ] {d} → run: `python3 Skills/pulse/scripts/pulse.py launch {slug} {d}`"
        for d in sorted(ready)
    )

    awaiting_lines = "\n".join(
        f"- [ ] {d} → run: `python3 Skills/pulse/scripts/pulse.py launch {slug} {d}`"
        for d in sorted(awaiting_manual)
    )

    # Build superseded lines with superseded_by info
    superseded_lines = "\n".join(
        f"- [~] {d} (superseded by {drops[d].get('superseded_by', '?')})"
        for d in sorted(superseded)
    )

    # Add task pool status if enabled
    pool_status = get_pool_status(meta)
    pool_section = ""
    if pool_status:
        counts = pool_status["counts"]
        active_claims = pool_status["active_claims"]
        
        pool_section = f"""
## Task Pool
| Status | Count |
|--------|-------|
| Pending | {counts['pending']} |
| Claimed | {counts['claimed']} |
| Complete | {counts['complete']} |
| Failed | {counts['failed']} |

Active claims:
{chr(10).join(active_claims) if active_claims else '(none)'}

"""

    content = f"""# Build Status: {slug}

**Updated:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}
**Status:** {meta.get('status', 'unknown')}
{gate_line}{gate_text}
**Progress:** {len(complete)}/{total} Drops ({pct}%)
{pool_section}"""

    recovery_section = ""
    recovery_log_path = BUILDS_DIR / slug / "RECOVERY_LOG.jsonl"
    if recovery_log_path.exists():
        try:
            recent_actions = []
            with open(recovery_log_path) as f:
                for line in f:
                    line = line.strip()
                    if line:
                        recent_actions.append(json.loads(line))
            last_5 = recent_actions[-5:] if len(recent_actions) > 5 else recent_actions
            if last_5:
                action_lines = []
                for a in last_5:
                    _act = a.get("action")
                    icon = "🔄" if _act == "auto_retry" else "⚠️" if _act == "escalate" else "⏱️" if _act == "stall_warning" else "🔍"
                    ts = a.get("timestamp", "")[:16]
                    action_lines.append(f"- {icon} {a.get('drop_id', '?')}: {a.get('reason', '?')} ({ts})")
                recovery_section = f"""
## 🔄 Recovery Actions ({len(recent_actions)} total)
{chr(10).join(action_lines)}
"""
        except Exception:
            pass

    if meta.get("status") == "blocked":
        blocked_reason = meta.get("blocked_reason", "Unknown")
        content += f"""
## 🚫 BUILD BLOCKED
**Reason:** {blocked_reason}
**Action required:** Manual intervention needed.
"""

    content += f"""{recovery_section}
## Awaiting Manual ({len(awaiting_manual)})
{awaiting_lines or '(none)'}

## Ready for Manual Launch ({len(ready)})
{ready_lines or '(none)'}

## Running ({len(running)})
{chr(10).join(f'- [ ] {d} (since {drops[d].get("started_at", "?")[:16]}) — {_heartbeat_status_line(slug, d, drops[d])}' for d in sorted(running)) or '(none)'}

## Pending ({len(pending)})
{chr(10).join(f'- [ ] {d}' for d in sorted(pending)) or '(none)'}

## Superseded ({len(superseded)})
{superseded_lines or '(none)'}

## Complete ({len(complete)})
{chr(10).join(f'- [x] {d}' for d in sorted(complete)) or '(none)'}

## Quality review held ({len(quality_held)})
{chr(10).join(f'- {d}: {drops[d].get("failure_reason", "Evidence review required")}' for d in sorted(quality_held)) or '(none)'}

## Quality-gate flags awaiting managing-thread review ({len(quality_review)})
{chr(10).join(f'- {d}: evaluation {drops[d]["quality_review"]["evaluation_id"]}; flags {", ".join(drops[d]["quality_review"]["flags"])}' for d in sorted(quality_review)) or '(none)'}

## Dead ({len(dead)})
{chr(10).join(f'- [!] {d} (retry:{drops[d].get("retry_count", 0)}/{_get_recovery_config(meta).get("max_auto_retries", 2)})' for d in sorted(dead)) or '(none)'}

## Failed ({len(failed)})
{chr(10).join(f'- [!] {d} (retry:{drops[d].get("retry_count", 0)}/{_get_recovery_config(meta).get("max_auto_retries", 2)})' for d in sorted(failed)) or '(none)'}
"""

    status_path.write_text(content)


def collect_broadcasts(slug: str) -> list[dict]:
    """Collect all broadcasts from completed deposits."""
    broadcasts = []
    deposits_dir = BUILDS_DIR / slug / "deposits"
    
    if not deposits_dir.exists():
        return broadcasts
    
    for deposit_path in deposits_dir.glob("*.json"):
        # Skip filter results
        if "_filter" in deposit_path.name:
            continue
        
        try:
            with open(deposit_path) as f:
                deposit = json.load(f)
            
            # Check if deposit has broadcast field
            if deposit.get("broadcast"):
                broadcasts.append({
                    "drop_id": deposit.get("drop_id", deposit_path.stem),
                    "broadcast": deposit["broadcast"],
                    "timestamp": deposit.get("timestamp")
                })
        except (json.JSONDecodeError, IOError) as e:
            print(f"[BROADCAST] Warning: Could not read {deposit_path.name}: {e}")
    
    return broadcasts


def inject_broadcasts(brief_content: str, broadcasts: list[dict]) -> str:
    """Inject broadcasts section into brief before spawning."""
    if not broadcasts:
        return brief_content
    
    # Create broadcasts section
    section = "\n\n## Broadcasts from Prior Drops\n\n"
    section += "These findings were shared by earlier Drops in this build:\n\n"
    
    for b in broadcasts:
        section += f"- **{b['drop_id']}:** {b['broadcast']}\n"
    
    # Insert before common section markers or at end
    for marker in ["## Requirements", "## Context", "## Files to Read"]:
        if marker in brief_content:
            return brief_content.replace(marker, section + marker, 1)
    
    # If no markers found, append at end
    return brief_content + section


def _pending_brief_paths(slug: str, meta: dict, drop_id: str) -> dict[str, str]:
    """Workspace-relative brief paths for Drops that have not started."""
    paths: dict[str, str] = {}
    for other in pulse_helpers.pending_downstream(meta, drop_id):
        try:
            paths[other] = str(find_drop_brief_path(slug, other).relative_to(WORKSPACE))
        except (FileNotFoundError, ValueError):
            continue
    return paths


async def spawn_drop(slug: str, drop_id: str, brief: str, model: str = None) -> str:
    """Spawn a Drop via /zo/ask, return conversation_id
    
    Note: The /zo/ask API may not return the actual conversation_id.
    We generate a tracking ID but rely on deposit detection for completion.
    """
    token = os.environ.get("ZO_CLIENT_IDENTITY_TOKEN")
    if not token:
        raise RuntimeError("ZO_CLIENT_IDENTITY_TOKEN not set")
    build_dir = PATHS.build(slug)
    deposit_path = PATHS.build_deposits(slug) / f"{drop_id}.json"

    # Collect and inject broadcasts from prior Drops
    broadcasts = collect_broadcasts(slug)
    brief_with_broadcasts = inject_broadcasts(brief, broadcasts)
    
    # Check if this is a pool worker and inject pool instructions
    meta = load_meta(slug)
    pool = meta.get("task_pool", {})
    drops = meta.get("drops", {})
    drop_info = drops.get(drop_id, {})
    
    if pool.get("enabled") and drop_id in pool.get("worker_drops", []):
        print(f"[POOL] Injecting pool claim instructions for {drop_id}")
        brief_with_broadcasts = inject_pool_claim_instructions(brief_with_broadcasts, slug, drop_id)

    # Build deposit format as separate string to avoid f-string escaping issues
    deposit_format = '''{\n  \"drop_id\": \"''' + drop_id + '''\",\n  \"status\": \"complete\",\n  \"summary\": \"What you accomplished\",\n  \"artifacts\": [\"list\", \"of\", \"files\", \"created\"],\n  \"files_touched\": [\"workspace-relative paths actually created or modified\"],\n  \"plan_deviations\": [],\n  \"schema_deviations\": [],\n  \"assumption_changes\": [],\n  \"scope_deviations\": [],\n  \"collision_risks\": [],\n  \"followup_required\": [],\n  \"learnings\": [\"any lessons for other workers\"],\n  \"errors\": []\n}'''
    
    helper_policy = pulse_helpers.helper_policy(meta)
    if helper_policy["enabled"]:
        SPAWN_RULE = ("7. Do not launch /zo/ask calls, `codex exec`/`claude` CLI sessions, or other Zo/AI sessions. "
                      "Harness-native helpers are allowed only as the HELPERS section below describes.")
        helper_section = pulse_helpers.render_protocol(
            slug, drop_id, build_dir, meta, _pending_brief_paths(slug, meta, drop_id))
    else:
        SPAWN_RULE = ("7. Do not launch child AI sessions, subagents, or /zo/ask calls. "
                      "Complete this bounded task in this session; report extra work to the parent.")
        helper_section = ""


    full_prompt = f"""You are a Pulse Drop executing build \"{slug}\", task \"{drop_id}\".

**YOUR IDENTITY:**
- Build: {slug}
- Drop ID: {drop_id}
- Type: Headless worker (no human in loop)

Delegated-worker exemption: Pulse Drops and other delegated subthreads execute their bounded brief directly, without Socratic interviews or waiting for the owner. Inherit settled intent and constraints; inspect facts, state safe assumptions, and return material ambiguities or blockers to the parent. The parent owns any new dialogue with the owner. Do safe unblocked work and stop the blocked portion rather than guessing. This grants no new approval, external-action authority, scope, or permission to spawn. A persona switch in an interactive conversation is not delegation; an explicitly requested live learning dialogue is interactive. This clarification takes precedence over broad dialogue wording for delegated workers only.

**EXECUTION PROTOCOL:**
1. Read the brief below carefully
2. Execute the task completely
3. When done, write your deposit JSON to this absolute path: {deposit_path}
4. Write any requested build artifacts under this absolute build folder: {build_dir}
5. DO NOT commit code (orchestrator handles commits)
6. If blocked, write deposit with status \"blocked\" and explain why
{SPAWN_RULE}

**PROGRESS PROTOCOL (required — this is how the orchestrator sees you are alive):**
Your deposit only appears when you finish, so the orchestrator is blind to your
progress mid-run. Emit a heartbeat so a stall can be told apart from honest work.
Run this ONCE right after you start, then again at every meaningful step boundary
(and at least every ~5 minutes of work):

```
python3 Skills/pulse/scripts/pulse.py heartbeat {slug} {drop_id} --pct <0-100> --phase "<short current step>" --note "<optional detail>"
```

Example: `python3 Skills/pulse/scripts/pulse.py heartbeat {slug} {drop_id} --pct 40 --phase "writing chapel page" --note "3/5 sections done"`
It overwrites one small file; it is cheap, never commits, and never blocks your work.

{DEVIATION_INSTRUCTIONS}

{helper_section}
**DEPOSIT FORMAT:**
{deposit_format}

Status can be \"complete\", \"blocked\", or \"partial\".

---
BRIEF:
---
{brief_with_broadcasts}"""
    
    request_body = build_zo_ask_body(full_prompt, model)

    print(f"[SPAWN] Spawning Drop {drop_id} via /zo/ask...")

    start = datetime.now()
    # One admitted attempt; the transport runs in a thread so the event loop stays free.
    with admitted_attempt(caller="pulse.worker", model=request_body.get("model_name"),
                          prompt_chars=len(full_prompt)):
        result = await asyncio.to_thread(_post_zo_ask, request_body, token, DEFAULT_SPAWN_TIMEOUT)
    output_text = str(result.get("output", ""))
    lowered = output_text.lower()
    execution_error = (
        output_text.startswith("Error:")
        or "failed to authenticate" in lowered
        or "oauth token has expired" in lowered
        or "authentication_error" in lowered
        or "internal error" in lowered
    )

    if execution_error:
        raise RuntimeError(f"Drop execution failed during spawn: {output_text[:500]}")

    elapsed = datetime.now() - start

    tracking_id = result.get("conversation_id") or f"pulse_{slug}_{drop_id}_{int(start.timestamp())}"

    print(f"[SPAWN] Drop {drop_id} spawned (tracking: {tracking_id}, {elapsed.total_seconds():.1f}s)")
    return tracking_id


def launch_spawn_worker(slug: str, drop_id: str, model: str = None) -> int:
    """Launch detached worker process that performs /zo/ask spawn call."""
    artifacts_dir = BUILDS_DIR / slug / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    log_path = artifacts_dir / f"spawn-{drop_id}.log"
    err_path = artifacts_dir / f"spawn-{drop_id}-err.log"

    cmd = [sys.executable, "-u", str(Path(__file__)), "spawn-one", slug, drop_id]
    if model:
        cmd.extend(["--model", model])

    with open(log_path, "a") as out, open(err_path, "a") as err:
        proc = subprocess.Popen(
            cmd,
            cwd=str(WORKSPACE),
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
    return proc.pid


def _record_spawn_success(slug: str, drop_id: str, conversation_id: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with locked_meta(slug) as meta:
        info = meta.get("drops", {}).get(drop_id)
        if not info:
            raise RuntimeError(f"Unknown drop: {drop_id}")
        if info.get("status") == "quality_hold":
            info["conversation_id"] = conversation_id
            info.pop("spawn_worker_pid", None)
            info.pop("spawn_requested_at", None)
            return
        if info.get("status") not in ("complete", "failed", "dead", "superseded"):
            info["status"] = "running"
            info.setdefault("started_at", now)
        info["conversation_id"] = conversation_id
        info.pop("failure_reason", None)
        info.pop("failed_at", None)
        info.pop("dead_at", None)
        info.pop("dead_reason", None)
        info.pop("spawn_worker_pid", None)
        info.pop("spawn_requested_at", None)
        info["last_progress_at"] = now

        failures = int(meta.get("spawn_failures_consecutive", 0))
        if failures > 0:
            meta["spawn_failures_consecutive"] = 0
            _close_spawn_circuit(meta)
    register_drop_conversation(drop_id, slug, conversation_id)


def _record_spawn_attempt(slug: str, drop_id: str) -> None:
    """Handshake: worker confirms its /zo/ask attempt is starting (spawning → running)."""
    now = datetime.now(timezone.utc).isoformat()
    with locked_meta(slug) as meta:
        info = meta.get("drops", {}).get(drop_id)
        if not info:
            return
        if info.get("status") == "spawning":
            info["status"] = "running"
            info["started_at"] = now
        info["last_progress_at"] = now
        # Spawned under the heartbeat protocol → eligible for no-heartbeat stall warnings.
        info["heartbeat_expected"] = True


def _record_spawn_failure(slug: str, drop_id: str, error_message: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with locked_meta(slug) as meta:
        info = meta.get("drops", {}).get(drop_id)
        if not info:
            raise RuntimeError(f"Unknown drop: {drop_id}")
        if info.get("status") == "quality_hold":
            info.pop("spawn_worker_pid", None)
            info.pop("spawn_requested_at", None)
            return
        info["status"] = "failed"
        info["failure_reason"] = f"Spawn error: {error_message}"
        info["failed_at"] = now
        info.pop("spawn_worker_pid", None)
        info.pop("spawn_requested_at", None)

        _increment_spawn_failures(meta, now)


# Fast-failing transient errors worth retrying in-worker. Timeouts are
# deliberately excluded: each burns the full spawn budget, and tick-level
# R1/R2 recovery already retries them.
TRANSIENT_SPAWN_SIGNALS = (
    "api returned 429",
    "api returned 5",
    "all sessions are busy",
    "cannot evict",
    "connection reset",
    "connection refused",
    "server disconnected",
    "remote end closed connection",
    "temporarily unavailable",
)


def _is_transient_spawn_error(err: str) -> bool:
    low = err.lower()
    return any(sig in low for sig in TRANSIENT_SPAWN_SIGNALS)


def spawn_one(slug: str, drop_id: str, model: str = None) -> int:
    """Detached spawn worker. Does the blocking /zo/ask call and writes result to meta.

    Retries transient failures (timeouts, 429s, 5xx, session-pool exhaustion)
    in-process with backoff, so recovery doesn't wait for tick-level rules.
    """
    try:
        brief = load_drop_brief(slug, drop_id)
    except Exception as e:
        err = str(e).strip() or repr(e)
        _record_spawn_failure(slug, drop_id, err)
        print(f"[SPAWN_WORKER] {drop_id} failed: {err}")
        return 1

    last_err = ""
    for attempt in range(1, DEFAULT_SPAWN_RETRY_ATTEMPTS + 1):
        try:
            _record_spawn_attempt(slug, drop_id)
            conversation_id = asyncio.run(spawn_drop(slug, drop_id, brief, model))
            _record_spawn_success(slug, drop_id, conversation_id)
            print(f"[SPAWN_WORKER] {drop_id} -> running (attempt {attempt})")
            return 0
        except ZoAskBudgetExceeded as e:
            with locked_meta(slug) as meta:
                info = meta["drops"][drop_id]
                info["status"] = "pending"
                info["budget_deferred_at"] = datetime.now(timezone.utc).isoformat()
                info.pop("spawn_worker_pid", None)
                info.pop("spawn_requested_at", None)
                meta["status"] = "blocked"
                meta["blocked_reason"] = f"Launch budget reached; {drop_id} remains pending: {e}"
            print(f"[SPAWN_WORKER] {drop_id} deferred by launch budget")
            return 2
        except Exception as e:
            last_err = str(e).strip() or repr(e)
            transient = _is_transient_spawn_error(last_err)
            print(
                f"[SPAWN_WORKER] {drop_id} attempt {attempt}/{DEFAULT_SPAWN_RETRY_ATTEMPTS} "
                f"failed ({'transient' if transient else 'fatal'}): {last_err}"
            )
            if not transient or attempt == DEFAULT_SPAWN_RETRY_ATTEMPTS:
                break
            time.sleep(DEFAULT_SPAWN_RETRY_BACKOFF_SECONDS * attempt)

    _record_spawn_failure(slug, drop_id, last_err)
    print(f"[SPAWN_WORKER] {drop_id} failed: {last_err}")
    return 1


def start_build(slug: str) -> bool:
    """Start a build."""
    meta = load_meta(slug)
    meta["status"] = "active"
    meta["started_at"] = datetime.now(timezone.utc).isoformat()
    save_meta(slug, meta)
    update_status_md(slug, meta)
    print(f"[PULSE] Build {slug} started")
    return True


def stop_build(slug: str):
    """Stop a build"""
    meta = load_meta(slug)
    meta["status"] = "stopped"
    meta["stopped_at"] = datetime.now(timezone.utc).isoformat()
    save_meta(slug, meta)
    update_status_md(slug, meta)
    print(f"[PULSE] Build {slug} stopped")


def resume_build(slug: str) -> bool:
    """Resume a stopped build."""
    meta = load_meta(slug)
    if meta.get("status") != "stopped":
        print(f"[ERROR] Build {slug} is not stopped (current: {meta.get('status')})")
        return False
    meta["status"] = "active"
    meta["resumed_at"] = datetime.now(timezone.utc).isoformat()
    save_meta(slug, meta)
    update_status_md(slug, meta)
    print(f"[PULSE] Build {slug} resumed")
    return True


def _normalize_meta_for_waves(meta: dict) -> None:
    """Normalize legacy meta structure into waves structure in memory."""
    if meta.get("waves"):
        return  # Already using waves
    
    # Build waves from currents or drop stream/order
    waves = {}
    drops = meta.get("drops", {})
    
    if meta.get("currents"):
        # currents = {"chain1": ["D1.1", "D1.2"], "chain2": ["D2.1"]}
        wave_num = 1
        for chain_name, chain_drops in meta["currents"].items():
            for drop_id in chain_drops:
                wave_key = f"W{wave_num}"
                if wave_key not in waves:
                    waves[wave_key] = []
                waves[wave_key].append(drop_id)
            wave_num += 1
    else:
        # Group by stream number
        streams = {}
        for drop_id, info in drops.items():
            try:
                stream_num, order = get_drop_stream_order(drop_id, info)
                if stream_num not in streams:
                    streams[stream_num] = []
                streams[stream_num].append((order, drop_id))
            except Exception:
                # Fallback: put in stream 1
                if 1 not in streams:
                    streams[1] = []
                streams[1].append((1, drop_id))
        
        # Convert streams to waves
        for stream_num in sorted(streams.keys()):
            wave_key = f"W{stream_num}"
            waves[wave_key] = [drop_id for _, drop_id in sorted(streams[stream_num])]
    
    meta["waves"] = waves
    meta["active_wave"] = "W1"


def _get_active_wave(meta: dict) -> str | None:
    """Get the currently active wave."""
    waves = meta.get("waves", {})
    if not waves:
        return None
    
    active = meta.get("active_wave")
    if active and active in waves:
        return active
    
    # Default to first wave
    sorted_waves = sort_wave_keys(list(waves.keys()))
    return sorted_waves[0] if sorted_waves else None


def _find_drop_wave(meta: dict, drop_id: str) -> str | None:
    """Return the wave key containing drop_id, or None if not in waves mode."""
    for wave_key, wave_val in (meta.get("waves") or {}).items():
        if isinstance(wave_val, dict):
            wave_val = wave_val.get("drops", [])
        if drop_id in (wave_val or []):
            return wave_key
    return None


def _can_advance_wave(meta: dict) -> bool:
    """Check if current wave is complete and can advance."""
    waves = meta.get("waves", {})
    active_wave = _get_active_wave(meta)
    
    if not active_wave or active_wave not in waves:
        return False
    
    drops = meta.get("drops", {})
    
    # Check if all blocking Drops in active wave are complete
    wave_val = waves[active_wave]
    if isinstance(wave_val, dict):
        wave_val = wave_val.get("drops", [])
    for drop_id in wave_val:
        info = drops.get(drop_id, {})
        if info.get("blocking", True):  # Default to blocking=True
            status = info.get("status", "pending")
            if _quality_gate_mode(meta) not in ("off", "shadow") and status not in ("complete", "superseded"):
                return False
            if status not in ("complete", "failed", "dead", "superseded"):
                return False
    if _quality_review_pending(meta):
        return False
    
    return True


def _advance_wave(meta: dict) -> bool:
    """Advance to the next wave if possible. Returns True if advanced."""
    if not _can_advance_wave(meta):
        return False
    
    waves = meta.get("waves", {})
    active_wave = _get_active_wave(meta)
    
    if not active_wave:
        return False
    
    sorted_waves = sort_wave_keys(list(waves.keys()))
    try:
        current_idx = sorted_waves.index(active_wave)
        if current_idx + 1 < len(sorted_waves):
            next_wave = sorted_waves[current_idx + 1]
            meta["active_wave"] = next_wave
            print(f"[WAVE] Advanced from {active_wave} to {next_wave}")
            return True
    except ValueError:
        pass
    
    return False


def _build_stream_chains(drops: dict) -> dict:
    """Build mapping of stream_num -> [(order, drop_id), ...]"""
    streams = {}
    for drop_id, info in drops.items():
        try:
            stream_num, order = get_drop_stream_order(drop_id, info)
            if stream_num not in streams:
                streams[stream_num] = []
            streams[stream_num].append((order, drop_id))
        except Exception:
            continue
    
    # Sort by order within each stream
    for stream_num in streams:
        streams[stream_num].sort()
    
    return streams


def _can_run_stream_order(drop_id: str, drops: dict, stream_chains: dict, complete: set) -> bool:
    """Check if Drop can run based on stream sequential ordering."""
    try:
        stream_num, order = get_drop_stream_order(drop_id, drops.get(drop_id, {}))
    except Exception:
        return True
    
    if stream_num not in stream_chains:
        return True
    
    chain = stream_chains[stream_num]
    
    for chain_order, chain_drop_id in chain:
        if chain_drop_id == drop_id:
            break
        if chain_order < order and chain_drop_id not in complete:
            return False
    
    return True


def check_build_complete(meta: dict) -> bool:
    """Check if all blocking Drops are complete"""
    drops = meta.get("drops", {})
    if _quality_review_pending(meta):
        return False
    
    # Also check for "ready" drops (learning mode drops awaiting manual launch)
    # These block completion just like pending drops
    for drop_id, info in drops.items():
        blocking = info.get("blocking", True)
        if not blocking:
            continue
        
        status = info.get("status", "pending")
        if status not in ("complete", "superseded"):
            return False
    
    return True


def _check_pool_complete(meta: dict) -> bool:
    """Check if task pool is exhausted (no pending tasks)."""
    pool = meta.get("task_pool", {})
    if not pool.get("enabled"):
        return True  # No pool, consider complete
    
    tasks = pool.get("tasks", [])
    for task in tasks:
        if task["status"] == "pending":
            return False
    
    return True


def get_ready_drops(meta: dict) -> list[str]:
    """Get list of Drops ready to spawn.
    
    Rules:
    - waves mode: only drops in active wave, not blocked by dependencies or stream order
    - legacy mode: respects currents, stream sequencing as before
    
    In waves mode:
      - parallel: drops in same wave can run in parallel
      - sequential: within a stream, order k+1 waits for order k to be complete

    legacy mode (no meta.waves):
      - If current_stream is present, only consider drops in that stream
      - Preserve legacy currents sequencing if meta.currents exists
    """
    ready: list[str] = []
    if _quality_review_pending(meta):
        return ready
    if meta.get("plan_hold"):
        return ready
    drops = meta.get("drops", {})
    currents = meta.get("currents", {})

    complete = {d for d, info in drops.items() if info.get("status") == "complete"}
    stream_chains = _build_stream_chains(drops)

    allowed: set[str]
    if meta.get("waves"):
        active_wave = _get_active_wave(meta)
        if not active_wave:
            return []
        if isinstance(meta.get("gate"), dict) and meta["gate"].get("type") == "wave_blocked":
            return []
        wave_val = (meta.get("waves") or {}).get(active_wave, [])
        if isinstance(wave_val, dict):
            wave_val = wave_val.get("drops", [])
        allowed = set(wave_val or [])
    elif meta.get("current_stream") is not None:
        allowed = set()
        try:
            cur = int(meta.get("current_stream"))
        except Exception:
            cur = None
        for drop_id, info in drops.items():
            try:
                stream, _ = get_drop_stream_order(drop_id, info)
            except Exception:
                continue
            if cur is None or stream == cur:
                allowed.add(drop_id)
    else:
        allowed = set(drops.keys())

    for drop_id in sorted(allowed):
        info = drops.get(drop_id, {})
        if info.get("status") not in ("pending",):
            continue
        if info.get("plan_hold"):
            continue

        # Dependencies
        depends_on = info.get("depends_on", [])
        if not all(d in complete for d in depends_on):
            continue

        # Legacy Currents (sequential chains)
        blocked_by_current = False
        for chain in currents.values():
            if drop_id in chain:
                idx = chain.index(drop_id)
                if idx > 0 and chain[idx - 1] not in complete:
                    blocked_by_current = True
                    break
        if blocked_by_current:
            continue

        # Stream sequential ordering
        # Waves mode with explicit depends_on: depends_on is the sole
        # dependency authority; skip the D<wave>.<n> stream-order fallback
        # so wave-parallel drops aren't silently serialized.
        if not (meta.get("waves") and "depends_on" in info):
            if not _can_run_stream_order(drop_id, drops, stream_chains, complete):
                continue

        ready.append(drop_id)

    return ready


def get_running_drops(meta: dict) -> list[tuple[str, dict]]:
    """Get list of running Drops with their info"""
    return [
        (drop_id, info)
        for drop_id, info in meta.get("drops", {}).items()
        if info.get("status") == "running"
    ]


def check_stream_complete(meta: dict) -> bool:
    """Legacy: Check if current stream is complete (terminal in that stream)."""
    if meta.get("current_stream") is None:
        return False

    try:
        current_stream = int(meta.get("current_stream", 1))
    except Exception:
        current_stream = 1

    drops = meta.get("drops", {})

    for drop_id, info in drops.items():
        try:
            stream_num, _ = get_drop_stream_order(drop_id, info)
        except Exception:
            continue

        if stream_num == current_stream:
            if info.get("status") not in ["complete", "failed", "dead"]:
                return False

    return True


def advance_stream(meta: dict) -> bool:
    """Legacy: Advance to next stream if current is complete. Returns True if advanced."""
    if not check_stream_complete(meta):
        return False

    current = meta.get("current_stream", 1)
    total = meta.get("total_streams", 1)

    try:
        current = int(current)
    except Exception:
        current = 1
    try:
        total = int(total)
    except Exception:
        total = 1

    if current < total:
        meta["current_stream"] = current + 1
        return True

    return False


def check_first_wins(slug: str, meta: dict) -> bool:
    """Check if a hypothesis was confirmed and supersede others."""
    if not meta.get("first_wins"):
        return False
    
    hypothesis_group = meta.get("hypothesis_group") or list(meta.get("drops", {}).keys())
    
    # Find confirmed hypothesis
    winner = None
    for drop_id in hypothesis_group:
        if _quality_gate_mode(meta) not in ("off", "shadow") and meta.get("drops", {}).get(drop_id, {}).get("status") != "complete":
            continue
        deposit = get_deposit(slug, drop_id)
        if deposit and deposit.get("verdict") == "confirmed":
            winner = drop_id
            break
    
    if not winner:
        return False
    
    # Supersede others
    drops = meta.get("drops", {})
    superseded_count = 0
    for drop_id in hypothesis_group:
        if drop_id == winner:
            continue
        if drops.get(drop_id, {}).get("status") in ("pending", "spawning", "running", "quality_hold"):
            drops[drop_id]["status"] = "superseded"
            drops[drop_id]["superseded_by"] = winner
            drops[drop_id]["superseded_at"] = datetime.now(timezone.utc).isoformat()
            superseded_count += 1
            print(f"[FIRST_WINS] {drop_id} superseded by {winner}")
    
    if superseded_count > 0:
        save_meta(slug, meta)
        print(f"[FIRST_WINS] {superseded_count} Drops superseded by {winner}")
        return True
    
    return False


async def summarize_build(slug: str, meta: dict) -> str:
    """Generate completion summary"""
    deposits_dir = BUILDS_DIR / slug / "deposits"
    summaries = []
    
    for drop_id in sorted(meta.get("drops", {}).keys()):
        deposit = get_deposit(slug, drop_id)
        if deposit:
            summaries.append(f"**{drop_id}:** {deposit.get('summary', 'No summary')}")
    
    return "\n".join(summaries)


def reconcile_deposits(slug: str, meta: dict) -> list[str]:
    """Reconcile drops where meta says failed/dead but a real completion deposit exists.

    Root cause this fixes: the tick deposit-scan only inspects running drops. If a
    drop is flipped to failed/dead (e.g. spawn-handshake timeout) but the worker
    later writes a genuine `complete`/`partial`/`blocked` deposit, that deposit is
    never re-read and the build wedges. The deposit is the source of truth that work
    happened, so we flip qualifying drops back to `running` and let the existing,
    already-tested deposit path re-validate them on this same tick.

    Mutates `meta` in place. Returns list of reconciled drop_ids.
    """
    reconciled: list[str] = []
    now = datetime.now(timezone.utc).isoformat()
    drops = meta.get("drops", {})
    if not isinstance(drops, dict):
        return reconciled

    MAX_RECONCILES = 2
    transient_signals = (
        "spawn error", "handshake", "timeout", "exited", "connection",
        "zo_client_identity_token", "api returned", "spawn worker",
    )

    for drop_id, info in drops.items():
        if not isinstance(info, dict):
            continue
        status = info.get("status")
        if status not in ("failed", "dead"):
            continue

        deposit = get_deposit(slug, drop_id)
        if not deposit:
            continue
        if deposit.get("status") not in ("complete", "partial", "blocked"):
            continue

        # Safety cap: never re-flip the same drop endlessly.
        if int(info.get("reconcile_count", 0)) >= MAX_RECONCILES:
            continue

        reason = (info.get("failure_reason") or info.get("dead_reason") or "").lower()

        # Never fight the validator: a content/validation failure is a *legitimate*
        # failed state even though a deposit exists. Only recover transient infra
        # failures where the worker actually produced post-failure deposit work.
        is_validation_failure = (
            reason.startswith("validation")
            or reason.startswith("code validation")
            or reason.startswith("llm valid")
            or "validation:" in reason
        )
        is_transient = status == "dead" or any(sig in reason for sig in transient_signals)
        if is_validation_failure or not is_transient:
            continue

        info["status"] = "running"
        info["reconciled_at"] = now
        info["reconcile_count"] = int(info.get("reconcile_count", 0)) + 1
        info["reconcile_reason"] = (
            f"Recovered: deposit status '{deposit.get('status')}' found despite "
            f"transient meta status '{info.get('failure_reason') or info.get('dead_reason') or status}'"
        )
        # Clear stale failure bookkeeping so downstream logic treats it cleanly.
        info.pop("failed_at", None)
        info.pop("dead_at", None)
        info.pop("dead_reason", None)
        info.pop("spawn_worker_pid", None)
        info.pop("spawn_requested_at", None)
        reconciled.append(drop_id)
        print(f"[RECONCILE] {drop_id}: {status} → running (deposit={deposit.get('status')})")

    return reconciled


async def tick(slug: str):
    """Run one orchestration cycle"""
    print(f"\n[PULSE TICK] {slug} @ {datetime.now(timezone.utc).isoformat()}")
    acquired, lease_holder = _acquire_tick_lease(slug)
    if not acquired:
        print(f"[LEASE] Tick lease held by another process. Skipping tick for {slug}.")
        return

    try:
        await _tick_inner(slug, lease_holder)
    finally:
        _release_tick_lease(slug, lease_holder)


async def _tick_inner(slug: str, lease_holder: str):
    """Internal tick body with lease already acquired."""
    meta = load_meta(slug)
    
    if meta.get("status") == "complete":
        print(f"[PULSE] Build {slug} already complete")
        return
    
    if meta.get("status") == "stopped":
        print(f"[PULSE] Build {slug} is stopped")
        return

    _heartbeat_tick_lease(slug, lease_holder)
    
    # 0. Reconcile deposits the source of truth: recover drops marked failed/dead
    #    that nonetheless have a real completion deposit on disk. Flip them back to
    #    running so the deposit-scan below re-validates them on this same tick.
    reconciled = reconcile_deposits(slug, meta)
    if reconciled:
        save_meta(slug, meta)
        meta = load_meta(slug)
        print(f"[RECONCILE] Recovered {len(reconciled)} drop(s): {', '.join(reconciled)}")

    # 1. Check for new deposits from running Drops
    running = get_running_drops(meta)
    running += [(d, info) for d, info in meta.get("drops", {}).items() if info.get("status") == "quality_hold"]
    broadcasts_updated = False
    
    for drop_id, info in running:
        deposit = get_deposit(slug, drop_id)
        if deposit:
            print(f"[DEPOSIT] Found deposit for {drop_id}: {deposit.get('status', 'unknown')}")
            try:
                changed = record_deposit_notes(slug, drop_id, deposit)
                if changed:
                    print(f"[NOTES] Recorded implementation notes for {drop_id}")
            except Exception as e:
                print(f"[NOTES WARN] Could not record implementation notes for {drop_id}: {e}")
            
            # Update Drop status based on deposit
            old_status = info.get("status", "unknown")
            new_status = deposit.get("status", "complete")

            review = None
            if new_status == "complete" and info.get("review_protocol"):
                ok, reason, review = pulse_helpers.validate_review(
                    BUILDS_DIR / slug, drop_id, deposit, pulse_helpers.helper_policy(meta))
                if not ok:
                    info["status"] = "failed"
                    info["failure_reason"] = f"validation: review gate: {reason}"
                    info["failed_at"] = datetime.now(timezone.utc).isoformat()
                    update_drop_conversation_status(info.get("conversation_id"), "failed")
                    print(f"[REVIEW GATE FAIL] {drop_id}: {reason}")
                    broadcasts_updated = True
                    continue
                print(f"[REVIEW GATE PASS] {drop_id} ({review.get('reviewer_mode')})")

            if new_status == "complete" and info.get("design_council_protocol"):
                # This distribution ships no design-council gate. A Drop stamped for one
                # elsewhere cannot be verified here, so it fails closed.
                reason = "design council is not installed; the stamped gate cannot be verified"
                info["status"] = "failed"
                info["failure_reason"] = f"validation: council gate: {reason}"
                info["failed_at"] = datetime.now(timezone.utc).isoformat()
                update_drop_conversation_status(info.get("conversation_id"), "failed")
                print(f"[COUNCIL GATE FAIL] {drop_id}: {reason}")
                broadcasts_updated = True
                continue

            if new_status == "complete":
                validation_cfg = load_config().get("validation", {})
                auto_pass = bool(validation_cfg.get("auto_pass_on_validator_error", True))
                if _quality_gate_mode(meta) not in ("off", "shadow"):
                    auto_pass = False
                try:
                    passed, validator_result = await run_validators(slug, drop_id)
                    if passed and _quality_gate_mode(meta) != "off":
                        try:
                            from pulse_quality_gate import validate_completion

                            _heartbeat_tick_lease(slug, lease_holder)
                            gate = await asyncio.to_thread(
                                validate_completion, WORKSPACE, BUILDS_DIR / slug,
                                drop_id, load_drop_brief(slug, drop_id),
                            )
                            if gate is not None and gate.get("action") == "pass":
                                gate = await asyncio.to_thread(
                                    validate_completion, WORKSPACE, BUILDS_DIR / slug,
                                    drop_id, load_drop_brief(slug, drop_id), cached_only=True,
                                )
                        except Exception as exc:
                            if _quality_gate_mode(meta) != "shadow":
                                raise
                            gate = {"action": "observe_error", "error": type(exc).__name__}
                        if gate is not None:
                            validator_result["quality_gate"] = gate
                            if (_quality_gate_mode(meta) == "enforce" and gate.get("action") == "pass"
                                    and gate.get("flags")):
                                previous_review = info.get("quality_review", {})
                                if (previous_review.get("evaluation_id") != gate.get("id")
                                        or previous_review.get("request_hash") != gate.get("request_hash")):
                                    info["quality_review"] = {
                                        "status": "pending", "evaluation_id": gate["id"],
                                        "request_hash": gate["request_hash"], "flags": gate["flags"],
                                    }
                            elif gate.get("action") == "pass":
                                info.pop("quality_review", None)
                            if gate["action"] in ("hold", "revision_requested"):
                                passed = False
                                validator_result["verdict"] = "HOLD"
                                validator_result["reason"] = f"Quality gate: {gate['action']} ({gate.get('error') or ', '.join(gate.get('interventions', []))})"
                    _save_validation_result(slug, drop_id, validator_result)
                    info["validation"] = validator_result
                    if not passed:
                        info["status"] = "quality_hold" if _quality_gate_mode(meta) not in ("off", "shadow") else "failed"
                        info["failure_reason"] = validator_result.get("reason", "Validation failed")
                        info["failed_at"] = datetime.now(timezone.utc).isoformat()
                        update_drop_conversation_status(info.get("conversation_id"), "failed")
                        print(f"[VALIDATOR FAIL] {drop_id}: {info['failure_reason']}")
                        broadcasts_updated = True
                        continue
                    print(f"[VALIDATOR PASS] {drop_id}")
                except Exception as e:
                    error_msg = f"Validator error: {e}"
                    if auto_pass:
                        info["validation_error"] = str(e)
                        _save_validation_result(
                            slug,
                            drop_id,
                            {
                                "drop_id": drop_id,
                                "build_slug": slug,
                                "validated_at": datetime.now(timezone.utc).isoformat(),
                                "verdict": "PASS",
                                "reason": f"{error_msg} (auto-pass)",
                                "mechanical": None,
                                "llm": None,
                            },
                        )
                        print(f"[VALIDATOR WARN] {drop_id}: {error_msg} (auto-pass)")
                    else:
                        info["status"] = "quality_hold" if _quality_gate_mode(meta) not in ("off", "shadow") else "failed"
                        info["failure_reason"] = error_msg
                        info["failed_at"] = datetime.now(timezone.utc).isoformat()
                        update_drop_conversation_status(info.get("conversation_id"), "failed")
                        print(f"[VALIDATOR ERROR] {drop_id}: {error_msg}")
                        broadcasts_updated = True
                        continue
            
            # For pool workers, check if they completed tasks
            pool = meta.get("task_pool", {})
            if pool.get("enabled") and drop_id in pool.get("worker_drops", []):
                # Update completed tasks in pool
                completed_tasks = deposit.get("completed_tasks", [])
                for task_info in completed_tasks:
                    task_id = task_info.get("id")
                    task_status = task_info.get("status", "complete")
                    if task_id:
                        update_task_status(slug, task_id, task_status, drop_id)
            
            if new_status == "complete":
                info["status"] = "complete"
                info.pop("failure_reason", None)
                info.pop("failed_at", None)
                info["completed_at"] = datetime.now(timezone.utc).isoformat()
                update_drop_conversation_status(info.get("conversation_id"), "complete")
                if review is not None:
                    try:
                        amend = pulse_helpers.apply_amendments(
                            BUILDS_DIR / slug, meta, drop_id, review,
                            lambda target: find_drop_brief_path(slug, target))
                        sent = pulse_helpers.notify(slug, meta, amend)
                        print(f"[PLAN] {drop_id}: applied={len(amend['applied'])} noted={len(amend['noted'])} "
                              f"held={len(amend['held'])} skipped={len(amend['skipped'])} notify={sent}")
                    except Exception as e:
                        info["plan_amendment_error"] = str(e)[:300]
                        meta["plan_hold"] = {"source_drop": drop_id, "held_at": datetime.now(timezone.utc).isoformat(),
                                             "description": f"Plan amendment failed; inspect before continuing: {e}"}
                        print(f"[PLAN ERROR] {drop_id}: {e} (build held)")
            elif new_status == "blocked":
                info["status"] = "failed"
                info["failure_reason"] = deposit.get("summary", "Blocked")
                info["failed_at"] = datetime.now(timezone.utc).isoformat()
                update_drop_conversation_status(info.get("conversation_id"), "failed")
            elif new_status == "partial":
                info["status"] = "failed"
                info["failure_reason"] = "Partial completion"
                info["failed_at"] = datetime.now(timezone.utc).isoformat()
                update_drop_conversation_status(info.get("conversation_id"), "failed")
            
            print(f"[STATUS] {drop_id}: {old_status} → {info['status']}")
            broadcasts_updated = True
    
    # 2. Check for dead Drops (running too long)
    now = datetime.now(timezone.utc)
    for drop_id, info in running:
        if info.get("status") != "running":
            continue
        worker_pid = info.get("spawn_worker_pid")
        requested = _parse_iso(info.get("spawn_requested_at"))
        if worker_pid and requested:
            elapsed_spawn = (now - requested).total_seconds()
            # Budget covers one full attempt plus in-worker transient retries.
            if elapsed_spawn > DEFAULT_SPAWN_TIMEOUT * 2 + 300:
                print(f"[SPAWN_TIMEOUT] {drop_id} spawn worker exceeded {int(elapsed_spawn)}s while running")
                if _pid_is_running(worker_pid):
                    try:
                        os.kill(int(worker_pid), 15)
                    except Exception:
                        pass
                info["status"] = "failed"
                info["failure_reason"] = (
                    f"Spawn error: /zo/ask handshake timeout after {int(elapsed_spawn)}s"
                )
                info["failed_at"] = now.isoformat()
                info.pop("spawn_worker_pid", None)
                info.pop("spawn_requested_at", None)
                update_drop_conversation_status(info.get("conversation_id"), "failed")
                _increment_spawn_failures(meta, now.isoformat())
                broadcasts_updated = True
                continue
        if worker_pid and requested and (now - requested).total_seconds() > 5 and not _pid_is_running(worker_pid):
            # Spawn worker died before handing off a healthy worker thread/deposit.
            print(f"[SPAWN_EXIT] {drop_id} spawn worker exited while drop is running")
            info["status"] = "failed"
            info["failure_reason"] = "Spawn error: spawn worker exited unexpectedly"
            info["failed_at"] = now.isoformat()
            info.pop("spawn_worker_pid", None)
            info.pop("spawn_requested_at", None)
            update_drop_conversation_status(info.get("conversation_id"), "failed")
            _increment_spawn_failures(meta, now.isoformat())
            broadcasts_updated = True
            continue
        if worker_pid and requested:
            # While detached spawn is still in-flight, do not apply generic dead-drop timeout.
            continue

        if info.get("status") != "running":
            continue  # Skip if already processed above
        
        started_str = info.get("started_at")
        if not started_str:
            continue
        
        try:
            started = datetime.fromisoformat(started_str.replace("Z", "+00:00"))
            elapsed = now - started
            if elapsed.total_seconds() > DEFAULT_DEAD_THRESHOLD:
                print(f"[DEAD] {drop_id} has been running for {elapsed.total_seconds()/60:.0f} minutes")
                info["status"] = "dead"
                info["dead_at"] = now.isoformat()
                info["dead_reason"] = f"Running for {elapsed.total_seconds()/60:.0f} minutes"
                update_drop_conversation_status(info.get("conversation_id"), "failed")
                broadcasts_updated = True
        except ValueError:
            continue

    # 2b. Check for stuck spawn handshakes
    for drop_id, info in meta.get("drops", {}).items():
        if info.get("status") != "spawning":
            continue
        requested = _parse_iso(info.get("spawn_requested_at"))
        if not requested:
            continue
        elapsed = (now - requested).total_seconds()
        worker_pid = info.get("spawn_worker_pid")
        if worker_pid and elapsed > 5 and not _pid_is_running(worker_pid):
            print(f"[SPAWN_EXIT] {drop_id} spawn worker exited before state transition")
            info["status"] = "failed"
            info["failure_reason"] = "Spawn error: spawn worker exited unexpectedly"
            info["failed_at"] = now.isoformat()
            info.pop("spawn_worker_pid", None)
            info.pop("spawn_requested_at", None)
            broadcasts_updated = True
            continue
        if elapsed > DEFAULT_SPAWN_WORKER_TIMEOUT:
            print(f"[SPAWN_TIMEOUT] {drop_id} stuck in spawning for {int(elapsed)}s")
            if worker_pid and _pid_is_running(worker_pid):
                try:
                    os.kill(int(worker_pid), 15)
                except Exception:
                    pass
            info["status"] = "failed"
            info["failure_reason"] = f"Spawn error: spawn handshake timeout after {int(elapsed)}s"
            info["failed_at"] = now.isoformat()
            info.pop("spawn_worker_pid", None)
            info.pop("spawn_requested_at", None)
            broadcasts_updated = True

    # 2c. Heartbeat stall detection (warning-only — never changes status or kills)
    stall_warnings = check_heartbeat_stalls(slug, meta, now=now)
    for w in stall_warnings:
        print(f"[STALL?] {w['drop_id']}: {w['reason']}")
        _log_recovery_action(slug, {
            "drop_id": w["drop_id"],
            "action": "stall_warning",
            "reason": w["reason"],
        })
    if stall_warnings:
        broadcasts_updated = True

    # 3. Check for first-wins supersession
    if check_first_wins(slug, meta):
        broadcasts_updated = True

    recovery_actions = assess_and_recover(slug, meta=meta)
    if recovery_actions:
        broadcasts_updated = True
    
    # 4. Normalize legacy meta to waves for processing
    _normalize_meta_for_waves(meta)
    
    if _refresh_quality_reviews(slug, meta):
        broadcasts_updated = True

    # 5. Advance wave/stream if current is complete
    wave_advanced = False
    if meta.get("waves"):
        if _advance_wave(meta):
            wave_advanced = True
            broadcasts_updated = True
    else:
        if advance_stream(meta):
            wave_advanced = True
            broadcasts_updated = True
    
    # 6. Spawn ready Drops
    ready = get_ready_drops(meta)
    spawned = []
    
    circuit_open = _spawn_circuit_open(meta)
    if circuit_open:
        circuit = meta.get("spawn_circuit", {})
        print(
            f"[CIRCUIT] Spawn circuit open until {circuit.get('open_until')} "
            f"({circuit.get('open_reason', 'no reason')}). Skipping auto-spawn this tick."
        )

    in_flight = sum(
        1
        for d in meta.get("drops", {}).values()
        if d.get("status") in ("running", "spawning")
    )

    for drop_id in ready:
        try:
            info = meta["drops"][drop_id]

            # Determine effective spawn mode based on build_mode
            build_mode = get_build_mode(meta)

            if build_mode == "rush":
                effective_spawn = "auto"
            elif info.get("spawn_mode"):
                effective_spawn = info["spawn_mode"]
            elif build_mode == "learning" and info.get("engagement_tag") == "mechanical":
                effective_spawn = "auto"
            elif build_mode == "learning":
                effective_spawn = "manual"
            else:
                effective_spawn = info.get("spawn_mode", "auto")

            if pulse_helpers.helper_policy(meta)["enabled"]:
                info["review_protocol"] = pulse_helpers.PROTOCOL_VERSION
            if effective_spawn == "manual":
                launcher_path = ensure_launcher(slug, drop_id)
                if build_mode == "learning":
                    info["status"] = "ready"
                    info["ready_at"] = datetime.now(timezone.utc).isoformat()
                    print(f"[LEARNING] {drop_id} ready for manual launch. Launcher generated.")
                else:
                    info["status"] = "awaiting_manual"
                    info["launcher_created_at"] = datetime.now(timezone.utc).isoformat()
                    print(f"[MANUAL] {drop_id} → launcher at {launcher_path}")
                spawned.append(drop_id)
            else:
                if circuit_open:
                    continue
                if in_flight >= DEFAULT_MAX_CONCURRENT_SPAWNS:
                    print(
                        f"[THROTTLE] {drop_id} deferred: {in_flight} drops in flight "
                        f"(cap {DEFAULT_MAX_CONCURRENT_SPAWNS}); host allows 5 concurrent /zo/ask"
                    )
                    continue
                try:
                    find_drop_brief_path(slug, drop_id)
                except FileNotFoundError:
                    print(f"[BRIEF_MISSING] {drop_id} has no brief yet; deferring spawn to next tick")
                    continue
                model = effective_build_model(meta)
                tracking_id = f"spawn_worker_{slug}_{drop_id}_{int(datetime.now(timezone.utc).timestamp())}"
                pid = launch_spawn_worker(slug, drop_id, model)
                in_flight += 1
                launch_ts = datetime.now(timezone.utc).isoformat()
                info["status"] = "spawning"
                info["conversation_id"] = tracking_id
                info["spawn_requested_at"] = launch_ts
                info["spawn_worker_pid"] = pid
                info["last_progress_at"] = launch_ts
                register_drop_conversation(drop_id, slug, tracking_id)
                spawned.append(drop_id)
                
        except Exception as e:
            print(f"[ERROR] Failed to spawn {drop_id}: {e}")
            meta["drops"][drop_id]["status"] = "failed"
            meta["drops"][drop_id]["failure_reason"] = f"Spawn error: {e}"
            meta["drops"][drop_id]["failed_at"] = datetime.now(timezone.utc).isoformat()
    
    if spawned:
        print(f"[SPAWN] Spawned: {', '.join(spawned)}")
        broadcasts_updated = True
    
    # 7. Check if build is complete
    build_complete = check_build_complete(meta)
    pool_complete = _check_pool_complete(meta)
    
    if build_complete and pool_complete:
        if meta.get("status") != "complete":
            print(f"[COMPLETE] Build {slug} is complete!")
            meta["status"] = "complete"
            meta["completed_at"] = datetime.now(timezone.utc).isoformat()
            
            # Generate summary
            summary = await summarize_build(slug, meta)
            meta["summary"] = summary
            
            broadcasts_updated = True
    
    # 8. Save and update
    _drops = meta.get("drops", {})
    _in_flight = isinstance(_drops, dict) and any(
        isinstance(i, dict) and i.get("status") in ("running", "spawning")
        for i in _drops.values()
    )
    if broadcasts_updated:
        meta["last_progress_at"] = datetime.now(timezone.utc).isoformat()
        save_meta(slug, meta)
        update_status_md(slug, meta)
    elif _in_flight:
        # No state change, but drops are running — refresh STATUS.md so live
        # heartbeat progress, age counters, and stale markers stay current.
        # Display-only: meta is not written when nothing changed.
        update_status_md(slug, meta)

    print(f"[PULSE] Tick complete. Ready: {len(ready)}, Spawned: {len(spawned)}")


def show_status(slug: str):
    """Show build status"""
    meta = load_meta(slug)
    raw_drops = meta.get("drops", {})
    if isinstance(raw_drops, dict):
        drop_items = [
            (drop_id, info) for drop_id, info in raw_drops.items()
            if isinstance(info, dict)
        ]
        if not drop_items and raw_drops:
            summary = {k: v for k, v in raw_drops.items() if isinstance(v, int)}
            print(f"Build: {meta.get('title', slug)}")
            print(f"Status: {meta.get('status', '?')}")
            print(f"Drops (legacy summary form): {summary}")
            return
    elif isinstance(raw_drops, list):
        default_status = "complete" if meta.get("status") in ("complete", "finalized") else "unknown"
        drop_items = []
        for i, d in enumerate(raw_drops):
            if isinstance(d, dict):
                info = dict(d)
                info.setdefault("status", default_status)
                drop_items.append((str(info.get("id", i)), info))
            else:
                drop_items.append((str(i), {"status": str(d)}))
    else:
        drop_items = []
    drops = {drop_id: info for drop_id, info in drop_items}

    complete = sum(1 for d in drops.values() if d.get("status") == "complete")
    running = sum(1 for d in drops.values() if d.get("status") == "running")
    spawning = sum(1 for d in drops.values() if d.get("status") == "spawning")
    awaiting_manual = sum(1 for d in drops.values() if d.get("status") == "awaiting_manual")
    ready_count = sum(1 for d in drops.values() if d.get("status") == "ready")
    pending = sum(1 for d in drops.values() if d.get("status") == "pending")
    superseded = sum(1 for d in drops.values() if d.get("status") == "superseded")
    dead = sum(1 for d in drops.values() if d.get("status") == "dead")
    failed = sum(1 for d in drops.values() if d.get("status") == "failed")
    quality_review = _quality_review_pending(meta) if isinstance(meta.get("drops"), dict) else []

    gate = meta.get("gate")
    gate_line = ""
    if isinstance(gate, dict) and gate.get("reason"):
        gate_line = f"Gate: {gate.get('type', 'gate')} — {gate.get('reason')}\n"

    if meta.get("waves"):
        gate_scope = f"Wave: {meta.get('active_wave', '?')}\n"
    else:
        gate_scope = f"Legacy Stream Gate: {meta.get('current_stream', '?')}/{meta.get('total_streams', '?')}\n"

    # Add pool status if enabled
    pool_status = get_pool_status(meta)
    pool_text = ""
    if pool_status:
        counts = pool_status["counts"]
        pool_text = f"""
Task Pool:
  Pending: {counts['pending']}
  Claimed: {counts['claimed']}
  Complete: {counts['complete']}
  Failed: {counts['failed']}
"""

    print(f"""
Build: {slug}
Status: {meta.get('status', 'unknown')}
{gate_scope}{gate_line}
Drops:
  Complete:        {complete}
  Running:         {running}
  Spawning:        {spawning}
  Awaiting Manual: {awaiting_manual}
  Ready:           {ready_count}
  Pending:         {pending}
  Superseded:      {superseded}
  Dead:            {dead}
  Failed:          {failed}
  Quality review: {len(quality_review)}
  Total:           {len(drops)}
{pool_text}
Progress: {complete}/{len(drops)} ({int(complete/len(drops)*100) if drops else 0}%)
""")

    # Live mid-flight progress for in-flight drops (from heartbeats)
    in_flight = [d for d, info in drops.items() if info.get("status") in ("running", "spawning")]
    if in_flight:
        print("In progress (heartbeats):")
        for d in sorted(in_flight):
            print(f"  {d} — {_heartbeat_status_line(slug, d, drops[d])}")
        print()

    if quality_review:
        print(f"Quality-gate review pending before more work: {', '.join(quality_review)}")
        print(f"Run: python3 Skills/pulse/scripts/pulse.py review-wave {slug}")

    # Regenerate STATUS.md on demand so the file reflects current heartbeat state.
    # Guard on dict-shaped drops (legacy list metas skip file regen).
    if isinstance(meta.get("drops"), dict):
        try:
            update_status_md(slug, meta)
        except Exception as e:
            print(f"[STATUS] Could not refresh STATUS.md: {e}")


def _reset_drop_for_retry(meta: dict, slug: str, drop_id: str, reason: str | None = None) -> None:
    """Reset a Drop to pending inside an already-loaded meta object.

    This mirrors retry_drop's state reset without saving meta mid-recovery,
    preventing stale in-memory meta from overwriting retry state during tick.
    """
    drop_info = meta["drops"][drop_id]

    deposit_path = BUILDS_DIR / slug / "deposits" / f"{drop_id}.json"
    if deposit_path.exists():
        archive_dir = BUILDS_DIR / slug / "deposits" / "archived"
        archive_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        deposit_path.rename(archive_dir / f"{drop_id}_{timestamp}.json")

    filter_path = BUILDS_DIR / slug / "deposits" / f"{drop_id}_filter.json"
    if filter_path.exists():
        archive_dir = BUILDS_DIR / slug / "deposits" / "archived"
        archive_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filter_path.rename(archive_dir / f"{drop_id}_filter_{timestamp}.json")

    previous_retry_count = int(drop_info.get("retry_count", 0))
    drop_info["status"] = "pending"
    drop_info.pop("started_at", None)
    drop_info.pop("conversation_id", None)
    drop_info.pop("failure_reason", None)
    drop_info.pop("failed_at", None)
    drop_info.pop("dead_at", None)
    drop_info.pop("dead_reason", None)
    drop_info.pop("spawn_worker_pid", None)
    drop_info.pop("spawn_requested_at", None)
    drop_info.pop("judgment_requested_at", None)
    drop_info.pop("escalated_at", None)
    drop_info["retry_count"] = previous_retry_count + 1
    drop_info["last_retry"] = datetime.now(timezone.utc).isoformat()

    if reason:
        try:
            brief_path = find_drop_brief_path(slug, drop_id)
            brief_content = brief_path.read_text()
            retry_section = f"""

---

## ⚠️ Retry Context (Attempt {drop_info['retry_count'] + 1})

**Previous attempt failed because:** {reason}

**What to do differently:**
- Address the issue described above
- Review the archived deposit to understand what went wrong
- Follow the brief more carefully

"""
            if "## On Completion" in brief_content:
                brief_content = brief_content.replace("## On Completion", retry_section + "## On Completion")
            else:
                brief_content += retry_section
            brief_path.write_text(brief_content)
        except Exception as e:
            print(f"[RETRY] Warning: Could not update brief: {e}")


def retry_drop(slug: str, drop_id: str, reason: str = None):
    """Reset a Drop to pending, archive old deposit, optionally appends retry reason to brief.
    
    Based on Theo's lesson: If output is bad, don't keep appending corrections.
    Revert and restart with corrected input. This gives the model a clean slate
    with better context rather than compounding errors.
    """
    meta = load_meta(slug)
    
    if drop_id not in meta.get("drops", {}):
        print(f"[ERROR] Drop {drop_id} not found in build {slug}")
        return
    
    drop_info = meta["drops"][drop_id]
    old_status = drop_info.get("status")
    
    # Archive old deposit if exists
    deposit_path = BUILDS_DIR / slug / "deposits" / f"{drop_id}.json"
    if deposit_path.exists():
        archive_dir = BUILDS_DIR / slug / "deposits" / "archived"
        archive_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        archive_path = archive_dir / f"{drop_id}_{timestamp}.json"
        deposit_path.rename(archive_path)
        print(f"[RETRY] Archived old deposit to {archive_path.name}")
    
    # Archive filter result if exists
    filter_path = BUILDS_DIR / slug / "deposits" / f"{drop_id}_filter.json"
    if filter_path.exists():
        archive_dir = BUILDS_DIR / slug / "deposits" / "archived"
        archive_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        archive_path = archive_dir / f"{drop_id}_filter_{timestamp}.json"
        filter_path.rename(archive_path)
    
    # Reset Drop status
    drop_info["status"] = "pending"
    drop_info.pop("started_at", None)
    drop_info.pop("conversation_id", None)
    drop_info.pop("failure_reason", None)
    drop_info["retry_count"] = drop_info.get("retry_count", 0) + 1
    drop_info["last_retry"] = datetime.now(timezone.utc).isoformat()

    # Rewind the wave pointer if it advanced past this drop's wave on escalation,
    # otherwise get_ready_drops() filters the retried drop out and retry is a no-op.
    drop_wave = _find_drop_wave(meta, drop_id)
    active_wave = meta.get("active_wave")
    if drop_wave and active_wave and drop_wave != active_wave:
        try:
            if parse_wave_key(drop_wave) < parse_wave_key(active_wave):
                meta["active_wave"] = drop_wave
                print(f"[RETRY] Rewound active_wave from {active_wave} to {drop_wave}")
        except ValueError:
            pass

    # Unblock the build so the next tick can spawn the retried drop
    if meta.get("status") == "blocked":
        meta["status"] = "active"
        meta.pop("blocked_at", None)
        meta.pop("blocked_reason", None)
        print("[RETRY] Build status reset from 'blocked' to 'active'")
    
    # Optionally update brief with retry reason
    if reason:
        try:
            brief_path = find_drop_brief_path(slug, drop_id)
            brief_content = brief_path.read_text()
            
            # Append retry context section
            retry_section = f"""

---

## ⚠️ Retry Context (Attempt {drop_info['retry_count'] + 1})

**Previous attempt failed because:** {reason}

**What to do differently:**
- Address the issue described above
- Review the archived deposit to understand what went wrong
- Follow the brief more carefully

"""
            # Insert before "## On Completion" if it exists, otherwise append
            if "## On Completion" in brief_content:
                brief_content = brief_content.replace("## On Completion", retry_section + "## On Completion")
            else:
                brief_content += retry_section
            
            brief_path.write_text(brief_content)
            print(f"[RETRY] Updated brief with retry context")
        except Exception as e:
            print(f"[RETRY] Warning: Could not update brief: {e}")
    
    save_meta(slug, meta)
    update_status_md(slug, meta)
    
    print(f"[RETRY] {drop_id} reset from '{old_status}' to 'pending' (attempt {drop_info['retry_count'] + 1})")
    print(f"[RETRY] Run 'pulse tick {slug}' or wait for the next scheduled tick")


def validate_plan(slug: str):
    """Validate plan completeness before starting a build.
    
    Based on Theo's lesson: Plans are context vehicles. An incomplete plan
    means the model will guess, and guessing compounds errors across Drops.
    """
    validator_path = SKILLS_DIR / "pulse_plan_validator.py"
    
    if not validator_path.exists():
        print(f"[ERROR] Plan validator not found at {validator_path}")
        return
    
    result = subprocess.run(
        ["python3", str(validator_path), slug],
        capture_output=False,
        cwd=str(WORKSPACE)
    )
    
    if result.returncode == 0:
        print(f"\n✅ Plan validation passed. Safe to start build.")
    else:
        print(f"\n❌ Plan validation failed. Fix issues before starting build.")
        print(f"   Run: python3 {validator_path} {slug} --fix")


def grill_build(slug: str) -> int:
    from pulse_grill import analyze, render_markdown, write_report

    result = analyze(slug)
    report_path = write_report(slug, result)
    print(f"[GRILL] Report written: {report_path}")
    print(render_markdown(result))
    return 0 if result.get("recommendation") != "do_not_start" else 2


def review_wave(slug: str) -> int:
    path = render_notes(slug)
    summary = summarize_review(slug)
    meta = load_meta(slug)
    pending = _quality_review_pending(meta)
    print(f"[REVIEW] Implementation notes rendered: {path}")
    print(json.dumps(summary, indent=2))
    if pending:
        for drop_id in pending:
            info = meta["drops"][drop_id]
            gate = info.get("validation", {}).get("quality_gate", {})
            print(json.dumps({
                "drop_id": drop_id,
                "evaluation_id": info["quality_review"]["evaluation_id"],
                "flags": info["quality_review"]["flags"],
                "scores": gate.get("scores", {}),
                "evidence_packet": str(BUILDS_DIR / slug / "quality" / f"{drop_id}.json"),
            }, indent=2))
        print("[REVIEW] Read the brief, packet and artifacts; approve-quality requires a named, evidence-based reason. The quality gate provided scores, not explanations.")
        return 2
    if summary.get("requires_orchestrator_review"):
        print("[REVIEW] Orchestrator should review deviations before adapting future plans or spawning dependent waves.")
        return 2
    return 0


def approve_quality_review(slug: str, drop_id: str, actor: str, reason: str) -> int:
    if not actor.strip() or not reason.strip():
        raise ValueError("Reviewer and evidence-based reason are required")
    acquired, holder = _acquire_tick_lease(slug)
    if not acquired:
        print("[REVIEW] An active Pulse tick owns this build; retry after it finishes")
        return 2
    try:
        with locked_meta(slug) as meta:
            info = meta.get("drops", {}).get(drop_id, {})
            review = info.get("quality_review", {})
            if not isinstance(review, dict):
                raise ValueError("Invalid quality-gate review record")
            if (_quality_gate_mode(meta) != "enforce" or info.get("status") != "complete"
                    or review.get("status") != "pending"):
                raise ValueError("No pending enforced quality-gate flag for this completed worker")
            from pulse_quality_gate import validate_completion
            result = validate_completion(WORKSPACE, BUILDS_DIR / slug, drop_id,
                                         load_drop_brief(slug, drop_id), cached_only=True)
            if (not result or result.get("action") != "pass" or not result.get("cached")
                    or result.get("id") != review.get("evaluation_id")
                    or result.get("request_hash") != review.get("request_hash")
                    or result.get("flags") != review.get("flags")):
                raise ValueError("Quality-gate result or source evidence changed; review cannot be approved")
            review.update(status="accepted", actor=actor.strip(), reason=reason.strip(),
                          reviewed_at=datetime.now(timezone.utc).isoformat())
        update_status_md(slug, load_meta(slug))
        print(f"[REVIEW] Accepted {drop_id} evaluation {result['id']}; next tick may advance the wave")
        return 0
    finally:
        _release_tick_lease(slug, holder)


# ============================================================================
# SMART SENTINEL: RECOVERY ENGINE
# ============================================================================

def _get_recovery_config(meta: dict) -> dict:
    """Get recovery config from meta.json, falling back to RECOVERY_DEFAULTS."""
    config = dict(RECOVERY_DEFAULTS)
    build_overrides = meta.get("recovery", {})
    config.update(build_overrides)
    config["max_auto_retries"] = 0
    config["enable_ai_judgment"] = False
    return config


def _classify_failure(drop_id: str, info: dict, slug: str) -> str:
    """Classify a failure type for recovery rule matching.

    Returns one of: 'dead_timeout', 'spawn_error', 'content_error', 'unknown'
    """
    status = info.get("status", "")

    if status == "dead":
        return "dead_timeout"

    reason = info.get("failure_reason", "") or ""
    reason_lower = reason.lower()

    spawn_signals = ["spawn error", "api returned", "timeout", "connection", "zo_client_identity_token"]
    if any(sig in reason_lower for sig in spawn_signals):
        return "spawn_error"

    deposit = get_deposit(slug, drop_id)
    if deposit:
        dep_status = deposit.get("status", "")
        if dep_status in ("blocked", "partial"):
            return "content_error"

    if reason:
        return "content_error"

    return "unknown"


def _log_recovery_action(slug: str, action: dict) -> None:
    """Append a recovery action to RECOVERY_LOG.jsonl (P39: Audit Everything)."""
    log_path = BUILDS_DIR / slug / "RECOVERY_LOG.jsonl"
    action["timestamp"] = datetime.now(timezone.utc).isoformat()
    with open(log_path, "a") as f:
        f.write(json.dumps(action) + "\n")


def _check_build_stale(slug: str, meta: dict, config: dict) -> bool:
    """Check if a build is stale (active too long with no progress)."""
    started_str = meta.get("started_at")
    if not started_str:
        return False

    now = datetime.now(timezone.utc)
    try:
        started = datetime.fromisoformat(started_str.replace("Z", "+00:00"))
    except ValueError:
        return False

    stale_hours = config.get("stale_threshold_hours", 4)
    if (now - started).total_seconds() < stale_hours * 3600:
        return False

    last_progress_str = meta.get("last_progress_at")
    if not last_progress_str:
        return True

    try:
        last_progress = datetime.fromisoformat(last_progress_str.replace("Z", "+00:00"))
    except ValueError:
        return True

    no_progress_minutes = config.get("stale_no_progress_minutes", 60)
    return (now - last_progress).total_seconds() > no_progress_minutes * 60


def _check_wave_death(meta: dict, config: dict) -> bool:
    """Check if all blocking Drops in the current wave are dead/failed with retries exhausted."""
    waves = meta.get("waves", {})
    active_wave = meta.get("active_wave")
    if not waves or not active_wave:
        return False

    wave_drops = waves.get(active_wave, [])
    if not wave_drops:
        return False

    drops = meta.get("drops", {})
    max_retries = config.get("max_auto_retries", 2)
    terminal_statuses = {"dead", "failed"}

    blocking_drops = [d for d in wave_drops if drops.get(d, {}).get("blocking", True)]
    if not blocking_drops:
        return False

    for drop_id in blocking_drops:
        info = drops.get(drop_id, {})
        status = info.get("status", "pending")
        if status not in terminal_statuses:
            return False
        if info.get("retry_count", 0) < max_retries:
            return False

    return True


def assess_and_recover(slug: str, meta: dict = None, dry_run: bool = False) -> list[dict]:
    """Assess build health and execute recovery actions.

    Deterministic rules applied in priority order:
      R1: dead + retry_count < max → auto-retry with timeout context
      R2: failed + spawn_error + retry_count < max → auto-retry
      R3: failed + content_error → needs AI judgment (escalate)
      R4: all blocking drops in wave dead/failed + retries exhausted → build blocked
      R5: build active > threshold with no recent progress → stale escalation

    Returns list of action dicts describing what was done.
    """
    if meta is None:
        meta = load_meta(slug)

    if meta.get("status") not in ("active",):
        return []

    config = _get_recovery_config(meta)
    max_retries = config.get("max_auto_retries", 2)
    actions: list[dict] = []
    drops = meta.get("drops", {})
    now = datetime.now(timezone.utc)

    # Scan for dead/failed drops needing recovery
    for drop_id, info in drops.items():
        status = info.get("status", "")
        if status not in ("dead", "failed"):
            continue

        retry_count = info.get("retry_count", 0)
        failure_type = _classify_failure(drop_id, info, slug)

        # R1: Dead timeout — auto-retry if under limit
        if failure_type == "dead_timeout" and retry_count < max_retries:
            action = {
                "drop_id": drop_id,
                "rule": "R1",
                "action": "auto_retry",
                "failure_type": failure_type,
                "reason": f"Dead (timeout), auto-retry {retry_count + 1}/{max_retries}",
                "retry_number": retry_count + 1,
            }
            if not dry_run:
                retry_reason = (
                    "Previous attempt died (no response within timeout). "
                    "Focus on completing the core requirement first. "
                    "If blocked, write a deposit with status 'blocked' immediately."
                )
                _reset_drop_for_retry(meta, slug, drop_id, retry_reason)
                info["auto_retried_at"] = now.isoformat()
                info["auto_retry_reason"] = action["reason"]
                info["recovery_source"] = "tick_auto"
            if not dry_run:
                _log_recovery_action(slug, action)
            actions.append(action)
            print(f"[RECOVERY] R1: {drop_id} auto-retried ({retry_count + 1}/{max_retries})")
            continue

        # R2: Spawn error — auto-retry if under limit
        if failure_type == "spawn_error" and retry_count < max_retries:
            action = {
                "drop_id": drop_id,
                "rule": "R2",
                "action": "auto_retry",
                "failure_type": failure_type,
                "reason": f"Spawn error (transient), auto-retry {retry_count + 1}/{max_retries}",
                "retry_number": retry_count + 1,
            }
            if not dry_run:
                retry_reason = (
                    "Previous attempt failed during spawn (transient API error). "
                    "This is likely a temporary issue. Proceed normally."
                )
                _reset_drop_for_retry(meta, slug, drop_id, retry_reason)
                info["auto_retried_at"] = now.isoformat()
                info["auto_retry_reason"] = action["reason"]
                info["recovery_source"] = "tick_auto"
            if not dry_run:
                _log_recovery_action(slug, action)
            actions.append(action)
            print(f"[RECOVERY] R2: {drop_id} auto-retried (spawn error, {retry_count + 1}/{max_retries})")
            continue

        # R3: Content/logic error — escalate for judgment (rising edge only:
        # without the stamp this re-logged every tick — 29k-entry RECOVERY_LOGs)
        if failure_type == "content_error":
            if info.get("judgment_requested_at"):
                continue
            action = {
                "drop_id": drop_id,
                "rule": "R3",
                "action": "needs_judgment",
                "failure_type": failure_type,
                "reason": info.get("failure_reason", "Content/logic failure"),
            }
            if not dry_run:
                info["judgment_requested_at"] = now.isoformat()
                _log_recovery_action(slug, action)
            actions.append(action)
            print(f"[RECOVERY] R3: {drop_id} needs AI judgment (content error)")
            continue

        # Retries exhausted — escalate
        if retry_count >= max_retries:
            if info.get("escalated_at"):
                continue
            action = {
                "drop_id": drop_id,
                "rule": "R1/R2_exhausted",
                "action": "escalate",
                "failure_type": failure_type,
                "reason": f"Retries exhausted ({retry_count}/{max_retries})",
            }
            if not dry_run:
                info["escalated_at"] = now.isoformat()
                meta["status"] = "blocked"
                meta["blocked_at"] = now.isoformat()
                meta["blocked_reason"] = action["reason"]
                _log_recovery_action(slug, action)
            actions.append(action)
            print(f"[RECOVERY] {drop_id} retries exhausted — escalating")
            continue

        # Unknown failure — escalate (rising edge only)
        if info.get("escalated_at"):
            continue
        action = {
            "drop_id": drop_id,
            "rule": "R_unknown",
            "action": "escalate",
            "failure_type": failure_type,
            "reason": info.get("failure_reason", "Unknown failure type"),
        }
        if not dry_run:
            info["escalated_at"] = now.isoformat()
            _log_recovery_action(slug, action)
        actions.append(action)

    # R4: Wave death — all blocking drops in current wave failed with retries exhausted
    if _check_wave_death(meta, config):
        action = {
            "drop_id": "*",
            "rule": "R4",
            "action": "escalate",
            "failure_type": "wave_death",
            "reason": f"All blocking drops in {meta.get('active_wave', '?')} are dead/failed with retries exhausted",
        }
        if not dry_run:
            meta["status"] = "blocked"
            meta["blocked_at"] = now.isoformat()
            meta["blocked_reason"] = action["reason"]
            _log_recovery_action(slug, action)
        actions.append(action)
        print(f"[RECOVERY] R4: Build BLOCKED — {action['reason']}")

    # R5: Stale build detection (rising edge: re-escalate only after new progress)
    if _check_build_stale(slug, meta, config) and meta.get("status") != "blocked":
        stamp = meta.get("stale_escalated_at")
        last_progress = meta.get("last_progress_at") or ""
        escalated_for = meta.get("stale_escalated_for", "")
        already_escalated = bool(stamp) and escalated_for == last_progress
        if not already_escalated:
            action = {
                "drop_id": "*",
                "rule": "R5",
                "action": "escalate",
                "failure_type": "stale",
                "reason": f"Build active >{config.get('stale_threshold_hours', 4)}h with no progress in >{config.get('stale_no_progress_minutes', 60)}min",
            }
            if not dry_run:
                meta["stale_escalated_at"] = now.isoformat()
                meta["stale_escalated_for"] = last_progress
                _log_recovery_action(slug, action)
            actions.append(action)
            print(f"[RECOVERY] R5: Build stale — {action['reason']}")

    # Save meta if mutations occurred (non-dry-run)
    if actions and not dry_run:
        save_meta(slug, meta)
        update_status_md(slug, meta)

    return actions


def validate_integration_test_evidence(results_path: Path, *, process_returncode: int) -> tuple[bool, int]:
    """Accept successful integration evidence only when at least one test executed."""
    try:
        evidence = json.loads(results_path.read_text(encoding="utf-8"))
        executed = int(evidence.get("total", 0))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False, 0
    return process_returncode == 0 and executed > 0, executed


async def finalize_build(slug: str):
    """Run post-build finalization: safety checks, integration tests, harvest learnings"""
    print(f"\n[FINALIZE] {slug}")
    
    meta = load_meta(slug)
    results = {
        "slug": slug,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "verification": None,
        "integration_tests": None,
        "learnings_harvested": 0,
        "success": True
    }

    if _quality_gate_mode(meta) not in ("off", "shadow"):
        quality_failures = {}
        for drop_id, info in meta.get("drops", {}).items():
            if info.get("status") == "superseded":
                continue
            if info.get("status") != "complete":
                quality_failures[drop_id] = {"error": "drop_not_accepted"}
                continue
            try:
                from pulse_quality_gate import validate_completion

                gate = await asyncio.to_thread(
                    validate_completion, WORKSPACE, BUILDS_DIR / slug, drop_id,
                    load_drop_brief(slug, drop_id), cached_only=True,
                )
                if not gate or gate.get("action") != "pass":
                    quality_failures[drop_id] = gate or {"error": "missing_quality_result"}
            except Exception as exc:
                quality_failures[drop_id] = {"error": type(exc).__name__}
        if quality_failures:
            results.update(success=False, quality_gate={"passed": False, "drops": quality_failures})
            (BUILDS_DIR / slug / "FINALIZATION.json").write_text(json.dumps(results, indent=2))
            meta["finalization_passed"] = False
            for drop_id in quality_failures:
                info = meta["drops"][drop_id]
                if info.get("status") == "complete":
                    info["status"] = "quality_hold"
                    info["failure_reason"] = "Finalization requires a current accepted evaluation"
            if meta.get("status") in ("complete", "finalized"):
                meta["status"] = "active"
            save_meta(slug, meta)
            update_status_md(slug, meta)
            print("[FINALIZE] Held: quality checks are unresolved; no evaluator calls made")
            return results
        results["quality_gate"] = {"passed": True}
    
    # 1. Verify artifacts
    print("[FINALIZE] Verifying artifacts...")
    try:
        verify_result = subprocess.run(
            ["python3", str(SKILLS_DIR / "pulse_safety.py"), "verify", slug],
            capture_output=True, text=True, cwd=str(WORKSPACE)
        )
        results["verification"] = {
            "passed": verify_result.returncode == 0,
            "output": verify_result.stdout
        }
        if verify_result.returncode == 0:
            print("[FINALIZE] ✅ Artifact verification passed")
        else:
            print(f"[FINALIZE] ❌ Artifact verification failed")
            results["success"] = False
    except Exception as e:
        print(f"[FINALIZE] Verification error: {e}")
        results["verification"] = {"passed": False, "error": str(e)}
        results["success"] = False
    
    # 2. Run integration tests
    print("[FINALIZE] Running integration tests...")
    try:
        test_result = subprocess.run(
            ["python3", str(SKILLS_DIR / "pulse_integration_test.py"), "run", slug],
            capture_output=True, text=True, cwd=str(WORKSPACE)
        )
        tests_passed, tests_executed = validate_integration_test_evidence(
            BUILDS_DIR / slug / "INTEGRATION_RESULTS.json",
            process_returncode=test_result.returncode,
        )
        results["integration_tests"] = {
            "passed": tests_passed,
            "executed": tests_executed,
            "output": test_result.stdout
        }
        if tests_passed:
            print("[FINALIZE] ✅ Integration tests passed")
        else:
            print(f"[FINALIZE] ❌ Integration tests failed")
            results["success"] = False
    except Exception as e:
        print(f"[FINALIZE] Test error: {e}")
        results["integration_tests"] = {"passed": False, "error": str(e)}
        results["success"] = False
    
    # 3. Learnings harvest removed (system-learnings purged 2026-06-10)
    results["learnings_harvested"] = 0
    
    # 4. Save finalization results
    finalize_path = BUILDS_DIR / slug / "FINALIZATION.json"
    with open(finalize_path, "w") as f:
        json.dump(results, f, indent=2)
    
    # 5. Sync drop statuses from deposits
    deposits_dir = BUILDS_DIR / slug / "deposits"
    if deposits_dir.exists():
        for deposit_file in deposits_dir.glob("*.json"):
            try:
                with open(deposit_file) as f:
                    deposit = json.load(f)
                drop_id = deposit.get("drop_id")
                deposit_status = deposit.get("status")
                if drop_id and drop_id in meta.get("drops", {}):
                    current = meta["drops"][drop_id].get("status")
                    # Only update if deposit says complete and meta doesn't
                    if deposit_status == "complete" and current != "complete":
                        meta["drops"][drop_id]["status"] = "complete"
                        meta["drops"][drop_id]["completed_at"] = deposit.get("timestamp", datetime.now(timezone.utc).isoformat())
                        # Clean up failure fields if present
                        meta["drops"][drop_id].pop("failure_reason", None)
                        meta["drops"][drop_id].pop("failed_at", None)
                        print(f"[FINALIZE] Synced {drop_id} → complete from deposit")
            except Exception as e:
                print(f"[FINALIZE] Warning: Could not read deposit {deposit_file.name}: {e}")
    
    # 6. Update meta status
    meta["finalized_at"] = datetime.now(timezone.utc).isoformat()
    meta["finalization_passed"] = results["success"]
    if results["success"]:
        meta["status"] = "finalized"
    save_meta(slug, meta)
    
    # 7. Finalization summary (log only; no outbound notifications)
    if not results["success"]:
        failures = []
        if not results.get("verification", {}).get("passed", True):
            failures.append("artifacts")
        if not results.get("integration_tests", {}).get("passed", True):
            failures.append("tests")
        print(f"[FINALIZE] {slug} failed: {', '.join(failures)}. Review needed.")
    
    print(f"[FINALIZE] Complete. Success: {results['success']}")
    return results


def rush_mode(slug: str, drop_id: str = None, wave: str = None):
    """Override learning mode for specified scope."""
    meta = load_meta(slug)

    if not drop_id and not wave:
        meta["build_mode"] = "rush"
        save_meta(slug, meta)
        update_status_md(slug, meta)
        print(f"[RUSH] Build {slug} switched to rush mode. All Drops will auto-spawn.")
        return

    if drop_id:
        if drop_id in meta.get("drops", {}):
            meta["drops"][drop_id]["spawn_mode"] = "auto"
            if meta["drops"][drop_id].get("status") == "ready":
                meta["drops"][drop_id]["status"] = "pending"
            save_meta(slug, meta)
            update_status_md(slug, meta)
            print(f"[RUSH] {drop_id} set to auto-spawn.")
        else:
            print(f"Error: Drop {drop_id} not found in {slug}")
            return

    if wave:
        wave_drops = (meta.get("waves") or {}).get(wave, [])
        if not wave_drops:
            print(f"Error: Wave {wave} not found or empty in {slug}")
            return
        count = 0
        for did in wave_drops:
            if did in meta.get("drops", {}):
                meta["drops"][did]["spawn_mode"] = "auto"
                if meta["drops"][did].get("status") == "ready":
                    meta["drops"][did]["status"] = "pending"
                count += 1
        save_meta(slug, meta)
        update_status_md(slug, meta)
        print(f"[RUSH] Wave {wave}: {count} Drops set to auto-spawn.")


def main():
    parser = argparse.ArgumentParser(description="Pulse Build Orchestration")
    subparsers = parser.add_subparsers(dest="command")
    
    start_parser = subparsers.add_parser("start", help="Begin automated orchestration")
    start_parser.add_argument("slug", help="Build slug")
    
    status_parser = subparsers.add_parser("status", help="Show current build status")
    status_parser.add_argument("slug", help="Build slug")
    
    stop_parser = subparsers.add_parser("stop", help="Gracefully stop orchestration")
    stop_parser.add_argument("slug", help="Build slug")
    
    resume_parser = subparsers.add_parser("resume", help="Resume a stopped build")
    resume_parser.add_argument("slug", help="Build slug")
    
    tick_parser = subparsers.add_parser("tick", help="Run single orchestration cycle (for scheduled tasks)")
    tick_parser.add_argument("slug", help="Build slug")

    reconcile_parser = subparsers.add_parser("reconcile", help="Recover drops marked failed/dead that have a valid completion deposit")
    reconcile_parser.add_argument("slug", help="Build slug")
    reconcile_parser.add_argument("--dry-run", action="store_true", help="Show what would be reconciled without mutating meta")
    
    finalize_parser = subparsers.add_parser("finalize", help="Run post-build finalization (safety, tests, learnings)")
    finalize_parser.add_argument("slug", help="Build slug")

    spawn_one_parser = subparsers.add_parser("spawn-one", help="Internal: spawn one drop via detached worker")
    spawn_one_parser.add_argument("slug", help="Build slug")
    spawn_one_parser.add_argument("drop_id", help="Drop ID")
    spawn_one_parser.add_argument("--model", help="Optional model override")
    
    launch_parser = subparsers.add_parser("launch", help="Print launcher path and paste-prompt contents")
    launch_parser.add_argument("slug", help="Build slug")
    launch_parser.add_argument("drop_id", help="Drop ID")
    
    retry_parser = subparsers.add_parser("retry", help="Reset a failed/bad Drop and re-edit its brief")
    retry_parser.add_argument("slug", help="Build slug")
    retry_parser.add_argument("drop_id", help="Drop ID to retry")
    retry_parser.add_argument("--reason", "-r", help="Why the retry is needed (appended to brief)")
    
    validate_parser = subparsers.add_parser("validate", help="Validate plan completeness before start")
    validate_parser.add_argument("slug", help="Build slug")

    grill_parser = subparsers.add_parser("grill", help="Run pre-build Grill Gate")
    grill_parser.add_argument("slug", help="Build slug")

    notes_parser = subparsers.add_parser("notes", help="Render implementation notes")
    notes_parser.add_argument("slug", help="Build slug")

    review_wave_parser = subparsers.add_parser("review-wave", help="Review worker deviations before next wave")
    review_wave_parser.add_argument("slug", help="Build slug")

    quality_review_parser = subparsers.add_parser("approve-quality", help="Accept a flagged quality-gate result after managing-thread evidence review")
    quality_review_parser.add_argument("slug", help="Build slug")
    quality_review_parser.add_argument("drop_id", help="Completed worker ID")
    quality_review_parser.add_argument("--actor", required=True, help="Named managing reviewer")
    quality_review_parser.add_argument("--reason", required=True, help="Evidence-based acceptance reason")

    
    rush_parser = subparsers.add_parser("rush", help="Override learning mode to auto-spawn")
    rush_parser.add_argument("slug", help="Build slug")
    rush_parser.add_argument("--drop", help="Auto-spawn specific Drop")
    rush_parser.add_argument("--wave", help="Auto-spawn all Drops in a wave")

    heartbeat_parser = subparsers.add_parser("heartbeat", help="Worker: report mid-flight progress")
    heartbeat_parser.add_argument("slug", help="Build slug")
    heartbeat_parser.add_argument("drop_id", help="Drop ID")
    heartbeat_parser.add_argument("--phase", default="", help="Short current step, e.g. 'writing chapel page'")
    heartbeat_parser.add_argument("--pct", default=None, help="Rough completion 0-100")
    heartbeat_parser.add_argument("--note", default="", help="Optional extra detail")

    args = parser.parse_args()
    
    if args.command == "start":
        started = start_build(args.slug)
        if started:
            asyncio.run(tick(args.slug))
    elif args.command == "status":
        show_status(args.slug)
    elif args.command == "stop":
        stop_build(args.slug)
    elif args.command == "resume":
        resumed = resume_build(args.slug)
        if resumed:
            asyncio.run(tick(args.slug))
    elif args.command == "tick":
        asyncio.run(tick(args.slug))
    elif args.command == "reconcile":
        meta = load_meta(args.slug)
        if args.dry_run:
            import copy
            preview = copy.deepcopy(meta)
            changed = reconcile_deposits(args.slug, preview)
            print(f"[RECONCILE] (dry-run) Would recover {len(changed)} drop(s): {', '.join(changed) or '(none)'}")
        else:
            changed = reconcile_deposits(args.slug, meta)
            if changed:
                save_meta(args.slug, meta)
                update_status_md(args.slug, meta)
                print(f"[RECONCILE] Recovered {len(changed)} drop(s): {', '.join(changed)}")
            else:
                print("[RECONCILE] No drops needed reconciliation")
    elif args.command == "finalize":
        asyncio.run(finalize_build(args.slug))
    elif args.command == "spawn-one":
        raise SystemExit(spawn_one(args.slug, args.drop_id, args.model))
    elif args.command == "launch":
        launcher_path = ensure_launcher(args.slug, args.drop_id)
        print(f"Launcher: {launcher_path}")
        print(launcher_path.read_text())
    elif args.command == "retry":
        retry_drop(args.slug, args.drop_id, args.reason)
    elif args.command == "validate":
        validate_plan(args.slug)
    elif args.command == "grill":
        raise SystemExit(grill_build(args.slug))
    elif args.command == "notes":
        print(render_notes(args.slug))
    elif args.command == "review-wave":
        raise SystemExit(review_wave(args.slug))
    elif args.command == "approve-quality":
        raise SystemExit(approve_quality_review(args.slug, args.drop_id, args.actor, args.reason))
    elif args.command == "rush":
        rush_mode(args.slug, args.drop, args.wave)
    elif args.command == "heartbeat":
        path = write_heartbeat(args.slug, args.drop_id, phase=args.phase, pct=args.pct, note=args.note)
        print(f"[HEARTBEAT] {args.drop_id}: {args.phase or '(no phase)'} → {path}")


if __name__ == "__main__":
    main()
