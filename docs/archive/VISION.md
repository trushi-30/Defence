# Vision: From a Hit-Prediction Tool to the Design Layer for Autonomous Hardware

## Google then, Google now
Google started as one narrow thing done better than anyone: search. It became the
layer the internet is organized through. Our narrow thing is predicting whether an
attack drone hits, done better than anyone. The endgame is the design and validation
layer that all autonomous hardware is born through: air, ground, and sea.

## The endgame in one paragraph
An engineer, or an AI agent acting for them, describes intent in plain language
("intercept a cruise missile at 20 km, minimize radar cross-section, hit within two
meters"). The platform generates thousands of candidate designs, evaluates each across
millions of threat and environment scenarios using fast neural-physics models, runs a
closed loop where the AI proposes and the simulator judges until the design converges,
and returns a certified, manufacturable spec. The moat underneath it is fielded data,
a scenario library no one else has, and regulatory trust. Not a tool engineers use.
The environment autonomous systems are created in.

## The path of expansion, in stages

Stage 1, now to ~year 3: terminal accuracy grows into full mission simulation. Beyond
where the munition lands, you simulate the whole attack run, sensors under jamming,
evasion, coordination. The test harness consumes every open and proprietary simulator
and becomes the orchestration layer. Pricing moves from per-run to per-platform per-year.
Field telemetry starts flowing back into calibration, and the data moat begins.

Stage 2, ~year 3 to 5: from drones to all unmanned systems. The same backbone serves
ground robots, surface and underwater vessels, swarms. The scenario library, threats,
weather, electromagnetic environments, adversary behavior, becomes the industry reference,
the way Cadence and Synopsys became the substrate every chip flows through.

Stage 3, ~year 5 to 8: AI-native generative design and autonomous R&D loops. Sketch
performance targets, get ten thousand variants, neural surrogates score them in
milliseconds, a learning loop refines the frontier. The precedent is materials and drug
discovery, where closed-loop AI collapsed timelines from decades to a couple of years.
The defense version takes a rough idea to flight-tested hardware in eighteen months
instead of five years.

Stage 4, ~year 8 to 12: certification as a product, and dual-use. The platform proves
to regulators that anything designed and validated on it meets a standard. That unlocks
logistics, agriculture, inspection. A marketplace appears: validated motors, sensor
modules, battery and thermal tradeoffs, each with pre-certified performance. Scenario
libraries become a licensed service.

Stage 5, ~year 12 to 20: the regulatory and data moat compounds. Certification bodies
treat the platform's validation as ground truth, so designing on it is the fast path to
approval. Thousands of fielded systems feed continuous recalibration. Owning the design
floor of autonomous hardware the way the EDA giants own chip design.

## The genuine moats
1. Fielded data. Real-to-sim calibration from thousands of flight hours and real
   engagements cannot be faked or caught up on quickly.
2. Regulatory trust. Once defense and aviation bodies accept the platform's validation,
   a competitor must rebuild decades of institutional trust.
3. Scenario library. Decades of threats, weather, tactics, and sensor degradation are
   time-expensive to assemble, not just IP-expensive.
4. Neural surrogate quality. If learned models predict reality better than slow solvers,
   iteration gets faster and cheaper, and that compounds with more data.

## The honest risks
1. AI-native hardware design is proven in chemistry and materials, not yet at scale for
   flying hardware. "AI proposes a design" to "it actually flies the mission" is the
   unproven link.
2. Dual-use is legally fraught. Export control and the line between a simulation engine
   and a munitions-grade scenario library will constrain geography and customers.
3. Regulatory trust is a moat and a fragility. One certified system failing in a way the
   platform should have caught could collapse the trust narrative. The liability bar is
   far higher than for EDA tools, because lives are involved.
4. Compute cost. Generating and scoring a hundred thousand variants per cycle is heavy.
   It pays off for high-value systems like aircraft and missiles, less so for disposable
   drones, so the premium end is the real market.

## The analogues that prove the pattern
Synopsys and Cadence turned circuit simulation into the substrate all chips are designed
on (Synopsys acquiring Ansys for about 35 billion shows the multi-physics expansion).
Anduril's Lattice became the runtime for autonomous mission orchestration. SpaceX and
Tesla proved in-house simulation shortens hardware cycles and creates cost advantage.
The one unproven piece, AI driving the inner loop of hardware design, is exactly where
the research frontier is now.

## The line for a pitch
"We start by telling drone builders whether they will hit. We end as the design and
validation layer that every autonomous system is built and certified through. Search was
one box. This is one question: will it work. We answer it for all autonomous hardware."
