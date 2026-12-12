"""Probability helpers for risk estimation.

Converts between qualitative likelihood levels and annual probabilities, and
between probability of at least one event and an event rate (ARO).
"""
from __future__ import annotations

import math

from . import validation


def probability_from_level(level) -> dict:
    """Map a 1-5 likelihood level to its midpoint annual probability band."""
    lvl = validation.likelihood(level)
    # Midpoints of the config likelihood bands.
    midpoints = {1: 0.05, 2: 0.20, 3: 0.45, 4: 0.75, 5: 0.95}
    return {
        "level": lvl,
        "annual_probability_point_estimate": midpoints[lvl],
        "band": _config_band(lvl),
    }


def _config_band(level: int) -> str:
    from .. import config
    return config.LIKELIHOOD_SCALE[level]["annual_probability"]


def level_from_probability(p) -> dict:
    """Convert an annual probability (0-1) to the nearest 1-5 likelihood level."""
    prob = validation.probability(p)
    bands = [(1, 0.0, 0.10), (2, 0.10, 0.30), (3, 0.30, 0.60), (4, 0.60, 0.90), (5, 0.90, 1.0001)]
    for lvl, lo, hi in bands:
        if lo <= prob < hi:
            return {"probability": prob, "level": lvl, "label": _config_band(lvl)}
    return {"probability": prob, "level": 5, "label": _config_band(5)}


def aro_from_probability(p) -> dict:
    """Convert probability of >=1 event to an annual event rate (ARO).

    Uses the Poisson relationship p = 1 - exp(-lambda)  =>  lambda = -ln(1-p).
    """
    prob = validation.probability(p)
    if prob <= 0:
        aro = 0.0
    elif prob >= 1.0:
        aro = float("inf")
    else:
        aro = -math.log(1 - prob)
    return {
        "probability_at_least_one": prob,
        "aro": aro if aro != float("inf") else None,
        "formula": "ARO = -ln(1 - p)",
        "assumptions": ["Events follow a Poisson process at a constant average rate."],
    }