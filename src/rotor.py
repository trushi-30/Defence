"""
rotor.py - blade-element rotor engine (the first real, validated MDO solver).

This is the first engine that is not our own toy physics. It wraps CCBlade, the
open-source blade-element-momentum (BEMT) rotor solver from NREL's WISDEM, and
asks it a concrete question for a multirotor: at what rpm does one rotor make
enough thrust to hover the vehicle, how much power does that take, and how much
thrust is on tap at the rpm ceiling (the thrust-to-weight margin).

It reads the rotor blade-geometry fields on the VehicleSpec (n_rotors, n_blades,
rotor_radius_m, blade_chord_m, twist, a simple airfoil polar, max_rotor_rpm).
The momentum-theory flight engine ignores those and uses rotor_disk_area_m2; this
engine uses the actual blade. So the two engines answer the same hover question
at different fidelity, and the platform can show the gap between them.

Fidelity 0.8: a real, peer-used open engine, sanity checked, but not validated
against this exact small-rotor low-Reynolds regime, and run with a crude analytic
airfoil polar unless real polar data is supplied. The caveats are explicit below.

Sign convention note: CCBlade is a wind-turbine code. It reports thrust and power
in the turbine (energy-extracting) sense, so a thrust-producing propeller comes
back NEGATIVE. This engine negates T and P to report propeller-positive thrust
(N) and power-consumed (W). That flip is the one thing to keep an eye on.
"""

from __future__ import annotations

import math
from typing import List, Optional, Tuple

from events import Event

G = 9.80665
RHO = 1.225
MU = 1.81e-5
FIDELITY = 0.8

# Hover is the singular case for steady BEMT (zero axial inflow). CCBlade is run
# at a small axial velocity to stay numerically well posed; this is one reason
# the engine is 0.8 and not 1.0 for a true hover.
HOVER_AXIAL_MS = 2.0

CAVEATS = [
    "blade-element-momentum theory, steady, no unsteady or dynamic inflow",
    "hover approximated at a small axial inflow, not true zero-inflow hover",
    "crude analytic airfoil polar (cl slope + cd0) unless real polar supplied",
    "no rotor-to-rotor interaction, no ground effect, no compressibility",
    "not validated in the small-rotor low-Reynolds regime CCBlade was not built for",
]

REQUIRED_FIELDS = (
    "n_rotors", "n_blades", "rotor_radius_m", "rotor_hub_radius_m",
    "blade_chord_m", "max_rotor_rpm", "mass_kg",
)


def _build_rotor(spec: dict):
    """Construct a CCBlade rotor from the spec's blade-geometry fields."""
    import numpy as np
    from wisdem.ccblade.ccblade import CCBlade, CCAirfoil

    Rtip = float(spec["rotor_radius_m"])
    Rhub = float(spec["rotor_hub_radius_m"])
    B = int(spec["n_blades"])
    chord_val = float(spec["blade_chord_m"])
    twist_root = float(spec.get("blade_twist_root_deg", 22.0))
    twist_tip = float(spec.get("blade_twist_tip_deg", 8.0))
    cl_slope = float(spec.get("blade_cl_slope", 5.65))   # per radian
    cd0 = float(spec.get("blade_cd0", 0.02))

    # A simple, explicit analytic airfoil polar. Linear lift up to stall-ish
    # clipping, quadratic drag bucket. Real polar data (from XFOIL or a wind
    # tunnel) would slot in here and raise the trustworthy fidelity.
    alpha = np.linspace(-30.0, 30.0, 61)
    cl = np.clip(cl_slope * np.radians(alpha), -1.2, 1.2)
    cd = cd0 + 0.02 * np.radians(alpha) ** 2
    Re = np.array([1e5])
    af = CCAirfoil(alpha, Re, cl[:, None], cd[:, None])

    n = 12
    r = np.linspace(Rhub + 0.005, Rtip - 0.005, n)

    # Real measured blade geometry, when supplied, replaces the constant-chord /
    # linear-twist guess. `blade_geometry` carries the manufacturer's chord and
    # twist distributions (r/R, c/R, beta in degrees, e.g. from the UIUC DB); we
    # interpolate them onto the radial stations. This is what lets the engine be
    # checked against the exact propeller a bench measured, instead of a generic
    # blade. Absent it, the default guess below is used and the engine says so.
    geom = spec.get("blade_geometry")
    if geom and geom.get("r_over_R"):
        gr = np.asarray(geom["r_over_R"], float)
        chord = np.interp(r / Rtip, gr, np.asarray(geom["c_over_R"], float)) * Rtip
        theta = np.interp(r / Rtip, gr, np.asarray(geom["beta_deg"], float))
    else:
        chord = np.full(n, chord_val)
        theta = np.linspace(twist_root, twist_tip, n)

    rotor = CCBlade(
        r, chord, theta, [af] * n, Rhub, Rtip, B,
        rho=RHO, mu=MU, precone=0.0, tilt=0.0, yaw=0.0,
        shearExp=0.0, hubHt=10.0, nSector=1,
        tiploss=True, hubloss=True, wakerotation=True, usecd=True,
    )
    return rotor


def _thrust_power_at_rpm(rotor, rpm: float,
                         axial_ms: float = HOVER_AXIAL_MS) -> Tuple[float, float]:
    """
    Per-rotor (thrust_N, power_W), propeller-positive (CCBlade sign flipped).

    axial_ms is the freestream the rotor is evaluated at. The default approximates
    hover at a small axial inflow (numerically well posed). A bench STATIC-thrust
    measurement is taken at zero freestream, so calibration against static data
    passes a near-zero axial_ms instead, which is the honest matching condition.
    """
    out, _ = rotor.evaluate([axial_ms], [rpm], [0.0], coefficients=False)
    thrust = -float(out["T"][0])     # flip turbine sign to propeller-positive
    power = -float(out["P"][0])      # flip: power consumed by the propeller
    return thrust, power


def _solve_hover_rpm(rotor, n_rotors: int, weight_n: float,
                     rpm_max: float) -> Optional[Tuple[float, float]]:
    """
    Find the rpm at which all rotors together exactly carry the weight.
    Returns (hover_rpm, total_hover_power_w) or None if the rotor cannot reach
    the weight at or below rpm_max.
    """
    rpms = [r for r in _linspace(rpm_max * 0.1, rpm_max, 18)]
    prev_rpm = None
    prev_total_t = None
    for rpm in rpms:
        t_one, _ = _thrust_power_at_rpm(rotor, rpm)
        total_t = n_rotors * t_one
        if total_t >= weight_n:
            if prev_rpm is None:
                hover_rpm = rpm
            else:
                # linear interpolation between the bracketing rpms
                frac = (weight_n - prev_total_t) / (total_t - prev_total_t)
                hover_rpm = prev_rpm + frac * (rpm - prev_rpm)
            _, p_one = _thrust_power_at_rpm(rotor, hover_rpm)
            return hover_rpm, n_rotors * p_one
        prev_rpm, prev_total_t = rpm, total_t
    return None


def _linspace(lo: float, hi: float, n: int):
    if n <= 1:
        return [hi]
    step = (hi - lo) / (n - 1)
    return [lo + i * step for i in range(n)]


def simulate_rotor(spec: dict, run_id: str) -> List[Event]:
    """
    Run the BEMT rotor engine. Emits hover_rpm, hover_power_w, endurance, and a
    thrust-to-weight margin at the rpm ceiling, plus a rotor_can_hover event.
    If CCBlade is not importable, emits a single honest fidelity-0.0 event rather
    than faking a number.
    """
    meta = {"engine_version": "rotor-ccblade-v0",
            "model": "CCBlade BEMT (NREL WISDEM)",
            "not_modeled": CAVEATS}

    try:
        rotor = _build_rotor(spec)
    except Exception as e:
        return [Event(run_id=run_id, engine="rotor", t=0.0, kind="event",
                      label="rotor_unavailable", value=0.0,
                      payload={"error": str(e)}, fidelity=0.0,
                      meta={"note": "CCBlade/WISDEM not importable this build"})]

    n_rotors = int(spec["n_rotors"])
    mass = float(spec["mass_kg"])
    weight = mass * G
    rpm_max = float(spec["max_rotor_rpm"])
    batt = float(spec.get("battery_wh", 0.0))

    def metric(label, value, payload=None):
        return Event(run_id=run_id, engine="rotor", t=0.0, kind="metric",
                     label=label, value=round(float(value), 4),
                     payload=payload or {}, fidelity=FIDELITY, meta=meta)

    # thrust available at the rpm ceiling, and the thrust-to-weight margin
    t_one_max, p_one_max = _thrust_power_at_rpm(rotor, rpm_max)
    total_thrust_max = n_rotors * t_one_max
    twr = total_thrust_max / weight if weight > 0 else 0.0

    events = [
        metric("max_thrust_total_n", total_thrust_max),
        metric("thrust_to_weight", twr),
    ]

    hover = _solve_hover_rpm(rotor, n_rotors, weight, rpm_max)
    if hover is not None:
        hover_rpm, hover_power_w = hover
        endurance_min = (batt / hover_power_w) * 60.0 if hover_power_w > 0 else 0.0
        events += [
            metric("hover_rpm", hover_rpm),
            metric("hover_power_w", hover_power_w),
            metric("flight_time_min", endurance_min),
        ]
        can_hover = True
        reason = ""
    else:
        can_hover = False
        reason = "rotor cannot carry the weight at or below the rpm ceiling"

    events.append(Event(
        run_id=run_id, engine="rotor", t=0.0, kind="event",
        label="rotor_can_hover", value=1.0 if can_hover else 0.0,
        payload={"reason": reason, "rpm_ceiling": rpm_max},
        fidelity=FIDELITY, meta=meta))
    return events


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE, POOR_VEHICLE
    for p in (ACCURATE_VEHICLE, POOR_VEHICLE):
        evs = simulate_rotor(p.to_dict(), run_id=p.name)
        d = {e.label: e.value for e in evs}
        print(f"{p.name:22s} "
              f"TWR {d.get('thrust_to_weight', 0):.2f}  "
              f"hover_rpm {d.get('hover_rpm', float('nan')):.0f}  "
              f"hover_power {d.get('hover_power_w', float('nan')):.0f} W  "
              f"endurance {d.get('flight_time_min', float('nan')):.1f} min  "
              f"can_hover {d.get('rotor_can_hover')}")
