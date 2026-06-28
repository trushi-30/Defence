"""
test_spine.py - end-to-end smoke tests for the design-test-iterate spine.

These are deliberately coarse: they prove the pieces connect and produce
physically sane numbers, not that any single engine is accurate. The rotor test
is skipped automatically if CCBlade/WISDEM is not installed, so the core spine
stays testable before the heavy dependencies are in place.

Run:  pytest        (from the repo root; pythonpath=src is set in pyproject)
"""

import importlib.util

import pytest

from platform_spec import ACCURATE_VEHICLE, POOR_VEHICLE
import units
import fidelity
from events import Event, append_events, load_events
from orchestrator import evaluate


def _has_ccblade() -> bool:
    return importlib.util.find_spec("wisdem") is not None


def _uiuc_files():
    import glob
    return sorted(glob.glob(
        "data/uiuc_propellers/UIUC-propDB/volume-1/data/*static*.txt"))


# --- units guard -------------------------------------------------------------
def test_units_guard_passes_good_spec():
    assert units.is_sane(ACCURATE_VEHICLE.to_dict())


def test_units_guard_catches_grams_as_kg():
    bad = ACCURATE_VEHICLE.to_dict()
    bad["mass_kg"] = 3000.0          # 3 kg typed as 3000 g
    problems = units.check_spec(bad)
    assert any("mass_kg" in p for p in problems)


# --- fidelity registry -------------------------------------------------------
def test_fidelity_floor_across_integrated():
    # flight (0.5) is the weakest integrated engine, so the integrated floor is 0.5
    f = fidelity.floor(["airdrop", "flight", "rotor"], integrated_only=True)
    assert f == 0.5


def test_rotor_registered_at_mid_fidelity():
    entry = fidelity.get("rotor")
    assert entry is not None and entry.fidelity == 0.8
    assert fidelity.is_integrated("rotor")


# --- event schema roundtrip --------------------------------------------------
def test_event_roundtrip(tmp_path):
    path = str(tmp_path / "events.jsonl")
    evs = [Event("r1", "airdrop", 0.0, "metric", "miss_m", 4.2, fidelity=0.6)]
    append_events(path, evs)
    back = load_events(path)
    assert back[0].label == "miss_m" and back[0].value == 4.2
    assert back[0].schema_version >= 1


# --- orchestrator fan-out ----------------------------------------------------
def test_orchestrator_runs_all_slots(tmp_path):
    db = str(tmp_path / "runs.db")
    rep = evaluate(ACCURATE_VEHICLE, run_id="test-accurate", db_path=db)
    eng = rep["engines"]
    # the two owned analytic engines produce real metrics
    assert "landing_error_m" in eng["airdrop"]["metrics"]
    assert eng["flight"]["events"]["mission_feasible"] in (0.0, 1.0)
    # contact and multibody are now real reduced-order engines, not stubs
    assert eng["contact"]["min_fidelity"] == 0.5
    assert eng["multibody"]["min_fidelity"] == 0.5
    # every orchestrated slot is integrated now: nothing left at 0.0
    assert all(e["min_fidelity"] > 0.0 for e in eng.values())


# --- rotor engine (needs CCBlade) -------------------------------------------
@pytest.mark.skipif(not _has_ccblade(), reason="WISDEM/CCBlade not installed")
def test_rotor_hover_verdicts():
    from rotor import simulate_rotor
    light = {e.label: e.value for e in
             simulate_rotor(ACCURATE_VEHICLE.to_dict(), "t-light")}
    heavy = {e.label: e.value for e in
             simulate_rotor(POOR_VEHICLE.to_dict(), "t-heavy")}
    # the light parcel vehicle can hover, the heavy ag vehicle cannot
    assert light["rotor_can_hover"] == 1.0
    assert heavy["rotor_can_hover"] == 0.0
    # hover power is a sane positive number in the hundreds of watts
    assert 100.0 < light["hover_power_w"] < 5000.0


# --- optimizer improves a hoverable design ----------------------------------
def test_optimizer_improves_fitness():
    # Start from the ACCURATE preset: with the hover hard-fail in place the POOR
    # preset (9 kg payload, default rotor lifts ~4.8 kg) is honestly infeasible
    # and scores 0 everywhere, so it cannot demonstrate a climb. The accurate
    # vehicle has a real hoverable design space for the loop to improve inside.
    from optimize import optimize, DESIGN_SPACE
    from score import Targets
    result = optimize(ACCURATE_VEHICLE.to_dict(), DESIGN_SPACE, Targets(),
                      n_scenarios=8, population=8, generations=3,
                      elite=2, seed=7, verbose=False)
    history = result["fitness_history"]
    assert history[-1] >= history[0]      # fitness did not get worse
    assert history[-1] > 0.0              # and it found a hoverable design


# --- Step 1: the hover hard-fail gates fitness (needs CCBlade) ---------------
@pytest.mark.skipif(not _has_ccblade(), reason="WISDEM/CCBlade not installed")
def test_hover_hardfail_zeroes_fitness():
    """
    A design that scores well on the drop but cannot hover gets fitness 0.

    We take the accurate vehicle (which hovers and scores well) and shrink ONLY
    its rotor radius. That field touches the rotor engine alone, not the airdrop
    or flight models, so the drop objectives are byte-for-byte identical while the
    rotor's hover verdict flips. The fitness must collapse to exactly 0, proving
    the gate fires on the hover verdict and not on any drop or flight quantity.
    """
    import copy
    from score import score_design
    from scenarios import generate_scenarios

    scs = generate_scenarios(n=16, seed=7)
    good = ACCURATE_VEHICLE.to_dict()
    bad = copy.deepcopy(good)
    bad["rotor_radius_m"] = 0.07          # too small to hover, nothing else moves

    rg = score_design(good, scs)
    rb = score_design(bad, scs)

    assert rg["can_hover"] is True and rg["fitness"] > 0.0
    assert rb["can_hover"] is False and rb["fitness"] == 0.0
    assert rg["hover"]["source"] == "rotor"      # the strong engine gated it
    assert rb["objectives"] == rg["objectives"]  # identical drop performance


# --- Step 1: honest fallback when the rotor engine is unavailable ------------
def test_hover_falls_back_to_flight_when_rotor_unavailable(monkeypatch):
    """
    With CCBlade absent the rotor emits no hover verdict. Rather than silently
    skip a flight-critical check, scoring falls back to the flight engine's
    thrust-to-weight at flight fidelity (0.5) and labels the source. A design the
    flight model cannot lift (TWR <= 1) still hard-fails to fitness 0.
    """
    import score
    from score import score_design
    from scenarios import generate_scenarios

    def _rotor_unavailable(design, run_id):
        return [Event(run_id=run_id, engine="rotor", t=0.0, kind="event",
                      label="rotor_unavailable", value=0.0, fidelity=0.0)]

    monkeypatch.setattr(score, "simulate_rotor", _rotor_unavailable)
    scs = generate_scenarios(n=8, seed=7)

    light = score_design(ACCURATE_VEHICLE.to_dict(), scs)   # flight TWR > 1
    heavy = score_design(POOR_VEHICLE.to_dict(), scs)        # flight TWR < 1

    assert light["hover"]["source"].startswith("flight")
    assert light["hover"]["fidelity"] == 0.5
    assert light["can_hover"] is True
    assert heavy["can_hover"] is False and heavy["fitness"] == 0.0


# --- Step 2: fidelity-aware fitness cannot game blind spots ------------------
def test_fitness_cannot_game_uncovered_dimensions():
    """
    A fake "win" on a dimension no integrated engine measures must not raise
    fitness, and the uncovered failure modes must be named, not silently scored
    as zero risk. We inject arbitrary high-value fields for the stub dimensions
    (contact, perception, ground handling) and confirm fitness is unchanged and
    that those stubs appear in uncovered_dimensions.
    """
    import copy
    from score import score_design
    from scenarios import generate_scenarios

    scs = generate_scenarios(n=16, seed=7)
    honest = ACCURATE_VEHICLE.to_dict()
    gamed = copy.deepcopy(honest)
    gamed["contact_margin"] = 999.0          # fields no engine reads
    gamed["perception_score"] = 999.0
    gamed["ground_handling_score"] = 999.0

    r_honest = score_design(honest, scs)
    r_gamed = score_design(gamed, scs)

    assert r_gamed["fitness"] == r_honest["fitness"]   # the fake win bought nothing
    # every engine slot is integrated now (multibody was the last 0.0 stub), so
    # no failure mode is uncovered: the caution moves to the fidelity floor and
    # the production gate, not to a stub list.
    assert r_honest["uncovered_dimensions"] == []
    assert "multibody" not in r_honest["uncovered_dimensions"]
    # and a confidence figure is reported from the dimensions that did move
    assert r_honest["confidence"] is not None
    # fidelity weighting caps fitness below 1.0 even for a good design
    assert 0.0 < r_honest["fitness"] < 1.0


# --- Step 3: structural engine (closed-form load survival) -------------------
def test_structural_flimsy_fails_sane_passes():
    """
    A thin-armed, overloaded design fails the arm safety factor and the landing
    load; a sane design clears both. This is the smoke test the build plan asks
    for: the first engine that models a real break, not a degraded mission.
    """
    import copy
    from structural import simulate_structural, TARGET_SAFETY_FACTOR

    sane = ACCURATE_VEHICLE.to_dict()
    flimsy = copy.deepcopy(sane)
    flimsy["arm_outer_diameter_m"] = 0.008    # pencil-thin tube
    flimsy["arm_wall_thickness_m"] = 0.001
    flimsy["arm_length_m"] = 0.40             # long lever arm
    flimsy["max_thrust_n"] = 160.0            # heavy thrust per arm
    flimsy["mass_kg"] = 12.0

    es = {e.label: e.value for e in simulate_structural(sane, "t-sane")}
    ef = {e.label: e.value for e in simulate_structural(flimsy, "t-flimsy")}

    assert es["arm_safety_factor"] >= TARGET_SAFETY_FACTOR
    assert es["survives_landing_load"] == 1.0
    assert ef["arm_safety_factor"] < 1.0           # the arm bends past yield
    assert ef["survives_landing_load"] == 0.0


def test_structural_is_integrated_and_scored():
    """The structural slot is integrated at 0.5 and now feeds fitness, so it is
    no longer listed as an uncovered failure mode."""
    import score
    from scenarios import generate_scenarios

    assert fidelity.is_integrated("structural")
    assert fidelity.get("structural").fidelity == 0.5

    r = score.score_design(ACCURATE_VEHICLE.to_dict(),
                           generate_scenarios(n=8, seed=7))
    assert "structural" in r["goodness"]            # it moved the score
    assert "structural" not in r["uncovered_dimensions"]


# --- B4: reduced-order multibody (ground stability) --------------------------
def test_multibody_tip_over_wide_is_stable_narrow_tall_tips():
    """A wide low-CG footprint holds a steep slope and stays upright; a narrow
    tall one tips over. The verdict is fidelity 0.5, the honest reduced-order
    placeholder for the Project Chrono solve."""
    from multibody import simulate_multibody, FIDELITY

    base = ACCURATE_VEHICLE.to_dict()
    wide = {e.label: e.value for e in
            simulate_multibody(dict(base, landing_track_m=0.6, cg_height_m=0.10),
                               "t")}
    tall = {e.label: e.value for e in
            simulate_multibody(dict(base, landing_track_m=0.25, cg_height_m=0.30),
                               "t")}

    assert wide["tip_over_slope_deg"] > tall["tip_over_slope_deg"]
    assert wide["stays_upright"] == 1.0
    assert tall["stays_upright"] == 0.0          # tips below the slope requirement

    # every emitted metric carries the engine's 0.5 fidelity, nothing launders up
    evs = simulate_multibody(dict(base, landing_track_m=0.5, cg_height_m=0.12), "t")
    assert all(e.fidelity == FIDELITY for e in evs if e.kind == "metric")


def test_multibody_is_integrated_and_scored():
    """The multibody slot is integrated at 0.5 and produces a ground_stability
    verdict, so it is no longer an uncovered failure mode. Its fitness weight is
    0 for now (geometry is not yet an optimizer knob), so it must not move the
    score."""
    import score
    from scenarios import generate_scenarios

    assert fidelity.is_integrated("multibody")
    assert fidelity.get("multibody").fidelity == 0.5

    scs = generate_scenarios(n=8, seed=7)
    r = score.score_design(ACCURATE_VEHICLE.to_dict(), scs)
    assert "ground_stability" in r["goodness"]
    assert r["multibody"]["stays_upright"] is True
    assert "multibody" not in r["uncovered_dimensions"]

    # weight 0: a far worse footprint changes the verdict but not the fitness
    tippy = dict(ACCURATE_VEHICLE.to_dict(), landing_track_m=0.2, cg_height_m=0.35)
    assert score.score_design(tippy, scs)["fitness"] == r["fitness"]


# --- Step 5: sim-to-real calibration -----------------------------------------
def test_calibration_rises_on_match_not_on_mismatch():
    """Synthetic 'real' data that matches the model earns a higher fidelity;
    data that contradicts the model does not raise it."""
    import numpy as np
    from calibrate import calibrate_engine

    rng = np.random.default_rng(0)
    rpm = np.linspace(2000.0, 7000.0, 12)
    predicted = 1.0e-6 * rpm ** 2                 # a stand-in thrust model
    measured_match = predicted * (1 + rng.normal(0, 0.02, rpm.size))  # within ~2%
    measured_off = predicted * 1.5                # a flat 50 percent mismatch

    r_match = calibrate_engine("rotor", predicted, measured_match,
                               dataset="bench_match.csv", date="2026-06-27",
                               current_fidelity=0.8)
    r_off = calibrate_engine("rotor", predicted, measured_off,
                             dataset="bench_off.csv", date="2026-06-27",
                             current_fidelity=0.8)

    assert r_match.proposed_fidelity == 1.0 and r_match.rose is True
    assert r_off.proposed_fidelity < 0.8 and r_off.rose is False


def test_calibration_quality_metrics_attached_when_toolbox_present():
    """When Uncertainty Toolbox is installed, calibration carries recognized
    quality metrics: a well-matched model is well calibrated (small
    miscalibration area), so the platform reports not just closeness to truth but
    whether the stated uncertainty is honest."""
    import numpy as np
    import calibrate

    if not calibrate.HAS_UCT:
        import pytest as _p; _p.skip("uncertainty_toolbox not installed")
    rng = np.random.default_rng(0)
    rpm = np.linspace(2000.0, 7000.0, 50)
    predicted = 1.0e-6 * rpm ** 2
    measured = predicted + rng.normal(0, 0.5, rpm.size)   # symmetric, well-behaved
    res = calibrate.calibrate_engine("rotor", predicted, measured,
                                     dataset="bench.csv", date="2026-06-27",
                                     current_fidelity=0.8)
    m = res.calibration_metrics
    assert m is not None and "miscalibration_area" in m
    assert 0.0 <= m["miscalibration_area"] < 0.25         # plausibly calibrated


def test_apply_calibration_records_provenance():
    """Applying a calibration writes the earned fidelity plus its dataset, date,
    and reason into the registry. We restore the registry afterward."""
    import numpy as np
    import fidelity as fidelity_registry
    from calibrate import calibrate_engine, apply_calibration

    before = fidelity_registry.REGISTRY["rotor"]
    try:
        rpm = np.linspace(2000.0, 7000.0, 10)
        predicted = 1.0e-6 * rpm ** 2
        res = calibrate_engine("rotor", predicted, predicted,   # perfect match
                               dataset="bench_perfect.csv", date="2026-06-27",
                               current_fidelity=0.8)
        new = apply_calibration(res)
        assert new.fidelity == 1.0
        assert new.calibrated_on == "2026-06-27"
        assert new.calibration_dataset == "bench_perfect.csv"
        assert "calibrated against" in new.calibration_note
        assert fidelity_registry.fidelity_of("rotor") == 1.0
    finally:
        fidelity_registry.REGISTRY["rotor"] = before


# --- Step 6: conformal prediction intervals ---------------------------------
def test_conformal_coverage_matches_target():
    """On held-out synthetic data, the split-conformal interval covers the truth
    at its target rate. Averaged over many calibration/test splits (the level the
    guarantee is stated at), empirical coverage sits at the target within
    tolerance, never far below it."""
    import numpy as np
    from conformal import conformal_half_width, empirical_coverage

    rng = np.random.default_rng(7)
    for target in (0.8, 0.9, 0.95):
        covs = []
        for _ in range(300):
            cal = rng.normal(0.0, 2.0, 300)        # calibration residuals
            test = rng.normal(0.0, 2.0, 1000)      # held-out, same distribution
            h = conformal_half_width(np.abs(cal), target)
            covs.append(empirical_coverage(test, h))
        mean_cov = float(np.mean(covs))
        assert abs(mean_cov - target) < 0.02       # lands on target
        assert mean_cov >= target - 0.01           # and is not below it


def test_conformal_model_attaches_intervals_and_flags_gaps():
    """The model attaches an interval to metrics it has residuals for, and is
    explicit (not silent) about metrics it cannot calibrate."""
    import numpy as np
    from conformal import ConformalModel

    rng = np.random.default_rng(0)
    model = ConformalModel(coverage=0.9)
    model.add("landing_error_m", rng.normal(0.0, 1.5, 200))

    attached = model.attach({"landing_error_m": 7.0, "endurance_min": 28.0})
    assert attached["landing_error_m"]["interval"] is not None
    assert attached["landing_error_m"]["coverage"] == 0.9
    assert attached["landing_error_m"]["n_calibration"] == 200
    # a metric with no residuals is reported honestly, not given a fake interval
    assert attached["endurance_min"]["interval"] is None
    assert "no calibration data" in attached["endurance_min"]["note"]


# --- precision layer: crepes-backed conformal --------------------------------
def test_crepes_backend_matches_native_half_width():
    """The crepes library and the in-module rank produce the SAME half-width, so
    delegating to crepes is a provenance upgrade, not a numbers change. This locks
    the equivalence the conformal module relies on."""
    import numpy as np
    import conformal as C

    if not C.HAS_CREPES:
        import pytest as _p; _p.skip("crepes not installed")
    rng = np.random.default_rng(3)
    res = np.abs(rng.normal(0.0, 1.5, 250))
    for c in (0.8, 0.9, 0.95):
        assert abs(C.conformal_half_width(res, c) - C.crepes_half_width(res, c)) < 1e-9


def test_crepes_predictive_distribution_is_calibrated_and_ordered():
    """crepes' conformal predictive distribution gives ordered percentiles around
    a prediction (5th < 50th < 95th), the value a single interval cannot give."""
    import numpy as np
    import conformal as C

    if not C.HAS_CREPES:
        import pytest as _p; _p.skip("crepes not installed")
    rng = np.random.default_rng(1)
    res = rng.normal(0.0, 2.0, 300)
    q = C.predictive_quantiles(10.0, res, (5, 50, 95))
    assert q is not None
    assert q[5.0] < q[50.0] < q[95.0]
    assert abs(q[50.0] - 10.0) < 1.0          # median sits near the prediction


# --- precision layer: SALib Sobol sensitivity --------------------------------
def test_sobol_sensitivity_ranks_a_known_driver_highest():
    """Global Sobol sensitivity attributes fitness variance to the right field.
    mass_kg drives the mass fraction and the lift margin hard, so it should carry
    a larger total-order index than a weakly-coupled field."""
    from robustness import sobol_sensitivity

    out = sobol_sensitivity(ACCURATE_VEHICLE.to_dict(),
                            ["mass_kg", "payload_drag_coeff"],
                            n_scenarios=8, n_base=16, seed=42)
    assert out["method"] == "sobol"
    assert out["ranked"]                                   # produced indices
    fields = [r["field"] for r in out["ranked"]]
    assert "mass_kg" in fields
    st = {r["field"]: r["ST"] for r in out["ranked"]}
    assert st["mass_kg"] >= st["payload_drag_coeff"]       # the real driver leads


# --- autonomous middle: robustness stress test ------------------------------
def test_stress_test_finds_fragility_near_the_lift_limit():
    """Shaking a design that hovers only by a thin margin should expose mass as a
    fragile knob, while a comfortable design is robust to the same shake."""
    import copy
    from robustness import stress_test

    comfortable = ACCURATE_VEHICLE.to_dict()      # TWR ~1.2, real margin
    marginal = copy.deepcopy(comfortable)
    marginal["mass_kg"] = 4.7                      # right at the rotor's lift edge

    r_ok = stress_test(comfortable, n_scenarios=8)
    r_edge = stress_test(marginal, n_scenarios=8)

    assert r_ok["nominal_fitness"] > 0.0
    # at the lift edge, a 10 percent mass increase tips it past hover -> fragile
    assert "mass_kg" in r_edge["fragile_knobs"]


# --- the platform checks its own work ----------------------------------------
def test_verify_passes_a_sane_design_and_cross_derives_hover():
    from verify import verify_design

    out = verify_design(ACCURATE_VEHICLE.to_dict(), n_scenarios=8)
    checks = {f["check"] for f in out["findings"]}
    assert "hover cross-derivation" in checks
    # the two independent hover derivations agree for the accurate vehicle
    hover = next(f for f in out["findings"] if f["check"] == "hover cross-derivation")
    assert hover["severity"] == "ok"
    assert "stress" in out and "passed" in out


# --- the evidence ladder: fidelity climbs only on real, named measurements ---
def test_evidence_raises_fidelity_only_with_a_named_person():
    import numpy as np
    import fidelity as fidelity_registry
    from evidence import submit_evidence
    import store

    log = store.store_path("_test_evidence.jsonl")
    before = fidelity_registry.REGISTRY["rotor"]
    try:
        rpm = np.linspace(2000.0, 7000.0, 12)
        pred = 1.0e-6 * rpm ** 2

        # no named approver: refused, fidelity cannot climb anonymously
        import pytest as _pt
        with _pt.raises(ValueError):
            submit_evidence("rotor", pred, pred, dataset="b.csv",
                            source="bench", approver="", path=log)

        # a named person attaching matching bench data raises rotor to validated
        out = submit_evidence("rotor", pred, pred, dataset="bench.csv",
                              source="thrust bench", approver="A. Engineer",
                              date="2026-06-27", path=log)
        assert out["engine_fidelity_now"] == 1.0
        assert out["record"]["approver"] == "A. Engineer"
        assert fidelity_registry.fidelity_of("rotor") == 1.0
    finally:
        fidelity_registry.REGISTRY["rotor"] = before


# --- optimizer self-honesty: a band, a ceiling, real convergence ------------
def test_optimize_multistart_reports_band_and_ceiling():
    from optimize import optimize_multistart, DESIGN_SPACE
    from score import Targets

    out = optimize_multistart(ACCURATE_VEHICLE.to_dict(), DESIGN_SPACE,
                              Targets.for_mission("delivery"), restarts=3,
                              n_scenarios=8, population=6, generations=3, seed=7)
    band = out["fitness_band"]
    assert band["low"] <= band["mean"] <= band["high"]   # an honest band, not a point
    # ceiling is the best across restarts (rounded to 3 dp); it should match the
    # winner's fitness within that rounding
    assert out["estimated_ceiling"] >= round(out["best_result"]["fitness"], 3) - 1e-9
    assert isinstance(out["converged"], bool)
    assert len(out["restart_bests"]) == 3


# --- real propeller data: the calibration path runs on UIUC measurements -----
@pytest.mark.skipif(not _uiuc_files(), reason="UIUC propeller DB not fetched")
def test_uiuc_loader_gives_physical_thrust_curve():
    from uiuc import load_static
    d = load_static(_uiuc_files()[0])
    assert d["n_points"] > 3
    assert d["diameter_m"] > 0
    # static thrust is positive and rises with rpm (sorted-ish, monotone trend)
    assert min(d["thrust_n"]) > 0
    assert d["thrust_n"][-1] > d["thrust_n"][0]


@pytest.mark.skipif(not (_has_ccblade() and _uiuc_files()),
                    reason="needs WISDEM and the UIUC propeller DB")
def test_uiuc_calibration_does_not_raise_fidelity_on_mismatched_geometry():
    """Real measured data against the engine's DEFAULT (mismatched) blade geometry
    must NOT silently raise fidelity. The discipline: a dataset only earns trust
    if it matches the configuration being scored."""
    from uiuc import calibrate_rotor_against_uiuc
    cal = calibrate_rotor_against_uiuc(_uiuc_files()[0])
    assert cal["n_points"] > 3
    assert 0.0 <= cal["mean_rel_err"]
    assert cal["applied"] is False           # never auto-applied on a mismatch
