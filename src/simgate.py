"""
simgate.py - synthetic perception backend (SimGate) for the perception slot.

The perception engine asks: can the vehicle find its landing pad and the
obstacles to avoid. A full answer needs PX4 SITL plus Gazebo plus a detector,
which is large. SimGate is the honest first step: a synthetic backend that runs a
reduced-order detection model per scenario and reports at a low, floor-limited
fidelity (0.3 on the synthetic backend). It moves the slot off 0.0 "not modeled"
to "modeled at 0.3, not flight-validated", and it explicitly will NOT let anyone
skip the real perception flight test.

Two entry points, matching how the rest of the platform ingests an engine:
  - perception_fidelity_update: what fidelity the perception slot has earned from
    the backend in use (0.3 synthetic; a real SITL+detector run would propose
    higher, and only real flight data reaches 1.0).
  - to_drone_dti_events: turn the per-scenario detection results into the shared
    fidelity-tagged Event stream the orchestrator and store already understand.

Civilian only: landing-zone and obstacle awareness for safe operation.
"""

from __future__ import annotations

import math
from typing import List, Optional

from events import Event

SYNTHETIC_FIDELITY = 0.3

# Fidelity the perception slot earns by backend. Synthetic is capped low on
# purpose; a real simulator-in-the-loop run is mid; only hardware flight is high.
BACKEND_FIDELITY = {
    "synthetic": 0.3,
    "sitl": 0.6,        # PX4 SITL + Gazebo + detector, once wired
    "flight": 1.0,      # real flight logs, human-validated
}

CAVEATS = [
    "synthetic detection model, not a trained detector on real imagery",
    "no lighting, weather, motion blur, or occlusion",
    "does not replace a real perception flight test, by design",
]


def perception_fidelity_update(backend: str = "synthetic") -> float:
    """The fidelity the perception slot has earned from the backend in use."""
    return BACKEND_FIDELITY.get(backend, SYNTHETIC_FIDELITY)


def _detection_rate(spec: dict) -> float:
    """
    Reduced-order probability the pad is detected on a pass. Detection falls off
    with altitude (the pad subtends fewer pixels) and improves with a finer
    ground sample distance. A logistic keeps it in (0, 1).
    """
    alt = float(spec.get("survey_altitude_m", spec.get("release_pos", [0, 0, 80])[2]))
    # a 1 m pad seen from `alt` metres: smaller angular size at higher altitude
    angular = 1.0 / max(alt, 1.0)
    score = 6.0 * angular * 50.0 - 1.5      # tuned so low alt detects, high alt fails
    return 1.0 / (1.0 + math.exp(-score))


def run_synthetic_perception(spec: dict, run_id: str,
                             n_scenarios: int = 8) -> List[dict]:
    """Run the synthetic detector over a few scenarios; return raw results."""
    rate = _detection_rate(spec)
    results = []
    for i in range(n_scenarios):
        # deterministic per-scenario jitter without RNG: vary the threshold
        threshold = (i + 0.5) / n_scenarios
        results.append({"scenario": i, "detected": rate >= threshold,
                        "confidence": round(rate, 4)})
    return results


def to_drone_dti_events(results: List[dict], run_id: str,
                        backend: str = "synthetic") -> List[Event]:
    """Turn per-scenario detection results into fidelity-tagged Events."""
    fid = perception_fidelity_update(backend)
    meta = {"engine_version": f"simgate-{backend}-v0",
            "model": "synthetic landing-zone detection (SimGate)",
            "not_modeled": CAVEATS}
    n = len(results) or 1
    detect_rate = sum(1 for r in results if r["detected"]) / n
    events = [
        Event(run_id=run_id, engine="perception", t=0.0, kind="metric",
              label="pad_detection_rate", value=round(detect_rate, 4),
              payload={"backend": backend, "n_scenarios": n},
              fidelity=fid, meta=meta),
        Event(run_id=run_id, engine="perception", t=0.0, kind="event",
              label="can_find_landing_zone", value=1.0 if detect_rate >= 0.5 else 0.0,
              payload={"detection_rate": round(detect_rate, 4)},
              fidelity=fid, meta=meta),
    ]
    return events


def simulate_perception(spec: dict, run_id: str,
                        backend: str = "synthetic") -> List[Event]:
    """The perception slot's entry point: run SimGate and emit shared Events."""
    results = run_synthetic_perception(spec, run_id)
    return to_drone_dti_events(results, run_id, backend=backend)


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE
    for alt in (30.0, 80.0, 200.0):
        d = ACCURATE_VEHICLE.to_dict()
        d["survey_altitude_m"] = alt
        ev = {e.label: e.value for e in simulate_perception(d, "demo")}
        print(f"alt {alt:5.0f} m  detection_rate {ev['pad_detection_rate']:.2f}  "
              f"can_find {ev['can_find_landing_zone']}  (fidelity {SYNTHETIC_FIDELITY})")
