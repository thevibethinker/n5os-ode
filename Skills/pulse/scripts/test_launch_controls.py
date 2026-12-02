import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import pulse
from N5.lib import zo_ask


@pytest.mark.parametrize("status,output,cap", [(400, "rejected", 2), (200, "Error: authentication_error", 2), (200, "ok", 0)])
def test_spawn_never_falls_back_or_bypasses_budget(monkeypatch, tmp_path, status, output, cap):
    policy = tmp_path / "budget.json"
    policy.write_text(json.dumps({"global_daily_cap": cap, "default_daily_cap": cap, "callers": {}}))
    monkeypatch.setattr(zo_ask, "BUDGET_PATH", policy)
    monkeypatch.setattr(zo_ask, "LEDGER_PATH", tmp_path / "ledger.jsonl")
    monkeypatch.setattr(zo_ask, "LOCK_DIR", tmp_path / "locks")
    monkeypatch.delenv("ZO_ASK_DISABLED", raising=False)
    monkeypatch.setenv("ZO_CLIENT_IDENTITY_TOKEN", "test-token")
    monkeypatch.setattr(pulse, "collect_broadcasts", lambda _: [])
    monkeypatch.setattr(pulse, "load_meta", lambda _: {})
    calls = []

    def post(body, token, timeout):
        calls.append(body)
        if status != 200:
            raise RuntimeError(f"API returned {status}: {output}")
        return {"output": output}

    monkeypatch.setattr(pulse, "_post_zo_ask", post)
    with pytest.raises(RuntimeError):
        asyncio.run(pulse.spawn_drop("fixture", "D1", "Bounded work", "test-model"))
    assert len(calls) == (1 if cap else 0)
    assert all(body["model_name"] == "test-model" for body in calls)
    assert zo_ask.calls_today() == len(calls)


def test_budget_refusal_leaves_drop_pending(monkeypatch):
    from contextlib import nullcontext
    meta = {"status": "active", "drops": {"D1": {"status": "spawning", "spawn_worker_pid": 1}}}
    monkeypatch.setattr(pulse, "load_drop_brief", lambda *args: "brief")
    monkeypatch.setattr(pulse, "_record_spawn_attempt", lambda *args: None)
    monkeypatch.setattr(pulse, "locked_meta", lambda *args: nullcontext(meta))

    async def blocked(*args):
        raise zo_ask.ZoAskBudgetExceeded("daily cap")

    monkeypatch.setattr(pulse, "spawn_drop", blocked)
    assert pulse.spawn_one("fixture", "D1") == 2
    assert meta["status"] == "blocked"
    assert meta["drops"]["D1"]["status"] == "pending"
    assert "spawn_worker_pid" not in meta["drops"]["D1"]


def test_claude_code_handoff_preserves_pending_and_uses_guarded_runner(monkeypatch, tmp_path, capsys):
    import copy
    from types import SimpleNamespace
    import pulse_cc

    meta = {"status": "planning", "waves": {"W1": ["D1", "D2"]}, "drops": {
        "D1": {"status": "pending"}, "D2": {"status": "pending"}
    }}
    before = copy.deepcopy(meta)
    monkeypatch.setattr(pulse_cc, "load_meta", lambda _: meta)
    monkeypatch.setattr(pulse_cc, "save_meta", lambda *args: pytest.fail("preview must not mutate state"))
    monkeypatch.setattr(pulse_cc, "PATHS", SimpleNamespace(build_drops=lambda _: tmp_path))
    assert pulse_cc.cmd_execute(SimpleNamespace(slug="fixture", show_briefs=False)) == 0
    output = capsys.readouterr().out
    assert meta == before
    assert "guarded Pulse runner" in output
    assert "build_contract_check.py fixture" in output
    assert "pulse.py start fixture" in output
    assert "Task subagents" not in output


class _Connection:
    def __init__(self, host, port, timeout):
        self.host, self.port, self.connect_timeout = host, port, timeout
        self.sock = self
        self.calls = []
        self.closed = False
        self.status = 200
        self.body = b'{"output":"done","conversation_id":"c1"}'

    def connect(self):
        self.calls.append("connect")

    def settimeout(self, timeout):
        self.read_timeout = timeout

    def request(self, method, path, body, headers):
        self.calls.append((method, path, json.loads(body), headers))

    def getresponse(self):
        return self

    def read(self):
        return self.body

    def close(self):
        self.closed = True


def test_stdlib_transport_uses_separate_connect_and_response_timeout(monkeypatch):
    import http.client
    connections = []

    def factory(*args, **kwargs):
        connection = _Connection(*args, **kwargs)
        connections.append(connection)
        return connection

    monkeypatch.setattr(http.client, "HTTPSConnection", factory)
    assert pulse._post_zo_ask({"input": "x"}, "test-token", 2700) == {"output": "done", "conversation_id": "c1"}
    connection, = connections
    assert connection.connect_timeout == 30
    assert connection.read_timeout == 2700
    assert connection.calls == ["connect", ("POST", "/zo/ask", {"input": "x"},
           {"authorization": "test-token", "content-type": "application/json"})]
    assert connection.closed


@pytest.mark.parametrize("status,body,match", [(402, b"refused", "API returned 402"),
                                               (200, b"<html>", "non-JSON")])
def test_stdlib_transport_refuses_bad_replies_without_retry(monkeypatch, status, body, match):
    import http.client
    connection = _Connection("host", None, 7)
    connection.status, connection.body = status, body
    monkeypatch.setattr(http.client, "HTTPSConnection", lambda *a, **kw: connection)
    with pytest.raises(RuntimeError, match=match):
        pulse._post_zo_ask({"input": "x"}, "test-token", 7)
    assert len(connection.calls) == 2
    assert connection.closed


def test_stdlib_transport_connection_failure_is_not_retried(monkeypatch):
    import http.client
    connection = _Connection("host", None, 7)

    def failed():
        connection.calls.append("connect")
        raise TimeoutError("synthetic timeout")

    connection.connect = failed
    monkeypatch.setattr(http.client, "HTTPSConnection", lambda *a, **kw: connection)
    with pytest.raises(TimeoutError):
        pulse._post_zo_ask({"input": "x"}, "test-token", 7)
    assert connection.calls == ["connect"]
    assert connection.closed
