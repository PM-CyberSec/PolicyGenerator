"""Control catalog and budget-based control selection (Stage 2).

A fixed catalog of realistic security controls, each with an EGP cost, an
effectiveness credit (0-1), the risk themes it addresses, and its ISO 27001 /
NIST CSF / PDPL references. The Stage-2 engine scores each control's value as
``effectiveness * (sum of inherent scores of the risks it addresses)`` and then
runs a 0/1 knapsack to pick the best set within the EGP 30,000 budget.
"""
from __future__ import annotations

# Risk themes are inferred from keywords in a risk's title/threat/vulnerability.
_THEME_KEYWORDS = {
    "web": ["web", "injection", "sqli", "ddos", "deface", "storefront", "api", "portal"],
    "payment": ["payment", "card", "pci", "fraud", "transaction", "billing", "refund"],
    "data": ["pii", "leak", "insider", "breach", "records", "archive", "confidential",
             "unauthorised access", "unauthorized access", "medical"],
    "endpoint": ["ransomware", "malware", "phishing", "endpoint", "laptop", "email", "virus"],
    "integrity": ["tamper", "integrity", "inventory", "stock", "fraudulent"],
    "physical": ["physical", "theft", "stolen", "facilities", "server room"],
    "availability": ["outage", "downtime", "availability", "ddos", "backup"],
}

# The control catalog. cost is in EGP. effectiveness is a 0-1 credit.
CONTROL_CATALOG = [
    {"id": "C-01", "name": "Web Application Firewall (WAF)", "category": "Preventive",
     "cost": 8000, "effectiveness": 0.75, "themes": ["web"],
     "iso": ["A.8.20", "A.8.21", "A.8.22"], "nist": ["PR.PS-05", "DE.CF-07"],
     "pdpl": ["Art. 7"],
     "description": "Filters malicious web traffic and blocks injection/DDoS attacks."},
    {"id": "C-02", "name": "Web Vulnerability Scanning & Patching", "category": "Preventive",
     "cost": 5000, "effectiveness": 0.6, "themes": ["web"],
     "iso": ["A.8.8", "A.8.29"], "nist": ["ID.RA-01", "PR.PS-02"],
     "pdpl": ["Art. 7"],
     "description": "Regular scanning and timely patching of web-facing systems."},
    {"id": "C-03", "name": "Data Loss Prevention (DLP) & Masking", "category": "Preventive",
     "cost": 7000, "effectiveness": 0.7, "themes": ["data"],
     "iso": ["A.8.10", "A.8.11", "A.8.12"], "nist": ["PR.DS-01", "PR.DS-05"],
     "pdpl": ["Art. 5", "Art. 7", "Art. 12"],
     "description": "Masks and monitors sensitive personal data to prevent leaks."},
    {"id": "C-04", "name": "Privileged Access Management (PAM)", "category": "Preventive",
     "cost": 9000, "effectiveness": 0.8, "themes": ["data", "payment"],
     "iso": ["A.5.15", "A.8.2", "A.8.3"], "nist": ["PR.AA-01", "PR.AA-05"],
     "pdpl": ["Art. 5", "Art. 7"],
     "description": "Restricts and monitors privileged access to sensitive systems."},
    {"id": "C-05", "name": "Endpoint Detection & Response (EDR)", "category": "Detective",
     "cost": 6500, "effectiveness": 0.7, "themes": ["endpoint"],
     "iso": ["A.8.7", "A.8.16"], "nist": ["DE.CM-01", "DE.AE-02"],
     "pdpl": ["Art. 7"],
     "description": "Detects and responds to malware, ransomware and phishing on endpoints."},
    {"id": "C-06", "name": "Security Awareness & Phishing Training", "category": "Preventive",
     "cost": 3000, "effectiveness": 0.5, "themes": ["endpoint", "data"],
     "iso": ["A.6.3", "A.7.2.2"], "nist": ["PR.AT-01", "PR.AT-02"],
     "pdpl": ["Art. 7"],
     "description": "Trains staff to recognise phishing and handle data securely."},
    {"id": "C-07", "name": "Encrypted Offsite Backups", "category": "Corrective",
     "cost": 4500, "effectiveness": 0.65, "themes": ["availability", "endpoint", "physical"],
     "iso": ["A.8.13", "A.8.14"], "nist": ["PR.DS-11", "RC.RP-01"],
     "pdpl": ["Art. 7"],
     "description": "Maintains encrypted, tested backups to recover from ransomware/loss."},
    {"id": "C-08", "name": "Payment Tokenization & PCI Controls", "category": "Preventive",
     "cost": 8500, "effectiveness": 0.85, "themes": ["payment"],
     "iso": ["A.8.24", "A.8.11"], "nist": ["PR.DS-01", "PR.AA-05"],
     "pdpl": ["Art. 5", "Art. 12"],
     "description": "Tokenizes card data and enforces PCI DSS-aligned controls."},
    {"id": "C-09", "name": "Database Integrity Monitoring", "category": "Detective",
     "cost": 4000, "effectiveness": 0.55, "themes": ["integrity", "data"],
     "iso": ["A.8.16", "A.8.15"], "nist": ["DE.CM-09", "PR.PS-01"],
     "pdpl": ["Art. 7"],
     "description": "Monitors database changes and flags unauthorised modifications."},
    {"id": "C-10", "name": "Physical Security & CCTV", "category": "Preventive",
     "cost": 3500, "effectiveness": 0.5, "themes": ["physical"],
     "iso": ["A.7.1", "A.7.4"], "nist": ["PR.AA-06"],
     "pdpl": ["Art. 7"],
     "description": "Controls physical access to facilities and server rooms with CCTV."},
    {"id": "C-11", "name": "Centralised Logging & SIEM", "category": "Detective",
     "cost": 7500, "effectiveness": 0.7, "themes": ["data", "web", "endpoint", "integrity"],
     "iso": ["A.8.15", "A.8.16"], "nist": ["DE.AE-03", "DE.CM-01"],
     "pdpl": ["Art. 7"],
     "description": "Collects and correlates logs for detection and investigation."},
    {"id": "C-12", "name": "Incident Response Plan & Retainer", "category": "Corrective",
     "cost": 5000, "effectiveness": 0.6, "themes": ["data", "endpoint", "web", "availability"],
     "iso": ["A.5.24", "A.5.26"], "nist": ["RS.MA-01", "RS.RP-01"],
     "pdpl": ["Art. 14", "Art. 15"],
     "description": "Documented response plan and retainer to contain and recover from incidents."},
]


def infer_themes(risk: dict) -> set[str]:
    """Infer risk themes from its title/threat/vulnerability text."""
    blob = " ".join(str(risk.get(k, "")) for k in ("title", "threat", "vulnerability")).lower()
    themes = set()
    for theme, kws in _THEME_KEYWORDS.items():
        if any(kw in blob for kw in kws):
            themes.add(theme)
    return themes or {"general"}


def build_candidates(risks: list[dict], catalog=None) -> list[dict]:
    """Score each catalog control against the given risks.

    value = effectiveness * (sum of inherent scores of addressed risks)
    """
    catalog = catalog or CONTROL_CATALOG
    # Precompute each risk's inherent score and themes.
    scored_risks = []
    for r in risks:
        lik = r.get("likelihood") or 3
        imp = r.get("impact") or 3
        scored_risks.append({"id": r.get("id"), "score": lik * imp,
                             "themes": infer_themes(r)})

    candidates = []
    for c in catalog:
        addressed = [sr for sr in scored_risks
                     if set(c["themes"]) & sr["themes"]]
        risk_score_sum = sum(sr["score"] for sr in addressed)
        value = round(c["effectiveness"] * risk_score_sum, 2)
        candidates.append({
            "id": c["id"],
            "name": c["name"],
            "category": c["category"],
            "cost": c["cost"],
            "effectiveness": c["effectiveness"],
            "value": value,
            "risk_ids": [sr["id"] for sr in addressed],
            "iso": c["iso"],
            "nist": c["nist"],
            "pdpl": c["pdpl"],
            "description": c["description"],
        })
    return candidates


def select_controls(risks: list[dict], budget: float) -> dict:
    """Select the optimal control set within the budget (Stage 2 optimizer)."""
    from ..risk_engine import financial
    candidates = build_candidates(risks)
    result = financial.optimize_control_selection(candidates, budget)
    # Attach full control details to each chosen control.
    by_id = {c["id"]: c for c in candidates}
    for ch in result["chosen"]:
        ch.update({k: by_id[ch["id"]][k] for k in
                   ("category", "effectiveness", "risk_ids", "iso", "nist",
                    "pdpl", "description")})
    return result