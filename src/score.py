"""
score.py - fidelity-aware multi-objective scoring of one design.

Take a single design (a VehicleSpec dict) and a scenario set, fly the design
through every scenario in memory (fast, no DB), and reduce the results to a
small vector of objectives plus one scalar fitness. Every score carries the
fidelity floor of the engines that produced it, so a ranking is never trusted
beyond the model that backs it.

Objectives (all four are first-class):
    robustness   fraction of scenarios that meet the accuracy target AND fly
    accuracy     mean landing error across scenarios (lower is better)
    endurance    flight time in minutes (higher is better)
    mass         all-up mass in kg (lower is better)

This is the deliberately fast path: it calls the airdrop engine's trajectory
core once per scenario and the closed-form flight model once per design, rather
than persisting events. That is what makes "hundreds of thousands of scenarios"
tractable on a laptop. The honest tradeoff: it runs at the reduced-order
fidelity of those engines, and the fidelity_floor on the result says so.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

import numpy as np

import fidelity as fidelity_registry
from airdrop import _integrate, FIDELITY as AIRDROP_FIDELITY
from flight import simulate_flight, FIDELITY as FLIGHT_FIDELITY
from rotor import simulate_rotor, FIDELITY as ROTOR_FIDELITY
from scenarios import Scenario, generate_scenarios


# Which engine's fidelity backs each fitness dimension. This is the spine of the
# moat: a dimension's contribution to fitness is discounted by the trust of the
# engine that produced it, so the optimizer can never win by maxing a dimension
# no real engine measured. A value of None means the quantity is an exact design
# input (mass is known, not simulated), so it carries fidelity 1.0.
DIMENSION_ENGINE = {
    "robustness": "airdrop",
    "accuracy": "airdrop",
    "endurance": "flight",
    "mass": None,
    "structural": "structural",
    "coverage": "survey",
    "gsd": "survey",
    "ground_stability": "multibody",
}


# default acceptance + normalization targets (a "what good looks like" config)
@dataclass
class Targets:
    accuracy_target_m: float = 5.0     # land within this to count as a hit
    accuracy_scale_m: float = 5.0      # normalization scale for accuracy goodness
    endurance_target_min: float = 25.0 # endurance that scores a full mark
    coverage_target_km2_h: float = 2.0 # mapping coverage that scores a full mark
    gsd_target_cm: float = 1.5         # ground sample distance good enough (lower better)
    mission: str = "delivery"          # which mission's weights this uses
    weights: dict = field(default_factory=lambda: {
        "robustness": 1.0, "accuracy": 1.0, "endurance": 1.0, "mass": 1.0,
        "structural": 1.0, "coverage": 0.0, "gsd": 0.0, "ground_stability": 0.0,
    })

    @classmethod
    def for_mission(cls, mission: str | None, **overrides) -> "Targets":
        """Build Targets whose weights come from the mission profile, so the
        objective actually optimizes for what the mission cares about."""
        from mission import weights_for
        t = cls(**overrides)
        t.mission = mission or "delivery"
        t.weights = weights_for(mission)
        return t


def _fly_scenario(design: dict, sc: Scenario):
    """One deterministic drop of `design` under scenario `sc`. Returns landing xy."""
    rp = np.array(design["release_pos"], float).copy()
    rp[2] = max(1.0, rp[2] + sc.release_alt_error)
    rv = np.array(design["release_vel"], float) + np.array(sc.release_vel_jitter, float)
    mass = max(0.1, float(design["payload_mass_kg"]) * sc.payload_mass_factor)
    cd = float(design["payload_drag_coeff"])
    area = float(design["payload_frontal_area_m2"])
    wind = np.array(sc.wind, float)
    _, landing_xy, _ = _integrate(rp, rv, mass, cd, area, wind)
    return np.asarray(landing_xy, float)


def hover_verdict(design: dict) -> dict:
    """
    Can this design hover at all? A design-level, environment-independent check,
    computed once per design (not once per scenario), so it is cheap enough for
    the optimizer's inner loop.

    This is the shared in-memory core: it calls the SAME `simulate_rotor` the
    orchestrator's RotorEngine runs, so the fitness path and the orchestrator
    report can never disagree about whether a design hovers. No SQLite, no run.

    The blade-element rotor engine (fidelity 0.8) is the strongest model, so it
    decides when it is available. If CCBlade / WISDEM is not importable, the rotor
    emits no hover verdict; rather than silently skipping a flight-critical check,
    we fall back to the flight engine's thrust-to-weight as a coarse hover proxy
    at flight fidelity (0.5) and say so in `source`.

    Returns {can_hover, source, fidelity, thrust_to_weight}.
    """
    rotor_ev = {e.label: e.value for e in
                simulate_rotor(design, run_id="score-hover")}
    if "rotor_can_hover" in rotor_ev:
        return {
            "can_hover": rotor_ev["rotor_can_hover"] == 1.0,
            "source": "rotor",
            "fidelity": ROTOR_FIDELITY,
            "thrust_to_weight": rotor_ev.get("thrust_to_weight"),
        }

    # Rotor unavailable (no CCBlade this build). Fall back to the flight engine's
    # thrust-to-weight, flagged so the verdict is never mistaken for the rotor's.
    flight_ev = {e.label: e.value for e in
                 simulate_flight(design, run_id="score-hover")}
    twr = float(flight_ev.get("thrust_to_weight", 0.0))
    return {
        "can_hover": twr > 1.0,
        "source": "flight (rotor unavailable)",
        "fidelity": FLIGHT_FIDELITY,
        "thrust_to_weight": twr,
    }


def structural_verdict(design: dict):
    """
    Run the closed-form structural engine in memory (the SAME module the
    orchestrator uses) and reduce it to a 0..1 goodness, computed once per
    design. Returns None if the engine is not importable, so scoring degrades
    honestly to "structure uncovered" rather than faking a number.

    Goodness rewards arm safety-factor margin against bending under thrust and
    rewards surviving the landing load. A flimsy, overloaded arm scores low; a
    sane one scores high, which is how the optimizer learns to stop producing
    structurally absurd winners.
    """
    try:
        from structural import (simulate_structural, FIDELITY as STRUCT_FIDELITY,
                                TARGET_SAFETY_FACTOR)
    except Exception:
        return None
    ev = {e.label: e.value for e in
          simulate_structural(design, run_id="score-struct")}
    if "arm_safety_factor" not in ev:
        return None
    sf = float(ev["arm_safety_factor"])
    survives = ev.get("survives_landing_load", 0.0) == 1.0
    g_sf = float(np.clip(sf / TARGET_SAFETY_FACTOR, 0.0, 1.0))
    goodness = g_sf if survives else g_sf * 0.5
    return {
        "goodness": goodness,
        "fidelity": STRUCT_FIDELITY,
        "arm_safety_factor": round(sf, 3),
        "survives_landing_load": survives,
    }


def survey_verdict(design: dict):
    """
    Run the survey engine in memory (the SAME module the orchestrator uses) and
    return the mapping metrics. Returns None if the engine is not importable, so
    a non-mapping design simply has no coverage dimension rather than a faked one.
    """
    try:
        from survey import (simulate_survey, FIDELITY as SURVEY_FIDELITY)
    except Exception:
        return None
    ev = {e.label: e.value for e in simulate_survey(design, "score-survey")}
    if "coverage_rate_km2_h" not in ev:
        return None
    return {
        "coverage_rate_km2_h": ev["coverage_rate_km2_h"],
        "ground_sample_distance_cm": ev["ground_sample_distance_cm"],
        "swath_width_m": ev["swath_width_m"],
        "fidelity": SURVEY_FIDELITY,
    }


def multibody_verdict(design: dict):
    """
    Run the reduced-order ground-stability engine in memory (the SAME module the
    orchestrator uses) and return the tip-over verdict and its goodness. Returns
    None if the engine is not importable or the spec lacks the footprint / CG
    fields, so a design with no ground-stability data simply has no
    ground_stability dimension rather than a faked one.
    """
    try:
        from multibody import simulate_multibody, FIDELITY as MULTIBODY_FIDELITY
    except Exception:
        return None
    ev = {e.label: e.value for e in simulate_multibody(design, "score-multibody")}
    if "ground_stability_goodness" not in ev:
        return None
    return {
        "goodness": float(ev["ground_stability_goodness"]),
        "fidelity": MULTIBODY_FIDELITY,
        "tip_over_slope_deg": round(float(ev["tip_over_slope_deg"]), 2),
        "critical_lateral_speed_ms": round(float(ev["critical_lateral_speed_ms"]), 2),
        "stays_upright": ev.get("stays_upright", 0.0) == 1.0,
    }


def score_design(design: dict, scenarios: List[Scenario] | None = None,
                 targets: Targets | None = None) -> dict:
    """
    Score one design across the scenario set. Returns a dict with the objective
    vector, the scalar fitness, the supporting stats, and the fidelity floor.
    """
    scenarios = scenarios or generate_scenarios()
    targets = targets or Targets()
    drop_zone = np.array(design["drop_zone"], float)

    # --- hover hard-fail (design-level, env-independent) ---------------------
    # The strongest engine that touched lift decides whether this design can fly
    # at all. A design that cannot hover is not a "slightly worse" design, it is
    # not a flying vehicle, so its drop accuracy is irrelevant: fitness is 0.
    hover = hover_verdict(design)

    # --- flight feasibility (design-level, env-independent) ------------------
    fl = {e.label: e.value for e in simulate_flight(design, run_id="score")}
    feasible = fl.get("mission_feasible", 0.0) == 1.0
    endurance_min = float(fl.get("flight_time_min", 0.0)) if feasible else 0.0

    # --- accuracy + robustness across scenarios ------------------------------
    landings = np.array([_fly_scenario(design, sc) for sc in scenarios])
    errors = np.linalg.norm(landings - drop_zone, axis=1)
    mean_error = float(np.mean(errors))
    p95_error = float(np.percentile(errors, 95))
    mean_landing = landings.mean(axis=0)
    scatter = float(np.median(np.linalg.norm(landings - mean_landing, axis=1)))

    hits = float(np.mean(errors <= targets.accuracy_target_m))
    robustness = hits if feasible else 0.0

    # --- normalize each objective to a 0..1 "goodness" -----------------------
    g_robust = robustness
    g_accuracy = 1.0 / (1.0 + mean_error / targets.accuracy_scale_m)
    g_endurance = float(np.clip(endurance_min / targets.endurance_target_min, 0.0, 1.0))
    mass_kg = float(design["mass_kg"])
    g_mass = float(np.clip(float(design["payload_mass_kg"]) / mass_kg, 0.0, 1.0))

    goodness = {"robustness": g_robust, "accuracy": g_accuracy,
                "endurance": g_endurance, "mass": g_mass}

    # --- structural dimension (active once the structural engine is integrated)
    structural = None
    if fidelity_registry.is_integrated("structural"):
        structural = structural_verdict(design)
        if structural is not None:
            goodness["structural"] = structural["goodness"]

    # --- survey dimensions: coverage rate and ground sample distance ----------
    survey = None
    if fidelity_registry.is_integrated("survey"):
        survey = survey_verdict(design)
        if survey is not None:
            cov = survey["coverage_rate_km2_h"]
            gsd = survey["ground_sample_distance_cm"]
            goodness["coverage"] = float(np.clip(
                cov / targets.coverage_target_km2_h, 0.0, 1.0))
            # lower GSD is better, so the target over the value, capped at 1
            goodness["gsd"] = float(np.clip(
                targets.gsd_target_cm / gsd, 0.0, 1.0)) if gsd > 0 else 0.0

    # --- ground-stability dimension (reduced-order multibody tip-over) --------
    multibody = None
    if fidelity_registry.is_integrated("multibody"):
        multibody = multibody_verdict(design)
        if multibody is not None:
            goodness["ground_stability"] = multibody["goodness"]

    # --- fidelity-aware fitness ----------------------------------------------
    # Each dimension's contribution is its weight times its goodness times the
    # fidelity of the engine that produced it. A win on a weakly-modeled
    # dimension counts proportionally less, and a dimension no integrated engine
    # touches contributes nothing at all. Because we normalize by the raw weight
    # sum (not the fidelity-weighted sum), the best achievable fitness is itself
    # capped below 1.0: a design can never look perfect while its dimensions are
    # only reduced-order. That cap is the honesty, made numeric.
    w = targets.weights
    dim_fidelity = {}
    contributions = {}
    moved = []
    for k, g in goodness.items():
        eng = DIMENSION_ENGINE.get(k)
        fid = 1.0 if eng is None else fidelity_registry.fidelity_of(eng)
        dim_fidelity[k] = fid
        wk = w.get(k, 1.0)
        contributions[k] = wk * g * fid
        if wk > 0 and g > 0 and fid > 0:
            moved.append(fid)
    wsum = sum(w.get(k, 1.0) for k in goodness) or 1.0
    fitness = sum(contributions.values()) / wsum

    # Hard-fail: a design that cannot hover scores 0 regardless of everything else.
    if not hover["can_hover"]:
        fitness = 0.0
        moved = []

    # Uncovered failure modes: every engine slot still a stub (no integrated
    # model). Named here so a gap is never silently read as zero risk. As each
    # engine comes off 0.0 it drops out of this list automatically.
    uncovered_dimensions = sorted(
        name for name, e in fidelity_registry.REGISTRY.items()
        if e.status != fidelity_registry.INTEGRATED
    )

    # The hover verdict and any structural verdict now bear on the score, so they
    # are part of the floor: a ranking is never trusted past its weakest engine.
    fidelity_floor = min([AIRDROP_FIDELITY, FLIGHT_FIDELITY, hover["fidelity"]]
                         + ([structural["fidelity"]] if structural else [])
                         + ([survey["fidelity"]] if survey else [])
                         + ([multibody["fidelity"]] if multibody else []))

    # Confidence: the fidelity floor of the dimensions that actually moved the
    # score. None when nothing moved (e.g. a non-hovering design scored 0).
    confidence = min(moved) if moved else None

    twr = hover["thrust_to_weight"]
    result = {
        "fitness": round(fitness, 5),
        "feasible": feasible,
        "can_hover": hover["can_hover"],
        "confidence": confidence,
        "uncovered_dimensions": uncovered_dimensions,
        "hover": {
            "can_hover": hover["can_hover"],
            "source": hover["source"],
            "fidelity": hover["fidelity"],
            "thrust_to_weight": round(twr, 4) if twr is not None else None,
        },
        "mission": targets.mission,
        "objectives": {
            "robustness": round(robustness, 4),
            "mean_error_m": round(mean_error, 3),
            "p95_error_m": round(p95_error, 3),
            "scatter_m": round(scatter, 3),
            "endurance_min": round(endurance_min, 2),
            "mass_kg": round(mass_kg, 3),
            "coverage_rate_km2_h": (round(survey["coverage_rate_km2_h"], 3)
                                    if survey else None),
            "ground_sample_distance_cm": (round(survey["ground_sample_distance_cm"], 3)
                                          if survey else None),
        },
        "goodness": {k: round(v, 4) for k, v in goodness.items()},
        "dim_fidelity": {k: round(v, 3) for k, v in dim_fidelity.items()},
        # per-scenario landing errors, the raw residuals Layer E (conformal.py)
        # turns into a calibrated accuracy interval. Self-calibrated against
        # simulation scatter until real drop data replaces it.
        "residuals": {"landing_error_m": [round(float(e), 4) for e in errors]},
        "n_scenarios": len(scenarios),
        "fidelity_floor": fidelity_floor,
        "honesty": ("ranking valid only to fidelity "
                    f"{fidelity_floor}; hover gated by {hover['source']} "
                    f"(fidelity {hover['fidelity']}); "
                    f"uncovered: {', '.join(uncovered_dimensions) or 'none'}; "
                    "validate survivors at higher fidelity"),
    }
    if structural is not None:
        result["structural"] = structural
    if survey is not None:
        result["survey"] = survey
    if multibody is not None:
        result["multibody"] = multibody
    return result


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE, POOR_VEHICLE
    scs = generate_scenarios(n=64, seed=7)
    for veh in (ACCURATE_VEHICLE, POOR_VEHICLE):
        r = score_design(veh.to_dict(), scs)
        o = r["objectives"]
        print(f"{veh.name:18s} fitness={r['fitness']:.3f} "
              f"robust={o['robustness']:.2f} mean_err={o['mean_error_m']:.1f}m "
              f"p95={o['p95_error_m']:.1f}m endurance={o['endurance_min']:.1f}min "
              f"feasible={r['feasible']} (fidelity floor {r['fidelity_floor']})")
