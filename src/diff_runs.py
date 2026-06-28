"""
diff_runs.py - the cross-run diff with an honesty floor.

Given two run_ids, return a structured delta: which metrics moved and by how
much, which detections appeared or disappeared, and how far the landing point
shifted. Every comparison line carries the LOWER of the two fidelity scores,
so the user always knows how much to trust the diff, not just the numbers.
"""

import math
from store import get_run, DB_PATH


def _landing_point(summary: dict):
    m = summary["metrics"]
    if "landing_x" in m and "landing_y" in m:
        return (m["landing_x"], m["landing_y"])
    return None


def diff_runs(a: str, b: str, db_path: str = DB_PATH) -> dict:
    ra, rb = get_run(a, db_path), get_run(b, db_path)
    floor = min(
        [v for v in (ra["min_fidelity"], rb["min_fidelity"]) if v is not None],
        default=None,
    )

    # ---- metric deltas ------------------------------------------------------
    labels = sorted(set(ra["metrics"]) | set(rb["metrics"]))
    metric_deltas = []
    for label in labels:
        va, vb = ra["metrics"].get(label), rb["metrics"].get(label)
        if va is None or vb is None:
            metric_deltas.append({
                "metric": label, "a": va, "b": vb, "delta": None,
                "pct": None, "note": "present in only one run",
                "fidelity": floor,
            })
            continue
        delta = vb - va
        pct = (delta / va * 100.0) if va not in (0, None) else None
        metric_deltas.append({
            "metric": label, "a": round(va, 4), "b": round(vb, 4),
            "delta": round(delta, 4),
            "pct": round(pct, 2) if pct is not None else None,
            "fidelity": floor,
        })

    # ---- landing point shift (the headline for delivery) --------------------
    pa, pb = _landing_point(ra), _landing_point(rb)
    landing_shift = None
    if pa and pb:
        dx, dy = pb[0] - pa[0], pb[1] - pa[1]
        landing_shift = {
            "a": [round(pa[0], 3), round(pa[1], 3)],
            "b": [round(pb[0], 3), round(pb[1], 3)],
            "shift_m": round(math.hypot(dx, dy), 3),
            "dx": round(dx, 3), "dy": round(dy, 3),
            "fidelity": floor,
        }

    # ---- detection set delta (perception) -----------------------------------
    def det_labels(summary):
        return {e["label"] for e in summary["events"] if e["kind"] == "detection"}
    la, lb = det_labels(ra), det_labels(rb)
    detection_delta = {
        "appeared": sorted(lb - la),
        "disappeared": sorted(la - lb),
        "common": sorted(la & lb),
        "fidelity": floor,
    }

    verdict = _verdict(ra, rb)

    return {
        "a": a, "b": b,
        "fidelity_floor": floor,
        "verdict": verdict,
        "metric_deltas": metric_deltas,
        "landing_shift": landing_shift,
        "detection_delta": detection_delta,
    }


def _verdict(ra: dict, rb: dict) -> str:
    """One human line summarizing whether B lands better or worse than A."""
    ma, mb = ra["metrics"], rb["metrics"]
    if "landing_error_m" in ma and "landing_error_m" in mb:
        da, db = ma["landing_error_m"], mb["landing_error_m"]
        if db < da:
            return f"B is tighter: landing error {da:.1f} m -> {db:.1f} m ({da - db:.1f} m closer)"
        if db > da:
            return f"B is worse: landing error {da:.1f} m -> {db:.1f} m ({db - da:.1f} m farther)"
        return "B matches A on landing error"
    return "no shared landing_error_m metric to compare"


if __name__ == "__main__":
    from airdrop import simulate_airdrop
    from store import save_events

    db = "output/_diff_smoke.db"
    a, b = "diff_a", "diff_b"
    base = dict(release_pos=[0, 0, 120], release_vel=[35, 0, 0],
                drag_coeff=0.30, frontal_area=0.02, wind=[4, 2, 0],
                drop_zone=[160, 0], n_scatter=150, seed=7)
    save_events(simulate_airdrop({**base, "payload_mass": 3.0}, run_id=a), db)
    save_events(simulate_airdrop({**base, "payload_mass": 6.0}, run_id=b), db)

    d = diff_runs(a, b, db)
    print("verdict:", d["verdict"])
    print("fidelity floor:", d["fidelity_floor"])
    print("landing shift:", d["landing_shift"])
    for md in d["metric_deltas"]:
        print(f"  {md['metric']:18s} {md['a']} -> {md['b']}  (d={md['delta']})")
