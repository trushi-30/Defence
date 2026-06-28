# Plan v2: Terminal Strike Validation for Attack Drones

## The company in one line
Best in the world at predicting whether an attack drone hits its target, and why.
A specialized physics engine for the terminal phase of strike drones, wrapped in a
test harness that lets builders see, diff, and improve their accuracy before they fly.
For everything outside the niche, we orchestrate open-source engines.

## Why this niche (grounded in research)
- Physics gap: coupled drone-plus-munition delivery is rated "extreme" defense
  relevance and is modeled by NO mainstream simulator. Payload is treated as dead
  mass, release as instantaneous. Nobody can tell you where the munition lands.
- Commercial pull: loitering munitions and bomber/dropper drones are the largest,
  best-funded, most urgent category (300k+ one-way-drone pipeline, dedicated programs).
- Moat: accuracy validation data from real drop tests compounds and cannot be copied.
- Fit: it unifies the two engines we are already building into one mission.

Runner-up considered and declined: counter-UAS interceptors (clearest contract money
but concentrated in primes who build internal tools; physics gap is more guidance
than aerodynamics). Same engine pair can extend there later.

## ICP
Small and mid-size strike / loitering-munition builders, the Brave1 / Ukraine-aligned
ecosystem, and defense hardware startups scaling under programs like LASSO. They
iterate fast on 3D-printed airframes and cannot build internal simulation stacks.
Primes are not the first customer.

## Honest constraint
Munition-delivery simulation is weapons-related and will sit under ITAR / export
control. Shapes who we sell to (US, allies, licensed sales to Ukraine). No impact on
the hackathon, real impact on the company.

## The two engines, one mission
- Engine 1, Perception (built): the targeting front end. Can the drone see and hold
  lock on the target through the dive (motion blur, smoke, range)?
- Engine 2, Terminal delivery physics (to build): the back end. Given drone state at
  release and a payload, where does the munition land? Outputs impact point and CEP.
- Together they answer: did we hit, and what change improves the hit rate.

## Engine 2 scope
- v0 (weekend): ballistic release model. Projectile with drag, released from a moving
  drone (carries the drone's velocity), wind drift, gravity, to an impact point.
  Outputs impact point, miss distance, and CEP over repeated runs. Honest fidelity
  score, because downwash and release transients are not yet modeled.
- Moat path (company): downwash on the falling munition, release transients on the
  parent drone, vortex ring state in aggressive descent, validated against real
  drop-test and flight logs.

## Feature ring (same ICP, does not exist today)
1. Release-solution solver (inverse sim: how to aim to hit)
2. Accuracy regression diff (change design, see CEP get better or worse)  [weekend]
3. Payload / range / accuracy tradeoff sweep                              [weekend]
4. Scenario and wind library (crosswind, urban canyon, open field)
5. EW / GPS-denial to miss-distance overlay
6. Perception-in-the-loop targeting (lock through the dive)               [weekend]
7. Real-log validation and calibration (the data flywheel, the moat)
8. Auto design performance report (range, payload, CEP, flight time)

## Weekend demo (the screen that sells it)
A strike-drone config flies a terminal run. Engine 1 shows the camera holding or
losing target lock. Engine 2 shows the munition release and where it lands, with a
CEP ring on the target. Change the payload mass or release speed, re-run, and the
diff shows the impact point move and the CEP shrink or grow, side by side. One
config hits, one misses, and you can see exactly why.

## Build order (updated)
1. Confirm perception engine on footage.                         (in progress)
2. Lock the shared event schema.
3. Adapt perception engine to emit the schema (targeting + lock).
4. Build Engine 2: ballistic terminal delivery (impact point + CEP).
5. Unified event store (SQLite, by run_id).
6. Diff across two runs, focused on impact point and CEP.
7. FastAPI: /run, /runs, /diff.
8. Gradio UI: run a config, see lock + impact + CEP ring, diff two runs.
9. Demo polish: a hit config vs a miss config, shown side by side.

## What we are NOT doing this weekend
No downwash/release-transient/VRS modeling, no real-log calibration, no PX4/Gazebo/
Isaac/CFD, no fine-tuning, no live LLM agent loop. Those are the funded roadmap.
