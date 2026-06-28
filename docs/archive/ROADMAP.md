# Build Roadmap: a design / test / iterate engine for drones, shipped as an MCP and API

## What we are actually building

A closed loop that takes a drone design, flies it through a large distribution of
real operating scenarios using real physics engines, scores it on several
objectives at once, and mutates it toward better designs, with every number
stamped by how much it can be trusted. The end product is not a script. It is an
MCP server plus a REST API that any Claude session (or any agent) can plug into
and get design, test, and iteration that is radically better than what a general
model can do on its own, because it is backed by validated engines instead of
guesses.

This is a known discipline. The academic and industrial name for it is
Multidisciplinary Design Analysis and Optimization (MDAO / MDO). The novelty we
are adding is not the physics, it is the honesty layer, the automatic test
invention, and the agent-native packaging.

## Where the current code actually sits

The skeleton we already have is the right architecture, with toy physics inside it.
That distinction matters, so here it is bluntly:

The spine is real and worth keeping:
- `platform_spec.py` is the single canonical design vector. One spec in, every engine reads it. This is the executable requirement.
- `events.py` is the unified event schema. Every engine writes events under one run id tagged by engine and fidelity. This is the design graph spine.
- `engines.py` + `orchestrator.py` is the adapter and fan out pattern. Each engine declares can_handle and run, the orchestrator evaluates all applicable engines under one run.
- `scenarios.py` is automatic test invention. It samples the operating envelope so a design is judged across conditions, not one happy path.
- `score.py` is multi objective fitness carrying a fidelity floor.
- `optimize.py` is the evolutionary closed loop.

The physics inside the engines is the toy part, and we replace it:
- point mass quadratic drag for the drop, momentum theory for hover power. These are first order sanity checks, not credible design tools. Every real phase below swaps a toy engine slot for an established engine.

So the plan is not "rewrite everything." It is "keep the spine, make the engines real, add the layers that make it trustworthy and fast, then wrap it for agents."

## The engine slots and the real tools that fill them

These are the established open tools that real teams use. Each maps to a slot we already have.

| Slot | Toy version now | Real tool to integrate | Fidelity |
|---|---|---|---|
| MDO backbone / orchestration | hand rolled orchestrator | OpenMDAO (NASA), patterns from FAST-OAD and FAST-UAV | n/a (framework) |
| Parametric geometry | implicit in spec | OpenVSP, CadQuery / build123d | n/a |
| Airfoil / low fi aero | none | XFOIL, AVL (vortex lattice), VSPAERO | 0.4 to 0.6 |
| Rotor aero | momentum theory | BEMT via CCBlade or pyBEMT | 0.5 |
| High fi aero / CFD | none | SU2 (open, adjoint capable), OpenFOAM | 0.85+ |
| Structures / FEA | none | CalculiX, code_aster, FEniCS / sfepy | 0.8+ |
| Multibody, contact, landing dynamics | none | MuJoCo, Project Chrono, Drake | 0.7 to 0.9 |
| Flight dynamics in the loop | point estimate | PX4 SITL or ArduPilot SITL + Gazebo | 0.8+ |
| Battery / energy | none | PyBaMM | 0.7+ |
| Optimization algorithms | hand rolled GA | pymoo (NSGA-II for Pareto), BoTorch / Ax (Bayesian for expensive runs), Dakota | n/a |
| Surrogates / multi fidelity | none | SMT, multi fidelity Gaussian processes, active transfer learning | learned |
| Real world feedback | none | pyulog to ingest PX4 ULog flight logs | ground truth |

The single most important external fact from the research: FAST-UAV already exists
as an open source OpenMDAO based framework for optimal multirotor and fixed wing
drone sizing. We do not reinvent sizing. We integrate or learn from it and spend
our effort on the loop, the honesty layer, and the agent packaging, which is where
nothing good exists yet.

## The phases

### Phase 0: harden the spine (days, not weeks)
Lock the event schema as a versioned contract. Make the run store work reliably
(it currently fails on the mounted filesystem, runs must execute on local disk).
Add a fidelity registry so every engine declares its fidelity and caveats in one
place. Outcome: the architecture is production shaped and never silently mixes
fidelities.

### Phase 1: make the breadth engines real
Replace the toy aero and energy slots with real low fidelity engines: XFOIL or AVL
for lifting surfaces, a BEMT rotor model, PyBaMM for the battery. Wrap each as an
OpenMDAO component, or keep our adapter interface and call them inside. Adopt
OpenMDAO as the coupling backbone so we get analytic derivatives and gradient based
solves for free. Outcome: the fast loop now runs on physics a real engineer
recognizes, still cheap enough for large scenario counts.

### Phase 2: add the validation engines
Add the expensive, high fidelity slots that run on survivors only, not the whole
population: SU2 for CFD, CalculiX for structures, MuJoCo or Chrono for landing and
contact dynamics, and PX4 SITL with Gazebo for flight dynamics in the loop.
Outcome: top designs from the fast loop get re flown in trustworthy engines before
anyone believes the ranking.

### Phase 3: the surrogate / multi fidelity layer (this is what makes "millions of scenarios" real)
Train surrogate models on the cheap engine outputs, then correct them with a sparse
set of high fidelity runs using active transfer learning, which is the current state
of the art for exactly this. The loop then explores in surrogate space at near zero
cost and only spends real engine time where the surrogate is uncertain. Outcome:
the scenario count goes from hundreds to millions without the compute bill.

### Phase 4: productize the honesty layer (our actual moat)
Every result already carries a fidelity floor. Turn that into calibrated
uncertainty: a confidence interval on every objective, and a rule that auto triggers
high fidelity re validation whenever the optimizer pushes a design into a region the
surrogate is not confident about. Optimizers relentlessly exploit blind spots in
cheap models, so this guardrail is what separates a credible tool from a confident
liar. Outcome: no number leaves the system without a trust level attached.

### Phase 5: real optimization and real test invention
Swap the hand rolled GA for pymoo NSGA-II to produce a true Pareto front across
robustness, accuracy, endurance, and mass, with BoTorch handling the expensive
evaluations. Upgrade scenario generation from gaussian sampling to adversarial test
invention: actively search for the conditions that break a design, mine corner
cases, not just sample the middle. Outcome: the loop finds the tradeoff frontier and
stress tests it, instead of climbing one scalar score.

### Phase 6: close the real world loop
Ingest real PX4 flight logs with pyulog, compare predicted versus flown behavior,
and feed the error back to recalibrate surrogates and fidelity estimates. Outcome:
the system gets more accurate every time a real drone flies, which is the lab in the
loop that turns this from a simulator into a learning platform.

### Phase 7: ship the MCP server and API (the end goal)
Wrap the whole engine behind an MCP server and a REST API so any Claude session can
call it. The tools we expose:
- define_design: create or edit a canonical spec
- run_evaluation: fly a design across a scenario set, return objectives plus trust levels
- optimize: run the closed loop, return the Pareto front and the best designs
- validate_high_fidelity: re fly survivors on the expensive engines
- explain_result: trace any number back to the engine, fidelity, and scenario that produced it
- ingest_flightlog: feed a real ULog back into calibration

Outcome: anyone plugs this into Claude and gets design, testing, and iteration
backed by validated physics, with honesty built in, instead of a model guessing at
aerodynamics. That is the radically better performance you described.

## How the pieces connect (the dots)

The spec is the single source of truth. The orchestrator fans it out to every
engine. Engines write to one event graph tagged by fidelity. The score reduces the
graph to objectives plus a trust level. The surrogate learns the cheap engines and
gets corrected by the expensive ones. The optimizer explores in surrogate space and
spends real engine time only where trust is low. Real flights recalibrate
everything. The MCP and API expose every step as a tool. Each phase adds one layer
and never breaks the spine, so we can ship and demo after every phase rather than at
the end.

## What I recommend we build first

Phase 0 then Phase 1, because they convert the existing toy into something a real
drone engineer would not laugh at, and they are achievable without a compute
cluster. The moment Phase 1 runs on XFOIL or AVL plus BEMT plus PyBaMM through the
existing loop, we have a genuine, if small, MDO tool, and the MCP wrapper in Phase 7
can come early as a thin layer over even the Phase 1 engine so you can plug it into
Claude and feel it working long before the high fidelity engines land.
