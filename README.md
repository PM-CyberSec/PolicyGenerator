# AI Security Policy Generator & Risk Pipeline

An academic, end-to-end pipeline that turns one organization's raw data into a
tailored, ISO-aligned **Security Policy Pack**. Same tool + different raw data =
a different, fully recalculated policy pack.

Built with **Python FastAPI + SQLite** backend and **vanilla HTML/CSS/JS**
frontend. No React, no Docker, no login.

## The Pipeline + AI Scenario Intake

**AI Scenario Intake (optional, `#/scenario`)** — describe an organization in
plain language (sector, size, systems, data, budget). PolicyForge intuits a
reviewable inventory of assets, risk inputs, roles and data flows. If a Gemini
or OpenAI key is configured it uses an LLM and validates/normalizes the result
locally; otherwise it uses a deterministic keyword/sector/size/budget heuristic.
Nothing is applied until you click **Apply to Stage 1** or **Apply & run full
pipeline**. The AI only proposes Stage-1 inputs — risk, probability, financial
and compliance math is always deterministic Python.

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
On the **Overview** page, click **NileCart E-Commerce**, **NileCare Clinics**
or **Nile Care** to load a worked sample, or open **AI Scenario Intake** and describe an
organization in plain language. You can also upload your own files on **Data &
AI Cleaning**. Switching organizations recalculates every risk number and
generates a different policy pack.

The UI includes a dark/light theme toggle, responsive navigation, filters for
risks/compliance/policies, an editable access-control matrix that re-runs the
six automated tests, an awareness quiz with feedback, and direct exports.

Optional flags:

```bash
python run.py --reseed                      # rebuild demo pipeline from NileCart
python run.py --sample nilecare_clinics.csv --reseed
python run.py --port 8080
```

### Tests
```bash
python -m pytest tests/ -v
```

## Optional AI provider
Copy `.env.example` to `.env` and add a key to enable a real LLM for scenario
intake and/or file cleaning. With no key (or `AI_SCENARIO_PROVIDER=local`) the
deterministic offline heuristic/cleaner is used; remote failures also fall back
offline automatically.

```bash
# .env
AI_SCENARIO_PROVIDER=auto   # auto | gemini | openai | local | none
GEMINI_KEY=...              # or GEMINI_API_KEY / OPENAI_API_KEY
# AI_PROVIDER=gemini        # optional: use LLM for Stage-1 file cleaning too
```

Environment variables always override `.env`, and `.env` is git-ignored. Never
commit real keys.

AI is used ONLY for scenario asset inference, cleaning/structuring data and
drafting policy text. It **never** computes risk scores, probabilities,
financial math, or compliance scores — those are always deterministic Python in
`backend/risk_engine/`.

## Project Structure

```
AI_Policy_Generator/
├── backend/
│   ├── main.py               # FastAPI app (pipeline + scenario endpoints)
│   ├── config.py             # Configuration (.env loader, frameworks, limits)
│   ├── database.py           # SQLite state store
│   ├── seed.py               # Demo seeding (run.py --reseed)
│   ├── ai/                   # Provider (OpenAI/Gemini/local) + schema + cleaner
│   │   ├── provider.py       #   AI provider + deterministic fallback
│   │   ├── scenario.py       #   Scenario intake (LLM + offline heuristic)
│   │   ├── schema.py         #   Unified JSON schema + aliases
│   │   ├── extract.py        #   File extraction (csv/json/yaml/txt/pdf/docx/xlsx)
│   │   └── cleaner.py        #   Raw -> unified schema + normalisation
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
│   ├── index.html            # Sidebar shell + inline SVG icon sprite
│   └── assets/{css/styles.css, js/app.js}
├── data/samples/             # nilecart_ecommerce.json, nilecare_clinics.csv, nilecare_hospital.json
├── tests/                    # risk engine, pipeline, scenario/API guard tests
├── .env.example              # Optional AI provider configuration template
└── requirements.txt
```

## Main API endpoints
- `POST /api/scenario` — intuit schema from a scenario (pass `apply: true` to store it)
- `POST /api/scenario/apply` — store a previewed scenario inventory (unapproved)
- `GET /api/scenario/examples`, `GET /api/ai/status` — UI metadata/status
- `POST /api/upload`, `PUT /api/schema`, `POST /api/schema/approve` — Stage 1
- `POST /api/analyze`, `POST /api/budget` — Stage 2
- `GET /api/compliance`, `GET /api/policy`, `PUT /api/policy/{id}/status` — Stages 3–4
- `GET /api/access`, `PUT /api/access/matrix`, `POST /api/quiz/submit` — Stage 5
- `GET /api/export/{kind}/{fmt}` — `policy_pack|risk_register|final_report`
- `GET /api/state`, `GET /api/meta`, `POST /api/reset`, `GET /api/health`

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

Three fictional organizations ship in `data/samples/`:
- `nilecart_ecommerce.json` — e-commerce (payment/PII/web risks)
- `nilecare_clinics.csv` — healthcare clinics (messy CSV: typos, mixed case,
  inconsistent department names, patient-data risks)
- `nilecare_hospital.json` — **Nile Care**, a private hospital network with
  telemedicine, PACS/medical IoT assets and clinical-data risks

All sample data is fictional and for educational purposes only. Egyptian PDPL
requirements are derived from a verified English translation of Law No. 151 of
2020 (ILO NATLEX EGY111246) — this is an academic aid, not legal advice.