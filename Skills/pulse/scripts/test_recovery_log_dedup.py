#!/usr/bin/env python3
"""Regression tests: assess_and_recover must log escalations on rising edge only.

Origin: learning-engaged-builds RECOVERY_LOG.jsonl grew to 29,467 entries
(~1,700/day) because R3/R_unknown/R1-R2-exhausted/R5 re-logged the same
escalation on every sentinel tick with no dedup stamp.
"""

import json
import shutil
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pulse

TEST_SLUG = "test-recovery-log-dedup"
BUILD_DIR = pulse.BUILDS_DIR / TEST_SLUG


def _write_build(drop_status="failed", failure_reason="validator found empty function",
                 retry_count=0, meta_extra=None):
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    (BUILD_DIR / "deposits").mkdir(parents=True)
    meta = {
        "slug": TEST_SLUG,
        "status": "active",
        "started_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
        "drops": {
            "D1.1": {
                "title": "t",
                "status": drop_status,
                "failure_reason": failure_reason,
                "retry_count": retry_count,
                "depends_on": [],
            },
        },
    }
    if meta_extra:
        meta.update(meta_extra)
    (BUILD_DIR / "meta.json").write_text(json.dumps(meta))
    return meta


def _log_entries():
    p = BUILD_DIR / "RECOVERY_LOG.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


class RecoveryLogDedupTest(unittest.TestCase):
    def tearDown(self):
        shutil.rmtree(BUILD_DIR, ignore_errors=True)

    def _tick_recover_twice(self):
        meta = pulse.load_meta(TEST_SLUG)
        pulse.assess_and_recover(TEST_SLUG, meta)
        meta = pulse.load_meta(TEST_SLUG)
        pulse.assess_and_recover(TEST_SLUG, meta)

    def test_r3_content_error_logged_once(self):
        _write_build(failure_reason="wrote wrong file contents")
        self._tick_recover_twice()
        r3 = [e for e in _log_entries() if e.get("rule") == "R3"]
        self.assertEqual(len(r3), 1)

    def test_retries_exhausted_logged_once(self):
        _write_build(failure_reason="Spawn error: connection reset", retry_count=2)
        self._tick_recover_twice()
        entries = [e for e in _log_entries() if e.get("rule") == "R1/R2_exhausted"]
        self.assertEqual(len(entries), 1)

    def test_r5_stale_logged_once_until_progress(self):
        _write_build(
            drop_status="running",
            failure_reason=None,
            meta_extra={
                "started_at": (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat(),
                "last_progress_at": (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(),
            },
        )
        self._tick_recover_twice()
        r5 = [e for e in _log_entries() if e.get("rule") == "R5"]
        self.assertEqual(len(r5), 1)

    def test_r5_re_escalates_after_new_progress(self):
        _write_build(
            drop_status="running",
            failure_reason=None,
            meta_extra={
                "started_at": (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat(),
                "last_progress_at": (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(),
            },
        )
        meta = pulse.load_meta(TEST_SLUG)
        pulse.assess_and_recover(TEST_SLUG, meta)
        meta = pulse.load_meta(TEST_SLUG)
        meta["last_progress_at"] = datetime.now(timezone.utc).isoformat()
        pulse.save_meta(TEST_SLUG, meta)
        meta = pulse.load_meta(TEST_SLUG)
        meta["last_progress_at"] = (
            datetime.now(timezone.utc) - timedelta(hours=2)
        ).isoformat()
        pulse.assess_and_recover(TEST_SLUG, meta)
        r5 = [e for e in _log_entries() if e.get("rule") == "R5"]
        self.assertEqual(len(r5), 2)

    def test_retry_clears_escalation_stamps(self):
        _write_build(failure_reason="wrote wrong file contents")
        meta = pulse.load_meta(TEST_SLUG)
        pulse.assess_and_recover(TEST_SLUG, meta)
        self.assertIn("judgment_requested_at", meta["drops"]["D1.1"])
        pulse._reset_drop_for_retry(meta, TEST_SLUG, "D1.1")
        self.assertNotIn("judgment_requested_at", meta["drops"]["D1.1"])
        self.assertNotIn("escalated_at", meta["drops"]["D1.1"])


if __name__ == "__main__":
    unittest.main()
