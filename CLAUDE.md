# CLAUDE.md

Context and working agreement for the AI collaborator on this repo. Read
`KICKOFF.md` first for how to onboard; this file is the standing reference.

---

## Two rules that never bend

1. **No em dashes. Anywhere. Ever.** Not in code comments, not in docs, not in
   commit messages, not in chat. Use commas, parentheses, or the word "to" for
   ranges. This is a hard standing preference, not a style suggestion.

2. **Civilian only.** This platform designs civilian drones: delivery,
   agriculture, inspection, mapping, search and rescue. It does **not** do
   weapons, targeting, munitions, or guidance, and it is never extended in that
   direction. If a request drifts toward weaponization, stop and say so.

---

## What this project is

An end-to-end **design, test, iterate** platform for hardware, specialized for
civilian drones. You hand it a vehicle spec; it runs that design through many
physics scenarios across several engines, stamps every number with the fidelity
of the model that produced it, and iterates the design automatically toward a
set of targets. The end product is an MCP server plus a REST API that any agent
can plug into.

The moat is **honesty and calibration**: every number is tagged with a fidelity,
and a ranking is never trusted past its fidelity floor. See `README.md` for the
fidelity scale and the spine diagram.

---

## How the code is shaped

Flat modules under `src/`, imported by bare name (`from events import Event`).
`pyproject.toml` sets `pythonpath = ["src"]` so this works in tests and
`pip install -e .` exposes it. **Do not** rename modules or convert to a
namespaced package casually; many files import each other by bare name and a
rename touches all of them. A namespaced package (`dti.events`, `dti.store`) is
a noted future refactor, not a now task.

Key modules: `platform_spec.py` (the spec + presets), `engines.py` (registry),
`events.py` (the Event schema), `orchestrator.py` (fan-out), `scenarios.py`,
`score.py` (fitness with fidelity floor), `optimize.py` (the evolutionary loop),
`store.py` (SQLite), `units.py` (the unit sanity guard), `fidelity.py` (the one
trust registry). Engines: `airdrop.py`, `flight.py`, `rotor.py`.

---

## Current state

**Layer 0 (spine hardening): done.** Units guard, fidelity registry, event
schema, orchestrator fan-out, score, and the optimize loop all run end to end.
The optimizer measurably climbs fitness on the poor preset.

**Layer B1 (first real engine): done.** `rotor.py` wraps CCBlade (BEMT, bundled
in NREL WISDEM) at fidelity 0.8, registered in `engines.py` and `fidelity.py`.
Verified sane: the parcel preset hovers (TWR around 1.2), the heavy ag preset
cannot (TWR around 0.44), consistent with the momentum-theory flight engine.

Three gotchas already handled, keep them in mind:
- CCBlade returns turbine-sign thrust and power (negative for a propeller); the
  engine negates them.
- `jsonschema>=4.18` is required or the WISDEM import breaks (see README).
- The numeric stack is **hard-pinned** (numpy 2.2.6, scipy 1.15.3, wisdem 4.0.5,
  openmdao 3.44.0). Newer numpy/scipy change interpolation return shapes and the
  CCBlade airfoil loop then raises "only 0-dimensional arrays can be converted to
  Python scalars". Verified-good set is in requirements.txt. Do not bump these
  without re-running the rotor smoke test (`test_rotor_hover_verdicts`).

---

## Build plan (what comes next)

Rough order, each new engine follows the same pattern as `rotor.py`:

- **B2 perception**: PX4 SITL + Gazebo + object detection harness. Fidelity rises
  from 0.0 once it actually runs.
- **B3 contact/landing**: MuJoCo touchdown and contact dynamics.
- **B4 multibody**: Project Chrono ground and terramechanics for wheeled/legged.
- **B5 structural**: FEA (Code_Aster or FEniCS) airframe load survival.
- **Layer C**: scenario coverage and richer fitness objectives.
- **Layer E**: conformal prediction for calibrated intervals on top of the coarse
  fidelity floor.
- **Layer S (serving)**: wrap the orchestrator as an MCP server + REST API.

When you add an engine: implement it as a module emitting fidelity-tagged
`Event`s, register an `Engine` subclass in `engines.py` with a real `can_handle`,
add its entry to `fidelity.py`, and add a smoke test in `tests/`. Update the
fidelity table in `README.md` in the same change.

---

## Working agreement

- **Understand before you act.** Read the relevant module and its tests before
  changing it. Run `pytest` before and after a change.
- **Keep the spine honest.** A new number must carry a fidelity. Never raise an
  engine's fidelity without a stated reason (a validation, a sanity check).
- **Small, verified steps.** Prefer one engine or one fix at a time, tested,
  over a large unverified change.
- **Match the existing style**: plain modules, prose docstrings that explain the
  physics and the limits, a `not_modeled` / caveats list on each engine.
