"""
orchestrator.py - one hardware spec, every engine, one unified report.

This is the heart of the product. You hand it a single VehicleSpec. It fans out
to every engine that can handle the spec, runs each one, writes all events into
the shared store under a SINGLE run_id (each row tagged by its engine), and
returns one report grouped by engine. Change the hardware, re-run, and the diff
shows how every engine's verdict moved at once.
"""

from __future__ import annotations

import uuid

from engines import REGISTRY
from store import save_events, get_run, DB_PATH, store_path


def evaluate(spec, run_id: str | None = None, db_path: str = DB_PATH) -> dict:
    """
    spec: a VehicleSpec or a plain dict.
    Returns a report: {run_id, vehicle, engines: {name: {question, metrics,
    events, n_rows, min_fidelity, status}}, headline}.
    """
    spec_dict = spec.to_dict() if hasattr(spec, "to_dict") else dict(spec)
    run_id = run_id or str(uuid.uuid4())

    ran = []
    for engine in REGISTRY:
        if not engine.can_handle(spec_dict):
            continue
        events = engine.run(spec_dict, run_id)
        save_events(events, db_path)
        ran.append(engine)

    run = get_run(run_id, db_path)

    by_engine = {}
    for engine in ran:
        ev = [e for e in run["events"] if e["engine"] == engine.name]
        metrics = {e["label"]: e["value"] for e in ev if e["kind"] == "metric"}
        events_only = {e["label"]: e["value"] for e in ev if e["kind"] == "event"}
        fids = [e["fidelity"] for e in ev]
        validated = any(f > 0 for f in fids)
        by_engine[engine.name] = {
            "question": engine.question,
            "metrics": metrics,
            "events": events_only,
            "n_rows": len(ev),
            "min_fidelity": min(fids) if fids else None,
            "status": "validated" if validated else "NOT VALIDATED (orchestrated slot)",
        }

    return {
        "run_id": run_id,
        "vehicle": spec_dict.get("name", "unnamed"),
        "engines": by_engine,
        "headline": _headline(by_engine),
    }


def _headline(by_engine: dict) -> str:
    """One line that fuses the engines into a go/no-go read."""
    parts = []
    a = by_engine.get("airdrop", {}).get("metrics", {})
    if "landing_error_m" in a:
        parts.append(f"landing error {a['landing_error_m']:.1f} m "
                     f"(scatter {a.get('scatter_radius_m', 0):.1f} m)")
    f = by_engine.get("flight", {})
    feasible = f.get("events", {}).get("mission_feasible")
    if feasible is not None:
        parts.append("flight OK" if feasible == 1.0 else "flight NOT feasible")
    return "  |  ".join(parts) if parts else "no headline metrics"


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE, POOR_VEHICLE
    import os
    db = store_path("orchestrator_demo.db")
    if os.path.exists(db):
        os.remove(db)

    for veh in (ACCURATE_VEHICLE, POOR_VEHICLE):
        rep = evaluate(veh, run_id=veh.name, db_path=db)
        print("=" * 68)
        print(f"VEHICLE: {rep['vehicle']}   ->   {rep['headline']}")
        for name, r in rep["engines"].items():
            print(f"  [{name:10s}] {r['status']:32s} {r['question']}")
            for k, v in {**r['metrics'], **r['events']}.items():
                print(f"       {k:18s} {v}")
