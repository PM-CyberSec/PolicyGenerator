"""Residual risk calculation.

Residual risk is computed from the inherent risk and the documented
effectiveness of linked controls. It is NOT typed by hand and NOT reduced by
an arbitrary percentage.

Methodology:
  * Each linked control yields a credit in [0, 1] (see control_effectiveness).
  * Preventive controls reduce likelihood; detective + corrective controls
    reduce impact.
  * Control credits are stacked overlap-aware (the strongest control counts
    fully; each further control covers half of what remains) so layered
    paperwork cannot overstate risk reduction.
  * Damping caps how far controls can move each axis, so no amount of control
    drives risk to zero on its own.

Residual = round_half_up(inherent * (1 - damping * reduction)), clamped to 1-5
on each axis, then scored via the 5x5 matrix.
"""
from __future__ import annotations

import math

from . import validation, scoring, control_effectiveness


def _round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


def _combined_reduction(credits) -> float:
    """Overlap-aware stacking: strongest credit full, others half of remaining."""
    remaining = 1.0
    ordered = sorted((max(0.0, min(1.0, c)) for c in credits), reverse=True)
    for i, c in enumerate(ordered):
        share = c if i == 0 else c * 0.5
        remaining *= (1.0 - share)
    return round(1.0 - remaining, 4)


def residual(
    inherent_likelihood,
    inherent_impact,
    controls=None,
    manual_override=None,
) -> dict:
    """Compute residual risk for a risk with its linked controls.

    ``controls`` is a list of dicts as accepted by
    ``control_effectiveness.control_credit``. If ``manual_override`` is given
    (a dict with likelihood and impact), it is used but explicitly flagged.
    """
    inherent = scoring.score(inherent_likelihood, inherent_impact)

    if manual_override:
        ml = validation.likelihood(manual_override.get("likelihood"))
        mi = validation.impact(manual_override.get("impact"))
        residual_score = scoring.score(ml, mi)
        return {
            "inherent": inherent,
            "residual": residual_score,
            "method": "manual_override",
            "note": "Residual risk was set manually rather than computed from control effectiveness. This is logged as an override.",
            "reduction": scoring.compare(inherent, residual_score),
        }

    controls = controls or []
    preventive_credits = []
    impact_credits = []
    control_details = []
    for c in controls:
        ce = control_effectiveness.control_credit(c)
        ctype = c.get("control_type", "Preventive")
        credit = ce["credit"]
        control_details.append({
            "control_id": c.get("id"),
            "control_type": ctype,
            "credit": credit,
            "effectiveness_score": ce["effectiveness_score"],
        })
        if ctype == "Preventive":
            preventive_credits.append(credit)
        else:  # Detective / Corrective -> impact
            impact_credits.append(credit)

    from .. import config
    lik_reduction = _combined_reduction(preventive_credits)
    imp_reduction = _combined_reduction(impact_credits)

    lik_scale = 1 - config.LIKELIHOOD_DAMPING * lik_reduction
    imp_scale = 1 - config.IMPACT_DAMPING * imp_reduction

    res_lik = max(1, _round_half_up(inherent["likelihood"] * lik_scale))
    res_imp = max(1, _round_half_up(inherent["impact"] * imp_scale))
    residual_score = scoring.score(res_lik, res_imp)

    return {
        "inherent": inherent,
        "residual": residual_score,
        "method": "control_effectiveness",
        "controls": control_details,
        "likelihood_reduction": lik_reduction,
        "impact_reduction": imp_reduction,
        "likelihood_scale": round(lik_scale, 4),
        "impact_scale": round(imp_scale, 4),
        "reduction": scoring.compare(inherent, residual_score),
        "assumptions": [
            "Preventive controls reduce likelihood; detective and corrective controls reduce impact.",
            "Control credits are stacked overlap-aware (strongest full, each additional covers half of remaining).",
            "Damping limits each axis: likelihood max reduction factor 0.6, impact 0.4.",
            "Residual risk cannot be driven below score 1 on either axis by controls alone.",
        ],
    }