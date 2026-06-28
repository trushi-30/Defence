"""
fidelity.py - the one registry of how much each engine can be trusted.

Fidelity is the spine of the honesty discipline: every number this platform
produces is stamped with the trust level of the model that made it, and a
ranking is never believed beyond its fidelity floor. Until now those numbers
lived as scattered FIDELITY constants inside each engine module. This registry
is the single place that records, for every engine slot, its current fidelity,
its integration status, and what it does not model. Engines can read their own
entry here, and the orchestrator can compute an honest floor across a run.

Fidelity scale (a deliberate convention, not a measured probability):
    0.0   not integrated, a stubbed slot, produces no trustworthy number
    0.3   placeholder or heuristic, shape only
    0.5   reduced-order closed form (first-order physics, point estimates)
    0.6   reduced-order time-stepped (integrated trajectory, simple physics)
    0.8   validated mid-fidelity (a real open engine, sanity checked)
    1.0   high-fidelity, validated against data or hardware

These are intentionally coarse. The point is to stop a cheap model's answer from
being quoted as if it came from a wind tunnel, not to pretend we can calibrate
trust to three decimals. Layer E (conformal prediction) is where calibrated
intervals come from; this registry is the coarse, always-present floor.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

# Status labels for an engine slot.
INTEGRATED = "integrated"
STUB = "not integrated (orchestrated slot)"


@dataclass(frozen=True)
class FidelityEntry:
    engine: str
    fidelity: float
    status: str
    model: str
    not_modeled: List[str] = field(default_factory=list)
    # Calibration provenance: filled in by calibrate.py when a fidelity is earned
    # from real measurements rather than asserted by hand. None means the number
    # is still a convention, not a measurement.
    calibrated_on: Optional[str] = None       # ISO date the calibration ran
    calibration_dataset: Optional[str] = None # what real data it was checked against
    calibration_note: Optional[str] = None    # the stated, logged reason


# The registry. Values for airdrop and flight match the FIDELITY constants in
# their modules on purpose; this is the documented, central mirror of them. The
# stub slots sit at 0.0 until a real engine is wired in, at which point the
# entry is updated here in one place.
REGISTRY: Dict[str, FidelityEntry] = {
    "airdrop": FidelityEntry(
        engine="airdrop",
        fidelity=0.6,
        status=INTEGRATED,
        model="point-mass package, RK4, quadratic drag + wind",
        not_modeled=[
            "no package tumbling or attitude, point-mass only",
            "no parachute / streamer deployment transient",
            "no ground bounce or roll-out after touchdown",
            "constant air density (sea-level), no altitude lapse",
        ],
    ),
    "flight": FidelityEntry(
        engine="flight",
        fidelity=0.5,
        status=INTEGRATED,
        model="momentum-theory hover power + thrust-to-weight, point estimate",
        not_modeled=[
            "no real rotor aerodynamics (momentum theory only)",
            "no forward-flight power reduction (translational lift ignored)",
            "no battery voltage sag or temperature derating",
            "point estimate, not a time-stepped flight",
        ],
    ),
    "rotor": FidelityEntry(
        engine="rotor",
        fidelity=0.8,
        status=INTEGRATED,
        model="CCBlade BEMT (NREL WISDEM), analytic airfoil polar",
        not_modeled=[
            "blade-element-momentum theory, steady, no dynamic inflow",
            "hover approximated at small axial inflow, not true zero-inflow",
            "crude analytic polar unless real airfoil data supplied",
            "no rotor-to-rotor interaction, ground effect, or compressibility",
            "not validated in the small-rotor low-Reynolds regime",
        ],
    ),
    "survey": FidelityEntry(
        engine="survey",
        fidelity=0.5,
        status=INTEGRATED,
        model="reduced-order photogrammetric survey geometry (coverage, GSD)",
        not_modeled=[
            "ideal straight-leg survey, no turns or transit overhead",
            "rides on unvalidated cruise speed and a perfectly held altitude",
            "single nadir camera, no motion blur or exposure limits",
        ],
    ),
    "perception": FidelityEntry(
        engine="perception",
        fidelity=0.3,
        status=INTEGRATED,
        model="SimGate synthetic landing-zone detection (PX4 SITL + Gazebo later)",
        not_modeled=[
            "synthetic detection model, not a trained detector on real imagery",
            "no lighting, weather, motion blur, or occlusion",
            "0.3 floor: below the production threshold; needs a real flight test",
            "PX4 SITL + Gazebo backend (0.6) and flight validation (1.0) pending",
        ],
    ),
    "contact": FidelityEntry(
        engine="contact",
        fidelity=0.5,
        status=INTEGRATED,
        model="closed-form landing-impact energy model over the gear stroke",
        not_modeled=[
            "rigid constant-force stroke, not a contact-dynamics solver",
            "single vertical axis, no tip-over, slope, or skid",
            "no ground compliance or bounce",
            "upgrade to a MuJoCo contact solve raises this to 0.8 (build plan)",
        ],
    ),
    "multibody": FidelityEntry(
        engine="multibody",
        fidelity=0.5,
        status=INTEGRATED,
        model="reduced-order ground stability: static tip-over slope + energy-based skid",
        not_modeled=[
            "rigid body, footprint reduced to one track width, no gear compliance",
            "static slope plus an energy skid criterion, not a contact-dynamics solve",
            "no terramechanics: firm ground assumed, no sinkage, slip, or soft soil",
            "lateral touchdown speed is an assumed residual, not propagated from wind",
            "upgrade to a Project Chrono multibody + terramechanics solve raises this to 0.8 (build plan)",
        ],
    ),
    "structural": FidelityEntry(
        engine="structural",
        fidelity=0.5,
        status=INTEGRATED,
        model="closed-form hollow-tube cantilever, bending under thrust + landing load",
        not_modeled=[
            "closed-form, not FEA: no stress concentrations or joints",
            "static loads only, no fatigue, vibration, or resonance",
            "arm assumed isotropic by yield; carbon layup is anisotropic",
            "landing load reacted through the arms, no dedicated landing gear",
            "arm mass not folded back into all-up mass_kg",
            "upgrade to a real FEA solve raises this to 0.8 (build plan)",
        ],
    ),
}


def get(engine: str) -> Optional[FidelityEntry]:
    """Return the registry entry for an engine, or None if it is unknown."""
    return REGISTRY.get(engine)


def fidelity_of(engine: str, default: float = 0.0) -> float:
    """Return the recorded fidelity for an engine, or a default if unknown."""
    entry = REGISTRY.get(engine)
    return entry.fidelity if entry else default


def is_integrated(engine: str) -> bool:
    """True if the engine is a real, integrated model rather than a stub."""
    entry = REGISTRY.get(engine)
    return bool(entry and entry.status == INTEGRATED)


def floor(engines: List[str], integrated_only: bool = False) -> Optional[float]:
    """
    The fidelity floor across a set of engines: the lowest trust among them.
    A result fused from several engines is only as trustworthy as its weakest
    contributor, so this is the number to quote a ranking against.

    With integrated_only=True, stub slots (fidelity 0.0) are ignored, which is
    what you want when scoring breadth on the engines that actually ran.
    """
    vals = []
    for e in engines:
        entry = REGISTRY.get(e)
        if entry is None:
            continue
        if integrated_only and entry.status != INTEGRATED:
            continue
        vals.append(entry.fidelity)
    return min(vals) if vals else None


def summary() -> str:
    """A one-line-per-engine readout of the trust state of the whole platform."""
    lines = []
    for name, e in REGISTRY.items():
        lines.append(f"{name:11s} fidelity {e.fidelity:.1f}  {e.status:34s} {e.model}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(summary())
    print()
    print("floor across all slots:        ", floor(list(REGISTRY)))
    print("floor across integrated slots: ", floor(list(REGISTRY), integrated_only=True))
