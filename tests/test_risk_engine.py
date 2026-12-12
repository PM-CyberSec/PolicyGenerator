"""Unit tests for the deterministic risk engine (backend/risk_engine)."""
import math

import pytest

from backend.risk_engine import (
    scoring, financial, poisson, pert, monte_carlo, residual_risk,
    control_effectiveness, validation, probability,
)


# ---- scoring / 5x5 matrix ----
def test_score_basic():
    r = scoring.score(4, 5)
    assert r["score"] == 20
    assert r["band"] == "Critical"
    assert r["likelihood"] == 4 and r["impact"] == 5


def test_score_bands():
    assert scoring.score(1, 1)["band"] == "Low"
    assert scoring.score(3, 2)["band"] == "Moderate"
    assert scoring.score(4, 3)["band"] == "High"
    assert scoring.score(5, 5)["band"] == "Critical"


def test_matrix_shape():
    m = scoring.matrix()
    assert len(m) == 5 and all(len(row) == 5 for row in m)
    # top-left is impact 5, likelihood 1 -> score 5
    assert m[0][0]["score"] == 5
    assert m[0][0]["impact"] == 5


def test_invalid_likelihood():
    with pytest.raises(validation.RiskInputError):
        scoring.score(0, 3)
    with pytest.raises(validation.RiskInputError):
        scoring.score(3, 6)


# ---- financial ----
def test_sle():
    r = financial.sle(100000, 0.4)
    assert r["sle"] == 40000


def test_ale():
    r = financial.ale(40000, 0.5)
    assert r["ale"] == 20000


def test_full_analysis():
    r = financial.full_analysis(100000, 0.4, 0.5)
    assert r["sle"]["sle"] == 40000
    assert r["annual_loss_expectancy"] == 20000


# ---- budget optimizer (0/1 knapsack) ----
def test_budget_optimizer_respects_budget():
    candidates = [
        {"id": "A", "name": "A", "cost": 20000, "value": 10},
        {"id": "B", "name": "B", "cost": 15000, "value": 9},
        {"id": "C", "name": "C", "cost": 5000, "value": 4},
    ]
    r = financial.optimize_control_selection(candidates, 30000)
    assert r["total_cost"] <= 30000
    # Best value set within budget: A(10) + C(4) = 14 vs B(9)+C(4)=13 vs A+B=30000 value 19 (cost 35000 > budget)
    ids = {c["id"] for c in r["chosen"]}
    assert ids == {"A", "C"}
    assert r["total_value"] == 14


def test_budget_optimizer_exact_fit():
    candidates = [
        {"id": "A", "name": "A", "cost": 12000, "value": 5},
        {"id": "B", "name": "B", "cost": 12000, "value": 5},
        {"id": "C", "name": "C", "cost": 6000, "value": 3},
    ]
    r = financial.optimize_control_selection(candidates, 30000)
    assert r["total_cost"] <= 30000
    assert r["remaining_budget"] >= 0


# ---- poisson ----
def test_poisson_at_least_one():
    r = poisson.probability_at_least_one(1.0)
    assert abs(r["probability_at_least_one"] - (1 - math.exp(-1))) < 1e-6


def test_poisson_zero():
    r = poisson.probability_at_least_one(0)
    assert r["probability_at_least_one"] == 0.0


# ---- pert ----
def test_pert():
    r = pert.pert(10, 20, 30)
    assert r["expected_value"] == 20
    assert r["standard_deviation"] == pytest.approx(20 / 6, abs=1e-3)


def test_pert_invalid_order():
    with pytest.raises(validation.RiskInputError):
        pert.pert(30, 20, 10)


# ---- monte carlo (deterministic) ----
def test_monte_carlo_deterministic():
    a = monte_carlo.simulate([0.2, 0.5, 1.0], [1000, 5000, 10000], iterations=2000, seed_key="k")
    b = monte_carlo.simulate([0.2, 0.5, 1.0], [1000, 5000, 10000], iterations=2000, seed_key="k")
    assert a["ale_mean"] == b["ale_mean"]
    assert a["ale_p90"] == b["ale_p90"]


def test_monte_carlo_has_curve():
    a = monte_carlo.simulate([0.2, 0.5, 1.0], [1000, 5000, 10000], iterations=500, seed_key="k")
    assert len(a["exceedance_curve"]) == 21
    assert a["ale_p95"] >= a["ale_p90"]


# ---- control effectiveness & residual ----
def test_control_credit_full():
    c = {"design_effectiveness": 100, "implementation_status": "Implemented",
         "operating_effectiveness": "Effective", "evidence_quality": "Verified"}
    r = control_effectiveness.control_credit(c)
    assert r["credit"] == pytest.approx(1.0)


def test_control_credit_none():
    c = {"design_effectiveness": 100, "implementation_status": "Not Implemented",
         "operating_effectiveness": "Not Tested", "evidence_quality": "None"}
    r = control_effectiveness.control_credit(c)
    assert r["credit"] == 0.0


def test_residual_reduces_risk():
    controls = [{"control_type": "Preventive", "design_effectiveness": 90,
                 "implementation_status": "Implemented",
                 "operating_effectiveness": "Effective", "evidence_quality": "Verified"}]
    r = residual_risk.residual(4, 5, controls)
    assert r["residual"]["score"] < r["inherent"]["score"]


def test_residual_no_controls_equals_inherent():
    r = residual_risk.residual(4, 4, [])
    assert r["residual"]["score"] == 16


# ---- probability helpers ----
def test_level_from_probability():
    assert probability.level_from_probability(0.05)["level"] == 1
    assert probability.level_from_probability(0.95)["level"] == 5


def test_aro_from_probability():
    r = probability.aro_from_probability(0.5)
    assert r["aro"] == pytest.approx(-math.log(0.5), rel=1e-6)