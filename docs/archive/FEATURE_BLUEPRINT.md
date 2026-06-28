# Hardware Design Platform: Full Feature Blueprint

Precision aerial payload delivery and agricultural dispersal. The goal is a tool that is general-purpose enough to design any hardware in this space, but is the best in the world at these two specific jobs: putting a package on a pad, and spreading material evenly across a field.

This blueprint is written from the seat of the person doing the design. It walks the whole job, from "I have an idea for a drone and a payload" through "I have a validated, manufacturable design with a number I can defend." Each section names the feature, says why a designer needs it, and notes what we have today versus what is still a slot.

## The organizing principle

Everything is one event schema and one orchestrator. A designer describes hardware once as a `VehicleSpec`. The platform fans that single spec out to every engine that can say something about it, writes all results under one run_id tagged by engine, and returns one report plus a fidelity floor so nobody trusts a number more than it deserves. Change one bolt, re-run, and the diff shows how every engine's verdict moved at once. That is the spine. Every feature below either feeds that spine or reads from it.

---

## 1. Capture the design (the input layer)

**Canonical hardware spec.** One schema that holds the whole vehicle: airframe mass, rotor disk area, battery energy and max thrust, plus the payload (mass, drag coefficient, frontal area, release geometry) and the mission (drop zone, wind, dispersal mode, target swath). We have `VehicleSpec` today. Best-in-class needs it to grow into a full bill of materials: motors, ESCs, props, battery chemistry, structural members, and the release mechanism, each as a typed component with its own parameters.

**Component library.** A catalog of real parts (motors, props, batteries, parachutes, release gates, spray nozzles, seed hoppers) with datasheet numbers, so a designer picks from reality instead of typing guesses. Slot.

**Parametric and CAD import.** Bring in geometry from STEP or STL, or define it parametrically, so mass properties, frontal area, and rotor disk come from the actual shape rather than hand-entered scalars. Slot.

**Templates and presets.** Start from a known-good archetype (parcel quadcopter, fixed-wing glider-dropper, ag-spray hexacopter) and edit from there. We ship two presets today (`parcel-3kg-fast`, `ag-9kg-heavy`); the library version is a slot.

---

## 2. Physics engines (the validation layer)

This is the aggregation thesis. Each engine answers one question, all in the same event schema.

**Airdrop / dispersal engine (ours, live).** Where does the payload land, how far from the pad, and how tight is the scatter? Point-mass payload, quadratic drag, wind, RK4 integration, Monte Carlo scatter. Reports `landing_error_m` and `scatter_radius_m` for delivery, and `coverage_match_m` (scatter minus target swath) for agriculture. Fidelity 0.6, with a published list of what it does not model.

**Flight feasibility engine (ours, live).** Can the airframe lift this and fly the mission? Momentum-theory hover power, thrust-to-weight, endurance, max speed, and a go/no-go `mission_feasible` flag. Fidelity 0.5.

**Perception engine (live as a wrapper).** Can the vehicle see the landing pad and the obstacles it must avoid? Wraps a detector over footage and emits detection events. Live when footage is present, honest fallback when not.

**Contact dynamics (slot, MuJoCo, Apache 2.0).** How does the vehicle behave on touchdown? Parachute snatch loads, payload swing, ground contact, tip-over. Declared at fidelity 0.0 until wired.

**Multibody / terramechanics (slot, Project Chrono, BSD-3).** Ground behaviour for wheeled or legged variants, and soil interaction for ag equipment. Slot.

**Structural FEA (slot, e.g. CalculiX).** Does the airframe survive normal flight and landing loads? Static and modal load cases on the imported geometry. Slot.

**Aerodynamics beyond point-mass (slot).** Parachute and streamer deployment transients, body tumbling, rotor downwash on the payload right after release. These are exactly the caveats the airdrop engine prints today; promoting them to real engines is the obvious next fidelity step.

**Battery / powertrain model (slot).** Discharge curves, voltage sag, thermal limits, so endurance is real instead of a flat energy bucket.

**Environment / atmosphere model (slot).** Altitude lapse, gust spectra, turbulence, terrain elevation under the drop zone. The airdrop engine assumes sea-level constant density today; this lifts that assumption.

---

## 3. Make sense of the results (the analysis layer)

**Cross-run diff with a fidelity floor (live).** Pick two designs, get a structured delta: which metrics moved, how far the landing point shifted, and a one-line verdict ("B is tighter: landing error 8 m to 4 m"). Every line carries the lower of the two fidelity scores so the designer always knows how much to trust the comparison. This is `diff_runs.py`.

**The honesty layer (live, and it is the product).** Every number carries a fidelity score and a `not_modeled` list. Un-integrated engines report 0.0 and "NOT VALIDATED," never a fake number. A designer can see at a glance which parts of the verdict are earned and which are placeholders.

**Sensitivity and tornado analysis (slot).** Wiggle each input, rank which ones move the landing error most. Tells the designer where to spend effort: is the miss driven by mass, wind, or release speed?

**Design-of-experiments and optimization (slot).** Sweep a parameter grid or run an optimizer to hit a target: minimize scatter for delivery, or drive `coverage_match_m` to zero for ag. The metrics are already designed for this; the search loop on top is the slot.

**Uncertainty quantification (partly live).** The Monte Carlo scatter is real UQ on release variation. Extending it to propagate uncertainty through every engine is the slot.

**Pass/fail against requirements (slot).** Let the designer set thresholds ("landing error under 5 m," "TWR over 1.5," "endurance over 20 min") and have the report grade green/yellow/red automatically.

---

## 4. Trust the results (the validation layer)

**Fidelity scoring (live).** Already on every event.

**Calibration against real drops (slot).** Log field tests, compare predicted vs actual landing, and tune the model. This is what turns fidelity 0.6 into a defensible 0.85.

**Regression suite (partly live).** Each engine has a smoke test today. Best-in-class locks reference outputs so a code change that moves a number gets caught.

**Provenance (partly live).** Every event stores its engine version and inputs in `meta`. Extending that to full reproducibility (exact code hash, seed, environment) is the slot.

---

## 5. Close the loop (the iteration and output layer)

**Run history and the store (live).** Every run persisted in SQLite, queryable by run_id. This is `store.py`.

**Interactive what-if UI (live).** Two configs side by side, landing points and scatter rings on one plot, the structured diff below. This is `ui.py`. Best-in-class adds the full component editor and live re-run.

**Report export (slot).** One-click PDF or shareable link of the unified report, fidelity floor included, for a design review or a customer.

**Manufacturing handoff (slot).** Once a design passes, export the bill of materials, the geometry, and the validated performance envelope to whoever builds it.

**Version control on designs (slot).** Branch a design, try a change, merge or discard, with the diff layer showing the performance consequence of every branch.

---

## What is real today vs what is a slot

Live and verified end to end: the event schema, the store, the airdrop/dispersal engine, the flight engine, the perception wrapper, the orchestrator, the diff with fidelity floor, and the UI. Running the orchestrator on the two presets shows the whole thesis working: `parcel-3kg-fast` lands 4.4 m from the pad and flies fine; `ag-9kg-heavy` lands 60 m short and fails flight feasibility at thrust-to-weight 0.83, both caught in one run, with contact, multibody, and structural shown honestly as NOT VALIDATED.

Slots, in rough priority order: structural FEA (designers will ask "will it break" first), contact dynamics for touchdown and parachute loads, the component library and CAD import, the battery model, sensitivity and optimization, and report export. None of these require changing anything downstream. Each is one new engine class that emits our events, or one new reader on top of the store.

The bet is that the honesty layer plus the one-spec-every-engine orchestration is the moat. Anyone can run a single solver. Almost nobody gives a designer one number per design question, every question at once, each tagged with exactly how much to trust it.
