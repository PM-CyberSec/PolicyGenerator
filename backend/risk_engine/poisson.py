"""Poisson probability helpers.

Models the number of discrete events occurring in a fixed time interval when
events happen independently at a constant average rate lambda (the expected
number of events in the period).
"""
from __future__ import annotations

import math

from . import validation


def poisson_pmf(k: int, lam: float) -> float:
    """P(X = k) for a Poisson distribution with expected count lambda."""
    lam = validation.non_negative(lam, "lambda")
    k = int(k)
    if k < 0:
        raise validation.RiskInputError(f"k must be >= 0, got {k}")
    return math.exp(-lam) * (lam ** k) / math.factorial(k)


def probability_at_least_one(lam: float) -> dict:
    """P(at least one event) = 1 - exp(-lambda)."""
    lam = validation.non_negative(lam, "lambda")
    p = 1.0 - math.exp(-lam)
    return {
        "lambda": round(lam, 6),
        "probability_at_least_one": round(p, 6),
        "probability_none": round(1.0 - p, 6),
        "formula": "P(X >= 1) = 1 - exp(-lambda)",
        "assumptions": [
            "lambda is the expected number of events in the specified time period.",
            "Events occur independently at a constant average rate.",
        ],
    }


def probability_at_least_n(n: int, lam: float) -> dict:
    """P(X >= n) for a Poisson distribution."""
    lam = validation.non_negative(lam, "lambda")
    n = int(n)
    if n < 0:
        raise validation.RiskInputError(f"n must be >= 0, got {n}")
    if n == 0:
        return {"n": 0, "probability_at_least_n": 1.0}
    # P(X >= n) = 1 - sum_{k=0}^{n-1} pmf(k)
    cdf_below = sum(poisson_pmf(k, lam) for k in range(n))
    return {
        "n": n,
        "lambda": round(lam, 6),
        "probability_at_least_n": round(1.0 - cdf_below, 6),
        "formula": "P(X >= n) = 1 - sum_{k=0}^{n-1} e^-lambda * lambda^k / k!",
    }