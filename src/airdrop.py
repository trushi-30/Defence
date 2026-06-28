"""
airdrop.py - the specialized niche engine: precision aerial payload delivery.

Given a delivery drone's state at release (position + velocity) and a payload,
integrate the package's fall to the ground and report where it lands, how far
that is from the intended drop zone, and the scatter radius over repeated runs
with realistic release and wind variation.

Two civilian uses, one physics core:
  - airdrop logistics (parcel, medical, humanitarian): you want a SMALL scatter
    radius and a small landing error, so the package lands on the pad.
  - agricultural dispersal (seeding, spraying): you want the scatter radius to
    MATCH a target swath, so coverage is even across the field.

Pure Python + numpy. Reduced-order on purpose: a point-mass package with
quadratic drag and wind, no tumbling, no parachute deployment dynamics, no
ground bounce. Every event carries fidelity = 0.6 and the meta block names what
is NOT modeled. The honesty is the product.

Coordinate frame (right-handed, metres):
    x  = downrange   (direction of drone travel)
    y  = crossrange
    alt = altitude   (positive up, ground at alt = 0)
"""

from __future__ import annotations

import uuid
import numpy as np

from events import Event, append_events


G = 9.80665          # gravity, m/s^2
RHO = 1.225          # air density at sea level, kg/m^3
FIDELITY = 0.6       # reduced-order: trust the shape, not the third decimal

MODEL_CAVEATS = [
    "no package tumbling or attitude, point-mass only",
    "no parachute / streamer deployment transient",
    "no ground bounce or roll-out after touchdown",
    "no rotor downwash on the package right after release",
    "constant air density (sea-level), no altitude lapse",
]


def _drag_accel(vel, wind, mass, cd, area):
    """Acceleration from quadratic aerodynamic drag, opposing airspeed."""
    v_rel = vel - wind
    speed = np.linalg.norm(v_rel)
    if speed < 1e-9:
        return np.zeros(3)
    drag_force = 0.5 * RHO * cd * area * speed * speed
    return -(drag_force / mass) * (v_rel / speed)


def _integrate(release_pos, release_vel, mass, cd, area, wind, dt=0.01, t_max=60.0):
    """
    One deterministic trajectory. RK4 on a point mass under gravity + drag.
    Returns (samples, landing_xy, fall_time) where samples is a list of
    (t, pos, vel) tuples and landing_xy is the ground crossing.
    """
    gravity = np.array([0.0, 0.0, -G])

    def deriv(state):
        vel = state[3:]
        acc = gravity + _drag_accel(vel, wind, mass, cd, area)
        return np.concatenate([vel, acc])

    state = np.concatenate([release_pos.astype(float), release_vel.astype(float)])
    t = 0.0
    samples = [(t, state[:3].copy(), state[3:].copy())]

    while state[2] > 0.0 and t < t_max:
        prev_state, prev_t = state.copy(), t
        k1 = deriv(state)
        k2 = deriv(state + 0.5 * dt * k1)
        k3 = deriv(state + 0.5 * dt * k2)
        k4 = deriv(state + dt * k3)
        state = state + (dt / 6.0) * (k1 + 2 * k2 + 2 * k3 + k4)
        t += dt
        samples.append((t, state[:3].copy(), state[3:].copy()))

        if state[2] <= 0.0:
            frac = prev_state[2] / (prev_state[2] - state[2])
            landing = prev_state[:3] + frac * (state[:3] - prev_state[:3])
            landing[2] = 0.0
            fall_time = prev_t + frac * dt
            samples[-1] = (fall_time, landing.copy(), state[3:].copy())
            return samples, landing[:2], fall_time

    return samples, state[:2], t


def simulate_airdrop(config: dict, run_id: str | None = None) -> list[Event]:
    """
    Run the payload delivery sim and return a list of Events.

    config keys (all optional, sane defaults below):
        release_pos   [x, y, alt]      drone position at release, m
        release_vel   [vx, vy, vz]     drone velocity at release, m/s
        payload_mass  float            package mass, kg
        drag_coeff    float            Cd, dimensionless
        frontal_area  float            reference area, m^2
        wind          [wx, wy, wz]     steady wind vector, m/s
        drop_zone     [x, y]           intended landing point on the ground, m
        dispersal_mode bool            interpret scatter as coverage spread
        target_swath  float            desired coverage radius for dispersal, m
        n_scatter     int              perturbed runs for scatter radius (default 200)
        seed          int              RNG seed for reproducibility
        state_stride  int              emit 1 state event every k samples

    Emits:
        state  events  - sampled package pose along the nominal trajectory
        event  events  - release, landing
        metric events  - landing_x, landing_y, landing_error_m, fall_time_s,
                         scatter_radius_m  (+ coverage_match_m in dispersal mode)
    """
    run_id = run_id or str(uuid.uuid4())

    release_pos = np.array(config.get("release_pos", [0.0, 0.0, 120.0]), float)
    release_vel = np.array(config.get("release_vel", [35.0, 0.0, 0.0]), float)
    mass = float(config.get("payload_mass", 3.0))
    cd = float(config.get("drag_coeff", 0.30))
    area = float(config.get("frontal_area", 0.02))
    wind = np.array(config.get("wind", [0.0, 0.0, 0.0]), float)
    drop_zone = np.array(config.get("drop_zone", [190.0, 0.0]), float)
    dispersal = bool(config.get("dispersal_mode", False))
    target_swath = float(config.get("target_swath", 12.0))
    n_scatter = int(config.get("n_scatter", 200))
    seed = config.get("seed", None)
    stride = int(config.get("state_stride", 10))

    meta = {
        "engine_version": "airdrop-v0",
        "model": "point-mass package, RK4, quadratic drag + wind",
        "mode": "dispersal" if dispersal else "delivery",
        "not_modeled": MODEL_CAVEATS,
        "inputs": {
            "release_pos": release_pos.tolist(),
            "release_vel": release_vel.tolist(),
            "payload_mass": mass, "drag_coeff": cd, "frontal_area": area,
            "wind": wind.tolist(), "drop_zone": drop_zone.tolist(),
        },
    }

    events: list[Event] = []

    events.append(Event(
        run_id=run_id, engine="airdrop", t=0.0, kind="event", label="release",
        value=float(release_pos[2]),
        payload={"x": float(release_pos[0]), "y": float(release_pos[1]),
                 "alt": float(release_pos[2])},
        fidelity=FIDELITY, meta=meta,
    ))

    samples, landing_xy, fall_time = _integrate(
        release_pos, release_vel, mass, cd, area, wind
    )

    for i, (t, pos, vel) in enumerate(samples):
        if i % stride != 0 and i != len(samples) - 1:
            continue
        events.append(Event(
            run_id=run_id, engine="airdrop", t=round(float(t), 4), kind="state",
            label="package", value=float(pos[2]),
            payload={"x": float(pos[0]), "y": float(pos[1]), "alt": float(pos[2]),
                     "vx": float(vel[0]), "vy": float(vel[1]), "vz": float(vel[2])},
            fidelity=FIDELITY, meta={"engine_version": "airdrop-v0"},
        ))

    landing_error = float(np.linalg.norm(landing_xy - drop_zone))

    events.append(Event(
        run_id=run_id, engine="airdrop", t=round(float(fall_time), 4),
        kind="event", label="landing", value=landing_error,
        payload={"x": float(landing_xy[0]), "y": float(landing_xy[1]),
                 "drop_zone": drop_zone.tolist()},
        fidelity=FIDELITY, meta={"engine_version": "airdrop-v0"},
    ))

    for label, val, extra in [
        ("landing_x", float(landing_xy[0]), {}),
        ("landing_y", float(landing_xy[1]), {}),
        ("landing_error_m", landing_error, {"drop_zone": drop_zone.tolist()}),
        ("fall_time_s", float(fall_time), {}),
    ]:
        events.append(Event(
            run_id=run_id, engine="airdrop", t=round(float(fall_time), 4),
            kind="metric", label=label, value=round(val, 4),
            payload=extra, fidelity=FIDELITY,
            meta={"engine_version": "airdrop-v0"},
        ))

    # ---- scatter radius: re-fly with realistic release + wind variation -----
    scatter, landings = _compute_scatter(
        release_pos, release_vel, mass, cd, area, wind, n_scatter, seed
    )
    scatter_payload = {
        "n_runs": n_scatter,
        "mean_landing": [float(np.mean(landings[:, 0])),
                         float(np.mean(landings[:, 1]))],
        "definition": "median radial spread of landings from their mean, m",
    }
    events.append(Event(
        run_id=run_id, engine="airdrop", t=round(float(fall_time), 4),
        kind="metric", label="scatter_radius_m", value=round(float(scatter), 4),
        payload=scatter_payload, fidelity=FIDELITY,
        meta={"engine_version": "airdrop-v0",
              "scatter": "gaussian on release vel, wind, mass"},
    ))

    # in dispersal mode, what matters is whether the spread matches the swath
    if dispersal:
        coverage_match = float(scatter - target_swath)  # 0 = perfect coverage
        events.append(Event(
            run_id=run_id, engine="airdrop", t=round(float(fall_time), 4),
            kind="metric", label="coverage_match_m", value=round(coverage_match, 4),
            payload={"target_swath_m": target_swath,
                     "note": "scatter minus desired swath; near 0 is even coverage"},
            fidelity=FIDELITY, meta={"engine_version": "airdrop-v0"},
        ))

    return events


def _compute_scatter(release_pos, release_vel, mass, cd, area, wind, n, seed):
    """
    Fly the drop n times with small gaussian variation on the things that
    actually vary at release, collect the landings, and report the radius
    containing 50% of them (measured from the mean landing point).
    """
    rng = np.random.default_rng(seed)
    landings = np.zeros((n, 2))
    for i in range(n):
        vel = release_vel + rng.normal(0.0, [1.5, 1.5, 0.8])
        w = wind + rng.normal(0.0, [1.0, 1.0, 0.3])
        m = max(0.1, mass + rng.normal(0.0, 0.05 * mass))
        _, landing_xy, _ = _integrate(release_pos, vel, m, cd, area, w)
        landings[i] = landing_xy
    mean_landing = landings.mean(axis=0)
    radii = np.linalg.norm(landings - mean_landing, axis=1)
    return float(np.median(radii)), landings


def run_and_log(config: dict, path: str = "output/events.json",
                run_id: str | None = None) -> str:
    run_id = run_id or str(uuid.uuid4())
    events = simulate_airdrop(config, run_id=run_id)
    append_events(path, events)
    return run_id


if __name__ == "__main__":
    cfg = {
        "release_pos": [0.0, 0.0, 120.0], "release_vel": [42.0, 0.0, 0.0],
        "payload_mass": 3.0, "drag_coeff": 0.30, "frontal_area": 0.02,
        "wind": [4.0, 2.0, 0.0], "drop_zone": [190.0, 0.0],
        "n_scatter": 200, "seed": 7,
    }
    evs = simulate_airdrop(cfg, run_id="demo")
    headline = {e.label: e.value for e in evs if e.kind == "metric"}
    print("run_id: demo")
    for k in ("landing_x", "landing_y", "landing_error_m", "fall_time_s",
              "scatter_radius_m"):
        if k in headline:
            print(f"  {k:18s} {headline[k]}")
    print(f"  state events       {sum(1 for e in evs if e.kind == 'state')}")
    print(f"  fidelity           {FIDELITY} (reduced-order, see meta.not_modeled)")
