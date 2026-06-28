"""
scenarios.py - the world the design has to survive.

A design is only as good as the range of conditions it holds up under. This
module generates a distribution of realistic operating scenarios (wind, gusts,
loading tolerance, release execution error, altitude error) so a single design
can be flown through hundreds or millions of them, not just one nominal case.

The scenario set is the "test invention" layer: instead of trusting one happy
path, the platform samples the envelope and asks how often the design still
meets its targets. The optimizer then climbs robustness across this whole set,
which is what stops it from overfitting to one lucky condition.

A scenario is a pure description of the WORLD, never the hardware. It is applied
on top of whatever design is being evaluated, so the same scenario set scores
every candidate fairly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

import numpy as np


@dataclass
class Scenario:
    wind: tuple                      # steady wind vector (m/s)
    payload_mass_factor: float       # multiplicative loading tolerance
    release_vel_jitter: tuple        # execution error on release velocity (m/s)
    release_alt_error: float         # altitude error at release (m)
    label: str = ""
    meta: dict = field(default_factory=dict)


def generate_scenarios(
    n: int = 64,
    seed: int = 7,
    base_wind: tuple = (4.0, 2.0, 0.0),
    wind_sigma: tuple = (2.5, 2.5, 0.5),
    mass_tol: float = 0.05,
    vel_sigma: tuple = (1.5, 1.5, 0.8),
    alt_sigma: float = 2.0,
) -> List[Scenario]:
    """
    Sample n operating scenarios around a nominal wind, with gaussian spread on
    wind, loading, release velocity execution, and release altitude. These are
    the things that actually vary between two real drops of the same hardware.

    The first scenario is always the nominal (zero perturbation) case so every
    design is also scored on its design point, not only on the perturbed cloud.
    """
    rng = np.random.default_rng(seed)
    scenarios: List[Scenario] = [
        Scenario(wind=tuple(base_wind), payload_mass_factor=1.0,
                 release_vel_jitter=(0.0, 0.0, 0.0), release_alt_error=0.0,
                 label="nominal")
    ]
    for i in range(1, n):
        wind = tuple(np.array(base_wind) + rng.normal(0.0, wind_sigma))
        mass_factor = float(max(0.5, 1.0 + rng.normal(0.0, mass_tol)))
        vel_jitter = tuple(rng.normal(0.0, vel_sigma))
        alt_err = float(rng.normal(0.0, alt_sigma))
        scenarios.append(Scenario(
            wind=wind, payload_mass_factor=mass_factor,
            release_vel_jitter=vel_jitter, release_alt_error=alt_err,
            label=f"s{i}",
        ))
    return scenarios


if __name__ == "__main__":
    scs = generate_scenarios(n=6, seed=7)
    for s in scs:
        print(f"{s.label:8s} wind={tuple(round(w,2) for w in s.wind)} "
              f"mass_x={s.payload_mass_factor:.3f} "
              f"alt_err={s.release_alt_error:+.2f}")
