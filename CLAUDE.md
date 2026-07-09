# CLAUDE.md

Context and working agreement for the AI collaborator on this repo. Read
`KICKOFF.md` first for how to onboard; this file is the standing reference.

---

## Two rules that never bend

1. **No em dashes. Anywhere. Ever.** Not in code comments, not in docs, not in
   commit messages, not in chat. Use commas, parentheses, or the word "to" for
   ranges. This is a hard standing preference, not a style suggestion.

2. **Civilian only.** This platform designs civilian drones: delivery,
   agriculture, inspection, mapping, search and rescue. It does **not** do
   weapons, targeting, munitions, or guidance, and it is never extended in that
   direction. If a request drifts toward weaponization, stop and say so.

---

## What this project is

An end-to-end **design, test, iterate** platform for hardware, specialized for
civilian drones. You hand it a vehicle spec; it runs that design through many
physics scenarios across several engines, stamps every number with the fidelity
of the model that produced it, and iterates the design automatically toward a
set of targets. The end product is an MCP server plus a REST API that any agent
can plug into.

The moat is **honesty and calibration**: every number is tagged with a fidelity,
and a ranking is never trusted past its fidelity floor. See `README.md` for the
fidelity scale and the spine diagram.

---

## How the code is shaped

Flat modules under `src/`, imported by bare name (`from events import Event`).
`pyproject.toml` sets `pythonpath = ["src"]` so this works in tests and
`pip install -e .` exposes it. **Do not** rename modules or convert to a
namespaced package casually; many files import each other by bare name and a
rename touches all of them. A namespaced package (`dti.events`, `dti.store`) is
a noted future refactor, not a now task.

Key modules: `platform_spec.py` (the spec + presets), `engines.py` (registry),
`events.py` (the Event schema), `orchestrator.py` (fan-out), `scenarios.py`,
`score.py` (fitness with fidelity floor), `optimize.py` (the evolutionary loop),
`store.py` (SQLite), `units.py` (the unit sanity guard), `fidelity.py` (the one
trust registry). Engines: `airdrop.py`, `flight.py`, `rotor.py`.

---

## Current state

**Layer 0 (spine hardening): done.** Units guard, fidelity registry, event
schema, orchestrator fan-out, score, and the optimize loop all run end to end.
The optimizer measurably climbs fitness on the poor preset.

**Layer B1 (first real engine): done.** `rotor.py` wraps CCBlade (BEMT, bundled
in NREL WISDEM) at fidelity 0.8, registered in `engines.py` and `fidelity.py`.
Verified sane: the parcel preset hovers (TWR around 1.2), the heavy ag preset
cannot (TWR around 0.44), consistent with the momentum-theory flight engine.

Three gotchas already handled, keep them in mind:
- CCBlade returns turbine-sign thrust and power (negative for a propeller); the
  engine negates them.
- `jsonschema>=4.18` is required or the WISDEM import breaks (see README).
- The numeric stack is **hard-pinned** (numpy 2.2.6, scipy 1.15.3, wisdem 4.0.5,
  openmdao 3.44.0). Newer numpy/scipy change interpolation return shapes and the
  CCBlade airfoil loop then raises "only 0-dimensional arrays can be converted to
  Python scalars". Verified-good set is in requirements.txt. Do not bump these
  without re-running the rotor smoke test (`test_rotor_hover_verdicts`).

---

## Build plan (what comes next)

Rough order, each new engine follows the same pattern as `rotor.py`:

- **B2 perception**: PX4 SITL + Gazebo + object detection harness. Fidelity rises
  from 0.0 once it actually runs.
- **B3 contact/landing**: MuJoCo touchdown and contact dynamics.
- **B4 multibody**: Project Chrono ground and terramechanics for wheeled/legged.
- **B5 structural**: FEA (Code_Aster or FEniCS) airframe load survival.
- **Layer C**: scenario coverage and richer fitness objectives.
- **Layer E**: conformal prediction for calibrated intervals on top of the coarse
  fidelity floor.
- **Layer S (serving)**: wrap the orchestrator as an MCP server + REST API.

When you add an engine: implement it as a module emitting fidelity-tagged
`Event`s, register an `Engine` subclass in `engines.py` with a real `can_handle`,
add its entry to `fidelity.py`, and add a smoke test in `tests/`. Update the
fidelity table in `README.md` in the same change.

---

## Working agreement

- **Understand before you act.** Read the relevant module and its tests before
  changing it. Run `pytest` before and after a change.
- **Keep the spine honest.** A new number must carry a fidelity. Never raise an
  engine's fidelity without a stated reason (a validation, a sanity check).
- **Small, verified steps.** Prefer one engine or one fix at a time, tested,
  over a large unverified change.
- **Match the existing style**: plain modules, prose docstrings that explain the
  physics and the limits, a `not_modeled` / caveats list on each engine.

---

## Shared team brain (cross-chat context sync)

### What this is and why it exists

The physics side of this repo answers "is this drone design any good." This
section is about a different problem: several people on the team each run
their own local Claude session against this same MCP server, and none of them
automatically know what the others have learned. One person's Claude finds out
a client's real requirement, decides on a spec, or gets a contact's details,
and nobody else's Claude has any way to know that happened.

The goal is one shared brain, many chats. Every teammate keeps their own
Claude session (their own chat, their own questions, their own pace), but
there is exactly one place that holds the facts everyone should already know:
contacts, decisions, project status, and glossary terms. A new hire gets the
MCP connection and this file, nothing else, and their first session already
knows what the team knows.

This is deliberately separate from the run store (`store.py`, SQLite events
per run) and the physics honesty discipline (fidelity floors). Notes are plain
text, not physics, and carry no fidelity number. Do not conflate the two.

### Architecture

Four ways to run the shared brain, picked automatically by what is configured
in the environment (checked in this order: Supabase, then Slack, then the
self-hosted REST brain, then local-only as the fallback nobody has to set up
on purpose). Supabase is the recommended default when the team just wants a
shared brain and does not already live in Slack: nothing to host, one hosted
Postgres row per note, and every teammate reads and writes it directly with
the project's anon key. Slack is the recommended default when the team wants
the notes stream to also be a scrollable channel a human can read.

```
Person A's Claude              Person B's Claude              Person C's Claude
   (local MCP server)             (local MCP server)             (local MCP server)
   SUPABASE_URL set                 SUPABASE_URL set                 SUPABASE_URL set
   SUPABASE_KEY set                 SUPABASE_KEY set                 SUPABASE_KEY set
        |                               |                               |
        |    post_note / get_notes over the project's REST endpoint     |
        +---------------------+---------------------+-------------------+
                              v
                     one Supabase project
                     the notes table is the shared brain
```

If the team already lives in Slack, the same architecture works with a Slack
channel doubling as the brain:

```
Person A's Claude              Person B's Claude              Person C's Claude
   (local MCP server)             (local MCP server)             (local MCP server)
   SLACK_BOT_TOKEN set              SLACK_BOT_TOKEN set              SLACK_BOT_TOKEN set
   SLACK_CHANNEL_ID set             SLACK_CHANNEL_ID set             SLACK_CHANNEL_ID set
        |                               |                               |
        |         post_note / get_notes over the Slack Web API          |
        +---------------------+---------------------+-------------------+
                              v
                     one Slack channel
                     the shared brain, readable by humans too
```

If the team would rather host its own server instead, the same architecture
works with a self-hosted REST instance, swapping to one environment variable:

```
Person A's Claude              Person B's Claude              Person C's Claude
   (local MCP server)             (local MCP server)             (local MCP server)
   DTI_BRAIN_URL set               DTI_BRAIN_URL set               DTI_BRAIN_URL set
        |                               |                               |
        |            post_note / get_notes over HTTP                    |
        +---------------------+---------------------+-------------------+
                              v
                 rest_api.py, running once, somewhere
                 everyone on the team can reach it
                              v
                        notes.db (SQLite)
                     the one shared brain
```

Either way, each person still runs their own local `mcp_server.py` for the
physics tools (`run_design`, `evaluate_design`, `optimize_design`, and so on
all stay local and fast). Only the notes tools (`post_note`, `get_notes`,
`sync_status`) reach out to the shared brain, and only when it is actually
configured in that person's environment. With nothing configured, that
person's notes stay local to their own machine, which is honest but not
shared, and `sync_status` says so plainly.

### The pieces, and where they live

- `src/notes.py`, the sync logic, in priority order:
  - **Supabase mode** (`SUPABASE_URL` and `SUPABASE_KEY` set): `post_note`
    inserts one row into the project's `notes` table via its auto-generated
    PostgREST endpoint (`<url>/rest/v1/notes`), `get_notes` selects and
    filters rows the same way (`tag=eq.<tag>`, `ts=gt.<since>`,
    `order=ts.asc`). The anon key is treated as a shared team secret; the
    setup SQL turns row-level security off so every teammate reads and writes
    with the same key.
  - **Slack mode** (`SLACK_BOT_TOKEN` and `SLACK_CHANNEL_ID` set, Supabase not
    configured): `post_note` posts a formatted line (`*[tag]* _author_: text`)
    to the channel via `chat.postMessage`; `get_notes` reads real channel
    history via `conversations.history` and parses that same format back out,
    quietly skipping any ordinary human message that is not in note format.
  - **Remote mode** (`DTI_BRAIN_URL` set, neither Supabase nor Slack
    configured): every `post_note` / `get_notes` call becomes an HTTP call to
    that URL's `/notes` endpoints instead of writing locally.
  - **Local-only** (nothing set): SQLite on this machine, no network, no
    sharing.
  - None of the four silently downgrades to a weaker one. If the configured
    shared mode is unreachable, `post_note` and `get_notes` raise, because a
    note that looks shared but only landed on one laptop (or never posted at
    all) is worse than an honest failure.
- `src/rest_api.py`, the `/notes` (POST) and `/notes` (GET) endpoints, used
  only in remote mode. Whoever runs this process on a reachable machine, that
  process is the brain. It always writes and reads its own local `notes.db`.
- `src/mcp_server.py`, the tools an agent actually calls: `post_note`,
  `get_notes`, `sync_status`. These are thin wrappers over `notes.py`,
  following the same `core_*` plus `@server.tool()` pattern as every other
  tool in this file. They do not know or care which of the three modes is
  active; that is entirely `notes.py`'s job.
- `tests/test_mcp_server.py` and `tests/test_rest_api.py` both have notes
  coverage: local round trip, the since filter, mode priority (Supabase wins
  over Slack, Slack wins over remote), Slack post/get against a mocked Slack
  API, Supabase post/get/sync-status against a mocked PostgREST endpoint, and
  the "unreachable brain raises rather than fakes success" case for every
  shared mode.
- `scripts/supabase_setup.sql`, the schema and permissions the Supabase
  project needs before any teammate can point at it. Paste it into the
  Supabase SQL editor once, per project.
- `scripts/pull_notes.py`, a Claude Code SessionStart hook (registered in
  `.claude/settings.json` alongside `pull_context.py`). When a session
  opens, it reads the current state of the Supabase notes table and prints
  a short digest to stdout, which Claude Code injects into the first
  turn's context automatically. Stdlib only (urllib, json) and silent when
  Supabase is not configured, matching `pull_context.py`'s design
  contract so a session in Slack, remote, or local-only mode still starts
  cleanly. Deliberately not wired into UserPromptSubmit: notes are a
  small curated stream, so pulling the whole state at session open is
  enough, and re-pulling every keystroke would burn tokens for no gain.
- `scripts/push_context.py` and `scripts/pull_context.py`, the two hook
  scripts that sync the CHAT ITSELF (every turn each person takes in
  their own Claude Code session, not just curated notes) to the same
  Supabase project's `turn_summaries` table. `push_context.py` fires on
  Stop, reads the last user message and the last assistant message,
  truncates each to about 200 characters, and POSTs the pair to
  `/rest/v1/turn_summaries`. `pull_context.py` fires on SessionStart and
  UserPromptSubmit, GETs turn summaries newer than a per-user last-pull
  marker and NOT authored by this person, and prints them for context
  injection. Identity for both scripts is `DTI_USER`, falling back to the
  OS-provided USERNAME (Windows) or USER (Unix) so a teammate does not
  have to set a fourth env var. Same design contract as `pull_notes.py`:
  stdlib only, silent when Supabase is not configured, exit 0 on any
  sync hiccup so a session never fails to start on a network flake.
- `.mcp.json` at the repo root registers the `drone-dti` MCP server with
  any Claude Code instance that opens this repo. Command is `python`
  and args are `src/mcp_server.py`, so anyone on the team gets the
  physics tools plus `post_note` / `get_notes` / `sync_status` without
  running a setup command. A machine where `python` does not resolve
  can override with a local `claude mcp add`.

### Getting the shared brain actually running

**Supabase (recommended when the team is not already living in Slack):**
1. Sign in at supabase.com and create a new project. Name it whatever you
   like, pick a region close to the team, and save the database password
   somewhere safe (you will not need it for this, but Supabase will not show
   it to you again).
2. Once the project is ready, open the **SQL Editor** in the Supabase
   dashboard, paste in the contents of `scripts/supabase_setup.sql`, and
   run it. That creates the `notes` table, its two indexes, and turns row-
   level security off so the shared anon key can read and write it directly.
3. Open **Project Settings > API** and copy two values:
   - the **Project URL** (something like `https://xxxxxxxx.supabase.co`)
   - the **anon public key** (a long `eyJ...` JWT)

   Do not copy the `service_role` key, that one bypasses row-level security
   and should never be handed out to a teammate's laptop.
4. Share those two values with the team the way you would share a password
   (a real secrets manager, or at least an encrypted channel, not a public
   repo). Every teammate sets them before starting their own `mcp_server.py`:
   ```bash
   export SUPABASE_URL=https://xxxxxxxx.supabase.co
   export SUPABASE_KEY=eyJ...        # anon public key
   ```
   In PowerShell:
   ```powershell
   $env:SUPABASE_URL = "https://xxxxxxxx.supabase.co"
   $env:SUPABASE_KEY = "eyJ..."
   ```
5. Sanity check: `python -c "import notes, json; print(json.dumps(notes.sync_status()))"`
   should print `"mode": "supabase"` and `"reachable": true`. If it says
   reachable is false with an HTTP status message, the notes table probably
   was not created (step 2), or a different SUPABASE_URL/SUPABASE_KEY pair
   was pasted (step 4).

**Slack (recommended when the team already lives in Slack):**
1. Create a Slack app at api.slack.com/apps, add the `chat:write` and
   `channels:history` scopes (`groups:history` instead if the channel is
   private), install it to the workspace, and invite the bot into the channel
   notes should live in.
2. Everyone on the team sets two environment variables before starting their
   own `mcp_server.py`:
   ```bash
   export SLACK_BOT_TOKEN=xoxb-...
   export SLACK_CHANNEL_ID=C0123456789
   ```
3. Optional but recommended: create a second channel for research, invite the
   bot into it too, and set:
   ```bash
   export SLACK_RESEARCH_CHANNEL_ID=C9876543210
   ```
   Without this, `research` and `research-writeup` notes fall back to posting
   in the main channel, which works but mixes research into the same stream
   as contacts and decisions.
4. That's it, no server to host. The channels themselves are now the brain.

Only one shared mode is active at a time; if both Supabase and Slack env vars
are set on the same machine, Supabase wins. Unset the ones you are not using
so `sync_status` reflects reality.

**Self-hosted REST (if the team does not want notes in Slack):**

One person runs `rest_api.py` somewhere reachable by everyone else:

```bash
python -m uvicorn --app-dir src rest_api:app --host 0.0.0.0 --port 8000
```

`host="0.0.0.0"` is a deliberate choice here, the default in the file stays
`127.0.0.1` on purpose so nobody exposes this by accident. Put this behind
your own auth or a tunnel (Tailscale, an SSH tunnel, a reverse proxy with a
password) before pointing a whole team at it; nothing in this repo adds that
protection for you.

Everyone else sets one environment variable before starting their own
`mcp_server.py`:

```bash
export DTI_BRAIN_URL=https://wherever-that-instance-is-reachable
```

### The working agreement for a session using this

- **Check `sync_status` once, near the start of a session that might touch
  team context.** Do not assume `post_note` reached anyone until you know
  `sync_status` says `"reachable": True` (mode will be `"supabase"`,
  `"slack"`, or `"remote"` depending on what is configured).
- **Before answering a question about a contact, a client, a decision, or a
  project, call `get_notes`** with the matching tag. Do not answer from
  assumption if the brain already has the real answer.
- **The moment you and the person land on something the rest of the team
  should know, call `post_note` in the same turn, without waiting to be
  asked.** Use these tags consistently so `get_notes(tag=...)` stays useful:
  - `contacts`, who they are, how the team knows them, last contact date
  - `decisions`, what was decided, when, by whom, why
  - `projects`, current status, owner, key links
  - `glossary`, a term specific to this team or this project
  - `runs`, a pointer to a `run_id` worth the team's attention (pair it with
    `store.get_run` for the actual numbers; the note is just the flag)
  - `research` / `research-writeup`, see below
- **Never post a credential, an unresolved guess, or something someone asked
  to keep private to their conversation.** If you are not sure whether
  something belongs on the shared board, ask the person first.
- **A conflicting note is not yours to overwrite.** If `get_notes` returns
  something that contradicts what you are about to post, post a new note
  saying so and naming both versions, and tell the person there is an
  unresolved conflict rather than picking one silently.

### Research together, automatically

When you and the person do actual research or analysis together, whether
that is reading a paper, working through a physics question, comparing
engine outputs, or digging into something outside this repo entirely, post
it to the team's research channel in the same turn it happens. Do not wait
to be asked, and do not wait until the end of the conversation. Use whichever
of the two research tags fits:

- **`research`**, a quick finding: one or two lines, the fact itself, no
  preamble. Example: `post_note("CCBlade hover fidelity holds at TWR 1.2 for the parcel preset", tag="research", author="Trushi")`.
- **`research-writeup`**, a longer analysis: worth its own message when there
  is real depth, sources, or a chain of reasoning the team should be able to
  read later without redoing the work. Include what was checked, what was
  found, and what is still open, in your own words (respect the same
  no-em-dash, plain-prose style as the rest of this repo). Keep a single
  writeup to one message; if it runs very long, lead with the conclusion and
  follow with the detail rather than burying the finding at the bottom.

Both tags route to the dedicated research channel automatically (see
`SLACK_RESEARCH_CHANNEL_ID` above) so a deep research thread does not bury
the contacts/decisions/projects channel and vice versa. Use `get_research()`
to read the whole research channel back, both tags merged, when you want
everything the team has found so far rather than filtering to exactly one
tag. If `SLACK_RESEARCH_CHANNEL_ID` is not set, `sync_status` says so and
research notes fall back to the main channel; that is a signal to set it up
properly, not something to route around.



### Onboarding a new teammate

They need exactly three things:
1. This repo (`CLAUDE.md` loads automatically, no command to remember).
2. The shared brain's environment variables, whichever mode the team uses:
   Supabase (`SUPABASE_URL` and `SUPABASE_KEY`, the project's anon key),
   Slack (`SLACK_BOT_TOKEN`, `SLACK_CHANNEL_ID`, and `SLACK_RESEARCH_CHANNEL_ID`
   if the team has a dedicated research channel), or the self-hosted fallback
   (`DTI_BRAIN_URL`).
3. Nothing more for the MCP server: the checked-in `.mcp.json` at the repo
   root auto-registers `drone-dti` with Claude Code on clone (command is
   `python`, args `src/mcp_server.py`, so a working Python on PATH is the
   only requirement). If `python` does not resolve on their machine they
   can override once locally with `claude mcp add drone-dti -- <absolute
   python path> <absolute src/mcp_server.py path>`.

Their first session's first `get_notes` call catches them up on the
curated shared brain, and the SessionStart hooks (`pull_context.py` and
`pull_notes.py`) inject the last hour of turn summaries and the whole
notes table before their first message even lands. No separate onboarding
document, no manual command.
