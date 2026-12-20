"""The unified JSON schema produced by Stage 1 (AI cleaning).

Every organization, regardless of input format, is normalised into ONE schema:

    {
      "organization": { name, sector, description, country, size, budget_egp },
      "assets":       [ { id, name, type, owner, department, classification,
                          value_egp, cia_c, cia_i, cia_a, criticality } ],
      "data_flows":   [ { id, name, source, destination, data_elements, protocol } ],
      "roles":        [ { id, name, description } ],
      "risks":        [ { id, title, asset_id, threat, vulnerability,
                          likelihood, impact, exposure_factor, aro,
                          lef: [min, likely, max], lm: [min, likely, max],
                          existing_controls: [...] } ],
      "budget":       { total_egp, currency }
    }

This module holds the schema definition, canonical field aliases, and the
normalisation helpers used by both the deterministic cleaner and the LLM path.
"""
from __future__ import annotations

import math
import re

# Canonical field aliases -> unified field name (case-insensitive, punctuation-insensitive).
# NOTE: aliases are intentionally conservative. "title" and "asset_id" are NOT
# collapsed to "name"/"id" because their meaning depends on the entity kind
# (a risk's "title" and "asset_id" differ from an asset's "name" and "id").
# Each cleaner resolves entity-specific candidates explicitly.
FIELD_ALIASES = {
    # organization
    "organization": "organization", "organisation": "organization", "org": "organization",
    "company": "organization", "company_name": "organization", "org_name": "organization",
    "sector": "sector", "industry": "sector", "business": "sector",
    "description": "description", "about": "description", "summary": "description",
    "country": "country", "region": "country",
    "size": "size", "employees": "size", "headcount": "size", "staff": "size",
    "budget": "budget_egp", "budget_egp": "budget_egp", "control_budget": "budget_egp",
    "total_egp": "total_egp",
    # asset
    "id": "id", "asset_id": "asset_id", "assetid": "asset_id", "code": "asset_id",
    "name": "name", "asset_name": "name", "assetname": "name",
    "title": "title", "asset_title": "title",
    "type": "type", "asset_type": "type", "category": "type", "kind": "type",
    "owner": "owner", "asset_owner": "owner", "owner_name": "owner", "custodian": "owner",
    "department": "department", "dept": "department", "business_unit": "department",
    "classification": "classification", "data_classification": "classification",
    "sensitivity": "classification",
    "confidentiality": "confidentiality",  # may be a CIA rating or a data label
    "value": "value_egp", "asset_value": "value_egp", "value_egp": "value_egp",
    "cost": "value_egp", "replacement_cost": "value_egp",
    "cia_c": "cia_c", "confidentiality_cia": "cia_c",
    "cia_i": "cia_i", "integrity_cia": "cia_i", "integrity": "cia_i",
    "cia_a": "cia_a", "availability_cia": "cia_a", "availability": "cia_a",
    "criticality": "criticality", "critical": "criticality", "priority": "criticality",
    # data flow
    "source": "source", "from": "source", "origin": "source",
    "destination": "destination", "target": "destination", "to": "destination",
    "data_elements": "data_elements", "fields": "data_elements",
    "protocol": "protocol", "channel": "protocol", "method": "protocol",
    # role
    "role": "role", "role_name": "role_name", "job_title": "job_title", "position": "position",
    "role_id": "role_id", "access_level": "access_level", "access": "access_level",
    "resources": "resources", "resource": "resources",
    # risk
    "risk_id": "risk_id", "risk_title": "title", "risk_name": "title",
    "threat": "threat", "threat_source": "threat",
    "vulnerability": "vulnerability", "vuln": "vulnerability", "weakness": "vulnerability",
    "likelihood": "likelihood", "probability": "likelihood", "freq": "likelihood",
    "impact": "impact", "severity": "impact", "consequence": "impact",
    "exposure_factor": "exposure_factor", "ef": "exposure_factor",
    "aro": "aro", "annual_rate": "aro", "annual_rate_of_occurrence": "aro",
    "lef": "lef", "frequency": "lef",
    "lm": "lm", "magnitude": "lm", "loss_magnitude": "lm",
    "controls": "existing_controls", "existing_controls": "existing_controls",
    "current_controls": "existing_controls", "safeguards": "existing_controls",
}

# Known canonical labels for controlled vocabularies.
CLASSIFICATION_LABELS = ["Public", "Internal", "Confidential", "Secret", "Restricted"]
CRITICALITY_LABELS = ["Low", "Medium", "High", "Critical"]
CIA_LABELS = ["Low", "Medium", "High"]
ASSET_TYPES = [
    "Server", "Database", "Application", "Endpoint", "Network Device",
    "Cloud Service", "People", "Data", "Physical", "Other",
]
DEPARTMENTS = [
    "IT", "HR", "Finance", "Operations", "Sales", "Marketing", "Legal",
    "Compliance", "Security", "Customer Service", "Executive", "Other",
]

# Explicit abbreviation aliases for controlled vocabularies.
ASSET_TYPE_ALIASES = {
    "db": "Database", "database": "Database", "sql": "Database",
    "app": "Application", "application": "Application", "software": "Application",
    "srv": "Server", "server": "Server", "physical server": "Server",
    "vm": "Cloud Service", "workstation": "Endpoint", "laptop": "Endpoint",
    "desktop": "Endpoint", "pc": "Endpoint", "endpoint": "Endpoint",
    "router": "Network Device", "switch": "Network Device", "firewall": "Network Device",
    "cloud": "Cloud Service", "saas": "Cloud Service",
    "data": "Data", "information": "Data", "document": "Data",
    "physical": "Physical", "hardware": "Physical",
    "people": "People", "employee": "People", "staff": "People",
}
DEPARTMENT_ALIASES = {
    "it": "IT", "i.t": "IT", "information technology": "IT", "infosec": "Security",
    "hr": "HR", "human resources": "HR",
    "finance": "Finance", "financial": "Finance", "accounting": "Finance", "accounts": "Finance",
    "operations": "Operations", "ops": "Operations", "operational": "Operations",
    "sales": "Sales", "marketing": "Marketing",
    "legal": "Legal", "compliance": "Compliance", "security": "Security",
    "customer service": "Customer Service", "support": "Customer Service",
    "executive": "Executive", "management": "Executive",
}


def canonical_field(name) -> str:
    """Map an arbitrary field name to its canonical schema key."""
    key = re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")
    return FIELD_ALIASES.get(key, key)


def _as_str(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value if v is not None)
    return str(value).strip()


def _to_float(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        percent = False
    else:
        s = str(value).replace(",", "").replace("EGP", "").replace("$", "").strip()
        percent = s.endswith("%")
        if percent:
            s = s[:-1].strip()
        try:
            number = float(s)
        except ValueError:
            return None
    if not math.isfinite(number):
        return None
    # Reject NaN/Infinity so bad LLM or editor input can never reach math/JSON.
    return number / 100.0 if percent else number


def _to_level(value, default=3):
    """Coerce a qualitative level to an int 1-5 (accepts words or numbers)."""
    if value is None or value == "":
        return default
    if isinstance(value, (int, float)):
        return max(1, min(5, int(round(value))))
    s = str(value).strip().lower()
    words = {
        "rare": 1, "very low": 1, "minimal": 1,
        "unlikely": 2, "low": 2, "minor": 2,
        "possible": 3, "moderate": 3, "medium": 3,
        "likely": 4, "high": 4, "major": 4,
        "almost certain": 5, "certain": 5, "severe": 5, "critical": 5, "very high": 5,
    }
    if s in words:
        return words[s]
    m = re.search(r"\d+", s)
    if m:
        return max(1, min(5, int(m.group())))
    return default


def _to_triple(value, default=(1.0, 5.0, 10.0)):
    """Coerce a value to a (min, likely, max) triple of floats."""
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        nums = [_to_float(v) for v in value[:3]]
        if all(n is not None for n in nums):
            lo, mode, hi = nums
            if lo <= mode <= hi:
                return [lo, mode, hi]
            return [min(nums), sorted(nums)[1], max(nums)]
    if isinstance(value, (list, tuple)) and len(value) == 2:
        nums = [_to_float(v) for v in value]
        if all(n is not None for n in nums):
            lo, hi = nums
            return [lo, (lo + hi) / 2, hi]
    return list(default)


def normalize_label(value, labels, aliases=None):
    """Match a value to a canonical label.

    Order: explicit alias table -> exact / substring -> fuzzy (typos such as
    "confidencial" -> "Confidential").
    """
    s = _as_str(value).lower()
    if not s:
        return None
    if aliases and s in aliases:
        return aliases[s]
    for label in labels:
        if s == label.lower() or s in label.lower() or label.lower() in s:
            return label
    import difflib
    close = difflib.get_close_matches(s, [l.lower() for l in labels], n=1, cutoff=0.75)
    if close:
        return next(l for l in labels if l.lower() == close[0])
    return None


def empty_schema(org_name: str = "Organization") -> dict:
    return {
        "organization": {
            "name": org_name,
            "sector": "",
            "description": "",
            "country": "Egypt",
            "size": "",
            "budget_egp": 30000,
        },
        "assets": [],
        "data_flows": [],
        "roles": [],
        "risks": [],
        "budget": {"total_egp": 30000, "currency": "EGP"},
    }


def validate_schema(data: dict) -> list[str]:
    """Return a list of human-readable problems with a cleaned schema."""
    problems = []
    org = data.get("organization") or {}
    if not org.get("name"):
        problems.append("Organization name is missing")
    if not data.get("assets"):
        problems.append("No assets found")
    if not data.get("risks"):
        problems.append("No risks found")
    for i, a in enumerate(data.get("assets", []), start=1):
        if not a.get("name"):
            problems.append(f"Asset #{i} is missing a name")
    for i, r in enumerate(data.get("risks", []), start=1):
        if not r.get("title"):
            problems.append(f"Risk #{i} is missing a title")
        if r.get("likelihood") is None or r.get("impact") is None:
            problems.append(f"Risk #{i} ('{r.get('title', '?')}') is missing likelihood/impact")
    return problems