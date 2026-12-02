#!/usr/bin/env python3
"""Regression coverage for the spawning → running handshake state machine."""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pulse


BUILDS_DIR = Path(__file__).resolve().parents[3] / "N5" / "builds"
TEST_SLUG = "test-spawn-state-machine"


def _write_build(drop_status: str, **drop_extra) -> Path:
    build_dir = BUILDS_DIR / TEST_SLUG
    if build_dir.exists():
        shutil.rmtree(build_dir)
    (build_dir / "drops").mkdir(parents=True)
    (build_dir / "deposits").mkdir()
    (build_dir / "artifacts").mkdir()
    now = datetime.now(timezone.utc).isoformat()
    drop = {
        "name": "State machine drop",
        "stream": 1,
        "order": 1,
        "depends_on": [],
        "blocking": True,
        "status": drop_status,
    }
    drop.update(drop_extra)
    meta = {
        "slug": TEST_SLUG,
        "title": "Spawn State Machine",
        "status": "active",
        "started_at": now,
        "last_progress_at": now,
        "active_wave": "W1",
        "waves": {"W1": ["D1.1"]},
        "drops": {"D1.1": drop},
    }
    (build_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    (build_dir / "drops" / "D1.1-test.md").write_text("# D1.1\n\n## On Completion\n")
    return build_dir


def _cleanup() -> None:
    build_dir = BUILDS_DIR / TEST_SLUG
    if build_dir.exists():
        shutil.rmtree(build_dir)


def test_spawn_attempt_transitions_spawning_to_running() -> None:
    _write_build("spawning", spawn_requested_at=datetime.now(timezone.utc).isoformat())
    try:
        pulse._record_spawn_attempt(TEST_SLUG, "D1.1")
        meta = pulse.load_meta(TEST_SLUG)
        info = meta["drops"]["D1.1"]
        assert info["status"] == "running"
        assert info.get("started_at")
    finally:
        _cleanup()


def test_spawn_attempt_does_not_resurrect_terminal_drop() -> None:
    _write_build("failed", failure_reason="Spawn error: boom")
    try:
        pulse._record_spawn_attempt(TEST_SLUG, "D1.1")
        meta = pulse.load_meta(TEST_SLUG)
        assert meta["drops"]["D1.1"]["status"] == "failed"
    finally:
        _cleanup()


def test_spawn_success_preserves_attempt_started_at() -> None:
    started = "2026-01-01T00:00:00+00:00"
    _write_build("running", started_at=started)
    try:
        pulse._record_spawn_success(TEST_SLUG, "D1.1", "conv_test_123")
        meta = pulse.load_meta(TEST_SLUG)
        info = meta["drops"]["D1.1"]
        assert info["status"] == "running"
        assert info["started_at"] == started
        assert info["conversation_id"] == "conv_test_123"
    finally:
        _cleanup()


def test_spawning_counts_toward_concurrency_and_supersession() -> None:
    _write_build("spawning")
    try:
        meta = pulse.load_meta(TEST_SLUG)
        in_flight = sum(
            1
            for d in meta.get("drops", {}).values()
            if d.get("status") in ("running", "spawning")
        )
        assert in_flight == 1
        assert not pulse.check_build_complete(meta)
    finally:
        _cleanup()


if __name__ == "__main__":
    test_spawn_attempt_transitions_spawning_to_running()
    test_spawn_attempt_does_not_resurrect_terminal_drop()
    test_spawn_success_preserves_attempt_started_at()
    test_spawning_counts_toward_concurrency_and_supersession()
    print("OK")
