"""Strict close checklist: booleans only, duplicate keys rejected."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "close_contract_check.py"
VALID = {
    "title_generated": True,
    "artifacts_itemized": True,
    "build_folder_closed": True,
    "close_artifact_written": True,
}


def run_check(tmp_path: Path, raw: str) -> subprocess.CompletedProcess[str]:
    checklist = tmp_path / "close.json"
    checklist.write_text(raw, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--checklist", str(checklist), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )


def test_valid_strict_boolean_checklist_passes(tmp_path: Path) -> None:
    result = run_check(tmp_path, json.dumps(VALID))
    assert result.returncode == 0


def test_truthy_non_boolean_is_rejected(tmp_path: Path) -> None:
    payload = {**VALID, "title_generated": "false"}
    result = run_check(tmp_path, json.dumps(payload))
    assert result.returncode == 1


def test_duplicate_required_key_is_rejected(tmp_path: Path) -> None:
    raw = '{"title_generated":false,"title_generated":true,"artifacts_itemized":true,"build_folder_closed":true,"close_artifact_written":true}'
    result = run_check(tmp_path, raw)
    assert result.returncode == 1
    assert "duplicate" in result.stdout.casefold()
