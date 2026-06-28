"""
optimize.py - the design-test-iterate loop ("makes its own improvements").

This is the closed loop. Start from a base design, define which knobs the
optimizer is allowed to turn (the design space), then evolve a population of
designs: score each one across the whole scenario set, keep the best, mutate
them into the next generation, repeat. The output is a ranked leaderboard of
designs plus the single best one found, each carrying its fidelity floor.

It is config-agnostic on purpose. The DESIGN_SPACE is just a list of knobs with
bounds; swap in different knobs (fixed-wing chord, battery chemistry, nozzle
size) and the same loop optimizes them. Nothing here knows it is a multirotor.

The honesty discipline: the loop optimizes fast at reduced-order fidelity for
breadth, and every result is stamped with that fidelity floor. The intended
workflow is to re-validate the top survivors on the high-fidelity engine slots
(contact, structural, multibody) before trusting them, because an optimizer
will gladly exploit anything a cheap model fails to see.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Dict, List, Tuple

import numpy as np

from score import score_design, Targets
from scenarios import generate_scenarios


# --- the design space: knob -> (low, high). Edit freely; the loop is generic.
DESIGN_SPACE: Dict[str, Tuple[float, float]] = {
    "release_speed": (20.0, 60.0),          # release_vel[0]
    "release_alt": (60.0, 200.0),           # release_pos[2]
    "payload_drag_coeff": (0.18, 1.00),
    "payload_frontal_area_m2": (0.010, 0.080),
    "mass_kg": (3.5, 12.0),                 # all-up mass (>= payload)
    "max_thrust_n": (40.0, 170.0),
    "rotor_disk_area_m2": (0.05, 0.45),
    "battery_wh": (120.0, 520.0),
    # survey knobs: let the optimizer trade coverage against ground sample
    # distance for mapping and inspection missions. Higher altitude widens the
    # swath (more coverage) but coarsens the GSD, so the mission weights decide
    # where the balance lands. Ignored by missions that do not weight coverage.
    "survey_altitude_m": (40.0, 200.0),
    "cruise_speed_ms": (5.0, 25.0),
}


def apply_genome(base: dict, genome: Dict[str, float]) -> dict:
    """Return a new design dict with the genome's knob values written in."""
    d = copy.deepcopy(base)
    rp = list(d["release_pos"])
    rv = list(d["release_vel"])
    for knob, val in genome.items():
        if knob == "release_speed":
            rv[0] = float(val)
        elif knob == "release_alt":
            rp[2] = float(val)
        else:
            d[knob] = float(val)
    d["release_pos"] = tuple(rp)
    d["release_vel"] = tuple(rv)
    # all-up mass can never be below the payload it carries
    d["mass_kg"] = max(float(d["mass_kg"]), float(d["payload_mass_kg"]) + 0.5)
    return d


def random_genome(space, rng) -> Dict[str, float]:
    return {k: float(rng.uniform(lo, hi)) for k, (lo, hi) in space.items()}


def mutate(genome, space, rng, rate=0.3, scale=0.15) -> Dict[str, float]:
    """Gaussian mutation on a fraction of knobs, clipped to bounds."""
    child = dict(genome)
    for k, (lo, hi) in space.items():
        if rng.random() < rate:
            span = hi - lo
            child[k] = float(np.clip(child[k] + rng.normal(0.0, scale * span), lo, hi))
    return child


@dataclass
class Candidate:
    genome: Dict[str, float]
    result: dict
    @property
    def fitness(self) -> float:
        return self.result["fitness"]


def optimize(base: dict, space=None, targets: Targets | None = None,
             n_scenarios=64, population=16, generations=6, elite=4,
             seed=7, verbose=True) -> dict:
    """
    Evolve a population of designs and return the best plus a leaderboard.
    Total scored designs ~= population * generations; scale all three knobs up
    for the "millions of scenarios" regime.
    """
    rng = np.random.default_rng(seed)
    space = space or DESIGN_SPACE
    targets = targets or Targets()
    scenarios = generate_scenarios(n=n_scenarios, seed=seed)

    def evaluate(genome) -> Candidate:
        design = apply_genome(base, genome)
        return Candidate(genome, score_design(design, scenarios, targets))

    pop = [evaluate(random_genome(space, rng)) for _ in range(population)]
    pop.sort(key=lambda c: c.fitness, reverse=True)
    history = [pop[0].fitness]
    if verbose:
        _log_gen(0, pop)

    for gen in range(1, generations):
        survivors = pop[:elite]
        children: List[Candidate] = []
        while len(children) < population - elite:
            parent = survivors[rng.integers(0, len(survivors))]
            children.append(evaluate(mutate(parent.genome, space, rng)))
        pop = survivors + children
        pop.sort(key=lambda c: c.fitness, reverse=True)
        history.append(pop[0].fitness)
        if verbose:
            _log_gen(gen, pop)

    best = pop[0]
    leaderboard = [{
        "rank": i + 1,
        "fitness": c.fitness,
        "objectives": c.result["objectives"],
        "genome": {k: round(v, 3) for k, v in c.genome.items()},
    } for i, c in enumerate(pop[:elite])]

    return {
        "best_design": apply_genome(base, best.genome),
        "best_genome": {k: round(v, 3) for k, v in best.genome.items()},
        "best_result": best.result,
        "fitness_history": [round(h, 5) for h in history],
        "leaderboard": leaderboard,
        "fidelity_floor": best.result["fidelity_floor"],
        "scored_designs": population * generations,
        "scenario_evaluations": population * generations * n_scenarios,
    }


def fitness_band(design: dict, targets: Targets | None = None,
                 n_scenarios: int = 24, seeds=(1, 2, 3, 4, 5)) -> dict:
    """
    Re-score one design across several independent scenario seeds and report the
    spread. A single fitness number printed to five decimals is false precision;
    this is the honest band around it. Returns mean, std, and a low/high range.
    """
    targets = targets or Targets()
    vals = [score_design(design, generate_scenarios(n=n_scenarios, seed=s),
                         targets)["fitness"] for s in seeds]
    arr = np.array(vals, float)
    mean, std = float(arr.mean()), float(arr.std())
    return {"mean": round(mean, 3), "std": round(std, 3),
            "low": round(mean - std, 3), "high": round(mean + std, 3),
            "n_seeds": len(seeds)}


def optimize_multistart(base: dict, space=None, targets: Targets | None = None,
                        restarts: int = 3, seed: int = 7, **kw) -> dict:
    """
    Run the optimizer from several independent starts and judge convergence by
    whether they agree. If the restart bests cluster, the search has likely found
    the ceiling; if they scatter, it is stuck and the reported number is just
    where one search died. Adds restart_bests, an estimated ceiling, a converged
    flag, and a fitness band to the winning run's result.
    """
    targets = targets or Targets()
    runs = []
    for i in range(max(1, restarts)):
        runs.append(optimize(base, space, targets, seed=seed + i * 101,
                             verbose=False, **kw))
    bests = [r["best_result"]["fitness"] for r in runs]
    arr = np.array(bests, float)
    winner = max(runs, key=lambda r: r["best_result"]["fitness"])
    spread = float(arr.max() - arr.min())
    converged = spread < 0.05            # restarts agree on the hill height

    winner["restart_bests"] = [round(b, 3) for b in bests]
    winner["estimated_ceiling"] = round(float(arr.max()), 3)
    winner["restart_spread"] = round(spread, 3)
    winner["converged"] = converged
    winner["fitness_band"] = fitness_band(
        winner["best_design"], targets, n_scenarios=kw.get("n_scenarios", 24))
    winner["convergence_note"] = (
        "restarts agree, likely at the ceiling" if converged else
        f"restarts disagree by {spread:.2f}, the search may be stuck below the ceiling")
    return winner


def _log_gen(gen, pop):
    b = pop[0]
    o = b.result["objectives"]
    print(f"gen {gen:2d}  best fitness {b.fitness:.4f}  "
          f"robust {o['robustness']:.2f}  mean_err {o['mean_error_m']:.1f}m  "
          f"endurance {o['endurance_min']:.1f}min  mass {o['mass_kg']:.1f}kg")


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE

    # We start from the ACCURATE preset, not the POOR one. Since the hover
    # hard-fail landed, the POOR preset (a 9 kg payload the default rotor cannot
    # lift) honestly scores 0 everywhere, so there is nothing for the loop to
    # climb. The ACCURATE preset carries a 3 kg payload the rotor can hover, so
    # the loop has a real, hoverable design space to improve inside.
    print("Starting from the ACCURATE vehicle and letting the loop improve it.\n")
    base = ACCURATE_VEHICLE.to_dict()
    start = score_design(base, generate_scenarios(n=64, seed=7))
    print(f"baseline: fitness {start['fitness']:.4f}  "
          f"robust {start['objectives']['robustness']:.2f}  "
          f"mean_err {start['objectives']['mean_error_m']:.1f}m  "
          f"feasible {start['feasible']}\n")

    out = optimize(base, population=16, generations=6, n_scenarios=64, seed=7)

    print(f"\nscored {out['scored_designs']} designs over "
          f"{out['scenario_evaluations']} scenario evaluations")
    print(f"fitness climbed: {out['fitness_history']}")
    print(f"\nbest design knobs: {out['best_genome']}")
    o = out["best_result"]["objectives"]
    print(f"best objectives: robust {o['robustness']:.2f}  "
          f"mean_err {o['mean_error_m']:.1f}m  p95 {o['p95_error_m']:.1f}m  "
          f"endurance {o['endurance_min']:.1f}min  mass {o['mass_kg']:.1f}kg")
    print(f"\n{out['best_result']['honesty']}")
