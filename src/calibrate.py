"""
calibrate.py - earn fidelity from real measurements instead of asserting it.

This is the sim-to-real loop, the second half of the moat. Today every fidelity
in the registry is a convention a human chose. This module turns a convention
into a measurement: feed it real data (a bench thrust-vs-rpm sweep, logged
landing outcomes, a discharge curve) alongside what the engine predicted, and it
computes the error distribution and proposes a fidelity earned from that
evidence. A model that matches hardware climbs toward 1.0; a model that does not
stays where it was. No fidelity rises without a logged, dated reason.

The mapping from error to fidelity is deliberately coarse, matching the registry
scale (see fidelity.py). The point is to stop a cheap model being trusted like a
measured one, not to pretend trust calibrates to three decimals. Conformal
prediction (conformal.py) is what turns these same residuals into calibrated
intervals on top of this coarse floor.

Civilian only, like everything here.
"""

from __future__ import annotations

import csv
import dataclasses
import datetime
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np

import fidelity as fidelity_registry

# Uncertainty Toolbox (MIT) gives recognized calibration-quality metrics. The
# error band below answers "how close is the model to the truth"; these answer
# the sharper question "is the model's stated uncertainty honest" (does a claimed
# 90 percent interval actually cover 90 percent). Optional: absent it, calibration
# still runs, just without the extra quality numbers.
try:
    import uncertainty_toolbox as uct
    HAS_UCT = True
except Exception:  # pragma: no cover - exercised only without the optional dep
    HAS_UCT = False


def calibration_quality(predicted: Sequence[float],
                        measured: Sequence[float]) -> Optional[dict]:
    """
    Calibration-quality metrics for the residual distribution, via Uncertainty
    Toolbox. Treats each prediction as a Gaussian mean with one sigma estimated
    from the residual spread, then measures how honestly that uncertainty matches
    reality: miscalibration_area and rms_calibration_error near 0 mean a claimed
    interval covers what it says it does; sharpness is how tight the intervals are.
    Returns None if the toolbox is unavailable or there are too few samples.
    """
    if not HAS_UCT:
        return None
    p = np.asarray(predicted, float)
    m = np.asarray(measured, float)
    if p.size < 2:
        return None
    resid = p - m
    sigma = float(np.std(resid))
    if sigma <= 0:
        return None
    y_std = np.full(p.shape, sigma)
    return {
        "miscalibration_area": round(float(uct.miscalibration_area(p, y_std, m)), 4),
        "rms_calibration_error": round(
            float(uct.root_mean_squared_calibration_error(p, y_std, m)), 4),
        "sharpness": round(float(uct.sharpness(y_std)), 4),
        "note": ("0 miscalibration means a claimed interval covers what it says; "
                 "sharpness is the interval width (smaller is more useful)"),
    }


# Error band -> fidelity, aligned to the registry's coarse scale. A model whose
# mean relative error against real data is within these bands earns the matching
# trust level. Above 30 percent error the model is not trustworthy as a measured
# number and is held at the reduced-order floor.
def fidelity_from_error(mean_rel_err: float) -> float:
    """Map a mean relative error to a fidelity on the coarse 0.5..1.0 scale."""
    if mean_rel_err <= 0.05:
        return 1.0      # within 5 percent of hardware: validated
    if mean_rel_err <= 0.15:
        return 0.8      # validated mid-fidelity
    if mean_rel_err <= 0.30:
        return 0.6      # reduced-order, roughly right
    return 0.5          # not trustworthy as a measured number


@dataclass
class CalibrationResult:
    engine: str
    n_samples: int
    mean_rel_err: float
    p95_rel_err: float
    residuals: List[float]
    current_fidelity: float
    proposed_fidelity: float
    rose: bool
    dataset: str
    date: str
    reason: str
    calibration_metrics: Optional[dict] = None   # Uncertainty Toolbox quality, if available


def relative_errors(predicted: Sequence[float],
                    measured: Sequence[float]) -> np.ndarray:
    """Per-sample relative error |predicted - measured| / |measured|."""
    p = np.asarray(predicted, float)
    m = np.asarray(measured, float)
    if p.shape != m.shape:
        raise ValueError(f"predicted {p.shape} and measured {m.shape} differ in shape")
    denom = np.where(np.abs(m) < 1e-9, 1e-9, np.abs(m))
    return np.abs(p - m) / denom


def signed_residuals(predicted: Sequence[float],
                     measured: Sequence[float]) -> np.ndarray:
    """Signed residual predicted - measured, used by conformal.py for intervals."""
    return np.asarray(predicted, float) - np.asarray(measured, float)


def calibrate_engine(engine: str,
                     predicted: Sequence[float],
                     measured: Sequence[float],
                     dataset: str,
                     date: Optional[str] = None,
                     current_fidelity: Optional[float] = None) -> CalibrationResult:
    """
    Compare an engine's predictions to real measurements and propose a fidelity
    earned from the evidence. Pure: it computes and reports but does not mutate
    the registry. Call apply_calibration() to write the result in.
    """
    if len(predicted) == 0:
        raise ValueError("no samples to calibrate against")
    date = date or datetime.date.today().isoformat()
    if current_fidelity is None:
        current_fidelity = fidelity_registry.fidelity_of(engine)

    errs = relative_errors(predicted, measured)
    resid = signed_residuals(predicted, measured)
    mean_err = float(np.mean(errs))
    p95 = float(np.percentile(errs, 95))
    proposed = fidelity_from_error(mean_err)
    rose = proposed > current_fidelity

    direction = ("rose" if proposed > current_fidelity else
                 "held" if proposed == current_fidelity else "fell")
    reason = (f"calibrated against {len(errs)} samples from {dataset!r} on {date}: "
              f"mean relative error {mean_err:.1%}, p95 {p95:.1%}; fidelity {direction} "
              f"from {current_fidelity} to {proposed}")

    return CalibrationResult(
        engine=engine, n_samples=len(errs), mean_rel_err=mean_err,
        p95_rel_err=p95, residuals=[float(r) for r in resid],
        current_fidelity=current_fidelity, proposed_fidelity=proposed,
        rose=rose, dataset=dataset, date=date, reason=reason,
        calibration_metrics=calibration_quality(predicted, measured),
    )


def apply_calibration(result: CalibrationResult) -> fidelity_registry.FidelityEntry:
    """
    Write an earned fidelity into the in-memory registry, with its dataset, date,
    and reason attached. This is the one place a fidelity changes from evidence.
    It can lower a fidelity as well as raise it: a model that contradicts real
    data should not keep its old trust.
    """
    entry = fidelity_registry.REGISTRY.get(result.engine)
    if entry is None:
        raise KeyError(f"unknown engine {result.engine!r}")
    new = dataclasses.replace(
        entry,
        fidelity=result.proposed_fidelity,
        calibrated_on=result.date,
        calibration_dataset=result.dataset,
        calibration_note=result.reason,
    )
    fidelity_registry.REGISTRY[result.engine] = new
    return new


def load_csv_pairs(path: str, predicted_col: str,
                   measured_col: str) -> Tuple[List[float], List[float]]:
    """
    Read predicted/measured pairs from a CSV with a header row. Useful for a
    bench sweep where one column is the engine's prediction and another is the
    measured value (thrust, current, endurance, touchdown velocity, and so on).
    """
    predicted: List[float] = []
    measured: List[float] = []
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            predicted.append(float(row[predicted_col]))
            measured.append(float(row[measured_col]))
    return predicted, measured


if __name__ == "__main__":
    # A worked example: a rotor bench sweep that matches the model within noise.
    rng = np.random.default_rng(0)
    rpm = np.linspace(2000, 7000, 12)
    predicted = 1.0e-6 * rpm ** 2                       # a stand-in thrust model
    measured = predicted * (1 + rng.normal(0, 0.02, rpm.size))
    res = calibrate_engine("rotor", predicted, measured,
                           dataset="bench_sweep_demo.csv", date="2026-06-27",
                           current_fidelity=0.8)
    print(res.reason)
    print(f"rose: {res.rose}  proposed fidelity: {res.proposed_fidelity}")
