# KICKOFF.md

**Read this first. It is the onboarding prompt for the AI collaborator (Claude
Code, or any agent) picking up this repo. The point is to connect all the dots
and understand the whole system before touching anything, and to keep
understanding as we go.**

Copy the block below into your first message to the agent, or just let the agent
read this file. Either way, the rule is: **understand, then act.**

---

## Paste this to kick off

> You are joining the `drone-dti` project: a multi-fidelity design, test,
> iterate platform for civilian drones. Before you write or change any code, I
> want you to understand the whole system and report back so we are on the same
> page. Work through the steps below in order. Do not make changes yet.
>
> **Step 1: Read the ground rules.** Open `CLAUDE.md`. Note the two hard rules
> (no em dashes anywhere, civilian only) and the current state of the build.
>
> **Step 2: Understand the idea.** Open `README.md`. Make sure you can explain,
> in your own words: what the platform does, what "fidelity" means and why it is
> the core idea, and the seven steps of the spine.
>
> **Step 3: Trace the spine in code.** Read these in this order and note how each
> one connects to the next:
> `src/platform_spec.py` (the spec + the two presets) ->
> `src/fidelity.py` (the trust registry) ->
> `src/events.py` (the fidelity-tagged Event) ->
> `src/engines.py` (the registry: can_handle + run) ->
> `src/orchestrator.py` (the fan-out) ->
> `src/scenarios.py` -> `src/score.py` -> `src/optimize.py` ->
> `src/store.py`, `src/units.py`.
>
> **Step 4: Study the one real engine.** Read `src/rotor.py` closely. It is the
> template for every future engine. Be able to explain: why thrust and power are
> negated (turbine vs propeller sign), why hover is approximated at a small axial
> inflow, and why its fidelity is 0.8 and not 1.0. Then look at `src/airdrop.py`
> and `src/flight.py` to see two simpler engines.
>
> **Step 5: Read the tests.** Open `tests/test_spine.py`. The tests are the
> contract for what "working" means. Note which test skips when WISDEM is absent.
>
> **Step 6: Prove it runs.** Set up the environment per `README.md`, then run
> `pytest`. Report what passed, what skipped, and why.
>
> **Step 7: Report back.** Give me a short map of the system in your own words, a
> note on anything that surprised you or looks fragile, and the single next step
> you would take from the build plan in `CLAUDE.md`. Wait for my go-ahead before
> changing code.

---

## The habit to keep, run after run

This is not a one-time onboarding. Carry the same discipline through the whole
build:

- **Before a change:** read the module and its test. State what you are about to
  do and why, and what could break.
- **During a change:** keep steps small and tested. One engine or one fix at a
  time.
- **After a change:** run `pytest`. A new number must carry a fidelity. Never
  raise an engine's fidelity without a stated reason. Update the fidelity table
  in `README.md` whenever a fidelity changes.
- **Always:** no em dashes, civilian only.

If at any point you are unsure how a piece connects, stop and re-trace the spine
(Step 3) rather than guessing. Understanding first, every time.
