"""Stage 4: Unified ISO policy pack generator.

Produces a tailored policy pack from the cleaned data, the Stage-2 risk
analysis, the chosen controls, and the Stage-3 compliance mappings:

  * 1 High-Level Information Security Policy
  * 2 Supporting Policies (chosen dynamically from the organisation's top risks)
  * 1 Operational Procedure

Every document includes: Owner, Scope, Policy Statements, Related Risks,
Related Controls, ISO/PDPL References, KPIs, and a Human Review Status
(Draft -> Reviewed -> Approved). Text is generated deterministically from the
data; an LLM (when configured) may enhance wording, but never computes numbers.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .. import config

# Theme -> supporting policy template.
_SUPPORTING_BY_THEME = {
    "payment": {
        "title": "Payment Card & Financial Data Protection Policy",
        "statements": [
            "Cardholder and financial data must be tokenized and never stored in plaintext.",
            "All payment transactions must use PCI DSS-aligned controls and encryption in transit.",
            "Access to financial systems is restricted to authorised finance personnel only.",
            "Any suspected payment fraud must be reported to the incident response team immediately.",
        ],
    },
    "data": {
        "title": "Data Classification & Personal Data Protection Policy",
        "statements": [
            "All information must be classified as Public, Internal, Confidential, Secret or Restricted.",
            "Personal data must be processed lawfully and only for declared purposes (PDPL).",
            "Sensitive personal data must be masked or encrypted at rest and in transit.",
            "Access to confidential data follows least-privilege and is reviewed quarterly.",
        ],
    },
    "endpoint": {
        "title": "Endpoint & Malware Protection Policy",
        "statements": [
            "All endpoints must run approved anti-malware/EDR and receive automatic updates.",
            "Phishing awareness training is mandatory for all staff at least annually.",
            "Removable media and unauthorised software are prohibited on corporate endpoints.",
            "Suspected malware incidents must be isolated and reported within one hour.",
        ],
    },
    "web": {
        "title": "Web Application Security Policy",
        "statements": [
            "All web applications must be protected by a Web Application Firewall.",
            "Secure coding and regular vulnerability scanning are mandatory before release.",
            "Security testing must be completed for all changes to production systems.",
            "Public-facing services must enforce TLS 1.2 or higher.",
        ],
    },
    "integrity": {
        "title": "Data Integrity & Change Management Policy",
        "statements": [
            "Changes to critical systems must follow a documented change-management process.",
            "Database integrity monitoring must alert on unauthorised modifications.",
            "All changes to financial or inventory records require dual approval.",
        ],
    },
    "physical": {
        "title": "Physical & Environmental Security Policy",
        "statements": [
            "Access to server rooms and secure areas is restricted and logged.",
            "CCTV monitoring must cover all critical facilities 24/7.",
            "Equipment must be protected from theft, damage and environmental hazards.",
        ],
    },
    "availability": {
        "title": "Business Continuity & Backup Policy",
        "statements": [
            "Critical systems must have encrypted, tested backups.",
            "Recovery objectives (RTO/RPO) must be defined and tested annually.",
            "Redundancy must be maintained for critical processing facilities.",
        ],
    },
}

_PROCEDURES = {
    "default": {
        "title": "Incident Response & Escalation Procedure",
        "steps": [
            "Detect and log the suspected security event in the incident register.",
            "Classify severity (Low/Medium/High/Critical) and assign an incident owner.",
            "Contain the incident (isolate affected systems, revoke compromised credentials).",
            "Eradicate the root cause and recover systems from clean backups.",
            "Notify affected data subjects and authorities where required (PDPL Art. 15).",
            "Conduct a post-incident review and update controls and this procedure.",
        ],
    },
    "access": {
        "title": "Access Review & Provisioning Procedure",
        "steps": [
            "All access requests must be approved by the data owner and line manager.",
            "Privileged access must be time-bound and logged.",
            "User access must be reviewed quarterly and revoked within 24 hours of role change.",
            "Joiner/mover/leaver events must be actioned within one business day.",
        ],
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _top_themes(risk_analysis: dict, n: int = 2) -> list[str]:
    """Return the top-n risk themes by total inherent score."""
    from .controls import infer_themes
    theme_score = {}
    for pr in risk_analysis.get("risks", []):
        score = pr["inherent"]["score"]
        # infer themes from the risk text
        for theme in infer_themes(pr):
            theme_score[theme] = theme_score.get(theme, 0) + score
    ranked = sorted(theme_score.items(), key=lambda kv: kv[1], reverse=True)
    themes = [t for t, _ in ranked if t in _SUPPORTING_BY_THEME]
    return themes[:n] if themes else ["data", "endpoint"]


def _owner_for(schema: dict) -> str:
    roles = schema.get("roles", [])
    for r in roles:
        name = (r.get("name") or "").lower()
        if "security" in name or "ciso" in name:
            return r.get("name")
    return "Information Security Officer"


def _collect_refs(chosen, risk_ids=None) -> list[str]:
    refs = []
    for c in chosen:
        if risk_ids is not None and not (set(risk_ids) & set(c.get("risk_ids", []))):
            continue
        for code in c.get("iso", []):
            refs.append(f"ISO/IEC 27001:2022 {code}")
        for code in c.get("nist", []):
            refs.append(f"NIST CSF 2.0 {code}")
        for code in c.get("pdpl", []):
            refs.append(f"Egyptian PDPL {code}")
    # Deduplicate, keep order.
    seen, out = set(), []
    for r in refs:
        if r not in seen:
            seen.add(r)
            out.append(r)
    return out or ["ISO/IEC 27001:2022 Cl. 5", "Egyptian PDPL Art. 7"]


def _kpis_for(theme: str) -> list[dict]:
    base = [
        {"name": "Policy acknowledgement rate", "target": ">= 95% of staff"},
        {"name": "Control effectiveness score", "target": ">= 75%"},
    ]
    extra = {
        "payment": {"name": "Payment security incidents", "target": "0 critical per year"},
        "data": {"name": "Personal data breaches", "target": "0 reportable breaches"},
        "endpoint": {"name": "Phishing click rate", "target": "< 5%"},
        "web": {"name": "Critical web vulnerabilities open", "target": "0 beyond SLA"},
        "default": {"name": "Open high-risk findings", "target": "0 beyond 30 days"},
    }.get(theme, {"name": "Open high-risk findings", "target": "0 beyond 30 days"})
    return base + [extra]


def generate(schema: dict, risk_analysis: dict, compliance: dict | None = None) -> dict:
    """Generate the full policy pack."""
    org = schema.get("organization", {})
    org_name = org.get("name", "Organization")
    owner = _owner_for(schema)
    chosen = risk_analysis.get("control_selection", {}).get("chosen", [])
    top_risks = sorted(risk_analysis.get("risks", []),
                       key=lambda r: r["inherent"]["score"], reverse=True)
    top_titles = [r["title"] for r in top_risks[:3]]

    documents = []

    # 1) High-Level Information Security Policy.
    high_level = {
        "id": "POL-001",
        "type": "High-Level Information Security Policy",
        "title": f"{org_name} - Information Security Policy",
        "version": "1.0",
        "owner": owner,
        "scope": (f"This policy applies to all employees, contractors and systems of "
                  f"{org_name} that create, process, store or transmit information assets."),
        "policy_statements": [
            f"{org_name} is committed to protecting the confidentiality, integrity and "
            f"availability of its information assets.",
            "Information security is governed by a risk-based approach aligned with "
            "ISO/IEC 27001:2022, NIST CSF 2.0 and the Egyptian PDPL.",
            "All staff must comply with this policy and the supporting policies it references.",
            "Risks are assessed, treated and reviewed at least annually; the control "
            "budget is allocated to the highest-value mitigations.",
            f"The top risks currently managed are: {', '.join(top_titles) or 'n/a'}.",
        ],
        "related_risks": [r.get("id") for r in top_risks[:5]],
        "related_controls": [c["id"] for c in chosen],
        "references": _collect_refs(chosen),
        "kpis": _kpis_for("default"),
        "review_status": "Draft",
    }
    documents.append(high_level)

    # 2) Two supporting policies chosen from the top themes.
    themes = _top_themes(risk_analysis, 2)
    # Ensure 'data' is usually present (PDPL relevance); fill if needed.
    for fallback in ("data", "endpoint", "web"):
        if len(themes) >= 2:
            break
        if fallback not in themes:
            themes.append(fallback)
    for i, theme in enumerate(themes[:2], start=1):
        tpl = _SUPPORTING_BY_THEME.get(theme, _SUPPORTING_BY_THEME["data"])
        theme_risks = [r for r in top_risks if theme in _risk_themes(r)]
        documents.append({
            "id": f"POL-00{i + 1}",
            "type": "Supporting Policy",
            "title": tpl["title"],
            "version": "1.0",
            "owner": owner,
            "scope": (f"Applies to all {org_name} personnel and systems handling the "
                      f"information covered by this {theme} domain."),
            "policy_statements": tpl["statements"],
            "related_risks": [r.get("id") for r in (theme_risks or top_risks[:2])],
            "related_controls": [c["id"] for c in chosen
                                 if set(c.get("risk_ids", [])) &
                                 {r.get("id") for r in (theme_risks or top_risks[:2])}],
            "references": _collect_refs(chosen, [r.get("id") for r in (theme_risks or top_risks[:2])]),
            "kpis": _kpis_for(theme),
            "review_status": "Draft",
        })

    # 3) Operational procedure.
    proc_key = "access" if any("access" in (r.get("title", "").lower()) for r in top_risks[:3]) else "default"
    proc = _PROCEDURES[proc_key]
    documents.append({
        "id": "POL-004",
        "type": "Operational Procedure",
        "title": proc["title"],
        "version": "1.0",
        "owner": owner,
        "scope": f"Operational procedure for {org_name} security operations staff.",
        "policy_statements": [f"Step {i}: {s}" for i, s in enumerate(proc["steps"], start=1)],
        "related_risks": [r.get("id") for r in top_risks[:3]],
        "related_controls": [c["id"] for c in chosen],
        "references": _collect_refs(chosen),
        "kpis": [
            {"name": "Mean time to detect (MTTD)", "target": "< 24 hours"},
            {"name": "Mean time to respond (MTTR)", "target": "< 48 hours"},
        ],
        "review_status": "Draft",
    })

    review_summary = {"Draft": 0, "Reviewed": 0, "Approved": 0}
    for d in documents:
        review_summary[d["review_status"]] = review_summary.get(d["review_status"], 0) + 1

    return {
        "organization": org_name,
        "generated_at": _now(),
        "documents": documents,
        "document_count": len(documents),
        "review_summary": review_summary,
        "compliance_mappings": compliance.get("total_mappings") if compliance else 0,
    }


def _risk_themes(risk: dict) -> set:
    from .controls import infer_themes
    return infer_themes(risk)


def set_review_status(pack: dict, document_id: str, status: str) -> dict:
    """Update a document's human review status (Draft/Reviewed/Approved)."""
    if status not in config.POLICY_STATUSES:
        raise ValueError(f"Invalid status. Expected one of {config.POLICY_STATUSES}")
    for d in pack.get("documents", []):
        if d["id"] == document_id:
            d["review_status"] = status
            break
    else:
        raise ValueError(f"Document '{document_id}' not found")
    summary = {"Draft": 0, "Reviewed": 0, "Approved": 0}
    for d in pack["documents"]:
        summary[d["review_status"]] = summary.get(d["review_status"], 0) + 1
    pack["review_summary"] = summary
    return pack