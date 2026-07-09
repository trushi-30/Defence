"""
mcp_server.py - Layer S serving slice: the platform as an MCP server.

This is the thin layer that turns the orchestrator into something an agent
(Claude in the desktop app, the CLI, or any MCP client) can call by name. It
adds no physics. Every tool here is a small wrapper over code that already
exists and is tested: the orchestrator fan-out, the fast scorer, the
design-test-iterate optimizer, and the fidelity registry.

The honesty discipline carries straight through the wire. Every tool that
returns a number also returns the fidelity floor that number is trustworthy to,
and the optimizer's result keeps its "validate survivors at higher fidelity"
caveat. Nothing here is allowed to launder a reduced-order estimate into a
verdict it has not earned.

Civilian only. This server designs delivery, agriculture, inspection, mapping,
and search-and-rescue drones. It does not do weapons, targeting, munitions, or
guidance, and must never be extended in that direction.

Design note: the real work lives in the core_* plain functions below so they
can be unit tested directly (see tests/test_mcp_server.py) without standing up
the MCP transport. The FastMCP layer at the bottom is a one-line wrapper per
tool. Heavy engine imports (CCBlade / WISDEM) are done lazily inside the
functions so the server starts fast and a missing optional engine does not stop
the whole server from coming up.

Run it directly:        python src/mcp_server.py
Register with Claude:   claude mcp add drone-dti -- /path/to/.venv/bin/python /path/to/src/mcp_server.py
"""

from __future__ import annotations

import dataclasses
import re
from typing import Any, Dict, List, Optional, Tuple


# --- spec building -----------------------------------------------------------
# A few short aliases so an agent can say "poor" or "ag" instead of the full
# preset name. Everything resolves to one of the two canonical presets, or to a
# bare default VehicleSpec when no preset is named.
_PRESET_ALIASES = {
    "parcel": "parcel-3kg-fast",
    "parcel-3kg-fast": "parcel-3kg-fast",
    "accurate": "parcel-3kg-fast",
    "light": "parcel-3kg-fast",
    "ag": "ag-9kg-heavy",
    "ag-9kg-heavy": "ag-9kg-heavy",
    "poor": "ag-9kg-heavy",
    "heavy": "ag-9kg-heavy",
}


def _build_spec(preset: Optional[str] = None,
                overrides: Optional[Dict[str, Any]] = None,
                validate: bool = True):
    """
    Build a VehicleSpec from an optional preset plus a dict of field overrides.

    This is the one place natural-language intent becomes a typed spec. An agent
    can pass preset="poor" and overrides={"payload_mass_kg": 5.0} to start from
    the heavy-ag preset and lighten the load. Unknown override keys are rejected
    with the list of valid fields rather than silently ignored.
    """
    from platform_spec import VehicleSpec, ACCURATE_VEHICLE, POOR_VEHICLE

    canonical = {
        "parcel-3kg-fast": ACCURATE_VEHICLE,
        "ag-9kg-heavy": POOR_VEHICLE,
    }
    base = None
    if preset:
        key = _PRESET_ALIASES.get(preset.strip().lower())
        if key is None:
            valid = sorted(set(_PRESET_ALIASES))
            raise ValueError(f"unknown preset {preset!r}; try one of {valid}")
        base = canonical[key]

    spec = dataclasses.replace(base) if base is not None else VehicleSpec()

    if overrides:
        valid_fields = {f.name for f in dataclasses.fields(VehicleSpec)}
        bad = [k for k in overrides if k not in valid_fields]
        if bad:
            raise ValueError(
                f"unknown spec field(s) {bad}; valid fields are "
                f"{sorted(valid_fields)}"
            )
        # coerce each override to the type of the field it targets, so a numeric
        # field never silently accepts a string. A value that cannot convert is
        # rejected here with a clear message instead of crashing a later engine.
        coerced = {}
        for k, v in overrides.items():
            coerced[k] = _coerce_override(k, v, getattr(spec, k))
        spec = dataclasses.replace(spec, **coerced)

    # Physical sanity guard: reject a spec whose values are outside the ranges a
    # small civilian drone can occupy (negative mass, a payload heavier than the
    # all-up mass, a unit-error-sized number) with a clear message, here at the
    # door, rather than letting it reach an engine and surface as a complex number
    # or a crash. This is the same units guard the orchestrator trusts. Intake
    # passes validate=False to defer it until after it has made the spec
    # consistent (e.g. lifted the all-up mass to carry a stated payload), then
    # validates explicitly; every other caller validates here at the door.
    if validate:
        import units
        problems = units.check_spec(spec)
        if problems:
            raise ValueError("spec is not physically sane: " + "; ".join(problems))

    return spec


def _coerce_override(field: str, value, current):
    """Coerce an override value to the type of the field's current value."""
    if isinstance(current, bool):
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    try:
        if isinstance(current, int) and not isinstance(current, bool):
            return int(float(value))
        if isinstance(current, float):
            return float(value)
    except (TypeError, ValueError):
        raise ValueError(
            f"field {field!r} expects a {type(current).__name__}, got {value!r}")
    return value  # strings, tuples, None pass through unchanged


# --- intake: natural language to a typed VehicleSpec -------------------------
# Small word-number map so "two kilo" parses as well as "2 kg". Intake is
# deliberately conservative: it only sets a field when the brief clearly states
# it, and it lists everything else as an assumption. It never estimates
# performance, that is the engines' job downstream.
_WORD_NUMBERS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "couple": 2,
}
_ROTOR_WORDS = {
    "tricopter": 3, "tri-copter": 3,
    "quad": 4, "quadcopter": 4, "quadrotor": 4, "quad-rotor": 4,
    "hexa": 6, "hex": 6, "hexacopter": 6, "hexcopter": 6,
    "octo": 8, "octa": 8, "octocopter": 8, "octacopter": 8,
}


def _num_before_unit(brief: str, units: str) -> Optional[float]:
    """Find a number (digits or a small number word) immediately before a unit."""
    # digit form, e.g. "2 kg", "2kg", "10.5 km"
    m = re.search(rf"(\d+(?:\.\d+)?)\s*(?:{units})\b", brief)
    if m:
        return float(m.group(1))
    # word form, e.g. "two kilo", "ten kilometres"
    words = "|".join(sorted(_WORD_NUMBERS, key=len, reverse=True))
    m = re.search(rf"\b({words})\s+(?:{units})\b", brief)
    if m:
        return float(_WORD_NUMBERS[m.group(1)])
    return None


# Mission keywords to the civilian mission kind they imply. Mission kind shapes
# defaults and notes, never a performance estimate.
_MISSION_WORDS = {
    "inspection": "inspection", "inspect": "inspection",
    "mapping": "mapping", "map": "mapping", "survey": "mapping",
    "surveying": "mapping", "photogrammetr": "mapping", "orthomosaic": "mapping",
    "search": "search and rescue", "rescue": "search and rescue", "sar": "search and rescue",
    "missing": "search and rescue", "survivor": "search and rescue",
    "delivery": "delivery", "deliver": "delivery", "parcel": "delivery",
    "medical": "delivery", "courier": "delivery",
    "spray": "agriculture", "spraying": "agriculture", "seed": "agriculture",
    "seeding": "agriculture", "crop": "agriculture", "agricultur": "agriculture",
}


def _extract_fields(brief: str):
    """
    Pull the few fields a plain-English brief actually states into typed
    VehicleSpec overrides. Returns (overrides, stated_fields, notes, target_hints).
    Everything not returned here is left at its default and reported as an
    assumption by the caller, so nothing load-bearing is ever silently invented.
    target_hints carry optimization targets (e.g. a stated endurance) that are
    goals, not spec inputs.
    """
    text = brief.lower()
    overrides: Dict[str, Any] = {}
    stated: List[str] = []
    notes: List[str] = []
    target_hints: Dict[str, Any] = {}

    # payload mass: kilograms first ("2 kg", "two kilo"), then grams ("600 g")
    payload = _num_before_unit(text, "kg|kilo|kilos|kilogram|kilograms")
    if payload is None:
        grams = _num_before_unit(text, "g|gram|grams|gramme|grammes")
        if grams is not None:
            payload = grams / 1000.0
    if payload is not None:
        overrides["payload_mass_kg"] = round(payload, 4)
        stated.append("payload_mass_kg")

    # rotor count from the vehicle-class word
    for word, n in _ROTOR_WORDS.items():
        if re.search(rf"\b{re.escape(word)}\b", text):
            overrides["n_rotors"] = n
            stated.append("n_rotors")
            break

    # stated endurance is an optimization TARGET, not a spec field
    endurance = _num_before_unit(text, "min|mins|minute|minutes")
    if endurance is not None:
        target_hints["endurance_target_min"] = endurance
        notes.append(f"stated endurance {endurance:g} min taken as an optimization "
                     "target; the flight and rotor engines must validate it")

    # mission range: a tracked input, not a footnote. It defines the aircraft, so
    # it becomes a stated spec field. We do not turn it into an endurance estimate
    # here (that is the engines' job), but we record it so the gap is explicit.
    rng = _num_before_unit(text, "km|kilometer|kilometers|kilometre|kilometres")
    if rng is not None:
        round_trip = bool(re.search(r"round[ -]?trip", text))
        overrides["mission_range_km"] = round(rng, 3)
        stated.append("mission_range_km")
        notes.append(f"stated range {rng:g} km"
                     f"{' (round trip)' if round_trip else ''} recorded as "
                     "mission_range_km; battery_wh is still a default the flight "
                     "and rotor engines must validate against this range")

    # mission kind: shapes defaults (and dispersal for agriculture), never numbers
    for word, kind in _MISSION_WORDS.items():
        if re.search(rf"\b{re.escape(word)}", text):
            target_hints["mission_kind"] = kind
            notes.append(f"mission kind read as '{kind}'")
            if kind == "agriculture":
                overrides["dispersal_mode"] = True
                stated.append("dispersal_mode")
            break

    return overrides, stated, notes, target_hints


def core_propose_spec(brief: str,
                      preset: Optional[str] = None,
                      overrides: Optional[Dict[str, Any]] = None,
                      image_refs: Optional[List[str]] = None) -> dict:
    """
    Translate a plain-language brief (and optionally caller-supplied fields) into
    a valid VehicleSpec, plus an `assumptions` list and a `confidence` value.

    Intake produces an INPUT, never a result, so it carries no engine fidelity.
    It does not estimate performance. The model (Claude) does the language and
    vision parsing and may pass already-extracted fields in `overrides`; this
    function does light extraction from the brief itself, merges the two,
    validates every field against VehicleSpec (reusing _build_spec's field
    check), and records what was stated versus what was assumed so nothing
    load-bearing is silently invented. Vision is intake-only: image_refs are
    noted, not run through the perception engine (that is a separate, validated
    slot and must never be confused with a fuzzy intake guess).
    """
    from platform_spec import VehicleSpec

    parsed, stated, notes, target_hints = _extract_fields(brief or "")

    # caller-supplied overrides win over the brief parse and count as stated.
    merged = dict(parsed)
    if overrides:
        merged.update(overrides)
        stated = sorted(set(stated) | set(overrides))

    # build the spec without the sanity guard yet: a stated payload may exceed the
    # default all-up mass transiently, which the consistency step just below fixes
    # before we validate. (Unknown-field rejection still happens in _build_spec.)
    spec = _build_spec(preset, merged, validate=False)
    spec_dict = spec.to_dict()
    if brief:
        note_blob = "intake brief: " + brief.strip()
        spec_dict["notes"] = (note_blob if not spec_dict.get("notes")
                              else f"{spec_dict['notes']} | {note_blob}")

    # Keep the spec physically consistent. mass_kg is ALL-UP mass, which includes
    # the payload, so the payload can never exceed it. If the brief named a
    # payload heavier than the (still-default) all-up mass, lift the all-up mass
    # to a realistic multirotor value (payload is at most about half of all-up
    # mass) and surface that as an assumption. Without this, a 50 kg payload rides
    # a 4 kg vehicle and every lift engine cheerfully reports "can hover", which is
    # exactly the silent blind spot this platform exists to refuse. We only adjust
    # when the all-up mass was NOT explicitly stated; an explicit mass that
    # contradicts the payload is a real conflict left for the units guard to flag.
    _MAX_PAYLOAD_FRACTION = 0.5
    pl = float(spec_dict.get("payload_mass_kg") or 0.0)
    if pl > 0 and "mass_kg" not in stated:
        min_all_up = round(pl / _MAX_PAYLOAD_FRACTION, 3)
        if min_all_up > spec_dict["mass_kg"]:
            notes.append(
                f"all-up mass raised to {min_all_up} kg so the stated {pl} kg "
                "payload is a realistic share (<=50%) of all-up mass; mass_kg is "
                "all-up and includes payload. Confirm the empty airframe mass.")
            spec_dict["mass_kg"] = min_all_up

    # now that the spec is consistent, apply the same sanity guard every other
    # path uses: a brief that implies a physically impossible vehicle (e.g. a
    # payload past the modelled mass range) is rejected here with a clear message.
    import units
    problems = units.check_spec(spec_dict)
    if problems:
        raise ValueError("spec is not physically sane: " + "; ".join(problems))

    if image_refs:
        notes.append(f"{len(image_refs)} image(s) supplied; vision is intake-only "
                     "and is parsed by the caller, never by the perception engine")

    # assumptions: every field whose value the brief did not state, so the
    # downstream verdict knows exactly which inputs were guessed defaults.
    stated_set = set(stated) | {"name", "notes", "seed"}
    assumptions = [
        {"field": f.name, "value": spec_dict[f.name],
         "reason": "default, not stated in the brief"}
        for f in dataclasses.fields(VehicleSpec)
        if f.name not in stated_set
    ]

    # confidence: the share of the load-bearing fields the brief actually stated.
    # Low by design when most of the spec is defaulted; honest, not flattering.
    key_fields = {"payload_mass_kg", "n_rotors", "mass_kg", "max_thrust_n",
                  "battery_wh", "rotor_radius_m"}
    stated_key = len(key_fields & set(stated))
    confidence = round(stated_key / len(key_fields), 3)

    return {
        "spec": spec_dict,
        "stated_fields": sorted(stated_set - {"name", "notes", "seed"}),
        "assumptions": assumptions,
        "confidence": confidence,
        "target_hints": target_hints,
        "notes": notes,
        "honesty": ("intake translates intent into a typed input only; it "
                    "estimates no performance and carries no engine fidelity. "
                    "Confirm the assumptions before trusting any downstream verdict."),
    }


# --- the spec gate: stop once, and only if a safety-relevant guess remains ----
# The only gate that is sometimes silent. If the brief stated the load-bearing,
# human-answerable fields, the platform proceeds without a word. If it had to
# guess one of them, it asks a single short round and nothing more.
_SAFETY_RELEVANT_QUESTIONS = {
    "payload_mass_kg": "What does it carry (payload mass)? Sizing, lift, and "
                       "structure all depend on it.",
    "n_rotors": "What airframe class / how many rotors (quad, hex, octo)? It sets "
                "the lift and structural layout.",
}


def core_spec_gate(brief: str,
                   preset: Optional[str] = None,
                   overrides: Optional[Dict[str, Any]] = None) -> dict:
    """
    Decide whether a single clarification round is needed before the autonomous
    run. If a safety-relevant, human-answerable field was guessed rather than
    stated, return one short set of questions; otherwise proceed silently. This
    is the spec gate from the product flow: ask once, only if it has to.
    """
    intake = core_propose_spec(brief, preset, overrides)
    stated = set(intake["stated_fields"])

    questions = []
    for field, prompt in _SAFETY_RELEVANT_QUESTIONS.items():
        if field not in stated:
            questions.append({
                "field": field,
                "question": prompt,
                "assumed_default": intake["spec"][field],
            })

    needs = len(questions) > 0
    return {
        "needs_clarification": needs,
        "proceed": not needs,
        "questions": questions,
        "intake": intake,
        "message": ("Proceeding: the brief stated the safety-relevant fields."
                    if not needs else
                    "One short round before I run: a safety-relevant field is "
                    "still a guess. Answer these (or accept the defaults) and I "
                    "continue end to end."),
    }


def core_guided_intake(brief: str,
                       preset: Optional[str] = None,
                       overrides: Optional[Dict[str, Any]] = None,
                       top_n: int = 5,
                       n_scenarios: int = 12) -> dict:
    """
    Turn confidence from a number you stare at into a lever you can pull. Reads
    the brief, runs a sensitivity pass over the assumed fields, and returns only
    the few high-leverage ones worth confirming (with their current default and
    how much they move the result), so a user can raise confidence in about five
    questions instead of forty.
    """
    from robustness import rank_assumptions
    from score import Targets

    intake = core_propose_spec(brief, preset, overrides)
    mission = intake.get("target_hints", {}).get("mission_kind", "delivery")
    assumed = [a["field"] for a in intake["assumptions"]]

    ranked = rank_assumptions(intake["spec"], assumed,
                              targets=Targets.for_mission(mission),
                              n_scenarios=int(n_scenarios))

    leverage = {r["field"]: r["fitness_swing"] for r in ranked["ranked"]}
    ask = ranked["high_leverage_fields"][:int(top_n)]
    questions = [{
        "field": f,
        "current_default": intake["spec"][f],
        "fitness_swing": leverage.get(f, 0.0),
        "question": f"Confirm or correct '{f}' (now {intake['spec'][f]}); it moves "
                    f"the result by about {leverage.get(f, 0.0)} in fitness.",
    } for f in ask]

    return {
        "mission": mission,
        "confidence": intake["confidence"],
        "questions": questions,
        "ranked_assumptions": ranked["ranked"],
        "message": (f"Confirm these {len(questions)} high-leverage fields to raise "
                    "confidence the fastest; the rest barely move the result."),
    }


# --- core functions (testable without the MCP transport) ---------------------
def core_list_presets() -> dict:
    """List the built-in vehicle presets and the headline knobs of each."""
    from platform_spec import ACCURATE_VEHICLE, POOR_VEHICLE

    def headline(v) -> dict:
        d = v.to_dict()
        return {
            "name": d["name"],
            "mass_kg": d["mass_kg"],
            "payload_mass_kg": d["payload_mass_kg"],
            "max_thrust_n": d["max_thrust_n"],
            "battery_wh": d["battery_wh"],
            "notes": d["notes"],
        }

    return {
        "presets": [headline(ACCURATE_VEHICLE), headline(POOR_VEHICLE)],
        "aliases": _PRESET_ALIASES,
        "note": ("pass a preset name (or alias) to any tool, with an optional "
                 "overrides dict to change individual fields"),
    }


def core_fidelity_report() -> dict:
    """
    Report the trust state of every engine slot: its fidelity, whether it is a
    real integrated model or a stub, and what it does not model. This is the
    map an agent should read before believing any verdict.
    """
    import fidelity

    engines = {}
    for name, e in fidelity.REGISTRY.items():
        engines[name] = {
            "fidelity": e.fidelity,
            "status": e.status,
            "model": e.model,
            "not_modeled": list(e.not_modeled),
        }
    all_names = list(fidelity.REGISTRY)
    return {
        "engines": engines,
        "floor_all_slots": fidelity.floor(all_names),
        "floor_integrated_only": fidelity.floor(all_names, integrated_only=True),
        "scale": {
            "0.0": "not integrated, a stub, no trustworthy number",
            "0.3": "placeholder / heuristic, shape only",
            "0.5": "reduced-order closed form",
            "0.6": "reduced-order time-stepped",
            "0.8": "validated mid-fidelity open engine",
            "1.0": "high-fidelity, validated against data or hardware",
        },
    }


def core_evaluate_design(preset: Optional[str] = None,
                         overrides: Optional[Dict[str, Any]] = None,
                         run_id: Optional[str] = None) -> dict:
    """
    Run one spec through every engine that can handle it and return the unified,
    per-engine report (the orchestrator's output). This is the main "test this
    design" call. The report's per-engine min_fidelity says how far each verdict
    can be trusted; stub slots report honestly as NOT VALIDATED.
    """
    from orchestrator import evaluate

    spec = _build_spec(preset, overrides)
    report = evaluate(spec, run_id=run_id)
    report["spec"] = spec.to_dict()
    return report


def core_score_design(preset: Optional[str] = None,
                      overrides: Optional[Dict[str, Any]] = None,
                      n_scenarios: int = 64) -> dict:
    """
    Score one design fast across a scenario set: robustness, accuracy,
    endurance, and mass reduced to one fitness, stamped with the fidelity floor
    of the engines that produced it. This is the reduced-order breadth path, not
    a high-fidelity verdict.
    """
    from score import score_design, Targets
    from scenarios import generate_scenarios

    spec = _build_spec(preset, overrides)
    scs = generate_scenarios(n=int(n_scenarios), seed=spec.seed)
    result = score_design(spec.to_dict(), scs, Targets())
    result["spec_name"] = spec.name
    return result


def core_optimize_design(preset: str = "poor",
                         overrides: Optional[Dict[str, Any]] = None,
                         n_scenarios: int = 32,
                         population: int = 12,
                         generations: int = 4,
                         elite: int = 4) -> dict:
    """
    Run the design-test-iterate loop: start from a base spec, evolve a
    population of designs against the scenario set, and return the best design
    plus a leaderboard, fitness history, and fidelity floor.

    The result is only as trustworthy as its fidelity_floor. The intended
    workflow is to take the top survivors and re-run them through
    evaluate_design (and, once those engines are real, the contact / structural
    / multibody slots) before trusting any of it. An optimizer will gladly
    exploit anything a cheap model fails to see.
    """
    from optimize import optimize, DESIGN_SPACE
    from score import Targets

    spec = _build_spec(preset, overrides)
    return optimize(
        spec.to_dict(), DESIGN_SPACE, Targets(),
        n_scenarios=int(n_scenarios), population=int(population),
        generations=int(generations), elite=int(elite),
        seed=spec.seed, verbose=False,
    )


# --- the factory gate: what must be proven before a design can ship ----------
# The flight-critical failure modes and the engine that bears on each. The
# package refuses a "production" stamp unless every one of these is covered by an
# integrated engine at or above the agreed threshold. This is the same honesty
# rule as the scorer, applied at the output: the product's headline feature is
# that it will tell you no.
FLIGHT_CRITICAL = {
    "lift / hover": "rotor",
    "flight feasibility": "flight",
    "airframe structure": "structural",
    "landing / contact": "contact",
}

# Mission-critical (not airworthiness-gating) coverage. Named in the report so a
# gap is never silent, but a stub here yields "prototype" guidance, not a hard
# airworthiness refusal the way a flight-critical stub does.
MISSION_COVERAGE = {
    "landing-zone perception": "perception",
    "ground handling": "multibody",
}

# The agreed calibrated confidence floor for a production stamp. 0.8 is the
# honest bar for flying near people: a reduced-order 0.5 model is not enough to
# call something production ready. Reaching 0.8 requires validating each engine
# against real measurements (see the evidence ladder), which is what turns the
# physical-test list into a ladder rather than a wall. Pass a lower threshold
# only with eyes open.
PRODUCTION_THRESHOLD = 0.8

# The physical test that closes the gap for each engine, with a rough TEST cost
# in USD. Simulation never certifies hardware; this is the precise list, and
# price, the founder must still face. Order-of-magnitude planning figures.
_PHYSICAL_TEST = {
    "rotor": ("bench thrust-vs-rpm sweep on the chosen motor and propeller", 2000),
    "flight": ("instrumented hover and endurance flight test", 5000),
    "structural": ("static proof-load test of an arm, pulled toward failure", 4000),
    "contact": ("instrumented drop and landing test at the rated descent rate", 6000),
    "perception": ("flight test of landing-zone detection in the real environment", 8000),
    "multibody": ("ground-handling test on the intended terrain", 5000),
    "airdrop": ("instrumented release and landing-accuracy trial", 3000),
}

# The engineering cost to build or upgrade each engine to the production bar.
# Integrating a missing engine, or raising a reduced-order one to a validated
# model (FEA, a contact solver, a real detector), is engineering work, not just a
# test. This is what makes "integrate a contact engine" honest about its price.
_INTEGRATION_COST = {
    "rotor": 0,            # already a validated open engine
    "flight": 8000,        # raise momentum theory toward a validated model
    "structural": 20000,   # closed-form to a real FEA solve
    "contact": 25000,      # closed-form to a MuJoCo contact solve
    "perception": 45000,   # SimGate synthetic to PX4 SITL + Gazebo + detector
    "multibody": 30000,    # build the Project Chrono ground/terramechanics engine
    "airdrop": 6000,
}


def _test_for(engine: str) -> Tuple[str, int]:
    return _PHYSICAL_TEST.get(engine, ("physical validation test", 5000))


def _coverage_row(engine: str, threshold: float) -> dict:
    """The trust state of one engine, read from the registry (single source)."""
    import fidelity
    entry = fidelity.get(engine)
    fid = entry.fidelity if entry else 0.0
    integrated = bool(entry and fidelity.is_integrated(engine))
    return {
        "engine": engine,
        "fidelity": fid,
        "integrated": integrated,
        "covered": integrated and fid >= threshold,
        "calibrated": bool(entry and entry.calibrated_on),
        "calibration": (entry.calibration_note if entry else None),
    }


def core_design_report(preset: Optional[str] = None,
                       overrides: Optional[Dict[str, Any]] = None,
                       run_id: Optional[str] = None,
                       n_scenarios: int = 32,
                       mission: str = "delivery") -> dict:
    """
    A plain-language readiness report for one design: the spec sheet, every
    engine's verdict, the fitness with its confidence and uncovered dimensions,
    and the fidelity floor. The mission shapes which headline metrics lead, so a
    mapping report leads with coverage and ground sample distance, not landing
    accuracy. Pure formatting over data the platform already produces.
    """
    from orchestrator import evaluate
    from score import score_design, Targets
    from scenarios import generate_scenarios
    from mission import headline_for

    from conformal import conformal_half_width

    spec = _build_spec(preset, overrides)
    report = evaluate(spec, run_id=run_id)
    scored = score_design(spec.to_dict(),
                          generate_scenarios(n=int(n_scenarios), seed=spec.seed),
                          Targets.for_mission(mission))

    # Layer E: a calibrated accuracy interval from the per-scenario residuals.
    # Self-calibrated against simulation scatter here; real drop data would make
    # it a hardware-validated interval. Coverage is the conformal guarantee.
    errors = scored.get("residuals", {}).get("landing_error_m", [])
    intervals = {}
    if errors:
        h90 = conformal_half_width(errors, 0.9)
        intervals["landing_accuracy_m"] = {
            "within": round(float(h90), 1),
            "coverage": 0.9,
            "n_calibration": len(errors),
            "note": ("90 percent of simulated drops land within this radius of the "
                     "target; self-calibrated against simulation scatter, not yet "
                     "validated against real drop data"),
        }

    # mission-relevant headline numbers, pulled from the objectives
    obj = scored["objectives"]
    mission_metrics = {}
    for key in headline_for(mission):
        if key == "landing accuracy":
            mission_metrics["landing accuracy"] = f"{obj['mean_error_m']} m mean error"
        elif key == "coverage rate" and obj.get("coverage_rate_km2_h") is not None:
            mission_metrics["coverage rate"] = f"{obj['coverage_rate_km2_h']} km2/h"
        elif key == "ground sample distance" and obj.get("ground_sample_distance_cm") is not None:
            mission_metrics["ground sample distance"] = f"{obj['ground_sample_distance_cm']} cm/px"
        elif key == "endurance":
            mission_metrics["endurance"] = f"{obj['endurance_min']} min"
        elif key == "mass fraction":
            mission_metrics["mass fraction"] = f"{scored['goodness'].get('mass', 0)}"
        elif key == "can hover":
            mission_metrics["can hover"] = scored["can_hover"]

    return {
        "spec": spec.to_dict(),
        "mission": mission,
        "mission_metrics": mission_metrics,
        "headline": report["headline"],
        "engines": report["engines"],
        "fitness": scored["fitness"],
        "confidence": scored["confidence"],
        "fidelity_floor": scored["fidelity_floor"],
        "can_hover": scored["can_hover"],
        "hover": scored["hover"],
        "structural": scored.get("structural"),
        "survey": scored.get("survey"),
        "calibrated_intervals": intervals,
        "uncovered_dimensions": scored["uncovered_dimensions"],
        "run_id": report["run_id"],
        "readiness": (
            f"Design '{spec.name}' for a {mission} mission scores fitness "
            f"{scored['fitness']} at a fidelity floor of {scored['fidelity_floor']}. "
            f"{'It can hover. ' if scored['can_hover'] else 'It cannot hover. '}"
            f"Mission metrics: "
            f"{', '.join(f'{k} {v}' for k, v in mission_metrics.items()) or 'none'}. "
            f"Uncovered failure modes: "
            f"{', '.join(scored['uncovered_dimensions']) or 'none'}. "
            "These numbers are reduced-order simulation, not flight clearance."),
        "honesty": ("this is rigor of process plus an explicit gap list, not an "
                    "airworthiness certificate; see package() for the gate and "
                    "the physical tests still required"),
    }


def _bill_of_materials(spec: dict) -> List[dict]:
    """A first-cut BOM from the validated spec. Low fidelity, labelled as such."""
    n = int(spec["n_rotors"])
    return [
        {"item": "motor", "qty": n,
         "spec": f"rated above {spec['max_thrust_n'] / max(n, 1):.0f} N thrust each"},
        {"item": "propeller", "qty": n,
         "spec": f"radius {spec['rotor_radius_m']} m, {spec['n_blades']} blades"},
        {"item": "battery", "qty": 1, "spec": f"{spec['battery_wh']} Wh usable"},
        {"item": "arm / boom", "qty": n,
         "spec": (f"tube OD {spec['arm_outer_diameter_m'] * 1000:.0f} mm, "
                  f"wall {spec['arm_wall_thickness_m'] * 1000:.1f} mm, "
                  f"yield {spec['material_yield_mpa']:.0f} MPa material")},
        {"item": "frame core / hub", "qty": 1, "spec": "carries the arms and payload"},
        {"item": "flight controller + ESCs", "qty": 1, "spec": "sized to the motors"},
        {"item": "payload mechanism", "qty": 1,
         "spec": f"{spec['payload_mass_kg']} kg capacity"},
    ]


def core_package(preset: Optional[str] = None,
                 overrides: Optional[Dict[str, Any]] = None,
                 run_id: Optional[str] = None,
                 threshold: float = PRODUCTION_THRESHOLD) -> dict:
    """
    The factory package with the refusal gate. Emits a BOM and parameter table
    now (CAD via a parametric kernel is later work), and stamps the bundle
    "production" only when every flight-critical failure mode is covered by an
    integrated engine at or above `threshold`. Otherwise it stamps
    "prototype, for review" and names exactly which engines are still stubs and
    which physical tests must be run before manufacture. It will tell you no.
    """
    spec = _build_spec(preset, overrides)
    spec_dict = spec.to_dict()

    critical = {mode: _coverage_row(eng, threshold)
                for mode, eng in FLIGHT_CRITICAL.items()}
    mission = {mode: _coverage_row(eng, threshold)
               for mode, eng in MISSION_COVERAGE.items()}

    uncovered_critical = sorted(
        row["engine"] for row in critical.values() if not row["covered"])
    uncovered_mission = sorted(
        row["engine"] for row in mission.values() if not row["covered"])

    # Eligibility is the coverage gate. It is NOT a production stamp: on its own
    # the platform only ever returns "prototype, for review". Production requires
    # a recorded human sign-off (authorize.py). The system proposes; a person commits.
    is_production_eligible = len(uncovered_critical) == 0
    stamp = "prototype, for review"

    # the precise list of blocked items, each split into the engineering cost to
    # build/upgrade the engine plus the physical test cost: the true cost to
    # clearance, not test dollars alone.
    required_tests = []
    for mode, row in {**critical, **mission}.items():
        eng = row["engine"]
        action, test_cost = _test_for(eng)
        needs_model_work = (not row["integrated"]) or (row["fidelity"] < threshold)
        integration_cost = _INTEGRATION_COST.get(eng, 10000) if needs_model_work else 0
        if not row["integrated"]:
            desc = f"integrate a {eng} engine, then run the {action}"
        elif row["fidelity"] < threshold:
            desc = (f"{eng} is modelled at fidelity {row['fidelity']} (below the "
                    f"{threshold} bar); raise it to a validated model and run the {action}")
        else:
            desc = (f"{eng} is at fidelity {row['fidelity']} but not yet validated "
                    f"against hardware; run the {action}")
        required_tests.append({
            "mode": mode, "engine": eng, "action": desc,
            "integration_cost_usd": integration_cost,
            "test_cost_usd": test_cost,
            "est_cost_usd": integration_cost + test_cost,
        })
    est_integration_cost = sum(t["integration_cost_usd"] for t in required_tests)
    est_test_cost = sum(t["test_cost_usd"] for t in required_tests)
    est_total_cost = est_integration_cost + est_test_cost

    return {
        "spec_name": spec.name,
        "stamp": stamp,
        "is_production_eligible": is_production_eligible,
        "threshold": threshold,
        "flight_critical": critical,
        "mission_coverage": mission,
        "uncovered_critical_modes": uncovered_critical,
        "uncovered_mission_modes": uncovered_mission,
        "bill_of_materials": _bill_of_materials(spec_dict),
        "parameter_table": {
            "mass_kg": spec_dict["mass_kg"],
            "payload_mass_kg": spec_dict["payload_mass_kg"],
            "max_thrust_n": spec_dict["max_thrust_n"],
            "n_rotors": spec_dict["n_rotors"],
            "rotor_radius_m": spec_dict["rotor_radius_m"],
            "battery_wh": spec_dict["battery_wh"],
            "arm_outer_diameter_m": spec_dict["arm_outer_diameter_m"],
            "material_yield_mpa": spec_dict["material_yield_mpa"],
        },
        "required_physical_tests": required_tests,
        "est_integration_cost_usd": est_integration_cost,
        "est_test_cost_usd": est_test_cost,
        "est_total_cost_usd": est_total_cost,
        "honesty": (
            "this is a 'prototype, for review' package; the platform never stamps "
            "production on its own. "
            + ("Every flight-critical mode is covered above threshold, so it is "
               "ELIGIBLE for production once a named human signs off "
               "(authorize_production) and the physical tests above are run."
               if is_production_eligible else
               "It is NOT eligible for production: the flight-critical modes above "
               "are still stubs or below threshold. Integrate and validate them "
               "first; the gate does not bend.")),
    }


def core_submit_evidence(engine: str,
                         predicted: List[float],
                         measured: List[float],
                         dataset: str,
                         source: str,
                         approver: str,
                         note: str = "") -> dict:
    """
    Attach a real measurement to an engine so its fidelity can climb from
    evidence (human-gated, named approver required). This is the rung on the
    ladder that turns a $30k physical test into a higher fidelity floor.
    """
    from evidence import submit_evidence
    return submit_evidence(engine, predicted, measured, dataset, source, approver)


def core_authorize_production(run_id: str, approver: str,
                             preset: Optional[str] = None,
                             overrides: Optional[Dict[str, Any]] = None,
                             note: str = "", date: Optional[str] = None,
                             threshold: float = PRODUCTION_THRESHOLD) -> dict:
    """
    Record a named human's decision to move a design to production. Recomputes
    eligibility from the package gate (a signature cannot override unmodelled
    risk) and writes the decision to the audit log either way.
    """
    from authorize import authorize_production

    pkg = core_package(preset, overrides, run_id, threshold)
    return authorize_production(
        run_id=run_id, approver=approver,
        is_eligible=pkg["is_production_eligible"],
        uncovered_critical=pkg["uncovered_critical_modes"],
        note=note, date=date,
    )


# --- the autonomous run: one line in, a checked result out -------------------
def core_run_design(brief: str,
                    preset: str = "parcel",
                    overrides: Optional[Dict[str, Any]] = None,
                    answers: Optional[Dict[str, Any]] = None,
                    n_scenarios: int = 24,
                    population: int = 12,
                    generations: int = 5,
                    approver: Optional[str] = None,
                    threshold: float = PRODUCTION_THRESHOLD) -> dict:
    """
    The whole product from one line of intent. It reads the brief, fills in the
    rest, and stops exactly once: if a safety-relevant field is still a guess and
    no answers are supplied, it returns the spec gate's questions and nothing
    more. Given a clear brief (or the answers), it runs the autonomous middle
    (optimize, then self-check and stress-test the winner), produces a readable
    report and a "prototype, for review" package, and, only if a named approver
    is passed and the design is eligible, records a production sign-off.
    """
    from optimize import optimize_multistart, DESIGN_SPACE
    from score import Targets
    from verify import verify_design

    merged = dict(overrides or {})
    if answers:
        merged.update(answers)

    # 1. spec gate: ask once, only if it has to ------------------------------
    # The gate fires only when it has NEVER been asked (answers is None). Once the
    # caller has seen the gate and re-invokes with an answers dict, we proceed,
    # even if that dict is empty: an empty answers dict means "I saw the question
    # and chose to accept the defaults," not "ask me again." This is what makes
    # the gate stop exactly once instead of looping when defaults are accepted.
    gate = core_spec_gate(brief, preset, merged or None)
    if gate["needs_clarification"] and answers is None:
        return {"stage": "spec_gate", "awaiting_answers": True,
                "questions": gate["questions"], "message": gate["message"],
                "intake": gate["intake"]}

    intake = gate["intake"]
    hints = intake.get("target_hints", {})
    mission_kind = hints.get("mission_kind", "delivery")
    extra = ({"endurance_target_min": float(hints["endurance_target_min"])}
             if "endurance_target_min" in hints else {})
    # the mission read at intake now shapes the objective: mapping optimizes for
    # coverage and ground sample distance, delivery for landing accuracy.
    targets = Targets.for_mission(mission_kind, **extra)

    # 2. autonomous middle: explore designs, judge convergence by restart -----
    # Optimize the design the BRIEF described, not the bare preset. The brief is
    # parsed at intake (payload, rotor count, the payload-consistent all-up mass),
    # so feed those stated fields in as the optimization base. Before this, the
    # parse drove only the report while the optimizer silently ran the preset, so
    # a 50 kg request was designed and reported as a 3 kg drone. We forward only
    # the brief-stated scalar fields plus the resolved all-up mass, leaving the
    # vector/None fields (wind, drop_zone, footage) to the preset.
    brief_fields = set(intake.get("stated_fields", [])) | {"mass_kg"}
    brief_overrides = dict(merged or {})
    brief_overrides.update({k: intake["spec"][k] for k in brief_fields
                            if k in intake["spec"]
                            and isinstance(intake["spec"][k], (int, float))})
    base = _build_spec(preset, brief_overrides or None)
    opt = optimize_multistart(base.to_dict(), DESIGN_SPACE, targets,
                              restarts=3, n_scenarios=int(n_scenarios),
                              population=int(population),
                              generations=int(generations), seed=base.seed)
    best = opt["best_design"]
    hist = opt["fitness_history"]
    converged = opt["converged"]

    # 3. self-check: re-derive and stress-test the winner before showing it ---
    verification = verify_design(best, targets, n_scenarios=int(n_scenarios))

    # 4. readable result + factory package on the WINNER (not the preset) -----
    report = core_design_report(overrides=best, n_scenarios=int(n_scenarios),
                                mission=mission_kind)
    pkg = core_package(overrides=best, run_id=report["run_id"], threshold=threshold)

    # 5. the production edge: only a named human, only if eligible ------------
    signoff = None
    if approver:
        signoff = core_authorize_production(report["run_id"], approver,
                                            overrides=best, threshold=threshold)

    return {
        "stage": "complete",
        "brief": brief,
        "intake": intake,
        "optimization": {
            "fitness_history": hist,
            "fitness_band": opt["fitness_band"],
            "estimated_ceiling": opt["estimated_ceiling"],
            "restart_bests": opt["restart_bests"],
            "converged": converged,
            "best_genome": opt["best_genome"],
            "scored_designs": opt["scored_designs"] * len(opt["restart_bests"]),
            "note": opt["convergence_note"],
        },
        "verification": verification,
        "report": report,
        "package": pkg,
        "signoff": signoff,
        "headline": (
            f"{report['readiness']} "
            f"Fitness {opt['fitness_band']['mean']} "
            f"(band {opt['fitness_band']['low']} to {opt['fitness_band']['high']}, "
            f"ceiling ~{opt['estimated_ceiling']}); {opt['convergence_note']}. "
            f"Package stamp: {pkg['stamp']}"
            f"{' (eligible for production pending sign-off)' if pkg['is_production_eligible'] else ''}."),
    }


# --- shared notes: the cross-chat context layer -------------------------------
# This is the sync feature: a small notes board that every teammate's MCP
# server reads from and writes to, so a fact one person's chat learns shows up
# for everyone else's. See notes.py for the honesty discipline (it never claims
# a note reached the team when it only landed locally). Imported lazily so a
# server with no notes.db yet still starts fine.
def core_post_note(text: str, tag: str = "general", author: str = "unknown") -> dict:
    """Post one note to the shared board. Raises if a remote brain is configured
    but unreachable, rather than silently writing only-local and calling it shared."""
    import notes
    return notes.post_note(text, tag, author)


def core_get_notes(tag: Optional[str] = None, since: Optional[float] = None) -> dict:
    """Read the shared board, optionally filtered by tag or a since timestamp."""
    import notes
    return notes.get_notes(tag, since)


def core_get_research(since: Optional[float] = None) -> dict:
    """Read everything in the research channel/board (both quick research
    notes and longer writeups), regardless of which of the two tags posted it."""
    import notes
    return notes.get_research(since)


def core_sync_status() -> dict:
    """
    Report whether this server is actually connected to a shared brain right
    now (DTI_BRAIN_URL set and reachable), or only writing notes locally. Call
    this before assuming a note reached the rest of the team.
    """
    import notes
    return notes.sync_status()


# --- shared-brain context sync: the automatic Claude Code hook stream --------
# The three tools below are the on-demand escape hatch for the automatic
# push/pull loop the hook scripts run. The loop itself does NOT go through
# these tools (see scripts/pull_context.py and push_context.py), because
# section 6.4 of the brief is specific: the hooks are the deterministic path,
# these MCP tools are the "the digest is not enough, let me actually dig" path
# for a person who wants to read past the auto-injected window or flag
# something deliberately outside the auto-summary stream.
def core_post_manual_note(text: str, user: str = "unknown",
                          kind: str = "manual_note") -> dict:
    """
    Deliberately flag one entry to the shared brain, distinct from the
    automatic turn summaries the Stop hook posts. Use this when the person
    wants a specific decision, fact, or note to persist as its own entry
    rather than as part of the "USER: ... CLAUDE: ..." pair the Stop hook
    would produce.
    """
    import context
    return context.post_context(user, kind, text)


def core_get_full_context(since: Optional[float] = None,
                          user: Optional[str] = None) -> dict:
    """
    Read everything in the shared brain, optionally filtered to entries
    newer than a since timestamp or to one user's entries. The escape
    hatch for when the hook-injected digest is not enough and the person
    wants to dig into the full history.
    """
    import context
    return context.get_context(since=since, user=user)


def core_context_sync_status() -> dict:
    """
    Report the shared-brain context sync mode (remote if DTI_BRAIN_URL is
    set and answers, else local) and whether a configured remote brain is
    actually reachable. Distinct from core_sync_status, which reports on
    the notes.py / Slack channel; this reports on the context.py / /context
    endpoint that the auto push/pull hooks use.
    """
    import context
    return context.sync_status()


# --- MCP transport layer (thin) ----------------------------------------------
def build_server():
    """
    Build the FastMCP server. Imported lazily so the core_* functions above can
    be tested without the mcp package installed. Install it with the optional
    extra:  pip install -e ".[serve]"   (or  pip install mcp).
    """
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("drone-dti")

    @server.tool()
    def run_design(brief: str,
                   preset: str = "parcel",
                   overrides: Optional[Dict[str, Any]] = None,
                   answers: Optional[Dict[str, Any]] = None,
                   approver: Optional[str] = None) -> dict:
        """
        One line in, a checked result out. Reads the brief, stops once only if a
        safety-relevant field is still a guess (returns the questions), then runs
        the whole cycle autonomously: optimize, self-check and stress-test the
        winner, and produce a readable report plus a "prototype, for review"
        package. Pass `answers` to resolve the gate, `approver` to record a
        production sign-off when eligible. The platform never ships production on
        its own.
        """
        return core_run_design(brief, preset, overrides, answers, approver=approver)

    @server.tool()
    def spec_gate(brief: str,
                  preset: Optional[str] = None,
                  overrides: Optional[Dict[str, Any]] = None) -> dict:
        """
        The spec gate alone: turn a brief into a spec and report whether one short
        clarification round is needed (a safety-relevant field was guessed) or the
        run can proceed silently.
        """
        return core_spec_gate(brief, preset, overrides)

    @server.tool()
    def guided_intake(brief: str,
                      preset: Optional[str] = None,
                      overrides: Optional[Dict[str, Any]] = None,
                      top_n: int = 5) -> dict:
        """
        Return only the few high-leverage assumed fields worth confirming, ranked
        by how much each moves the result, so the user can raise confidence in
        about five questions instead of forty.
        """
        return core_guided_intake(brief, preset, overrides, top_n)

    @server.tool()
    def submit_evidence(engine: str, predicted: List[float], measured: List[float],
                        dataset: str, source: str, approver: str) -> dict:
        """
        Attach a real measurement (bench sweep, flight log, drop test) to an
        engine so its fidelity climbs from evidence. Human-gated: a named approver
        and a source are required. This is how the physical-test list becomes a
        ladder, each test raising the engine it covers toward the production bar.
        """
        return core_submit_evidence(engine, predicted, measured, dataset, source, approver)

    @server.tool()
    def authorize_production(run_id: str, approver: str,
                            preset: Optional[str] = None,
                            overrides: Optional[Dict[str, Any]] = None,
                            note: str = "") -> dict:
        """
        Record a named human's sign-off to move a design to production. Refuses
        (and still records the refusal) if a flight-critical mode is uncovered;
        the gate does not bend for a signature.
        """
        return core_authorize_production(run_id, approver, preset, overrides, note)

    @server.tool()
    def propose_spec(brief: str,
                     preset: Optional[str] = None,
                     overrides: Optional[Dict[str, Any]] = None,
                     image_refs: Optional[List[str]] = None) -> dict:
        """
        Turn a plain-language brief (e.g. "a quad that carries a 2 kg medical
        parcel 10 km and lands on a rooftop pad") into a valid, typed VehicleSpec
        plus the list of assumptions and a confidence value. Intake only: it
        estimates no performance and carries no engine fidelity. Pass any fields
        you have already parsed in overrides; image_refs are intake-only.
        """
        return core_propose_spec(brief, preset, overrides, image_refs)

    @server.tool()
    def list_presets() -> dict:
        """List the built-in civilian-drone presets and their headline knobs."""
        return core_list_presets()

    @server.tool()
    def fidelity_report() -> dict:
        """Report every engine's fidelity, integration status, and limits."""
        return core_fidelity_report()

    @server.tool()
    def evaluate_design(preset: Optional[str] = None,
                        overrides: Optional[Dict[str, Any]] = None,
                        run_id: Optional[str] = None) -> dict:
        """
        Test one drone design through every engine and return the unified
        per-engine report. Start from a preset (e.g. "parcel" or "ag") and pass
        overrides to change individual spec fields.
        """
        return core_evaluate_design(preset, overrides, run_id)

    @server.tool()
    def score_design(preset: Optional[str] = None,
                     overrides: Optional[Dict[str, Any]] = None,
                     n_scenarios: int = 64) -> dict:
        """
        Score one design fast across many scenarios (robustness, accuracy,
        endurance, mass) into one fitness, stamped with its fidelity floor.
        """
        return core_score_design(preset, overrides, n_scenarios)

    @server.tool()
    def optimize_design(preset: str = "poor",
                        overrides: Optional[Dict[str, Any]] = None,
                        n_scenarios: int = 32,
                        population: int = 12,
                        generations: int = 4,
                        elite: int = 4) -> dict:
        """
        Run the design-test-iterate loop from a base spec and return the best
        design, a leaderboard, the fitness history, and the fidelity floor.
        """
        return core_optimize_design(preset, overrides, n_scenarios,
                                    population, generations, elite)

    @server.tool()
    def design_report(preset: Optional[str] = None,
                      overrides: Optional[Dict[str, Any]] = None,
                      run_id: Optional[str] = None,
                      n_scenarios: int = 32) -> dict:
        """
        A plain-language readiness report for one design: spec sheet, per-engine
        verdicts, fitness with confidence and uncovered failure modes, and the
        fidelity floor. Rigor of process plus an honest gap list, not a clearance.
        """
        return core_design_report(preset, overrides, run_id, n_scenarios)

    @server.tool()
    def package(preset: Optional[str] = None,
                overrides: Optional[Dict[str, Any]] = None,
                run_id: Optional[str] = None,
                threshold: float = PRODUCTION_THRESHOLD) -> dict:
        """
        Emit the factory package (BOM + parameter table) and apply the refusal
        gate. Stamps "production" only when every flight-critical failure mode is
        covered by an integrated engine above the threshold; otherwise stamps
        "prototype, for review" and names the stubs and the physical tests still
        required. It will tell you no.
        """
        return core_package(preset, overrides, run_id, threshold)

    @server.tool()
    def post_note(text: str, tag: str = "general", author: str = "unknown") -> dict:
        """
        Post one note to the shared team board (a decision, a contact, a status
        update, a run worth flagging). If SLACK_BOT_TOKEN and SLACK_CHANNEL_ID are
        set, this posts straight to that Slack channel and every teammate's
        get_notes sees it immediately (and so does a human just scrolling Slack).
        Else if DTI_BRAIN_URL is set and reachable, it goes to the hosted REST
        brain instead. If neither is set, this only writes to this machine's
        local notes.db, and the result says so plainly. Check sync_status if you
        need to know which mode you're in before relying on it.

        Two tags route to a separate research channel automatically instead of
        the main one: "research" for a quick finding, "research-writeup" for a
        longer analysis. Use one of those any time you and the person do actual
        research or analysis together, in the same turn it happens, without
        waiting to be asked; see get_research to read that channel back.
        """
        return core_post_note(text, tag, author)

    @server.tool()
    def get_notes(tag: Optional[str] = None, since: Optional[float] = None) -> dict:
        """
        Read the shared team board (Slack, the hosted REST brain, or local,
        whichever is configured), optionally filtered by tag (e.g. "contacts",
        "decisions", "projects", "research", "research-writeup") or by a since
        timestamp (unix seconds) to catch only what's new since you last
        checked. In Slack mode this reads the real channel history and quietly
        skips ordinary messages that are not in note format. For "research" or
        "research-writeup" this automatically reads the dedicated research
        channel if one is configured.
        """
        return core_get_notes(tag, since)

    @server.tool()
    def get_research(since: Optional[float] = None) -> dict:
        """
        Read everything in the research channel/board, both quick research
        notes and longer writeups, in one call, regardless of which of the two
        tags posted each one. Use this instead of get_notes when you just want
        "everything the team has found so far," rather than filtering by
        exactly one tag.
        """
        return core_get_research(since)

    @server.tool()
    def sync_status() -> dict:
        """
        Report which shared-brain mode is active right now (slack, remote, or
        local-only) and whether it is actually reachable. Always check this once
        at the start of a session before trusting that post_note reaches the
        rest of the team.
        """
        return core_sync_status()

    @server.tool()
    def post_manual_note(text: str, user: str = "unknown",
                         kind: str = "manual_note") -> dict:
        """
        Deliberately flag one entry into the shared-brain context stream
        (the one Claude Code's Stop hook posts automatic turn summaries to),
        distinct from those auto-summaries. Use this when you and the person
        want a specific decision, fact, or note to persist as its own entry
        rather than mixed into the "USER/CLAUDE" pair the Stop hook produces.
        """
        return core_post_manual_note(text, user, kind)

    @server.tool()
    def get_full_context(since: Optional[float] = None,
                         user: Optional[str] = None) -> dict:
        """
        Read the whole shared-brain context stream (turn summaries + any
        manual notes), optionally filtered by since timestamp (unix seconds)
        or by exactly one user. The escape hatch for when the auto-injected
        pull digest is not enough and you actually want to dig.
        """
        return core_get_full_context(since, user)

    @server.tool()
    def context_sync_status() -> dict:
        """
        Report whether the shared-brain context stream is remote (DTI_BRAIN_URL
        set and reachable) or local-only, distinct from sync_status which
        reports on the notes.py / Slack channel. Check this if the auto-pull
        digest looks silent to confirm the brain URL is set and answers.
        """
        return core_context_sync_status()

    return server


if __name__ == "__main__":
    build_server().run()
