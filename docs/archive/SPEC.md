# Spec: Two-Engine Hardware Test Harness

## North star
An API you talk to from inside Claude to design and stress-test defense hardware
concepts. Describe a drone, run it across scenarios, get diagnostics back that make
the next design better. We do not build physics. We orchestrate engines that exist,
and we own the layer that does not: a shared scenario format, a unified event log,
a cross-engine diff, and an honesty score on every result.

This weekend we prove the whole thesis with two engines and the layer that connects them.

## The product in one sentence
One API. Define a scenario once. It runs across multiple engines. You get back unified,
diffable, fidelity-tagged diagnostics.

---

## Architecture

```
                 +------------------+
   scenario.json |   API (FastAPI)  |
  -------------> |  /run /runs /diff |
                 +---------+--------+
                           |
              +------------+------------+
              |                         |
        Engine 1                   Engine 2
     Perception                Flight dynamics
   (footage -> detections)   (params -> trajectory)
              |                         |
              +------------+------------+
                           |
                   Unified event log
                   (one schema, SQLite)
                           |
                   Diff + honesty layer
                           |
                       Gradio UI
```

## The spine: one event schema for both engines

Everything both engines produce becomes a row in the same shape. This is the most
important design decision in the project. Get it right and everything else is easy.

```json
{
  "run_id": "uuid",
  "engine": "perception | dynamics",
  "t": 1.24,                 // seconds into the scenario
  "kind": "detection | state | metric | event",
  "label": "tank",           // or "flight_time", "thrust_margin", etc.
  "value": 0.0,              // numeric result for metrics
  "payload": {},             // bbox for detections, pose for states
  "fidelity": 0.7,           // how much to trust this number, 0 to 1
  "meta": {}                 // engine version, assumptions, notes
}
```

## Engine 1: Perception (mostly built)
Input: an mp4 plus a list of target classes.
Output: detection events (label, confidence as fidelity, bbox in payload) plus an
annotated video for the demo.
Status: running. We adapt it to emit the shared schema above.

## Engine 2: Flight dynamics (to build, pure Python, we own it)
Input: hardware parameters. Mass in kg, max thrust in N, drag coefficient, battery
capacity, plus a simple mission (take off, fly to a waypoint, hover).
Model: reduced-order quadrotor. Honest first-order physics, not CFD. Runs anywhere,
no toolchain.
Output:
- state events: position, velocity, attitude over time.
- metric events: estimated flight time, thrust margin, whether the mission completed,
  max speed.
- a fidelity score reflecting that this is reduced-order, so the honesty layer is real.

The demo moment: raise the mass, re-run, and flight time drops, thrust margin shrinks,
and at some point the mission fails. The diff shows exactly that.

## Diff + honesty layer
Given two run_ids, return a structured delta:
- metrics that changed and by how much (flight time -4 min, thrust margin -30 percent)
- detections that appeared or disappeared
- every line carries the lower of the two fidelity scores so the user knows how much
  to trust the comparison

## API (FastAPI)
- POST /run        body: scenario.json -> returns run_id
- GET  /runs/{id}  -> events + summary for one run
- GET  /diff?a=&b= -> structured delta between two runs

## UI (Gradio)
- pick or upload a scenario, hit run
- see the annotated video and a telemetry plot
- pick two runs and see the diff side by side

---

## Build order (the baby steps, in order)
1. Lock the shared event schema as a small Python module.
2. Adapt the perception engine to emit events in that schema.
3. Build the flight dynamics engine emitting the same schema.
4. Unified event store (SQLite, one row per event, indexed by run_id).
5. Diff function across two runs.
6. FastAPI wrapper: /run, /runs, /diff.
7. Gradio UI: run a scenario, view results, diff two runs.
8. Demo polish: one perception run, two dynamics runs with different mass, show the diff.

## What we are explicitly NOT doing this weekend
- No building a physics engine. Reduced-order only.
- No PX4, Gazebo, Isaac, or CFD integration. That is the funded roadmap, not the demo.
- No fine-tuning, no datasets, no live screen capture.
- No real LLM orchestration. The "AI designs hardware" story is shown by the API shape,
  not a live agent loop.

## The pitch on Sunday
Today: two engines, one API, unified diffable diagnostics with a fidelity score on
every result. Tomorrow: the same interface in front of the heavy validated simulators.
We built the layer. The industry already built the engines. The endgame is designing
the next aircraft through this API instead of a five-year R&D cycle.
