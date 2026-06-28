"""
uiuc.py - read the UIUC propeller database into real thrust curves.

The manifest's discipline: a dataset only raises an engine's fidelity if it
matches the configuration being scored. This module is the honest bridge for the
rotor engine. It reads a UIUC static-thrust file (RPM, thrust coefficient CT,
power coefficient CP), converts the coefficients to physical thrust and power
using the propeller diameter, and hands the result to the calibration path so the
rotor engine can be checked against real bench measurements.

It deliberately does NOT auto-raise fidelity. The default blade geometry is not
the measured propeller, so the comparison will usually show a real error, which
is exactly the point: calibrate, do not just download. Matching the blade
geometry to the measured prop, then submitting through the evidence ladder with a
named person, is what earns a higher number.

Data: UIUC Propeller Database (M. Selig et al.), free for research. Not
redistributed here; fetched into data/ by the setup script. Civilian use.
"""

from __future__ import annotations

import os
import re
from typing import Dict, List, Optional

RHO = 1.225  # kg/m^3, sea level, matches the rotor engine


def diameter_m_from_name(path: str) -> Optional[float]:
    """Parse the propeller diameter (inches -> metres) from a UIUC filename."""
    base = os.path.basename(path)
    m = re.search(r"_(\d+(?:\.\d+)?)x", base)        # e.g. apcsf_8x6_static_...
    if not m:
        return None
    return float(m.group(1)) * 0.0254


def load_static(path: str, diameter_m: Optional[float] = None) -> Dict:
    """
    Read a UIUC static-thrust file into physical thrust and power curves.

    Returns {rpm: [...], thrust_n: [...], power_w: [...], diameter_m, source}.
    Static thrust uses T = CT * rho * n^2 * D^4 and P = CP * rho * n^3 * D^5,
    with n in rev/s. Rows with missing or non-positive coefficients are skipped.
    """
    diameter_m = diameter_m or diameter_m_from_name(path)
    if not diameter_m:
        raise ValueError(f"cannot determine propeller diameter for {path!r}")

    rpms: List[float] = []
    thrust: List[float] = []
    power: List[float] = []
    with open(path) as f:
        for line in f:
            parts = line.split()
            if len(parts) != 3:
                continue
            try:
                rpm, ct, cp = (float(parts[0]), float(parts[1]), float(parts[2]))
            except ValueError:
                continue                      # header row "RPM CT CP"
            if rpm <= 0 or ct <= 0:
                continue
            n = rpm / 60.0
            thrust.append(ct * RHO * n ** 2 * diameter_m ** 4)
            power.append(cp * RHO * n ** 3 * diameter_m ** 5)
            rpms.append(rpm)

    return {"rpm": rpms, "thrust_n": thrust, "power_w": power,
            "diameter_m": diameter_m, "source": os.path.basename(path),
            "n_points": len(rpms)}


# A bench static-thrust measurement is at zero freestream; evaluate the engine
# at a near-zero axial inflow to match that condition (see rotor._thrust_power).
STATIC_AXIAL_MS = 0.1


def load_geometry(path: str) -> Dict:
    """
    Read a UIUC blade-geometry file (r/R, c/R, beta in degrees) into arrays the
    rotor engine can interpolate onto its radial stations. This is the measured
    chord and twist distribution of the real propeller.
    """
    r_over_R: List[float] = []
    c_over_R: List[float] = []
    beta_deg: List[float] = []
    with open(path) as f:
        for line in f:
            parts = line.split()
            if len(parts) != 3:
                continue
            try:
                rr, cR, beta = float(parts[0]), float(parts[1]), float(parts[2])
            except ValueError:
                continue                      # header row "r/R c/R beta"
            r_over_R.append(rr)
            c_over_R.append(cR)
            beta_deg.append(beta)
    return {"r_over_R": r_over_R, "c_over_R": c_over_R, "beta_deg": beta_deg,
            "source": os.path.basename(path), "n_points": len(r_over_R)}


def find_geometry_for(static_path: str) -> Optional[str]:
    """
    Find the blade-geometry file that matches a static-thrust file, by shared
    propeller name (e.g. apce_10x5_static_*.txt -> apce_10x5_geom.txt). Returns
    None if there is no matching geometry, so the caller never silently pairs a
    thrust curve with the wrong blade.
    """
    base = os.path.basename(static_path)
    m = re.match(r"(.+?)_static", base)
    if not m:
        return None
    geom = os.path.join(os.path.dirname(static_path), m.group(1) + "_geom.txt")
    return geom if os.path.exists(geom) else None


def calibrate_rotor_geometry_matched(static_path: str,
                                     approver: Optional[str] = None,
                                     apply: bool = False) -> dict:
    """
    The honest version of the rotor calibration: load the propeller's MEASURED
    blade geometry, build the engine for that exact blade, evaluate at the static
    (zero-freestream) condition, and compare to the measured static-thrust curve.
    Because the geometry now matches the measured prop, whatever error remains is
    a real statement about the engine (its airfoil polar, its BEMT assumptions),
    so the fidelity it earns is honest. Raising it through the evidence ladder
    (approver + apply) is therefore legitimate here, unlike the default-geometry
    path which must not raise fidelity.
    """
    from rotor import _build_rotor, _thrust_power_at_rpm
    import calibrate

    geom_path = find_geometry_for(static_path)
    if geom_path is None:
        raise ValueError(f"no matching geometry file for {os.path.basename(static_path)}")

    data = load_static(static_path)
    geom = load_geometry(geom_path)
    if data["n_points"] == 0 or geom["n_points"] == 0:
        raise ValueError(f"empty static or geometry data for {static_path!r}")

    spec = {
        "rotor_radius_m": data["diameter_m"] / 2.0,
        "rotor_hub_radius_m": 0.15 * data["diameter_m"] / 2.0,
        "n_blades": 2,
        "blade_geometry": geom,
        **_DEFAULT_BLADE,
    }
    rotor = _build_rotor(spec)
    predicted = [_thrust_power_at_rpm(rotor, rpm, axial_ms=STATIC_AXIAL_MS)[0]
                 for rpm in data["rpm"]]

    result = calibrate.calibrate_engine("rotor", predicted, data["thrust_n"],
                                        dataset=geom["source"], current_fidelity=0.8)
    out = {
        "prop": re.match(r"(.+?)_static", os.path.basename(static_path)).group(1),
        "diameter_m": round(data["diameter_m"], 4),
        "n_points": data["n_points"],
        "mean_rel_err": round(result.mean_rel_err, 4),
        "proposed_fidelity": result.proposed_fidelity,
        "geometry_matched": True,
        "applied": False,
    }
    if approver and apply:
        from evidence import submit_evidence
        ev = submit_evidence("rotor", predicted, data["thrust_n"],
                             dataset=geom["source"], source="UIUC propeller DB",
                             approver=approver)
        out["applied"] = True
        out["evidence"] = ev
    return out


def calibrate_rotor_fleet(static_glob: str = (
        "data/uiuc_propellers/UIUC-propDB/volume-1/data/*static*.txt"),
        limit: Optional[int] = None) -> dict:
    """
    Calibrate the rotor engine against EVERY propeller that has both a static
    curve and a matching geometry file, and aggregate. One prop could be a fluke;
    the fleet error is the honest, regime-wide statement about the engine. Returns
    the per-prop errors, the fleet mean error, and the fidelity that earns, with
    nothing applied (re-baselining the registry is a human, logged decision).
    """
    import glob
    import calibrate

    paths = sorted(p for p in glob.glob(static_glob) if find_geometry_for(p))
    if limit:
        paths = paths[:limit]
    rows = []
    for p in paths:
        try:
            r = calibrate_rotor_geometry_matched(p)
            rows.append({"prop": r["prop"], "n_points": r["n_points"],
                         "mean_rel_err": r["mean_rel_err"]})
        except Exception as e:  # one bad file must not sink the fleet
            rows.append({"prop": os.path.basename(p), "error": str(e)})

    errs = [r["mean_rel_err"] for r in rows if "mean_rel_err" in r]
    fleet_err = float(sum(errs) / len(errs)) if errs else float("inf")
    return {
        "n_props": len(errs),
        "fleet_mean_rel_err": round(fleet_err, 4),
        "earned_fidelity": calibrate.fidelity_from_error(fleet_err),
        "per_prop": rows,
        "note": ("rotor engine validated against real APC static-thrust data with "
                 "matched blade geometry at the static (zero-freestream) condition; "
                 "this is the earned regime-wide fidelity, not a hand-set label"),
    }


def calibrate_rotor_against_uiuc(path: str, diameter_m: Optional[float] = None,
                                 approver: Optional[str] = None,
                                 apply: bool = False) -> dict:
    """
    Compare the rotor engine's predicted static thrust to a UIUC measured curve
    and run it through the calibration path. By default it does NOT apply the
    result: the engine's default blade geometry is not the measured propeller, so
    applying would be dishonest. Pass a named approver and apply=True only once
    the blade geometry has been matched to the measured prop.
    """
    from rotor import _build_rotor, _thrust_power_at_rpm
    import calibrate

    data = load_static(path, diameter_m)
    if data["n_points"] == 0:
        raise ValueError(f"no usable rows in {path!r}")

    # build the rotor engine for a single blade of this diameter (default chord
    # and twist: this is the geometry mismatch the result will honestly reflect)
    spec = {
        "rotor_radius_m": data["diameter_m"] / 2.0,
        "rotor_hub_radius_m": 0.1 * data["diameter_m"] / 2.0,
        "n_blades": 2,
    }
    rotor = _build_rotor({**_DEFAULT_BLADE, **spec})
    predicted = [_thrust_power_at_rpm(rotor, rpm)[0] for rpm in data["rpm"]]

    if approver and apply:
        result = calibrate.calibrate_engine("rotor", predicted, data["thrust_n"],
                                            dataset=data["source"])
        from evidence import submit_evidence
        out = submit_evidence("rotor", predicted, data["thrust_n"],
                              dataset=data["source"], source="UIUC propeller DB",
                              approver=approver)
        out["geometry_matched"] = False
        return out

    result = calibrate.calibrate_engine("rotor", predicted, data["thrust_n"],
                                        dataset=data["source"], current_fidelity=0.8)
    return {
        "source": data["source"],
        "diameter_m": round(data["diameter_m"], 4),
        "n_points": data["n_points"],
        "mean_rel_err": round(result.mean_rel_err, 4),
        "proposed_fidelity": result.proposed_fidelity,
        "applied": False,
        "note": ("compared against the engine's DEFAULT blade geometry, not this "
                 "exact prop, so the error is expected; match the blade geometry "
                 "and submit through the evidence ladder to earn a higher number"),
    }


# A minimal default blade so _build_rotor has the fields it needs.
_DEFAULT_BLADE = {
    "n_blades": 2, "blade_chord_m": 0.025, "blade_twist_root_deg": 22.0,
    "blade_twist_tip_deg": 8.0, "blade_cl_slope": 5.65, "blade_cd0": 0.02,
}


if __name__ == "__main__":
    import glob
    files = sorted(glob.glob(
        "data/uiuc_propellers/UIUC-propDB/volume-1/data/apcsf_*static*.txt"))
    if not files:
        print("UIUC data not found; run the setup script to fetch it")
    else:
        d = load_static(files[0])
        print(f"{d['source']}: {d['n_points']} points, D={d['diameter_m']:.3f} m, "
              f"thrust {min(d['thrust_n']):.1f} to {max(d['thrust_n']):.1f} N")
        cal = calibrate_rotor_against_uiuc(files[0])
        print(f"rotor vs UIUC: mean rel err {cal['mean_rel_err']:.0%}  "
              f"-> proposed fidelity {cal['proposed_fidelity']} (not applied)")
