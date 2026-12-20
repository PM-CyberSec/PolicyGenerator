"""Central configuration for the AI-Powered Security Policy Generator & Risk Pipeline.

Single source of truth for the 5-stage pipeline:
  1. Raw data upload & AI cleaning
  2. Python risk, probability & budget engine
  3. Compliance mapping (ISO 27001:2022, NIST CSF 2.0, Egyptian PDPL)
  4. Unified ISO policy pack generator
  5. Access testing, incident exercise & export

Only the three required frameworks are included. No EU AI Act, ISO 42001,
NIST AI RMF, or NIS2.
"""
from __future__ import annotations

import os
from pathlib import Path

# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
SAMPLE_DIR = DATA_DIR / "samples"
UPLOAD_DIR = DATA_DIR / "uploads"
EXPORT_DIR = BASE_DIR / "exports"
DB_PATH = DATA_DIR / "pipeline.db"

for _d in (DATA_DIR, SAMPLE_DIR, UPLOAD_DIR, EXPORT_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def _load_dotenv(path: Path) -> None:
    """Load a local ``.env`` without making python-dotenv mandatory.

    Real environment variables always win. Both ``GEMINI_API_KEY`` and the
    shorter ``GEMINI_KEY`` alias are accepted by the provider layer.
    """
    if not path.exists():
        return
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(path, override=False)
        return
    except Exception:
        pass
    # Minimal fallback parser (KEY=VALUE, # comments, optional quotes).
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, value)
    except OSError:
        return


_load_dotenv(BASE_DIR / ".env")

# --------------------------------------------------------------------------
# Application metadata
# --------------------------------------------------------------------------
APP_NAME = "AI Security Policy Generator & Risk Pipeline"
APP_VERSION = "2.1.0"
DEFAULT_ACTOR = "Student"  # local actor label; no login system
CURRENCY = "EGP"

# Upload / input limits
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB per file
SCENARIO_MAX_CHARS = 6000
SCENARIO_MIN_CHARS = 12

# --------------------------------------------------------------------------
# Risk scoring (5x5 matrix) — likelihood x impact, 1-5
# --------------------------------------------------------------------------
LIKELIHOOD_SCALE = {
    1: {"label": "Rare", "description": "May occur only in exceptional circumstances", "annual_probability": "< 10%"},
    2: {"label": "Unlikely", "description": "Could occur at some time", "annual_probability": "10 - 30%"},
    3: {"label": "Possible", "description": "Might occur at some time", "annual_probability": "30 - 60%"},
    4: {"label": "Likely", "description": "Will probably occur in most circumstances", "annual_probability": "60 - 90%"},
    5: {"label": "Almost Certain", "description": "Is expected to occur in most circumstances", "annual_probability": "> 90%"},
}

IMPACT_SCALE = {
    1: {"label": "Insignificant", "description": "Negligible harm; no lasting effect", "financial": "< EGP 10k"},
    2: {"label": "Minor", "description": "Limited harm; easily absorbed", "financial": "EGP 10k - 100k"},
    3: {"label": "Moderate", "description": "Significant harm; management attention required", "financial": "EGP 100k - 1M"},
    4: {"label": "Major", "description": "Severe harm; board / regulator involvement", "financial": "EGP 1M - 10M"},
    5: {"label": "Severe", "description": "Existential harm; threatens survival or licence to operate", "financial": "> EGP 10M"},
}

RISK_BANDS = [
    {"name": "Low", "min": 1, "max": 4, "color": "#2e7d32"},
    {"name": "Moderate", "min": 5, "max": 9, "color": "#f9a825"},
    {"name": "High", "min": 10, "max": 16, "color": "#ef6c00"},
    {"name": "Critical", "min": 17, "max": 25, "color": "#c62828"},
]

# --------------------------------------------------------------------------
# Control effectiveness & residual risk
# --------------------------------------------------------------------------
IMPLEMENTATION_FACTORS = {
    "Not Implemented": 0.0,
    "Partial": 0.5,
    "Implemented": 1.0,
}

EVIDENCE_QUALITY_WEIGHTS = {
    "None": 0.0,
    "Self-Declared": 0.5,
    "Observed": 0.8,
    "Verified": 1.0,
}

OPERATING_EFFECTIVENESS_FACTORS = {
    "Not Tested": 0.5,
    "Failed": 0.0,
    "Partially Effective": 0.5,
    "Effective": 1.0,
}

LIKELIHOOD_DAMPING = 0.6
IMPACT_DAMPING = 0.4

# --------------------------------------------------------------------------
# Budget (Stage 2): fictional control-selection budget
# --------------------------------------------------------------------------
DEFAULT_BUDGET_EGP = 30_000

# --------------------------------------------------------------------------
# Compliance (Stage 3): ONLY ISO 27001:2022, NIST CSF 2.0, Egyptian PDPL
# --------------------------------------------------------------------------
FRAMEWORKS = {
    "iso-27001": {
        "id": "iso-27001",
        "name": "ISO/IEC 27001:2022",
        "short": "ISO 27001",
        "description": "Information Security Management System (ISMS) requirements.",
        "source": "ISO/IEC 27001:2022",
    },
    "nist-csf": {
        "id": "nist-csf",
        "name": "NIST Cybersecurity Framework 2.0",
        "short": "NIST CSF 2.0",
        "description": "Govern, Identify, Protect, Detect, Respond, Recover functions.",
        "source": "NIST CSF 2.0 (2024)",
    },
    "eg-pdpl": {
        "id": "eg-pdpl",
        "name": "Egyptian Personal Data Protection Law (Law No. 151 of 2020)",
        "short": "Egyptian PDPL",
        "description": "Protection of personal data in Egypt.",
        "source": "Law No. 151 of 2020",
    },
}

# --------------------------------------------------------------------------
# Policy workflow (Stage 4)
# --------------------------------------------------------------------------
POLICY_STATUSES = ["Draft", "Reviewed", "Approved"]

# --------------------------------------------------------------------------
# Access control (Stage 5)
# --------------------------------------------------------------------------
ACCESS_ROLES_DEFAULT = ["Admin", "Manager", "Employee", "Auditor"]
ACCESS_RESOURCES_DEFAULT = [
    "Customer Data",
    "Financial Records",
    "HR Records",
    "System Config",
    "Audit Logs",
]

# --------------------------------------------------------------------------
# AI provider configuration
# --------------------------------------------------------------------------
# Optional remote AI. Set via environment variables; never required.
#   AI_PROVIDER=openai  -> OPENAI_API_KEY (optional OPENAI_MODEL, default gpt-4o-mini)
#   AI_PROVIDER=gemini  -> GEMINI_API_KEY  (optional GEMINI_MODEL, default gemini-2.5-flash)
#   AI_PROVIDER=local   -> offline deterministic cleaner (default; no key needed)
# AI NEVER computes risk, probability, or financial math.
#
# Scenario intake has its own provider switch. "auto" uses the first configured
# LLM (Gemini then OpenAI) and falls back to the deterministic heuristic.
#   AI_SCENARIO_PROVIDER=auto | gemini | openai | local | none
AI_PROVIDER = os.getenv("AI_PROVIDER", "local").strip().lower() or "local"
AI_SCENARIO_PROVIDER = (
    os.getenv("AI_SCENARIO_PROVIDER", "auto").strip().lower() or "auto"
)
AI_ENABLED = AI_PROVIDER != "none"
AI_TIMEOUT = int(os.getenv("AI_TIMEOUT", "60") or 60)
AI_MODEL = os.getenv("AI_MODEL", "").strip()

# Hard cap for the control-selection budget (protects the knapsack optimiser
# from pathological inputs). The UI default is EGP 30,000.
MAX_BUDGET_EGP = 100_000_000

# Upload limits are defined above; scenario limits are used by the API.


def risk_band(score: int) -> dict:
    """Return the risk band dict whose range contains ``score``."""
    for b in RISK_BANDS:
        if b["min"] <= score <= b["max"]:
            return b
    return RISK_BANDS[0] if score < RISK_BANDS[0]["min"] else RISK_BANDS[-1]