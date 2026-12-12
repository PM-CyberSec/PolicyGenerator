"""Stage 2: Python risk, probability & budget engine.

Consumes the approved unified schema and produces, with deterministic Python:

  * per-risk inherent & residual scores on the 5x5 matrix
  * likelihood/impact scores and bands
  * probability analysis (Poisson probability of >=1 event, PERT three-point
    magnitude, Monte Carlo annualised loss where triples are present)
  * financial risk (SLE, ARO, ALE)
  * the full 5x5 risk matrix and a distribution summary
  * the optimal control set within the EGP budget (see controls.select_controls)

AI never participates here — all numbers are computed by backend/risk_engine.
"""
from __future__ import annotations

from ..risk_engine import scoring, financial, poisson, pert, monte_carlo, residual_risk
from . import controls as controls_mod


def _risk_financials(risk: dict) -> dict:
    """Compute SLE/ALE from a risk's asset value, exposure factor and ARO."""
    # Find the linked asset value if available (filled by caller via asset_map).
    av = risk.get("_asset_value")
    ef = risk.get("exposure_factor")
    aro = risk.get("aro")
    out = {"asset_value": av, "exposure_factor": ef, "aro": aro}
    if av and ef is not None and aro is not None:
        try:
            out["sle"] = financial.sle(av, ef)
            out["ale"] = financial.ale(out["sle"]["sle"], aro)
            out["annual_loss_expectancy"] = out["ale"]["ale"]
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def _risk_probability(risk: dict, sle=None, aro=None) -> dict:
    """Poisson + PERT + Monte Carlo analysis where inputs allow.

    Monte Carlo runs whenever a valid SLE and ARO are available (derived from
    the risk's asset value, exposure factor and ARO), producing a reproducible
    P90 annualised loss. Explicit ``lef``/``lm`` triples are used when present;
    otherwise the SLE/ARO-based simulation is used.
    """
    out = {}
    aro = aro if aro is not None else risk.get("aro")
    if aro is not None:
        try:
            out["poisson"] = poisson.probability_at_least_one(aro)
        except Exception as exc:
            out["poisson_error"] = str(exc)
    lm = risk.get("lm")
    if lm and len(lm) == 3:
        try:
            out["pert_magnitude"] = pert.pert(lm[0], lm[1], lm[2])
        except Exception as exc:
            out["pert_error"] = str(exc)

    # Monte Carlo: prefer explicit lef/lm triples; else derive from SLE/ARO.
    lef = risk.get("lef")
    if sle and aro is not None:
        try:
            out["monte_carlo"] = monte_carlo.from_sle_aro(
                sle, aro, iterations=1000, seed_key=str(risk.get("id")))
        except Exception as exc:
            out["monte_carlo_error"] = str(exc)
    elif lef and lm and len(lef) == 3 and len(lm) == 3:
        try:
            out["monte_carlo"] = monte_carlo.simulate(
                lef, lm, iterations=1000, seed_key=str(risk.get("id")))
        except Exception as exc:
            out["monte_carlo_error"] = str(exc)
    return out


def analyze(schema: dict, budget: float | None = None) -> dict:
    """Run the full Stage-2 analysis over an approved schema."""
    org = schema.get("organization", {})
    assets = schema.get("assets", [])
    risks = schema.get("risks", [])
    budget = budget if budget is not None else schema.get("budget", {}).get("total_egp", 30000)

    # Asset value lookup by id.
    asset_value = {a.get("id"): a.get("value_egp") for a in assets}

    per_risk = []
    inherent_scores = []
    for r in risks:
        lik = r.get("likelihood") or 3
        imp = r.get("impact") or 3
        inherent = scoring.score(lik, imp)
        inherent_scores.append(inherent["score"])

        enriched = dict(r)
        enriched["_asset_value"] = asset_value.get(r.get("asset_id"))
        fin = _risk_financials(enriched)
        sle_val = fin.get("sle", {}).get("sle") if isinstance(fin.get("sle"), dict) else None
        aro_val = fin.get("aro")
        prob = _risk_probability(r, sle_val, aro_val)

        # Residual risk from the risk's existing controls (if any) — a baseline
        # before the optimiser-selected controls are applied.
        existing = []
        for name in (r.get("existing_controls") or []):
            existing.append({
                "id": name, "control_type": "Preventive",
                "design_effectiveness": 60, "implementation_status": "Implemented",
                "operating_effectiveness": "Effective", "evidence_quality": "Self-Declared",
            })
        residual = residual_risk.residual(lik, imp, existing) if existing else {
            "inherent": inherent, "residual": inherent,
            "method": "no_existing_controls",
            "note": "No existing controls documented; residual equals inherent.",
        }

        per_risk.append({
            "id": r.get("id"),
            "title": r.get("title"),
            "asset_id": r.get("asset_id"),
            "threat": r.get("threat"),
            "vulnerability": r.get("vulnerability"),
            "inherent": inherent,
            "residual": residual["residual"],
            "residual_detail": residual,
            "financial": fin,
            "probability": prob,
        })

    # Risk matrix and distribution.
    matrix = scoring.matrix()
    distribution = {}
    for pr in per_risk:
        band = pr["inherent"]["band"]
        distribution[band] = distribution.get(band, 0) + 1

    # Budget-based control selection.
    selection = controls_mod.select_controls(risks, budget)

    # Attach selected controls' residual effect: recompute residual for each risk
    # using the chosen controls that address it.
    chosen = selection["chosen"]
    for pr in per_risk:
        linked = [c for c in chosen if pr["id"] in (c.get("risk_ids") or [])]
        if linked:
            ctrl_dicts = [{
                "id": c["id"], "control_type": c["category"],
                "design_effectiveness": int(c["effectiveness"] * 100),
                "implementation_status": "Implemented",
                "operating_effectiveness": "Effective",
                "evidence_quality": "Verified",
            } for c in linked]
            res = residual_risk.residual(
                pr["inherent"]["likelihood"], pr["inherent"]["impact"], ctrl_dicts)
            pr["residual_with_chosen"] = res["residual"]
            pr["residual_detail"]["chosen_controls"] = [c["id"] for c in linked]
        else:
            pr["residual_with_chosen"] = pr["inherent"]

    # Summary numbers.
    total_ale = sum(pr["financial"].get("annual_loss_expectancy", 0) or 0
                    for pr in per_risk)
    inherent_avg = (sum(inherent_scores) / len(inherent_scores)) if inherent_scores else 0.0
    residual_scores = [pr["residual_with_chosen"]["score"] for pr in per_risk]
    residual_avg = (sum(residual_scores) / len(residual_scores)) if residual_scores else 0.0

    return {
        "organization": org,
        "budget_egp": budget,
        "currency": "EGP",
        "risks": per_risk,
        "risk_matrix": matrix,
        "distribution": distribution,
        "summary": {
            "risk_count": len(per_risk),
            "total_annual_loss_expectancy": round(total_ale, 2),
            "average_inherent_score": round(inherent_avg, 2),
            "average_residual_score": round(residual_avg, 2),
            "risk_reduction_percent": round(
                (inherent_avg - residual_avg) / inherent_avg * 100, 1)
                if inherent_avg else 0.0,
        },
        "control_selection": selection,
    }