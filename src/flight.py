"""
flight.py - reduced-order flight feasibility engine (the "general flight" slot).

A small first-order model: can this airframe even lift and fly the mission?
Momentum theory for hover power, thrust-to-weight for lift, a crude endurance
and top-speed estimate. This is the kind of general capability we would later
hand to a mature open engine (PX4/Gazebo, MuJoCo, Chrono). For now we own a
simple honest version so the orchestration is real, not a mock. Fidelity 0.5.
"""

from __future__ import annotations

import math
import uuid

from events import Event

G = 9.80665
RHO = 1.225
FIDELITY = 0.5

CAVEATS = [
    "momentum-theory hover power, no real rotor aerodynamics",
    "no forward-flight power reduction (translational lift ignored)",
    "no battery voltage sag or temperature derating",
    "point estimate, not a time-stepped flight",
]


def simulate_flight(spec: dict, run_id: str) -> list[Event]:
    """spec is PlatformSpec.to_dict(). Emits flight feasibility metrics."""
    m = float(spec["mass_kg"])
    t_max = float(spec["max_thrust_n"])
    cd = float(spec["drag_coeff"])
    area = float(spec["frontal_area_m2"])
    disk = float(spec["rotor_disk_area_m2"])
    batt = float(spec["battery_wh"])

    weight = m * G
    twr = t_max / weight                      # thrust-to-weight ratio
    can_lift = twr > 1.0

    # hover induced power, momentum theory: P = T^1.5 / sqrt(2 rho A)
    hover_power_w = (weight ** 1.5) / math.sqrt(2.0 * RHO * disk)
    flight_time_min = (batt / hover_power_w) * 60.0 if hover_power_w > 0 else 0.0

    # crude top speed: horizontal thrust available when tilted, balanced by drag
    if can_lift:
        f_avail = math.sqrt(max(t_max ** 2 - weight ** 2, 0.0))
        max_speed = math.sqrt(2.0 * f_avail / (RHO * cd * area)) if f_avail > 0 else 0.0
    else:
        max_speed = 0.0

    mission_ok = can_lift and flight_time_min > 3.0

    meta = {"engine_version": "flight-v0",
            "model": "momentum theory + thrust-to-weight",
            "not_modeled": CAVEATS}

    def metric(label, value, payload=None):
        return Event(run_id=run_id, engine="flight", t=0.0, kind="metric",
                     label=label, value=round(float(value), 4),
                     payload=payload or {}, fidelity=FIDELITY, meta=meta)

    events = [
        metric("thrust_to_weight", twr),
        metric("hover_power_w", hover_power_w),
        metric("flight_time_min", flight_time_min),
        metric("max_speed_ms", max_speed),
        Event(run_id=run_id, engine="flight", t=0.0, kind="event",
              label="mission_feasible", value=1.0 if mission_ok else 0.0,
              payload={"can_lift": can_lift,
                       "reason": "" if mission_ok else
                       ("thrust-to-weight <= 1, cannot take off" if not can_lift
                        else "endurance under 3 min")},
              fidelity=FIDELITY, meta=meta),
    ]
    return events


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE, POOR_VEHICLE
    for p in (ACCURATE_VEHICLE, POOR_VEHICLE):
        evs = simulate_flight(p.to_dict(), run_id=p.name)
        d = {e.label: e.value for e in evs}
        print(f"{p.name:22s} TWR {d['thrust_to_weight']:.2f}  "
              f"endurance {d['flight_time_min']:.1f} min  "
              f"vmax {d['max_speed_ms']:.0f} m/s  feasible {d['mission_feasible']}")
