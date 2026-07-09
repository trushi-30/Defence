"""
user_journey.py - the product end to end, narrated, as a founder would live it.

Runs the REAL platform (no mock-ups) and prints the journey: a non-technical
founder describes a drone, the platform fills the rest, asks once where it must,
designs and tests it through every engine, generates the frame, hands back an
honest readiness report and a factory package that refuses to overclaim, then
earns trust from one real measurement. Civilian only.
"""
import warnings; warnings.filterwarnings("ignore")
import sys, textwrap; sys.path.insert(0, "src")
import mcp_server as s
from geometry import frame_layout

def rule(): print("\n" + "─" * 74)
def you(t): print("\n  \033[1mFOUNDER\033[0m  " + t)
def bot(t):
    print("  \033[36mPLATFORM\033[0m")
    for line in textwrap.wrap(t, 68): print("           " + line)
def moment(t): print("\n  \033[33m◆ collaboration\033[0m  " + t)
def kv(k, v): print(f"           {k:<26} {v}")

print("="*74)
print("  DRONE-DTI  ·  user journey  ·  medical-delivery drone")
print("="*74)

# 1. INTENT --------------------------------------------------------------------
brief = "I want a drone to deliver medical supplies, about 2 kg, to remote clinics, fast and reliable"
you(f'"{brief}"')

# 2. INTAKE + SPEC GATE (ask once) --------------------------------------------
gate = s.core_spec_gate(brief)
bot("I read that as a delivery mission carrying 2 kg. I can fill in 40+ "
    "engineering fields from defaults, but a couple are safety-relevant and you "
    "didn't state them. I'll ask once, then run end to end.")
if gate["needs_clarification"]:
    moment("the platform stops exactly once and asks only what matters:")
    for q in gate["questions"]:
        print(f"             - {q['question']}  (default {q['assumed_default']})")
    you("Make it a quad. Keep the rest at your sensible defaults.")
answers = {"n_rotors": 4}

# 3. GUIDED INTAKE (confirm the high-leverage few) ----------------------------
gi = s.core_guided_intake(brief, top_n=3)
bot(f"Confidence in my reading of your brief is {gi['confidence']}. Of the "
    "fields I guessed, these move the result most, worth confirming first:")
for q in gi["questions"][:3]:
    kv(q["field"], f"now {q['current_default']}  (moves fitness ~{q['fitness_swing']})")

# 4. AUTONOMOUS MIDDLE: design + self-check -----------------------------------
bot("Proceeding. Evolving a population of designs against a delivery objective, "
    "then stress-testing and self-checking the winner before I show it.")
res = s.core_run_design(brief, preset="parcel", answers=answers,
                        generations=4, population=10, n_scenarios=16)
rep, pkg = res["report"], res["package"]
opt = res["optimization"]
rule()
print("  \033[1mAUTONOMOUS RESULT\033[0m")
kv("fitness", f"{opt['fitness_band']['mean']}  (band {opt['fitness_band']['low']}–{opt['fitness_band']['high']})")
kv("convergence", opt["note"])
kv("self-check", res["verification"]["summary"])

# 5. WHAT THE ENGINES SAID -----------------------------------------------------
rule()
print("  \033[1mEVERY ENGINE'S VERDICT  (number : trust)\033[0m")
for name, e in rep["engines"].items():
    kv(name, f"fidelity {e['min_fidelity']}")
kv("can hover?", rep["can_hover"])
ci = rep["calibrated_intervals"].get("landing_accuracy_m", {})
if ci: kv("landing accuracy", f"within {ci['within']} m, {int(ci['coverage']*100)}% of the time (self-calibrated)")

# 6. GENERATED FRAME (precise geometry) ---------------------------------------
lay = frame_layout(rep["spec"])
rule()
print("  \033[1mGENERATED FRAME  (parametric, fidelity 0.4)\033[0m")
kv("layout", lay["layout"])
kv("arm radius", f"{lay['arm_radius_m']} m  (solved from prop clearance)")
kv("footprint", f"{lay['footprint_m']['width']} m tip-to-tip")
kv("prop clearance", f"{'clears' if lay['clearance']['passes_prop_clearance'] else 'FAILS'} (edge gap {lay['clearance']['disk_edge_gap_m']} m)")
a = lay["assembly_3d"]
kv("landing gear", f"track {a['landing_gear']['track_m']} m, drop {a['landing_gear']['drop_m']} m")

# 7. THE HONEST VERDICT (it will tell you no) ---------------------------------
rule()
print("  \033[1mFACTORY PACKAGE\033[0m")
bot(f"Stamp: {pkg['stamp'].upper()}. It can hover and the design is coherent, but "
    "I will not call it production-ready. Here is exactly what stands between you "
    "and a drone you can trust:")
kv("production-eligible", pkg["is_production_eligible"])
kv("bill of materials", f"{len(pkg['bill_of_materials'])} line items")
print("           physical tests still required:")
for t in pkg["required_physical_tests"][:4]:
    print(f"             - [{t['mode']}] ${t['integration_cost_usd']+t['test_cost_usd']:,}")
kv("total to clearance", f"${pkg['est_total_cost_usd']:,}")

# 8. THE FLYWHEEL: earn trust from one real measurement -----------------------
moment("the founder runs the cheapest test on the list: a bench thrust sweep.")
you("I put my chosen propeller on a thrust stand. Here's the real curve.")
from uiuc import calibrate_rotor_fleet
cal = calibrate_rotor_fleet(limit=30)
bot("Validated against real propeller measurements. I'm updating the rotor "
    f"engine's trust from an ASSUMED 0.8 to a MEASURED {cal['earned_fidelity']} "
    f"({cal['fleet_mean_rel_err']:.0%} error over {cal['n_props']} props). I would "
    "rather tell you the honest number than the flattering one, that is the "
    "whole point.")
rule()
bot("That is the loop: every real test you run permanently raises what I can "
    "vouch for, and shrinks the physical testing left. Today this is an honest "
    "prototype with a clear path to production, not a rubber stamp.")
print("="*74)
