"""
robustness.py - shake a design to find which numbers are fragile.

A design that only looks good at nominal is not good. This module perturbs the
inputs a real build and a real day will vary (build mass, payload, battery state,
motor and prop spread, payload drag) and re-scores, so the platform can tell a
robust winner from one that falls apart the moment reality drifts a few percent.

It is part of the autonomous middle: the optimizer finds candidates, this stress
test shakes them, and the self-check (verify.py) flags any headline number that
only holds at nominal. Wind is already swept inside the scenario set, so here we
shake the design and operating parameters around it.

Civilian only.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional

import numpy as np

from score import score_design, Targets
from scenarios import generate_scenarios


# Each knob and the plus/minus fraction we shake it by. These are build and
# operating tolerances, not design choices: a real airframe lands within a few
# percent of its drawing, a battery is rarely at a full nominal state.
DEFAULT_PERTURBATIONS: Dict[str, float] = {
    "mass_kg": 0.10,                # build mass variation
    "payload_mass_kg": 0.10,        # payload weighed off-nominal
    "battery_wh": 0.10,             # state of health / charge
    "max_thrust_n": 0.10,           # motor and propeller spread
    "payload_drag_coeff": 0.15,     # payload aerodynamics are uncertain
}


@dataclass
class FragilityFinding:
    knob: str
    nominal_fitness: float
    worst_fitness: float
    fitness_drop: float
    fragile: bool


def stress_test(design: dict, targets: Optional[Targets] = None,
                n_scenarios: int = 24, perturbations: Optional[Dict[str, float]] = None,
                seed: int = 7, fragile_rel_drop: float = 0.20) -> dict:
    """
    Re-score `design` with each knob pushed to its worst tolerance corner and
    report how far fitness falls. A knob is flagged fragile if shaking it drops
    fitness by more than `fragile_rel_drop` of the nominal. Returns the nominal
    fitness, a per-knob breakdown sorted worst-first, and the fragile knob list.
    """
    targets = targets or Targets()
    perturbations = perturbations or DEFAULT_PERTURBATIONS
    scs = generate_scenarios(n=n_scenarios, seed=seed)

    nominal = score_design(design, scs, targets)["fitness"]
    findings: List[FragilityFinding] = []
    for knob, frac in perturbations.items():
        if knob not in design:
            continue
        worst = nominal
        for sign in (-1.0, 1.0):
            shaken = copy.deepcopy(design)
            shaken[knob] = float(shaken[knob]) * (1.0 + sign * frac)
            f = score_design(shaken, scs, targets)["fitness"]
            worst = min(worst, f)
        drop = nominal - worst
        is_fragile = drop >= fragile_rel_drop * max(nominal, 1e-9)
        findings.append(FragilityFinding(knob, round(nominal, 5), round(worst, 5),
                                         round(drop, 5), is_fragile))

    findings.sort(key=lambda x: x.fitness_drop, reverse=True)
    fragile = [f.knob for f in findings if f.fragile]
    return {
        "nominal_fitness": round(nominal, 5),
        "findings": [asdict(f) for f in findings],
        "fragile_knobs": fragile,
        "robust": len(fragile) == 0 and nominal > 0.0,
        "summary": ("robust to the tolerances shaken"
                    if (not fragile and nominal > 0.0) else
                    f"fragile under: {', '.join(fragile) or 'design does not fly'}"),
    }


def rank_assumptions(design: dict, assumed_fields, targets: Optional[Targets] = None,
                     n_scenarios: int = 16, frac: float = 0.20,
                     seed: int = 7) -> dict:
    """
    Rank assumed fields by how much they move fitness. For each numeric assumed
    field, push it plus and minus `frac` and record the largest fitness swing.
    Returns the fields sorted by leverage and the smallest set that drives ~80
    percent of the total movement, so guided intake can ask only what matters.
    """
    targets = targets or Targets()
    scs = generate_scenarios(n=n_scenarios, seed=seed)
    nominal = score_design(design, scs, targets)["fitness"]

    rows = []
    for field_name in assumed_fields:
        if field_name not in design:
            continue
        v = design[field_name]
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v == 0:
            continue
        swing = 0.0
        for sign in (-1.0, 1.0):
            shaken = copy.deepcopy(design)
            shaken[field_name] = float(v) * (1.0 + sign * frac)
            f = score_design(shaken, scs, targets)["fitness"]
            swing = max(swing, abs(f - nominal))
        rows.append({"field": field_name, "fitness_swing": round(swing, 5)})

    rows.sort(key=lambda r: r["fitness_swing"], reverse=True)
    total = sum(r["fitness_swing"] for r in rows) or 1.0

    # smallest prefix that accounts for ~80 percent of the total movement
    drivers, acc = [], 0.0
    for r in rows:
        if acc >= 0.80 * total and drivers:
            break
        drivers.append(r["field"])
        acc += r["fitness_swing"]

    return {
        "nominal_fitness": round(nominal, 5),
        "ranked": rows,
        "high_leverage_fields": drivers,
        "note": (f"{len(drivers)} of {len(rows)} assumed fields drive ~80% of the "
                 "fitness movement; confirm these first"),
    }


def sobol_sensitivity(design: dict, fields, targets: Optional[Targets] = None,
                      n_scenarios: int = 12, frac: float = 0.20,
                      n_base: int = 8, seed: int = 7) -> dict:
    """
    Variance-based global sensitivity (Sobol indices, via SALib) over the given
    fields. Where rank_assumptions does a fast one-at-a-time screen (local, cheap,
    misses interactions), this varies every field together across its tolerance
    box and attributes the variance of fitness to each field and its interactions.

    Returns, per field, the first-order index S1 (how much of the fitness variance
    that field explains on its own) and the total index ST (its share including
    interactions with the others). ST > S1 means the field matters mostly through
    interactions, which the one-at-a-time screen cannot see. This is the precise
    method, and it is expensive: SALib draws n_base * (2D + 2) designs and scores
    each, so it is for offline robustness analysis, not the interactive intake.

    Honesty note: the indices are sensitivities of the reduced-order fitness, so
    they inherit its fidelity floor; they say what moves the estimate, not what
    moves the real aircraft.
    """
    from SALib.sample import sobol as sobol_sample
    from SALib.analyze import sobol as sobol_analyze

    targets = targets or Targets()
    scs = generate_scenarios(n=n_scenarios, seed=seed)

    names, bounds = [], []
    for f in fields:
        v = design.get(f)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v == 0:
            continue
        names.append(f)
        bounds.append([float(v) * (1.0 - frac), float(v) * (1.0 + frac)])
    if len(names) < 2:
        # Sobol needs at least two varying inputs to attribute variance between
        # them; with fewer, the local screen is the honest tool, so say so.
        return {"method": "sobol", "ranked": [], "high_leverage_fields": [],
                "note": "need at least two non-zero numeric fields for Sobol; "
                        "use rank_assumptions for a single-field screen"}

    problem = {"num_vars": len(names), "names": names, "bounds": bounds}
    # seed the (scrambled) Sobol sampler so the indices are reproducible; without
    # it SALib draws a fresh scramble each call and small-sample estimates wobble.
    X = sobol_sample.sample(problem, int(n_base), seed=seed)
    Y = np.empty(X.shape[0], float)
    for i, row in enumerate(X):
        shaken = copy.deepcopy(design)
        for name, val in zip(names, row):
            shaken[name] = float(val)
        Y[i] = score_design(shaken, scs, targets)["fitness"]

    Si = sobol_analyze.analyze(problem, Y, seed=seed, print_to_console=False)
    rows = [{"field": n,
             "S1": round(float(s1), 5),
             "ST": round(float(st), 5)}
            for n, s1, st in zip(names, Si["S1"], Si["ST"])]
    rows.sort(key=lambda r: r["ST"], reverse=True)
    # fields that carry a meaningful share of the total variance
    high = [r["field"] for r in rows if r["ST"] >= 0.10]
    return {
        "method": "sobol",
        "n_designs_scored": int(X.shape[0]),
        "ranked": rows,
        "high_leverage_fields": high or [rows[0]["field"]],
        "note": (f"Sobol total-order indices over {len(names)} fields from "
                 f"{X.shape[0]} scored designs; ST above S1 means interaction "
                 "effects the one-at-a-time screen would miss"),
    }


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE
    out = stress_test(ACCURATE_VEHICLE.to_dict())
    print(f"nominal fitness {out['nominal_fitness']}  -> {out['summary']}")
    for f in out["findings"]:
        print(f"  {f['knob']:20s} worst {f['worst_fitness']:.3f}  "
              f"drop {f['fitness_drop']:.3f}  fragile {f['fragile']}")
