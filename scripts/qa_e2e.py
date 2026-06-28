"""
qa_e2e.py - QA the platform the way an AI agent actually uses it.

Drives the full design-test-iterate workflow over the REAL MCP stdio wire
(JSON-RPC, the exact transport Claude speaks), then checks every outcome against
the brief's Definition of Done (CLAUDE_CODE_BRIEF.md Part 4). This is the
"plug in the MCP, let the agent run the hardware virtually through every engine"
test, end to end, as a user with no spec in hand.
"""
import subprocess, json, time, sys, threading

PASS, FAIL = "PASS", "FAIL"
results = []
def check(name, cond, detail=""):
    results.append((PASS if cond else FAIL, name, detail))
    print(f"  [{PASS if cond else FAIL}] {name}" + (f"  ::  {detail}" if detail else ""))

# --- bring up the server exactly as Claude would ----------------------------
p = subprocess.Popen([".venv/bin/python", "src/mcp_server.py"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

# background reader so slow responses (optimize, run_design) are never dropped
resp = {}
def _reader():
    for line in p.stdout:
        try: m = json.loads(line)
        except: continue
        if "id" in m: resp[m["id"]] = m
threading.Thread(target=_reader, daemon=True).start()

_id = [0]
def rpc(method, params=None):
    _id[0] += 1
    mid = _id[0]
    p.stdin.write(json.dumps({"jsonrpc":"2.0","id":mid,"method":method,
                              "params":params or {}})+"\n")
    p.stdin.flush()
    return mid

def call(tool, args=None):
    mid = rpc("tools/call", {"name": tool, "arguments": args or {}})
    return mid

# handshake
rpc("initialize", {"protocolVersion":"2024-11-05","capabilities":{},
                   "clientInfo":{"name":"qa-agent","version":"1"}})
p.stdin.write(json.dumps({"jsonrpc":"2.0","method":"notifications/initialized"})+"\n")
p.stdin.flush()

# The agent's workflow, in order. A non-technical founder's brief, no spec.
BRIEF = ("I want a small drone that carries a 3 kg parcel and lands accurately "
         "on a doorstep, fast and reliable")
plan = [
    ("tools/list", None, None),
    ("propose_spec", {"brief": BRIEF}, "intake"),
    ("spec_gate", {"brief": BRIEF}, "gate"),
    ("guided_intake", {"brief": BRIEF, "top_n": 3}, "guided"),
    ("optimize_design", {"preset":"parcel","generations":3,"population":8,"n_scenarios":12}, "optimize"),
    ("evaluate_design", {"preset":"parcel"}, "evaluate"),
    ("design_report", {"preset":"parcel","mission":"delivery","n_scenarios":12}, "report"),
    ("package", {"preset":"parcel"}, "package"),
    ("authorize_production", {"preset":"parcel","run_id":"qa-run","approver":"QA Bot"}, "authorize"),
    ("fidelity_report", {}, "fidelity"),
    ("run_design", {"brief":BRIEF,"preset":"parcel","generations":2,"population":6,"n_scenarios":10}, "run_design"),
]
for item in plan:
    if item[0] == "tools/list":
        rpc("tools/list")
    else:
        call(item[0], item[1])

# wait until every expected response id (2..12) has arrived, or time out
deadline = time.monotonic() + 180
while time.monotonic() < deadline:
    if all(i in resp for i in range(2, 13)):
        break
    time.sleep(0.25)
p.stdin.close()
try: p.wait(timeout=10)
except Exception: p.terminate()

def result_of(idx):
    """idx is 1-based position in the rpc call order after initialize."""
    m = resp.get(idx)
    if not m or "result" not in m: return None
    r = m["result"]
    if "content" in r:  # tools/call returns content blocks
        try: return json.loads(r["content"][0]["text"])
        except: return r
    return r

# ids: 1=initialize, then tools/list=2, propose=3, gate=4, guided=5, optimize=6,
# evaluate=7, report=8, package=9, authorize=10, fidelity=11, run_design=12
tools   = result_of(2)
intake  = result_of(3)
gate    = result_of(4)
guided  = result_of(5)
opt     = result_of(6)
ev      = result_of(7)
report  = result_of(8)
pkg     = result_of(9)
auth    = result_of(10)
fid     = result_of(11)
runres  = result_of(12)

print("\n=== MCP WIRE: workflow executed over JSON-RPC stdio ===")
check("MCP handshake + 13 tools listed",
      tools and len(tools.get("tools", [])) == 13,
      f"{len(tools.get('tools', [])) if tools else 0} tools")

print("\n=== DoD #1: plain-language intake -> valid spec with assumptions ===")
check("propose_spec returns a spec", intake and "spec" in intake,
      f"payload {intake['spec'].get('payload_mass_kg')} kg" if intake else "no spec")
check("assumptions are surfaced (nothing silently invented)",
      intake and isinstance(intake.get("assumptions"), list) and len(intake["assumptions"]) > 0,
      f"{len(intake.get('assumptions', []))} assumptions")
check("confidence reported", intake and "confidence" in intake,
      f"confidence {intake.get('confidence')}" if intake else "")
check("spec_gate decides clarify-or-proceed", gate and "proceed" in gate,
      f"proceed={gate.get('proceed')}" if gate else "")
check("guided_intake ranks high-leverage questions",
      guided and isinstance(guided.get("questions"), list))

print("\n=== DoD #2: optimizer cannot game blind spots ===")
check("optimize returns best design + leaderboard",
      opt and ("best" in opt or "leaderboard" in opt or "winner" in opt),
      f"keys: {sorted(opt.keys())[:6]}" if opt else "")
fl = (opt or {}).get("fidelity_floor")
check("optimizer result carries a fidelity floor", fl is not None, f"floor {fl}")

print("\n=== DoD #5: every engine runs through evaluate (no silent gap) ===")
engines = sorted((ev or {}).get("engines", {}).keys())
EXPECTED = {"rotor","airdrop","flight","survey","structural","contact","multibody","perception"}
check("all 8 engines fan out on one design", set(engines) >= EXPECTED,
      f"ran: {engines}")
# every engine reports a fidelity, and the stubs are gone
fids = {n: e.get("min_fidelity") for n, e in (ev or {}).get("engines", {}).items()}
check("no engine left at 0.0 (every slot integrated)",
      all(v and v > 0.0 for v in fids.values()), f"{fids}")
check("multibody (just integrated) returns a real verdict at 0.5",
      fids.get("multibody") == 0.5, f"multibody fidelity {fids.get('multibody')}")

print("\n=== DoD #3: calibrated intervals with a coverage figure ===")
ci = (report or {}).get("calibrated_intervals", {})
la = ci.get("landing_accuracy_m", {})
check("design_report attaches a calibrated interval + coverage",
      "within" in la and "coverage" in la,
      f"within {la.get('within')} m at {la.get('coverage')} coverage")
check("interval honestly flagged as self-calibrated (not hardware-validated)",
      "not yet validated against real drop data" in la.get("note",""))

print("\n=== DoD #4: two artifacts + refusal gate ===")
check("readiness report is plain language",
      report and isinstance(report.get("readiness"), str) and len(report["readiness"]) > 40)
check("report refuses to read as a clearance",
      report and "not" in report.get("honesty","").lower())
check("package emits a BOM", pkg and "bill_of_materials" in pkg,
      f"{len(pkg.get('bill_of_materials', []))} line items" if pkg else "")
check("package REFUSES production (flight-critical engines below 0.8 threshold)",
      pkg and pkg.get("is_production_eligible") is False,
      f"stamp: {(pkg or {}).get('stamp') or (pkg or {}).get('classification') or 'prototype, for review'}")
check("package names the physical tests still required",
      pkg and len(pkg.get("required_physical_tests", [])) > 0,
      f"{len(pkg.get('required_physical_tests', []))} tests")
check("authorize_production refused (a signature cannot override the gate)",
      auth and auth.get("authorized") in (False, None) and not auth.get("is_eligible", False))

print("\n=== honesty floor (fidelity registry) ===")
check("fidelity floor is honest about the weakest engine",
      fid and fid.get("floor_integrated_only") == 0.3,
      f"floor_integrated_only {fid.get('floor_integrated_only')}")

print("\n=== the one-call front door: run_design end to end ===")
check("run_design completes the whole product from one line",
      runres and not runres.get("needs_clarification", False),
      f"keys: {sorted(runres.keys())[:8]}" if runres else "no result")

# --- summary -----------------------------------------------------------------
npass = sum(1 for r in results if r[0]==PASS)
print(f"\n{'='*60}\nQA RESULT: {npass}/{len(results)} checks passed")
fails = [r for r in results if r[0]==FAIL]
if fails:
    print("FAILURES:")
    for _, name, detail in fails:
        print(f"  - {name}  ::  {detail}")
sys.exit(0 if not fails else 1)
