# Drone-DTI — plug into Claude Desktop

A design-test-iterate platform for **civilian** drones (delivery, agriculture,
inspection, mapping, search and rescue), exposed as an MCP server so Claude can
design and test drones by talking to it. Civilian only: no weapons, targeting,
munitions, or guidance.

## 1. One-time setup (Python 3.12)

From the unzipped project folder:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
```

The numeric stack is **hard-pinned** (numpy 2.2.6, scipy 1.15.3, wisdem 4.0.5,
openmdao 3.44.0). The real rotor engine (CCBlade) breaks on other numpy/scipy,
so do not bump those. WISDEM is what gives you the fidelity-0.8 rotor engine; it
is in `requirements.txt`.

Verify it runs:

```bash
DTI_STORE_DIR=/tmp/dti .venv/bin/python -m pytest -q     # expect: all tests pass
.venv/bin/python src/mcp_server.py                       # starts the MCP server (Ctrl+C to stop)
```

## 2. Register with Claude Desktop

Open Claude Desktop → Settings → Developer → Edit Config (this opens
`claude_desktop_config.json`). Add a `drone-dti` server, using **absolute
paths** to the venv python and the server file:

```json
{
  "mcpServers": {
    "drone-dti": {
      "command": "/ABSOLUTE/PATH/TO/drone-dti/.venv/bin/python",
      "args": ["/ABSOLUTE/PATH/TO/drone-dti/src/mcp_server.py"]
    }
  }
}
```

Replace both paths with where you unzipped this. Save, then fully quit and
reopen Claude Desktop. `drone-dti` should appear in the MCP tools (the hammer
icon).

(For Claude Code instead: `claude mcp add drone-dti -- /ABS/PATH/.venv/bin/python /ABS/PATH/src/mcp_server.py`)

## 3. Try it

In Claude Desktop, just talk:

> "Use drone-dti to design a 2 kg medical-delivery drone and tell me what you
> can't vouch for yet."

It will translate your brief into a spec, ask once if a safety-relevant field is
a guess, run it through every engine, and hand back a readiness report plus a
factory package that refuses to overclaim.

## Tools exposed

`run_design`, `propose_spec`, `spec_gate`, `guided_intake`, `evaluate_design`,
`score_design`, `optimize_design`, `design_report`, `package`, `list_presets`,
`fidelity_report`, `submit_evidence`, `authorize_production`.

## Not included in this zip

- `.venv/` — recreate with the steps above.
- `data/` — the UIUC propeller database (license-bound, fetched separately by
  `scripts/fork_and_setup.sh`). The platform runs without it; it is only needed
  to calibrate the rotor engine against real measurements.

## Extras

- `python demo.py` — drive the whole product from one line in your terminal.
- `python scripts/user_journey.py` — a narrated end-to-end walkthrough.
- `bash scripts/run_all_qa.sh` — full QA (tests, engines, MCP wire, REST API).
- `python src/rest_api.py` — the same platform over HTTP (FastAPI) instead of MCP.
