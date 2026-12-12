"""Pipeline orchestration.

Given a cleaned unified schema (Stage 1 output), runs Stages 2-5 and assembles
the full state used by the frontend and export engine:

    state = {
      "schema": ...,            # Stage 1 cleaned data
      "clean": {...},           # Stage 1 cleaning metadata
      "risk": {...},            # Stage 2 risk/probability/budget engine
      "compliance": {...},      # Stage 3 compliance mappings
      "policy": {...},          # Stage 4 policy pack
      "access": {...},          # Stage 5 access tests/incident/quiz
    }
"""
from __future__ import annotations

from . import risk as risk_stage
from . import compliance as compliance_stage
from . import policy as policy_stage
from . import access as access_stage


def run_downstream_stages(schema: dict, clean_meta: dict | None = None) -> dict:
    """Run Stages 2-5 over a cleaned schema and return the assembled state."""
    budget = schema.get("budget", {}).get("total_egp", 30000)
    risk_result = risk_stage.analyze(schema, budget)
    compliance_result = compliance_stage.build_mappings(schema, risk_result)
    policy_pack = policy_stage.generate(schema, risk_result, compliance_result)
    access_result = access_stage.build(schema)
    return {
        "schema": schema,
        "clean": clean_meta or {},
        "risk": risk_result,
        "compliance": compliance_result,
        "policy": policy_pack,
        "access": access_result,
    }


def build_full_state(clean_result: dict) -> dict:
    """Build the full state from a Stage-1 ``clean_files`` result."""
    schema = clean_result["schema"]
    clean_meta = {
        "provider": clean_result.get("provider"),
        "problems": clean_result.get("problems", []),
        "warnings": clean_result.get("warnings", []),
        "log": clean_result.get("log", []),
    }
    return run_downstream_stages(schema, clean_meta)