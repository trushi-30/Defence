"""
structural.py - closed-form airframe load survival (the first dangerous engine).

This is the first engine that models a failure mode that actually kills hardware
rather than one that merely degrades a mission. It asks a concrete, civilian
question: does the airframe survive the loads of normal flight and of landing,
or do the arms bend past yield and break.

It models one representative arm/boom as a hollow round tube cantilever, built
in at the hub and carrying its rotor at the tip. Two load cases:

  1. Flight: the arm carries the worst-case thrust its rotor can make. The tip
     load is the per-rotor share of the vehicle's maximum thrust, applied as a
     transverse force, so the root sees a bending moment M = F * arm_length.
  2. Landing: a touchdown deceleration of `landing_load_factor` times gravity is
     reacted through the arms (no dedicated landing gear is modelled), so each
     arm sees a per-arm share of that impact force as a tip load.

For a hollow round tube the section modulus is Z = pi/32 * (Do^4 - Di^4) / Do,
the peak bending stress is sigma = M / Z, and the safety factor against the
material yield is SF = yield / sigma. A design survives a case when its safety
factor clears 1.0; the score rewards margin up to TARGET_SAFETY_FACTOR.

Fidelity 0.5: a first-order closed-form check, not FEA. It is honest about what
it ignores (see CAVEATS) and is the starting point the build plan upgrades to a
real FEA solve (fidelity 0.8) once that engine lands. Every number it emits
carries fidelity 0.5.

Civilian only. This protects delivery, agriculture, inspection, mapping, and
search-and-rescue airframes from breaking; it has no other purpose.
"""

from __future__ import annotations

import math
from typing import List

from events import Event

G = 9.80665
FIDELITY = 0.5

# The safety-factor margin a design must reach to score full marks on structure.
# Clearing 1.0 means it does not break; clearing this means it has real margin.
TARGET_SAFETY_FACTOR = 2.0

CAVEATS = [
    "closed-form hollow-tube cantilever, not FEA: no stress concentrations",
    "no joints, fasteners, clamps, or hub fittings (often the real failure site)",
    "static loads only, no fatigue, no vibration, no resonance",
    "arm assumed isotropic by yield; real carbon layup is anisotropic",
    "landing load reacted through the arms, dedicated landing gear not modelled",
    "arm mass is not folded back into all-up mass_kg",
]

REQUIRED_FIELDS = (
    "arm_length_m", "arm_outer_diameter_m", "arm_wall_thickness_m",
    "material_yield_mpa", "max_thrust_n", "n_rotors", "mass_kg",
)


def _section_modulus(outer_d: float, wall: float) -> float:
    """Section modulus Z (m^3) of a hollow round tube, or 0 for bad geometry."""
    inner_d = outer_d - 2.0 * wall
    if inner_d <= 0.0 or outer_d <= 0.0:
        return 0.0
    return math.pi / 32.0 * (outer_d ** 4 - inner_d ** 4) / outer_d


def _bending_stress(force_n: float, arm_len_m: float, z_m3: float) -> float:
    """Peak bending stress (Pa) at the root of a tip-loaded cantilever."""
    if z_m3 <= 0.0:
        return float("inf")
    moment = force_n * arm_len_m            # M = F * L
    return moment / z_m3                    # sigma = M / Z


def simulate_structural(spec: dict, run_id: str) -> List[Event]:
    """
    Run the closed-form structural engine. Emits the arm safety factor under
    flight thrust, a survives-landing-load verdict, and the supporting stresses,
    all at fidelity 0.5. Emits a single honest fidelity-0.0 event if the spec is
    missing the geometry this engine needs, rather than faking a number.
    """
    meta = {"engine_version": "structural-closedform-v0",
            "model": "hollow-tube cantilever, bending under thrust + landing load",
            "not_modeled": CAVEATS}

    missing = [f for f in REQUIRED_FIELDS if f not in spec or spec[f] is None]
    if missing:
        return [Event(run_id=run_id, engine="structural", t=0.0, kind="event",
                      label="structural_unavailable", value=0.0,
                      payload={"missing_fields": missing}, fidelity=0.0,
                      meta={"note": "spec lacks the arm geometry this engine needs"})]

    arm_len = float(spec["arm_length_m"])
    outer_d = float(spec["arm_outer_diameter_m"])
    wall = float(spec["arm_wall_thickness_m"])
    yield_pa = float(spec["material_yield_mpa"]) * 1.0e6
    max_thrust = float(spec["max_thrust_n"])
    n_rotors = int(spec["n_rotors"])
    mass = float(spec["mass_kg"])
    load_factor = float(spec.get("landing_load_factor", 3.0))

    z = _section_modulus(outer_d, wall)

    def metric(label, value, payload=None):
        return Event(run_id=run_id, engine="structural", t=0.0, kind="metric",
                     label=label, value=round(float(value), 4),
                     payload=payload or {}, fidelity=FIDELITY, meta=meta)

    # --- flight load case: worst-case per-rotor thrust at the arm tip ---------
    thrust_per_arm = max_thrust / n_rotors if n_rotors > 0 else max_thrust
    flight_stress = _bending_stress(thrust_per_arm, arm_len, z)
    arm_sf = yield_pa / flight_stress if flight_stress > 0 else float("inf")

    # --- landing load case: impact force reacted through the arms -------------
    landing_force_total = load_factor * mass * G
    landing_force_per_arm = landing_force_total / n_rotors if n_rotors > 0 else landing_force_total
    landing_stress = _bending_stress(landing_force_per_arm, arm_len, z)
    landing_sf = yield_pa / landing_stress if landing_stress > 0 else float("inf")
    survives_landing = landing_sf >= 1.0

    # cap the reported safety factors so an infinite/huge value stays readable
    def _cap(x):
        return min(x, 999.0)

    events = [
        metric("arm_safety_factor", _cap(arm_sf),
               payload={"load_case": "flight", "thrust_per_arm_n": round(thrust_per_arm, 2),
                        "bending_stress_mpa": round(flight_stress / 1e6, 2)}),
        metric("arm_bending_stress_mpa", flight_stress / 1e6),
        metric("landing_safety_factor", _cap(landing_sf),
               payload={"load_case": "landing", "force_per_arm_n": round(landing_force_per_arm, 2),
                        "bending_stress_mpa": round(landing_stress / 1e6, 2)}),
        metric("section_modulus_m3", z),
        Event(run_id=run_id, engine="structural", t=0.0, kind="event",
              label="survives_landing_load", value=1.0 if survives_landing else 0.0,
              payload={"landing_safety_factor": round(_cap(landing_sf), 3),
                       "load_factor_g": load_factor},
              fidelity=FIDELITY, meta=meta),
    ]
    return events


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE, POOR_VEHICLE
    for p in (ACCURATE_VEHICLE, POOR_VEHICLE):
        evs = {e.label: e.value for e in
               simulate_structural(p.to_dict(), run_id=p.name)}
        print(f"{p.name:22s} "
              f"arm_SF {evs.get('arm_safety_factor', float('nan')):.2f}  "
              f"flight_stress {evs.get('arm_bending_stress_mpa', float('nan')):.1f} MPa  "
              f"landing_SF {evs.get('landing_safety_factor', float('nan')):.2f}  "
              f"survives_landing {evs.get('survives_landing_load')}")
