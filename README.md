# drone-dti

A multi-fidelity **design, test, iterate** platform for civilian drones.

You hand it a vehicle spec. It runs that design through many physics scenarios
across several engines, stamps every number it produces with the trust level of
the model that made it, and can iterate the design automatically toward a set of
targets. The long-term shape is an MCP server plus a REST API that any agent can
plug into.

This repository is the working core of that system: the spine is built and the
first real physics engine is wired in. The rest of the engines are honest stubs
that report "not validated" until they are integrated.

---

## The one idea that matters: honesty by fidelity

Every result carries a **fidelity**, a coarse measure of how much the model that
produced it can be trusted. A ranking is never believed past its fidelity floor,
so a cheap closed-form estimate can never be quoted as if it came from a wind
tunnel. The scale lives in `src/fidelity.py`:

| fidelity | meaning |
|----------|---------|
| 0.0 | not integrated, a stubbed slot, no trustworthy number |
| 0.3 | placeholder or heuristic, shape only |
| 0.5 | reduced-order closed form (first-order physics, point estimate) |
| 0.6 | reduced-order time-stepped (integrated trajectory, simple physics) |
| 0.8 | validated mid-fidelity (a real open engine, sanity checked) |
| 1.0 | high-fidelity, validated against data or hardware |

These are intentionally coarse. The point is to stop a cheap model's answer from
being trusted like a measured one, not to pretend trust calibrates to three
decimals.

---

## The spine

```
VehicleSpec  ->  Engines (fan-out)  ->  fidelity-tagged Events  ->  SQLite store
     ^                                                                   |
     |                                                                   v
 optimize loop  <-----  multi-objective fitness (with fidelity floor)  <-+
                                  ^
                          scenario generator
```

1. **`platform_spec.py`** defines the canonical `VehicleSpec` (mass, geometry,
   battery, rotor blade geometry) and two presets: `ACCURATE_VEHICLE`
   (`parcel-3kg-fast`) and `POOR_VEHICLE` (`ag-9kg-heavy`).
2. **`engines.py`** holds the engine registry. Each engine answers one question,
   declares whether it `can_handle` a spec, and `run`s to emit events.
3. **`events.py`** is the fidelity-tagged `Event` schema (append-only JSONL).
4. **`orchestrator.py`** fans a spec out across every engine and assembles a report.
5. **`scenarios.py`** generates the physics scenarios a design is tested against.
6. **`score.py`** turns events into a multi-objective fitness. Each dimension is
   discounted by the fidelity of the engine that produced it, a design that
   cannot hover hard-fails to 0, and uncovered failure modes are named, not
   scored as zero risk. The result carries a fidelity floor and a confidence.
7. **`optimize.py`** is the evolutionary loop that iterates a design toward
   `Targets`. Because fitness cannot bank an unmodeled win, the loop respects
   lift and structure instead of gaming its blind spots.
8. **`store.py`** persists runs to SQLite. **`units.py`** is the sanity guard that
   catches unit mistakes (grams typed as kilograms, and so on).
9. **`calibrate.py`** earns fidelity from real measurements (a bench sweep, a
   landing log) instead of asserting it; no fidelity rises without a logged,
   dated reason.
10. **`conformal.py`** (Layer E) turns the calibration residuals into calibrated
    prediction intervals with a coverage guarantee, on top of the coarse floor.
11. **`robustness.py`** shakes a winning design (mass, payload, battery, thrust,
    drag) to find which numbers are fragile, so nothing that only holds at
    nominal is trusted.
12. **`verify.py`** is the self-check pass: it re-derives the hover verdict two
    independent ways and flags any disagreement, checks no claim outruns its
    engine's fidelity, and surfaces fragile numbers from the stress test.
13. **`authorize.py`** is the hard human signature at the production edge: a
    named sign-off, recorded to an append-only audit log, and the coverage gate
    does not bend for it.
14. **`mcp_server.py`** (Layer S) exposes the whole pipeline to Claude. The front
    door is `run_design` (one line in, a checked result out). Underneath:
    `spec_gate`, `propose_spec` (intake), `evaluate_design`, `score_design`,
    `optimize_design`, `design_report`, `package` (the factory bundle with its
    refusal gate), `authorize_production`, plus `list_presets` and `fidelity_report`.

---

## Engines and their current fidelity

| engine | fidelity | status | model |
|--------|----------|--------|-------|
| rotor | 0.8 | integrated | CCBlade BEMT (NREL WISDEM), analytic airfoil polar |
| airdrop | 0.6 | integrated | point-mass package, RK4, quadratic drag + wind |
| flight | 0.5 | integrated | momentum-theory hover power + thrust-to-weight, point estimate |
| survey | 0.5 | integrated | reduced-order photogrammetric survey geometry (coverage, GSD) |
| structural | 0.5 | integrated | closed-form hollow-tube cantilever, bending under thrust + landing load |
| contact | 0.5 | integrated | closed-form landing-impact energy model over the gear stroke (MuJoCo solve raises to 0.8) |
| multibody | 0.5 | integrated | reduced-order ground stability: static tip-over slope + energy skid (Project Chrono raises to 0.8) |
| perception | 0.3 | integrated | SimGate synthetic landing-zone detection (PX4 SITL + Gazebo raises to 0.6) |

Every slot is now integrated with at least a reduced-order model: there are no
0.0 stubs left. The honesty has moved from a "what is not modelled at all" list to
the fidelity floor and the production gate, which still refuse a "production" stamp
until the flight-critical engines reach 0.8 against real measurements.

The **rotor** engine is the first real MDO engine. It wraps CCBlade (a
blade-element-momentum solver bundled inside NREL's WISDEM). CCBlade is a wind
turbine code, so thrust and power come back with the turbine extraction sign;
the engine negates them to get propeller-positive values. Hover is the singular
BEMT case (zero axial inflow), approximated here at a small axial inflow, which
is one reason its fidelity is 0.8 and not 1.0.

The **structural** engine is the first failure-mode engine: a closed-form
hollow-tube cantilever that checks each arm against bending under worst-case
thrust and a landing load, emitting `arm_safety_factor` and a
`survives_landing_load` verdict at fidelity 0.5. It is the starting point the
build plan upgrades to a real FEA solve (0.8) later.

---

## End to end: one line in, a checked result out

The whole product runs from a single line of intent through `run_design`:

```
"inspection quad, 6 km round trip, 45 min endurance, carries a 600 g gimbal"
   -> spec gate        fill in the rest; stop ONCE only if a safety-relevant
                       field is still a guess, else proceed silently
   -> optimize         evolve designs; fitness cannot game blind spots
   -> self-check       re-derive the winner two ways, flag claims that outrun
                       their model, stress-test for numbers that hold only at nominal
   -> design report    plain language, every number trust-stamped, a calibrated
                       accuracy interval, each open item with its physical test and cost
   -> package          BOM + parameter table, stamped "prototype, for review"
        |
        +-> a named human signs off (authorize_production) only if every
            flight-critical mode is covered; the gate does not bend for a signature
```

On its own the platform only ever returns a `prototype, for review` package: it
proposes, a person commits. The refusal is the headline feature. Today
landing/contact is still a stub, so a parcel design honestly comes back not
eligible, naming the drop test (and its cost) it still needs. The product's most
valuable behaviour is that it will tell you no.

---

## Layout

```
drone-dti/
  src/                 all engine and spine modules (flat, imported by bare name)
  tests/               pytest smoke tests for the spine
  docs/                current design docs
    archive/           earlier vision / roadmap / spec docs, kept for context
  pyproject.toml       build + pytest config (pythonpath=src)
  requirements.txt     pinned runtime deps (includes the jsonschema fix)
  CLAUDE.md            project context + build plan for the AI collaborator
  KICKOFF.md           onboarding prompt: read this first
```

Modules under `src/` are flat and import each other by bare name
(`from events import Event`). `pyproject.toml` puts `src` on the path so every
import works unchanged. Turning these into a namespaced package (`dti.events`)
is a clean future refactor, deliberately not done yet to keep the handoff low risk.

---

## Setup

Requires **Python 3.10 or newer**.

```bash
# from the repo root
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

python -m pip install --upgrade pip
pip install -r requirements.txt
```

The `jsonschema>=4.18` pin is **required**. WISDEM imports windIO, which uses
`jsonschema.validators._UNSET`, a symbol that only exists in 4.18 and newer. An
older system jsonschema (3.x) will break the rotor engine import.

To install the project itself (so `import` works without the path shim):

```bash
pip install -e .
```

Optional browser UI and plotting:

```bash
pip install -e ".[ui]"
```

---

## Running it

```bash
# the fidelity registry, top to bottom
python src/fidelity.py

# the flight engine on both presets
python src/flight.py

# the rotor (CCBlade) engine on both presets  (needs wisdem installed)
python src/rotor.py

# the whole spine: tests
pytest
```

The rotor test skips automatically if WISDEM is not installed, so the core spine
stays testable before the heavy dependency is in place.

---

## Scope

**Civilian only.** This platform is for civilian drone design: delivery,
agriculture, inspection, mapping, search and rescue. It does not do weapons,
targeting, or guidance, and it will not be extended in that direction.
