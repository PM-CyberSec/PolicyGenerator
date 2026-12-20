"""Tests for scenario intake, schema normalisation, API guards and exports."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import config, database as db, main, seed
from backend.ai import schema as schema_mod
from backend.ai.cleaner import normalize_schema
from backend.ai.scenario import intuit_scenario, scenario_examples
from backend.pipeline import access as access_stage
from backend.risk_engine import financial

SAMPLES = Path(__file__).resolve().parent.parent / "data" / "samples"


class _FakeLLM:
    name = "fake"
    model = "fake-1"
    supports_llm = True

    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def generate(self, system, user, *, json_mode=False):
        self.calls.append((system, user, json_mode))
        return json.dumps(self.payload)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """API client with an isolated SQLite DB and offline AI providers."""
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "AI_PROVIDER", "local")
    monkeypatch.setattr(config, "AI_SCENARIO_PROVIDER", "local")
    with TestClient(main.app) as c:
        yield c


# ---- Scenario heuristic engine ----
def test_scenario_heuristic_healthcare():
    scenario = (
        "A 120-bed private hospital in Cairo called NileCare with 250 staff. "
        "It runs an EHR system, a radiology PACS server, a patient portal, "
        "clinic Wi-Fi, staff laptops and M365 email. Security budget is 45,000 EGP."
    )
    res = intuit_scenario(scenario, allow_llm=False)
    assert res["source"] == "heuristic"
    assert res["provider"] == "local"
    schema = res["schema"]
    assert schema["organization"]["sector"] == "Healthcare"
    assert schema["organization"]["budget_egp"] == 45000
    assert schema["budget"]["total_egp"] == 45000
    names = " ".join(a["name"] for a in schema["assets"]).lower()
    assert "health records" in names
    assert "imaging" in names or "pacs" in names
    assert len(schema["assets"]) >= 4
    assert len(schema["risks"]) == len(schema["assets"])
    asset_ids = {a["id"] for a in schema["assets"]}
    assert all(r["asset_id"] in asset_ids for r in schema["risks"])
    assert res["problems"] == []
    assert 0 <= res["confidence"] <= 1
    assert res["assumptions"]
    # AI must only propose inputs, never compute deterministic risk scores.
    for risk in schema["risks"]:
        assert "score" not in risk
        assert "inherent" not in risk


def test_scenario_heuristic_generic_fallback():
    res = intuit_scenario(
        "A small local charity office with 8 volunteers, laptops, email and a website. "
        "Our control budget is 12,000 EGP.",
        org_hint="Helping Hands",
        allow_llm=False,
    )
    schema = res["schema"]
    assert schema["organization"]["name"] == "Helping Hands"
    assert schema["budget"]["total_egp"] == 12000
    assert len(schema["assets"]) >= 3
    assert schema["data_flows"]
    assert schema["roles"]
    assert res["problems"] == []


def test_scenario_examples_all_valid():
    examples = scenario_examples()
    assert len(examples) >= 4
    for example in examples:
        assert example["title"] and example["text"]
        res = intuit_scenario(example["text"], allow_llm=False)
        assert res["problems"] == [], example["title"]
        assert len(res["schema"]["assets"]) >= 3
        assert len(res["schema"]["risks"]) >= 3


def test_scenario_llm_path_normalizes_and_merges():
    fake = _FakeLLM({
        "organization": {"name": "", "budget_egp": 30000},
        "assets": [{
            "id": "A-001", "name": "Custom Patient CRM", "type": "software",
            "classification": "confidencial", "value_egp": "250,000 EGP",
            "criticality": "high",
        }],
        "risks": [{
            "id": "R-001", "title": "CRM data leak", "asset_id": "A-001",
            "likelihood": "5", "impact": "Major",
            "exposure_factor": "40%", "aro": "1.2",
            "existing_controls": "MFA, WAF",
        }],
        "data_flows": [],
        "roles": [],
        "budget": {"total_egp": "30000", "currency": "USD"},
    })
    res = intuit_scenario(
        "A clinic in Cairo with 40 staff uses patient records and an EHR.",
        org_hint="Fake Clinic",
        provider=fake,
    )
    assert res["source"] == "llm"
    assert res["provider"] == "fake"
    assert fake.calls and fake.calls[0][2] is True  # json_mode requested
    schema = res["schema"]
    assert schema["organization"]["name"] == "Fake Clinic"
    assert schema["organization"]["sector"] == "Healthcare"
    assert schema["budget"]["currency"] == "EGP"
    asset = schema["assets"][0]
    assert asset["type"] == "Application"
    assert asset["classification"] == "Confidential"
    assert asset["value_egp"] == 250000
    # Heuristic assets / flows / roles filled in where the LLM omitted them.
    assert len(schema["assets"]) >= 2
    assert schema["data_flows"]
    assert schema["roles"]
    risk = schema["risks"][0]
    assert risk["likelihood"] == 5
    assert risk["exposure_factor"] == pytest.approx(0.4)
    assert risk["existing_controls"] == ["MFA", "WAF"]
    assert res["problems"] == []
    # Scores are still not computed by the LLM/scenario layer.
    assert "inherent" not in risk and "score" not in risk


def test_llm_scenario_failure_falls_back_to_heuristic():
    class _BrokenLLM:
        name = "broken"
        model = "none"
        supports_llm = True

        def generate(self, *args, **kwargs):
            raise RuntimeError("network down")

    res = intuit_scenario(
        "An online store in Egypt with payment gateway and customer database.",
        provider=_BrokenLLM(),
    )
    assert res["source"] == "heuristic"
    assert res["schema"]["assets"]
    assert any("LLM" in w for w in res["warnings"])
    assert res["problems"] == []


# ---- Deterministic normalisation of messy LLM-style input ----
def test_normalize_schema_messy_llm_payload():
    messy = {
        "organization": {
            "name": "Messy Org",
            "sector": "healthcare",
            "budget_egp": "45,000 EGP",
        },
        "assets": [
            {"id": "A-001", "name": "Patient DB", "type": "db",
             "classification": "confidencial", "value_egp": "100,000",
             "criticality": "high"},
            {"id": "A-001", "name": "Portal", "type": "app",
             "confidentiality": "High", "value_egp": -50},
        ],
        "risks": [
            {"id": "R-001", "title": "Breach", "asset_name": "Patient DB",
             "likelihood": "Likely", "impact": "Major", "exposure_factor": "40%",
             "aro": "-2", "existing_controls": "MFA, WAF"},
            {"id": "R-001", "title": "Portal compromise", "asset_id": "A-001",
             "likelihood": 99, "impact": -3, "exposure_factor": 40,
             "existing_controls": ["EDR", "backup"]},
        ],
        "roles": [{"role_name": "Administrator", "access_level": "Full",
                   "resources": "all systems"}],
        "data_flows": [{"source": "Portal", "destination": "Patient DB",
                        "data_elements": "records; prescriptions",
                        "protocol": "HTTPS"}],
    }
    normalized = normalize_schema(messy)
    assert schema_mod.validate_schema(normalized) == []
    org = normalized["organization"]
    assert org["name"] == "Messy Org"
    assert org["budget_egp"] == 45000
    assert normalized["budget"]["total_egp"] == 45000
    ids = [a["id"] for a in normalized["assets"]]
    assert len(ids) == len(set(ids))
    assert normalized["assets"][0]["type"] == "Database"
    assert normalized["assets"][0]["classification"] == "Confidential"
    assert normalized["assets"][1]["value_egp"] == 0
    risk_ids = [r["id"] for r in normalized["risks"]]
    assert len(risk_ids) == len(set(risk_ids))
    r1, r2 = normalized["risks"]
    assert r1["likelihood"] == 4 and r1["impact"] == 4
    assert r1["exposure_factor"] == pytest.approx(0.4)
    assert r1["aro"] == 0
    assert r1["existing_controls"] == ["MFA", "WAF"]
    assert r1["asset_id"] in ids
    assert r2["likelihood"] == 5 and r2["impact"] == 1
    assert r2["exposure_factor"] == pytest.approx(0.4)
    assert r2["existing_controls"] == ["EDR", "backup"]
    assert normalized["roles"][0]["name"] == "Administrator"
    assert normalized["data_flows"][0]["data_elements"] == ["records", "prescriptions"]


def test_normalize_rejects_nonfinite_numbers():
    data = {
        "organization": {"name": "Inf Org", "budget_egp": "Infinity"},
        "budget": {"total_egp": "NaN"},
        "assets": [{"name": "DB", "value_egp": "inf"}],
    }
    normalized = normalize_schema(data)
    assert normalized["budget"]["total_egp"] == 30000
    assert normalized["organization"]["budget_egp"] == 30000
    assert normalized["assets"][0]["value_egp"] == 0


# ---- API tests (isolated DB + offline providers) ----
def test_scenario_api_validation_and_apply(client):
    short = client.post("/api/scenario", json={"scenario": "too short"})
    assert short.status_code == 400
    too_long = client.post("/api/scenario", json={"scenario": "x" * (config.SCENARIO_MAX_CHARS + 1)})
    assert too_long.status_code == 413
    over_budget = client.post("/api/scenario", json={
        "scenario": "An online store in Cairo with payment gateway and customer data.",
        "budget_egp": config.MAX_BUDGET_EGP + 1,
    })
    assert over_budget.status_code == 400

    resp = client.post("/api/scenario", json={
        "scenario": "An online store in Cairo called NileShop with 30 staff. "
                    "It runs a web storefront, payment gateway, customer orders database and email.",
        "org_hint": "NileShop",
        "budget_egp": 25000,
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "heuristic"
    assert body["applied"] is False
    assert body["schema"]["organization"]["name"] == "NileShop"
    assert body["schema"]["budget"]["total_egp"] == 25000
    assert body["problems"] == []

    applied = client.post("/api/scenario/apply", json={
        "schema": body["schema"],
        "scenario": body["scenario"],
        "provider": body["provider"],
        "source": body["source"],
        "assumptions": body["assumptions"],
        "warnings": body["warnings"],
    })
    assert applied.status_code == 200, applied.text
    state = client.get("/api/state").json()
    assert state["schema_reviewed"] is False
    assert state["clean"]["source"] == "heuristic"
    assert "risk" not in state and "policy" not in state

    bad = client.post("/api/scenario/apply", json={"schema": {"organization": {}}})
    assert bad.status_code == 400

    assert client.post("/api/schema/approve").status_code == 200
    analyze = client.post("/api/analyze")
    assert analyze.status_code == 200, analyze.text
    state = client.get("/api/state").json()
    assert state["risk"]["summary"]["risk_count"] >= 1
    assert state["compliance"]["total_mappings"] >= 6
    assert state["policy"]["document_count"] == 4
    assert state["access"]["tests_total"] == 6


def test_schema_editor_refreshes_problems(client):
    raw = (SAMPLES / "nilecart_ecommerce.json").read_bytes()
    up = client.post("/api/upload", files={"files": ("nilecart_ecommerce.json", raw, "application/json")})
    assert up.status_code == 200, up.text
    state = client.get("/api/state").json()
    schema = state["schema"]
    schema["risks"] = []
    put = client.put("/api/schema", json={"schema": schema, "reviewed": False})
    assert put.status_code == 200, put.text
    assert "No risks found" in put.json()["problems"]
    refreshed = client.get("/api/state").json()
    assert "No risks found" in refreshed["clean"]["problems"]

    # Budgets above the API cap are rejected instead of reaching the optimiser.
    schema["budget"] = {"total_egp": config.MAX_BUDGET_EGP + 1, "currency": "EGP"}
    schema["organization"]["budget_egp"] = config.MAX_BUDGET_EGP + 1
    rejected = client.put("/api/schema", json={"schema": schema, "reviewed": False})
    assert rejected.status_code == 400


def test_access_quiz_budget_and_export_guards(client):
    seed.reset_and_seed()

    # Quiz with malformed answer values must not crash.
    bad_answers = client.post("/api/quiz/submit", json={"answers": {"1": ["bad"], "2": None}})
    assert bad_answers.status_code == 200
    assert bad_answers.json()["passed"] is False
    wrong_type = client.post("/api/quiz/submit", json={"answers": []})
    assert wrong_type.status_code == 400

    # Invalid access matrix shapes are rejected; broken rules fail tests.
    assert client.put("/api/access/matrix", json={"matrix": {"Admin": []}}).status_code == 400
    matrix = access_stage.default_matrix()
    matrix["Auditor"]["Customer Data"]["write"] = True
    updated = client.put("/api/access/matrix", json={"matrix": matrix})
    assert updated.status_code == 200
    data = updated.json()
    assert data["tests_passed"] == 5
    assert next(t for t in data["tests"] if t["id"] == "T-2")["passed"] is False

    # Budget validation (negative, non-finite, oversized).
    for bad_budget in (-1, "nan", "Infinity", config.MAX_BUDGET_EGP + 1):
        res = client.post("/api/budget", json={"budget_egp": bad_budget})
        assert res.status_code == 400, bad_budget

    # Export filename is sanitised even for hostile organization names.
    state = client.get("/api/state").json()
    schema = state["schema"]
    schema["organization"]["name"] = 'Evil\r\nX-Injected: 1 / Org'
    saved = client.put("/api/schema", json={"schema": schema, "reviewed": False})
    assert saved.status_code == 200, saved.text
    assert client.post("/api/schema/approve").status_code == 200
    assert client.post("/api/analyze").status_code == 200
    export = client.get("/api/export/final_report/json")
    assert export.status_code == 200
    cd = export.headers.get("content-disposition", "")
    assert "X-Injected" not in export.headers
    assert "\r" not in cd and "\n" not in cd
    assert cd.startswith("attachment; filename=")


def test_large_budget_knapsack_guard():
    candidates = [
        {"id": "C-1", "name": "MFA", "cost": 12000, "value": 8},
        {"id": "C-2", "name": "EDR", "cost": 18000, "value": 10},
        {"id": "C-3", "name": "Backup", "cost": 9000, "value": 6},
    ]
    result = financial.optimize_control_selection(candidates, config.MAX_BUDGET_EGP)
    assert result["total_cost"] <= config.MAX_BUDGET_EGP
    assert result["chosen_count"] == 3
    assert result["remaining_budget"] >= 0

    zero = financial.optimize_control_selection(candidates, 0)
    assert zero["chosen"] == [] and zero["total_cost"] == 0
