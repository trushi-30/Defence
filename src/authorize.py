"""
authorize.py - the hard human signature at the production edge.

The platform never moves a design to "production" on its own. Autonomously it
will only ever hand back a "prototype, for review" package. To authorize building
hardware that will fly near people, a named human signs off, and that signature
is recorded to an append-only audit log. The system proposes; a person commits.

Two guards hold here, both deliberate:
  1. A design that fails the coverage gate (a flight-critical failure mode still
     a stub or below threshold) cannot be authorized at all. The human signs off
     real risk, not unmodelled risk. The gate does not bend for a signature.
  2. Every sign-off is recorded with who, when, and on what, so the decision is
     traceable. Nothing reaches production without a name attached to it.

Civilian only.
"""

from __future__ import annotations

import datetime
import json
import os
from typing import List, Optional

from store import store_path

# Append-only audit log of production sign-offs, on local disk like the run store.
AUDIT_LOG = store_path("signoffs.jsonl")


def record_signoff(run_id: str, approver: str, decision: str,
                   note: str = "", eligible: bool = False,
                   date: Optional[str] = None, path: str = AUDIT_LOG) -> dict:
    """Append one sign-off record to the audit log and return it."""
    rec = {
        "run_id": run_id,
        "approver": approver,
        "decision": decision,
        "note": note,
        "eligible_at_signoff": eligible,
        "date": date or datetime.date.today().isoformat(),
    }
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def signoffs_for(run_id: str, path: str = AUDIT_LOG) -> List[dict]:
    """Return every recorded sign-off for a run, in order."""
    if not os.path.exists(path):
        return []
    out: List[dict] = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            if rec.get("run_id") == run_id:
                out.append(rec)
    return out


def authorize_production(run_id: str, approver: str, is_eligible: bool,
                         uncovered_critical: Optional[List[str]] = None,
                         note: str = "", date: Optional[str] = None,
                         path: str = AUDIT_LOG) -> dict:
    """
    Record a human's decision to move a design to production. Refuses, and still
    records the refusal, if the design is not eligible (a flight-critical mode is
    still uncovered). The coverage gate does not bend for a signature.
    """
    if not approver or not approver.strip():
        raise ValueError("a named human is required to authorize production")

    uncovered_critical = uncovered_critical or []
    if not is_eligible:
        rec = record_signoff(run_id, approver, decision="refused-not-eligible",
                             note=note, eligible=False, date=date, path=path)
        return {
            "authorized": False,
            "stamp": "prototype, for review",
            "reason": ("cannot authorize: flight-critical modes still uncovered: "
                       f"{', '.join(uncovered_critical) or 'unknown'}. Integrate and "
                       "validate them first; the gate does not bend for a signature."),
            "record": rec,
        }

    rec = record_signoff(run_id, approver, decision="production-authorized",
                         note=note, eligible=True, date=date, path=path)
    return {
        "authorized": True,
        "stamp": f"production, authorized by {approver} on {rec['date']}",
        "reason": "all flight-critical modes covered above threshold and a named "
                  "human signed off; the decision is recorded.",
        "record": rec,
    }


if __name__ == "__main__":
    demo = store_path("_signoff_demo.jsonl")
    if os.path.exists(demo):
        os.remove(demo)
    print(authorize_production("run-1", "A. Engineer", is_eligible=False,
                               uncovered_critical=["contact"], path=demo)["reason"])
    print(authorize_production("run-2", "A. Engineer", is_eligible=True,
                               path=demo)["stamp"])
