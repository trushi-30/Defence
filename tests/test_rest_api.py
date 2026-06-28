"""
test_rest_api.py - smoke tests for the REST serving slice.

These mirror the MCP server tests but exercise the HTTP wire: they stand up the
FastAPI app in-process with TestClient (no network, no uvicorn) and confirm each
endpoint routes to the right core_* function, returns JSON, and keeps the
honesty discipline (a number always arrives with its fidelity floor). The heavy
physics is already covered by test_spine.py and test_mcp_server.py; here we only
check the wire, the request validation, and the error mapping.
"""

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
