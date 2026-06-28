"""
demo.py - the product as you described it: one line in, a checked result out.

Type one line of intent. The platform fills in the rest, stops once only if a
safety-relevant field is still a guess, then runs the whole cycle on its own
(optimize, self-check, stress-test), and hands back a readable report and a
"prototype, for review" package. It never ships production on its own.

Run it interactively:
    python demo.py
or in one shot:
    python demo.py --brief "inspection quad, 6 km round trip, 45 min endurance, carries a 600 g gimbal"

Civilian only. Delivery, agriculture, inspection, mapping, search and rescue.
"""

from __future__ import annotations

import argparse
import sys

import mcp_server as srv


def _rule(title: str) -> None:
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


# Airframe words the rotor-count question literally offers, mapped to a number,
# plus the common larger classes. The question asks "quad, hex, octo", so the
# answer parser had better understand them.
_ROTOR_WORDS = {"tri": 3, "quad": 4, "quadcopter": 4, "hexa": 6, "hex": 6,
                "hexacopter": 6, "octo": 8, "octa": 8, "octocopter": 8,
                "x8": 8, "y6": 6}


def _parse_answer(field: str, raw: str):
    """
    Turn a free-text gate answer into the number the field needs. Understands a
    bare number ('6'), a number inside a sentence ('I'd like 6 rotors'), and for
    the rotor count the airframe words the question itself offered (quad, hex,
    octo). Returns None if nothing usable is in the text, so the default is kept.
    """
    import re
    low = raw.lower()
    if field == "n_rotors":
        for word, n in _ROTOR_WORDS.items():
            if re.search(rf"\b{word}\b", low):
                return float(n)
    m = re.search(r"-?\d+(?:\.\d+)?", low)      # first number anywhere in the text
    if m:
        return float(m.group())
    return None


def _ask_gate_answers(questions) -> dict:
    """The single optional clarification round, asked once. Press Enter to accept
    a default. Free text is understood where it can be ('quad' -> 4, or a number
    embedded in a sentence); anything truly unreadable keeps the default rather
    than poisoning the run."""
    print("\nOne short round before I run (press Enter to accept the default):")
    answers = {}
    for q in questions:
        raw = input(f"  {q['question']}\n    [{q['field']}, default "
                    f"{q['assumed_default']}]: ").strip()
        if not raw:
            continue
        val = _parse_answer(q["field"], raw)
        if val is None:
            print(f"    (could not read a value from '{raw}'; keeping the "
                  f"default {q['assumed_default']})")
        else:
            answers[q["field"]] = val
            print(f"    -> using {q['field']} = {val:g}")
    return answers


def show(result: dict) -> None:
    intake = result["intake"]
    _rule("INTAKE  (the brief, filled in)")
    spec = intake["spec"]
    print(f"stated by you : {', '.join(intake['stated_fields']) or 'nothing explicit'}")
    print(f"payload {spec['payload_mass_kg']} kg | rotors {spec['n_rotors']} | "
          f"mass {spec['mass_kg']} kg | battery {spec['battery_wh']} Wh")
    if intake.get("target_hints"):
        print(f"targets/hints : {intake['target_hints']}")
    print(f"confidence    : {intake['confidence']} "
          f"({len(intake['assumptions'])} fields assumed, all surfaced)")
    for n in intake["notes"]:
        print(f"  note: {n}")

    opt = result["optimization"]
    _rule("AUTONOMOUS MIDDLE  (optimize, then check its own work)")
    band = opt["fitness_band"]
    print(f"fitness        : {band['mean']} (band {band['low']} to {band['high']}, "
          f"ceiling ~{opt['estimated_ceiling']})")
    print(f"restarts       : {opt['restart_bests']}")
    print(f"convergence    : {opt['note']}")
    ver = result["verification"]
    print(f"self-check     : {ver['summary']}")
    for f in ver["findings"]:
        print(f"   [{f['severity']:>28}] {f['check']}")

    rep = result["report"]
    _rule("READABLE RESULT  (every number trust-stamped)")
    print(rep["readiness"])
    iv = rep["calibrated_intervals"].get("landing_accuracy_m")
    if iv:
        print(f"landing accuracy: 90% within {iv['within']} m (self-calibrated)")

    pkg = result["package"]
    _rule("THE PRODUCTION EDGE  (it only ever proposes)")
    print(f">>> {pkg['stamp'].upper()} <<<")
    print("eligible for production: "
          f"{pkg['is_production_eligible']} "
          f"(a named human must still sign off)")
    if pkg["uncovered_critical_modes"]:
        print(f"blocked by: {', '.join(pkg['uncovered_critical_modes'])}")
    print(f"\ncost to clearance (est. total ${pkg['est_total_cost_usd']:,} = "
          f"${pkg['est_integration_cost_usd']:,} engineering + "
          f"${pkg['est_test_cost_usd']:,} testing):")
    for t in pkg["required_physical_tests"]:
        print(f"  - [{t['mode']}] {t['action']}")
        print(f"      ~${t['integration_cost_usd']:,} build + ${t['test_cost_usd']:,} test")
    if result.get("signoff"):
        print(f"\nsign-off: {result['signoff']['stamp']}")


def run(brief: str, preset: str, approver) -> None:
    result = srv.core_run_design(brief, preset=preset, approver=approver)
    if result["stage"] == "spec_gate":
        _rule("SPEC GATE  (stopping once: a safety-relevant field is a guess)")
        print(result["message"])
        answers = _ask_gate_answers(result["questions"])
        result = srv.core_run_design(brief, preset=preset, answers=answers,
                                     approver=approver)
    show(result)


def main() -> None:
    ap = argparse.ArgumentParser(description="drive the drone-dti platform, one line in")
    ap.add_argument("--brief", default=None, help="a plain-language design brief")
    ap.add_argument("--preset", default="parcel",
                    help="starting preset: parcel (light) or ag (heavy)")
    ap.add_argument("--approver", default=None,
                    help="name to attempt a production sign-off with (optional)")
    args = ap.parse_args()

    brief = args.brief
    if brief is None:
        try:
            brief = input("Describe the drone you want to build:\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            brief = ""
    if not brief:
        brief = ("inspection quad, 6 km round trip, 45 minute endurance, "
                 "carries a 600 g camera gimbal")
        print(f"(no brief given, using a default: {brief})")

    run(brief, preset=args.preset, approver=args.approver)


if __name__ == "__main__":
    sys.exit(main())
