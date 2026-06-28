"""
multibody.py - reduced-order ground-stability engine (static tip-over + slope).

The cheapest honest way to take the multibody / ground-handling slot off 0.0. It
asks the question a real multibody solver answers expensively: when this vehicle
sits on its landing footprint, how steep a slope can it hold before the centre of
mass passes over a support edge and it tips, and how fast a sideways touchdown
can it take before the same thing happens dynamically.

Two closed-form criteria, both first order:

  static slope:   the vehicle tips when the ground tilt reaches
                  theta_static = atan( (track/2) / cg_height ). A wide footprint
                  and a low centre of mass buy slope; a tall narrow drone tips
                  early. Compared against REQUIRED_SLOPE_DEG (a civilian
                  unprepared-landing-zone assumption) for a survives verdict.

  dynamic skid:   a lateral touchdown speed adds an overturning impulse. By an
                  energy argument the vehicle just tips when the horizontal
                  kinetic energy equals the work to lift the CG over the pivot
                  edge, giving a critical speed
                  v_crit = sqrt( 2 g (hypot(track/2, h) - h) ). Compared against
                  an assumed lateral touchdown residual.

Fidelity 0.5: rigid body, flat support polygon reduced to a single track width,
no gear compliance, no terramechanics, no sinkage on soft ground. It is the
starting point a real Project Chrono multibody + terramechanics solve upgrades to
0.8 later, and it explicitly does not replace a real ground-handling test on the
intended terrain. Every number carries 0.5.

This complements contact.py, which models the vertical touchdown deceleration and
says in its own caveats that it does not cover tip-over, slope, or skid. This
engine is exactly that missing axis.

Civilian only.
"""

from __future__ import annotations

import math
from typing import List

from events import Event

G = 9.80665
FIDELITY = 0.5

# The slope a civilian drone should hold on an unprepared landing zone (a field
# edge, a verge, a clearing) without tipping. Below this the design is fragile on
# anything but a prepared pad. A planning assumption, not a regulation.
REQUIRED_SLOPE_DEG = 10.0

# The slope-holding angle that earns a full mark on the ground-stability
# dimension. A drone stable to a 30 degree tilt is excellent for civilian use.
GOOD_SLOPE_DEG = 30.0

# Assumed lateral speed still present at touchdown after the autopilot has
# arrested descent: a modest control and crosswind residual. Stated, not derived
# from the wind field, which this reduced-order model does not propagate.
LATERAL_TOUCHDOWN_MS = 1.0

CAVEATS = [
    "rigid body, footprint reduced to one track width, no gear compliance",
    "static slope plus an energy-based skid criterion, not a contact solver",
    "no terramechanics: assumes firm ground, no sinkage, slip, or soft soil",
    "lateral touchdown speed is an assumed residual, not propagated from wind",
    "upgrade to a Project Chrono multibody + terramechanics solve raises this to 0.8 (build plan)",
    "does not replace a real ground-handling test on the intended terrain",
]

REQUIRED_FIELDS = ("landing_track_m", "cg_height_m", "mass_kg")


def simulate_multibody(spec: dict, run_id: str) -> List[Event]:
    """
    Emit the static tip-over slope, the critical lateral touchdown speed, and a
    stays-upright verdict at fidelity 0.5. Emits a single honest fidelity-0.0
    event if the spec lacks the footprint and centre-of-mass fields this engine
    needs.
    """
    meta = {"engine_version": "multibody-staticstability-v0",
            "model": "static tip-over slope plus energy-based skid criterion",
            "not_modeled": CAVEATS}

    missing = [f for f in REQUIRED_FIELDS
               if f not in spec or spec[f] is None or spec[f] <= 0]
    if missing:
        return [Event(run_id=run_id, engine="multibody", t=0.0, kind="event",
                      label="multibody_unavailable", value=0.0,
                      payload={"missing_fields": missing}, fidelity=0.0,
                      meta={"note": "spec lacks the footprint / CG fields this "
                                    "engine needs"})]

    track = float(spec["landing_track_m"])
    h = float(spec["cg_height_m"])
    half = track / 2.0

    # static slope the support polygon holds before the CG crosses the edge.
    tip_over_deg = math.degrees(math.atan2(half, h))

    # energy to lift the CG from rest over the tipping pivot, turned into the
    # lateral touchdown speed that would just do it.
    cg_rise = math.hypot(half, h) - h
    v_crit = math.sqrt(2.0 * G * cg_rise) if cg_rise > 0 else 0.0

    holds_slope = tip_over_deg >= REQUIRED_SLOPE_DEG
    survives_skid = LATERAL_TOUCHDOWN_MS <= v_crit
    stays_upright = holds_slope and survives_skid

    # goodness for the scored ground-stability dimension: how much slope margin
    # the design holds, capped at a full mark at GOOD_SLOPE_DEG.
    goodness = max(0.0, min(1.0, tip_over_deg / GOOD_SLOPE_DEG))

    def metric(label, value, payload=None):
        return Event(run_id=run_id, engine="multibody", t=0.0, kind="metric",
                     label=label, value=round(float(value), 4),
                     payload=payload or {}, fidelity=FIDELITY, meta=meta)

    reason = ""
    if not holds_slope:
        reason = (f"tips at {tip_over_deg:.1f} deg, below the "
                  f"{REQUIRED_SLOPE_DEG:.0f} deg landing-slope requirement "
                  "(footprint too narrow or CG too high)")
    elif not survives_skid:
        reason = (f"tips on a {LATERAL_TOUCHDOWN_MS:.1f} m/s lateral touchdown "
                  f"(critical speed {v_crit:.1f} m/s)")

    return [
        metric("tip_over_slope_deg", tip_over_deg,
               payload={"required_slope_deg": REQUIRED_SLOPE_DEG,
                        "good_slope_deg": GOOD_SLOPE_DEG}),
        metric("critical_lateral_speed_ms", v_crit,
               payload={"assumed_touchdown_lateral_ms": LATERAL_TOUCHDOWN_MS}),
        metric("ground_stability_goodness", goodness),
        Event(run_id=run_id, engine="multibody", t=0.0, kind="event",
              label="stays_upright", value=1.0 if stays_upright else 0.0,
              payload={"tip_over_slope_deg": round(tip_over_deg, 2),
                       "critical_lateral_speed_ms": round(v_crit, 2),
                       "reason": reason},
              fidelity=FIDELITY, meta=meta),
    ]


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE
    base = ACCURATE_VEHICLE.to_dict()
    for track, h in ((0.5, 0.12), (0.35, 0.20), (0.25, 0.30)):
        d = dict(base, landing_track_m=track, cg_height_m=h)
        ev = {e.label: e.value for e in simulate_multibody(d, "demo")}
        print(f"track {track:.2f} m  cg {h:.2f} m  tips at "
              f"{ev['tip_over_slope_deg']:.1f} deg  upright {ev['stays_upright']}")
