"""Regression tests for Drop heartbeat mid-flight progress + stall detection."""
import json
import shutil
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pulse  # noqa: E402

SLUG = "__hb_pytest__"


def _cleanup():
    shutil.rmtree(pulse.BUILDS_DIR / SLUG, ignore_errors=True)


def setup_function():
    _cleanup()
    (pulse.BUILDS_DIR / SLUG / "drops").mkdir(parents=True, exist_ok=True)


def teardown_function():
    _cleanup()


def test_write_read_roundtrip():
    pulse.write_heartbeat(SLUG, "D1", phase="writing page", pct=40, note="3/5")
    hb = pulse.read_heartbeat(SLUG, "D1")
    assert hb["pct"] == 40
    assert hb["phase"] == "writing page"
    assert "age_seconds" in hb


def test_missing_heartbeat_is_none():
    assert pulse.read_heartbeat(SLUG, "DX") is None


def test_corrupt_heartbeat_is_neutral():
    hb_dir = pulse._heartbeats_dir(SLUG)
    hb_dir.mkdir(parents=True, exist_ok=True)
    (hb_dir / "D1.json").write_text("{not valid json")
    assert pulse.read_heartbeat(SLUG, "D1") is None


def test_fresh_heartbeat_no_warning():
    pulse.write_heartbeat(SLUG, "D1", phase="working", pct=50)
    meta = {"drops": {"D1": {"status": "running", "heartbeat_expected": True,
                             "started_at": datetime.now(timezone.utc).isoformat()}}}
    assert pulse.check_heartbeat_stalls(SLUG, meta) == []
    assert not meta["drops"]["D1"].get("stall_suspected")


def test_stale_heartbeat_warns_once():
    stale = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
    hb_dir = pulse._heartbeats_dir(SLUG)
    hb_dir.mkdir(parents=True, exist_ok=True)
    (hb_dir / "D1.json").write_text(json.dumps(
        {"drop_id": "D1", "phase": "stuck", "pct": 40, "note": "", "updated_at": stale}))
    meta = {"drops": {"D1": {"status": "running", "heartbeat_expected": True,
                             "started_at": stale}}}
    warns = pulse.check_heartbeat_stalls(SLUG, meta)
    assert len(warns) == 1
    assert meta["drops"]["D1"]["stall_suspected"]
    # rising-edge dedupe: still stale, no new warning
    assert pulse.check_heartbeat_stalls(SLUG, meta) == []


def test_legacy_worker_without_heartbeat_is_neutral():
    """A drop spawned before the protocol (no heartbeat_expected, no file) never false-alarms."""
    old = (datetime.now(timezone.utc) - timedelta(minutes=45)).isoformat()
    meta = {"drops": {"D9": {"status": "running", "started_at": old}}}
    assert pulse.check_heartbeat_stalls(SLUG, meta) == []
    assert not meta["drops"]["D9"].get("stall_suspected")


def test_naive_timestamp_does_not_crash():
    """A hand-written heartbeat / meta timestamp with no tz offset must not crash
    the tick with a naive/aware datetime subtraction — it is assumed UTC."""
    hb_dir = pulse._heartbeats_dir(SLUG)
    hb_dir.mkdir(parents=True, exist_ok=True)
    # naive updated_at (no offset)
    (hb_dir / "D1.json").write_text(json.dumps(
        {"drop_id": "D1", "phase": "x", "pct": 10, "note": "", "updated_at": "2026-07-18T09:00:00"}))
    hb = pulse.read_heartbeat(SLUG, "D1")
    assert hb is not None and "age_seconds" in hb  # did not raise
    meta = {"drops": {"D1": {"status": "running", "heartbeat_expected": True,
                             "started_at": "2026-07-18T09:00:00"}}}
    pulse.check_heartbeat_stalls(SLUG, meta)  # must not raise
    line = pulse._heartbeat_status_line(SLUG, "D9",
                                        {"status": "running", "started_at": "2026-07-18T09:00:00"})
    assert isinstance(line, str)  # must not raise


def test_recovery_clears_stall_flag_when_drop_leaves_running():
    meta = {"drops": {"D1": {"status": "complete", "stall_suspected": True}}}
    pulse.check_heartbeat_stalls(SLUG, meta)
    assert "stall_suspected" not in meta["drops"]["D1"]
