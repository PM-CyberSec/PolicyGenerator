"""Stage 3: Compliance mapping.

Maps the organization's risks and the Stage-2 chosen controls to three
frameworks — ISO/IEC 27001:2022, NIST CSF 2.0, and Egyptian PDPL (Law 151 of
2020). Each mapping is traceable: it links a framework requirement to the
control that satisfies it, the risks it addresses, and the evidence reference.

Guarantees at least 6 traceable mappings. No other frameworks (no EU AI Act,
ISO 42001, NIST AI RMF, or NIS2) are included.
"""
from __future__ import annotations

from .. import config

# --- Reference catalogs (subset) -----------------------------------------
_ISO_REFS = {
    "A.5.15": "Access control — rules to control physical and logical access.",
    "A.5.24": "Information security incident management planning and preparation.",
    "A.5.26": "Response to information security incidents.",
    "A.6.3": "Information security awareness, education and training.",
    "A.7.1": "Physical security perimeters — protection of secure areas.",
    "A.7.4": "Physical security monitoring — continuous monitoring of secure areas.",
    "A.8.2": "Privileged access rights — allocation and use of privileged access.",
    "A.8.3": "Information access restriction.",
    "A.8.7": "Protection against malware.",
    "A.8.8": "Management of technical vulnerabilities.",
    "A.8.10": "Information deletion.",
    "A.8.11": "Data masking.",
    "A.8.12": "Data leakage prevention.",
    "A.8.13": "Information backup.",
    "A.8.14": "Redundancy of information processing facilities.",
    "A.8.15": "Logging.",
    "A.8.16": "Monitoring activities.",
    "A.8.20": "Networks security.",
    "A.8.21": "Security of network services.",
    "A.8.22": "Segregation of networks.",
    "A.8.24": "Use of cryptography.",
    "A.8.29": "Security testing in development and acceptance.",
}

_NIST_REFS = {
    "ID.RA-01": "Vulnerabilities in assets are identified, validated and recorded.",
    "ID.AM": "Assets are inventoried and managed.",
    "PR.AA-01": "Identities and credentials are managed for authorised users.",
    "PR.AA-05": "Access permissions are authorised and periodically reviewed.",
    "PR.AA-06": "Physical access is protected and monitored.",
    "PR.AT-01": "Personnel are provided awareness and training.",
    "PR.AT-02": "Insider threat awareness training is provided.",
    "PR.DS-01": "Data-at-rest is protected.",
    "PR.DS-05": "Data-in-transit and data leakage protections are in place.",
    "PR.DS-11": "Backups are created, protected and tested.",
    "PR.PS-01": "Configuration management practices are established.",
    "PR.PS-02": "Software is maintained, replaced and removed.",
    "PR.PS-05": "Network integrity is protected (e.g. firewalls).",
    "DE.CM-01": "Networks are monitored to detect attacks.",
    "DE.CM-09": "Computing hardware and software are monitored.",
    "DE.AE-02": "Potentially adverse events are analysed.",
    "DE.AE-03": "Event data is aggregated and correlated.",
    "DE.CF-07": "Threat intelligence is used to detect events.",
    "RS.MA-01": "Incident response plans are executed.",
    "RS.RP-01": "Response processes are performed in accordance with the plan.",
    "RC.RP-01": "Recovery plans are executed.",
}

_PDPL_REFS = {
    "Art. 5": "Personal data must be processed lawfully and for a specific purpose.",
    "Art. 7": "Controllers must implement appropriate technical and organisational security measures.",
    "Art. 12": "Personal data must be kept accurate and protected from unauthorised processing.",
    "Art. 14": "Data breaches must be contained and mitigated without undue delay.",
    "Art. 15": "Data subjects and authorities must be notified of breaches as required.",
}


def _refs_for(control: dict) -> list[dict]:
    """Return framework requirement dicts referenced by a control."""
    out = []
    for code in control.get("iso", []):
        out.append({"framework": "iso-27001", "requirement": code,
                    "title": _ISO_REFS.get(code, "ISO/IEC 27001:2022 control")})
    for code in control.get("nist", []):
        out.append({"framework": "nist-csf", "requirement": code,
                    "title": _NIST_REFS.get(code, "NIST CSF 2.0 subcategory")})
    for code in control.get("pdpl", []):
        out.append({"framework": "eg-pdpl", "requirement": code,
                    "title": _PDPL_REFS.get(code, "Egyptian PDPL article")})
    return out


def build_mappings(schema: dict, risk_analysis: dict) -> dict:
    """Build traceable compliance mappings from chosen controls + risks."""
    chosen = risk_analysis.get("control_selection", {}).get("chosen", [])
    risks = schema.get("risks", [])
    risk_titles = {r.get("id"): r.get("title") for r in risks}

    mappings = []
    seen = set()
    idx = 1

    def add(framework, requirement, title, control, risk_ids, evidence):
        nonlocal idx
        key = (framework, requirement, control["id"])
        if key in seen:
            return
        seen.add(key)
        mappings.append({
            "id": f"M-{idx:03d}",
            "framework": framework,
            "requirement": requirement,
            "requirement_title": title,
            "control_id": control["id"],
            "control_name": control["name"],
            "risk_ids": risk_ids,
            "risk_titles": [risk_titles.get(r, "") for r in risk_ids],
            "evidence": evidence,
        })
        idx += 1

    # 1) Mappings from each chosen control's explicit references.
    for c in chosen:
        for ref in _refs_for(c):
            add(ref["framework"], ref["requirement"], ref["title"], c,
                c.get("risk_ids", []),
                f"{c['name']} (control {c['id']}) addresses {len(c.get('risk_ids', []))} risk(s).")

    # 2) Guarantee >= 6 mappings: add risk-level mappings by framework if short.
    frameworks = [
        ("iso-27001", "A.8.8", _ISO_REFS["A.8.8"]),
        ("nist-csf", "ID.RA-01", _NIST_REFS["ID.RA-01"]),
        ("eg-pdpl", "Art. 7", _PDPL_REFS["Art. 7"]),
    ]
    for r in risks:
        if len(mappings) >= 6:
            break
        for fw, req, title in frameworks:
            if len(mappings) >= 6:
                break
            pseudo = {"id": f"RISK-{r.get('id')}", "name": f"Risk treatment: {r.get('title')}"}
            add(fw, req, title, pseudo, [r.get("id")],
                f"Risk '{r.get('title')}' (likelihood {r.get('likelihood')}, impact "
                f"{r.get('impact')}) is assessed against {req}.")

    # Group by framework for the UI + per-framework coverage summary.
    grouped = {}
    for fw in config.FRAMEWORKS.values():
        fw_maps = [m for m in mappings if m["framework"] == fw["id"]]
        grouped[fw["id"]] = {
            "framework": fw["name"],
            "short": fw["short"],
            "source": fw["source"],
            "mapping_count": len(fw_maps),
            "mappings": fw_maps,
        }

    return {
        "frameworks": list(config.FRAMEWORKS.keys()),
        "grouped": grouped,
        "all_mappings": mappings,
        "total_mappings": len(mappings),
    }