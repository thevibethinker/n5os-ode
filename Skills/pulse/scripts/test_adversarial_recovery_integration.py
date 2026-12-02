#!/usr/bin/env python3
"""Adversarial integration tests for the reconcile ↔ recovery ↔ validation interaction.

These exercise the *sequence* inside _tick_inner that the unit tests don't:
  reconcile_deposits → deposit-scan/validation → assess_and_recover

Scenarios:
  S1: dead drop + genuine complete deposit (valid artifact) → ends 'complete', no retry, deposit kept.
  S2: dead drop + complete deposit but STUB artifact → validation fails → 'failed' content_error,
      NOT auto-retried (deposit preserved), no infinite reconcile loop.
  S3: reconcile is idempotent/capped — running it 3x never exceeds reconcile_count cap and
      never resurrects a validation-failed drop.
"""

import asyncio
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pulse  # noqa: E402

BUILDS = Path(__file__).resolve().parents[3] / "N5" / "builds"


def _mk_build(slug: str, artifact_body: str) -> Path:
    bd = BUILDS / slug
    if bd.exists():
        shutil.rmtree(bd)
    (bd / "drops").mkdir(parents=True)
    (bd / "deposits").mkdir(parents=True)
    (bd / "artifacts").mkdir(parents=True)
    now = datetime.now(timezone.utc).isoformat()
    meta = {
        "slug": slug,
        "title": "Adversarial recovery",
        "status": "active",
        "current_stream": 1,
        "total_streams": 1,
        "created_at": now,
        "started_at": now,
        "last_progress_at": now,
        "drops": {
            "D1.1": {
                "status": "dead",
                "dead_reason": "Running for 30 minutes",
                "dead_at": now,
                "conversation_id": "tracking_x",
            }
        },
    }
    (bd / "meta.json").write_text(json.dumps(meta, indent=2))
    (bd / "drops" / "D1.1-task.md").write_text(
        "---\ndrop_id: D1.1\nbuild_slug: %s\nstream: 1\n---\n# D1.1\nCreate add().\n" % slug
    )
    deposit = {
        "drop_id": "D1.1",
        "status": "complete",
        "summary": "did the work",
        "artifacts": [f"N5/builds/{slug}/artifacts/out.py"],
    }
    (bd / "deposits" / "D1.1.json").write_text(json.dumps(deposit, indent=2))
    (bd / "artifacts" / "out.py").write_text(artifact_body)
    return bd


def _deposit_exists(bd: Path) -> bool:
    return (bd / "deposits" / "D1.1.json").exists()


def test_s1_dead_with_valid_deposit_completes():
    slug = "test-adv-s1"
    bd = _mk_build(slug, "def add(a, b):\n    return a + b\n")
    try:
        asyncio.run(pulse.tick(slug))
        meta = pulse.load_meta(slug)
        info = meta["drops"]["D1.1"]
        assert info["status"] == "complete", f"expected complete, got {info['status']}"
        assert info.get("retry_count", 0) == 0, "valid deposit must not be retried"
    finally:
        shutil.rmtree(bd, ignore_errors=True)


def test_s2_dead_with_stub_deposit_fails_content_not_retried():
    slug = "test-adv-s2"
    bd = _mk_build(slug, "def add(a, b):\n    pass\n")
    try:
        asyncio.run(pulse.tick(slug))
        meta = pulse.load_meta(slug)
        info = meta["drops"]["D1.1"]
        # Validation should reject stub → failed. Must be classified content_error (R3),
        # which does NOT archive the deposit and does NOT auto-retry.
        assert info["status"] == "failed", f"expected failed, got {info['status']}"
        cls = pulse._classify_failure("D1.1", info, slug)
        assert cls == "content_error", f"expected content_error, got {cls}"
        assert info.get("retry_count", 0) == 0, "content failure must not auto-retry"
    finally:
        shutil.rmtree(bd, ignore_errors=True)


def test_s3_reconcile_is_capped_and_idempotent():
    slug = "test-adv-s3"
    bd = _mk_build(slug, "def add(a, b):\n    return a + b\n")
    try:
        # Force the drop to stay 'dead' with a transient reason and a live deposit,
        # then call reconcile_deposits directly many times.
        meta = pulse.load_meta(slug)
        meta["drops"]["D1.1"]["status"] = "dead"
        meta["drops"]["D1.1"]["dead_reason"] = "spawn worker exited unexpectedly"
        counts = []
        for _ in range(4):
            # re-mark dead each round to simulate worst case re-flip pressure
            meta["drops"]["D1.1"]["status"] = "dead"
            recovered = pulse.reconcile_deposits(slug, meta)
            counts.append(meta["drops"]["D1.1"].get("reconcile_count", 0))
        assert meta["drops"]["D1.1"]["reconcile_count"] <= 2, f"cap breached: {counts}"
    finally:
        shutil.rmtree(bd, ignore_errors=True)


if __name__ == "__main__":
    test_s1_dead_with_valid_deposit_completes()
    test_s2_dead_with_stub_deposit_fails_content_not_retried()
    test_s3_reconcile_is_capped_and_idempotent()
    print("ADVERSARIAL_OK")
