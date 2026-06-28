# EXTENSION.md

How the platform grows from "a Python library that scores a spec" into "I speak
to Claude and a factory-ready hardware package comes out the other end." This is
purely additive. It does not change the spine, the fidelity discipline, or the
two hard rules (no em dashes, civilian only). Every piece below sits on top of
what already runs.

The shape of the whole thing is one pipeline with the existing platform as its
trusted middle:

```
  voice / text / image  ->  INTAKE  ->  VehicleSpec  ->  [ the platform today ]
                                                          orchestrator + engines
                                                          score + optimize
                                                              |
                                                              v
                                              fidelity-stamped verdict + best design
                                                              |
                                                              v
                                              PACKAGE  ->  factory-ready bundle
```

The platform today is the middle box, reachable now through `mcp_server.py`
(Layer S). The two new boxes are INTAKE (front) and PACKAGE (back). Neither is
allowed to invent trust the engines did not produce.

---

## What already exists (do not rebuild)

- The spine: `VehicleSpec` in, every engine fans out, fidelity-tagged `Event`s
  out, SQLite store, multi-objective fitness clamped to the fidelity floor, an
  evolutionary loop that iterates the design.
- Three real engines: airdrop (0.6), flight (0.5), rotor / CCBlade (0.8). Four
  honest stubs at 0.0: perception, contact, multibody, structural.
- Layer S serving slice (`src/mcp_server.py`): exposes `list_presets`,
  `fidelity_report`, `evaluate_design`, `score_design`, `optimize_design` as MCP
  tools. This is what makes Claude able to drive the platform by voice or text
  right now.

Everything below is new work, each item a self-contained feature.

---

## Gap 1: INTAKE, natural language and vision to a VehicleSpec

Goal: an agent (Claude) turns "I need a quad that carries a two kilo medical
parcel ten kilometers and lands on a rooftop pad" or a photo of a sketch into a
valid `VehicleSpec`, then calls the existing tools.

The honest way to build this without faking physics:

- Add one MCP tool, `propose_spec(brief: str, image_refs: list | None)`, that
  returns a `VehicleSpec` dict **plus** a `assumptions` list and a
  `confidence` field. It does not estimate performance. It only translates
  intent into the typed input the engines already accept.
- The model (Claude) does the language and vision parsing. The tool's job is to
  validate the result against `VehicleSpec`'s fields (reusing `_build_spec`'s
  field check) and to record what was assumed versus stated, so nothing is
  silently invented.
- Vision is intake-only at first: read a sketch or reference photo to seed
  geometry and payload guesses. It is not the perception engine (that is Gap 3).
  Keep the two separate so a fuzzy intake guess never masquerades as a validated
  perception number.

Fidelity note: INTAKE produces an input, not a result, so it carries no engine
fidelity. The `assumptions` and `confidence` fields are how it stays honest:
they tell the downstream verdict which inputs were guessed.

---

## Gap 2: a real verdict that covers more than flight and drop

Right now `evaluate_design` only truly validates airdrop, flight, and rotor. A
"ready to send to a factory" claim is dishonest while landing survival,
structure, perception, and ground handling are 0.0 stubs. These are already the
B2 to B5 items in `CLAUDE.md`; the extension does not add new ones, it just
states why they are on the critical path for this feature:

- B3 contact / landing (MuJoCo): does the airframe survive touchdown.
- B5 structural (FEA): does the frame survive flight and landing loads.
- B2 perception (PX4 SITL + Gazebo): can it find and hit the landing zone.
- B4 multibody (Chrono): ground handling for wheeled or legged variants.

Each follows the `rotor.py` template exactly: a module emitting fidelity-tagged
`Event`s, an `Engine` subclass with a real `can_handle`, an entry in
`fidelity.py`, a smoke test, and a README fidelity-table update in the same
change. As each lands, its slot rises off 0.0 and the platform's verdict
automatically covers one more failure mode. No serving code changes; the new
engine just appears in `evaluate_design`'s report.

---

## Gap 3: PACKAGE, a factory-ready bundle from the winning design

Goal: take the best design the optimizer found and emit what a contract
manufacturer actually needs. This is a new back-end stage, additive, and it must
refuse to emit a "production" package whose fidelity floor is too low.

A staged build, each stage useful on its own:

1. `design_report(run_id)`: a human-readable spec sheet of the chosen design,
   its per-engine verdicts, and its fidelity floor. Pure formatting over data
   that already exists. Buildable now.
2. Bill of materials and parameter table: motors, props, battery, frame from the
   spec, with the assumptions from INTAKE attached. Buildable now, low fidelity,
   labelled as such.
3. Geometry and CAD: parametric model generation (e.g. via a CAD kernel such as
   CadQuery / OpenSCAD) driven by the validated spec fields. New work, and the
   first place "manufacturing" fidelity appears, so it gets its own fidelity
   entry rather than borrowing the engines'.
4. Manufacturing checks: DFM rules, tolerances, mass and CG reconciliation
   against what the engines assumed. New work.

Hard gate: `PACKAGE` reads the run's fidelity floor and refuses to stamp a
bundle "production ready" unless every engine that bears on a flight-critical
failure mode is integrated and above an agreed threshold. Below that it emits a
"prototype / for review" bundle and says exactly which engines are still stubs.
This is the same honesty rule as the scorer, applied at the output.

---

## The end-to-end call, once the gaps are filled

1. You speak to Claude. Claude calls `propose_spec` (Gap 1) and shows you the
   spec plus its assumptions. You confirm or correct.
2. Claude calls `optimize_design`, then `evaluate_design` on the survivors
   (Gap 2 engines now covering landing, structure, perception, ground).
3. Claude calls `design_report` then `package` (Gap 3). If the fidelity floor is
   high enough, you get a production bundle; if not, you get a prototype bundle
   that names exactly what is still unvalidated.

At no point does a number outrun the model that produced it. That is the whole
point, and the extension keeps it.

---

## Suggested order for Claude Code

One tested vertical slice at a time, smallest real win first:

1. `propose_spec` intake tool (Gap 1, text only), with a test.
2. `design_report` and BOM (Gap 3 stages 1 to 2), with a test.
3. One engine off 0.0 (Gap 2): B3 contact / landing is the highest-value for the
   "survives a factory-built drone's first landing" story.
4. Vision in INTAKE (Gap 1, images).
5. Remaining engines (B5 structural, then B2 perception, then B4 multibody).
6. CAD and DFM in PACKAGE (Gap 3 stages 3 to 4) with their own fidelity entry.
7. Layer E conformal prediction for calibrated intervals on top of the floor.

Run `pytest` before and after each. Every new number carries a fidelity. Never
raise a fidelity without a stated reason. No em dashes, civilian only.
