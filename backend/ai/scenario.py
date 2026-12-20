"""Scenario intake: turn a plain-language scenario into an asset inventory.

The user describes their organization in prose (size, sector, systems, data,
constraints). This module returns a unified Stage-1 schema:

    {organization, assets, data_flows, roles, risks, budget}

Two paths:

  * LLM path — if a remote provider is configured (``AI_SCENARIO_PROVIDER``
    defaults to ``auto``: Gemini then OpenAI), the scenario is sent with a
    strict JSON-only prompt. The response is normalised through the same
    deterministic cleaners as uploaded files, so stray types/ranges can never
    reach the risk engine.
  * Deterministic heuristic — keyword/sector/size/budget extraction plus a
    curated catalog of common assets, threats, roles and data flows. Used when
    no key is configured or the LLM call fails, so the feature always works
    offline.

AI proposes *inputs* only. All risk scores, probabilities, financials and
compliance mappings remain deterministic Python in ``backend/risk_engine``.
"""
from __future__ import annotations

import re

from .. import config
from . import schema
from .cleaner import normalize_schema
from .provider import extract_json, get_scenario_provider

# ---------------------------------------------------------------------------
# Curated catalogs (heuristic path)
# ---------------------------------------------------------------------------
_SECTOR_RULES = [
    ("Healthcare", ["clinic", "hospital", "medical", "health", "patient", "ehr",
                    "pharmacy", "doctor", "nurse", "radiology", "laboratory",
                    "diagnostic", "care home"]),
    ("Retail / E-Commerce", ["ecommerce", "e-commerce", "online store", "storefront",
                             "retail", "shop", "checkout", "cart", "marketplace",
                             "merchant"]),
    ("Financial Services", ["bank", "banking", "finance", "financial", "fintech",
                            "loan", "insurance", "investment", "wallet", "lending",
                            "ledger", "payments"]),
    ("Education", ["school", "university", "college", "student", "campus",
                   "learning", "academy", "school", "exam"]),
    ("Technology / SaaS", ["saas", "software", "platform", "startup", "tech",
                           "cloud", "api", "app", "product company"]),
    ("Public Sector", ["government", "ministry", "municipality", "public sector",
                       "agency", "authority"]),
    ("Logistics", ["logistics", "shipping", "delivery", "fleet", "supply chain",
                   "courier"]),
    ("Manufacturing", ["factory", "manufacturing", "production", "plant",
                       "industrial"]),
    ("Legal", ["law firm", "legal", "attorney", "lawyer", "notary"]),
    ("Hospitality", ["hotel", "restaurant", "hospitality", "resort", "travel"]),
    ("Non-profit", ["ngo", "non-profit", "nonprofit", "charity", "foundation"]),
]

# Each rule: keywords, asset template, risk template.
# asset = (name, type, department, classification, base_value_egp,
#          (cia_c, cia_i, cia_a), criticality)
# risk = (title, threat, vulnerability, likelihood, impact, exposure_factor, aro)
_ASSET_RULES = [
    {
        "key": "ehr",
        "keywords": ["patient record", "medical record", "ehr", "electronic health",
                     "patient data", "clinical system", "hospital", "clinic",
                     "healthcare", "doctor", "nurse", "pharmacy", "laboratory"],
        "asset": ("Electronic Health Records (EHR) Database", "Database", "IT",
                  "Confidential", 950000, ("High", "High", "High"), "Critical"),
        "risk": ("Unauthorised access to patient records",
                 "External attacker or malicious insider",
                 "Over-broad access and missing audit monitoring",
                 4, 5, 0.4, 0.6),
    },
    {
        "key": "patient_portal",
        "keywords": ["patient portal", "appointment", "booking app", "patient app",
                     "patient-facing"],
        "asset": ("Patient Portal & Appointment App", "Application", "Operations",
                  "Confidential", 250000, ("High", "Medium", "High"), "High"),
        "risk": ("Patient portal account takeover",
                 "Credential stuffing or phishing",
                 "Weak MFA and session management",
                 4, 4, 0.3, 0.8),
    },
    {
        "key": "pacs",
        "keywords": ["radiology", "imaging", "pacs", "scan", "x-ray", "mri", "ct scanner"],
        "asset": ("Medical Imaging (PACS) Server", "Server", "IT",
                  "Confidential", 700000, ("High", "High", "High"), "Critical"),
        "risk": ("Ransomware on medical imaging server",
                 "Phishing-led ransomware",
                 "Unpatched server and flat network",
                 3, 5, 0.5, 0.4),
    },
    {
        "key": "clinic_wifi",
        "keywords": ["wifi", "wi-fi", "wireless", "clinic network", "office network",
                     "local network", "lan"],
        "asset": ("Clinic / Office Wi-Fi & Network", "Network Device", "IT",
                  "Internal", 90000, ("Medium", "Medium", "High"), "High"),
        "risk": ("Man-in-the-middle on local network",
                 "Opportunistic attacker on shared network",
                 "Weak wireless encryption and no segmentation",
                 3, 4, 0.3, 0.7),
    },
    {
        "key": "endpoints",
        "keywords": ["laptop", "desktop", "endpoint", "workstation", "staff computer",
                     "employee computer", "pc"],
        "asset": ("Staff Endpoints & Laptops", "Endpoint", "IT",
                  "Internal", 240000, ("Medium", "Medium", "Medium"), "High"),
        "risk": ("Phishing-led ransomware on endpoints",
                 "Phishing campaign or malicious attachment",
                 "Missing EDR and inconsistent patching",
                 4, 4, 0.4, 0.9),
    },
    {
        "key": "email",
        "keywords": ["email", "m365", "microsoft 365", "office 365", "google workspace",
                     "outlook", "mailbox"],
        "asset": ("Corporate Email (M365 / Google Workspace)", "Cloud Service", "IT",
                  "Internal", 120000, ("Medium", "Medium", "Medium"), "Medium"),
        "risk": ("Business email compromise",
                 "Phishing or credential theft",
                 "No DMARC enforcement and weak MFA coverage",
                 4, 4, 0.3, 1.0),
    },
    {
        "key": "backup",
        "keywords": ["backup", "disaster recovery", "dr site", "archive", "offsite"],
        "asset": ("Backup Storage Appliance", "Physical", "IT",
                  "Restricted", 150000, ("High", "High", "High"), "Critical"),
        "risk": ("Backup theft or ransomware encryption",
                 "Attacker targeting backups after lateral movement",
                 "Backups online and untested restores",
                 2, 5, 0.5, 0.3),
    },
    {
        "key": "web_storefront",
        "keywords": ["ecommerce", "e-commerce", "storefront", "online store", "website",
                     "web shop", "marketplace", "web app"],
        "asset": ("Public Web Storefront", "Application", "Sales",
                  "Public", 300000, ("Low", "Medium", "High"), "High"),
        "risk": ("Web storefront defacement / DDoS",
                 "Hacktivist or competitor",
                 "No rate limiting or DDoS protection",
                 4, 3, 0.2, 1.0),
    },
    {
        "key": "payment",
        "keywords": ["payment", "card", "checkout", "pci", "transaction", "gateway",
                     "wallet", "billing"],
        "asset": ("Payment Gateway Service", "Application", "Finance",
                  "Restricted", 1200000, ("High", "High", "High"), "Critical"),
        "risk": ("Payment card data breach",
                 "External attacker exploiting payment API",
                 "Weak input validation and missing WAF",
                 4, 5, 0.4, 0.6),
    },
    {
        "key": "customer_db",
        "keywords": ["customer", "order", "crm", "client", "subscriber", "loyalty"],
        "asset": ("Customer & Orders Database", "Database", "IT",
                  "Confidential", 850000, ("High", "High", "High"), "Critical"),
        "risk": ("Customer PII leak",
                 "Malicious insider or over-broad access",
                 "Excessive access rights and no data masking",
                 3, 5, 0.3, 0.4),
    },
    {
        "key": "pii_archive",
        "keywords": ["pii", "personal data", "data archive", "records archive",
                     "sensitive records"],
        "asset": ("Personal Data Archive", "Data", "Operations",
                  "Confidential", 600000, ("High", "Medium", "Medium"), "High"),
        "risk": ("Insider data exfiltration",
                 "Malicious or careless insider",
                 "No DLP or download monitoring",
                 3, 5, 0.3, 0.4),
    },
    {
        "key": "analytics",
        "keywords": ["analytics", "marketing", "data warehouse", "reporting", "bi",
                     "business intelligence"],
        "asset": ("Analytics & Reporting Warehouse", "Database", "Marketing",
                  "Confidential", 400000, ("High", "Medium", "Low"), "Medium"),
        "risk": ("Re-identification of anonymised data",
                 "Researcher or insider correlating datasets",
                 "Weak de-identification controls",
                 2, 4, 0.3, 0.3),
    },
    {
        "key": "inventory",
        "keywords": ["inventory", "warehouse", "stock", "pos", "point of sale",
                     "order fulfilment", "fulfilment"],
        "asset": ("Inventory & POS System", "Application", "Operations",
                  "Internal", 250000, ("Medium", "High", "Medium"), "Medium"),
        "risk": ("Inventory data tampering / internal fraud",
                 "Internal fraud or unauthorised adjustment",
                 "No integrity checks on stock changes",
                 2, 3, 0.2, 0.3),
    },
    {
        "key": "core_banking",
        "keywords": ["core banking", "ledger", "accounting", "loan system",
                     "financial system", "bank"],
        "asset": ("Core Banking / Ledger Database", "Database", "Finance",
                  "Restricted", 1500000, ("High", "High", "High"), "Critical"),
        "risk": ("Unauthorised financial transaction",
                 "External attacker or privileged insider",
                 "Weak segregation of duties and transaction monitoring",
                 3, 5, 0.5, 0.4),
    },
    {
        "key": "bank_portal",
        "keywords": ["online banking", "mobile banking", "customer portal",
                     "fintech app", "wallet app"],
        "asset": ("Online Banking / Wallet Portal", "Application", "IT",
                  "Confidential", 800000, ("High", "High", "High"), "Critical"),
        "risk": ("Account takeover / API abuse",
                 "Credential stuffing and broken access control",
                 "Missing rate limits and weak MFA",
                 4, 5, 0.4, 0.8),
    },
    {
        "key": "hr_system",
        "keywords": ["hr system", "human resources", "employee records", "payroll",
                     "staff records", "hr database"],
        "asset": ("HR & Payroll System", "Application", "HR",
                  "Confidential", 300000, ("High", "High", "Medium"), "High"),
        "risk": ("Employee data breach / payroll fraud",
                 "Insider misuse or phishing",
                 "Excessive HR access and no approval workflow",
                 3, 4, 0.3, 0.4),
    },
    {
        "key": "student_system",
        "keywords": ["student records", "student information", "school", "university",
                     "college", "campus"],
        "asset": ("Student Information System", "Database", "Operations",
                  "Confidential", 500000, ("High", "Medium", "High"), "High"),
        "risk": ("Student records exposure",
                 "External attacker or insider",
                 "Weak access reviews and unencrypted exports",
                 3, 4, 0.3, 0.4),
    },
    {
        "key": "lms",
        "keywords": ["lms", "learning management", "e-learning", "course", "exam"],
        "asset": ("Learning Management System (LMS)", "Application", "Operations",
                  "Internal", 300000, ("Medium", "Medium", "High"), "Medium"),
        "risk": ("LMS account takeover / exam integrity",
                 "Student or external attacker",
                 "Shared accounts and weak assessment controls",
                 3, 4, 0.3, 0.6),
    },
    {
        "key": "cloud",
        "keywords": ["cloud", "aws", "azure", "gcp", "kubernetes", "s3", "bucket",
                     "iaas", "paas"],
        "asset": ("Cloud Infrastructure (IaaS / PaaS)", "Cloud Service", "IT",
                  "Confidential", 700000, ("High", "High", "High"), "Critical"),
        "risk": ("Cloud misconfiguration / exposed storage",
                 "External attacker scanning public endpoints",
                 "Missing IaC guardrails and public bucket policy",
                 4, 5, 0.5, 0.7),
    },
    {
        "key": "identity",
        "keywords": ["sso", "identity provider", "active directory", "okta",
                     "single sign-on", "login", "mfa"],
        "asset": ("Identity Provider (SSO / Active Directory)", "Cloud Service", "IT",
                  "Restricted", 400000, ("High", "High", "High"), "Critical"),
        "risk": ("Credential compromise / privilege escalation",
                 "Phishing or stolen session token",
                 "Weak conditional access and unmanaged admin accounts",
                 3, 5, 0.4, 0.5),
    },
    {
        "key": "vpn",
        "keywords": ["vpn", "remote access", "remote work", "remote desktop"],
        "asset": ("VPN / Remote Access Gateway", "Network Device", "IT",
                  "Confidential", 200000, ("High", "High", "High"), "High"),
        "risk": ("Remote access abuse",
                 "Stolen credentials or unpatched VPN appliance",
                 "No MFA on VPN and missing patch cadence",
                 3, 4, 0.3, 0.6),
    },
    {
        "key": "api",
        "keywords": ["api", "integration", "microservice", "api gateway",
                     "partner integration"],
        "asset": ("API Gateway", "Application", "IT",
                  "Confidential", 350000, ("High", "High", "High"), "High"),
        "risk": ("API injection / broken access control",
                 "External attacker probing public APIs",
                 "Missing schema validation and rate limiting",
                 4, 4, 0.3, 0.8),
    },
    {
        "key": "mobile",
        "keywords": ["mobile app", "ios", "android", "mobile application"],
        "asset": ("Mobile Application", "Application", "IT",
                  "Confidential", 250000, ("High", "Medium", "High"), "High"),
        "risk": ("Mobile app reverse engineering / token theft",
                 "Attacker with a rooted device or intercepted traffic",
                 "Insecure local storage and weak certificate pinning",
                 3, 4, 0.3, 0.5),
    },
    {
        "key": "cctv",
        "keywords": ["cctv", "camera", "physical security", "access control",
                     "badge", "building"],
        "asset": ("Physical Access Control & CCTV", "Physical", "Operations",
                  "Internal", 120000, ("Medium", "Medium", "High"), "Medium"),
        "risk": ("Unauthorised physical access",
                 "Tailgating or stolen badge",
                 "No visitor log or camera retention policy",
                 2, 4, 0.4, 0.3),
    },
    {
        "key": "server_room",
        "keywords": ["server room", "data center", "datacenter", "rack", "server rack"],
        "asset": ("Server Room / Data Centre", "Physical", "IT",
                  "Confidential", 500000, ("High", "High", "High"), "Critical"),
        "risk": ("Physical theft or environmental damage",
                 "Intruder, fire or power failure",
                 "Single power feed and weak physical controls",
                 2, 5, 0.5, 0.2),
    },
    {
        "key": "voip",
        "keywords": ["voip", "phone system", "call center", "call centre", "telephony"],
        "asset": ("VoIP / Call Centre System", "Network Device", "Customer Service",
                  "Internal", 100000, ("Medium", "Medium", "Medium"), "Medium"),
        "risk": ("VoIP fraud / toll abuse",
                 "External attacker exploiting exposed SIP",
                 "Default credentials and no call-fraud monitoring",
                 3, 3, 0.2, 0.5),
    },
    {
        "key": "documents",
        "keywords": ["document", "file share", "sharepoint", "google drive",
                     "contract", "shared drive"],
        "asset": ("Document Management / File Share", "Cloud Service", "Operations",
                  "Confidential", 200000, ("High", "Medium", "Medium"), "Medium"),
        "risk": ("Document leakage via oversharing",
                 "Careless sharing or external link exposure",
                 "No sensitivity labels or link expiry",
                 3, 4, 0.3, 0.6),
    },
    {
        "key": "erp",
        "keywords": ["erp", "sap", "oracle", "business management", "supply chain system"],
        "asset": ("ERP / Business Management System", "Application", "Operations",
                  "Confidential", 800000, ("High", "High", "High"), "Critical"),
        "risk": ("ERP fraud / unauthorised changes",
                 "Privileged insider or compromised integration account",
                 "Weak change approval and excessive admin roles",
                 3, 5, 0.4, 0.4),
    },
    {
        "key": "pos",
        "keywords": ["pos terminal", "point of sale", "cash register", "retail store"],
        "asset": ("POS Terminals", "Endpoint", "Sales",
                  "Confidential", 150000, ("High", "Medium", "Medium"), "High"),
        "risk": ("POS malware / card skimming",
                 "Attacker compromising a terminal or payment lane",
                 "Legacy OS and unmonitored cardholder flows",
                 3, 5, 0.4, 0.5),
    },
    {
        "key": "iot",
        "keywords": ["iot", "sensor", "smart device", "industrial control", "scada"],
        "asset": ("IoT Devices / Sensors", "Other", "Operations",
                  "Internal", 80000, ("Medium", "Medium", "Medium"), "Medium"),
        "risk": ("Insecure IoT device compromise",
                 "Botnet or opportunistic attacker",
                 "Default passwords and no firmware update process",
                 3, 3, 0.3, 0.6),
    },
    {
        "key": "website",
        "keywords": ["corporate website", "public website", "company website",
                     "marketing site"],
        "asset": ("Corporate Website", "Application", "Marketing",
                  "Public", 100000, ("Low", "Medium", "Medium"), "Medium"),
        "risk": ("Website defacement",
                 "Hacktivist or automated scanner",
                 "Outdated CMS and missing security headers",
                 3, 3, 0.2, 0.5),
    },
]

_BASELINE_KEYS = ["email", "endpoints", "customer_db", "backup", "website"]

_DEPARTMENT_OWNERS = {
    "IT": "IT Team",
    "HR": "HR Team",
    "Finance": "Finance Team",
    "Operations": "Operations Team",
    "Sales": "Sales Team",
    "Marketing": "Marketing Team",
    "Legal": "Legal Team",
    "Compliance": "Compliance Team",
    "Security": "Security Team",
    "Customer Service": "Customer Service Team",
    "Executive": "Executive Office",
    "Other": "Operations Team",
}

_DATA_ELEMENTS_BY_SECTOR = {
    "Healthcare": ["patient records", "diagnosis", "prescriptions"],
    "Retail / E-Commerce": ["order details", "customer contact", "payment token"],
    "Financial Services": ["account data", "transaction records", "identity data"],
    "Education": ["student records", "grades", "attendance"],
    "Technology / SaaS": ["tenant data", "usage logs", "account metadata"],
    "Public Sector": ["citizen records", "case notes", "identity data"],
}

_ROLE_TEMPLATES = {
    "Healthcare": [
        ("Doctor / Clinician", "Views and updates patient records within clinical need."),
        ("Data Protection Officer", "Oversees PDPL compliance, data subject requests and breach notifications."),
    ],
    "Financial Services": [
        ("Finance Manager", "Approves payments, reconciles accounts and reviews financial reports."),
        ("Data Protection Officer", "Oversees PDPL compliance, data subject requests and breach notifications."),
    ],
    "Retail / E-Commerce": [
        ("Customer Service Agent", "Views and updates customer orders and contact details."),
        ("Data Protection Officer", "Oversees PDPL compliance, data subject requests and breach notifications."),
    ],
    "Education": [
        ("Teacher / Instructor", "Accesses student records and course materials for assigned classes."),
        ("Data Protection Officer", "Oversees PDPL compliance, data subject requests and breach notifications."),
    ],
    "Technology / SaaS": [
        ("IT Security Officer", "Owns security controls, incident response and access reviews."),
        ("Data Protection Officer", "Oversees PDPL compliance, data subject requests and breach notifications."),
    ],
}

_GENERIC_ROLES = [
    ("Administrator", "Full system administration, user and configuration management."),
    ("Manager", "Business approvals, reporting and team oversight."),
    ("Employee", "Day-to-day access to business systems within least privilege."),
    ("Auditor", "Read-only access to logs, configurations and compliance records."),
]

_BASE_ROLES = [
    ("Administrator", "Full system administration, user and configuration management."),
    ("Manager", "Business approvals, reporting and team oversight."),
    ("Employee", "Day-to-day access to business systems within least privilege."),
    ("Auditor", "Read-only access to logs, configurations and compliance records."),
]

_SUPPORTED_TYPES = schema.ASSET_TYPES
_SUPPORTED_CLASSIFICATIONS = schema.CLASSIFICATION_LABELS
_SUPPORTED_CRITICALITY = schema.CRITICALITY_LABELS


# ---------------------------------------------------------------------------
# Text extraction helpers
# ---------------------------------------------------------------------------
def _has_keyword(text: str, keyword: str) -> bool:
    keyword = keyword.lower().strip()
    if not keyword:
        return False
    if " " in keyword or "-" in keyword:
        # Phrase match; allow a trailing plural 's' (e.g. "patient record").
        return re.search(r"(?<!\w)" + re.escape(keyword) + r"(?:s|es)?\b", text) is not None
    # Match singular/plural words (laptop/laptops, clinic/clinics, etc.).
    return re.search(r"\b" + re.escape(keyword) + r"(?:s|es)?\b", text) is not None


def _detect_sector(text: str) -> tuple[str, int]:
    best = ("General Business", 0)
    for sector, keywords in _SECTOR_RULES:
        score = sum(1 for kw in keywords if _has_keyword(text, kw))
        if score > best[1]:
            best = (sector, score)
    return best


def _detect_size(text: str) -> tuple[str, float, int | None]:
    match = re.search(
        r"(\d[\d,]*)\s*(?:employees|staff|people|workers|users|patients|students|"
        r"doctors|nurses|members|seats|headcount)",
        text,
        re.IGNORECASE,
    )
    if match:
        count = int(match.group(1).replace(",", ""))
        if count <= 25:
            return "Small", 0.6, count
        if count <= 250:
            return "Medium", 1.0, count
        return "Large", 1.8, count
    if re.search(r"\bsmall\b|\bstartup\b|\bboutique\b", text):
        return "Small", 0.6, None
    if re.search(r"\blarge\b|\benterprise\b|\bmulti-site\b|\bnational\b", text):
        return "Large", 1.8, None
    return "Medium", 1.0, None


def _detect_budget(text: str, size_label: str) -> tuple[float, list[str]]:
    assumptions: list[str] = []
    match = re.search(
        r"(?:control\s+|security\s+|annual\s+)?budget[^\d]{0,30}"
        r"([\d][\d,\.]*)\s*(k|m|million|thousand)?",
        text,
        re.IGNORECASE,
    )
    if match:
        raw = match.group(1).replace(",", "")
        try:
            value = float(raw)
            unit = (match.group(2) or "").lower()
            if unit in ("k", "thousand"):
                value *= 1_000
            elif unit in ("m", "million"):
                value *= 1_000_000
            snippet = text[max(0, match.start() - 12):match.end() + 12]
            if re.search(r"usd|\$", snippet, re.IGNORECASE):
                value *= 50
                assumptions.append("Converted a USD budget to EGP at 50 EGP/USD.")
            value = max(1_000.0, min(float(value), 10_000_000.0))
            return round(value, 2), assumptions
        except ValueError:
            pass
    default = {"Small": 15_000.0, "Medium": 30_000.0, "Large": 60_000.0}.get(
        size_label, 30_000.0
    )
    assumptions.append(
        f"No explicit budget found; assumed EGP {int(default):,} based on organization size."
    )
    return default, assumptions


def _detect_country(text: str) -> str:
    mapping = [
        ("Egypt", ["egypt", "cairo", "alexandria", "giza", "nile", "mansoura"]),
        ("United Arab Emirates", ["uae", "dubai", "abu dhabi", "sharjah"]),
        ("Saudi Arabia", ["saudi", "riyadh", "jeddah", "dammam"]),
        ("United Kingdom", ["uk", "london", "manchester", "britain"]),
        ("United States", ["usa", "united states", "new york", "california", "texas"]),
        ("Jordan", ["jordan", "amman"]),
        ("Qatar", ["qatar", "doha"]),
    ]
    for country, keywords in mapping:
        if any(_has_keyword(text, kw) for kw in keywords):
            return country
    return "Egypt"


def _detect_org_name(text: str) -> str | None:
    patterns = [
        r'["“]([A-Z][^"”]{1,60})["”]',
        r"\b(?:called|named)\s+([A-Z][A-Za-z0-9&.\-]*(?:\s+[A-Z][A-Za-z0-9&.\-]*){0,4})",
        r"\b([A-Z][A-Za-z0-9&.\-]*(?:\s+[A-Z][A-Za-z0-9&.\-]*){0,3})\s+"
        r"(?:is|operates|runs|provides|offers|manages)\b",
    ]
    stop = {"a", "an", "the", "this", "our", "we", "it", "they", "company",
            "organization", "organisation", "business", "scenario", "budget",
            "security", "staff", "employees", "students", "patients", "size",
            "sector", "country", "control", "annual", "total"}
    for pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        candidate = match.group(1).strip().rstrip(".,;:")
        words = candidate.split()
        if not words or words[0].lower() in stop:
            continue
        if len(candidate) < 2:
            continue
        if candidate.lower() in stop:
            continue
        return candidate
    return None


def _detect_description(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned[:500]


def _match_asset_rules(text: str) -> list[dict]:
    matched = []
    for rule in _ASSET_RULES:
        if any(_has_keyword(text, kw) for kw in rule["keywords"]):
            matched.append(rule)
    # Keep critical/high-value rules first if the scenario is broad.
    priority = {"ehr": 100, "payment": 95, "core_banking": 95, "bank_portal": 90,
                "cloud": 85, "customer_db": 80, "pacs": 80, "identity": 75}
    matched.sort(key=lambda r: (-priority.get(r["key"], 50), r["key"]))
    # Deduplicate (rules are unique by key, but be defensive).
    seen = set()
    unique = []
    for rule in matched:
        if rule["key"] not in seen:
            unique.append(rule)
            seen.add(rule["key"])
    return unique


def _rule_by_key(key: str) -> dict | None:
    for rule in _ASSET_RULES:
        if rule["key"] == key:
            return rule
    return None


def _scale_value(value: float, factor: float) -> float:
    return round(max(10_000.0, value * factor) / 1000.0) * 1000.0


def _triple_for_aro(aro: float) -> list[float]:
    lo = max(0.05, round(aro * 0.5, 2))
    hi = max(lo + 0.1, round(aro * 1.5, 2))
    return [lo, round(aro, 2), hi]


def _triple_for_loss(value: float) -> list[float]:
    base = max(10_000.0, value)
    return [round(base * 0.05, 2), round(base * 0.2, 2), round(base * 0.5, 2)]


def _build_assets_and_risks(rules: list[dict], factor: float) -> tuple[list[dict], list[dict]]:
    assets: list[dict] = []
    risks: list[dict] = []
    for index, rule in enumerate(rules, start=1):
        name, atype, dept, classification, value, cia, criticality = rule["asset"]
        asset = {
            "id": f"A-{index:03d}",
            "name": name,
            "type": atype,
            "owner": _DEPARTMENT_OWNERS.get(dept, "Operations Team"),
            "department": dept,
            "classification": classification,
            "value_egp": _scale_value(value, factor),
            "cia_c": cia[0],
            "cia_i": cia[1],
            "cia_a": cia[2],
            "criticality": criticality,
        }
        assets.append(asset)

        title, threat, vuln, likelihood, impact, exposure, aro = rule["risk"]
        risks.append({
            "id": f"R-{len(risks) + 1:03d}",
            "title": title,
            "asset_id": asset["id"],
            "threat": threat,
            "vulnerability": vuln,
            "likelihood": likelihood,
            "impact": impact,
            "exposure_factor": exposure,
            "aro": aro,
            "lef": _triple_for_aro(aro),
            "lm": _triple_for_loss(asset["value_egp"]),
            "existing_controls": [],
        })
    return assets, risks


def _asset_lookup(assets: list[dict]) -> dict[str, dict]:
    by_name = {a["name"].lower(): a for a in assets}
    out = {}
    for rule in _ASSET_RULES:
        name = rule["asset"][0].lower()
        if name in by_name:
            out[rule["key"]] = by_name[name]
    return out


def _build_data_flows(assets: list[dict], sector: str) -> list[dict]:
    lookup = _asset_lookup(assets)
    elements = _DATA_ELEMENTS_BY_SECTOR.get(
        sector, ["business records", "customer data", "transaction data"]
    )
    candidates: list[tuple[str, str, list[str], str]] = []

    def add(source_key: str, dest_key: str, data: list[str], protocol: str) -> None:
        src = lookup.get(source_key)
        dst = lookup.get(dest_key)
        if src and dst and src["name"] != dst["name"]:
            candidates.append((src["name"], dst["name"], data, protocol))

    app_keys = [k for k in ("web_storefront", "bank_portal", "patient_portal",
                            "api", "mobile", "erp", "lms", "student_system")
                if k in lookup]
    db_keys = [k for k in ("customer_db", "ehr", "core_banking", "hr_system",
                           "pii_archive", "analytics", "pacs", "student_system")
               if k in lookup]

    for app_key in app_keys[:2]:
        for db_key in db_keys[:2]:
            add(app_key, db_key, elements, "HTTPS / TLS 1.2+")
    add("web_storefront", "payment", ["card number", "billing address", "order items"],
        "HTTPS / TLS 1.2+")
    add("payment", "core_banking", ["payment token", "amount", "merchant id"],
        "Internal API / mTLS")
    add("payment", "customer_db", ["payment token", "order id"], "Internal API / mTLS")
    add("identity", "cloud", ["authentication assertions", "session tokens"],
        "OIDC / SAML")
    add("email", "endpoints", ["email messages", "attachments"], "SMTP / TLS")
    for db_key in db_keys[:2]:
        add(db_key, "backup", ["encrypted backups", "snapshots"], "Encrypted backup")
    add("api", "customer_db", elements, "HTTPS / mTLS")

    flows = []
    seen = set()
    for source, dest, data, protocol in candidates:
        key = (source, dest)
        if key in seen:
            continue
        seen.add(key)
        flows.append({
            "id": f"DF-{len(flows) + 1:03d}",
            "name": f"{source} -> {dest}",
            "source": source,
            "destination": dest,
            "data_elements": data,
            "protocol": protocol,
        })
        if len(flows) >= 6:
            break
    return flows


def _build_roles(sector: str, assets: list[dict]) -> list[dict]:
    role_defs: list[tuple[str, str]] = list(_BASE_ROLES)
    for name, description in _ROLE_TEMPLATES.get(sector, []):
        role_defs.append((name, description))
    if any(a["criticality"] in ("High", "Critical") for a in assets):
        role_defs.append((
            "IT Security Officer",
            "Owns security controls, incident response and access reviews.",
        ))
    if any(a["classification"] in ("Confidential", "Secret", "Restricted")
           for a in assets):
        role_defs.append((
            "Data Protection Officer",
            "Oversees PDPL compliance, data subject requests and breach notifications.",
        ))

    roles = []
    seen = set()
    for name, description in role_defs:
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        roles.append({
            "id": f"ROLE-{len(roles) + 1:03d}",
            "name": name,
            "description": description,
        })
        if len(roles) >= 7:
            break
    return roles


# ---------------------------------------------------------------------------
# Heuristic entry point
# ---------------------------------------------------------------------------
def _heuristic_scenario(scenario: str, org_hint: str | None = None,
                        budget_egp: float | None = None) -> dict:
    text = scenario.lower()
    sector, sector_score = _detect_sector(text)
    size_label, size_factor, headcount = _detect_size(scenario)
    country = _detect_country(scenario)
    org_name = (org_hint or "").strip() or _detect_org_name(scenario) or (
        f"{sector} Organization" if sector != "General Business"
        else "Scenario Organization"
    )
    budget, budget_assumptions = _detect_budget(scenario, size_label)
    if budget_egp is not None:
        try:
            budget = max(1_000.0, min(float(budget_egp), float(config.MAX_BUDGET_EGP)))
            budget_assumptions = ["Used the budget supplied by the user."]
        except (TypeError, ValueError):
            pass

    rules = _match_asset_rules(text)
    matched_count = len(rules)
    if not rules:
        rules = [r for key in _BASELINE_KEYS if (r := _rule_by_key(key))]
    elif len(rules) < 3:
        existing = {r["key"] for r in rules}
        for key in _BASELINE_KEYS:
            if key not in existing:
                rule = _rule_by_key(key)
                if rule:
                    rules.append(rule)
                    existing.add(key)
            if len(rules) >= 3:
                break
    rules = rules[:12]

    assets, risks = _build_assets_and_risks(rules, size_factor)
    flows = _build_data_flows(assets, sector)
    roles = _build_roles(sector, assets)

    size_text = size_label
    if headcount:
        size_text = f"{size_label} ({headcount} people)"
    organization = {
        "name": org_name,
        "sector": sector,
        "description": _detect_description(scenario),
        "country": country,
        "size": size_text,
        "budget_egp": budget,
    }

    assumptions = [
        f"Detected sector: {sector}" + (f" ({sector_score} keyword matches)." if sector_score else "."),
        f"Inferred organization size: {size_text}.",
        f"Assumed country: {country}.",
        f"Inferred {len(assets)} asset(s) and {len(risks)} risk input(s) from the scenario.",
    ]
    assumptions.extend(budget_assumptions)
    assumptions.append(
        "Asset values, likelihood, impact and exposure factor are conservative "
        "planning estimates. Review and adjust them before approval."
    )

    data = {
        "organization": organization,
        "assets": assets,
        "data_flows": flows,
        "roles": roles,
        "risks": risks,
        "budget": {"total_egp": budget, "currency": "EGP"},
    }
    normalized = normalize_schema(data, org_hint=org_name, synthesize_risks=False)
    # Preserve the descriptive size label rather than dropping it.
    normalized["organization"]["size"] = size_text
    confidence = 0.45 + (0.04 * min(matched_count, 10))
    if sector != "General Business":
        confidence += 0.08
    if headcount:
        confidence += 0.08
    if budget_assumptions and "No explicit budget" not in budget_assumptions[0]:
        confidence += 0.06
    confidence = round(min(0.95, max(0.35, confidence)), 2)

    return {
        "schema": normalized,
        "assumptions": assumptions,
        "confidence": confidence,
        "matched_assets": matched_count,
    }


# ---------------------------------------------------------------------------
# LLM entry point
# ---------------------------------------------------------------------------
_SCENARIO_SYSTEM_PROMPT = (
    "You are a senior information-security architect. Read the organization "
    "scenario and infer a realistic, minimal but complete asset inventory for "
    "a security risk assessment. "
    "Return ONLY one JSON object with exactly these top-level keys: "
    "organization, assets, data_flows, roles, risks, budget. "
    "organization: {name, sector, description, country, size, budget_egp}. "
    "assets[]: {id, name, type, owner, department, classification, value_egp, "
    "cia_c, cia_i, cia_a, criticality}. "
    "type must be one of Server, Database, Application, Endpoint, Network Device, "
    "Cloud Service, People, Data, Physical, Other. "
    "classification one of Public, Internal, Confidential, Secret, Restricted. "
    "criticality one of Low, Medium, High, Critical. cia_* one of Low, Medium, High. "
    "risks[]: {id, title, asset_id, threat, vulnerability, likelihood integer 1-5, "
    "impact integer 1-5, exposure_factor 0-1, aro number >= 0, existing_controls:[]}. "
    "data_flows[]: {id, name, source, destination, data_elements:[], protocol}. "
    "roles[]: {id, name, description}. "
    "budget: {total_egp, currency:'EGP'}. "
    "Use EGP for all monetary values. Every risk.asset_id must reference an asset id. "
    "Do not compute risk scores, SLE, ALE, probabilities, control effectiveness or "
    "compliance mappings; only provide the input estimates. "
    "If the scenario is vague, make reasonable, conservative assumptions. "
    "Return JSON only, with no markdown fences or commentary."
)


def _merge_llm_with_heuristic(llm_schema: dict, heuristic: dict) -> tuple[dict, list[str]]:
    """Fill gaps in an LLM inventory with deterministic heuristic pieces."""
    merged = dict(llm_schema)
    warnings: list[str] = []

    # Organization metadata: keep LLM values, fill blanks from heuristic.
    org = dict(merged.get("organization") or {})
    fallback_org = heuristic["schema"]["organization"]
    for key in ("name", "sector", "description", "country", "size"):
        if not org.get(key) or (key == "name" and org.get(key) == "Organization"):
            org[key] = fallback_org.get(key, "")
    if not org.get("budget_egp"):
        org["budget_egp"] = fallback_org.get("budget_egp", 30000)
    merged["organization"] = org

    # Assets: merge missing heuristic assets (by name) up to the 12-asset cap.
    assets = list(merged.get("assets") or [])
    existing_names = {a.get("name", "").strip().lower() for a in assets}
    existing_ids = {a.get("id") for a in assets}
    for asset in heuristic["schema"]["assets"]:
        if len(assets) >= 12:
            break
        if asset["name"].strip().lower() in existing_names:
            continue
        cloned = dict(asset)
        new_id = cloned["id"]
        n = len(assets) + 1
        while new_id in existing_ids:
            new_id = f"A-{n:03d}"
            n += 1
        cloned["id"] = new_id
        existing_ids.add(new_id)
        existing_names.add(cloned["name"].strip().lower())
        assets.append(cloned)
        warnings.append(f"Added '{cloned['name']}' from the deterministic asset catalog.")
    merged["assets"] = assets

    # Risks: keep LLM risks; add heuristic risks for assets that lack one.
    risks = list(merged.get("risks") or [])
    covered_assets = {r.get("asset_id") for r in risks}
    heur_by_name = {}
    for asset in heuristic["schema"]["assets"]:
        heur_by_name[asset["name"].strip().lower()] = asset
    for asset in assets:
        if len(risks) >= 12:
            break
        if asset.get("id") in covered_assets:
            continue
        # Find a matching heuristic risk by asset name, else synthesize.
        source_asset = heur_by_name.get(asset.get("name", "").strip().lower())
        match = None
        if source_asset:
            for hrisk in heuristic["schema"]["risks"]:
                if hrisk.get("asset_id") == source_asset.get("id"):
                    match = dict(hrisk)
                    break
        if match:
            match["asset_id"] = asset["id"]
        else:
            value = asset.get("value_egp") or 100000.0
            lik = 4 if asset.get("criticality") in ("High", "Critical") else 3
            imp = 5 if asset.get("criticality") == "Critical" else 4
            match = {
                "title": f"Compromise of {asset.get('name', 'asset')}",
                "asset_id": asset["id"],
                "threat": "Unauthorized access or data breach",
                "vulnerability": "Insufficient safeguards",
                "likelihood": lik,
                "impact": imp,
                "exposure_factor": round(min(1.0, 0.1 * lik), 2),
                "aro": round(max(0.1, (lik - 1) * 0.25), 2),
                "lef": _triple_for_aro(max(0.1, (lik - 1) * 0.25)),
                "lm": _triple_for_loss(value),
                "existing_controls": [],
            }
        existing_risk_ids = {r.get("id") for r in risks}
        next_id = len(risks) + 1
        while f"R-{next_id:03d}" in existing_risk_ids:
            next_id += 1
        match["id"] = f"R-{next_id:03d}"
        risks.append(match)
        covered_assets.add(asset.get("id"))
    merged["risks"] = risks

    # Flows and roles: fill only when the LLM omitted them.
    if not merged.get("data_flows"):
        merged["data_flows"] = heuristic["schema"]["data_flows"]
    if not merged.get("roles"):
        merged["roles"] = heuristic["schema"]["roles"]

    # Budget consistency.
    budget = dict(merged.get("budget") or {})
    if not budget.get("total_egp"):
        budget["total_egp"] = org.get("budget_egp", 30000)
    budget["currency"] = "EGP"
    merged["budget"] = budget
    merged["organization"]["budget_egp"] = budget["total_egp"]
    return merged, warnings


def _llm_scenario(provider, scenario: str, org_hint: str | None) -> dict | None:
    user = (
        "Scenario:\n" + scenario.strip() +
        "\n\nOrganization name hint: " + (org_hint or "infer from the scenario")
    )
    try:
        text = provider.generate(_SCENARIO_SYSTEM_PROMPT, user, json_mode=True)
    except Exception:
        return None
    data = extract_json(text)
    if not isinstance(data, dict):
        return None
    normalized = normalize_schema(data, org_hint=org_hint, synthesize_risks=True)
    if not normalized.get("assets"):
        return None
    return normalized


def intuit_scenario(scenario: str, org_hint: str | None = None,
                    budget_egp: float | None = None,
                    allow_llm: bool = True,
                    provider=None) -> dict:
    """Infer assets and related entities from a natural-language scenario.

    Returns a dict with ``schema``, ``provider``, ``source`` (``llm`` or
    ``heuristic``), ``assumptions``, ``confidence``, ``warnings``, ``problems``
    and the original ``scenario``.
    """
    scenario_text = (scenario or "").strip()
    heuristic = _heuristic_scenario(scenario_text, org_hint=org_hint,
                                    budget_egp=budget_egp)
    base_result = {
        "scenario": scenario_text,
        "provider": "local",
        "source": "heuristic",
        "schema": heuristic["schema"],
        "assumptions": heuristic["assumptions"],
        "confidence": heuristic["confidence"],
        "warnings": [],
        "problems": schema.validate_schema(heuristic["schema"]),
    }

    if not allow_llm:
        return base_result

    llm_provider = provider or get_scenario_provider()
    if not llm_provider.supports_llm:
        base_result["warnings"].append(
            "No LLM key configured; used the offline deterministic heuristic."
        )
        return base_result

    try:
        llm_schema = _llm_scenario(llm_provider, scenario_text, org_hint)
    except Exception as exc:  # defensive: provider should already catch
        llm_schema = None
        base_result["warnings"].append(f"LLM inference failed: {type(exc).__name__}: {exc}")

    if llm_schema is None:
        base_result["warnings"].append(
            "LLM returned no usable JSON; used the offline deterministic heuristic."
        )
        return base_result

    merged, merge_warnings = _merge_llm_with_heuristic(llm_schema, heuristic)
    merged = normalize_schema(merged, org_hint=org_hint, synthesize_risks=True)
    # LLMs sometimes invent implausible budgets; cap them at the API limit.
    llm_budget = (merged.get("budget") or {}).get("total_egp")
    if llm_budget is not None and llm_budget > config.MAX_BUDGET_EGP:
        merged["budget"]["total_egp"] = float(config.MAX_BUDGET_EGP)
        merged["organization"]["budget_egp"] = float(config.MAX_BUDGET_EGP)
        base_result["warnings"].append(
            f"Capped the inferred budget at EGP {config.MAX_BUDGET_EGP:,}."
        )
    # Preserve the original scenario description if the model omitted it.
    if not merged["organization"].get("description") or \
            merged["organization"]["description"] == "Scenario Organization":
        merged["organization"]["description"] = _detect_description(scenario_text)
    if org_hint and not merged["organization"].get("name"):
        merged["organization"]["name"] = org_hint
    problems = schema.validate_schema(merged)
    assumptions = [
        f"Inferred by {llm_provider.name} ({llm_provider.model}) from the scenario text."
    ] + heuristic["assumptions"][:3] + merge_warnings
    return {
        "scenario": scenario_text,
        "provider": llm_provider.name,
        "source": "llm",
        "schema": merged,
        "assumptions": assumptions,
        "confidence": max(heuristic["confidence"], 0.75),
        "warnings": base_result["warnings"],
        "problems": problems,
    }


# ---------------------------------------------------------------------------
# Example prompts for the UI
# ---------------------------------------------------------------------------
SCENARIO_EXAMPLES = [
    {
        "title": "Private hospital",
        "text": (
            "A 40-bed private hospital in Cairo called NileCare with 120 staff. "
            "It runs an electronic health records (EHR) system, a radiology PACS "
            "server, a patient appointment portal, clinic Wi-Fi, staff laptops, "
            "a backup appliance and Microsoft 365 email. Budget is 45,000 EGP."
        ),
    },
    {
        "title": "E-commerce store",
        "text": (
            "An online electronics store in Egypt called NileCart with 30 employees. "
            "It has a public web storefront, a mobile app, a payment gateway, a "
            "customer orders database, warehouse inventory system and marketing "
            "analytics. Security budget is 30,000 EGP."
        ),
    },
    {
        "title": "Fintech startup",
        "text": (
            "A fintech startup in Dubai with 25 employees offering a mobile wallet. "
            "It hosts its platform on AWS, uses an identity provider for SSO, has a "
            "core ledger database, an API gateway and partner integrations. "
            "Security budget is 50,000 EGP."
        ),
    },
    {
        "title": "University",
        "text": (
            "A university campus with 5,000 students and 300 staff. It uses a student "
            "information system, a learning management system (LMS), campus Wi-Fi, "
            "staff laptops and email. It also stores student records and exam results. "
            "Budget is 60,000 EGP."
        ),
    },
]


def scenario_examples() -> list[dict]:
    return [dict(item) for item in SCENARIO_EXAMPLES]
