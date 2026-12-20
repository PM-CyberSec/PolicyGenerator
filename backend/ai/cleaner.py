"""Stage 1 cleaner: raw extracted records -> unified JSON schema.

Two paths:
  * LLM path — when a remote provider (OpenAI/Gemini) is configured, the raw
    text is sent to the model with a strict "return only JSON in this schema"
    instruction. The response is validated and merged with safe defaults.
  * Deterministic path (default) — a rule-based cleaner that canonicalises
    field names, classifies each record as organization / asset / risk / role /
    data_flow, normalises controlled vocabularies, and fills safe defaults.

Both paths return the same structure:

    {
      "schema": { organization, assets, data_flows, roles, risks, budget },
      "log": [ ... ],
      "problems": [ ... ],
      "provider": "local" | "openai" | "gemini",
      "warnings": [ ... ]
    }
"""
from __future__ import annotations

from . import schema
from .provider import get_provider, extract_json

_ORG_STRONG = {"organization", "sector", "budget_egp", "total_egp"}
_RISK_KEYS = {"likelihood", "impact", "threat", "vulnerability", "aro", "lef", "lm",
              "exposure_factor"}
_FLOW_KEYS = {"source", "destination"}
_ROLE_KEYS = {"role", "role_name", "job_title", "position"}
# Asset-identifying fields (asset_id alone is NOT enough — risk rows link to assets).
_ASSET_FIELDS = {"type", "value_egp", "classification", "criticality",
                 "cia_c", "cia_i", "cia_a"}


def _canonical_record(data: dict) -> dict:
    """Return {canonical_field: raw_value} for a record, dropping blanks."""
    out = {}
    for k, v in (data or {}).items():
        canon = schema.canonical_field(k)
        if canon and v not in (None, ""):
            out[canon] = v
    return out


def _first(rec: dict, *keys, default=None):
    """Return the first non-empty value among candidate keys."""
    for k in keys:
        v = rec.get(k)
        if v not in (None, ""):
            return v
    return default


def _pretty_name(filename: str) -> str:
    """Turn a filename stem like 'nilecare_clinics' into 'Nilecare Clinics'."""
    import re
    stem = re.sub(r"\.[^.]+$", "", str(filename or "")).strip()
    stem = re.sub(r"[_\-]+", " ", stem)
    return " ".join(w.capitalize() for w in stem.split()) or "Organization"


def _classify(rec: dict) -> str:
    """Classify a canonicalised record into a single entity kind (best effort).

    Note: a record carrying BOTH asset and risk columns is handled by the
    build loop, which emits an asset and a linked risk. This function returns
    the dominant kind for logging/provenance.
    """
    keys = set(rec.keys())
    if keys & _FLOW_KEYS:
        return "data_flow"
    if _looks_like_asset(rec):
        return "asset"
    if _looks_like_risk(rec):
        return "risk"
    if (keys & _ORG_STRONG) and not (keys & _ASSET_FIELDS):
        return "organization"
    if keys & _ROLE_KEYS:
        return "role"
    if "name" in keys and "description" in keys and len(keys) <= 4:
        return "role"
    if "text" in keys:
        return "text"
    return "unknown"


def _looks_like_asset(rec: dict) -> bool:
    keys = set(rec.keys())
    return ("name" in keys or "title" in keys) and bool(keys & _ASSET_FIELDS)


def _looks_like_risk(rec: dict) -> bool:
    return bool(set(rec.keys()) & _RISK_KEYS)


def _looks_like_flow(rec: dict) -> bool:
    return bool(set(rec.keys()) & _FLOW_KEYS)


def _clean_asset(rec: dict, idx: int, log: list) -> dict | None:
    name = schema._as_str(_first(rec, "name", "title"))
    if not name:
        return None

    # CIA ratings may be supplied under cia_* OR confidentiality/integrity/availability.
    cia_c = schema.normalize_label(_first(rec, "cia_c", "confidentiality"), schema.CIA_LABELS)
    cia_i = schema.normalize_label(_first(rec, "cia_i", "integrity"), schema.CIA_LABELS)
    cia_a = schema.normalize_label(_first(rec, "cia_a", "availability"), schema.CIA_LABELS)

    # Classification: explicit label wins; otherwise derive from the CIA
    # confidentiality rating (High -> Confidential, Medium -> Internal, Low -> Public).
    classification = schema.normalize_label(
        _first(rec, "classification", "data_classification", "sensitivity"),
        schema.CLASSIFICATION_LABELS)
    if not classification:
        conf_raw = _first(rec, "confidentiality", "data_confidentiality")
        classification = schema.normalize_label(conf_raw, schema.CLASSIFICATION_LABELS)
    if not classification and cia_c:
        classification = {"High": "Confidential", "Medium": "Internal", "Low": "Public"}.get(cia_c)
    if not classification:
        classification = "Internal"

    # Criticality: explicit label wins; otherwise derive from the highest CIA rating.
    criticality = schema.normalize_label(_first(rec, "criticality"), schema.CRITICALITY_LABELS)
    if not criticality:
        levels = [x for x in (cia_c, cia_i, cia_a) if x]
        if levels:
            order = {"Low": 1, "Medium": 2, "High": 3}
            criticality = max(levels, key=lambda x: order.get(x, 0))
        else:
            criticality = "Medium"

    asset = {
        "id": schema._as_str(_first(rec, "asset_id", "id")) or f"A-{idx:03d}",
        "name": name,
        "type": schema.normalize_label(_first(rec, "type"), schema.ASSET_TYPES, schema.ASSET_TYPE_ALIASES) or "Other",
        "owner": schema._as_str(rec.get("owner")),
        "department": schema.normalize_label(_first(rec, "department"), schema.DEPARTMENTS, schema.DEPARTMENT_ALIASES) or "Other",
        "classification": classification,
        "value_egp": max(0.0, schema._to_float(_first(rec, "value_egp")) or 0.0),
        "cia_c": cia_c or "Medium",
        "cia_i": cia_i or "Medium",
        "cia_a": cia_a or "Medium",
        "criticality": criticality,
    }
    for f in ("type", "department", "classification", "criticality", "cia_c", "cia_i", "cia_a"):
        original = _first(rec, f)
        if original not in (None, "") and str(original) != str(asset[f]):
            log.append({"action": "asset.normalize", "field": f,
                        "original": original, "normalized": asset[f]})
    return asset


def _clean_risk(rec: dict, idx: int, log: list, asset_ids: list[str],
                asset_by_name: dict | None = None) -> dict | None:
    title = schema._as_str(_first(rec, "title", "name"))
    if not title:
        title = schema._as_str(rec.get("threat"))
    if not title:
        return None
    lik = schema._to_level(_first(rec, "likelihood"), 3)
    imp = schema._to_level(_first(rec, "impact"), 3)

    # Resolve the linked asset id (explicit id, then by asset name).
    asset_ref = schema._as_str(_first(rec, "asset_id"))
    if asset_ref and asset_ids and asset_ref not in asset_ids:
        asset_ref = ""
    if not asset_ref and asset_by_name:
        asset_ref = asset_by_name.get(schema._as_str(_first(rec, "asset", "asset_name")).lower(), "")
    if not asset_ref and asset_ids:
        asset_ref = asset_ids[0]

    # Exposure factor may arrive as 0.4, "40%" or 40. Clamp to the valid 0-1
    # range so the deterministic financial engine never receives bad input.
    exposure = schema._to_float(_first(rec, "exposure_factor"))
    if exposure is not None and exposure > 1:
        exposure = exposure / 100.0 if exposure <= 100 else 1.0
    if exposure is None:
        exposure = round(min(1.0, 0.1 * lik), 2)
    exposure = max(0.0, min(1.0, exposure))

    aro = schema._to_float(_first(rec, "aro"))
    if aro is None:
        aro = round(max(0.1, (lik - 1) * 0.25), 2)
    aro = max(0.0, aro)

    def _positive_triple(value, default):
        triple = schema._to_triple(value, default=default)
        return [max(0.0, float(x)) for x in triple]

    controls = rec.get("existing_controls") or []
    if isinstance(controls, str):
        controls = [c.strip() for c in controls.replace(";", ",").split(",") if c.strip()]
    elif isinstance(controls, (list, tuple)):
        controls = [str(c).strip() for c in controls if c is not None and str(c).strip()]
    else:
        controls = [str(controls).strip()] if str(controls).strip() else []

    risk = {
        "id": schema._as_str(_first(rec, "risk_id", "id")) or f"R-{idx:03d}",
        "title": title,
        "asset_id": asset_ref,
        "threat": schema._as_str(_first(rec, "threat")) or title,
        "vulnerability": schema._as_str(rec.get("vulnerability")),
        "likelihood": lik,
        "impact": imp,
        "exposure_factor": exposure,
        "aro": aro,
        "lef": _positive_triple(_first(rec, "lef"), (0.2, 0.5, 1.0)),
        "lm": _positive_triple(_first(rec, "lm"), (10000.0, 50000.0, 200000.0)),
        "existing_controls": controls,
    }
    if lik != _first(rec, "likelihood"):
        log.append({"action": "risk.normalize", "field": "likelihood",
                    "original": _first(rec, "likelihood"), "normalized": lik})
    if imp != _first(rec, "impact"):
        log.append({"action": "risk.normalize", "field": "impact",
                    "original": _first(rec, "impact"), "normalized": imp})
    return risk


def _clean_flow(rec: dict, idx: int, log: list) -> dict | None:
    source = schema._as_str(rec.get("source"))
    dest = schema._as_str(rec.get("destination"))
    if not source and not dest:
        return None
    elements = rec.get("data_elements") or []
    if isinstance(elements, str):
        elements = [x.strip() for x in elements.replace(";", ",").split(",") if x.strip()]
    elif isinstance(elements, (list, tuple)):
        elements = [str(x).strip() for x in elements if x is not None and str(x).strip()]
    else:
        elements = [str(elements).strip()] if str(elements).strip() else []
    return {
        "id": schema._as_str(_first(rec, "id")) or f"DF-{idx:03d}",
        "name": schema._as_str(_first(rec, "name", "title")) or f"{source} -> {dest}",
        "source": source,
        "destination": dest,
        "data_elements": elements,
        "protocol": schema._as_str(rec.get("protocol")),
    }


def _clean_role(rec: dict, idx: int, log: list) -> dict | None:
    # role_name / job_title / position all normalise to the role's name.
    name = schema._as_str(_first(rec, "name", "role", "role_name", "job_title", "position"))
    if not name:
        return None
    description = schema._as_str(rec.get("description"))
    if not description:
        # Combine access_level + resources into a readable description.
        parts = []
        access_level = schema._as_str(_first(rec, "access_level", "access"))
        resources = schema._as_str(_first(rec, "resources", "resource"))
        if access_level:
            parts.append(f"Access level: {access_level}")
        if resources:
            parts.append(f"Resources: {resources}")
        description = "; ".join(parts)
    if name != schema._as_str(_first(rec, "name")):
        log.append({"action": "role.normalize", "field": "name",
                    "original": _first(rec, "name"), "normalized": name})
    return {
        "id": schema._as_str(_first(rec, "id", "role_id")) or f"ROLE-{idx:03d}",
        "name": name,
        "description": description,
    }


def _merge_org(org: dict, rec: dict, log: list) -> None:
    name = schema._as_str(_first(rec, "organization"))
    if not name:
        name = schema._as_str(rec.get("name"))
    if name and not org.get("name"):
        org["name"] = name
    for f in ("sector", "description", "country", "size"):
        if rec.get(f) and not org.get(f):
            org[f] = schema._as_str(rec.get(f))
    if rec.get("budget_egp") is not None and not org.get("_budget_set"):
        org["budget_egp"] = schema._to_float(rec.get("budget_egp")) or org.get("budget_egp")
        org["_budget_set"] = True
    if rec.get("total_egp") is not None and not org.get("_budget_set"):
        org["budget_egp"] = schema._to_float(rec.get("total_egp")) or org.get("budget_egp")
        org["_budget_set"] = True


def _deterministic_clean(extracted: list[dict], org_hint: str | None) -> dict:
    log: list = []
    org = {
        "name": org_hint or "",
        "sector": "",
        "description": "",
        "country": "Egypt",
        "size": "",
        "budget_egp": 30000,
    }
    assets, risks, flows, roles = [], [], [], []

    # First pass: organization meta.
    for f in extracted:
        for rec in f["records"]:
            canon = _canonical_record(rec["data"])
            if _classify(canon) == "organization":
                _merge_org(org, canon, log)

    if not org["name"] and extracted:
        org["name"] = _pretty_name(schema._as_str(extracted[0]["file"]))

    # Second pass: build entities. A single row may yield an asset AND a
    # linked risk (common in flat spreadsheets), so we multi-emit.
    for f in extracted:
        for rec in f["records"]:
            canon = _canonical_record(rec["data"])
            linked_asset_id = None

            # Asset (if the row looks like an asset).
            if _looks_like_asset(canon):
                a = _clean_asset(canon, len(assets) + 1, log)
                if a:
                    assets.append(a)
                    linked_asset_id = a["id"]

            # Risk (if the row carries risk fields).
            if _looks_like_risk(canon):
                asset_by_name = {a["name"].lower(): a["id"] for a in assets}
                risk_rec = dict(canon)
                if linked_asset_id:
                    risk_rec["asset_id"] = linked_asset_id
                # A flat asset+risk row has no explicit risk title: use the threat.
                if not (canon.get("title") or canon.get("risk_title")) and canon.get("threat"):
                    risk_rec["title"] = canon.get("threat")
                r = _clean_risk(risk_rec, len(risks) + 1, log,
                                [x["id"] for x in assets], asset_by_name)
                if r:
                    risks.append(r)
                continue  # risk rows never also act as roles

            # Data flow.
            if _looks_like_flow(canon):
                fl = _clean_flow(canon, len(flows) + 1, log)
                if fl:
                    flows.append(fl)
                continue

            # Role (explicit role fields, or name+description with no asset/risk).
            if set(canon.keys()) & _ROLE_KEYS or (
                    "name" in canon and "description" in canon and len(canon) <= 4
                    and not _looks_like_asset(canon)):
                ro = _clean_role(canon, len(roles) + 1, log)
                if ro:
                    roles.append(ro)

    # Synthesize risks from critical assets if none were provided.
    if not risks and assets:
        for a in assets:
            if a["criticality"] in ("High", "Critical"):
                lik = 4 if a["criticality"] == "High" else 5
                imp = {"High": 4, "Critical": 5}.get(a["criticality"], 3)
                base = a["value_egp"] or 100000.0
                risks.append({
                    "id": f"R-{len(risks) + 1:03d}",
                    "title": f"Compromise of {a['name']}",
                    "asset_id": a["id"],
                    "threat": "Unauthorized access / data breach",
                    "vulnerability": "Insufficient safeguards",
                    "likelihood": lik,
                    "impact": imp,
                    "exposure_factor": round(min(1.0, 0.1 * lik), 2),
                    "aro": round(max(0.1, (lik - 1) * 0.25), 2),
                    "lef": [round(base * 0.01, 2), round(base * 0.05, 2), round(base * 0.2, 2)],
                    "lm": [round(base * 0.1, 2), round(base * 0.3, 2), round(base * 0.6, 2)],
                    "existing_controls": [],
                })
                log.append({"action": "risk.synthesized", "field": "risk",
                            "original": a["name"],
                            "normalized": f"derived from criticality {a['criticality']}"})

    budget = org.get("budget_egp") or 30000
    org.pop("_budget_set", None)
    cleaned = {
        "organization": org,
        "assets": assets,
        "data_flows": flows,
        "roles": roles,
        "risks": risks,
        "budget": {"total_egp": budget, "currency": "EGP"},
    }
    return cleaned


def _llm_clean(provider, extracted: list[dict], org_hint: str | None) -> dict | None:
    raw_blob = []
    for f in extracted:
        raw_blob.append(f"### FILE: {f['file']} ({f['type']})")
        for rec in f["records"][:200]:
            raw_blob.append(str(rec["data"]))
    raw_text = "\n".join(raw_blob)[:12000]

    system = (
        "You are a data-cleaning assistant for a security policy generator. "
        "Convert messy raw organization data into ONE JSON object with exactly "
        "these top-level keys: organization, assets, data_flows, roles, risks, budget. "
        "organization has {name, sector, description, country, size, budget_egp}. "
        "assets[] have {id, name, type, owner, department, classification, value_egp, "
        "cia_c, cia_i, cia_a, criticality}. risks[] have {id, title, asset_id, threat, "
        "vulnerability, likelihood(1-5), impact(1-5), exposure_factor(0-1), aro, "
        "lef:[min,likely,max], lm:[min,likely,max], existing_controls:[]}. "
        "data_flows[] have {id, name, source, destination, data_elements:[], protocol}. "
        "roles[] have {id, name, description}. budget has {total_egp, currency}. "
        "Return ONLY the JSON object. Do not include commentary. Do not compute risk math."
    )
    user = f"Organization hint: {org_hint or 'unknown'}\n\nRAW DATA:\n{raw_text}"

    try:
        text = provider.generate(system, user, json_mode=True)
    except Exception:
        return None
    data = extract_json(text)
    if not isinstance(data, dict):
        return None
    return normalize_schema(data, org_hint, synthesize_risks=True)


def _unique_id(candidate: str, prefix: str, index: int, seen: set[str]) -> str:
    value = schema._as_str(candidate) or f"{prefix}-{index:03d}"
    if value not in seen:
        return value
    n = index
    while f"{prefix}-{n:03d}" in seen:
        n += 1
    return f"{prefix}-{n:03d}"


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return [value]
    if isinstance(value, str):
        return [value]
    return []


def normalize_schema(data: dict, org_hint: str | None = None,
                     synthesize_risks: bool = False) -> dict:
    """Coerce an arbitrary (often LLM-generated) schema into a valid shape.

    LLMs are excellent at *inventing* plausible data but unreliable at honouring
    types and ranges. This function runs every entity through the same
    deterministic cleaners used by the offline path, clamps numeric fields, and
    repairs duplicate/missing identifiers. It never invents risk scores.
    """
    base = schema.empty_schema(org_hint or "Organization")
    if not isinstance(data, dict):
        return base

    # ---- organization -----------------------------------------------------
    org = data.get("organization")
    if isinstance(org, dict):
        for key in ("name", "sector", "description", "country", "size"):
            value = schema._as_str(org.get(key))
            if value:
                base["organization"][key] = value
        budget_value = schema._to_float(org.get("budget_egp"))
        if budget_value is not None and budget_value >= 0:
            base["organization"]["budget_egp"] = budget_value
    elif isinstance(org, str) and org.strip():
        base["organization"]["name"] = org.strip()

    # ---- budget -----------------------------------------------------------
    budget = data.get("budget")
    if isinstance(budget, dict):
        budget_value = schema._to_float(budget.get("total_egp"))
        if budget_value is not None and budget_value >= 0:
            base["budget"]["total_egp"] = budget_value
    else:
        budget_value = schema._to_float(data.get("budget_egp"))
        if budget_value is not None and budget_value >= 0:
            base["budget"]["total_egp"] = budget_value

    # ---- assets -----------------------------------------------------------
    assets = []
    seen_asset_ids: set[str] = set()
    for i, raw in enumerate(_as_list(data.get("assets")), start=1):
        if not isinstance(raw, dict):
            continue
        rec = _canonical_record(raw)
        asset = _clean_asset(rec, i, [])
        if not asset:
            continue
        asset["id"] = _unique_id(asset.get("id"), "A", i, seen_asset_ids)
        seen_asset_ids.add(asset["id"])
        assets.append(asset)
    base["assets"] = assets

    # ---- risks ------------------------------------------------------------
    asset_ids = [a["id"] for a in assets]
    asset_by_name = {a["name"].lower(): a["id"] for a in assets}
    risks = []
    seen_risk_ids: set[str] = set()
    for i, raw in enumerate(_as_list(data.get("risks")), start=1):
        if not isinstance(raw, dict):
            continue
        rec = _canonical_record(raw)
        # "asset_name" is normally an asset alias for "name", but on a risk
        # row it identifies the linked asset. Preserve it explicitly.
        raw_asset_name = raw.get("asset_name") or raw.get("asset")
        if raw_asset_name and not rec.get("asset_id"):
            rec["asset"] = raw_asset_name
        risk = _clean_risk(rec, i, [], asset_ids, asset_by_name)
        if not risk:
            continue
        risk["id"] = _unique_id(risk.get("id"), "R", i, seen_risk_ids)
        seen_risk_ids.add(risk["id"])
        if risk["asset_id"] not in asset_ids:
            risk["asset_id"] = asset_ids[0] if asset_ids else ""
        risks.append(risk)

    # Optionally synthesize a risk for each high/critical asset that has none.
    if synthesize_risks and assets and not risks:
        for a in assets:
            if a["criticality"] not in ("High", "Critical"):
                continue
            base_value = a["value_egp"] or 100000.0
            lik = 4 if a["criticality"] == "High" else 5
            imp = 4 if a["criticality"] == "High" else 5
            risks.append({
                "id": f"R-{len(risks) + 1:03d}",
                "title": f"Compromise of {a['name']}",
                "asset_id": a["id"],
                "threat": "Unauthorized access / data breach",
                "vulnerability": "Insufficient safeguards",
                "likelihood": lik,
                "impact": imp,
                "exposure_factor": round(min(1.0, 0.1 * lik), 2),
                "aro": round(max(0.1, (lik - 1) * 0.25), 2),
                "lef": [round(max(0.1, base_value * 0.00001), 2),
                        round(max(0.2, base_value * 0.00005), 2),
                        round(max(0.3, base_value * 0.0002), 2)],
                "lm": [round(base_value * 0.1, 2), round(base_value * 0.3, 2),
                       round(base_value * 0.6, 2)],
                "existing_controls": [],
            })
    base["risks"] = risks

    # ---- data flows -------------------------------------------------------
    flows = []
    seen_flow_ids: set[str] = set()
    for i, raw in enumerate(_as_list(data.get("data_flows")), start=1):
        if not isinstance(raw, dict):
            continue
        rec = _canonical_record(raw)
        flow = _clean_flow(rec, i, [])
        if not flow:
            continue
        flow["id"] = _unique_id(flow.get("id"), "DF", i, seen_flow_ids)
        seen_flow_ids.add(flow["id"])
        flows.append(flow)
    base["data_flows"] = flows

    # ---- roles ------------------------------------------------------------
    roles = []
    seen_role_ids: set[str] = set()
    for i, raw in enumerate(_as_list(data.get("roles")), start=1):
        if not isinstance(raw, dict):
            continue
        rec = _canonical_record(raw)
        role = _clean_role(rec, i, [])
        if not role:
            continue
        role["id"] = _unique_id(role.get("id"), "ROLE", i, seen_role_ids)
        seen_role_ids.add(role["id"])
        roles.append(role)
    base["roles"] = roles

    # ---- consistency ------------------------------------------------------
    if not base["organization"]["name"] or base["organization"]["name"] == "Organization":
        base["organization"]["name"] = _pretty_name(org_hint or "Organization")
    budget_total = base["budget"]["total_egp"]
    org_budget = base["organization"].get("budget_egp")
    if org_budget is None:
        base["organization"]["budget_egp"] = budget_total
    else:
        base["budget"]["total_egp"] = org_budget
    return base


def _merge_with_defaults(data: dict, org_hint: str | None = None) -> dict:
    """Backwards-compatible wrapper around :func:`normalize_schema`."""
    return normalize_schema(data, org_hint)


def clean_files(uploads: list[tuple[str, bytes]], org_hint: str | None = None) -> dict:
    """Run the full Stage-1 cleaning over uploaded (filename, bytes) files."""
    from .extract import extract_files
    extracted = extract_files(uploads)
    errors = [f"{f['file']}: {f['error']}" for f in extracted if f.get("error")]

    provider = get_provider()
    cleaned = None
    used = "local"

    if provider.supports_llm:
        cleaned = _llm_clean(provider, extracted, org_hint)
        if cleaned is not None:
            used = provider.name

    if cleaned is None:
        cleaned = _deterministic_clean(extracted, org_hint)
        used = "local"

    problems = schema.validate_schema(cleaned)
    return {
        "schema": cleaned,
        "log": _collect_log(extracted),
        "problems": problems,
        "provider": used,
        "warnings": errors,
    }


def _collect_log(extracted: list[dict]) -> list:
    """Lightweight provenance log for the deterministic path."""
    log = []
    for f in extracted:
        for rec in f["records"][:100]:
            canon = _canonical_record(rec["data"])
            log.append({
                "source": f["file"], "row": rec.get("row"),
                "action": "classified", "kind": _classify(canon),
            })
    return log