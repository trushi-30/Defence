"""
mission.py - civilian mission profiles that shape the objective.

The single highest-leverage fact in the whole platform: a mapping mission and a
delivery mission are not the same optimization. Mapping wants coverage rate and
fine ground sample distance; delivery wants landing accuracy and robustness.
This module is where the mission kind read at intake becomes the weights the
fitness function actually uses, so the optimizer climbs the right hill.

Each profile is a set of per-dimension weights over the scored dimensions
(robustness, accuracy, endurance, mass, structural, coverage, gsd) plus the
headline metrics a human should read for that mission. A weight of 0 means the
dimension does not count toward this mission's fitness (it is still computed and
reported, just not optimized for).

Civilian only.
"""

from __future__ import annotations

from typing import Dict, List

# Every scored dimension, so each profile is explicit about all of them.
# ground_stability is computed and reported by the reduced-order multibody
# engine but carries weight 0 for now: the footprint and CG that drive it are not
# yet optimizer knobs (the same situation as the structural arm geometry), so it
# is surfaced as a safety verdict rather than optimized toward. Wiring it into
# DESIGN_SPACE with a nonzero weight is the documented follow-on.
_ALL_DIMS = ("robustness", "accuracy", "endurance", "mass",
             "structural", "coverage", "gsd", "ground_stability")

_OFF = {"coverage": 0.0, "gsd": 0.0, "ground_stability": 0.0}


MISSIONS: Dict[str, dict] = {
    "delivery": {
        "weights": {"robustness": 1.5, "accuracy": 1.5, "endurance": 0.5,
                    "mass": 0.5, "structural": 1.0, **_OFF},
        "headline": ["landing accuracy", "endurance", "can hover"],
        "cares_about": "landing on the target, every time",
    },
    "mapping": {
        "weights": {"robustness": 0.0, "accuracy": 0.0, "endurance": 1.0,
                    "mass": 0.3, "structural": 1.0, "coverage": 1.5, "gsd": 1.0,
                    "ground_stability": 0.0},
        "headline": ["coverage rate", "ground sample distance", "endurance"],
        "cares_about": "covering ground fast at a fine enough resolution",
    },
    "inspection": {
        "weights": {"robustness": 0.0, "accuracy": 0.0, "endurance": 1.0,
                    "mass": 0.3, "structural": 1.0, "coverage": 0.5, "gsd": 1.5,
                    "ground_stability": 0.0},
        "headline": ["ground sample distance", "endurance", "coverage rate"],
        "cares_about": "fine detail on the asset, with enough endurance to reach it",
    },
    "agriculture": {
        "weights": {"robustness": 0.3, "accuracy": 0.3, "endurance": 1.0,
                    "mass": 0.5, "structural": 1.0, "coverage": 1.5, "gsd": 0.0,
                    "ground_stability": 0.0},
        "headline": ["coverage rate", "endurance", "mass fraction"],
        "cares_about": "covering the field per battery, payload fraction matters",
    },
    "search and rescue": {
        "weights": {"robustness": 0.5, "accuracy": 0.0, "endurance": 1.5,
                    "mass": 0.3, "structural": 1.0, "coverage": 1.0, "gsd": 0.5,
                    "ground_stability": 0.0},
        "headline": ["endurance", "coverage rate", "ground sample distance"],
        "cares_about": "staying up long and sweeping a wide area",
    },
}

# Used when the mission is unknown: a balanced objective that favours nothing.
DEFAULT_WEIGHTS = {d: 0.0 if d in _OFF else 1.0 for d in _ALL_DIMS}


def weights_for(mission: str | None) -> Dict[str, float]:
    """Return the per-dimension fitness weights for a mission kind."""
    if mission and mission in MISSIONS:
        return dict(MISSIONS[mission]["weights"])
    return dict(DEFAULT_WEIGHTS)


def headline_for(mission: str | None) -> List[str]:
    """Return the metrics a human should read first for a mission kind."""
    if mission and mission in MISSIONS:
        return list(MISSIONS[mission]["headline"])
    return ["fitness", "can hover", "endurance"]


def known_missions() -> List[str]:
    return sorted(MISSIONS)
