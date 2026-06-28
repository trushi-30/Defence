"""
engines.py - the engine interface and the registry.

Every engine, ours or orchestrated, looks identical from the outside:
    - name             a short id, also the value of the `engine` event field
    - question         the one thing this engine answers, for the report
    - can_handle(spec) does this spec have what this engine needs?
    - run(spec, rid)   produce events in the shared schema

To really integrate MuJoCo, Project Chrono, or an open FEA solver later, you
write ONE class here that wraps the external solver and emits our events.
Nothing downstream changes. Until a slot is really wired, it reports at
fidelity 0.0 with status NOT VALIDATED, so the platform never fakes a number.

Domain: precision aerial payload delivery + dispersal (all civilian).
"""

from __future__ import annotations

from typing import List
from events import Event


class Engine:
    name: str = "engine"
    question: str = ""

    def can_handle(self, spec: dict) -> bool:
        return True

    def run(self, spec: dict, run_id: str) -> List[Event]:
        raise NotImplementedError


def _not_integrated(name, run_id, requires, stage):
    """Honest placeholder: declare the slot at fidelity 0.0, never fake it."""
    return [Event(
        run_id=run_id, engine=name, t=0.0, kind="event",
        label="not_validated", value=0.0,
        payload={"requires": requires, "stage": stage},
        fidelity=0.0,
        meta={"note": "orchestrated engine slot, not integrated this build"},
    )]


# --- our specialized engine: precision payload delivery ----------------------
class AirdropEngine(Engine):
    name = "airdrop"
    question = "Where does the payload land, and how tight is the scatter?"

    def can_handle(self, spec):
        return spec.get("payload_mass_kg", 0) > 0 and "drop_zone" in spec

    def run(self, spec, run_id):
        from airdrop import simulate_airdrop
        cfg = {
            "release_pos": list(spec["release_pos"]),
            "release_vel": list(spec["release_vel"]),
            "payload_mass": spec["payload_mass_kg"],
            "drag_coeff": spec["payload_drag_coeff"],
            "frontal_area": spec["payload_frontal_area_m2"],
            "wind": list(spec["wind"]),
            "drop_zone": list(spec["drop_zone"]),
            "dispersal_mode": spec.get("dispersal_mode", False),
            "target_swath": spec.get("target_swath_m", 12.0),
            "n_scatter": 200,
            "seed": spec.get("seed", 7),
        }
        return simulate_airdrop(cfg, run_id=run_id)


# --- general flight feasibility (reduced-order, we own a simple version) ------
class FlightEngine(Engine):
    name = "flight"
    question = "Can the airframe lift this and fly the mission?"

    def can_handle(self, spec):
        return spec.get("mass_kg", 0) > 0 and spec.get("max_thrust_n", 0) > 0

    def run(self, spec, run_id):
        from flight import simulate_flight
        return simulate_flight(spec, run_id)


# --- blade-element rotor engine (CCBlade BEMT, first real MDO solver) ---------
class RotorEngine(Engine):
    name = "rotor"
    question = "What rpm hovers this vehicle, and what is the thrust margin?"

    def can_handle(self, spec):
        return (spec.get("rotor_radius_m", 0) > 0
                and spec.get("n_rotors", 0) > 0
                and spec.get("mass_kg", 0) > 0)

    def run(self, spec, run_id):
        from rotor import simulate_rotor
        return simulate_rotor(spec, run_id)


# --- survey / mapping: coverage rate and ground sample distance --------------
class SurveyEngine(Engine):
    name = "survey"
    question = "How fast does it map, and how fine is the imagery?"

    def can_handle(self, spec):
        return (spec.get("camera_focal_length_mm", 0) > 0
                and spec.get("survey_altitude_m", 0) > 0
                and spec.get("cruise_speed_ms", 0) > 0)

    def run(self, spec, run_id):
        from survey import simulate_survey
        return simulate_survey(spec, run_id)


# --- perception: landing-zone / field / obstacle awareness -------------------
class PerceptionEngine(Engine):
    name = "perception"
    question = "Can the vehicle see the landing pad and obstacles to avoid?"

    def can_handle(self, spec):
        # always handled now: real footage uses the detector, otherwise the
        # SimGate synthetic backend gives an honest low-fidelity (0.3) answer.
        return True

    def run(self, spec, run_id):
        if spec.get("footage_path"):
            try:
                from detect_video import detect_to_events
                return detect_to_events(spec["footage_path"],
                                        list(spec.get("marker_classes", [])),
                                        run_id=run_id)
            except Exception as e:
                return [Event(run_id=run_id, engine="perception", t=0.0,
                              kind="event", label="perception_unavailable",
                              value=0.0, payload={"error": str(e)},
                              fidelity=0.0,
                              meta={"note": "detector not wired or no footage"})]
        # no footage: SimGate synthetic perception, floor-limited at 0.3.
        from simgate import simulate_perception
        return simulate_perception(spec, run_id, backend="synthetic")


# --- orchestrated slots, honestly stubbed at fidelity 0.0 --------------------
class ContactEngine(Engine):
    name = "contact"
    question = "Does the airframe survive touchdown at its descent rate?"

    def can_handle(self, spec):
        return (spec.get("descent_rate_ms", 0) > 0
                and spec.get("landing_gear_stroke_m", 0) > 0)

    def run(self, spec, run_id):
        from contact import simulate_contact
        return simulate_contact(spec, run_id)


class MultibodyEngine(Engine):
    name = "multibody"
    question = "Does the vehicle stay upright on a slope and a sideways touchdown?"

    def can_handle(self, spec):
        return (spec.get("landing_track_m", 0) > 0
                and spec.get("cg_height_m", 0) > 0)

    def run(self, spec, run_id):
        from multibody import simulate_multibody
        return simulate_multibody(spec, run_id)


class StructuralEngine(Engine):
    name = "structural"
    question = "Does the airframe survive normal flight and landing loads?"

    def can_handle(self, spec):
        return (spec.get("arm_outer_diameter_m", 0) > 0
                and spec.get("arm_length_m", 0) > 0
                and spec.get("n_rotors", 0) > 0)

    def run(self, spec, run_id):
        from structural import simulate_structural
        return simulate_structural(spec, run_id)


# the registry the orchestrator iterates over
REGISTRY = [
    AirdropEngine(),
    FlightEngine(),
    RotorEngine(),
    SurveyEngine(),
    PerceptionEngine(),
    ContactEngine(),
    MultibodyEngine(),
    StructuralEngine(),
]
