#!/usr/bin/env python3
"""Regression coverage for recovery dry-run non-mutation semantics."""

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pulse

TEST_SLUG = "test-recovery-dry-run"
BUILD_DIR = pulse.BUILDS_DIR / TEST_SLUG


def setup_function() -> None:
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    (BUILD_DIR / "drops").mkdir(parents=True)
    (BUILD_DIR / "deposits").mkdir()
    meta = {
        "slug": TEST_SLUG,
        "status": "active",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "last_progress_at": datetime.now(timezone.utc).isoformat(),
        "waves": {"W1": ["D1.1"]},
        "active_wave": "W1",
        "drops": {
            "D1.1": {
                "status": "failed",
                "failure_reason": "Spawn error: transient provider timeout",
                "retry_count": 0,
                "started_at": datetime.now(timezone.utc).isoformat(),
            }
        },
    }
    (BUILD_DIR / "meta.json").write_text(json.dumps(meta, indent=2))
    (BUILD_DIR / "drops" / "D1.1-test.md").write_text("# test\n")


def teardown_function() -> None:
    shutil.rmtree(BUILD_DIR, ignore_errors=True)


def test_assess_and_recover_dry_run_returns_actions_but_writes_nothing() -> None:
    before = json.loads((BUILD_DIR / "meta.json").read_text())
    actions = pulse.assess_and_recover(TEST_SLUG, dry_run=True)
    after = json.loads((BUILD_DIR / "meta.json").read_text())

    assert actions
    assert actions[0]["rule"] == "R1/R2_exhausted"
    assert before == after
    assert not (BUILD_DIR / "RECOVERY_LOG.jsonl").exists()
    assert not (BUILD_DIR / "STATUS.md").exists()


def test_assess_and_recover_real_run_writes_log_and_mutates_meta() -> None:
    actions = pulse.assess_and_recover(TEST_SLUG, dry_run=False)
    after = json.loads((BUILD_DIR / "meta.json").read_text())

    assert actions
    assert after["status"] == "blocked"
    assert after["drops"]["D1.1"]["status"] == "failed"
    assert after["drops"]["D1.1"]["retry_count"] == 0
    assert (BUILD_DIR / "RECOVERY_LOG.jsonl").exists()
    assert (BUILD_DIR / "STATUS.md").exists()
