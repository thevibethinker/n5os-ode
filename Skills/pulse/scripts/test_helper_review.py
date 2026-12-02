#!/usr/bin/env python3
"""Coverage for the in-worker helper review gate and plan reconciliation."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pulse
import pulse_helpers as ph

BUILDS_DIR = Path(__file__).resolve().parents[3] / "N5" / "builds"
SLUG = "test-helper-review"
BUILD = BUILDS_DIR / SLUG
ART_REL = f"N5/builds/{SLUG}/artifacts/thing.py"
SCRIPT = Path(__file__).resolve().parent / "pulse_helpers.py"


def _meta(d2_status: str = "pending") -> dict:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "slug": SLUG, "title": "Helper review", "status": "active", "started_at": now,
        "last_progress_at": now, "active_wave": "W1",
        "waves": {"W1": ["D1.1"], "W2": ["D2.1", "D2.2"]},
        "drops": {
            "D1.1": {"name": "first", "depends_on": [], "spawn_mode": "manual", "blocking": True,
                     "status": "running", "started_at": now, "review_protocol": ph.PROTOCOL_VERSION},
            "D2.1": {"name": "second", "depends_on": ["D1.1"], "spawn_mode": "manual", "blocking": True,
                     "status": d2_status},
            "D2.2": {"name": "third", "depends_on": ["D1.1"], "spawn_mode": "manual", "blocking": True,
                     "status": "pending"},
        },
    }


@pytest.fixture()
def build(monkeypatch):
    if BUILD.exists():
        shutil.rmtree(BUILD)
    for sub in ("drops", "deposits", "artifacts", "reviews"):
        (BUILD / sub).mkdir(parents=True)
    (BUILD / "meta.json").write_text(json.dumps(_meta(), indent=2))
    (BUILD / "drops" / "D1.1-first.md").write_text("# D1.1\n")
    (BUILD / "drops" / "D2.1-second.md").write_text("# D2.1\nUse scripts/old_run.py to start.\n")
    (BUILD / "drops" / "D2.2-third.md").write_text("# D2.2\nscripts/x scripts/x\n")
    (BUILD / "artifacts" / "thing.py").write_text("print('hi')\n")
    (BUILD / "deposits" / "D1.1.json").write_text(json.dumps({
        "drop_id": "D1.1", "status": "complete", "summary": "done", "artifacts": [],
        "files_touched": [ART_REL],
    }))
    monkeypatch.setenv("PULSE_DISABLE_NOTIFY", "1")
    yield BUILD
    shutil.rmtree(BUILD, ignore_errors=True)


def _review(**over) -> dict:
    base = {"drop_id": "D1.1", "reviewer_mode": "helper", "helpers_used": 1, "verdict": "pass",
            "defects": [], "downstream_impacts": []}
    base.update(over)
    return base


def _write_review(review: dict, stamp: bool = True) -> None:
    ph.review_path(BUILD, "D1.1").write_text(json.dumps(review))
    if stamp:
        ph.stamp_review(BUILD, "D1.1", [ART_REL])


DEPOSIT = {"files_touched": [ART_REL]}
POLICY = {"enabled": True, "max_helpers": 3, "notify": False}


def test_missing_review_fails(build):
    ok, reason, _ = ph.validate_review(build, "D1.1", DEPOSIT, POLICY)
    assert not ok and "missing" in reason


def test_malformed_review_fails(build):
    ph.review_path(build, "D1.1").write_text("{not json")
    ok, reason, _ = ph.validate_review(build, "D1.1", DEPOSIT, POLICY)
    assert not ok and "unreadable" in reason


@pytest.mark.parametrize("over,needle", [
    ({"helpers_used": 4}, "exceeds limit"),
    ({"helpers_used": 0}, "requires helpers_used"),
    ({"reviewer_mode": "imagined"}, "reviewer_mode"),
    ({"verdict": "great"}, "verdict"),
    ({"drop_id": "D9"}, "drop_id"),
    ({"defects": [{"severity": "high", "status": "open"}]}, "open critical/high"),
    ({"defects": [{"severity": "urgent", "status": "open"}]}, "severity"),
    ({"downstream_impacts": [{"kind": "other", "description": "x"}]}, "kind"),
    ({"downstream_impacts": [{"kind": "scope", "description": " "}]}, "description"),
])
def test_invalid_reviews_fail(build, over, needle):
    _write_review(_review(**over))
    ok, reason, _ = ph.validate_review(build, "D1.1", DEPOSIT, POLICY)
    assert not ok and needle in reason


def test_open_medium_defect_passes(build):
    _write_review(_review(verdict="issues_remaining", defects=[{"severity": "medium", "status": "open"}]))
    assert ph.validate_review(build, "D1.1", DEPOSIT, POLICY)[0]


def test_unstamped_review_fails(build):
    _write_review(_review(), stamp=False)
    ok, reason, _ = ph.validate_review(build, "D1.1", DEPOSIT, POLICY)
    assert not ok and "not stamped" in reason


def test_uncovered_file_fails(build):
    _write_review(_review())
    ok, reason, _ = ph.validate_review(build, "D1.1", {"files_touched": [ART_REL, "N5/other.py"]}, POLICY)
    assert not ok and "does not cover" in reason


def test_edit_after_stamp_fails(build):
    _write_review(_review())
    (build / "artifacts" / "thing.py").write_text("print('changed')\n")
    ok, reason, _ = ph.validate_review(build, "D1.1", DEPOSIT, POLICY)
    assert not ok and "changed after review" in reason


def test_inline_mode_passes_without_helpers(build):
    _write_review(_review(reviewer_mode="inline", helpers_used=0))
    ok, reason, review = ph.validate_review(build, "D1.1", DEPOSIT, POLICY)
    assert ok, reason
    assert review["reviewer_mode"] == "inline"


def test_amendments_apply_note_skip_and_hold(build):
    meta = _meta()
    meta["drops"]["D2.2"]["status"] = "running"
    meta["drops"]["D3.1"] = {"status": "pending"}
    review = _review(downstream_impacts=[
        {"drop_id": "D2.1", "kind": "mechanical", "description": "renamed", "find": "scripts/old_run.py",
         "replace": "scripts/run.py"},
        {"drop_id": "D2.2", "kind": "mechanical", "description": "started already"},
        {"drop_id": "D3.1", "kind": "scope", "description": "needs paging"},
        {"drop_id": "", "kind": "scope", "description": "rethink plan"},
    ])
    finder = lambda d: pulse.find_drop_brief_path(SLUG, d)
    result = ph.apply_amendments(build, meta, "D1.1", review, finder)
    assert [e["target"] for e in result["applied"]] == ["D2.1"]
    assert "scripts/run.py" in (build / "drops" / "D2.1-second.md").read_text()
    assert result["skipped"][0]["target"] == "D2.2"
    assert meta["drops"]["D3.1"]["plan_hold"]["description"] == "needs paging"
    assert meta["plan_hold"]["description"] == "rethink plan"
    assert list((build / "amendments" / "backups").glob("D2.1.*.md"))
    again = ph.apply_amendments(build, meta, "D1.1", review, finder)
    assert again["already_applied"]
    assert len((build / "amendments" / "LOG.jsonl").read_text().splitlines()) == 1


def test_non_unique_find_becomes_note(build):
    meta = _meta()
    review = _review(downstream_impacts=[
        {"drop_id": "D2.2", "kind": "mechanical", "description": "x moved to y", "find": "scripts/x",
         "replace": "scripts/y"}])
    result = ph.apply_amendments(build, meta, "D1.1", review, lambda d: pulse.find_drop_brief_path(SLUG, d))
    text = (build / "drops" / "D2.2-third.md").read_text()
    assert result["noted"] and "## Plan Amendments from Prior Drops" in text and "scripts/x scripts/x" in text


def test_notify_is_off_by_default(build, monkeypatch):
    monkeypatch.delenv("PULSE_DISABLE_NOTIFY")
    result = {"source_drop": "D1.1", "reviewer_mode": "helper", "defects_fixed": 0,
              "applied": [{"target": "D2.1", "description": "renamed"}], "noted": [], "held": [], "skipped": []}
    sent = []
    meta = _meta()
    assert ph.helper_policy(meta)["notify"] is False
    assert ph.notify(SLUG, meta, result, sender=sent.append) == {"status": "disabled"}
    assert sent == []


def test_notify_once_and_failure_recorded(build, monkeypatch):
    monkeypatch.delenv("PULSE_DISABLE_NOTIFY")
    meta = {**_meta(), "helper_review": {"notify": True}}
    result = {"source_drop": "D1.1", "reviewer_mode": "helper", "defects_fixed": 1,
              "applied": [{"target": "D2.1", "description": "renamed"}], "noted": [], "held": [], "skipped": []}
    sent = []
    assert ph.notify(SLUG, meta, result, sender=sent.append)["status"] == "sent"
    assert ph.notify(SLUG, meta, result, sender=sent.append) is None
    assert len(sent) == 1 and "Applied → D2.1" in sent[0]

    def boom(_msg):
        raise RuntimeError("http_500")
    meta2 = {**_meta(), "helper_review": {"notify": True}}
    assert ph.notify(SLUG, meta2, result, sender=boom)["status"] == "failed"
    assert meta2["plan_amendments"]["D1.1"]["notified"] == "failed"
    assert ph.summary_text(SLUG, {**result, "applied": []}) is None


def test_release_hold(build):
    meta = _meta()
    meta["drops"]["D2.1"]["plan_hold"] = {"description": "x", "source_drop": "D1.1"}
    assert ph.release_hold(meta, "D2.1", "owner", "ok") == ["D2.1"]
    assert "plan_hold" not in meta["drops"]["D2.1"]
    with pytest.raises(ValueError):
        ph.release_hold(meta, "D2.1", "owner", "again")


def test_plan_hold_blocks_ready():
    meta = _meta()
    meta["drops"]["D1.1"]["status"] = "complete"
    meta["active_wave"] = "W2"
    assert set(pulse.get_ready_drops(meta)) == {"D2.1", "D2.2"}
    meta["drops"]["D2.1"]["plan_hold"] = {"description": "x"}
    assert pulse.get_ready_drops(meta) == ["D2.2"]
    meta["plan_hold"] = {"description": "x"}
    assert pulse.get_ready_drops(meta) == []


def _patch_tick(monkeypatch):
    async def validators(_slug, _drop_id):
        return True, {"verdict": "PASS", "reason": "fixture"}
    monkeypatch.setattr(pulse, "run_validators", validators)
    monkeypatch.setattr(pulse, "record_deposit_notes", lambda *a, **k: False)
    monkeypatch.setattr(pulse, "update_drop_conversation_status", lambda *a, **k: None)
    monkeypatch.setattr(pulse, "update_status_md", lambda *a, **k: None)
    monkeypatch.setattr(pulse, "ensure_launcher", lambda *a, **k: Path("/dev/null"))


def test_tick_rejects_complete_without_review(build, monkeypatch):
    _patch_tick(monkeypatch)
    asyncio.run(pulse.tick(SLUG))
    info = json.loads((build / "meta.json").read_text())["drops"]["D1.1"]
    assert info["status"] == "failed"
    assert info["failure_reason"].startswith("validation: review gate:")


def test_tick_legacy_drop_without_protocol_is_not_gated(build, monkeypatch):
    _patch_tick(monkeypatch)
    meta = json.loads((build / "meta.json").read_text())
    meta["drops"]["D1.1"].pop("review_protocol")
    (build / "meta.json").write_text(json.dumps(meta))
    asyncio.run(pulse.tick(SLUG))
    assert json.loads((build / "meta.json").read_text())["drops"]["D1.1"]["status"] == "complete"


def test_tick_accepts_review_amends_and_holds(build, monkeypatch):
    _patch_tick(monkeypatch)
    _write_review(_review(verdict="fixed", defects=[{"severity": "high", "status": "fixed"}],
                          downstream_impacts=[
                              {"drop_id": "D2.1", "kind": "mechanical", "description": "renamed",
                               "find": "scripts/old_run.py", "replace": "scripts/run.py"},
                              {"drop_id": "D2.2", "kind": "scope", "description": "needs paging"}]))
    asyncio.run(pulse.tick(SLUG))
    meta = json.loads((build / "meta.json").read_text())
    assert meta["drops"]["D1.1"]["status"] == "complete"
    assert "scripts/run.py" in (build / "drops" / "D2.1-second.md").read_text()
    assert meta["drops"]["D2.2"]["plan_hold"]["source_drop"] == "D1.1"
    assert meta["plan_amendments"]["D1.1"]["notified"] == "disabled"
    # D2.1 advanced to manual-ready and was stamped; held D2.2 stayed pending.
    assert meta["drops"]["D2.1"]["status"] in ("ready", "awaiting_manual")
    assert meta["drops"]["D2.1"]["review_protocol"] == ph.PROTOCOL_VERSION
    assert meta["drops"]["D2.2"]["status"] == "pending"


def test_render_protocol_and_disabled_policy(build):
    meta = _meta()
    text = ph.render_protocol(SLUG, "D1.1", build, meta, {"D2.1": "N5/builds/x/D2.1.md"})
    assert "at most 3 helpers" in text and "D2.1: N5/builds/x/D2.1.md" in text and "inline" in text
    assert ph.helper_policy({"helper_review": "off"})["enabled"] is False
    assert ph.helper_policy({"helper_review": {"max_helpers": 5}})["max_helpers"] == 5


def test_launcher_includes_protocol(build):
    path = pulse.ensure_launcher(SLUG, "D1.1")
    assert ph.PROTOCOL_VERSION in path.read_text()


def test_cli_stamp_check_release(build):
    ph.review_path(build, "D1.1").write_text(json.dumps(_review()))
    run = lambda *a: subprocess.run([sys.executable, str(SCRIPT), *a], capture_output=True, text=True)
    assert run("check", SLUG, "D1.1").returncode == 1
    assert run("stamp", SLUG, "D1.1", "--files", ART_REL).returncode == 0
    res = run("check", SLUG, "D1.1")
    assert res.returncode == 0 and res.stdout.startswith("PASS"), res.stdout + res.stderr
    assert run("stamp", SLUG, "D9", "--files", ART_REL).returncode == 1
    assert run("release", SLUG, "D2.1", "--actor", "owner", "--reason", "x").returncode == 1
    meta = json.loads((build / "meta.json").read_text())
    meta["drops"]["D2.1"]["plan_hold"] = {"description": "x"}
    (build / "meta.json").write_text(json.dumps(meta))
    assert run("release", SLUG, "D2.1", "--actor", "owner", "--reason", "x", "--dry-run").returncode == 0
    assert "plan_hold" in json.loads((build / "meta.json").read_text())["drops"]["D2.1"]
    assert run("release", SLUG, "D2.1", "--actor", "owner", "--reason", "x").returncode == 0
    assert "plan_hold" not in json.loads((build / "meta.json").read_text())["drops"]["D2.1"]
    assert run("check", "no-such-build-xyz", "D1.1").returncode == 2


def test_backup_keeps_original_when_two_impacts_hit_one_brief(build):
    meta = _meta()
    original = (build / "drops" / "D2.1-second.md").read_text()
    review = _review(downstream_impacts=[
        {"drop_id": "D2.1", "kind": "mechanical", "description": "rename", "find": "scripts/old_run.py",
         "replace": "scripts/run.py"},
        {"drop_id": "D2.1", "kind": "mechanical", "description": "also note config moved"}])
    ph.apply_amendments(build, meta, "D1.1", review, lambda d: pulse.find_drop_brief_path(SLUG, d))
    backups = list((build / "amendments" / "backups").glob("D2.1.*.md"))
    assert [b.read_text() for b in backups] == [original]


def test_scope_impact_on_unstartable_target_holds_build(build):
    meta = _meta()
    meta["drops"]["D2.2"]["status"] = "running"
    review = _review(downstream_impacts=[
        {"drop_id": "D2.2", "kind": "scope", "description": "running drop needs new scope"},
        {"drop_id": "D9.9", "kind": "scope", "description": "typo target"}])
    result = ph.apply_amendments(build, meta, "D1.1", review, lambda d: pulse.find_drop_brief_path(SLUG, d))
    assert meta.get("plan_hold") and not result["skipped"]
    assert {e["target"] for e in result["held"]} == {"(whole build)"}


def test_dot_slash_paths_match(build):
    _write_review(_review())
    ok, reason, _ = ph.validate_review(build, "D1.1", {"files_touched": ["./" + ART_REL]}, POLICY)
    assert ok, reason
