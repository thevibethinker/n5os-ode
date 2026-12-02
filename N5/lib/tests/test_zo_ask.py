"""Offline checks for the shared /zo/ask admission ledger. No network: the transport is never reached."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from N5.lib import zo_ask  # noqa: E402


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    budget = tmp_path / "budget.json"
    monkeypatch.setattr(zo_ask, "BUDGET_PATH", budget)
    monkeypatch.setattr(zo_ask, "LEDGER_PATH", tmp_path / "ledger.jsonl")
    monkeypatch.setattr(zo_ask, "LOCK_DIR", tmp_path / "locks")
    for name in ("ZO_ASK_DISABLED", "ZO_ASK_DAILY_CAP", "ZO_ASK_CALLER_CAPS", "ZO_ASK_DEFAULT_MODEL"):
        monkeypatch.delenv(name, raising=False)

    def write(policy):
        budget.write_text(json.dumps(policy))
    return write


def records():
    path = zo_ask.LEDGER_PATH
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_defaults_without_budget_file(ledger):
    budget = zo_ask.load_budget()
    assert budget["global_daily_cap"] == 50 and budget["default_daily_cap"] == 3
    assert zo_ask.daily_cap("pulse.worker", budget) == 12
    assert zo_ask.daily_cap("pulse.planning", budget) == 2
    assert zo_ask.daily_cap("anything.else", budget) == 3


def test_prefix_and_environment_overrides(ledger, monkeypatch):
    ledger({"global_daily_cap": 9, "default_daily_cap": 1, "callers": {"digest.*": 4}})
    assert zo_ask.daily_cap("digest.morning") == 4
    monkeypatch.setenv("ZO_ASK_CALLER_CAPS", json.dumps({"digest.morning": 2}))
    monkeypatch.setenv("ZO_ASK_DAILY_CAP", "5")
    budget = zo_ask.load_budget()
    assert zo_ask.daily_cap("digest.morning", budget) == 2 and budget["global_daily_cap"] == 5


def test_malformed_budget_refuses(ledger):
    ledger({"callers": {"x": -1}})
    with pytest.raises(zo_ask.ZoAskError):
        zo_ask.load_budget()


def test_attempt_is_reserved_once_and_finished(ledger):
    with zo_ask.admitted_attempt(caller="pulse.worker", model="inherit", prompt_chars=3) as attempt:
        assert attempt
    assert [r["status"] for r in records()] == ["reserved", "ok"]
    assert zo_ask.calls_today("pulse.worker") == 1


def test_failure_inside_attempt_is_uncertain_and_still_counted(ledger):
    with pytest.raises(RuntimeError):
        with zo_ask.admitted_attempt(caller="pulse.worker"):
            raise RuntimeError("socket closed")
    assert [r["status"] for r in records()] == ["reserved", "network_error"]
    assert zo_ask.calls_today() == 1


def test_cap_refuses_before_any_transport(ledger):
    ledger({"global_daily_cap": 50, "default_daily_cap": 1, "callers": {}})
    with zo_ask.admitted_attempt(caller="digest"):
        pass
    entered = []
    with pytest.raises(zo_ask.ZoAskBudgetExceeded):
        with zo_ask.admitted_attempt(caller="digest"):
            entered.append(True)
    assert entered == [] and records()[-1]["status"] == "budget_blocked"
    assert zo_ask.calls_today("digest") == 1


def test_global_cap_applies_across_callers(ledger):
    ledger({"global_daily_cap": 1, "default_daily_cap": 5, "callers": {}})
    with zo_ask.admitted_attempt(caller="first"):
        pass
    with pytest.raises(zo_ask.ZoAskBudgetExceeded):
        with zo_ask.admitted_attempt(caller="second"):
            pass


def test_disabled_and_invalid_caller(ledger, monkeypatch):
    with pytest.raises(ValueError):
        with zo_ask.admitted_attempt(caller="Bad Caller"):
            pass
    monkeypatch.setenv("ZO_ASK_DISABLED", "1")
    with pytest.raises(zo_ask.ZoAskDisabled):
        with zo_ask.admitted_attempt(caller="pulse.worker"):
            pass
    assert records()[-1]["status"] == "disabled" and zo_ask.calls_today() == 0


def test_ask_without_token_sends_nothing(ledger, monkeypatch):
    monkeypatch.delenv("ZO_CLIENT_IDENTITY_TOKEN", raising=False)
    with pytest.raises(zo_ask.ZoAskError):
        zo_ask.ask("hello", caller="pulse.worker")
    assert records() == []


def test_model_resolution_inherits_by_default(ledger, monkeypatch):
    assert zo_ask.resolve_model(None) is None
    assert zo_ask.resolve_model("inherit") is None
    assert zo_ask.resolve_model("provider:model") == "provider:model"
    monkeypatch.setenv("ZO_ASK_DEFAULT_MODEL", "provider:installation")
    assert zo_ask.resolve_model(None) == "provider:installation"
