"""
deliver.py - Engine 2: ballistic terminal delivery physics.

Given a strike drone's state at release (position + velocity) and a payload,
integrate the munition's fall to the ground and report where it lands, how far
that is from the target, and the CEP (circular error probable) over repeated
runs with realistic release scatter.

Pure Python + numpy. No toolchain, runs anywhere. This is reduced-order
physics on purpose: a point-mass projectile with quadratic drag and wind, no
downwash on the falling munition, no release transients on the parent drone,
no vortex effects. That is exactly why every event carries fidelity = 0.6 and
the meta block names what is NOT modeled. The honesty is the product.

Emits events in the shared schema from events.py.

Coordinate frame (right-handed, metres):
    x  = downrange   (direction of drone travel, positive forward)
    y  = crossrange  (positive left)
    alt = altitude   (positive up, ground at alt = 0)
"""

from __future__ import annotations  # allow str | None on Python < 3.10

import math
import uuid
import numpy as np

from events import Event, append_events


# ---- physical constants ----------------------------------------------------
G = 9.80665          # gravity, m/s^2
RHO = 1.225          # air density at sea level, kg/m^3
FIDELITY = 0.6       # reduced-order: trust the shape, not the third decimal

# what this model does NOT capture, surfaced on every run for honesty
MODEL_CAVEATS = [
    "no downwash on the falling munition",
    "no release transients on the parent drone",
    "no vortex ring state in aggressive descent",
    "point-mass: no munition attitude, lift, or spin",
    "constant air density (sea-level), no altitude lapse",
]


def _drag_accel(vel, wind, mass, cd, area):
    """Acceleration from quadratic aerodynamic drag, opposing airspeed."""
    v_rel = vel - wind                       # munition velocity through the air
    speed = np.linalg.norm(v_rel)
    if speed < 1e-9:
        return np.zeros(3)
    drag_force = 0.5 * RHO * cd * area * speed * speed
    return -(drag_force / mass) * (v_rel / speed)


def _integrate(release_pos, release_vel, mass, cd, area, wind, dt=0.01, t_max=60.0):
    """
    One deterministic trajectory. RK4 on a point mass under gravity + drag.
    Returns (samples, impact_xy, flight_time) where samples is a list of
    (t, pos, vel) tuples and impact_xy is the ground crossing.
    """
    gravity = np.array([0.0, 0.0, -G])

    def deriv(state):
        pos, vel = state[:3], state[3:]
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

        # crossed the ground this step: linearly interpolate the impact point
        if state[2] <= 0.0:
            frac = prev_state[2] / (prev_state[2] - state[2])  # in [0,1]
            impact = prev_state[:3] + frac * (state[:3] - prev_state[:3])
            impact[2] = 0.0
            flight_time = prev_t + frac * dt
            samples[-1] = (flight_time, impact.copy(), state[3:].copy())
            return samples, impact[:2], flight_time

    # never hit the ground inside t_max (shouldn't happen for a real release)
    return samples, state[:2], t


def simulate_delivery(config: dict, run_id: str | None = None) -> list[Event]:
    """
    Run the terminal delivery sim and return a list of Events.

    config keys (all optional, sane defaults below):
        release_pos   [x, y, alt]      drone position at release, m
        release_vel   [vx, vy, vz]     drone velocity at release, m/s
        payload_mass  float            munition mass, kg
        drag_coeff    float            Cd, dimensionless
        frontal_area  float            reference area, m^2
        wind          [wx, wy, wz]     steady wind vector, m/s
        target        [x, y]           aim point on the ground, m
        n_cep         int              perturbed runs for CEP (default 200)
        seed          int              RNG seed for reproducibility
        state_stride  int              emit 1 state event every k samples

    Emits:
        state  events  - sampled munition pose along the nominal trajectory
        event  events  - release, ground_impact
        metric events  - impact_x, impact_y, miss_distance, flight_time, cep
    """
    run_id = run_id or str(uuid.uuid4())

    release_pos = np.array(config.get("release_pos", [0.0, 0.0, 120.0]), float)
    release_vel = np.array(config.get("release_vel", [35.0, 0.0, 0.0]), float)
    mass = float(config.get("payload_mass", 3.0))
    cd = float(config.get("drag_coeff", 0.30))
    area = float(config.get("frontal_area", 0.02))
    wind = np.array(config.get("wind", [0.0, 0.0, 0.0]), float)
    target = np.array(config.get("target", [400.0, 0.0]), float)
    n_cep = int(config.get("n_cep", 200))
    seed = config.get("seed", None)
    stride = int(config.get("state_stride", 10))

    meta = {
        "engine_version": "deliver-v0",
        "model": "point-mass ballistic, RK4, quadratic drag + wind",
        "not_modeled": MODEL_CAVEATS,
        "inputs": {
            "release_pos": release_pos.tolist(),
            "release_vel": release_vel.tolist(),
            "payload_mass": mass,
            "drag_coeff": cd,
            "frontal_area": area,
            "wind": wind.tolist(),
            "target": target.tolist(),
        },
    }

    events: list[Event] = []

    # release marker
    events.append(Event(
        run_id=run_id, engine="deliver", t=0.0, kind="event", label="release",
        value=float(release_pos[2]),
        payload={"x": float(release_pos[0]), "y": float(release_pos[1]),
                 "alt": float(release_pos[2])},
        fidelity=FIDELITY, meta=meta,
    ))

    # nominal (deterministic) trajectory
    samples, impact_xy, flight_time = _integrate(
        release_pos, release_vel, mass, cd, area, wind
    )

    for i, (t, pos, vel) in enumerate(samples):
        if i % stride != 0 and i != len(samples) - 1:
            continue
        events.append(Event(
            run_id=run_id, engine="deliver", t=round(float(t), 4), kind="state",
            label="munition", value=float(pos[2]),  # altitude is the plottable
            payload={"x": float(pos[0]), "y": float(pos[1]), "alt": float(pos[2]),
                     "vx": float(vel[0]), "vy": float(vel[1]), "vz": float(vel[2])},
            fidelity=FIDELITY, meta={"engine_version": "deliver-v0"},
        ))

    miss = float(np.linalg.norm(impact_xy - target))

    # ground impact marker
    events.append(Event(
        run_id=run_id, engine="deliver", t=round(float(flight_time), 4),
        kind="event", label="ground_impact", value=miss,
        payload={"x": float(impact_xy[0]), "y": float(impact_xy[1]),
                 "target": target.tolist()},
        fidelity=FIDELITY, meta={"engine_version": "deliver-v0"},
    ))

    # headline metrics for the nominal shot
    for label, val, extra in [
        ("impact_x", float(impact_xy[0]), {}),
        ("impact_y", float(impact_xy[1]), {}),
        ("miss_distance", miss, {"target": target.tolist()}),
        ("flight_time", float(flight_time), {}),
    ]:
        events.append(Event(
            run_id=run_id, engine="deliver", t=round(float(flight_time), 4),
            kind="metric", label=label, value=round(val, 4),
            payload=extra, fidelity=FIDELITY, meta={"engine_version": "deliver-v0"},
        ))

    # ---- CEP: re-fly the shot with realistic release scatter ----------------
    cep, impacts = _compute_cep(
        release_pos, release_vel, mass, cd, area, wind, n_cep, seed
    )
    events.append(Event(
        run_id=run_id, engine="deliver", t=round(float(flight_time), 4),
        kind="metric", label="cep", value=round(float(cep), 4),
        payload={"n_runs": n_cep,
                 "mean_impact": [float(np.mean(impacts[:, 0])),
                                 float(np.mean(impacts[:, 1]))],
                 "definition": "median radial miss from mean impact, m"},
        fidelity=FIDELITY,
        meta={"engine_version": "deliver-v0",
              "scatter": "gaussian on release vel, wind, mass"},
    ))

    return events


def _compute_cep(release_pos, release_vel, mass, cd, area, wind, n, seed):
    """
    Circular Error Probable: fly the shot n times with small gaussian
    perturbations on the things that actually vary at release, collect the
    ground impacts, and report the radius containing 50% of them (measured
    from the mean impact point).
    """
    rng = np.random.default_rng(seed)
    impacts = np.zeros((n, 2))

    for i in range(n):
        vel = release_vel + rng.normal(0.0, [1.5, 1.5, 0.8])   # m/s scatter
        w = wind + rng.normal(0.0, [1.0, 1.0, 0.3])            # gusty wind
        m = max(0.1, mass + rng.normal(0.0, 0.05 * mass))      # mass tolerance
        _, impact_xy, _ = _integrate(release_pos, vel, m, cd, area, w)
        impacts[i] = impact_xy

    mean_impact = impacts.mean(axis=0)
    radii = np.linalg.norm(impacts - mean_impact, axis=1)
    cep = float(np.median(radii))   # 50th percentile radial miss
    return cep, impacts


def run_and_log(config: dict, path: str = "output/events.json",
                run_id: str | None = None) -> str:
    """Convenience: simulate, append events to the shared log, return run_id."""
    run_id = run_id or str(uuid.uuid4())
    events = simulate_delivery(config, run_id=run_id)
    append_events(path, events)
    return run_id


if __name__ == "__main__":
    # quick smoke test: one clean shot, print the headline numbers
    cfg = {
        "release_pos": [0.0, 0.0, 120.0],
        "release_vel": [35.0, 0.0, 0.0],
        "payload_mass": 3.0,
        "drag_coeff": 0.30,
        "frontal_area": 0.02,
        "wind": [4.0, 2.0, 0.0],
        "target": [400.0, 0.0],
        "n_cep": 200,
        "seed": 7,
    }
    evs = simulate_delivery(cfg, run_id="demo")
    headline = {e.label: e.value for e in evs if e.kind == "metric"}
    print("run_id: demo")
    for k in ("impact_x", "impact_y", "miss_distance", "flight_time", "cep"):
        if k in headline:
            print(f"  {k:14s} {headline[k]}")
    print(f"  state events  {sum(1 for e in evs if e.kind == 'state')}")
    print(f"  fidelity      {FIDELITY} (reduced-order, see meta.not_modeled)")
