"""
platform_spec.py - the single canonical hardware definition.

Describe the vehicle ONCE. Every engine reads from this same object. This is
the input twin of the shared event schema: one spec in, unified events out.
Add a field here and every engine can choose to use it; no engine invents its
own input format.

Domain: precision aerial payload delivery and dispersal (parcel / medical /
humanitarian airdrop, and agricultural seeding / spraying). All civilian.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict


@dataclass
class VehicleSpec:
    name: str = "unnamed-vehicle"

    # --- airframe / propulsion (used by the flight engine) ---
    mass_kg: float = 4.0            # all-up mass including payload
    max_thrust_n: float = 90.0      # total max thrust, all rotors
    drag_coeff: float = 0.30        # body Cd
    frontal_area_m2: float = 0.05   # body reference area
    rotor_disk_area_m2: float = 0.125  # total rotor disk area (momentum theory)
    battery_wh: float = 220.0       # usable battery energy

    # --- rotor blade geometry (used by the CCBlade BEMT rotor engine) ---
    # These describe ONE rotor's blade. The vehicle has `n_rotors` of them.
    # Present here so a real blade-element engine can run; the momentum-theory
    # flight engine ignores them and uses rotor_disk_area_m2 instead.
    n_rotors: int = 4               # number of rotors on the airframe
    n_blades: int = 2               # blades per rotor
    rotor_radius_m: float = 0.165   # blade tip radius (13 inch prop ~ 0.165 m)
    rotor_hub_radius_m: float = 0.02   # root cutout radius
    blade_chord_m: float = 0.025    # representative chord (constant, first cut)
    blade_twist_root_deg: float = 22.0  # geometric twist at the root station
    blade_twist_tip_deg: float = 8.0    # geometric twist at the tip station
    blade_cl_slope: float = 5.65    # lift-curve slope, per rad (~0.9 * 2 pi)
    blade_cd0: float = 0.02         # profile drag at zero lift
    max_rotor_rpm: float = 7000.0   # mechanical / ESC rpm ceiling per rotor

    # --- airframe structure (used by the closed-form structural engine) ---
    # One representative arm/boom carrying one rotor, modelled as a hollow round
    # tube cantilever. The vehicle has `n_rotors` of them. Arm mass is not yet
    # folded back into mass_kg, so these are inputs the optimizer does not get to
    # turn for free (see structural.py caveats).
    arm_length_m: float = 0.25          # hub centre to rotor centre (boom length)
    arm_outer_diameter_m: float = 0.025 # tube outer diameter
    arm_wall_thickness_m: float = 0.002 # tube wall thickness
    material_yield_mpa: float = 250.0   # yield strength (6061-T6 aluminium ~250)
    landing_load_factor: float = 3.0    # touchdown load the structure is built for (g)

    # --- landing / contact (used by the closed-form contact engine) ---
    descent_rate_ms: float = 1.5        # vertical speed at touchdown
    landing_gear_stroke_m: float = 0.08 # energy-absorbing travel on touchdown

    # --- ground stability (used by the reduced-order multibody engine) ---
    landing_track_m: float = 0.5        # landing-foot footprint span (tip-over base)
    cg_height_m: float = 0.12           # centre-of-mass height above the contact plane

    # --- payload (used by the airdrop engine) ---
    payload_mass_kg: float = 3.0
    payload_drag_coeff: float = 0.30
    payload_frontal_area_m2: float = 0.02

    # --- survey / camera payload (used by the survey/mapping engine) ---
    # A reduced-order camera and cruise model so mapping and inspection missions
    # have real objectives (coverage rate, ground sample distance) instead of
    # borrowing the delivery objective. Defaults are a 1-inch-class sensor.
    cruise_speed_ms: float = 12.0            # forward speed on a survey leg
    survey_altitude_m: float = 80.0          # above-ground height while surveying
    camera_focal_length_mm: float = 24.0     # lens focal length
    camera_sensor_width_mm: float = 13.2     # sensor width (1-inch ~ 13.2 mm)
    camera_image_width_px: float = 5472.0    # horizontal pixels
    survey_sidelap: float = 0.30             # overlap fraction lost to coverage

    # --- mission envelope ---
    mission_range_km: float = 0.0            # required range; 0 = unspecified

    # --- mission / release state (used by the airdrop engine) ---
    release_pos: tuple = (0.0, 0.0, 120.0)   # x, y, alt (m)
    release_vel: tuple = (42.0, 0.0, 0.0)    # vx, vy, vz (m/s)
    wind: tuple = (4.0, 2.0, 0.0)            # steady wind (m/s)
    drop_zone: tuple = (190.0, 0.0)          # intended landing point (downrange, crossrange m)

    # --- dispersal mode (agriculture): interpret scatter as coverage spread ---
    dispersal_mode: bool = False             # True = seeding/spraying
    target_swath_m: float = 12.0             # desired coverage radius for dispersal

    # --- perception (optional): landing-zone / field / obstacle awareness ---
    footage_path: str | None = None
    marker_classes: tuple = ("landing_pad", "aruco_marker", "field_edge",
                             "crop_row", "person", "vehicle")  # last two = avoid

    # --- bookkeeping ---
    seed: int = 7
    notes: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


# Two preset vehicles for the demo: one that lands accurately, one that does not.
ACCURATE_VEHICLE = VehicleSpec(
    name="parcel-3kg-fast",
    mass_kg=4.0, max_thrust_n=90.0, payload_mass_kg=3.0,
    payload_drag_coeff=0.30, payload_frontal_area_m2=0.02,
    release_pos=(0.0, 0.0, 120.0), release_vel=(42.0, 0.0, 0.0),
    wind=(4.0, 2.0, 0.0), drop_zone=(190.0, 0.0),
    notes="baseline: light parcel, fast clean release, lands on the pad",
)

POOR_VEHICLE = VehicleSpec(
    name="ag-9kg-heavy",
    mass_kg=11.0, max_thrust_n=90.0, payload_mass_kg=9.0,
    payload_drag_coeff=0.90, payload_frontal_area_m2=0.06,
    release_pos=(0.0, 0.0, 120.0), release_vel=(30.0, 0.0, 0.0),
    wind=(4.0, 2.0, 0.0), drop_zone=(190.0, 0.0),
    notes="heavy draggy load, slow release: lands short AND strains lift",
)
