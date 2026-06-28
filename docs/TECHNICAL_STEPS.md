# Technical steps: turning the advanced plan into work we can start now

This takes every layer of the advanced plan and breaks it into concrete technical
steps, with the tool, the inputs, the outputs, and a clear "first task" for each.
It also incorporates the AirQit challenge as a real layer: a simulator in the loop
API for testing AI and perception models, where a model interacts with a rich
simulated environment and detects the objects in it (mannequins, cars, markers,
landing zones, crop features), scored automatically across many scenarios.

The Geo-Temporal Fusion challenge is kept as a separate track, not a layer of this
platform. It lives in its own document (GEO_TEMPORAL_FUSION.md) and ships on its own
timeline. This document stays drone only.

A note on scope, stated once: this project is civilian. We build the design, test,
iterate engine and a simulator in the loop testing harness for perception and
control models. Object detection here is generic computer vision against simulated
objects, used to test and score the model, not to target anything.

---

## How to read this

Each layer has: Goal, Steps, First task. Phase 0 and Phase 1 are written in real
near term detail because that is what we start on this week. Later layers are
written as rough steps because the early work will refine them.

The spine we already have, unchanged and reused everywhere:
- `platform_spec.py`, the single canonical design vector.
- `events.py`, the fidelity tagged event graph (every engine writes here under one run id).
- `engines.py` + `orchestrator.py`, the adapter and fan out.
- `scenarios.py`, the test generator.
- `score.py`, multi objective scoring with a fidelity floor.
- `optimize.py`, the closed loop.

---

## Layer 0: harden the spine (start now, days)

Goal: make the existing skeleton reliable and contract clean so every later layer
plugs in without surprises.

Steps:
1. Version the event schema. Add `schema_version` to `Event` and write a one line contract doc: field names, types, units, and what `fidelity` means (0 to 1). Freeze it.
2. Fix the run store. SQLite fails on the mounted filesystem, so make the store path configurable and default to local disk, with a clear error if the path is not writable. Add a tiny `runs/` JSONL fallback so a run is never lost.
3. Build the fidelity registry. One module that maps each engine to its fidelity value, its caveats list, and its cost estimate (seconds per run). Every result reads from here, no magic numbers scattered around.
4. Add a units guard. A single helper that asserts SI units on spec fields, so an engine never silently gets grams where it expects kilograms. This is the cheapest bug prevention we will ever buy.

First task: add `schema_version` and the units guard, then make the store write to local disk reliably. Half a day.

---

## Layer A: orchestration backbone (OpenMDAO)

Goal: replace the hand rolled orchestrator with OpenMDAO so engines couple cleanly
and gradients flow, while keeping our spec and event graph as the public interface.

Steps:
1. Install OpenMDAO. Stand up a trivial two component model (a sizing relation feeding a power relation) to confirm coupled solve and analytic derivatives work.
2. Define the wrapper contract. Decide the one way an engine becomes an OpenMDAO `ExplicitComponent`: it reads named inputs from the spec, runs, and writes named outputs plus events. Write it once as a base class.
3. Bridge the event graph. Make every component emit our `Event` objects as a side channel, so OpenMDAO does the math and our graph keeps the provenance.
4. Borrow from FAST-UAV. Read how FAST-UAV structures multirotor and fixed wing sizing on OpenMDAO and reuse its scaling law patterns rather than inventing sizing math.

First task: get OpenMDAO installed and the trivial coupled model solving with analytic gradients, to prove the backbone before porting real engines.

---

## Layer B: breadth engines (cheap, run on the whole population)

Goal: swap the toy physics for real low fidelity engines that a drone engineer
recognizes, still fast enough for large scenario counts.

### B1: rotor and propeller (CCBlade) [the cleanest integration, do this first]
Steps:
1. Install CCBlade (it is OpenMDAO native and gradient capable, so it fits Layer A directly).
2. Map our spec rotor fields (disk area, rotor count, rpm range, blade geometry) into CCBlade inputs. Where the spec lacks a field, add it to `platform_spec.py`.
3. Wrap CCBlade as our engine adapter: inputs from spec, outputs thrust, torque, power, efficiency, emit events at its fidelity.
4. Validate against a known propeller (for example an APC datasheet point) and record the error. Store that error as the engine caveat.

First task: install CCBlade and reproduce thrust and power for one known rotor within a sane error band.

### B2: airframe aerodynamics (AVL, with XFOIL for airfoils)
Steps:
1. Install AVL and XFOIL (both are command line Fortran tools, so build a thin file in, file out Python wrapper for each).
2. Generate the AVL input geometry from the spec (wings, control surfaces). For multirotor, AVL matters less, so gate this engine on `can_handle` by vehicle type.
3. Parse AVL output for lift, drag, and stability derivatives, emit events.
4. Use XFOIL to tune the 2D airfoil polars that feed AVL.

First task: wrap AVL file in, file out and pull stability derivatives for one fixed wing config.

### B3: battery and endurance (PyBaMM)
Steps:
1. Install PyBaMM. Pick a standard lithium ion model (single particle to start, it is fast).
2. Drive it with the power demand from CCBlade (hover and cruise power), output endurance and a voltage sag curve.
3. Parameterize from a cell datasheet. This is the known headache, so build one clean datasheet to parameter mapping and reuse it.

First task: feed a constant hover power into PyBaMM and get an endurance number that beats the current momentum theory toy estimate.

When B1, B2, B3 run through OpenMDAO and our event graph, we have a real, if small,
MDO tool. That is the first thing worth demoing.

---

## Layer C: validation engines (expensive, run on survivors only)

Goal: re fly the best designs on trustworthy engines before believing any ranking.

Steps (each is its own mini project, run in this order of value):
1. Landing and contact: MuJoCo. Build a drone model, drop it under the scenario conditions, measure impact loads and tip over. Differentiable and GPU friendly, good first high fidelity slot.
2. CFD: SU2 first (its discrete adjoint gives gradients in one run). Build the mesh once per geometry family, script the run, parse forces. OpenFOAM with foamlib as the robust fallback for batch runs.
3. Structures: Code_Aster or FEniCS. Take loads from CFD and rotor thrust, compute stress and safety factor.
4. Gate all of these behind the trust layer (Layer E) so they only fire on survivors or low confidence regions.

First task: stand up MuJoCo with a simple quad model and get a landing impact number under one scenario. Defer CFD until Layer D needs ground truth.

---

## Layer D: surrogate and multi fidelity layer (the breadth enabler)

Goal: explore millions of scenarios cheaply by learning the engines and only
spending real engine time where the model is unsure.

Steps:
1. Install SMT (Surrogate Modeling Toolbox). It has mature multi fidelity Gaussian processes and is already proven on drone aerodynamics.
2. Collect a training set: run Layer B across a sampled design space, log inputs and outputs.
3. Train a multi fidelity GP: cheap engine data as low fidelity, sparse Layer C runs as high fidelity, using SMT co kriging.
4. Add active learning: an acquisition rule that picks the next expensive run where the surrogate variance is highest. Active transfer learning cuts expensive runs by 50 to 80 percent.
5. Later, optionally add a graph neural surrogate for geometry to drag, but only wrapped in conformal prediction (Layer E), since neural nets have no native uncertainty.

First task: train an SMT Gaussian process on Layer B outputs for one objective (say hover power) and confirm it predicts held out designs with sane error and a usable variance estimate.

---

## Layer E: honesty and calibration layer (the moat)

Goal: no number leaves the system without a calibrated trust level, and the loop
re validates itself when it wanders into the dark.

Steps:
1. Conformal prediction. Wrap every surrogate output to produce a prediction interval with a guaranteed coverage level (say 90 percent), distribution free and near zero cost. Attach the interval to the score.
2. Trust region rule. Define a validated radius around the current best design. The optimizer may trust the surrogate inside it. Crossing a fidelity gap threshold auto triggers a real Layer C run, which re centers the region.
3. Reliability constraints (RBDO). For things that must not fail (structural safety factor, minimum endurance), enforce a chance constraint, so the optimizer respects uncertainty instead of gaming the mean.
4. Surface the trust everywhere. Every objective in `score.py` output gets a value plus an interval plus the fidelity that produced it.

First task: wrap the Layer D Gaussian process in conformal prediction and have `score_design` return an interval next to every objective. This is cheap and it is the differentiator, so it goes in early.

---

## Layer F: real optimization and adversarial test invention

Goal: find the true tradeoff frontier and stress test it against the worst case,
not the average.

Steps:
1. Replace the hand rolled GA with pymoo NSGA-II to produce a Pareto front across robustness, accuracy, endurance, and mass.
2. Add BoTorch or Ax for the expensive high fidelity evaluations, since they are sample efficient.
3. Upgrade `scenarios.py` from gaussian sampling to adversarial search: actively hunt the conditions that break a design (worst wind, worst loading, worst release error), and add those to the test set.

First task: drop pymoo NSGA-II into `optimize.py` and produce a Pareto front instead of a single best design.

---

## Layer G: real world feedback (sim to real)

Goal: make the model better every time a real drone flies.

Steps:
1. Ingest flight logs with pyulog (PX4 ULog) and the ArduPilot log reader.
2. Batch system identification: fit thrust and drag coefficients and motor response from the log.
3. Compare predicted versus flown, compute the gap (the sim to real gap is large and documented, so this is real value), and feed the error back to recalibrate the surrogates and fidelity estimates.

First task: parse one real ULog with pyulog and extract the actual hover power and endurance to compare against our prediction.

---

## Layer H: the simulator in the loop testing harness (the AirQit incorporation, civilian)

Goal: a clean API that lets an AI or perception model be tested against a simulated
rich environment, scored automatically across many scenarios. This is the AirQit
challenge generalized. The model interacts with the simulator and detects the
objects placed in the world (mannequins, cars, markers, landing zones, crop
features), and the harness scores how well it does across the scenario envelope.

Architecture: the same fan out and event graph, with two new engine types.

### H1: flight dynamics in the loop (PX4 or ArduPilot SITL + Gazebo)
Steps:
1. Run PX4 SITL with Gazebo headless in Docker (the documented headless pattern).
2. Bridge over MAVLink: send the design and mission, receive state and camera frames.
3. Wrap it as an engine: it reads the spec and a scenario, flies the mission, emits events (track error, completion, energy used).

### H2: perception in the loop (open source detector)
Steps:
1. Pull a Gazebo world populated with the objects to detect: mannequins, cars, markers, landing pads, and crop features.
2. Capture the simulated camera stream from the SITL drone as it flies the mission.
3. Run an open source detector (YOLO class) on the frames to detect and classify the objects.
4. Score perception: detection rate, classification accuracy, false positive rate, and localization error (how close the predicted position is to the true object position the simulator knows).
5. Emit perception events into the same graph, tagged by fidelity, so a perception result is scored and trusted exactly like a physics result.

### H3: the testing API (this is what AirQit actually asked for)
Steps:
1. Define endpoints: register a model, start a test run (model plus scenario set), stream progress, return scored results with provenance.
2. Treat the AI model as a pluggable client: it receives observations (frames, state) from the simulator and returns actions or detections, the harness scores it.
3. Reuse the scenario layer so a perception or control model is tested across an envelope, not one happy path. This is the same automatic test invention we use for design.

First task: get PX4 SITL plus Gazebo running headless, capture one camera frame, and run an off the shelf YOLO model on it to detect an object in the world (a car or a landing pad). That single loop is the end to end prototype skeleton AirQit asked for.

---

## Layer I: the product surface (MCP server plus API)

Goal: anyone plugs this into Claude and drives design, testing, and iteration.

Steps:
1. Async job model: start a run, return a job id immediately, stream progress, return artifact links plus provenance.
2. MCP tools: define_design, run_evaluation (returns objectives plus trust intervals), optimize (returns Pareto front), validate_high_fidelity, test_perception (Layer H), explain_result (trace any number through the event graph), ingest_flightlog.
3. Keep the split clean: the LLM orchestrates and decides, the engines execute deterministically and stay auditable.
4. Ship a thin version of this early, over just Layer B, so the loop is tangible inside Claude long before the heavy engines land.

First task: after Phase 1 (Layer B) runs, wrap run_evaluation as a single MCP tool so we can call the real engine from Claude.

---

## The honest order of work

1. Layer 0, harden the spine. Days.
2. Layer B1 (CCBlade), then B3 (PyBaMM), then B2 (AVL). The first real MDO tool.
3. Layer I thin wrapper (run_evaluation as one MCP tool). Feel it in Claude.
4. Layer E conformal intervals. The moat, cheap, early.
5. Layer H1 and H2 prototype (PX4 SITL plus YOLO on a landing pad). The AirQit end to end skeleton, civilian.
6. Layer D surrogates, then Layer C validation engines, then Layer F real optimization, then Layer G sim to real, then the full Layer I surface.

Every step ships something runnable. Nothing waits for the end.
