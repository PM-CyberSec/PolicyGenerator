"""End-to-end tests for the pipeline (stages 1-5) and exports."""
import json
from pathlib import Path

import pytest

from backend.ai.cleaner import clean_files
from backend.pipeline import service as pipeline_service
from backend.pipeline import exports as export_engine
from backend.pipeline import access as access_stage
from backend.ai import schema as schema_mod

SAMPLES = Path(__file__).resolve().parent.parent / "data" / "samples"


def _load(name):
    return (SAMPLES / name).read_bytes()


def _clean(name):
    return clean_files([(name, _load(name))])


# ---- Stage 1: cleaning ----
def test_clean_nilecart():
    res = _clean("nilecart_ecommerce.json")
    s = res["schema"]
    assert s["organization"]["name"] == "NileCart E-Commerce"
    assert len(s["assets"]) == 7
    assert len(s["risks"]) == 5
    assert len(s["roles"]) == 4
    assert len(s["data_flows"]) == 3
    assert res["problems"] == []
    # risk ids are R-xxx, not asset ids
    assert s["risks"][0]["id"].startswith("R-")
    assert s["risks"][0]["title"] == "Payment card data breach"


def test_clean_nilecare_messy_csv():
    res = _clean("nilecare_clinics.csv")
    s = res["schema"]
    assert s["organization"]["name"] == "Nilecare Clinics"
    assert len(s["assets"]) == 10
    assert len(s["risks"]) == 10
    assert res["problems"] == []
    # messy values normalised: "db" -> Database, "confidencial" -> Confidential, "it" -> IT
    a0 = s["assets"][0]
    assert a0["type"] == "Database"
    assert a0["classification"] == "Confidential"
    assert a0["department"] == "IT"
    # each risk links to an asset
    assert all(r["asset_id"] for r in s["risks"])
    # risk title comes from the threat column
    assert s["risks"][0]["title"] == "unauthorised access to medical records"


def test_schema_validation_ok():
    for name in ("nilecart_ecommerce.json", "nilecare_clinics.csv"):
        res = _clean(name)
        assert schema_mod.validate_schema(res["schema"]) == []


def test_role_normalization():
    """role_name -> name, auto id, access_level+resources -> description."""
    raw = json.dumps({
        "organization": {"name": "Role Org", "budget_egp": 30000},
        "assets": [{"asset_id": "A-001", "name": "DB", "type": "Database",
                    "confidentiality": "High", "integrity": "High", "availability": "High",
                    "value_egp": 100000}],
        "roles": [
            {"role_name": "Administrator", "access_level": "Full", "resources": "all systems"},
            {"role_name": "Auditor", "access_level": "Read-only", "resources": "logs"},
        ],
    }).encode()
    res = clean_files([("roles.json", raw)])
    roles = res["schema"]["roles"]
    assert len(roles) == 2
    assert roles[0]["id"] == "ROLE-001"
    assert roles[0]["name"] == "Administrator"
    assert "Access level: Full" in roles[0]["description"]
    assert "all systems" in roles[0]["description"]
    assert roles[1]["id"] == "ROLE-002"
    # all role fields populated (no blank rows)
    for r in roles:
        assert r["id"] and r["name"] and r["description"]


def test_cia_derives_classification_and_criticality():
    """CIA triad (no explicit classification/criticality) is derived."""
    raw = json.dumps({
        "organization": {"name": "CIA Org", "budget_egp": 30000},
        "assets": [
            {"asset_id": "A-001", "name": "Vault", "type": "Database",
             "confidentiality": "High", "integrity": "High", "availability": "Medium",
             "value_egp": 500000},
            {"asset_id": "A-002", "name": "Site", "type": "Application",
             "confidentiality": "Low", "integrity": "Medium", "availability": "High",
             "value_egp": 100000},
        ],
    }).encode()
    res = clean_files([("cia.json", raw)])
    assets = res["schema"]["assets"]
    assert assets[0]["classification"] == "Confidential"
    assert assets[0]["criticality"] == "High"
    assert assets[1]["classification"] == "Public"
    assert assets[1]["criticality"] == "High"  # max CIA (availability)
    # no blank classification/criticality columns
    for a in assets:
        assert a["classification"]
        assert a["criticality"]


def test_monte_carlo_p90_populated():
    """MC P90 is populated for every risk that has a valid SLE and ARO."""
    for name in ("nilecart_ecommerce.json", "nilecare_clinics.csv"):
        state = pipeline_service.build_full_state(_clean(name))
        for r in state["risk"]["risks"]:
            mc = (r.get("probability") or {}).get("monte_carlo")
            assert mc is not None, f"{name}: {r['id']} has no monte_carlo"
            assert "ale_p90" in mc and mc["ale_p90"] >= 0
            assert mc.get("method") == "sle_aro"


def test_monte_carlo_reproducible():
    state = pipeline_service.build_full_state(_clean("nilecart_ecommerce.json"))
    r = state["risk"]["risks"][0]
    p90_a = r["probability"]["monte_carlo"]["ale_p90"]
    # recompute deterministically via the same seed
    from backend.risk_engine import monte_carlo
    again = monte_carlo.from_sle_aro(
        r["probability"]["monte_carlo"]["sle"],
        r["probability"]["monte_carlo"]["aro"],
        iterations=1000, seed_key=str(r["id"]))
    assert again["ale_p90"] == p90_a


# ---- Stage 2: risk engine ----
def test_stage2_numbers():
    res = _clean("nilecart_ecommerce.json")
    state = pipeline_service.build_full_state(res)
    risk = state["risk"]
    assert risk["summary"]["risk_count"] == 5
    assert 0 < risk["summary"]["risk_reduction_percent"] <= 100
    sel = risk["control_selection"]
    assert sel["total_cost"] <= sel["budget"]  # within budget
    assert sel["chosen_count"] >= 1


def test_budget_enforced():
    res = _clean("nilecart_ecommerce.json")
    state = pipeline_service.build_full_state(res)
    state2 = pipeline_service.run_downstream_stages(
        {**state["schema"], "budget": {"total_egp": 10000, "currency": "EGP"}})
    assert state2["risk"]["control_selection"]["total_cost"] <= 10000


def test_switching_org_changes_numbers():
    a = pipeline_service.build_full_state(_clean("nilecart_ecommerce.json"))
    b = pipeline_service.build_full_state(_clean("nilecare_clinics.csv"))
    assert a["risk"]["summary"]["total_annual_loss_expectancy"] != \
           b["risk"]["summary"]["total_annual_loss_expectancy"]
    assert [d["title"] for d in a["policy"]["documents"]] != \
           [d["title"] for d in b["policy"]["documents"]]


# ---- Stage 3: compliance ----
def test_compliance_at_least_six_mappings():
    state = pipeline_service.build_full_state(_clean("nilecart_ecommerce.json"))
    comp = state["compliance"]
    assert comp["total_mappings"] >= 6
    # all three frameworks present
    assert set(comp["grouped"].keys()) == {"iso-27001", "nist-csf", "eg-pdpl"}
    for m in comp["all_mappings"]:
        assert m["framework"] in ("iso-27001", "nist-csf", "eg-pdpl")
        assert m["requirement"] and m["control_id"] and m["evidence"]


def test_no_unwanted_frameworks():
    state = pipeline_service.build_full_state(_clean("nilecare_clinics.csv"))
    fw = set(state["compliance"]["grouped"].keys())
    assert "eu-ai-act" not in fw
    assert "iso-42001" not in fw
    assert "nist-ai-rmf" not in fw
    assert "nis2" not in fw


# ---- Stage 4: policy pack ----
def test_policy_pack_structure():
    state = pipeline_service.build_full_state(_clean("nilecart_ecommerce.json"))
    docs = state["policy"]["documents"]
    assert len(docs) == 4
    assert docs[0]["type"] == "High-Level Information Security Policy"
    assert sum(1 for d in docs if d["type"] == "Supporting Policy") == 2
    assert docs[3]["type"] == "Operational Procedure"
    for d in docs:
        for key in ("owner", "scope", "policy_statements", "related_risks",
                    "related_controls", "references", "kpis", "review_status"):
            assert key in d, f"missing {key} in {d['id']}"
        assert d["review_status"] == "Draft"
        assert len(d["policy_statements"]) >= 1
        assert len(d["references"]) >= 1


# ---- Stage 5: access / incident / quiz ----
def test_access_tests_all_pass():
    state = pipeline_service.build_full_state(_clean("nilecart_ecommerce.json"))
    acc = state["access"]
    assert acc["tests_total"] == 6
    assert acc["tests_passed"] == 6


def test_access_matrix_shape():
    m = access_stage.default_matrix()
    assert len(m) == 4  # roles
    for role, res in m.items():
        assert len(res) == 5  # resources


def test_access_test_fails_when_rule_broken():
    m = access_stage.default_matrix()
    # break Rule 1: give Auditor write access
    m["Auditor"]["Customer Data"]["write"] = True
    tests = access_stage.run_tests(m)
    t2 = next(t for t in tests if t["id"] == "T-2")
    assert t2["passed"] is False


def test_quiz_grading():
    r = access_stage.grade_quiz({"1": 1, "2": 3, "3": 1, "4": 1, "5": 2})
    assert r["score"] == 5 and r["total"] == 5 and r["passed"] is True
    r2 = access_stage.grade_quiz({"1": 0})
    assert r2["score"] == 0 and r2["passed"] is False


# ---- Exports ----
@pytest.mark.parametrize("kind,fmt", [
    ("policy_pack", "docx"), ("policy_pack", "pdf"), ("policy_pack", "json"),
    ("risk_register", "xlsx"), ("risk_register", "json"),
    ("final_report", "docx"), ("final_report", "pdf"), ("final_report", "json"),
])
def test_export(kind, fmt):
    state = pipeline_service.build_full_state(_clean("nilecart_ecommerce.json"))
    data, media, ext = export_engine.export(kind, fmt, state)
    assert isinstance(data, (bytes, bytearray)) and len(data) > 0
    assert ext == fmt
    assert media


def test_export_rejects_unknown():
    state = pipeline_service.build_full_state(_clean("nilecart_ecommerce.json"))
    with pytest.raises(ValueError):
        export_engine.export("policy_pack", "rtf", state)