"""Portable runtime, admission and preservation regression scenarios."""
import builtins
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


@pytest.mark.parametrize("kind", ["persona", "design"])
def test_budget_refusal_never_reaches_a_transport(kind, monkeypatch, tmp_path):
    target = module("persona_sync", "N5/scripts/persona_sync.py") if kind == "persona" else module(
        "recommend_cleanup", "Skills/recommend-skill-chain/scripts/recommend.py")
    from N5.lib import zo_ask
    policy = tmp_path / "budget.json"
    policy.write_text(json.dumps({"global_daily_cap": 0, "default_daily_cap": 0, "callers": {}}))
    monkeypatch.setattr(zo_ask, "BUDGET_PATH", policy)
    monkeypatch.setattr(zo_ask, "LEDGER_PATH", tmp_path / "ledger.jsonl")
    monkeypatch.setattr(zo_ask, "LOCK_DIR", tmp_path / "locks")
    monkeypatch.delenv("ZO_ASK_DISABLED", raising=False)
    monkeypatch.setenv("ZO_CLIENT_IDENTITY_TOKEN", "fixture-token")
    monkeypatch.setattr(zo_ask.urllib.request, "urlopen", lambda *a, **kw: pytest.fail("network after refusal"))
    if kind == "persona":
        with pytest.raises(target.BridgeError, match="ZoAskBudgetExceeded"):
            target.bridge_ask("fixture", {"type": "object"})
    else:
        with pytest.raises(zo_ask.ZoAskBudgetExceeded):
            target.call_zo_ask("fixture", {}, "", "")
    records = [json.loads(line) for line in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert [record["status"] for record in records] == ["budget_blocked"]


def test_persona_sync_does_not_retry_uncertain_launch(monkeypatch):
    target = module("persona_sync", "N5/scripts/persona_sync.py")
    calls = []

    def uncertain(*args, **kwargs):
        calls.append(kwargs)
        raise TimeoutError("uncertain fixture")

    monkeypatch.setattr(target, "ask", uncertain)
    with pytest.raises(TimeoutError):
        target.bridge_ask("fixture", {})
    assert len(calls) == 1
    assert calls[0]["caller"] == "persona.sync"


def test_graph_index_and_reload_use_selected_workspace(monkeypatch, tmp_path):
    sys.path.insert(0, str(ROOT / "Skills/codebase-graph/scripts"))
    graph = module("graph_builder", "Skills/codebase-graph/scripts/graph_builder.py")
    source = tmp_path / "N5/scripts/source.py"
    target = tmp_path / "N5/lib/target.py"
    source.parent.mkdir(parents=True)
    target.parent.mkdir(parents=True)
    source.write_text("from N5.lib.target import VALUE\n")
    target.write_text("VALUE = 1\n")
    monkeypatch.setattr(graph, "WORKSPACE", str(tmp_path))
    monkeypatch.setattr(graph, "GRAPH_PATH", tmp_path / "graph.json")
    indexed, _ = graph.index()
    assert indexed.has_edge("N5/scripts/source.py", "N5/lib/target.py")
    restored = graph.load_graph()
    assert list(restored.predecessors("N5/lib/target.py")) == ["N5/scripts/source.py"]
    assert restored.nodes["N5/lib/target.py"]["sha256"] != "missing"


def test_snapshot_import_and_help_need_no_browser(monkeypatch, tmp_path):
    original = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name.startswith("playwright"):
            raise ImportError("fixture absence")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded)
    target = module("snapshot_cleanup", "Skills/visual-design-review/scripts/snapshot.py")
    with pytest.raises(RuntimeError, match="playwright not installed"):
        target.capture("https://example.com", "fixture", tmp_path, [], [], None, 0)
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setattr(sys, "argv", ["snapshot", "--help"])
    with pytest.raises(SystemExit) as result:
        target.main()
    assert result.value.code == 0


def test_library_ingestion_is_portable_repeatable_and_dry_run_writes_nothing(tmp_path):
    source = tmp_path / "note.md"
    source.write_text("# Fixture note\nA reusable project note.\n")
    workspace = tmp_path / "recipient"
    workspace.mkdir()
    env = {**os.environ, "N5OS_WORKSPACE": str(workspace), "ZO_ASK_DISABLED": "1"}
    env.pop("ZO_CLIENT_IDENTITY_TOKEN", None)
    command = [sys.executable, str(ROOT / "N5/scripts/content_library.py"), "ingest", str(source), "--type", "article"]
    preview = subprocess.run(command + ["--dry-run"], env=env, cwd=tmp_path, capture_output=True, text=True)
    assert preview.returncode == 0, preview.stderr
    assert list(workspace.iterdir()) == []
    first = subprocess.run(command, env=env, cwd=tmp_path, capture_output=True, text=True)
    assert first.returncode == 0, first.stderr
    second = subprocess.run(command, env=env, cwd=tmp_path, capture_output=True, text=True)
    assert second.returncode == 0, second.stderr
    with sqlite3.connect(workspace / "N5/data/content_library.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 1
        assert conn.execute("SELECT content_type FROM items").fetchone()[0] == "article"
    assert source.read_text() == "# Fixture note\nA reusable project note.\n"
    search = subprocess.run([sys.executable, str(ROOT / "N5/scripts/content_library.py"), "search", "--query", "Fixture", "--json"],
                            env=env, cwd=tmp_path, capture_output=True, text=True)
    assert search.returncode == 0, search.stderr
    assert len(json.loads(search.stdout)) == 1


def test_legacy_library_is_refused_without_mutation(tmp_path):
    library = module("content_library", "N5/scripts/content_library.py")
    db = tmp_path / "legacy.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE items (id TEXT)")
    before = db.read_bytes()
    with pytest.raises(RuntimeError, match="reviewed migration"):
        library.ContentLibrary(db)
    assert db.read_bytes() == before


def test_quiet_ingestion_reports_missing_input_as_failure(tmp_path):
    env = {**os.environ, "N5OS_WORKSPACE": str(tmp_path / "recipient")}
    result = subprocess.run([sys.executable, str(ROOT / "N5/scripts/content_ingest.py"),
                             str(tmp_path / "missing.md"), "--quiet", "--dry-run"],
                            env=env, cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1
    assert json.loads(result.stdout)["status"] == "error"
    assert not (tmp_path / "recipient").exists()
