"""Control effectiveness scoring.

A control's effectiveness is NOT assumed from its existence. It is computed
from documented assessment inputs:

  * design effectiveness  (0-100): is the control well-designed?
  * implementation status         : Not Implemented / Partial / Implemented
  * operating effectiveness       : Not Tested / Failed / Partially Effective / Effective
  * evidence quality              : None / Self-Declared / Observed / Verified

These combine into an effectiveness score 0-100 and a fractional credit
0-1 used by the residual-risk engine.
"""
from __future__ import annotations

from .. import config
from . import validation

# Weighting of the four dimensions (must sum to 1.0).
DESIGN_WEIGHT = 0.35
OPERATION_WEIGHT = 0.40
IMPLEMENTATION_WEIGHT = 0.15
EVIDENCE_WEIGHT = 0.10


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def control_credit(control: dict) -> dict:
    """Compute a control's effectiveness score and fractional credit.

    ``control`` is a dict with (all optional, defaults conservative):
        design_effectiveness   int 0-100
        implementation_status  str
        operating_effectiveness str
        evidence_quality       str
    Returns a structured result including a 0-1 credit for residual calc.
    """
    design = control.get("design_effectiveness", 0)
    design = validation.non_negative(design, "design_effectiveness")
    if design > 100:
        raise validation.RiskInputError(f"'design_effectiveness' must be 0-100, got {design}")

    impl_status = control.get("implementation_status", "Not Implemented")
    if impl_status not in config.IMPLEMENTATION_FACTORS:
        raise validation.RiskInputError(
            f"Unknown implementation_status '{impl_status}'. "
            f"Expected one of {list(config.IMPLEMENTATION_FACTORS)}"
        )
    impl_factor = config.IMPLEMENTATION_FACTORS[impl_status]

    op_status = control.get("operating_effectiveness", "Not Tested")
    if op_status not in config.OPERATING_EFFECTIVENESS_FACTORS:
        raise validation.RiskInputError(
            f"Unknown operating_effectiveness '{op_status}'. "
            f"Expected one of {list(config.OPERATING_EFFECTIVENESS_FACTORS)}"
        )
    op_factor = config.OPERATING_EFFECTIVENESS_FACTORS[op_status]

    evidence = control.get("evidence_quality", "None")
    if evidence not in config.EVIDENCE_QUALITY_WEIGHTS:
        raise validation.RiskInputError(
            f"Unknown evidence_quality '{evidence}'. "
            f"Expected one of {list(config.EVIDENCE_QUALITY_WEIGHTS)}"
        )
    evidence_factor = config.EVIDENCE_QUALITY_WEIGHTS[evidence]

    design01 = _clamp01(design / 100.0)

    # Weighted effectiveness score (0-100 scale) built from normalised factors.
    score01 = (
        DESIGN_WEIGHT * design01
        + OPERATION_WEIGHT * op_factor
        + IMPLEMENTATION_WEIGHT * impl_factor
        + EVIDENCE_WEIGHT * evidence_factor
    )
    effectiveness_score = round(score01 * 100, 2)

    # Credit actually applied to residual risk. Design is the ceiling; poor
    # implementation, unproven operation or weak evidence discount it.
    credit = round(design01 * impl_factor * op_factor * evidence_factor, 4)

    return {
        "design_effectiveness": round(design, 2),
        "implementation_status": impl_status,
        "implementation_factor": impl_factor,
        "operating_effectiveness": op_status,
        "operating_factor": op_factor,
        "evidence_quality": evidence,
        "evidence_factor": evidence_factor,
        "effectiveness_score": effectiveness_score,
        "credit": credit,
        "formula": (
            "effectiveness_score = 100 * (0.35*design + 0.40*operation + "
            "0.15*implementation + 0.10*evidence) ; "
            "credit = design * implementation * operation * evidence"
        ),
        "note": "An implemented control is not automatically effective; credit reflects design, implementation, operating evidence and evidence quality.",
    }


def effectiveness_grade(score: float) -> dict:
    """Map a 0-100 effectiveness score to a qualitative grade."""
    if score >= 85:
        return {"grade": "Strong", "color": "#2e7d32"}
    if score >= 60:
        return {"grade": "Adequate", "color": "#f9a825"}
    if score >= 30:
        return {"grade": "Weak", "color": "#ef6c00"}
    return {"grade": "Ineffective", "color": "#c62828"}