#!/usr/bin/env python3
"""Regression coverage for Pulse deposit reconciliation.

Root cause under test: tick's deposit-scan only inspected running drops, so a
drop flipped to failed/dead (transient infra) that later produced a real
completion deposit would wedge the build forever. reconcile_deposits recovers
those — but must NOT fight the validator on genuine content/validation failures.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pulse

BUILDS_DIR = pulse.BUILDS_DIR
TEST_SLUG = "test-reconcile-deposits"


def _setup(drop_status: str, failure_reason: str, deposit_status: str | None,
           reconcile_count: int = 0) -> dict:
    build_dir = BUILDS_DIR / TEST_SLUG
    if build_dir.exists():
        shutil.rmtree(build_dir)
    (build_dir / "deposits").mkdir(parents=True)

    info = {"status": drop_status}
    if failure_reason:
        info["failure_reason"] = failure_reason
    if reconcile_count:
        info["reconcile_count"] = reconcile_count

    meta = {
        "slug": TEST_SLUG,
        "status": "active",
        "drops": {"D1.1": info},
    }
    (build_dir / "meta.json").write_text(json.dumps(meta, indent=2))

    if deposit_status is not None:
        deposit = {"drop_id": "D1.1", "status": deposit_status, "summary": "did work"}
        (build_dir / "deposits" / "D1.1.json").write_text(json.dumps(deposit, indent=2))

    return meta


def _teardown():
    build_dir = BUILDS_DIR / TEST_SLUG
    if build_dir.exists():
        shutil.rmtree(build_dir)


def test_transient_failure_with_deposit_is_recovered():
    try:
        meta = _setup("failed", "Spawn error: /zo/ask handshake timeout after 600s", "complete")
        recovered = pulse.reconcile_deposits(TEST_SLUG, meta)
        assert recovered == ["D1.1"], recovered
        assert meta["drops"]["D1.1"]["status"] == "running"
        assert meta["drops"]["D1.1"]["reconcile_count"] == 1
    finally:
        _teardown()


def test_dead_drop_with_deposit_is_recovered():
    try:
        meta = _setup("dead", "Running for 30 minutes", "partial")
        recovered = pulse.reconcile_deposits(TEST_SLUG, meta)
        assert recovered == ["D1.1"], recovered
        assert meta["drops"]["D1.1"]["status"] == "running"
    finally:
        _teardown()


def test_validation_failure_with_deposit_is_NOT_recovered():
    try:
        meta = _setup("failed", "Validation: 3 critical issues", "complete")
        recovered = pulse.reconcile_deposits(TEST_SLUG, meta)
        assert recovered == [], recovered
        assert meta["drops"]["D1.1"]["status"] == "failed"
    finally:
        _teardown()


def test_no_deposit_is_not_recovered():
    try:
        meta = _setup("failed", "Spawn error: connection refused", None)
        recovered = pulse.reconcile_deposits(TEST_SLUG, meta)
        assert recovered == [], recovered
        assert meta["drops"]["D1.1"]["status"] == "failed"
    finally:
        _teardown()


def test_reconcile_cap_respected():
    try:
        meta = _setup("failed", "Spawn error: timeout", "complete", reconcile_count=2)
        recovered = pulse.reconcile_deposits(TEST_SLUG, meta)
        assert recovered == [], recovered
        assert meta["drops"]["D1.1"]["status"] == "failed"
    finally:
        _teardown()


if __name__ == "__main__":
    test_transient_failure_with_deposit_is_recovered()
    test_dead_drop_with_deposit_is_recovered()
    test_validation_failure_with_deposit_is_NOT_recovered()
    test_no_deposit_is_not_recovered()
    test_reconcile_cap_respected()
    print("ALL_RECONCILE_TESTS_PASS")
