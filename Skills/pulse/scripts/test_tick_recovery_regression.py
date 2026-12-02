#!/usr/bin/env python3
"""Regression coverage for Pulse tick recovery wiring."""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pulse


BUILDS_DIR = Path(__file__).resolve().parents[3] / "N5" / "builds"
TEST_SLUG = "test-tick-recovery-regression"


def _write_build() -> Path:
    build_dir = BUILDS_DIR / TEST_SLUG
    if build_dir.exists():
        shutil.rmtree(build_dir)
    (build_dir / "drops").mkdir(parents=True)
    (build_dir / "deposits").mkdir()
    (build_dir / "artifacts").mkdir()
    now = datetime.now(timezone.utc).isoformat()
    meta = {
        "slug": TEST_SLUG,
        "title": "Tick Recovery Regression",
        "status": "active",
        "started_at": now,
        "last_progress_at": now,
        "active_wave": "W1",
        "waves": {"W1": ["D1.1"]},
        "drops": {
            "D1.1": {
                "name": "Spawn failure should recover",
                "stream": 1,
                "order": 1,
                "depends_on": [],
                "spawn_mode": "manual",
                "blocking": True,
                "status": "failed",
                "failure_reason": "Spawn error: API returned 500: Agent run failed",
                "failed_at": now,
            }
        },
    }
    (build_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    (build_dir / "drops" / "D1.1-test.md").write_text("# D1.1\n\n## On Completion\n")
    return build_dir


def test_get_deposit_ignores_zero_byte_incomplete_file() -> None:
    build_dir = _write_build()
    try:
        deposit_path = build_dir / "deposits" / "D1.1.json"
        deposit_path.write_text("")
        assert pulse.get_deposit(TEST_SLUG, "D1.1") is None
    finally:
        shutil.rmtree(build_dir, ignore_errors=True)


def test_assess_and_recover_resets_spawn_failure_without_stale_overwrite() -> None:
    build_dir = _write_build()
    try:
        meta = pulse.load_meta(TEST_SLUG)
        actions = pulse.assess_and_recover(TEST_SLUG, meta=meta)
        assert actions and actions[0]["rule"] == "R1/R2_exhausted"
        saved = json.loads((build_dir / "meta.json").read_text())
        info = saved["drops"]["D1.1"]
        assert saved["status"] == "blocked"
        assert info["status"] == "failed"
        assert info.get("retry_count", 0) == 0
        assert "failure_reason" in info
        assert (build_dir / "RECOVERY_LOG.jsonl").exists()
    finally:
        shutil.rmtree(build_dir, ignore_errors=True)
