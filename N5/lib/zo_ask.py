#!/usr/bin/env python3
"""Shared admission gate for scripted child Zo sessions (``/zo/ask``).

Every scripted launch goes through :func:`ask` or :func:`admitted_attempt`.
Both reserve one attempt in an append-only ledger before any network I/O and
refuse once a daily cap is reached. Counts are launch attempts, not money.

Caps come from ``N5/config/zo_ask_budget.json`` when present::

    {"global_daily_cap": 50, "default_daily_cap": 3,
     "callers": {"pulse.worker": 12, "pulse.planning": 2, "my-digest.*": 1}}

``ZO_ASK_DAILY_CAP`` overrides the global cap and ``ZO_ASK_CALLER_CAPS`` (a JSON
object) overrides caller caps. Without either, the defaults below apply.
Routing policy: ``N5/prefs/operations/zo-ask-model.md``.

CLI::

    python3 N5/lib/zo_ask.py report     # attempts admitted today, by caller
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

WORKSPACE = Path(os.environ.get("ZO_WORKSPACE") or Path(__file__).resolve().parents[2])
ENDPOINT = "https://api.zo.computer/zo/ask"
AUTH_ENV = "ZO_CLIENT_IDENTITY_TOKEN"
DISABLE_ENV = "ZO_ASK_DISABLED"
MODEL_ENV = "ZO_ASK_DEFAULT_MODEL"
INHERIT_TOKENS = {"", "inherit", "parent", "current", "ui", "host-default"}
BUDGET_PATH = Path(os.environ.get("ZO_ASK_BUDGET_PATH") or WORKSPACE / "N5" / "config" / "zo_ask_budget.json")
LEDGER_PATH = Path(os.environ.get("ZO_ASK_LEDGER_PATH") or WORKSPACE / "N5" / "runtime" / "zo_ask_ledger.jsonl")
LOCK_DIR = Path(os.environ.get("ZO_ASK_LOCK_DIR") or WORKSPACE / "N5" / "runtime" / "zo_ask_locks")
DEFAULT_GLOBAL_DAILY_CAP = 50
DEFAULT_DAILY_CAP = 3
DEFAULT_CALLER_CAPS = {"pulse.worker": 12, "pulse.planning": 2}
DEFAULT_TIMEOUT_S = 300
# Terminal states that consumed (or may have consumed) a launch.
COUNTED = {"reserved", "ok", "network_error", "bad_output"}


class ZoAskError(RuntimeError):
    """Base error for scripted child-session launches."""


class ZoAskDisabled(ZoAskError):
    """Launches are switched off by ``ZO_ASK_DISABLED=1``."""


class ZoAskBudgetExceeded(ZoAskError):
    """A daily cap refused admission; nothing was sent."""


class ZoAskHTTPError(ZoAskError):
    """The endpoint answered with a non-200 status."""

    def __init__(self, status: int, body: str):
        super().__init__(f"/zo/ask returned HTTP {status}: {body[:300]}")
        self.status = status


class ZoAskBadOutput(ZoAskError):
    """The endpoint answered, but the output was missing or malformed."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _int_caps(values: dict[str, Any], label: str) -> dict[str, int]:
    out = {}
    for key, value in values.items():
        if type(value) is not int or value < 0:
            raise ZoAskError(f"{label} cap for {key!r} must be a non-negative integer")
        out[str(key)] = value
    return out


def load_budget() -> dict[str, Any]:
    """Effective caps: defaults, then the budget file, then environment overrides."""
    data: dict[str, Any] = {}
    try:
        data = json.loads(BUDGET_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except (OSError, json.JSONDecodeError) as exc:
        raise ZoAskError(f"Budget policy unreadable: {BUDGET_PATH}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("callers", {}), dict):
        raise ZoAskError("Budget policy must be an object with a 'callers' object")
    callers = {**DEFAULT_CALLER_CAPS, **_int_caps(data.get("callers", {}), "Caller")}
    budget = {
        "global_daily_cap": data.get("global_daily_cap", DEFAULT_GLOBAL_DAILY_CAP),
        "default_daily_cap": data.get("default_daily_cap", DEFAULT_DAILY_CAP),
        "callers": callers,
    }
    if os.environ.get("ZO_ASK_DAILY_CAP"):
        try:
            budget["global_daily_cap"] = int(os.environ["ZO_ASK_DAILY_CAP"])
        except ValueError as exc:
            raise ZoAskError("ZO_ASK_DAILY_CAP must be an integer") from exc
    if os.environ.get("ZO_ASK_CALLER_CAPS"):
        try:
            override = json.loads(os.environ["ZO_ASK_CALLER_CAPS"])
        except json.JSONDecodeError as exc:
            raise ZoAskError("ZO_ASK_CALLER_CAPS must be a JSON object") from exc
        if not isinstance(override, dict):
            raise ZoAskError("ZO_ASK_CALLER_CAPS must be a JSON object")
        budget["callers"].update(_int_caps(override, "Caller"))
    _int_caps({"global": budget["global_daily_cap"], "default": budget["default_daily_cap"]}, "Budget")
    return budget


def daily_cap(caller: str, budget: dict[str, Any] | None = None) -> int:
    """Cap for ``caller``: exact key, then the longest ``prefix.*`` key, then the default."""
    budget = budget or load_budget()
    callers = budget["callers"]
    if caller in callers:
        return callers[caller]
    parts = caller.split(".")
    for i in range(len(parts) - 1, 0, -1):
        key = ".".join(parts[:i]) + ".*"
        if key in callers:
            return callers[key]
    return budget["default_daily_cap"]


def _ledger() -> Iterator[dict[str, Any]]:
    if not LEDGER_PATH.exists():
        return
    with LEDGER_PATH.open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ZoAskError(f"Budget ledger contains invalid JSON: {LEDGER_PATH}") from exc
            if isinstance(record, dict):
                yield record


def _counted(day: str) -> list[dict[str, Any]]:
    """One record per attempt admitted on ``day`` (UTC)."""
    seen: set[str] = set()
    out = []
    for record in _ledger():
        if str(record.get("ts", ""))[:10] != day or record.get("status") not in COUNTED:
            continue
        attempt = record.get("attempt_id") or uuid4().hex
        if attempt in seen:
            continue
        seen.add(attempt)
        out.append(record)
    return out


def calls_today(caller: str | None = None, *, day: str | None = None) -> int:
    day = day or _now().date().isoformat()
    return sum(1 for r in _counted(day) if caller is None or r.get("caller") == caller)


def _append(record: dict[str, Any]) -> None:
    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER_PATH.open("a", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


@contextmanager
def _admission_lock() -> Iterator[None]:
    """Serialize admission only; never held during network I/O."""
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    with (LOCK_DIR / "admission.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def resolve_model(model: str | None) -> str | None:
    """Explicit model, else ``ZO_ASK_DEFAULT_MODEL``, else None (inherit the account default)."""
    candidate = (model or os.environ.get(MODEL_ENV) or "").strip()
    return None if candidate.lower() in INHERIT_TOKENS else candidate


def _reserve(base: dict[str, Any]) -> None:
    with _admission_lock():
        base["ts"] = _now().isoformat()
        day = base["ts"][:10]
        budget = load_budget()
        records = _counted(day)
        caller = base["caller"]
        checks = (("global", len(records), budget["global_daily_cap"]),
                  ("caller", sum(r.get("caller") == caller for r in records), daily_cap(caller, budget)))
        for scope, used, cap in checks:
            if used >= cap:
                _append({**base, "status": "budget_blocked", "scope": scope, "cap": cap, "used": used})
                raise ZoAskBudgetExceeded(f"{scope} /zo/ask cap reached for {caller}: {used}/{cap} today")
        base["attempt_id"] = uuid4().hex
        _append({**base, "status": "reserved"})


@contextmanager
def admitted_attempt(*, caller: str, model: str | None = None, prompt_chars: int = 0) -> Iterator[str]:
    """Admit one launch for a transport the caller owns; yields the attempt id.

    An exception inside the block is recorded as ``network_error`` (uncertain:
    the child may have run) and re-raised. Never retry automatically.
    """
    if not caller or not re.fullmatch(r"[a-z0-9_.-]+", caller):
        raise ValueError("Invalid launch caller")
    base = {"caller": caller, "model": resolve_model(model) or "inherit", "prompt_chars": prompt_chars}
    if os.environ.get(DISABLE_ENV) == "1":
        _append({**base, "ts": _now().isoformat(), "status": "disabled"})
        raise ZoAskDisabled(f"{DISABLE_ENV}=1; refusing /zo/ask from {caller}")
    _reserve(base)
    started = time.monotonic()
    try:
        yield base["attempt_id"]
    except BaseException as exc:
        status = f"http_{exc.status}" if isinstance(exc, ZoAskHTTPError) else "network_error"
        _append({**base, "ts": _now().isoformat(), "status": status, "error": type(exc).__name__,
                 "secs": round(time.monotonic() - started, 1)})
        raise
    else:
        _append({**base, "ts": _now().isoformat(), "status": "ok",
                 "secs": round(time.monotonic() - started, 1)})


def ask(prompt: str, *, caller: str, model: str | None = None, output_format: dict | None = None,
        timeout: int = DEFAULT_TIMEOUT_S) -> Any:
    """Run one admitted child session and return its output (parsed JSON when a format is given)."""
    token = (os.environ.get(AUTH_ENV) or "").strip()
    if not token:
        raise ZoAskError(f"{AUTH_ENV} is not set")
    body: dict[str, Any] = {"input": prompt}
    resolved = resolve_model(model)
    if resolved:
        body["model_name"] = resolved
    if output_format:
        body["output_format"] = output_format
    request = urllib.request.Request(
        ENDPOINT, data=json.dumps(body).encode(), method="POST",
        headers={"authorization": token, "content-type": "application/json"})
    with admitted_attempt(caller=caller, model=resolved, prompt_chars=len(prompt)):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                text = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raise ZoAskHTTPError(exc.code, exc.read().decode("utf-8", "replace")) from exc
    try:
        output = json.loads(text).get("output")
    except (json.JSONDecodeError, AttributeError) as exc:
        raise ZoAskBadOutput(f"/zo/ask returned a non-JSON envelope: {text[:200]!r}") from exc
    if output is None:
        raise ZoAskBadOutput("/zo/ask returned no output")
    if output_format and isinstance(output, str):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", output.strip())
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise ZoAskBadOutput(f"structured request returned non-JSON output: {output[:200]!r}") from exc
    return output


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args != ["report"]:
        print(__doc__.strip().splitlines()[-1].strip())
        return 2
    budget = load_budget()
    day = _now().date().isoformat()
    records = _counted(day)
    print(f"{day}: {len(records)}/{budget['global_daily_cap']} attempts admitted")
    for caller in sorted({str(r.get("caller")) for r in records}):
        print(f"  {caller}: {calls_today(caller, day=day)}/{daily_cap(caller, budget)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
