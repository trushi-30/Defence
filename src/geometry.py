"""
geometry.py - parametric frame layout generated from the validated parameters.

The engines decide the numbers (rotor radius, arm count, tube size); this turns
those numbers into an actual frame: where each arm points, where each rotor disk
sits, whether the disks clear each other and the hub, and the overall footprint.
It is deterministic geometry, not a guess, so within its scope it is exact.

Its scope is deliberately small and stated. Fidelity 0.4: a 2D parametric layout
only. It does NOT produce a STEP solid, fasteners, wiring, weight distribution,
tolerances, aeroelastic effects, or manufacturability checks. It is the honest
first rung of the factory/CAD step, the thing a real parametric CAD kernel
(CadQuery, build123d) upgrades later. Every clearance number it reports is true
for the idealized layout, not for a toleranced physical build.

Civilian only, like the rest of the platform.
"""

from __future__ import annotations

import math
from typing import Dict

FIDELITY = 0.4

# How much daylight to require between adjacent rotor disks, as a fraction of one
# rotor radius. Real multirotors keep a margin so the wakes do not fully overlap
# and the props never clip under flex; 12 percent is a conservative civilian rule.
PROP_CLEARANCE_FRAC = 0.12


def frame_layout(spec: Dict) -> Dict:
    """
    Generate the radial frame layout for a multirotor from its parameters.

    The arm length is SOLVED, not assumed: the rotors are placed just far enough
    out that adjacent disks keep the required clearance. For n rotors evenly
    spaced on a circle of motor-radius R, the center-to-center spacing between
    neighbours is 2*R*sin(pi/n), so the smallest R that clears is
    R = r_prop*(1+clearance) / sin(pi/n). That is the tightest honest frame.
    """
    n = int(spec.get("n_rotors", 4))
    r_prop = float(spec.get("rotor_radius_m", 0.165))
    hub_r = float(spec.get("rotor_hub_radius_m", 0.0)) or 0.06
    arm_od = float(spec.get("arm_outer_diameter_m", 0.025))

    if n < 2:
        return {"error": "need at least 2 rotors for a frame", "fidelity": FIDELITY}

    required_spacing = 2.0 * r_prop * (1.0 + PROP_CLEARANCE_FRAC)
    # tightest motor-radius that keeps adjacent disks clear
    arm_radius = required_spacing / (2.0 * math.sin(math.pi / n))
    # never let the disk overlap the hub either
    arm_radius = max(arm_radius, hub_r + r_prop * (1.0 + PROP_CLEARANCE_FRAC))

    actual_spacing = 2.0 * arm_radius * math.sin(math.pi / n)
    clearance_margin = actual_spacing - 2.0 * r_prop      # gap between disk edges

    arms, disks = [], []
    for i in range(n):
        ang = (2.0 * math.pi / n) * i + math.pi / 4.0     # 45 deg offset, X-config
        x, y = arm_radius * math.cos(ang), arm_radius * math.sin(ang)
        arms.append({"index": i + 1, "angle_deg": round(math.degrees(ang) % 360, 1),
                     "length_m": round(arm_radius, 4),
                     "x_m": round(x, 4), "y_m": round(y, 4)})
        disks.append({"index": i + 1, "x_m": round(x, 4), "y_m": round(y, 4),
                      "radius_m": round(r_prop, 4)})

    footprint = 2.0 * (arm_radius + r_prop)               # tip-to-tip across

    # --- 3D assembly: size the real bodies from the parameters ---------------
    # Center plate scaled to take the arm roots; motors sit a little above it so
    # the props clear the body.
    plate_r = round(hub_r + arm_od, 4)
    plate_t = round(max(0.006, arm_od * 0.5), 4)
    motor_h = round(max(0.03, r_prop * 0.18), 4)          # motor-can height
    motor_r = round(max(0.012, arm_od * 0.7), 4)
    prop_z = round(plate_t + motor_h, 4)                  # prop plane above plate

    # Payload bay hangs under the hub; size it from payload mass at a packed
    # density (~600 kg/m^3 is a fair civilian-cargo assumption, stated not hidden).
    payload = float(spec.get("payload_mass_kg", 0.0))
    pay_side = round((payload / 600.0) ** (1 / 3), 4) if payload > 0 else 0.0
    # Battery sits on the plate; LiPo packs run ~250 Wh per litre.
    batt_wh = float(spec.get("battery_wh", 0.0))
    batt_vol = batt_wh / 250.0 / 1000.0 if batt_wh > 0 else 0.0   # m^3
    batt_side = round(batt_vol ** (1 / 3), 4) if batt_vol > 0 else 0.0

    # Landing gear: four legs out to the landing track, dropping to the CG-set
    # ground clearance (both are real spec fields the multibody engine uses).
    track = float(spec.get("landing_track_m", 0.0)) or round(footprint * 0.6, 4)
    gear_h = float(spec.get("cg_height_m", 0.0)) or 0.12
    legs = []
    for i in range(min(n, 4)):
        ang = (math.pi / 2.0) * i + math.pi / 4.0
        legs.append({"x_top_m": round(plate_r * math.cos(ang), 4),
                     "y_top_m": round(plate_r * math.sin(ang), 4),
                     "x_foot_m": round((track / 2.0) * math.cos(ang), 4),
                     "y_foot_m": round((track / 2.0) * math.sin(ang), 4),
                     "drop_m": round(gear_h, 4)})

    return {
        "layout": f"{n}-rotor radial (X-config)",
        "fidelity": FIDELITY,
        "arm_radius_m": round(arm_radius, 4),
        "arm_outer_diameter_m": arm_od,
        "hub_radius_m": round(hub_r, 4),
        "arms": arms,
        "prop_disks": disks,
        "clearance": {
            "required_center_spacing_m": round(required_spacing, 4),
            "actual_center_spacing_m": round(actual_spacing, 4),
            "disk_edge_gap_m": round(clearance_margin, 4),
            "passes_prop_clearance": clearance_margin >= 0.0,
        },
        "footprint_m": {"width": round(footprint, 4), "height": round(footprint, 4)},
        "assembly_3d": {
            "center_plate": {"radius_m": plate_r, "thickness_m": plate_t},
            "motor": {"radius_m": motor_r, "height_m": motor_h},
            "prop_plane_z_m": prop_z,
            "payload_bay": {"side_m": pay_side, "mass_kg": payload,
                            "density_kgm3": 600},
            "battery": {"side_m": batt_side, "wh": batt_wh, "wh_per_litre": 250},
            "landing_gear": {"track_m": round(track, 4), "drop_m": round(gear_h, 4),
                             "legs": legs},
        },
        "honesty": ("parametric layout at fidelity 0.4: real solved geometry and "
                    "clearances, but no STEP solid, fasteners, wiring, exact mass "
                    "distribution, tolerances, or manufacturability. Component "
                    "boxes are sized from stated density assumptions, not CAD. A "
                    "real parametric CAD kernel upgrades this."),
    }


def to_dxf(layout: Dict) -> str:
    """
    Emit a minimal DXF (R12 ASCII) of the frame: hub circle, arm center-lines, and
    each rotor disk as a circle. Openable in any CAD tool. This is a true export of
    the computed geometry, not a picture: the coordinates are the layout's metres.
    """
    e = ["0", "SECTION", "2", "ENTITIES"]

    def circle(cx, cy, r, layer):
        e.extend(["0", "CIRCLE", "8", layer, "10", f"{cx:.4f}", "20", f"{cy:.4f}",
                  "30", "0.0", "40", f"{r:.4f}"])

    def line(x1, y1, x2, y2, layer):
        e.extend(["0", "LINE", "8", layer, "10", f"{x1:.4f}", "20", f"{y1:.4f}",
                  "30", "0.0", "11", f"{x2:.4f}", "21", f"{y2:.4f}", "31", "0.0"])

    circle(0.0, 0.0, layout["hub_radius_m"], "hub")
    for a in layout["arms"]:
        line(0.0, 0.0, a["x_m"], a["y_m"], "arms")
    for d in layout["prop_disks"]:
        circle(d["x_m"], d["y_m"], d["radius_m"], "props")
    e.extend(["0", "ENDSEC", "0", "EOF"])
    return "\n".join(e) + "\n"


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE
    lay = frame_layout(ACCURATE_VEHICLE.to_dict())
    print(f"{lay['layout']}  (fidelity {lay['fidelity']})")
    print(f"arm radius   : {lay['arm_radius_m']} m  (solved from prop clearance)")
    print(f"footprint    : {lay['footprint_m']['width']} m tip-to-tip")
    c = lay["clearance"]
    print(f"prop disks   : {len(lay['prop_disks'])} x {lay['prop_disks'][0]['radius_m']} m radius")
    print(f"disk edge gap: {c['disk_edge_gap_m']} m  (required spacing "
          f"{c['required_center_spacing_m']} m, actual {c['actual_center_spacing_m']} m)")
    print(f"clears        : {c['passes_prop_clearance']}")
    for a in lay["arms"]:
        print(f"  arm {a['index']}: {a['angle_deg']:>5} deg  -> ({a['x_m']:+.3f}, {a['y_m']:+.3f}) m")
