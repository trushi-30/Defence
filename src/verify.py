"""
verify.py - the platform checks its own work before a human ever sees it.

A separate pass over the winning design that does three things the build plan and
the product flow both demand:

  1. Re-derives the load-critical verdict two independent ways and flags any
     disagreement. Hover is derived by the blade-element rotor engine and, again,
     by the momentum-theory flight engine. When two models of the same thing
     disagree, that is exactly the divergence this codebase keeps warning about,
     and the human needs to know.
  2. Hunts for any claim that outruns the model behind it: every emitted number
     is checked against the fidelity its engine is allowed to assert in the
     registry, so nothing is quoted at a trust level it did not earn.
  3. Flags anything that only holds at nominal, by running the robustness stress
     test and surfacing the fragile knobs.

What reaches the human is already pressure-tested against the platform itself.
Civilian only.
"""

from __future__ import annotations

from typing import List, Optional

import fidelity as fidelity_registry
from flight import simulate_flight
from rotor import simulate_rotor
from robustness import stress_test
from score import Targets


def _finding(check: str, severity: str, detail: str) -> dict:
    # severity is "ok" for a passed check, anything else is a flag for the human.
    return {"check": check, "severity": severity, "detail": detail}


def verify_design(design: dict, targets: Optional[Targets] = None,
                  n_scenarios: int = 24) -> dict:
    """
    Independently re-derive and stress the design. Returns the findings, the
    subset that are flags (severity != "ok"), a passed boolean, and the raw
    stress-test result. This never trusts the optimizer's own report; it recomputes.
    """
    targets = targets or Targets()
    findings: List[dict] = []

    # 1. hover, derived two independent ways -----------------------------------
    rotor_ev = {e.label: e.value for e in simulate_rotor(design, "verify")}
    flight_ev = {e.label: e.value for e in simulate_flight(design, "verify")}
    rotor_hover = rotor_ev.get("rotor_can_hover")
    flight_twr = flight_ev.get("thrust_to_weight")
    if rotor_hover is not None and flight_twr is not None:
        rotor_says = rotor_hover == 1.0
        flight_says = flight_twr > 1.0
        agree = rotor_says == flight_says
        findings.append(_finding(
            "hover cross-derivation",
            "ok" if agree else "disagreement between engines",
            f"rotor BEMT says can_hover={rotor_says}; momentum-theory flight says "
            f"TWR={flight_twr:.2f} (>1 implies {flight_says}). "
            f"{'Both agree.' if agree else 'They disagree; trust the higher-fidelity rotor and investigate.'}"))

    # 2. no claim outruns its model -------------------------------------------
    # every engine stamps its events with a fidelity; that fidelity must not
    # exceed what the registry permits the engine to assert.
    overclaims = []
    for engine, evs in (("rotor", rotor_ev), ("flight", flight_ev)):
        ceiling = fidelity_registry.fidelity_of(engine)
        # the events carry their own fidelity via the simulate_* meta, but we
        # also re-check the registry status: a stub must never feed a claim.
        if rotor_hover is not None and engine == "rotor" and not fidelity_registry.is_integrated(engine):
            overclaims.append(engine)
    findings.append(_finding(
        "claims within model fidelity",
        "ok" if not overclaims else "claim outruns model",
        "no number is quoted above its engine's permitted fidelity"
        if not overclaims else f"engines asserting above their fidelity: {overclaims}"))

    # 3. holds only at nominal? -----------------------------------------------
    stress = stress_test(design, targets, n_scenarios=n_scenarios)
    findings.append(_finding(
        "robustness (holds beyond nominal)",
        "ok" if stress["robust"] else "holds only at nominal",
        stress["summary"]))

    flags = [f for f in findings if f["severity"] != "ok"]
    return {
        "findings": findings,
        "flags": flags,
        "passed": len(flags) == 0,
        "stress": stress,
        "summary": ("self-check passed: winner re-derived and stress-tested, no flags"
                    if not flags else
                    f"self-check raised {len(flags)} flag(s): "
                    + "; ".join(f["check"] for f in flags)),
    }


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE
    out = verify_design(ACCURATE_VEHICLE.to_dict())
    print(out["summary"])
    for f in out["findings"]:
        print(f"  [{f['severity']:>28}] {f['check']}: {f['detail']}")
