#!/usr/bin/env python3
"""Regression coverage for deposit completion versus stale spawn-worker state."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pulse


BUILDS_DIR = Path(__file__).resolve().parents[3] / "N5" / "builds"
TEST_SLUG = "test-deposit-completion-race"


def _write_build() -> Path:
    build_dir = BUILDS_DIR / TEST_SLUG
    if build_dir.exists():
        shutil.rmtree(build_dir)
    (build_dir / "drops").mkdir(parents=True)
    (build_dir / "deposits").mkdir()
    (build_dir / "artifacts").mkdir()
    now = datetime.now(timezone.utc)
    meta = {
        "slug": TEST_SLUG,
        "title": "Deposit Completion Race",
        "status": "active",
        "started_at": now.isoformat(),
        "last_progress_at": now.isoformat(),
        "active_wave": "W1",
        "waves": {"W1": ["D1.1"], "W2": []},
        "drops": {
            "D1.1": {
                "name": "Completed deposit must win",
                "stream": 1,
                "order": 1,
                "depends_on": [],
                "spawn_mode": "manual",
                "blocking": True,
                "status": "running",
                "started_at": (now - timedelta(minutes=2)).isoformat(),
                "spawn_requested_at": (now - timedelta(minutes=2)).isoformat(),
                "spawn_worker_pid": 99999999,
            }
        },
    }
    (build_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    (build_dir / "drops" / "D1.1-test.md").write_text("# D1.1\n\n## On Completion\n")
    deposit = {
        "drop_id": "D1.1",
        "status": "complete",
        "summary": "Verified completion",
        "artifacts": [],
        "files_touched": [],
        "plan_deviations": [],
        "schema_deviations": [],
        "assumption_changes": [],
        "scope_deviations": [],
        "collision_risks": [],
        "followup_required": [],
        "learnings": [],
        "errors": [],
    }
    (build_dir / "deposits" / "D1.1.json").write_text(json.dumps(deposit, indent=2))
    return build_dir


def test_completed_deposit_is_not_reverted_by_stale_spawn_exit(monkeypatch) -> None:
    build_dir = _write_build()

    async def validators(_slug: str, _drop_id: str):
        return True, {"verdict": "PASS", "reason": "fixture"}

    monkeypatch.setattr(pulse, "run_validators", validators)
    monkeypatch.setattr(pulse, "record_deposit_notes", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(pulse, "update_drop_conversation_status", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(pulse, "update_status_md", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(pulse, "summarize_build", lambda *_args, **_kwargs: asyncio.sleep(0, result="complete"))

    try:
        asyncio.run(pulse.tick(TEST_SLUG))
        saved = json.loads((build_dir / "meta.json").read_text())
        info = saved["drops"]["D1.1"]
        assert info["status"] == "complete"
        assert info["validation"]["verdict"] == "PASS"
        assert info.get("retry_count", 0) == 0
        assert not any(build_dir.glob("artifacts/spawn-D1.1.log"))
    finally:
        shutil.rmtree(build_dir, ignore_errors=True)
