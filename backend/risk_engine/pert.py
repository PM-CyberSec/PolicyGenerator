"""PERT (Programme Evaluation and Review Technique) three-point estimate.

Expected Value = (Optimistic + 4 x Most Likely + Pessimistic) / 6
Standard deviation = (Pessimistic - Optimistic) / 6

Used where a three-point estimate with a roughly beta-distributed quantity is
appropriate (e.g. estimating loss magnitude or event frequency).
"""
from __future__ import annotations

import math

from . import validation


def pert(optimistic, most_likely, pessimistic) -> dict:
    optimistic, most_likely, pessimistic = validation.triple(
        (optimistic, most_likely, pessimistic), "pert"
    )
    expected = (optimistic + 4 * most_likely + pessimistic) / 6.0
    stddev = (pessimistic - optimistic) / 6.0
    return {
        "optimistic": round(optimistic, 4),
        "most_likely": round(most_likely, 4),
        "pessimistic": round(pessimistic, 4),
        "expected_value": round(expected, 4),
        "standard_deviation": round(stddev, 4),
        "variance": round(stddev ** 2, 6),
        "formula": "E = (O + 4*M + P) / 6 ; sd = (P - O) / 6",
        "assumptions": [
            "Inputs satisfy optimistic <= most_likely <= pessimistic.",
            "PERT assumes a beta-like distribution; the mean formula is exact for the PERT beta.",
        ],
    }


def pert_beta_params(optimistic, most_likely, pessimistic, lam: float = 4.0) -> dict:
    """Return Beta(alpha, beta) parameters matching a PERT three-point estimate.

    Uses the standard closed-form matching of the PERT mean
    mu = (O + lam*M + P) / (lam + 2) to a Beta distribution scaled onto
    [optimistic, pessimistic]. Useful for sampling in Monte Carlo simulations.
    """
    optimistic, most_likely, pessimistic = validation.triple(
        (optimistic, most_likely, pessimistic), "pert"
    )
    span = pessimistic - optimistic
    if span <= 0:
        return {"alpha": 1.0, "beta": 1.0, "min": optimistic, "max": pessimistic}

    mu = (optimistic + lam * most_likely + pessimistic) / (lam + 2.0)
    # Clamp the mean strictly inside (optimistic, pessimistic).
    if not (optimistic < mu < pessimistic):
        mu = (optimistic + pessimistic) / 2.0

    # Standard method-of-moments Beta parameters from mean mu on [0,1] scale.
    mean01 = (mu - optimistic) / span
    if mean01 <= 0.0 or mean01 >= 1.0:
        return {"alpha": 1.0, "beta": 1.0, "min": optimistic, "max": pessimistic}

    # Variance of a PERT beta: ((P - O)/6)^2 scaled; use it to solve alpha/beta.
    var01 = ((span / 6.0) / span) ** 2  # = (1/6)^2 in [0,1] terms
    if var01 <= 0 or var01 >= mean01 * (1 - mean01):
        # Fall back to the common heuristic alpha = beta derived from mean.
        # A symmetric fallback keeps sampling well-behaved.
        alpha = beta = 2.0
    else:
        common = mean01 * (1 - mean01) / var01 - 1
        alpha = mean01 * common
        beta = (1 - mean01) * common

    if alpha <= 0 or not math.isfinite(alpha):
        alpha = 2.0
    if beta <= 0 or not math.isfinite(beta):
        beta = 2.0
    return {"alpha": round(alpha, 6), "beta": round(beta, 6), "min": optimistic, "max": pessimistic}