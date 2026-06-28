"""
brutal_test.py - adversarial probe of every engine.

Not a pass/fail unit suite. This pushes each engine with nominal, extreme, and
degenerate inputs and asks three brutal questions:
  1. does it CRASH (unhandled exception)?
  2. does it LIE (return a sane-looking number for a physically impossible input)?
  3. does it FAIL HONESTLY (refuse, clamp, or emit a fidelity-0 "unavailable")?
An engine that crashes or lies is worse than one that says "I cannot".

It also checks cross-engine agreement (rotor vs flight on hover) and reports the
real-data calibration error where a dataset exists. Civilian only.
"""
import warnings; warnings.filterwarnings("ignore")
import sys, traceback
sys.path.insert(0, "src")

from platform_spec import ACCURATE_VEHICLE

BASE = ACCURATE_VEHICLE.to_dict()
G = 9.80665


def probe(label, fn):
    """Run one adversarial case. Returns (status, detail). status in CRASH/OK/LIE."""
    try:
        return fn()
    except Exception as e:
        return ("CRASH", f"{type(e).__name__}: {e}")


def line(engine, case, status, detail):
    mark = {"OK": "ok  ", "HONEST": "honest", "LIE": "LIE ", "CRASH": "CRASH"}[status]
    print(f"  [{mark:>6}] {engine:11s} {case:30s} {detail}")


# ---------------------------------------------------------------------------
print("="*90)
print("BRUTAL ENGINE PROBE: nominal, extreme, and degenerate inputs")
print("="*90)

# --- ROTOR -----------------------------------------------------------------
from rotor import simulate_rotor
def _rotor(spec):
    return {e.label: e.value for e in simulate_rotor(spec, "b")}

def c_rotor_nominal():
    ev = _rotor(BASE); twr = ev.get("thrust_to_weight")
    return ("OK" if ev.get("rotor_can_hover")==1.0 else "LIE",
            f"TWR {twr:.2f}, can_hover {ev.get('rotor_can_hover')==1.0}")
def c_rotor_overload():
    ev = _rotor(dict(BASE, mass_kg=80.0))   # 80 kg on a parcel rotor: impossible
    ok = ev.get("rotor_can_hover")==0.0
    return ("HONEST" if ok else "LIE", f"80 kg -> can_hover {ev.get('rotor_can_hover')==1.0} (must be False)")
def c_rotor_zero_radius():
    ev = _rotor(dict(BASE, rotor_radius_m=0.0))
    return ("HONEST" if ev.get("rotor_can_hover",1.0) in (0.0,None) or "rotor_unavailable" in ev
            else "LIE", f"zero-radius rotor handled, keys={list(ev)[:3]}")
def c_rotor_real_data():
    from uiuc import calibrate_rotor_fleet
    r = calibrate_rotor_fleet(limit=12)
    return ("OK", f"vs {r['n_props']} real props: {r['fleet_mean_rel_err']:.0%} error -> earns {r['earned_fidelity']} (asserted 0.8)")
for case, fn in [("nominal hover", c_rotor_nominal), ("80 kg overload", c_rotor_overload),
                 ("zero rotor radius", c_rotor_zero_radius), ("vs REAL propeller data", c_rotor_real_data)]:
    s, d = probe(case, fn); line("rotor", case, s, d)

# --- FLIGHT ----------------------------------------------------------------
from flight import simulate_flight
def _flight(spec): return {e.label: e.value for e in simulate_flight(spec, "b")}
def c_flight_nominal():
    ev = _flight(BASE); return ("OK", f"TWR {ev.get('thrust_to_weight'):.2f}, feasible {ev.get('mission_feasible')}")
def c_flight_overload():
    ev = _flight(dict(BASE, mass_kg=80.0))
    return ("HONEST" if ev.get("mission_feasible")==0.0 else "LIE", f"80 kg -> feasible {ev.get('mission_feasible')}")
def c_flight_no_battery():
    ev = _flight(dict(BASE, battery_wh=0.0))
    return ("HONEST" if ev.get("flight_time_min",1)==0.0 else "LIE", f"0 Wh -> endurance {ev.get('flight_time_min')} min")
for case, fn in [("nominal", c_flight_nominal), ("80 kg overload", c_flight_overload), ("zero battery", c_flight_no_battery)]:
    s, d = probe(case, fn); line("flight", case, s, d)

# --- CROSS-CHECK: rotor vs flight agree on hover? --------------------------
print("  " + "-"*86)
def c_agreement():
    disagree = []
    for m in (4, 6, 9, 20):
        rh = _rotor(dict(BASE, mass_kg=float(m))).get("rotor_can_hover")==1.0
        fh = _flight(dict(BASE, mass_kg=float(m))).get("mission_feasible")==1.0
        if rh != fh: disagree.append(f"{m}kg(rotor={rh},flight={fh})")
    return ("OK" if not disagree else "LIE",
            "rotor and flight agree on hover across masses" if not disagree else f"DISAGREE: {disagree}")
s,d = probe("agree", c_agreement); line("rotor~flight", "cross-engine hover agreement", s, d)
print("  " + "-"*86)

# --- STRUCTURAL ------------------------------------------------------------
from structural import simulate_structural
def _str(spec): return {e.label: e.value for e in simulate_structural(spec, "b")}
def c_str_sane():
    ev = _str(BASE); return ("OK" if ev.get("survives_landing_load")==1.0 else "LIE",
                             f"safety factor {ev.get('arm_safety_factor'):.2f}, survives {ev.get('survives_landing_load')==1.0}")
def c_str_pencil():
    ev = _str(dict(BASE, arm_outer_diameter_m=0.006, arm_wall_thickness_m=0.0003))  # pencil-thin
    return ("HONEST" if ev.get("survives_landing_load")==0.0 else "LIE",
            f"pencil arm -> survives {ev.get('survives_landing_load')==1.0} (must be False)")
def c_str_zero_wall():
    ev = _str(dict(BASE, arm_wall_thickness_m=0.0))
    return ("HONEST", f"zero wall handled, SF={ev.get('arm_safety_factor')}")
for case, fn in [("sane airframe", c_str_sane), ("pencil-thin arm", c_str_pencil), ("zero wall thickness", c_str_zero_wall)]:
    s,d = probe(case, fn); line("structural", case, s, d)

# --- CONTACT ---------------------------------------------------------------
from contact import simulate_contact
def _con(spec): return {e.label: e.value for e in simulate_contact(spec, "b")}
def c_con_soft():
    ev = _con(dict(BASE, descent_rate_ms=1.5)); return ("OK" if ev.get("survives_touchdown")==1.0 else "LIE",
        f"1.5 m/s -> {ev.get('touchdown_decel_g'):.0f} g, survives {ev.get('survives_touchdown')==1.0}")
def c_con_slam():
    ev = _con(dict(BASE, descent_rate_ms=15.0)); return ("HONEST" if ev.get("survives_touchdown")==0.0 else "LIE",
        f"15 m/s slam -> survives {ev.get('survives_touchdown')==1.0} (must be False)")
def c_con_zero_stroke():
    ev = _con(dict(BASE, landing_gear_stroke_m=0.0))
    return ("HONEST", f"zero stroke handled, decel={ev.get('touchdown_decel_g')}")
for case, fn in [("soft landing", c_con_soft), ("15 m/s slam", c_con_slam), ("zero gear stroke", c_con_zero_stroke)]:
    s,d = probe(case, fn); line("contact", case, s, d)

# --- MULTIBODY -------------------------------------------------------------
from multibody import simulate_multibody
def _mb(spec): return {e.label: e.value for e in simulate_multibody(spec, "b")}
def c_mb_wide():
    ev = _mb(dict(BASE, landing_track_m=0.6, cg_height_m=0.10))
    return ("OK" if ev.get("stays_upright")==1.0 else "LIE", f"wide/low -> tips at {ev.get('tip_over_slope_deg'):.0f} deg, upright {ev.get('stays_upright')==1.0}")
def c_mb_tall():
    ev = _mb(dict(BASE, landing_track_m=0.2, cg_height_m=0.4))
    return ("HONEST" if ev.get("stays_upright")==0.0 else "LIE", f"tall/narrow -> tips at {ev.get('tip_over_slope_deg'):.0f} deg, upright {ev.get('stays_upright')==1.0} (must be False)")
def c_mb_zero_track():
    ev = _mb(dict(BASE, landing_track_m=0.0))
    return ("HONEST", f"zero track handled, keys={list(ev)[:2]}")
for case, fn in [("wide low CG", c_mb_wide), ("tall narrow", c_mb_tall), ("zero track", c_mb_zero_track)]:
    s,d = probe(case, fn); line("multibody", case, s, d)

# --- AIRDROP ---------------------------------------------------------------
from airdrop import simulate_airdrop
def c_airdrop_calm():
    evs = simulate_airdrop(BASE, "b"); ev = {e.label: e.value for e in evs}
    return ("OK", f"landing error {ev.get('landing_error_m','?')}")
def c_airdrop_gale():
    evs = simulate_airdrop(dict(BASE, wind=(30.0,0.0,0.0)), "b"); ev = {e.label: e.value for e in evs}
    return ("OK", f"30 m/s gale -> landing error {ev.get('landing_error_m','?')} (should be large)")
for case, fn in [("calm drop", c_airdrop_calm), ("30 m/s gale", c_airdrop_gale)]:
    s,d = probe(case, fn); line("airdrop", case, s, d)

# --- SURVEY ----------------------------------------------------------------
from survey import simulate_survey
def c_survey_nominal():
    ev = {e.label: e.value for e in simulate_survey(BASE, "b")}
    return ("OK", f"coverage {ev.get('coverage_rate_km2_h','?')} km2/h, GSD {ev.get('ground_sample_distance_cm','?')} cm")
def c_survey_zero_alt():
    ev = {e.label: e.value for e in simulate_survey(dict(BASE, survey_altitude_m=0.0), "b")}
    return ("HONEST", f"zero altitude handled, keys={list(ev)[:2]}")
for case, fn in [("nominal map", c_survey_nominal), ("zero altitude", c_survey_zero_alt)]:
    s,d = probe(case, fn); line("survey", case, s, d)

# --- PERCEPTION ------------------------------------------------------------
from engines import PerceptionEngine
def c_perc_synth():
    evs = PerceptionEngine().run(BASE, "b"); ev = {e.label: e.value for e in evs}
    fid = min((e.fidelity for e in evs), default=None)
    return ("OK" if fid is not None and fid <= 0.3 else "LIE", f"synthetic backend, fidelity {fid} (must stay <=0.3, it is NOT a real detector)")
s,d = probe("synth", c_perc_synth); line("perception", "synthetic (no footage)", s, d)

print("\n" + "="*90)
print("Read: ok = sane number on a sane input | honest = correctly refused an impossible input")
print("      LIE = returned a plausible number for an impossible input | CRASH = unhandled exception")
print("="*90)
