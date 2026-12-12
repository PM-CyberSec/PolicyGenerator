# AI Security Policy Generator & Risk Pipeline

An academic, end-to-end pipeline that turns one organization's raw data into a
tailored, ISO-aligned **Security Policy Pack**. Same tool + different raw data =
a different, fully recalculated policy pack.

Built with **Python FastAPI + SQLite** backend and **vanilla HTML/CSS/JS**
frontend. No React, no Docker, no login.

## The 5-Stage Pipeline

1. **Data Upload & AI Cleaning** — upload JSON/CSV/XLSX/TXT/PDF/DOCX/YAML.
   An optional AI provider (OpenAI / Gemini) or a built-in **deterministic
   offline cleaner** structures the messy data into ONE unified schema
   (Organization, Assets, Data Flows, Roles, Risks, Budget). A human reviews
   and approves the schema.
2. **Risk & Probability Engine** — deterministic Python computes the 5×5 risk
   matrix, likelihood/impact, Poisson / PERT / Monte Carlo probability, and
   financial risk (SLE, ARO, ALE), then selects the optimal set of controls
   within the **EGP 30,000** budget (0/1 knapsack).
3. **Compliance Mapping** — maps risks and chosen controls to **ISO/IEC
   27001:2022**, **NIST CSF 2.0**, and **Egyptian PDPL (Law 151/2020)** with
   traceable, evidence-backed mappings (minimum 6).
4. **Policy Pack Generator** — generates 1 High-Level Information Security
   Policy, 2 supporting policies chosen from the org's top risks, and 1
   operational procedure. Each has Owner, Scope, Policy Statements, Related
   Risks/Controls, ISO/PDPL references, KPIs, and a human review status
   (Draft → Reviewed → Approved).
5. **Access Tests, Incident & Export** — an editable 4×5 access-control matrix
   (4 roles × 5 resources, 3 logic rules) with 6 automated Pass/Fail tests, a
   mock incident-response timeline, a 5-question awareness quiz, and an export
   engine (DOCX, PDF, XLSX, JSON).

> Only ISO 27001, NIST CSF 2.0 and Egyptian PDPL are included. There is **no**
> EU AI Act, ISO 42001, NIST AI RMF, or NIS2.

## Quick Start

### Prerequisites
- Python 3.11+

### Install & run
```bash
pip install -r requirements.txt
python run.py
```
Open http://127.0.0.1:8000 — no login required.

### Try it
On the **Overview** tab, click **NileCart E-Commerce** or **NileCare Clinics**
to load a sample, or upload your own files on the **Data Upload & AI Cleaning**
tab. Switching organizations recalculates every risk number and generates a
different policy pack.

### Tests
```bash
python -m pytest tests/ -v
```

## Optional AI provider
Set an environment variable to use a real LLM for cleaning/drafting (offline
deterministic cleaner is used otherwise, and always as a fallback):

```bash
# Windows PowerShell
$env:AI_PROVIDER="openai"; $env:OPENAI_API_KEY="sk-..."
# or
$env:AI_PROVIDER="gemini"; $env:GEMINI_API_KEY="..."
```

AI is used ONLY for cleaning/structuring data and drafting policy text. It
**never** computes risk scores, probabilities, financial math, or compliance
scores — those are always deterministic Python in `backend/risk_engine/`.

## Project Structure

```
AI_Policy_Generator/
├── backend/
│   ├── main.py               # FastAPI app (pipeline endpoints)
│   ├── config.py             # Configuration (frameworks, scales, budget)
│   ├── database.py           # SQLite state store
│   ├── ai/                   # Provider (OpenAI/Gemini/local) + schema + cleaner
│   │   ├── provider.py       #   AI provider + deterministic fallback
│   │   ├── schema.py         #   Unified JSON schema + aliases
│   │   ├── extract.py        #   File extraction (csv/json/yaml/txt/pdf/docx/xlsx)
│   │   └── cleaner.py        #   Raw -> unified schema
│   ├── risk_engine/          # Pure-Python math (scoring, financial, poisson,
│   │                         #   pert, monte_carlo, residual_risk, control_effectiveness)
│   └── pipeline/             # Stage 2-5 orchestration + exports
│       ├── controls.py       #   Control catalog + budget optimizer
│       ├── risk.py           #   Stage 2 engine
│       ├── compliance.py     #   Stage 3 mappings
│       ├── policy.py         #   Stage 4 policy pack
│       ├── access.py         #   Stage 5 access/incident/quiz
│       └── exports.py        #   DOCX/PDF/XLSX/JSON export
├── frontend/
│   ├── index.html            # 6-tab sidebar
│   └── assets/{css/styles.css, js/app.js}
├── data/samples/             # nilecart_ecommerce.json, nilecare_clinics.csv
├── tests/                    # test_risk_engine.py, test_pipeline.py
└── requirements.txt
```

## Risk Engine (all deterministic Python)

- **Risk Score** = Likelihood × Impact (1–5, 5×5 matrix)
- **SLE** = Asset Value × Exposure Factor
- **ALE** = SLE × ARO
- **Poisson** P(≥1 event) = 1 − exp(−λ)
- **PERT** Expected = (O + 4M + P) / 6
- **Monte Carlo** seeded simulation with P90/P95 percentiles
- **Control effectiveness** = f(design, implementation, operating, evidence)
- **Residual risk** = inherent × control reductions (overlap-aware, damped)
- **Budget optimizer** = 0/1 knapsack selecting the best controls within budget

## Sample data

Two fictional organizations ship in `data/samples/`:
- `nilecart_ecommerce.json` — e-commerce (payment/PII/web risks)
- `nilecare_clinics.csv` — healthcare clinics (messy CSV: typos, mixed case,
  inconsistent department names, patient-data risks)

All sample data is fictional and for educational purposes only. Egyptian PDPL
requirements are derived from a verified English translation of Law No. 151 of
2020 (ILO NATLEX EGY111246) — this is an academic aid, not legal advice.