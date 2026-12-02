#!/usr/bin/env python3
"""Unit checks for Pulse inherited model policy."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pulse


def _no_env(monkeypatch) -> None:
    monkeypatch.delenv("ZO_ASK_MODEL_NAME", raising=False)
    monkeypatch.delenv("ZO_ASK_DEFAULT_MODEL", raising=False)


def _config(monkeypatch, **values) -> None:
    base = pulse.load_config()
    monkeypatch.setattr(pulse, "load_config", lambda: {**base, **values})


def test_build_zo_ask_body_omits_model_name_for_inherit(monkeypatch) -> None:
    _no_env(monkeypatch)
    _config(monkeypatch, execution_model="inherit")
    assert pulse.build_zo_ask_body("hello", "inherit") == {"input": "hello"}


def test_build_zo_ask_body_uses_explicit_override(monkeypatch) -> None:
    _no_env(monkeypatch)
    body = pulse.build_zo_ask_body("hello", "provider:explicit-model")
    assert body == {"input": "hello", "model_name": "provider:explicit-model"}


def test_env_override_is_explicit_when_present(monkeypatch) -> None:
    _no_env(monkeypatch)
    monkeypatch.setenv("ZO_ASK_MODEL_NAME", "byok:test-model")
    assert pulse.build_zo_ask_body("hello") == {"input": "hello", "model_name": "byok:test-model"}


def test_configured_execution_model_then_installation_default(monkeypatch) -> None:
    _no_env(monkeypatch)
    _config(monkeypatch, execution_model="byok:configured")
    assert pulse.build_zo_ask_body("hello")["model_name"] == "byok:configured"
    _config(monkeypatch, execution_model="inherit")
    monkeypatch.setenv("ZO_ASK_DEFAULT_MODEL", "byok:installation")
    assert pulse.build_zo_ask_body("hello")["model_name"] == "byok:installation"


def test_env_override_applies_when_build_model_is_inherit(monkeypatch) -> None:
    _no_env(monkeypatch)
    _config(monkeypatch, execution_model="inherit")
    monkeypatch.setenv("ZO_ASK_MODEL_NAME", "byok:env-model")
    assert pulse.effective_build_model({"execution_model": "inherit"}) == "byok:env-model"
    assert pulse.build_zo_ask_body("hello", "inherit")["model_name"] == "byok:env-model"


def test_effective_build_model_inherits_without_meta_override(monkeypatch) -> None:
    _no_env(monkeypatch)
    _config(monkeypatch, execution_model="inherit")
    assert pulse.effective_build_model({"model": "inherit"}) is None
    assert pulse.effective_build_model({}) is None


def test_effective_build_model_allows_meta_override(monkeypatch) -> None:
    _no_env(monkeypatch)
    _config(monkeypatch, execution_model="inherit")
    assert pulse.effective_build_model({"model": "byok:old"}) is None
    assert pulse.effective_build_model({"execution_model": "byok:explicit"}) == "byok:explicit"


def test_recovery_does_not_relaunch_uncertain_execution():
    assert pulse.DEFAULT_SPAWN_RETRY_ATTEMPTS == 1
    assert pulse._get_recovery_config({"recovery": {"max_auto_retries": 9}})["max_auto_retries"] == 0


def test_shipped_config_names_no_model_and_no_auto_sentinel():
    config = pulse.load_config()
    assert config["planning_model"] == "inherit"
    assert config["execution_model"] == "inherit"
    assert pulse.DEFAULT_PLANNING_MODEL is None and pulse.DEFAULT_EXECUTION_MODEL is None
    assert not config["sentinel"]["auto_create"]
