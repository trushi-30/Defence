"""
contact.py - closed-form landing-impact engine (reduced-order touchdown).

The cheapest honest way to take the landing/contact slot off 0.0. It asks: when
this vehicle touches down at its descent rate, what deceleration does the
airframe see, and does that stay inside the load the structure was built for.

A first-order energy model: the touchdown vertical speed is arrested over the
landing-gear stroke, so the peak deceleration is a = v^2 / (2 * stroke). Turned
into g and compared against landing_load_factor (the same number the structural
engine designs the arms to, so the two engines cannot disagree about the landing
load), it gives a survives-touchdown verdict.

Fidelity 0.5: closed-form, rigid-stroke, single axis. It is the starting point a
real contact-dynamics solver (MuJoCo) upgrades to 0.8 later, and it explicitly
does not replace a real instrumented drop test. Every number carries 0.5.

Civilian only.
"""

from __future__ import annotations

from typing import List

from events import Event

G = 9.80665
FIDELITY = 0.5

# A hard cap independent of the structure: above this, sensitive payload and
# electronics are at risk even if the frame survives.
PAYLOAD_G_LIMIT = 30.0

CAVEATS = [
    "energy model with a rigid constant-force stroke, not a contact solver",
    "single vertical axis, no tip-over, slope, or horizontal skid",
    "no ground compliance, bounce, or gear dynamics",
    "does not replace a real instrumented drop and landing test",
]

REQUIRED_FIELDS = ("descent_rate_ms", "landing_gear_stroke_m",
                   "landing_load_factor", "mass_kg")


def simulate_contact(spec: dict, run_id: str) -> List[Event]:
    """
    Emit the touchdown deceleration and a survives-touchdown verdict at fidelity
    0.5. Emits a single honest fidelity-0.0 event if the spec lacks the landing
    fields this engine needs.
    """
    meta = {"engine_version": "contact-closedform-v0",
            "model": "energy-model landing impact over a rigid gear stroke",
            "not_modeled": CAVEATS}

    missing = [f for f in REQUIRED_FIELDS if f not in spec or spec[f] is None]
    if missing:
        return [Event(run_id=run_id, engine="contact", t=0.0, kind="event",
                      label="contact_unavailable", value=0.0,
                      payload={"missing_fields": missing}, fidelity=0.0,
                      meta={"note": "spec lacks the landing fields this engine needs"})]

    v = float(spec["descent_rate_ms"])
    stroke = float(spec["landing_gear_stroke_m"])
    design_g = float(spec["landing_load_factor"])

    decel = v * v / (2.0 * stroke) if stroke > 0 else float("inf")
    touchdown_g = decel / G
    survives = touchdown_g <= design_g and touchdown_g <= PAYLOAD_G_LIMIT

    def metric(label, value, payload=None):
        return Event(run_id=run_id, engine="contact", t=0.0, kind="metric",
                     label=label, value=round(float(value), 4),
                     payload=payload or {}, fidelity=FIDELITY, meta=meta)

    return [
        metric("impact_velocity_ms", v),
        metric("touchdown_decel_g", touchdown_g,
               payload={"design_load_factor_g": design_g,
                        "payload_g_limit": PAYLOAD_G_LIMIT}),
        Event(run_id=run_id, engine="contact", t=0.0, kind="event",
              label="survives_touchdown", value=1.0 if survives else 0.0,
              payload={"touchdown_g": round(touchdown_g, 2),
                       "design_g": design_g,
                       "reason": "" if survives else
                       "touchdown deceleration exceeds the design landing load"},
              fidelity=FIDELITY, meta=meta),
    ]


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE
    for v in (1.5, 3.0, 5.0):
        d = ACCURATE_VEHICLE.to_dict()
        d["descent_rate_ms"] = v
        ev = {e.label: e.value for e in simulate_contact(d, "demo")}
        print(f"descent {v:.1f} m/s  touchdown {ev['touchdown_decel_g']:.1f} g  "
              f"survives {ev['survives_touchdown']}")
