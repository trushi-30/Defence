"""
evidence.py - the ladder that lets fidelity climb on real measurements.

Today every engine is capped at the fidelity a human assigned by convention.
This module is the only path that moves a number from "claimed by convention"
toward "backed by hardware". You submit a real measurement (a bench thrust sweep,
a flight log, a drop test) against the engine it validates, with a source and a
named person attaching it. The platform calibrates the engine's prediction
against that measurement, and, human-gated, records the earned fidelity with its
provenance. The floor recomputes and the verdict can advance.

Crucially this is what makes the physical-test list a ladder rather than a wall:
each test, once run and submitted, raises the engine it covers toward the
production bar. And a number never reaches "validated" without a named person and
a real measurement attached, recorded to an append-only evidence log.

Civilian only.
"""

from __future__ import annotations

import datetime
import json
import os
from dataclasses import dataclass, asdict
from typing import List, Optional, Sequence

import calibrate
import fidelity as fidelity_registry
from store import store_path

# Append-only evidence log, on local disk like the run store and the sign-offs.
EVIDENCE_LOG = store_path("evidence.jsonl")


@dataclass
class EvidenceRecord:
    engine: str
    source: str            # bench rig, flight log, drop test, and so on
    approver: str          # the named person attaching the measurement
    dataset: str
    date: str
    n_samples: int
    mean_rel_err: float
    current_fidelity: float
    proposed_fidelity: float
    applied: bool
    rose: bool


def submit_evidence(engine: str,
                    predicted: Sequence[float],
                    measured: Sequence[float],
                    dataset: str,
                    source: str,
                    approver: str,
                    date: Optional[str] = None,
                    apply: bool = True,
                    path: str = EVIDENCE_LOG) -> dict:
    """
    Attach a real measurement to an engine and, human-gated, let its fidelity
    climb from the evidence. Requires a named approver and a source: a number
    never climbs to validated anonymously. Records the evidence either way.
    """
    if not approver or not approver.strip():
        raise ValueError("evidence must be attached by a named person")
    if not source or not source.strip():
        raise ValueError("evidence must state its source (bench, flight log, ...)")
    if fidelity_registry.get(engine) is None:
        raise ValueError(f"unknown engine {engine!r}")

    res = calibrate.calibrate_engine(engine, predicted, measured, dataset, date=date)

    applied = False
    if apply:
        calibrate.apply_calibration(res)
        applied = True

    record = EvidenceRecord(
        engine=engine, source=source, approver=approver, dataset=dataset,
        date=res.date, n_samples=res.n_samples,
        mean_rel_err=round(res.mean_rel_err, 4),
        current_fidelity=res.current_fidelity,
        proposed_fidelity=res.proposed_fidelity,
        applied=applied, rose=res.rose,
    )
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(asdict(record)) + "\n")

    new_floor = fidelity_registry.floor(
        list(fidelity_registry.REGISTRY), integrated_only=True)
    return {
        "record": asdict(record),
        "engine_fidelity_now": fidelity_registry.fidelity_of(engine),
        "integrated_floor_now": new_floor,
        "message": (f"{engine} fidelity {'rose to' if res.rose else 'held at'} "
                    f"{res.proposed_fidelity} from {res.n_samples} samples "
                    f"({source}, attached by {approver}). "
                    + ("Applied to the registry." if applied else "Not applied (dry run).")),
    }


def evidence_for(engine: str, path: str = EVIDENCE_LOG) -> List[dict]:
    """Return every evidence record submitted for an engine, in order."""
    if not os.path.exists(path):
        return []
    out = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                rec = json.loads(line)
                if rec.get("engine") == engine:
                    out.append(rec)
    return out


if __name__ == "__main__":
    import numpy as np
    demo = store_path("_evidence_demo.jsonl")
    if os.path.exists(demo):
        os.remove(demo)
    rpm = np.linspace(2000, 7000, 12)
    pred = 1e-6 * rpm ** 2
    out = submit_evidence("rotor", pred, pred, dataset="bench.csv",
                          source="thrust bench", approver="A. Engineer",
                          date="2026-06-27", path=demo)
    print(out["message"])
    print("integrated floor now:", out["integrated_floor_now"])
