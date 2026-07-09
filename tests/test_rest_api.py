"""
test_rest_api.py - smoke tests for the REST serving slice.

These mirror the MCP server tests but exercise the HTTP wire: they stand up the
FastAPI app in-process with TestClient (no network, no uvicorn) and confirm each
endpoint routes to the right core_* function, returns JSON, and keeps the
honesty discipline (a number always arrives with its fidelity floor). The heavy
physics is already covered by test_spine.py and test_mcp_server.py; here we only
check the wire, the request validation, and the error mapping.
"""

import pytest
from fastapi.testclient import TestClient

from rest_api import app

client = TestClient(app)


def test_health_ok():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["service"] == "drone-dti"


def test_presets_listed():
    r = client.get("/presets")
    assert r.status_code == 200
    names = {p["name"] for p in r.json()["presets"]}
    assert {"parcel-3kg-fast", "ag-9kg-heavy"} <= names


def test_fidelity_report_has_engines():
    r = client.get("/fidelity")
    assert r.status_code == 200
    body = r.json()
    # the registry should mention the real rotor engine at minimum.
    assert "rotor" in __import__("json").dumps(body)


def test_propose_spec_returns_spec_and_confidence():
    r = client.post("/propose_spec",
                    json={"brief": "a 3 kg parcel delivery drone, fast"})
    assert r.status_code == 200
    body = r.json()
    assert "spec" in body and "confidence" in body and "assumptions" in body


def test_unknown_preset_is_400_not_500():
    r = client.post("/evaluate_design", json={"preset": "not-a-real-preset"})
    assert r.status_code == 400
    assert "unknown preset" in r.json()["detail"]


def test_unknown_override_field_is_400():
    r = client.post("/score_design",
                    json={"preset": "parcel", "overrides": {"bogus_field": 1}})
    assert r.status_code == 400
    assert "unknown spec field" in r.json()["detail"]


def test_evaluate_design_carries_fidelity():
    r = client.post("/evaluate_design", json={"preset": "parcel"})
    assert r.status_code == 200
    # every test report must carry a fidelity floor somewhere; the number is
    # never allowed to travel without it.
    assert "min_fidelity" in __import__("json").dumps(r.json())


def test_package_gate_refuses_without_full_coverage():
    # with stub engines in flight-critical slots the package must not stamp
    # production: the gate tells you no.
    r = client.post("/package", json={"preset": "parcel"})
    assert r.status_code == 200
    assert r.json()["is_production_eligible"] is False


# --- /context endpoints: the shared-brain context stream --------------------
# These validate the HTTP wire the hook scripts (pull_context.py,
# push_context.py) actually talk to. The storage layer itself is covered in
# test_context.py; here we only check request routing, JSON shape, and the
# common exclude_user pull.
def _isolate_context_db(monkeypatch, tmp_path):
    """Point context.py at a fresh SQLite file so each test starts empty."""
    import context
    db = str(tmp_path / "context.db")
    monkeypatch.setattr(context, "CONTEXT_DB_PATH", db)
    return db


def test_context_post_then_get_round_trips(monkeypatch, tmp_path):
    _isolate_context_db(monkeypatch, tmp_path)
    posted = client.post("/context", json={"user": "alice", "kind": "turn_summary",
                                            "text": "did a thing",
                                            "session_id": "s-1"})
    assert posted.status_code == 200
    body = posted.json()
    assert body["ok"] is True
    assert body["user"] == "alice"

    got = client.get("/context")
    assert got.status_code == 200
    entries = got.json()["entries"]
    assert len(entries) == 1
    assert entries[0]["text"] == "did a thing"
    assert entries[0]["session_id"] == "s-1"


def test_context_get_with_exclude_user_hides_that_users_entries(monkeypatch, tmp_path):
    """The common pull is exclude_user=<self>, so an alice-session doesn't
    re-inject alice's own last turn."""
    _isolate_context_db(monkeypatch, tmp_path)
    client.post("/context", json={"user": "alice", "kind": "turn_summary",
                                    "text": "A"})
    client.post("/context", json={"user": "bob", "kind": "turn_summary",
                                    "text": "B"})
    got = client.get("/context", params={"exclude_user": "alice"})
    texts = [e["text"] for e in got.json()["entries"]]
    assert texts == ["B"]


def test_context_get_with_since_filter_returns_only_newer(monkeypatch, tmp_path):
    _isolate_context_db(monkeypatch, tmp_path)
    import time as _time
    client.post("/context", json={"user": "alice", "kind": "turn_summary",
                                    "text": "old"})
    cutoff = _time.time()
    _time.sleep(0.01)
    client.post("/context", json={"user": "alice", "kind": "turn_summary",
                                    "text": "new"})
    got = client.get("/context", params={"since": cutoff})
    texts = [e["text"] for e in got.json()["entries"]]
    assert texts == ["new"]


def test_context_kind_defaults_to_turn_summary_when_omitted(monkeypatch, tmp_path):
    _isolate_context_db(monkeypatch, tmp_path)
    client.post("/context", json={"user": "alice", "text": "no kind field"})
    got = client.get("/context")
    assert got.json()["entries"][0]["kind"] == "turn_summary"


def test_health_endpoint_count_advertised(monkeypatch, tmp_path):
    r = client.get("/health")
    assert r.json()["endpoints"] == 15
