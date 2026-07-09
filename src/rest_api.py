"""
rest_api.py - Layer S serving slice: the platform as a REST API.

The HTTP twin of mcp_server.py. Where the MCP server lets Claude (or any MCP
client) call the platform by tool name over stdio, this exposes the exact same
surface over HTTP/JSON so a non-MCP client (a web app, a CI job, curl) can reach
the orchestrator too. It adds no physics and duplicates no logic: every endpoint
is a thin wrapper over the same tested core_* functions in mcp_server.py that
the MCP tools wrap. One brain, two mouths.

The honesty discipline carries straight through the wire, same as the MCP side.
Every response that returns a number also carries the fidelity floor that number
is trustworthy to, and the optimizer keeps its "validate survivors at higher
fidelity" caveat. Nothing here launders a reduced-order estimate into a verdict
it has not earned, and the package endpoint will still tell you no.

Civilian only. This serves delivery, agriculture, inspection, mapping, and
search-and-rescue drone design. It does not do weapons, targeting, munitions, or
guidance, and must never be extended in that direction.

Design note: the request models below are deliberately permissive about
overrides (a free-form dict) because validation already lives in _build_spec /
core_propose_spec, which reject unknown fields with a clear message. A bad
request therefore surfaces as a 400 with the same wording an MCP caller sees,
rather than being re-validated in two places that could drift apart. A
ValueError from the core is a client error (400); anything else is a real 500.

Run it directly:   python src/rest_api.py
                   (or)  uvicorn rest_api:app --reload   # from src/
Then browse:       http://127.0.0.1:8000/docs   (interactive OpenAPI UI)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

# The core_* functions are the single source of truth, shared with the MCP
# server. Importing them here (rather than reimplementing) is what guarantees
# the REST surface and the MCP surface can never disagree about behaviour.
import mcp_server as core
from mcp_server import PRODUCTION_THRESHOLD


app = FastAPI(
    title="drone-dti",
    version="1.0.0",
    description=(
        "Design, test, iterate platform for civilian drones, served over HTTP. "
        "Every number carries the fidelity floor it is trustworthy to; a "
        "ranking is never trusted past its fidelity floor, and the production "
        "gate refuses any design whose flight-critical failure modes are not "
        "covered by an integrated engine above the threshold. Civilian use "
        "only: delivery, agriculture, inspection, mapping, search and rescue."
    ),
)


# --- request bodies ----------------------------------------------------------
# Field defaults mirror the core_* signatures exactly so the REST defaults and
# the MCP tool defaults stay in lockstep.

class SpecRef(BaseModel):
    """A design named by an optional preset plus free-form field overrides."""
    preset: Optional[str] = Field(
        None, description="Preset or alias: parcel/accurate/light or ag/poor/heavy.")
    overrides: Optional[Dict[str, Any]] = Field(
        None, description="VehicleSpec field overrides; unknown keys are rejected.")


class BriefBody(BaseModel):
    brief: str = Field(..., description="Plain-language design brief.")
    preset: Optional[str] = None
    overrides: Optional[Dict[str, Any]] = None


class ProposeBody(BriefBody):
    image_refs: Optional[List[str]] = Field(
        None, description="Image references, noted at intake only, never run "
                          "through the perception engine.")


class GuidedIntakeBody(BriefBody):
    top_n: int = 5
    n_scenarios: int = 12


class EvaluateBody(SpecRef):
    run_id: Optional[str] = None


class ScoreBody(SpecRef):
    n_scenarios: int = 64


class OptimizeBody(BaseModel):
    preset: str = "poor"
    overrides: Optional[Dict[str, Any]] = None
    n_scenarios: int = 32
    population: int = 12
    generations: int = 4
    elite: int = 4


class DesignReportBody(SpecRef):
    run_id: Optional[str] = None
    n_scenarios: int = 32
    mission: str = "delivery"


class PackageBody(SpecRef):
    run_id: Optional[str] = None
    threshold: float = PRODUCTION_THRESHOLD


class SubmitEvidenceBody(BaseModel):
    engine: str
    predicted: List[float]
    measured: List[float]
    dataset: str
    source: str
    approver: str
    note: str = ""


class AuthorizeBody(SpecRef):
    run_id: str
    approver: str
    note: str = ""
    date: Optional[str] = None
    threshold: float = PRODUCTION_THRESHOLD


class RunDesignBody(BaseModel):
    brief: str
    preset: str = "parcel"
    overrides: Optional[Dict[str, Any]] = None
    answers: Optional[Dict[str, Any]] = None
    n_scenarios: int = 24
    population: int = 12
    generations: int = 5
    approver: Optional[str] = None
    threshold: float = PRODUCTION_THRESHOLD


# --- error handling ----------------------------------------------------------
def _guard(fn, *args, **kwargs):
    """
    Call a core_* function, turning a ValueError (a bad spec, unknown preset, or
    unknown override field) into a 400 with the core's own message. Any other
    exception propagates as a real 500, because it is a platform bug, not a
    client mistake.
    """
    try:
        return fn(*args, **kwargs)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- meta --------------------------------------------------------------------
@app.get("/health", tags=["meta"])
def health() -> dict:
    """Liveness probe. Returns the service name and how many tools it serves."""
    return {"status": "ok", "service": "drone-dti", "endpoints": 15}


@app.get("/presets", tags=["meta"])
def list_presets() -> dict:
    """The built-in design presets and their headline numbers."""
    return core.core_list_presets()


@app.get("/fidelity", tags=["meta"])
def fidelity_report() -> dict:
    """
    The one trust registry: every engine, its fidelity, and whether it is a real
    integrated model or an honest stub reporting NOT VALIDATED.
    """
    return core.core_fidelity_report()


# --- intake ------------------------------------------------------------------
@app.post("/propose_spec", tags=["intake"])
def propose_spec(body: ProposeBody) -> dict:
    """
    Translate a plain-language brief into a valid VehicleSpec, plus an
    assumptions list and a confidence value. Intake is an input, not a result,
    so it carries no engine fidelity and estimates no performance.
    """
    return _guard(core.core_propose_spec, body.brief, body.preset,
                  body.overrides, body.image_refs)


@app.post("/spec_gate", tags=["intake"])
def spec_gate(body: BriefBody) -> dict:
    """
    Decide whether a single clarification round is needed before an autonomous
    run: if a safety-relevant field was guessed rather than stated, return one
    short set of questions; otherwise proceed silently.
    """
    return _guard(core.core_spec_gate, body.brief, body.preset, body.overrides)


@app.post("/guided_intake", tags=["intake"])
def guided_intake(body: GuidedIntakeBody) -> dict:
    """
    Return only the few high-leverage assumed fields worth confirming (with how
    much each moves the result), so confidence can be raised in about five
    questions instead of forty.
    """
    return _guard(core.core_guided_intake, body.brief, body.preset,
                  body.overrides, body.top_n, body.n_scenarios)


# --- test a design -----------------------------------------------------------
@app.post("/evaluate_design", tags=["design"])
def evaluate_design(body: EvaluateBody) -> dict:
    """
    Run one spec through every engine that can handle it and return the unified,
    per-engine report. Each verdict carries the fidelity it can be trusted to;
    stub slots report honestly as NOT VALIDATED.
    """
    return _guard(core.core_evaluate_design, body.preset, body.overrides,
                  body.run_id)


@app.post("/score_design", tags=["design"])
def score_design(body: ScoreBody) -> dict:
    """
    Score one design fast across a scenario set, reduced to one fitness stamped
    with the fidelity floor of the engines that produced it. The reduced-order
    breadth path, not a high-fidelity verdict.
    """
    return _guard(core.core_score_design, body.preset, body.overrides,
                  body.n_scenarios)


@app.post("/optimize_design", tags=["design"])
def optimize_design(body: OptimizeBody) -> dict:
    """
    Run the design-test-iterate loop and return the best design plus a
    leaderboard, fitness history, and fidelity floor. The result is only as
    trustworthy as its fidelity_floor: re-run top survivors through
    /evaluate_design before trusting any of it.
    """
    return _guard(core.core_optimize_design, body.preset, body.overrides,
                  body.n_scenarios, body.population, body.generations,
                  body.elite)


@app.post("/design_report", tags=["design"])
def design_report(body: DesignReportBody) -> dict:
    """
    A plain-language readiness report for one design: spec sheet, every engine's
    verdict, fitness with its confidence and uncovered dimensions, and the
    fidelity floor. The mission shapes which headline metrics lead.
    """
    return _guard(core.core_design_report, body.preset, body.overrides,
                  body.run_id, body.n_scenarios, body.mission)


# --- the factory gate --------------------------------------------------------
@app.post("/package", tags=["factory"])
def package(body: PackageBody) -> dict:
    """
    Emit the factory package (BOM + parameter table) and apply the refusal gate.
    Stamps "production" only when every flight-critical failure mode is covered
    by an integrated engine above the threshold; otherwise stamps "prototype,
    for review" and names the stubs and physical tests still required.
    """
    return _guard(core.core_package, body.preset, body.overrides, body.run_id,
                  body.threshold)


@app.post("/submit_evidence", tags=["factory"])
def submit_evidence(body: SubmitEvidenceBody) -> dict:
    """
    Attach a real measurement to an engine so its fidelity can climb from
    evidence (human-gated, named approver required). The rung on the ladder that
    turns a physical test into a higher fidelity floor.
    """
    return _guard(core.core_submit_evidence, body.engine, body.predicted,
                  body.measured, body.dataset, body.source, body.approver,
                  body.note)


@app.post("/authorize_production", tags=["factory"])
def authorize_production(body: AuthorizeBody) -> dict:
    """
    Record a named human's decision to move a design to production. Recomputes
    eligibility from the package gate (a signature cannot override unmodelled
    risk) and writes the decision to the audit log either way.
    """
    return _guard(core.core_authorize_production, body.run_id, body.approver,
                  body.preset, body.overrides, body.note, body.date,
                  body.threshold)


# --- the autonomous run ------------------------------------------------------
@app.post("/run_design", tags=["autonomous"])
def run_design(body: RunDesignBody) -> dict:
    """
    The whole product from one line of intent: read the brief, fill in the rest,
    and stop exactly once if a safety-relevant field is still a guess and no
    answers are supplied. Given a clear brief, run the autonomous middle
    (optimize, then self-check the winner), produce a report and a "prototype,
    for review" package, and sign off only if a named approver is supplied and
    the gate allows it.
    """
    return _guard(core.core_run_design, body.brief, body.preset, body.overrides,
                  body.answers, body.n_scenarios, body.population,
                  body.generations, body.approver, body.threshold)


# --- shared-brain context sync ----------------------------------------------
# The /context endpoints are what pull_context.py / push_context.py hit over
# HTTP. The REST server IS the shared brain (not a client of one) and always
# writes to its own local SQLite (context.db), by design, exactly like the
# notes.py precedent. See src/context.py and scripts/pull_context.py.
class ContextPostBody(BaseModel):
    user: str = Field(..., description="Which person this entry came from.")
    kind: str = Field("turn_summary",
                       description="turn_summary, decision, fact, or manual_note.")
    text: str = Field(..., description="The entry itself, plain prose.")
    session_id: Optional[str] = Field(
        None, description="Which Claude Code session produced this entry.")


@app.post("/context", tags=["brain"])
def post_context(body: ContextPostBody) -> dict:
    """
    Append one context entry to the shared brain. Called by every teammate's
    Stop hook (scripts/push_context.py) after Claude finishes a turn, so the
    entry lands here before the other person's next UserPromptSubmit hook
    pulls it. Also called by the escape-hatch MCP tool post_manual_note when
    a person deliberately wants to flag a decision or fact.
    """
    from context import local_post_context
    return local_post_context(body.user, body.kind, body.text, body.session_id)


@app.get("/context", tags=["brain"])
def get_context(since: Optional[float] = None,
                user: Optional[str] = None,
                exclude_user: Optional[str] = None) -> dict:
    """
    Read entries newer than `since` (unix seconds), optionally filtered to
    exactly one user's entries or to everyone-except-one-user. The common
    pull the SessionStart / UserPromptSubmit hook makes is
    exclude_user=<self>&since=<last_pull_ts>, which is exactly "what did the
    OTHER person do since I last checked."
    """
    from context import local_get_context
    return {"entries": local_get_context(since, user, exclude_user)}


if __name__ == "__main__":
    import uvicorn
    # host/port kept conservative: localhost only by default so an unprotected
    # design service is not exposed on the network without a deliberate choice.
    uvicorn.run(app, host="127.0.0.1", port=8000)
