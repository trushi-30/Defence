"""
test_mcp_server.py - the Layer S serving slice does not break the spine.

These tests call the core_* functions directly, not over the MCP transport, so
they run without the mcp package installed. They prove the server wraps the
existing orchestrator, scorer, optimizer, and fidelity registry honestly: the
right shapes come back, the fidelity floor rides along, and bad input is
rejected rather than silently swallowed.

Run:  pytest        (from the repo root; pythonpath=src is set in pyproject)
"""

import dataclasses
import importlib.util

import pytest

import mcp_server as srv


def _has_ccblade() -> bool:
    return importlib.util.find_spec("wisdem") is not None


# --- spec building -----------------------------------------------------------
def test_preset_alias_resolves():
    spec = srv._build_spec("poor")
    assert spec.name == "ag-9kg-heavy"


def test_overrides_apply():
    spec = srv._build_spec("parcel", {"payload_mass_kg": 1.5})
    assert spec.name == "parcel-3kg-fast"
    assert spec.payload_mass_kg == 1.5


def test_unknown_preset_rejected():
    with pytest.raises(ValueError):
        srv._build_spec("rocket-launcher")


def test_unknown_override_field_rejected():
    with pytest.raises(ValueError):
        srv._build_spec("parcel", {"warhead_kg": 5.0})


def test_physically_insane_spec_rejected_not_crashed():
    """Regression: out-of-range values (negative mass, negative/zero rotor radius,
    zero rotors) must reject at the door with a clear message. Before the fix, a
    negative mass reached momentum theory, produced a complex number, and crashed
    with a TypeError; a negative rotor radius reached CCBlade and spewed NaNs."""
    for bad in ({"mass_kg": -5.0}, {"rotor_radius_m": -1.0},
                {"rotor_radius_m": 0.0}, {"n_rotors": 0}, {"mass_kg": 500.0}):
        with pytest.raises(ValueError) as e:
            srv.core_score_design("parcel", overrides=bad)
        assert "physically sane" in str(e.value)
    # and a sane spec still scores fine (the guard does not over-reject)
    assert srv.core_score_design("parcel", overrides={"payload_mass_kg": 2.0})["fitness"] > 0


def test_intake_detects_mapping_and_sar_missions():
    """Regression: intake missed 'map ...' and 'find missing ...'. The mission a
    brief implies must reach target_hints so the optimizer uses the right weights."""
    cases = {
        "map 50 hectares of farmland at fine resolution": "mapping",
        "photogrammetry survey of a quarry": "mapping",
        "find missing hikers over rough terrain": "search and rescue",
        "deliver a 2 kg parcel to a doorstep": "delivery",
    }
    for brief, kind in cases.items():
        intake = srv.core_propose_spec(brief)
        assert intake["target_hints"].get("mission_kind") == kind, brief


def test_non_numeric_override_rejected_cleanly():
    """A numeric field given a non-numeric value is rejected at intake with a
    clear message, not passed through to crash a later engine."""
    with pytest.raises(ValueError):
        srv._build_spec("parcel", {"payload_mass_kg": "not a number"})
    # and a numeric string is coerced, not rejected
    spec = srv._build_spec("parcel", {"payload_mass_kg": "1.5", "n_rotors": "6"})
    assert spec.payload_mass_kg == 1.5 and spec.n_rotors == 6


# --- intake: propose_spec (Step 4) -------------------------------------------
def test_propose_spec_yields_valid_spec_with_assumptions():
    """A plain-English brief becomes a valid spec, the fields it states are not
    listed as assumptions, and every guessed field is."""
    import units
    from platform_spec import VehicleSpec

    r = srv.core_propose_spec(
        "I need a quad that carries a two kilo medical parcel ten "
        "kilometers and lands on a rooftop pad")

    # the spec is valid typed input
    assert units.is_sane(r["spec"])
    assert r["spec"]["payload_mass_kg"] == 2.0   # stated, parsed
    assert r["spec"]["n_rotors"] == 4            # stated via "quad"

    stated = set(r["stated_fields"])
    assumed = {a["field"] for a in r["assumptions"]}

    # stated fields are not double-counted as assumptions
    assert "payload_mass_kg" in stated and "payload_mass_kg" not in assumed
    assert "n_rotors" in stated and "n_rotors" not in assumed
    # an unstated load-bearing field is listed as an assumption (nothing silent)
    assert "battery_wh" in assumed
    # every spec field is accounted for as either stated or assumed (no gaps)
    all_fields = {f.name for f in dataclasses.fields(VehicleSpec)}
    accounted = stated | assumed | {"name", "notes", "seed"}
    assert all_fields <= accounted

    # intake carries no fidelity and a confidence in [0, 1]
    assert 0.0 <= r["confidence"] <= 1.0


def test_propose_spec_stays_civilian():
    """Intake must not accept a weaponization field; the field check rejects it."""
    with pytest.raises(ValueError):
        srv.core_propose_spec("a strike drone", overrides={"warhead_kg": 5.0})


# --- design_report (Step 7, formatting over existing data) -------------------
def test_design_report_has_verdicts_and_gaps():
    rep = srv.core_design_report("parcel", n_scenarios=8)
    assert "rotor" in rep["engines"] and "structural" in rep["engines"]
    assert rep["fidelity_floor"] == 0.5
    # every slot is integrated now, so nothing is uncovered; the report still
    # refuses to read as a clearance (the gate and fidelity floor carry that).
    assert rep["uncovered_dimensions"] == []
    assert "not" in rep["honesty"]      # it refuses to read as a clearance
    # Layer E: a calibrated accuracy interval rides along with its coverage
    iv = rep["calibrated_intervals"]["landing_accuracy_m"]
    assert iv["coverage"] == 0.9 and iv["within"] > 0.0


# --- package refusal gate (Step 7, the headline feature) --------------------
def test_package_refuses_production_below_the_threshold():
    pkg = srv.core_package("parcel")          # default threshold 0.8
    # the platform never stamps production on its own
    assert pkg["stamp"] == "prototype, for review"
    assert pkg["is_production_eligible"] is False
    # reduced-order flight-critical engines (below 0.8) are named, not hidden
    assert "contact" in pkg["uncovered_critical_modes"]
    assert "structural" in pkg["uncovered_critical_modes"]
    # the founder is handed the precise physical tests, each split into
    # engineering (build/upgrade) cost plus test cost
    assert any("drop and landing" in t["action"] for t in pkg["required_physical_tests"])
    assert all(t["est_cost_usd"] == t["integration_cost_usd"] + t["test_cost_usd"]
               for t in pkg["required_physical_tests"])
    assert pkg["est_total_cost_usd"] == (pkg["est_integration_cost_usd"]
                                         + pkg["est_test_cost_usd"])
    assert pkg["est_integration_cost_usd"] > 0 and pkg["est_test_cost_usd"] > 0
    assert len(pkg["bill_of_materials"]) >= 5


def test_package_is_eligible_but_never_auto_production_when_covered():
    """With every flight-critical engine validated to the threshold, the package
    becomes eligible, but it still does NOT stamp production on its own. We patch
    the registry to simulate the fully-validated state."""
    import dataclasses
    import fidelity

    reg = fidelity.REGISTRY
    saved = {k: reg[k] for k in ("rotor", "flight", "structural", "contact")}
    try:
        # every flight-critical engine raised to the 0.8 bar and validated
        for eng in ("rotor", "flight", "structural", "contact"):
            reg[eng] = dataclasses.replace(
                reg[eng], fidelity=0.8, status=fidelity.INTEGRATED,
                calibrated_on="2026-06-27", calibration_dataset="hw.csv",
                calibration_note="validated")

        pkg = srv.core_package("parcel")
        assert pkg["is_production_eligible"] is True
        assert pkg["uncovered_critical_modes"] == []
        assert pkg["stamp"] == "prototype, for review"   # still no auto-production
    finally:
        for k, v in saved.items():
            reg[k] = v


# --- intake enrichment: grams, endurance, mission (Step 4 follow-on) ---------
def test_propose_spec_parses_grams_and_endurance():
    r = srv.core_propose_spec(
        "inspection quad, 6 km round trip, 45 minute endurance, "
        "carries a 600 g camera gimbal")
    assert r["spec"]["payload_mass_kg"] == 0.6          # 600 g -> 0.6 kg
    assert r["spec"]["n_rotors"] == 4
    assert r["target_hints"]["endurance_target_min"] == 45.0
    assert r["target_hints"]["mission_kind"] == "inspection"


# --- spec gate: stop once, only if it has to --------------------------------
def test_spec_gate_proceeds_on_clear_brief():
    g = srv.core_spec_gate("a quad carrying a 2 kg parcel")
    assert g["proceed"] is True and g["needs_clarification"] is False
    assert g["questions"] == []


def test_spec_gate_asks_once_on_vague_brief():
    g = srv.core_spec_gate("I want a delivery drone")
    assert g["needs_clarification"] is True
    fields = {q["field"] for q in g["questions"]}
    assert "payload_mass_kg" in fields and "n_rotors" in fields


# --- the autonomous run: one line in, a checked result out ------------------
def test_run_design_runs_end_to_end_on_clear_brief():
    r = srv.core_run_design("a quad carrying a 2 kg parcel 8 km",
                            n_scenarios=8, population=6, generations=3)
    assert r["stage"] == "complete"
    assert "verification" in r and "report" in r and "package" in r
    # the autonomous output is always a prototype package, never production
    assert r["package"]["stamp"] == "prototype, for review"
    assert r["signoff"] is None


def test_mission_changes_what_the_objective_rewards():
    """The correctness fix, tested deterministically: the mission reaches the
    objective. A wider-coverage design (higher survey altitude) is rewarded by a
    mapping objective but is irrelevant to a delivery objective."""
    import copy
    from platform_spec import ACCURATE_VEHICLE
    from score import score_design, Targets
    from scenarios import generate_scenarios

    scs = generate_scenarios(n=8, seed=7)
    hi = copy.deepcopy(ACCURATE_VEHICLE.to_dict())
    hi["survey_altitude_m"] = 180.0     # wide swath -> high coverage
    lo = copy.deepcopy(ACCURATE_VEHICLE.to_dict())
    lo["survey_altitude_m"] = 50.0      # narrow swath -> low coverage

    map_t = Targets.for_mission("mapping")
    del_t = Targets.for_mission("delivery")
    map_gain = (score_design(hi, scs, map_t)["fitness"]
                - score_design(lo, scs, map_t)["fitness"])
    del_gain = (score_design(hi, scs, del_t)["fitness"]
                - score_design(lo, scs, del_t)["fitness"])

    # mapping rewards the higher-coverage design; delivery is indifferent to it
    assert map_gain > 0.05
    assert map_gain > del_gain
    assert abs(del_gain) < 1e-6


def test_mission_drives_different_winners_and_headlines():
    """End to end: a mapping run and a delivery run lead with different headline
    metrics (coverage vs landing accuracy)."""
    mapping = srv.core_run_design(
        "a quad mapping a 12 km corridor with a 600 g camera",
        n_scenarios=8, population=10, generations=5)
    delivery = srv.core_run_design(
        "a quad delivering a 2 kg parcel 8 km to a pad",
        n_scenarios=8, population=10, generations=5)

    assert mapping["report"]["mission"] == "mapping"
    assert delivery["report"]["mission"] == "delivery"
    assert "coverage rate" in mapping["report"]["mission_metrics"]
    assert "coverage rate" not in delivery["report"]["mission_metrics"]
    assert "landing accuracy" in delivery["report"]["mission_metrics"]


def test_run_design_stops_at_spec_gate_then_resolves():
    blocked = srv.core_run_design("I want a delivery drone")
    assert blocked["stage"] == "spec_gate" and blocked["awaiting_answers"] is True

    resolved = srv.core_run_design(
        "I want a delivery drone",
        answers={"payload_mass_kg": 1.5, "n_rotors": 4},
        n_scenarios=8, population=6, generations=3)
    assert resolved["stage"] == "complete"


def test_brief_payload_reaches_the_design_and_cannot_fake_hover():
    """Regression: the brief's payload must actually drive the optimized design,
    and a payload heavier than the airframe can lift must NOT report can_hover.
    Before the fix, the brief was parsed for the report while the optimizer ran
    the bare preset, so a 50 kg request was designed and reported as a 3 kg drone
    that 'could hover'. That is the exact silent lie this platform must refuse."""
    heavy = srv.core_run_design("a drone that carries 50 kg payload", answers={},
                                n_scenarios=8, population=6, generations=2)
    spec = heavy["report"]["spec"]
    assert spec["payload_mass_kg"] == 50.0            # the brief reached the design
    assert spec["mass_kg"] >= spec["payload_mass_kg"]  # all-up mass stays consistent
    assert heavy["report"]["can_hover"] is False       # 50 kg on a parcel rotor cannot hover
    assert heavy["report"]["fitness"] == 0.0           # and a non-flyer scores zero

    light = srv.core_run_design("a drone that carries 2 kg payload", answers={},
                                n_scenarios=8, population=6, generations=2)
    assert light["report"]["can_hover"] is True        # a sane payload still flies


def test_intake_raises_all_up_mass_to_match_a_heavy_payload():
    """Intake keeps the spec physically consistent: a stated payload heavier than
    the default all-up mass lifts the all-up mass (payload is at most ~half of it)
    and says so, instead of letting payload silently exceed mass."""
    intake = srv.core_propose_spec("carries a 40 kg payload")
    assert intake["spec"]["payload_mass_kg"] == 40.0
    assert intake["spec"]["mass_kg"] >= 40.0
    assert any("all-up mass raised" in n for n in intake["notes"])


# --- the production edge: a named human, and the gate does not bend ----------
def test_authorize_refuses_when_not_eligible():
    out = srv.core_authorize_production("run-x", "A. Engineer", preset="parcel")
    assert out["authorized"] is False
    assert "contact" in out["reason"]


def test_authorize_succeeds_only_when_eligible():
    import dataclasses
    import fidelity

    reg = fidelity.REGISTRY
    saved = {k: reg[k] for k in ("rotor", "flight", "structural", "contact")}
    try:
        for eng in ("rotor", "flight", "structural", "contact"):
            reg[eng] = dataclasses.replace(
                reg[eng], fidelity=0.8, status=fidelity.INTEGRATED,
                calibrated_on="2026-06-27", calibration_dataset="d",
                calibration_note="v")
        out = srv.core_authorize_production("run-y", "A. Engineer", preset="parcel")
        assert out["authorized"] is True
        assert "production" in out["stamp"] and "A. Engineer" in out["stamp"]
    finally:
        for k, v in saved.items():
            reg[k] = v


# --- presets + fidelity report -----------------------------------------------
def test_list_presets_has_both():
    out = srv.core_list_presets()
    names = {p["name"] for p in out["presets"]}
    assert names == {"parcel-3kg-fast", "ag-9kg-heavy"}


def test_fidelity_report_floor_is_honest():
    out = srv.core_fidelity_report()
    # every slot is integrated now, so the all-slots floor equals the
    # integrated-only floor: the weakest engine is perception's SimGate at 0.3.
    assert out["floor_all_slots"] == 0.3
    assert out["floor_integrated_only"] == 0.3
    assert out["engines"]["rotor"]["fidelity"] == 0.8
    assert out["engines"]["multibody"]["fidelity"] == 0.5


# --- evaluate (orchestrator wrapper) -----------------------------------------
def test_evaluate_returns_per_engine_report(tmp_path):
    out = srv.core_evaluate_design("parcel", run_id="srv-test")
    eng = out["engines"]
    assert "landing_error_m" in eng["airdrop"]["metrics"]
    assert eng["flight"]["events"]["mission_feasible"] in (0.0, 1.0)
    assert out["spec"]["name"] == "parcel-3kg-fast"


# --- score (fast path) -------------------------------------------------------
def test_score_carries_fidelity_floor():
    out = srv.core_score_design("parcel", n_scenarios=8)
    assert "fitness" in out
    assert out["fidelity_floor"] == 0.5
    assert "validate survivors" in out["honesty"]


# --- optimize (the loop) -----------------------------------------------------
def test_optimize_does_not_regress():
    out = srv.core_optimize_design("poor", n_scenarios=8, population=8,
                                   generations=2, elite=2)
    history = out["fitness_history"]
    assert history[-1] >= history[0]
    assert out["fidelity_floor"] == 0.5


# --- shared notes (the cross-chat sync feature) ------------------------------
# These run in local-only mode (no DTI_BRAIN_URL set), which is the mode
# these tests can rely on without a live network peer. The remote path is
# exercised in test_rest_api.py against the /notes endpoints directly, and
# manually against a live uvicorn instance; see notes.py's own smoke test.
def test_sync_status_reports_local_only_when_unconfigured(monkeypatch):
    monkeypatch.delenv("DTI_BRAIN_URL", raising=False)
    out = srv.core_sync_status()
    assert out["mode"] == "local-only"
    assert out["url"] is None


def test_post_note_then_get_note_round_trips_locally(monkeypatch, tmp_path):
    monkeypatch.delenv("DTI_BRAIN_URL", raising=False)
    import notes
    db = tmp_path / "notes.db"
    monkeypatch.setattr(notes, "NOTES_DB_PATH", str(db))

    posted = srv.core_post_note("test note", tag="test", author="pytest")
    assert posted["mode"] == "local-only"
    assert posted["ok"] is True

    fetched = srv.core_get_notes(tag="test")
    assert fetched["mode"] == "local-only"
    texts = [n["text"] for n in fetched["notes"]]
    assert "test note" in texts


def test_post_note_raises_when_remote_configured_but_unreachable(monkeypatch):
    # a note that cannot reach the shared brain must fail loudly, never
    # silently land only-local while claiming to be shared.
    monkeypatch.setenv("DTI_BRAIN_URL", "http://127.0.0.1:1")
    with pytest.raises(RuntimeError):
        srv.core_post_note("should not silently succeed", tag="test")


# --- Slack as the shared brain -----------------------------------------------
class _FakeResponse:
    def __init__(self, json_body, status_code=200):
        self._json = json_body
        self.status_code = status_code

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"http {self.status_code}")


class _FakeHttpx:
    """Stands in for the httpx module so Slack tests never hit the network."""

    def __init__(self):
        self.posted = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.posted.append((url, json))
        if "chat.postMessage" in url:
            return _FakeResponse({"ok": True, "ts": "1700000000.000100",
                                  "channel": json["channel"]})
        raise AssertionError(f"unexpected POST {url}")

    def get(self, url, headers=None, params=None, timeout=None):
        if "auth.test" in url:
            return _FakeResponse({"ok": True, "user": "dti-bot"})
        if "conversations.history" in url:
            channel = (params or {}).get("channel")
            if channel == "CRESEARCH":
                return _FakeResponse({"ok": True, "messages": [
                    {"ts": "1700000010.000100",
                     "text": "*[research]* _Trushi_: CCBlade hover fidelity checks out at 0.8"},
                    {"ts": "1700000011.000200",
                     "text": "random side chatter in the research channel"},
                    {"ts": "1700000012.000300",
                     "text": "*[research-writeup]* _Riley_: full sensitivity analysis, "
                             "mass and rotor radius dominate variance, see attached sweep"},
                ]})
            # default/main channel
            return _FakeResponse({"ok": True, "messages": [
                {"ts": "1700000000.000100",
                 "text": "*[contacts]* _Trushi_: Jamie at Acme, met at conference"},
                {"ts": "1700000001.000200",
                 "text": "hey has anyone seen the rotor test results"},  # ordinary chatter
                {"ts": "1700000002.000300",
                 "text": "*[decisions]* _Riley_: shipping the parcel preset for the demo"},
            ]})
        raise AssertionError(f"unexpected GET {url}")


def test_mode_priority_prefers_slack_over_remote(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-fake")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C123")
    monkeypatch.setenv("DTI_BRAIN_URL", "http://127.0.0.1:9")
    import notes
    assert notes._active_mode() == "slack"


def test_mode_priority_falls_back_to_remote_without_slack(monkeypatch):
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    monkeypatch.delenv("SLACK_CHANNEL_ID", raising=False)
    monkeypatch.setenv("DTI_BRAIN_URL", "http://127.0.0.1:9")
    import notes
    assert notes._active_mode() == "remote"


def test_slack_post_note_formats_and_sends(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-fake")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C123")
    import notes
    fake = _FakeHttpx()
    monkeypatch.setattr(notes, "httpx", fake)
    monkeypatch.setattr(notes, "HAS_HTTPX", True)

    out = srv.core_post_note("Jamie at Acme", tag="contacts", author="Trushi")
    assert out["mode"] == "slack"
    sent_text = fake.posted[0][1]["text"]
    assert sent_text == "*[contacts]* _Trushi_: Jamie at Acme"


def test_slack_get_notes_parses_notes_and_skips_ordinary_chatter(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-fake")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C123")
    import notes
    monkeypatch.setattr(notes, "httpx", _FakeHttpx())
    monkeypatch.setattr(notes, "HAS_HTTPX", True)

    out = srv.core_get_notes()
    assert out["mode"] == "slack"
    texts = [n["text"] for n in out["notes"]]
    assert "Jamie at Acme, met at conference" in texts
    assert "shipping the parcel preset for the demo" in texts
    assert not any("rotor test results" in t for t in texts)


def test_slack_get_notes_filters_by_tag(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-fake")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C123")
    import notes
    monkeypatch.setattr(notes, "httpx", _FakeHttpx())
    monkeypatch.setattr(notes, "HAS_HTTPX", True)

    out = srv.core_get_notes(tag="decisions")
    tags = {n["tag"] for n in out["notes"]}
    assert tags == {"decisions"}


def test_sync_status_reports_slack_connection(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-fake")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C123")
    import notes
    monkeypatch.setattr(notes, "httpx", _FakeHttpx())
    monkeypatch.setattr(notes, "HAS_HTTPX", True)

    out = srv.core_sync_status()
    assert out["mode"] == "slack"
    assert out["reachable"] is True


# --- research channel routing -------------------------------------------------
def test_research_tag_posts_to_research_channel(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-fake")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C123")
    monkeypatch.setenv("SLACK_RESEARCH_CHANNEL_ID", "CRESEARCH")
    import notes
    fake = _FakeHttpx()
    monkeypatch.setattr(notes, "httpx", fake)
    monkeypatch.setattr(notes, "HAS_HTTPX", True)

    srv.core_post_note("rotor BEMT checks out", tag="research", author="Trushi")
    posted_channel = fake.posted[0][1]["channel"]
    assert posted_channel == "CRESEARCH"


def test_research_writeup_tag_also_posts_to_research_channel(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-fake")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C123")
    monkeypatch.setenv("SLACK_RESEARCH_CHANNEL_ID", "CRESEARCH")
    import notes
    fake = _FakeHttpx()
    monkeypatch.setattr(notes, "httpx", fake)
    monkeypatch.setattr(notes, "HAS_HTTPX", True)

    srv.core_post_note("full sensitivity sweep results...", tag="research-writeup",
                       author="Riley")
    assert fake.posted[0][1]["channel"] == "CRESEARCH"


def test_research_tag_falls_back_to_main_channel_when_unconfigured(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-fake")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C123")
    monkeypatch.delenv("SLACK_RESEARCH_CHANNEL_ID", raising=False)
    import notes
    fake = _FakeHttpx()
    monkeypatch.setattr(notes, "httpx", fake)
    monkeypatch.setattr(notes, "HAS_HTTPX", True)

    srv.core_post_note("no dedicated channel yet", tag="research", author="Trushi")
    assert fake.posted[0][1]["channel"] == "C123"


def test_get_research_merges_both_research_tags_from_research_channel(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-fake")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C123")
    monkeypatch.setenv("SLACK_RESEARCH_CHANNEL_ID", "CRESEARCH")
    import notes
    monkeypatch.setattr(notes, "httpx", _FakeHttpx())
    monkeypatch.setattr(notes, "HAS_HTTPX", True)

    out = srv.core_get_research()
    assert out["mode"] == "slack"
    assert out["channel"] == "CRESEARCH"
    tags = {n["tag"] for n in out["notes"]}
    assert tags == {"research", "research-writeup"}
    texts = [n["text"] for n in out["notes"]]
    assert not any("side chatter" in t for t in texts)


def test_sync_status_notes_missing_research_channel(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-fake")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C123")
    monkeypatch.delenv("SLACK_RESEARCH_CHANNEL_ID", raising=False)
    import notes
    monkeypatch.setattr(notes, "httpx", _FakeHttpx())
    monkeypatch.setattr(notes, "HAS_HTTPX", True)

    out = srv.core_sync_status()
    assert out["research_channel"] is None
    assert "fall back to the main channel" in out["note"]


# --- Supabase as the shared brain -------------------------------------------
# Every teammate points their own MCP server at the same Supabase project by
# setting SUPABASE_URL and SUPABASE_KEY. post_note/get_notes then talk to the
# project's auto-generated PostgREST endpoint. These tests use a fake httpx
# that stands in for that endpoint so nothing hits the network; the real
# round-trip is verified against a live Supabase project at setup time (see
# CLAUDE.md's Supabase setup section).
class _FakeSupabase:
    """Stand-in for httpx pointed at a Supabase project's /rest/v1/notes.
    Understands POST inserts, GET selects, and the small subset of PostgREST
    filter syntax notes.py actually uses (tag=eq.X, ts=gt.T, order=ts.asc,
    limit=N)."""

    def __init__(self, healthy: bool = True):
        self.rows: list = []
        self._next_id = 1
        self.requests: list = []
        self.healthy = healthy

    def _row_matches(self, params: dict, row: dict) -> bool:
        tag_filter = (params or {}).get("tag")
        if tag_filter and tag_filter.startswith("eq."):
            if row["tag"] != tag_filter[len("eq."):]:
                return False
        ts_filter = (params or {}).get("ts")
        if ts_filter and ts_filter.startswith("gt."):
            if not row["ts"] > float(ts_filter[len("gt."):]):
                return False
        return True

    def post(self, url, headers=None, json=None, timeout=None):
        self.requests.append(("POST", url, json))
        if not self.healthy:
            return _FakeResponse({"message": "boom"}, status_code=500)
        if "/rest/v1/notes" in url:
            row = dict(json)
            row["id"] = self._next_id
            self._next_id += 1
            self.rows.append(row)
            return _FakeResponse([row], status_code=201)
        raise AssertionError(f"unexpected POST {url}")

    def get(self, url, headers=None, params=None, timeout=None):
        self.requests.append(("GET", url, dict(params or {})))
        if not self.healthy:
            return _FakeResponse({"message": "boom"}, status_code=500)
        if "/rest/v1/notes" in url:
            hits = [r for r in self.rows if self._row_matches(params or {}, r)]
            hits.sort(key=lambda r: r["ts"])
            return _FakeResponse(hits, status_code=200)
        raise AssertionError(f"unexpected GET {url}")


def _use_supabase(monkeypatch, fake=None) -> "_FakeSupabase":
    """Set up env + patch httpx so notes.py runs in Supabase mode against
    an in-memory fake. Returns the fake so a test can inspect what was sent."""
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "anon-key")
    import notes
    fake = fake or _FakeSupabase()
    monkeypatch.setattr(notes, "httpx", fake)
    monkeypatch.setattr(notes, "HAS_HTTPX", True)
    return fake


def test_mode_priority_prefers_supabase_over_slack(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "anon-key")
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-fake")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C123")
    import notes
    assert notes._active_mode() == "supabase"


def test_mode_priority_prefers_supabase_over_remote(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "anon-key")
    monkeypatch.setenv("DTI_BRAIN_URL", "http://127.0.0.1:9")
    import notes
    assert notes._active_mode() == "supabase"


def test_supabase_post_note_writes_row_and_returns_shared_mode(monkeypatch):
    fake = _use_supabase(monkeypatch)
    out = srv.core_post_note("Jamie at Acme", tag="contacts", author="Trushi")
    assert out["mode"] == "supabase"
    assert out["ok"] is True
    assert fake.requests[0][0] == "POST"
    sent = fake.requests[0][2]
    assert sent["tag"] == "contacts"
    assert sent["author"] == "Trushi"
    assert sent["text"] == "Jamie at Acme"


def test_supabase_post_then_get_round_trips(monkeypatch):
    _use_supabase(monkeypatch)
    srv.core_post_note("Jamie at Acme", tag="contacts", author="Trushi")
    srv.core_post_note("shipping parcel preset", tag="decisions", author="Riley")

    got = srv.core_get_notes()
    assert got["mode"] == "supabase"
    texts = [n["text"] for n in got["notes"]]
    assert "Jamie at Acme" in texts
    assert "shipping parcel preset" in texts


def test_supabase_get_notes_filters_by_tag(monkeypatch):
    _use_supabase(monkeypatch)
    srv.core_post_note("A contact", tag="contacts", author="X")
    srv.core_post_note("A decision", tag="decisions", author="X")

    got = srv.core_get_notes(tag="decisions")
    tags = {n["tag"] for n in got["notes"]}
    assert tags == {"decisions"}


def test_supabase_get_notes_filters_by_since(monkeypatch):
    fake = _use_supabase(monkeypatch)
    # inject two rows with known timestamps by writing directly to the fake's
    # store, so the since filter is testable without racing on time.time().
    fake.rows.extend([
        {"id": 1, "ts": 100.0, "author": "A", "tag": "t", "text": "old"},
        {"id": 2, "ts": 200.0, "author": "A", "tag": "t", "text": "new"},
    ])

    got = srv.core_get_notes(since=150.0)
    texts = [n["text"] for n in got["notes"]]
    assert texts == ["new"]


def test_supabase_sync_status_reports_reachable_when_table_answers(monkeypatch):
    _use_supabase(monkeypatch)
    out = srv.core_sync_status()
    assert out["mode"] == "supabase"
    assert out["reachable"] is True
    assert "notes table reachable" in out["note"]


def test_supabase_sync_status_reports_unreachable_when_endpoint_errors(monkeypatch):
    _use_supabase(monkeypatch, fake=_FakeSupabase(healthy=False))
    out = srv.core_sync_status()
    assert out["mode"] == "supabase"
    assert out["reachable"] is False


def test_supabase_post_raises_when_endpoint_errors(monkeypatch):
    # A note that fails to reach Supabase must fail loudly, never silently
    # land only-local while claiming to be shared. This is the same discipline
    # tested for Slack and remote modes above.
    _use_supabase(monkeypatch, fake=_FakeSupabase(healthy=False))
    with pytest.raises(RuntimeError):
        srv.core_post_note("should not silently succeed", tag="test")


def test_supabase_get_research_merges_both_research_tags(monkeypatch):
    _use_supabase(monkeypatch)
    srv.core_post_note("quick finding", tag="research", author="Trushi")
    srv.core_post_note("full analysis", tag="research-writeup", author="Riley")
    srv.core_post_note("unrelated", tag="contacts", author="X")

    out = srv.core_get_research()
    assert out["mode"] == "supabase"
    tags = {n["tag"] for n in out["notes"]}
    assert tags == {"research", "research-writeup"}
    texts = [n["text"] for n in out["notes"]]
    assert "unrelated" not in texts


# --- the context.py escape-hatch MCP tools ----------------------------------
# The automatic push/pull loop lives in scripts/pull_context.py and
# push_context.py; these three tools are the on-demand way to read past the
# auto-injected window or flag something outside the auto-summary stream. The
# storage layer is covered in test_context.py; here we only check that the
# MCP wrappers dispatch to it, keep their default arguments honest, and
# report the sync state correctly.
def test_context_sync_status_reports_local_when_unconfigured(monkeypatch):
    monkeypatch.delenv("DTI_BRAIN_URL", raising=False)
    out = srv.core_context_sync_status()
    assert out["mode"] == "local"
    assert out["reachable"] is True
    assert out["url"] is None


def test_post_manual_note_writes_and_get_full_context_reads_locally(
        monkeypatch, tmp_path):
    monkeypatch.delenv("DTI_BRAIN_URL", raising=False)
    import context
    monkeypatch.setattr(context, "CONTEXT_DB_PATH", str(tmp_path / "context.db"))

    posted = srv.core_post_manual_note("a decision worth persisting",
                                        user="pytest")
    assert posted["mode"] == "local"
    assert posted["ok"] is True
    # default kind for a manual note is manual_note, not turn_summary
    assert posted["kind"] == "manual_note"

    fetched = srv.core_get_full_context()
    assert fetched["mode"] == "local"
    texts = [e["text"] for e in fetched["entries"]]
    assert "a decision worth persisting" in texts


def test_get_full_context_since_and_user_filters_forwarded(monkeypatch, tmp_path):
    monkeypatch.delenv("DTI_BRAIN_URL", raising=False)
    import context
    monkeypatch.setattr(context, "CONTEXT_DB_PATH", str(tmp_path / "context.db"))

    srv.core_post_manual_note("alice fact", user="alice")
    srv.core_post_manual_note("bob fact", user="bob")
    only_alice = srv.core_get_full_context(user="alice")
    assert [e["text"] for e in only_alice["entries"]] == ["alice fact"]


def test_post_manual_note_raises_when_remote_configured_but_unreachable(
        monkeypatch):
    # same honesty discipline as core_post_note: a manual note that cannot
    # reach a configured remote brain must fail loudly, never silently land
    # only-local while pretending to be shared. (The automatic hook path is
    # the one that swallows failures, deliberately; see push_context.py.)
    monkeypatch.setenv("DTI_BRAIN_URL", "http://127.0.0.1:1")
    with pytest.raises(RuntimeError):
        srv.core_post_manual_note("should not silently succeed")
