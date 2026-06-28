"""
conformal.py - calibrated prediction intervals on top of the coarse floor.

The fidelity registry gives a coarse, always-present floor: how much to trust an
engine at all. This module is the sharp instrument that sits on top of it. Given
the residuals from the sim-to-real loop (calibrate.py: predicted minus measured
on real data), split conformal prediction turns them into an interval around any
new prediction with a finite-sample coverage guarantee: "this design lands within
X plus or minus H metres, 90 percent interval, from N real samples."

This is inductive (split) conformal prediction. With n calibration residuals and
a target coverage c, the half-width is the k-th smallest absolute residual where
k = ceil((n + 1) * c). That rank carries a distribution-free guarantee: as long
as calibration and test residuals are exchangeable, the interval covers the truth
at least c of the time, for any underlying error distribution. No Gaussian
assumption, no model of the noise, just the empirical residuals.

The honesty rule holds: an interval is only as good as the residuals behind it.
With few or self-generated residuals the interval is wide and says so (it carries
its calibration count), and the readiness report must state when intervals are
self-calibrated rather than validated against hardware.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

import numpy as np

# crepes (BSD-3) is the recognized conformal-prediction library this module is
# backed by. Its ConformalRegressor interval is numerically identical to the
# finite-sample rank computed below (verified in tests), so delegating to it lets
# the platform say "intervals computed by crepes" rather than hand-rolled math,
# and its ConformalPredictiveSystem adds calibrated full predictive distributions
# (arbitrary percentiles), which a bare half-width cannot give. The native
# implementation stays as the exact reference and the fallback when crepes is not
# installed, so nothing here depends on the optional import.
try:
    from crepes import ConformalRegressor, ConformalPredictiveSystem
    HAS_CREPES = True
except Exception:  # pragma: no cover - exercised only without the optional dep
    HAS_CREPES = False


@dataclass
class Interval:
    point: float
    low: float
    high: float
    half_width: float
    coverage: float           # the target coverage the interval was built for
    n_calibration: int        # how many real residuals back it
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "point": round(self.point, 4),
            "interval": [round(self.low, 4), round(self.high, 4)],
            "half_width": round(self.half_width, 4),
            "coverage": self.coverage,
            "n_calibration": self.n_calibration,
            "note": self.note,
        }


def conformal_half_width(abs_residuals: Sequence[float],
                         coverage: float = 0.9) -> float:
    """
    Split-conformal half-width: the smallest h such that at least `coverage` of
    the calibration absolute residuals are <= h, with the finite-sample rank
    correction k = ceil((n + 1) * coverage).

    If coverage demands a rank beyond the sample (k > n), the data cannot support
    that guarantee and the half-width is infinite, which is the honest answer.
    """
    a = np.sort(np.abs(np.asarray(abs_residuals, float)))
    n = a.size
    if n == 0:
        return float("inf")
    if not 0.0 < coverage < 1.0:
        raise ValueError("coverage must be in (0, 1)")
    k = int(np.ceil((n + 1) * coverage))
    if k > n:
        return float("inf")     # not enough samples for this coverage
    return float(a[k - 1])


def crepes_half_width(abs_residuals: Sequence[float],
                      coverage: float = 0.9) -> float:
    """
    The same half-width, computed by the crepes ConformalRegressor instead of by
    hand. Kept as a separate entry point so a test can lock the two against each
    other; `conformal_half_width` stays the exact reference and the fallback.
    """
    a = np.asarray(abs_residuals, float)
    if a.size == 0 or not HAS_CREPES:
        return conformal_half_width(a, coverage)
    if not 0.0 < coverage < 1.0:
        raise ValueError("coverage must be in (0, 1)")
    # crepes needs more calibration points than the rank it is asked for; below
    # that it cannot honour the coverage, which is exactly the inf the native
    # path returns, so defer to it.
    if int(np.ceil((a.size + 1) * coverage)) > a.size:
        return float("inf")
    cr = ConformalRegressor().fit(residuals=a)
    lo, hi = cr.predict_int(y_hat=np.array([0.0]), confidence=coverage)[0]
    return float((hi - lo) / 2.0)


def interval_for(prediction: float,
                 residuals: Sequence[float],
                 coverage: float = 0.9,
                 note: str = "",
                 backend: str = "crepes") -> Interval:
    """
    Build a calibrated interval around one prediction from signed residuals.

    backend="crepes" (default) computes the half-width with the crepes library
    when it is installed; "native" forces the in-module rank. Both are the same
    number; the choice only controls which code does the arithmetic.
    """
    a = np.abs(np.asarray(residuals, float))
    h = (crepes_half_width(a, coverage) if backend == "crepes"
         else conformal_half_width(a, coverage))
    return Interval(point=float(prediction), low=float(prediction) - h,
                    high=float(prediction) + h, half_width=h,
                    coverage=coverage, n_calibration=len(residuals), note=note)


def predictive_quantiles(prediction: float,
                         residuals: Sequence[float],
                         percentiles: Sequence[float] = (5, 50, 95)) -> Optional[dict]:
    """
    The crepes value-add a single interval cannot give: a calibrated conformal
    predictive distribution turned into arbitrary percentiles around a prediction.
    Returns {percentile: value} (e.g. the 5th/50th/95th outcome), or None if
    crepes is unavailable or there are no residuals. This is what lets a report
    say "median X, 95th-percentile worst case Y" with a coverage-calibrated basis
    rather than a Gaussian assumption.
    """
    a = np.asarray(residuals, float)
    if a.size == 0 or not HAS_CREPES:
        return None
    cps = ConformalPredictiveSystem().fit(residuals=a)
    pcts = np.asarray(percentiles, float)
    vals = cps.predict_percentiles(y_hat=np.array([float(prediction)]),
                                   higher_percentiles=pcts)[0]
    return {float(p): round(float(v), 4) for p, v in zip(pcts, np.atleast_1d(vals))}


class ConformalModel:
    """
    Holds per-metric calibration residuals and produces calibrated intervals for
    new predictions of those metrics. Feed it the residuals from calibrate.py
    (one list per metric), then ask it for the interval around any prediction.
    """

    def __init__(self, residuals_by_metric: Optional[Dict[str, List[float]]] = None,
                 coverage: float = 0.9):
        self.residuals: Dict[str, List[float]] = dict(residuals_by_metric or {})
        self.coverage = coverage

    def add(self, metric: str, residuals: Sequence[float]) -> None:
        self.residuals.setdefault(metric, []).extend(float(r) for r in residuals)

    def interval(self, metric: str, prediction: float,
                 coverage: Optional[float] = None) -> Optional[Interval]:
        if metric not in self.residuals:
            return None
        c = self.coverage if coverage is None else coverage
        note = ("self-calibrated against simulation residuals; not yet validated "
                "against hardware") if self.residuals[metric] else ""
        return interval_for(prediction, self.residuals[metric], c, note=note)

    def attach(self, metrics: Dict[str, float],
               coverage: Optional[float] = None) -> Dict[str, dict]:
        """
        Attach a calibrated interval to every metric that has residuals. Metrics
        with no residuals are returned with the point value and an explicit
        "no calibration data" note, never a fabricated interval.
        """
        out: Dict[str, dict] = {}
        for name, value in metrics.items():
            iv = self.interval(name, float(value), coverage)
            if iv is None:
                out[name] = {"point": round(float(value), 4), "interval": None,
                             "coverage": None, "n_calibration": 0,
                             "note": "no calibration data; point estimate only"}
            else:
                out[name] = iv.to_dict()
        return out


def empirical_coverage(residuals: Sequence[float], half_width: float) -> float:
    """Fraction of residuals whose magnitude falls within the half-width."""
    r = np.abs(np.asarray(residuals, float))
    if r.size == 0:
        return 0.0
    return float(np.mean(r <= half_width))


if __name__ == "__main__":
    # The conformal guarantee is marginal (averaged over calibration draws), so
    # a single split can land a little under target; averaged over many splits it
    # sits right on target. We show the average to make the guarantee visible.
    rng = np.random.default_rng(1)
    for c in (0.8, 0.9, 0.95):
        covs = []
        for _ in range(400):
            cal = rng.normal(0, 2.0, 300)
            test = rng.normal(0, 2.0, 1000)
            h = conformal_half_width(np.abs(cal), c)
            covs.append(empirical_coverage(test, h))
        print(f"target {c:.2f}  mean empirical coverage {np.mean(covs):.4f}")
