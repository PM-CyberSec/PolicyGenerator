"""Qualitative risk scoring: 5x5 matrix, bands, and likelihood/impact scales.

Risk Score = Likelihood x Impact, both on a 1-5 scale. The 5x5 matrix and
risk bands (Low/Moderate/High/Critical) are stored in config, not hardcoded.
"""
from __future__ import annotations

from .. import config
from . import validation


def clamp_level(level) -> int:
    return max(1, min(5, validation.likelihood(level)))


def score(likelihood, impact) -> dict:
    """Compute the inherent risk score for a likelihood/impact pair.

    Returns a structured dict with the raw score, the band, the scale labels
    and the 5x5 matrix coordinates, suitable for JSON serialisation.
    """
    lik = validation.likelihood(likelihood)
    imp = validation.impact(impact)
    raw = lik * imp
    band = config.risk_band(raw)
    return {
        "likelihood": lik,
        "impact": imp,
        "score": raw,
        "band": band["name"],
        "band_color": band["color"],
        "likelihood_label": config.LIKELIHOOD_SCALE[lik]["label"],
        "impact_label": config.IMPACT_SCALE[imp]["label"],
        "min_score": 1,
        "max_score": 25,
    }


def matrix() -> list[list[dict]]:
    """Return the full 5x5 risk matrix (impact rows x likelihood columns)."""
    rows = []
    for imp in range(5, 0, -1):  # impact 5 at top down to 1
        row = []
        for lik in range(1, 6):
            raw = lik * imp
            band = config.risk_band(raw)
            row.append({
                "likelihood": lik,
                "impact": imp,
                "score": raw,
                "band": band["name"],
                "color": band["color"],
            })
        rows.append(row)
    return rows


def band_for(score_value) -> dict:
    return config.risk_band(int(score_value))


def compare(inherent: dict, residual: dict) -> dict:
    """Describe how a residual score compares to the inherent score."""
    delta = inherent["score"] - residual["score"]
    pct = round((delta / inherent["score"]) * 100, 1) if inherent["score"] else 0.0
    return {
        "inherent_score": inherent["score"],
        "residual_score": residual["score"],
        "reduction": delta,
        "reduction_percent": pct,
        "inherent_band": inherent["band"],
        "residual_band": residual["band"],
    }