"""
units.py - the units guard.

Every number in this platform is in canonical SI, stated once here so no engine
has to guess. The single most common way a physics pipeline gives a confident
wrong answer is a silent unit error (grams for kilograms, centimetres for metres,
degrees for radians). This module makes the convention explicit and gives a cheap
sanity check that catches the obvious cases before an engine ever runs.

The guard is deliberately not a full validation framework. It checks that the
fields are present, finite, the right sign, and inside physically sane ranges for
a small civilian drone, and it returns a list of human readable problems. Engines
and the orchestrator can call check_spec early and refuse to run on nonsense, so a
bad input fails loudly here instead of producing a plausible looking number later.
"""

from __future__ import annotations

import math
from typing import List

# Canonical units for every field the platform reads. Stated once, trusted
# everywhere. If a value does not arrive in these units, convert before ingest.
CANONICAL_UNITS = {
    "mass_kg": "kilogram",
    "max_thrust_n": "newton",
    "drag_coeff": "dimensionless",
    "frontal_area_m2": "square metre",
    "rotor_disk_area_m2": "square metre",
    "battery_wh": "watt hour",
    "payload_mass_kg": "kilogram",
    "payload_drag_coeff": "dimensionless",
    "payload_frontal_area_m2": "square metre",
    "release_pos": "metre (x, y, altitude)",
    "release_vel": "metre per second (vx, vy, vz)",
    "wind": "metre per second (wx, wy, wz)",
    "drop_zone": "metre (x, y)",
    "target_swath_m": "metre",
    "arm_length_m": "metre",
    "arm_outer_diameter_m": "metre",
    "arm_wall_thickness_m": "metre",
    "material_yield_mpa": "megapascal",
    "landing_load_factor": "dimensionless (multiples of g)",
    "cruise_speed_ms": "metre per second",
    "survey_altitude_m": "metre",
    "camera_focal_length_mm": "millimetre",
    "camera_sensor_width_mm": "millimetre",
    "camera_image_width_px": "pixel",
    "survey_sidelap": "dimensionless fraction",
    "mission_range_km": "kilometre",
    "descent_rate_ms": "metre per second",
    "landing_gear_stroke_m": "metre",
    "landing_track_m": "metre",
    "cg_height_m": "metre",
}

# Physically sane ranges for a small civilian drone. Outside these, the most
# likely explanation is a unit mistake, not a real design. Min, max inclusive.
SANE_RANGES = {
    "mass_kg": (0.1, 100.0),
    "max_thrust_n": (1.0, 5000.0),
    "drag_coeff": (0.01, 2.0),
    "frontal_area_m2": (1e-4, 5.0),
    "rotor_disk_area_m2": (1e-3, 10.0),
    "n_rotors": (1, 64),
    "n_blades": (1, 12),
    "rotor_radius_m": (0.02, 3.0),
    "rotor_hub_radius_m": (0.001, 1.0),
    "blade_chord_m": (0.002, 0.5),
    "max_rotor_rpm": (100.0, 100000.0),
    "battery_wh": (5.0, 5000.0),
    "payload_mass_kg": (0.0, 100.0),
    "payload_drag_coeff": (0.01, 2.0),
    "payload_frontal_area_m2": (1e-5, 5.0),
    "target_swath_m": (0.0, 1000.0),
    "arm_length_m": (0.02, 5.0),
    "arm_outer_diameter_m": (0.002, 0.5),
    "arm_wall_thickness_m": (1e-4, 0.1),
    "material_yield_mpa": (5.0, 2000.0),
    "landing_load_factor": (0.5, 20.0),
    "cruise_speed_ms": (1.0, 80.0),
    "survey_altitude_m": (5.0, 1000.0),
    "camera_focal_length_mm": (1.0, 200.0),
    "camera_sensor_width_mm": (1.0, 100.0),
    "camera_image_width_px": (320.0, 20000.0),
    "survey_sidelap": (0.0, 0.95),
    "mission_range_km": (0.0, 1000.0),
    "descent_rate_ms": (0.1, 20.0),
    "landing_gear_stroke_m": (0.005, 1.0),
    "landing_track_m": (0.05, 5.0),
    "cg_height_m": (0.01, 2.0),
}

# Vector fields and the exact length they must have.
VECTOR_LENGTHS = {
    "release_pos": 3,
    "release_vel": 3,
    "wind": 3,
    "drop_zone": 2,
}


def _finite(x) -> bool:
    try:
        return math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def check_spec(spec: dict, strict: bool = False) -> List[str]:
    """
    Check a design spec (a dict, or anything with .to_dict()) against the
    canonical units and sane ranges. Returns a list of problem strings, empty
    if the spec looks physically reasonable. Only fields that are present are
    checked, so partial specs are fine; missing fields are not invented here.

    With strict=True, raises ValueError if any problem is found. Otherwise the
    caller decides what to do with the returned list.
    """
    if hasattr(spec, "to_dict"):
        spec = spec.to_dict()
    problems: List[str] = []

    for key, (lo, hi) in SANE_RANGES.items():
        if key not in spec or spec[key] is None:
            continue
        v = spec[key]
        if not _finite(v):
            problems.append(f"{key} is not a finite number: {v!r}")
            continue
        v = float(v)
        if v < lo or v > hi:
            problems.append(
                f"{key}={v:g} is outside the sane range [{lo:g}, {hi:g}] "
                f"({CANONICAL_UNITS.get(key, '?')}); likely a unit error"
            )

    for key, length in VECTOR_LENGTHS.items():
        if key not in spec or spec[key] is None:
            continue
        vec = spec[key]
        try:
            n = len(vec)
        except TypeError:
            problems.append(f"{key} should be a length-{length} vector, got {vec!r}")
            continue
        if n != length:
            problems.append(f"{key} should have {length} components, has {n}")
        elif not all(_finite(c) for c in vec):
            problems.append(f"{key} has a non-finite component: {vec!r}")

    # Cross-field physical sanity: payload cannot exceed all-up mass.
    if _finite(spec.get("payload_mass_kg")) and _finite(spec.get("mass_kg")):
        if float(spec["payload_mass_kg"]) > float(spec["mass_kg"]):
            problems.append(
                f"payload_mass_kg={spec['payload_mass_kg']:g} exceeds all-up "
                f"mass_kg={spec['mass_kg']:g}; payload cannot be heavier than the vehicle"
            )

    if strict and problems:
        raise ValueError("spec failed units guard:\n  - " + "\n  - ".join(problems))
    return problems


def is_sane(spec: dict) -> bool:
    """True if the spec passes the units guard with no problems."""
    return not check_spec(spec)


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE

    good = ACCURATE_VEHICLE.to_dict()
    print("ACCURATE_VEHICLE problems:", check_spec(good) or "none")

    # a classic unit mistake: mass entered in grams instead of kilograms
    bad = dict(good)
    bad["mass_kg"] = 3000.0          # 3 kg typed as 3000 g
    bad["payload_mass_kg"] = 1500.0
    print("grams-as-kg problems:")
    for p in check_spec(bad):
        print("  -", p)
