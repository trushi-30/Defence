# Advanced Plan v2: an agent-native, multi-fidelity, self-calibrating design / test / iterate engine for drones

This replaces the first roadmap with a sharper version, grounded in deep research
across five fronts: the MDO backbone, the physics engine stack, surrogates and
uncertainty, optimization and test invention, and agent-native productization. The
research changed three things about the plan and confirmed the wedge is real.

## The one sentence

We are building the closed feedback loop that nobody else has: explore drone
designs fast with surrogates, validate the survivors on real physics engines,
re fly the best ones against real flight logs to recalibrate, and stamp every
single number with a statistically calibrated trust level, all exposed as an MCP
and API that an agent like Claude drives end to end.

## What the research changed

1. The honesty layer is no longer a vague idea, it has a concrete mechanism.
   Conformal prediction wraps any surrogate (Gaussian process, neural operator,
   graph net) and produces distribution free prediction intervals with a guaranteed
   coverage level, at near zero compute cost. That is exactly the "trust level on
   every result" we wanted, and it is plug and play.

2. The "optimizer exploits the cheap model" failure has a named, established fix.
   Trust region model management plus multi fidelity reliability based design
   optimization (RBDO) is the standard discipline. The design is only allowed to
   move inside a region where the cheap model is validated against the expensive one,
   and the trust region shrinks or triggers a high fidelity run when the fidelity gap
   grows. This is the engineering backbone of our auto revalidation rule.

3. There is a clean architectural principle from agent plus engineering research
   (the DUCTILE framework, Chalmers, 2026): separate the adaptive LLM orchestration
   from deterministic, verified tool execution. The agent decides what to run and
   what to try next, but never does the physics. The engines are deterministic and
   auditable. This is how we stay trustworthy while being agent driven.

## The competitive picture, sharpened

Confirmed by the scan: established players (SimScale, Altair, Ansys, Siemens,
nTop, Autodesk Fusion generative design) do parametric sweeps or single objective
generative design, all manual and GUI bound, none agent native. Neural Concept
(now inside Ansys) and the new wave of startups (Godela, Topological, Adam) do AI
physics surrogates and forward prediction, design in, prediction out. Research
agent frameworks (DUCTILE, EngiAI) prove the agent plus engineering pattern but are
not products and not drone specific.

Nobody combines all four of these:
- agent native (MCP plus API, an agent drives the loop)
- closed feedback (real flight logs recalibrate the models, not just forward prediction)
- calibrated trust (conformal intervals on every output)
- drone specific (multirotor and fixed wing, sizing through flight in the loop)

That intersection is empty. That is the product.

## The architecture (what each layer is and the real tool that fills it)

Keep the spine we already have (one canonical spec, one fidelity tagged event
graph, the orchestrator fan out, the scenario layer, the fidelity scored result,
the closed loop). Replace the toy physics, add four new layers.

### Layer A: orchestration backbone
OpenMDAO as the coupling engine (analytic derivatives, coupled solvers), with
patterns borrowed from FAST-OAD and FAST-UAV for drone sizing. We do not reinvent
sizing math, FAST-UAV already does multirotor, fixed wing, and quad plane sizing on
OpenMDAO. We wrap engines as OpenMDAO components so gradients flow.

### Layer B: the breadth engines (cheap, run on the whole population)
- Airframe aero: AVL (vortex lattice), XFOIL for airfoil tuning.
- Rotor and propeller: CCBlade (blade element momentum, OpenMDAO native, gradient capable). This is the cleanest integration in the whole stack.
- Battery and endurance: PyBaMM (physics based lithium ion, mature, pure Python).

### Layer C: the validation engines (expensive, run on survivors only)
- CFD: SU2 first, because its discrete adjoint gives gradients in one run, which is rare and valuable. OpenFOAM as the fallback when robustness and batch automation matter more (foamlib gives clean async Python control).
- Structures: Code_Aster or FEniCS (FEniCS if we want automatic Jacobians for tight coupling).
- Landing, contact, multibody: MuJoCo (differentiable, GPU scalable, mature drone ecosystem).
- Flight dynamics in the loop: PX4 SITL or ArduPilot SITL with Gazebo, run headless in Docker.

### Layer D: the surrogate and multi fidelity layer (the breadth enabler)
- Start with SMT (Surrogate Modeling Toolbox): mature multi fidelity Gaussian processes, already proven on drone aerodynamics via active transfer learning (Drones journal, 2024). Cuts expensive runs by 50 to 80 percent.
- Add neural surrogates (graph nets like DoMINO or RegDGCNN for geometry to drag or pressure fields) later, only where speed justifies it, and always wrapped in conformal prediction because they have no native uncertainty.
- Active learning chooses where to spend the next expensive run.

### Layer E: the honesty and calibration layer (the moat)
- Conformal prediction on every surrogate output, so every objective carries a calibrated interval, not a bare number.
- Trust region multi fidelity model management: the optimizer may only trust the surrogate inside a validated radius, and crossing the fidelity gap threshold auto triggers a real engine run. This is the literal implementation of "no number leaves without a trust level, and we re validate when we wander into the dark."
- Reliability based constraints (RBDO) on the things that must not fail (structural safety factor, minimum endurance), so the optimizer respects uncertainty instead of gaming the mean.

### Layer F: real optimization and adversarial test invention
- pymoo NSGA-II to produce a true Pareto front across robustness, accuracy, endurance, and mass, instead of collapsing to one scalar.
- BoTorch or Ax for the expensive, high fidelity evaluations (Bayesian, sample efficient).
- Test invention upgraded from gaussian sampling to active search for the conditions that break a design (corner case mining, adversarial scenarios), so robustness is earned against the worst case, not the average.

### Layer G: the real world feedback loop (sim to real)
- Ingest PX4 ULog and ArduPilot logs with pyulog.
- The sim to real gap is large and documented (real drones hit tilt angles far beyond what default sim predicts), so this matters. We do batch system identification on the logs, compare predicted versus flown, and feed the error back to recalibrate the surrogates and the fidelity estimates. Nobody has automated this loop, which is part of the white space.

### Layer H: the product surface (the end goal)
An MCP server plus a REST API. Long jobs follow the 2026 pattern: return a job id
immediately, stream progress, hand back artifact links plus full provenance (which
engine, which fidelity, which scenario produced each number). The agent drives the
loop through tools:
- define_design, run_evaluation (returns objectives plus conformal trust intervals)
- optimize (returns the Pareto front), validate_high_fidelity (re fly survivors)
- explain_result (trace any number back through the event graph), ingest_flightlog
The LLM orchestrates and decides, the engines execute deterministically and stay
auditable. That separation is what makes an agent driven tool you can actually trust.

## Sequencing (ship after every phase, never big bang)

- Phase 0, harden the spine: versioned event schema, working run store on local disk, a fidelity registry. Days.
- Phase 1, real breadth engines: CCBlade plus AVL plus PyBaMM through OpenMDAO. Now it is a real, if small, MDO tool. This is the first thing worth showing.
- Phase 1b, thin MCP wrapper over Phase 1: plug it into Claude early so the loop is tangible long before the heavy engines land.
- Phase 2, calibration layer: conformal intervals on the Phase 1 surrogates, plus the trust region revalidation rule. The moat goes in early, on purpose, because it is cheap and it is the differentiator.
- Phase 3, validation engines: SU2, then MuJoCo for landing, then PX4 SITL in the loop, run on survivors only.
- Phase 4, surrogate and multi fidelity layer with SMT and active transfer learning. This is what unlocks "millions of scenarios."
- Phase 5, real optimization (pymoo NSGA-II plus BoTorch) and adversarial test invention.
- Phase 6, sim to real feedback from real flight logs.
- Phase 7, full MCP and API surface with async jobs, streaming, and provenance.

## Why this wins

Everyone else stops at forward prediction or manual sweeps. Our edge is the loop
that closes (real flights make the model better over time), the trust that is
calibrated (conformal intervals plus trust region revalidation, so the optimizer
cannot lie to itself), and the packaging that is agent native (an agent runs the
whole thing through an MCP, with deterministic engines underneath). That exact
combination does not exist yet, in drones or anywhere adjacent.

## Recommended first build

Phase 0 then Phase 1 (CCBlade plus AVL plus PyBaMM on OpenMDAO), because CCBlade is
the cleanest integration and OpenMDAO gives us gradients for free, and it turns the
current toy into something a drone engineer respects without needing a compute
cluster. Then Phase 1b, the thin MCP wrapper, so you can feel it inside Claude
immediately.
