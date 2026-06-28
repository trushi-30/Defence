# CLAUDE_CODE_BRIEF.md

Paste this whole file into Claude Code as the working brief. It does three
things: states exactly what is wrong with the platform today, defines the moat
(the thing that makes the fix something a competitor cannot cheaply copy), and
lays out an ordered build plan with acceptance tests. Do not change the core
idea or the spine. This is all additive.

Two rules that never bend: no em dashes anywhere, ever. Civilian only (delivery,
agriculture, inspection, mapping, search and rescue). No weapons, targeting,
munitions, or guidance.

---

## How to start (paste this first to Claude Code)

> Read `CLAUDE.md`, `README.md`, `EXTENSION.md`, and this whole file before
> writing anything. Then run `pytest` and confirm 17 pass. Then implement Step 1
> of the build plan below (unify the scorer with the orchestrator and add the
> hover hard-fail), with its test, and stop. Show me the diff and the test
> output before starting Step 2. Do not skip ahead. No em dashes. Civilian only.

Build strictly in the Step order in Part 3. Steps 1 to 3 are load-bearing: until
the optimizer can see structure (Step 3) and is forbidden from gaming blind
spots (Step 2), every "best design" it produces is untrustworthy. Do not build
the front end or the factory output before those, however tempting, because a
polished pipeline around a lying optimizer is the worst possible outcome.

---

## Part 0: who this is for and the bar it must clear (the governing spec)

The customer is a small startup of non-technical founders trying to design a new
civilian drone or aircraft. They cannot author a spec, read a fidelity table, or
interpret a sim result. They want to describe what they are trying to build,
have it designed, tested, and iterated to aerospace-grade rigor, and then go get
it manufactured. Everything in this codebase is judged against whether it serves
that person, end to end, with no gap they could fall through.

Two consequences shape every design decision below:

1. **It must be conversational and opinionated, not a library.** The front end
   (intake) and the output (a plain-language readiness report plus a factory
   package) are first-class product surfaces, not afterthoughts. The founder
   talks; the platform asks the right questions, makes safe defaults explicit,
   and never silently assumes something load-bearing.

2. **"Aerospace-grade" means rigor of process plus brutal honesty about the
   gap, not a false green light.** This is the one claim we must get right or the
   whole thing is a fraud. Simulation alone never certifies an aircraft, not for
   us and not for Lockheed. Physical test articles, instrumented flight tests,
   structural coupons pulled to failure, and a certification trail are
   irreducible. So the platform delivers two things:
   - **Lockheed-level rigor of process:** every design pushed through many
     physics domains at rising fidelity, every number calibrated against real
     data and expressed as a confidence interval, fully documented and traceable.
   - **An honest airworthiness gap list:** in plain language, what has been
     verified in sim and at what confidence, and exactly which physical tests
     must still be run before anything flies or is manufactured. We hand the
     founder the test plan, not a rubber stamp.

   For a customer who does not know what they do not know, that refusal to
   overclaim is the single most valuable feature. A platform that says "here is
   your design, here is what we proved, and here are the four physical tests you
   must pass before this is real" is worth more than one that lies green.

Scope note for Claude Code: the ICP says "drone or aircraft," which is wider
than the multirotor the current engines assume. The architecture is deliberately
vehicle-agnostic (see `optimize.py`), but fixed-wing and eVTOL need their own
engines (lift/drag polars, stall, control authority). Treat the vehicle class as
an explicit early choice in intake (Step 4), and do not let multirotor
assumptions leak into shared code.

---

## Part 1: what is wrong right now (read before touching anything)

The platform is an honest skeleton that is good at the easy third of the problem
and blind to the third that actually kills hardware. Every item below is a real
defect in the current code, not a missing nice-to-have.

1. **Coverage is inverted.** The three real engines (airdrop 0.6, flight 0.5,
   rotor 0.8) model a falling package, momentum-theory hover, and blade-element
   rotor performance. The four things that decide whether a factory-built drone
   survives the real world (structural load survival, landing/contact, perception,
   ground handling) are all 0.0 stubs. The verdict is confident about the
   low-risk parts and silent on the high-risk parts.

2. **The optimizer games its own blind spots.** `optimize.py` evolves designs
   against `score.py`, which only sees airdrop and flight. An evolutionary loop
   maximizes what it can measure and ignores the rest, so it will gladly produce
   a design that is "optimal" on drop accuracy and endurance while being
   structurally absurd, because nothing penalizes the unmodeled dimensions. This
   is worse than a gap: it actively walks into the blind spot.

3. **The two code paths disagree.** `score.py` calls `airdrop._integrate` and
   `flight.simulate_flight` directly and never goes through the orchestrator.
   The rotor engine (the strongest model, 0.8) is not in the optimization loop
   at all. So the thing the optimizer optimizes is not the thing
   `evaluate_design` reports back. They can and will diverge.

4. **The design space is secretly narrow.** `DESIGN_SPACE` knobs (release speed,
   altitude, payload drag, mass, thrust, disk area, battery) and the objectives
   (accuracy of a package drop) make this a payload-airdrop tuner wearing a
   general-purpose costume. It is not yet "design any civilian drone."

5. **Fidelity is asserted, not earned.** The 0.8 on the rotor is a label a human
   chose. No engine has been validated against real propeller data, test-flight
   logs, or hardware. The honesty machinery is well built but it is enforcing
   conventions, not measurements.

6. **The physics simplifications stack.** Sea-level air density everywhere,
   point-mass package, no battery voltage sag, momentum theory, hover faked at a
   small axial inflow, analytic airfoil polar, no rotor-to-rotor interaction or
   ground effect. Each is fine alone. Stacked, the absolute numbers are soft.

7. **Both ends of the pipeline are missing.** You hand-author a `VehicleSpec`
   and get a JSON blob back. There is no natural-language or vision intake, and
   no factory-ready output. The calibrated-uncertainty layer (conformal
   prediction) that would turn the coarse fidelity floor into real confidence
   intervals does not exist.

Bottom line: as a "talk to it, get a factory bundle" product it is not good yet,
because it validates the safe parts, lets the optimizer exploit the unvalidated
parts, runs two disagreeing code paths, leans on unearned fidelity labels, and
has neither end built. The skeleton is sound. The fixes below are the spine of
the actual product.

---

## Part 2: the moat (why our fix is hard to copy)

Most "AI to hardware" tools fail one of two ways. Either they hand you a
confident black-box number with no idea how wrong it is (fast but untrustworthy),
or they run one slow high-fidelity simulation per design (trustworthy but not
iterative, and still uncalibrated). We can be the only one that is fast,
iterative, AND honest, because the honesty is the architecture, not a disclaimer
bolted on at the end. Three properties, built together, are the moat:

- **The optimizer is forbidden from cashing in unvalidated dimensions.** A design
  is never ranked above the fidelity floor of the engines that actually touched
  the dimensions its advantage comes from. If a design wins on something no real
  engine measured, that win is discounted, not banked. A competitor copying our
  fitness function without this gets an optimizer that lies; copying it with this
  requires rebuilding the whole fidelity spine.

- **Fidelity is earned through a sim-to-real loop, not declared.** We ingest real
  test data (bench thrust curves, flight logs, a single test landing) and
  recalibrate each engine's fidelity against ground truth, then conformal
  prediction turns that into calibrated intervals with a coverage guarantee. The
  number we ship is "this design lands within X meters, 90 percent interval,
  validated against N real flights," not "trust me." Nobody can fake this without
  the data pipeline and the calibration math.

- **The factory gate refuses to ship below a calibrated threshold.** The output
  bundle is stamped "production" only when every flight-critical failure mode is
  covered by an integrated engine above an agreed calibrated confidence.
  Otherwise it ships "prototype, for review" and names exactly what is still a
  guess. The product's headline feature is that it will tell you no.

That combination, a fast evolutionary loop that cannot game its blind spots, on
top of engines whose trust is measured against real data and expressed as
calibrated intervals, ending in an output that refuses to overclaim, is the
thing no one else is doing. It is defensible because each piece only works if the
others exist.

---

## Part 3: the build plan (ordered, each step tested)

Work one vertical slice at a time. Run `pytest` before and after each. Every new
number carries a fidelity. Never raise a fidelity without a stated, data-backed
reason. Update the fidelity table in `README.md` in the same change.

### Step 1: unify the scorer with the orchestrator (fixes defects 3 and 2a)
- Problem: `score.py` bypasses the orchestrator and ignores the rotor engine.
- Do: route scoring through `orchestrator.evaluate` (or a shared in-memory core
  the orchestrator also uses) so the rotor's hover verdict feeds fitness. Add a
  hard-fail objective: a design that cannot hover (rotor `rotor_can_hover` == 0)
  gets fitness 0 regardless of drop accuracy.
- Accept: a new test where a design that scores well on drop but fails rotor
  hover gets fitness 0. Existing `test_optimizer_improves_fitness` still passes.

### Step 2: fidelity-aware fitness that cannot game blind spots (the moat, fixes defect 2)
- Do: extend `score.py` so fitness is computed per dimension and each dimension's
  contribution is multiplied by the fidelity of the engine that produced it.
  Dimensions with no integrated engine (structure, contact, perception) contribute
  0 and are listed in a `uncovered_dimensions` field on the result. Add a
  `confidence` = fidelity floor of the dimensions that actually moved the score.
- Accept: a test proving that adding a fake "win" on an uncovered dimension does
  not raise fitness, and that `uncovered_dimensions` lists the four stubs.

### Step 3: first dangerous engine, structural load survival (fixes defect 1, highest value)
- Do: build `src/structural.py` following the `rotor.py` template exactly. Start
  simple and honest: closed-form beam/arm bending under thrust and a landing
  load case, fidelity 0.5, not FEA yet. Emit fidelity-tagged `Event`s
  (`arm_safety_factor`, `survives_landing_load`). Register in `engines.py` and
  `fidelity.py`. Now the optimizer in Step 2 can see structure and stops
  producing flimsy winners.
- Accept: a smoke test where a thin-armed heavy design fails the safety factor
  and a sane design passes. README fidelity table updated to structural 0.5.

### Step 4: natural-language intake to a VehicleSpec (front end, fixes defect 7a)
- Do: add an MCP tool `propose_spec(brief, image_refs=None)` in `mcp_server.py`
  that returns a `VehicleSpec` dict plus `assumptions` and `confidence`. It does
  NOT estimate performance, it only translates intent into the typed input,
  validating against `VehicleSpec` fields (reuse `_build_spec`'s field check).
  Vision is intake-only and must never be confused with the perception engine.
- Accept: a test that a plain-English brief yields a valid spec and that every
  guessed field is listed in `assumptions`.

### Step 5: sim-to-real calibration loop (the moat, fixes defect 5)
- Do: add `src/calibrate.py` that ingests real measurements (a CSV of bench
  thrust vs rpm, or logged landing outcomes) and compares them to the engine's
  prediction, producing a measured error distribution. Use that to set the
  engine's fidelity from evidence instead of by hand, and record the dataset and
  date alongside the new fidelity in `fidelity.py`.
- Accept: a test that feeds synthetic "real" data matching the model and shows
  fidelity rises, and mismatched data shows it does not.

### Step 6: conformal prediction for calibrated intervals (Layer E, the moat)
- Do: add `src/conformal.py` that wraps the scorer's per-dimension errors (from
  Step 5's residuals) and emits calibrated prediction intervals with a target
  coverage (e.g. 90 percent). Attach the interval and its coverage to every
  reported metric.
- Accept: a test on held-out synthetic data that empirical coverage is within
  tolerance of the target.

### Step 7: factory package with a refusal gate (back end, fixes defect 7b)
- Do: add MCP tools `design_report(run_id)` (spec sheet + per-engine verdicts +
  intervals, buildable now) and `package(run_id)` (BOM + parameter table now;
  CAD via a parametric kernel later). `package` reads the calibrated confidence
  and stamps "production" only above the threshold for all flight-critical
  failure modes, otherwise "prototype, for review" with the uncovered list.
- Accept: a test that a design with stub-covered critical modes returns
  "prototype" and names the stubs, and a fully covered design returns
  "production."

### Then: remaining engines per CLAUDE.md
B3 contact/landing (MuJoCo), upgrade structural to FEA, B2 perception (PX4 SITL +
Gazebo), B4 multibody (Chrono). Each off 0.0 the same way, each calibrated via
Step 5, each automatically appearing in `evaluate_design` and the fitness with
no serving change.

---

## The end-to-end call, once this is built

You speak to Claude. `propose_spec` turns it into a spec you confirm.
`optimize_design` evolves it with a fitness that cannot game blind spots.
`evaluate_design` reports calibrated intervals from engines whose trust was
measured against real data. `package` either hands you a production bundle or
tells you exactly what is still a guess and refuses to overclaim. That last
sentence is the product.

Discipline, every step: understand before you act, read the module and its test
first, keep steps small and tested, every number carries a fidelity, no em
dashes, civilian only.

---

## Part 4: definition of done for the end-to-end product

The product is "done enough to put in front of the ICP founder" when all of the
following are true at once. Use this as the acceptance test for the whole thing,
not just the steps.

1. A non-technical person can describe a vehicle in plain language (and optionally
   a sketch) and get back a valid design with its assumptions surfaced, without
   ever editing a spec by hand.
2. The optimizer's chosen design is trustworthy in the precise sense that every
   dimension contributing to its score is backed by an integrated engine, and any
   uncovered dimension is reported, not silently scored as zero risk.
3. Every reported metric carries a calibrated interval and a coverage figure
   derived from real data, not a hand-assigned fidelity label.
4. The output is two artifacts: a plain-language readiness report and a factory
   package, and the package refuses the "production" stamp unless every
   flight-critical failure mode is covered above the agreed calibrated threshold.
   Below it, the package is stamped "prototype, for review" and lists the exact
   physical tests still required before manufacture.
5. The four currently-stubbed engines (structural, contact, perception,
   multibody) are integrated and calibrated, or are explicitly named in the
   airworthiness gap list as not-yet-covered. There is no silent gap anywhere.

If any one of these is false, the platform is not yet end to end for this ICP,
and the readiness report must say so in plain language.

---

## Part 5: self-critique of this plan (read so you do not repeat my mistakes)

Honest risks in the plan above, and how to handle them:

- **The hardest, highest-value engines are last.** Structural (Step 3) is only a
  closed-form starter at 0.5; real load survival needs FEA, and contact,
  perception, and multibody are large efforts each. Do not let the early, easy
  wins (intake, reports) create the illusion the product is close. The airworthiness
  bar is set by the hardest engine, not the prettiest screen.
- **Calibration needs real data the founder may not have yet.** Steps 5 and 6
  assume bench or flight measurements. Until those exist, intervals are calibrated
  against the engines themselves, which is weaker. Make that limitation explicit
  in the readiness report; do not present self-calibrated intervals as if they
  were validated against hardware.
- **"Aircraft" is a much bigger scope than the current multirotor engines.**
  Fixed-wing and eVTOL need new aerodynamics, stall, and control-authority models.
  Pick one vehicle class first, ship it end to end honestly, then widen. A shallow
  pipeline that claims to handle everything is exactly the failure mode this
  project exists to avoid.
- **The refusal gate is the product, and it is the thing under the most pressure
  to weaken.** Every demo will tempt you to lower the threshold so the package
  shows "production." Do not. The first time it stamps production on a design that
  later fails a physical test, the trust that is the entire moat is gone and does
  not come back.
- **Two code paths already drifted once** (scorer vs orchestrator, Step 1 and
  defect 3). Whenever you add a path that computes a number, ask which other path
  computes the same number and whether they agree. Divergence is the recurring
  bug in this codebase.

The single sentence to keep: this product wins by being the one that tells the
truth about what it has and has not proven. Build everything in service of that,
and refuse anything that erodes it.
