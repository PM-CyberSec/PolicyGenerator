# PolicyForge

**From one organization's raw data to an ISO-aligned Security Policy Pack.**
An academic, end-to-end security governance pipeline that turns a plain-language
scenario or messy uploaded files into deterministic risk analysis, traceable
compliance mappings, and a reviewable policy pack — built with FastAPI, SQLite,
and vanilla JavaScript. No login, no Docker, no CDN.

<p align="center">
  <a href="docs/screenshots/overview.png"><img src="docs/screenshots/overview.png" alt="PolicyForge overview dashboard" width="880"></a>
</p>

<p align="center">
  <img src="docs/report_artifacts/figures/fig1_pipeline.png" alt="PolicyForge five-stage pipeline" width="880">
</p>

---

## What it is

PolicyForge is a **five-stage security policy generator and risk pipeline**. Same
tool + different raw data = a different, fully recalculated policy pack.

| | |
|---|---|
| **Brand** | PolicyForge — *AI Security Policy Generator & Risk Pipeline* |
| **Stack** | Python 3.11+ · FastAPI · SQLite · vanilla HTML/CSS/JS |
| **AI providers** | Optional OpenAI / Gemini, with deterministic offline fallback |
| **Frameworks** | ISO/IEC 27001:2022 · NIST CSF 2.0 · Egyptian PDPL (Law 151/2020) |
| **Data** | Synthetic only — fictional organizations |
| **Budget** | Editable, EGP 30,000 default; 0/1 knapsack control optimizer |
| **Tests** | 58 pytest cases covering cleaning, risk math, compliance, policies, exports |

> Only ISO 27001, NIST CSF 2.0, and Egyptian PDPL are included. There is **no**
> EU AI Act, ISO 42001, NIST AI RMF, or NIS2.

AI is used **only** for scenario asset inference, cleaning/structuring data, and
drafting policy text. It **never** computes risk scores, probabilities, financial
math, or compliance scores — those are always deterministic Python in
`backend/risk_engine/`.

## The five-stage pipeline

Each stage recomputes from the approved Stage-1 data. Changing the organization
changes every number, mapping, and generated document.

| Stage | What it does | Output | Module |
|---|---|---|---|
| **0. AI Scenario Intake** | Describe an organization in plain language (sector, size, systems, data, budget). Optional LLM + deterministic heuristic fallback. | Reviewable inventory of assets, risks, roles, and flows. Nothing is stored until **Apply** is clicked. | `backend/ai/scenario.py` |
| **1. Data Upload & AI Cleaning** | Upload JSON, CSV, XLSX, TXT, PDF, DOCX, or YAML. Optional LLM or offline cleaner structures messy data into one schema. Human reviews and approves. | Unified schema: Organization, Assets, Data Flows, Roles, Risks, Budget. | `backend/ai/` |
| **2. Risk & Probability Engine** | Deterministic 5×5 risk matrix, Poisson / PERT / Monte Carlo probability, SLE/ARO/ALE financial risk, and budget-constrained control selection. | Inherent/residual risks, financial analysis, selected controls within budget. | `backend/risk_engine/`, `backend/pipeline/risk.py` |
| **3. Compliance Mapping** | Evidence-backed mappings to ISO/IEC 27001:2022, NIST CSF 2.0, and Egyptian PDPL (minimum 6 mappings). | Traceable risk/control → framework mappings. | `backend/pipeline/compliance.py` |
| **4. Policy Pack Generator** | Generates 1 High-Level Information Security Policy, 2 supporting policies chosen from top risks, and 1 operational procedure. Draft → Reviewed → Approved. | Policy documents with Owner, Scope, Statements, Risks, Controls, References, KPIs, and review status. | `backend/pipeline/policy.py` |
| **5. Access, Incident & Export** | Editable 4×5 access-control matrix (4 roles × 5 resources, 3 logic rules) with 6 automated tests, mock incident timeline, 5-question quiz, and exports. | Pass/Fail access tests, incident exercise, quiz grading, DOCX/PDF/XLSX/JSON downloads. | `backend/pipeline/access.py`, `backend/pipeline/exports.py` |

```
┌──────────────────────┐    ┌──────────────────────┐
│ AI Scenario Intake   │    │ Raw files: JSON/CSV/ │
│ plain-language story │    │ XLSX/TXT/PDF/DOCX/   │
└──────────┬───────────┘    │ YAML                 │
           │                └──────────┬───────────┘
           └────────────┬──────────────┘
                        ▼
         ┌──────────────────────────────┐
         │ Stage 1 · Clean + Review     │  unified schema
         │ human approves the schema    │  (org, assets, flows, risks…)
         └──────────────┬───────────────┘
                        ▼
         ┌──────────────────────────────┐
         │ Stage 2 · Risk & Probability │  5×5 matrix, Poisson/PERT/MC,
         │ deterministic Python         │  SLE/ARO/ALE, knapsack controls
         └──────────────┬───────────────┘
                        ▼
         ┌──────────────────────────────┐
         │ Stage 3 · Compliance Mapping │  ISO 27001 · NIST CSF 2.0 · PDPL
         └──────────────┬───────────────┘
                        ▼
         ┌──────────────────────────────┐
         │ Stage 4 · Policy Pack        │  high-level + 2 supporting +
         │ Draft → Reviewed → Approved  │  1 procedure
         └──────────────┬───────────────┘
                        ▼
         ┌──────────────────────────────┐
         │ Stage 5 · Access & Export    │  matrix tests, incident, quiz,
         │ DOCX · PDF · XLSX · JSON     │  downloads
         └──────────────────────────────┘
```

<p align="center">
  <img src="docs/report_artifacts/figures/fig2_architecture.png" alt="PolicyForge architecture" width="880">
</p>

## Quick start

Requirements: Python 3.11+ and `pip`.

```bash
pip install -r requirements.txt
python run.py
```

Open <http://127.0.0.1:8000> — no login required.

On the **Overview** page, click **NileCart E-Commerce**, **NileCare Clinics**, or
**Nile Care** to load a worked sample, or open **AI Scenario Intake** and describe
an organization in plain language. You can also upload your own files on
**Data & AI Cleaning**. Switching organizations recalculates every risk number
and generates a different policy pack.

The UI includes a dark/light theme toggle, responsive navigation, filters for
risks/compliance/policies, an editable access-control matrix that re-runs the
six automated tests, an awareness quiz with feedback, and direct exports.

### Command-line options

```bash
python run.py                                  # start on 127.0.0.1:8000
python run.py --reseed                         # rebuild demo pipeline from NileCart
python run.py --sample nilecare_clinics.csv --reseed
python run.py --port 8080                      # custom port
python run.py --host 0.0.0.0 --reload          # LAN + auto-reload (development)
./run.sh                                       # same as python run.py (Linux/macOS)
run.bat                                        # same on Windows
```

### Tests

```bash
python -m pytest tests/ -v
```

## Screens

| Overview / pipeline progress | AI Scenario Intake |
|---|---|
| ![Overview](docs/screenshots/overview.png) | ![AI Scenario Intake](docs/screenshots/scenario.png) |
| **Stage 1 — Data & AI Cleaning** | **Stage 2 — Risk & Probability** |
| ![Data cleaning](docs/screenshots/upload.png) | ![Risk engine](docs/screenshots/risk.png) |
| **Stage 3 — Compliance Mapping** | **Stage 4 — Policy Pack** |
| ![Compliance mapping](docs/screenshots/compliance.png) | ![Policy pack](docs/screenshots/policy.png) |
| **Stage 5 — Access, Incident & Export** | |
| ![Access tests](docs/screenshots/access.png) | |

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
commit real keys. Remote provider status is visible in the UI and at
`GET /api/ai/status`.

## Risk engine (all deterministic Python)

| Formula | Definition |
|---|---|
| **Risk Score** | Likelihood × Impact (1–5 each, 5×5 matrix) |
| **SLE** | Asset Value × Exposure Factor |
| **ALE** | SLE × ARO |
| **Poisson** | P(≥ 1 event) = 1 − exp(−λ) |
| **PERT** | Expected = (O + 4M + P) / 6 |
| **Monte Carlo** | Seeded simulation with P90/P95 percentiles |
| **Control effectiveness** | f(design, implementation, operating effectiveness, evidence quality) |
| **Residual risk** | Inherent × control reductions (overlap-aware, damped) |
| **Budget optimizer** | 0/1 knapsack selecting the best controls within budget |

Validation rejects non-finite, negative, or out-of-range inputs with HTTP 400
instead of producing quietly wrong numbers.

## API

The same endpoints power the UI; interactive docs are available at
<http://127.0.0.1:8000/docs>.

```bash
# Infer a schema from a plain-language scenario (add "apply": true to store it)
curl -sS -X POST http://127.0.0.1:8000/api/scenario \
  -H "Content-Type: application/json" \
  -d '{"scenario":"A small Egyptian e-commerce store with 15 staff, card payments and customer personal data, budget 30000 EGP."}'

# Stage 1: upload messy data and clean it
curl -sS -X POST http://127.0.0.1:8000/api/upload \
  -F "files=@data/samples/nilecare_clinics.csv"

# Approve the reviewed schema and run Stages 2–5
curl -sS -X POST http://127.0.0.1:8000/api/schema/approve
curl -sS -X POST http://127.0.0.1:8000/api/analyze

# Inspect results / export
curl -sS http://127.0.0.1:8000/api/compliance
curl -sS http://127.0.0.1:8000/api/policy
curl -sS -o policy_pack.pdf http://127.0.0.1:8000/api/export/policy_pack/pdf
```

| Group | Endpoints |
|---|---|
| Scenario | `POST /api/scenario`, `POST /api/scenario/apply`, `GET /api/scenario/examples` |
| Stage 1 | `POST /api/upload`, `POST /api/clean`, `GET/PUT /api/schema`, `POST /api/schema/approve`, `POST /api/review` |
| Stage 2 | `POST /api/analyze`, `POST /api/budget` |
| Stage 3 | `GET /api/compliance` |
| Stage 4 | `GET /api/policy`, `PUT /api/policy/{id}/status` |
| Stage 5 | `GET /api/access`, `PUT /api/access/matrix`, `GET /api/incident`, `GET /api/quiz`, `POST /api/quiz/submit` |
| Export | `GET /api/export/{kind}/{fmt}` — `kind`: `policy_pack`, `risk_register`, `final_report`; `fmt`: `docx`, `pdf`, `xlsx`, `json` |
| Metadata | `GET /api/meta`, `GET /api/samples`, `GET /api/ai/status`, `GET /api/state`, `POST /api/reset`, `GET /api/health` |

## Sample data

Three fictional organizations ship in `data/samples/`:

| File | Organization | Highlights |
|---|---|---|
| `nilecart_ecommerce.json` | **NileCart E-Commerce** | 7 assets, 5 risks (payment/PII/web), 4 roles, 3 flows |
| `nilecare_clinics.csv` | **NileCare Clinics** | Messy CSV: typos, mixed case, inconsistent departments; 10 assets, 10 risks |
| `nilecare_hospital.json` | **Nile Care** | Private hospital network with telemedicine, PACS/medical IoT assets, clinical-data risks |

All sample data is fictional and for educational purposes only. Egyptian PDPL
requirements are derived from a verified English translation of Law No. 151 of
2020 (ILO NATLEX EGY111246) — this is an academic aid, not legal advice.

## Repository layout

```
.
├── backend/
│   ├── main.py               FastAPI app (pipeline + scenario endpoints)
│   ├── config.py             Configuration (.env loader, frameworks, limits)
│   ├── database.py           SQLite state store
│   ├── seed.py               Demo seeding (run.py --reseed)
│   ├── ai/                   Provider (OpenAI/Gemini/local) + schema + cleaner
│   │   ├── provider.py       AI provider + deterministic fallback
│   │   ├── scenario.py       Scenario intake (LLM + offline heuristic)
│   │   ├── schema.py         Unified JSON schema + aliases/validation
│   │   ├── extract.py        File extraction (csv/json/yaml/txt/pdf/docx/xlsx)
│   │   └── cleaner.py        Raw -> unified schema + normalisation
│   ├── risk_engine/          Pure-Python math (scoring, financial, poisson,
│   │                         pert, monte_carlo, residual_risk, control_effectiveness)
│   └── pipeline/             Stage 2–5 orchestration + exports
│       ├── controls.py       Control catalog + budget optimizer
│       ├── risk.py           Stage 2 engine
│       ├── compliance.py     Stage 3 mappings
│       ├── policy.py         Stage 4 policy pack
│       ├── access.py         Stage 5 access/incident/quiz
│       ├── service.py        Run downstream stages
│       └── exports.py        DOCX/PDF/XLSX/JSON export
├── frontend/
│   ├── index.html            Sidebar shell + inline SVG icon sprite
│   └── assets/               css/styles.css, js/app.js
├── data/samples/             nilecart_ecommerce.json, nilecare_clinics.csv, nilecare_hospital.json
├── docs/                     Final report (PDF/DOCX) + report artifacts and figures
├── tests/                    risk engine, pipeline, scenario/API guard tests
├── run.py                    Entry point
├── .env.example              Optional AI provider configuration template
└── requirements.txt
```

## Quality gates

```bash
python -m pytest tests/ -v      # 58 tests: unit, pipeline, exports, API guards
```

The suite verifies workflow structure and edge cases, including:

- messy CSV cleaning and normalization;
- deterministic risk formulas, budget enforcement, and Monte Carlo reproducibility;
- rejection of unwanted frameworks, invalid budgets, and malformed inputs;
- policy pack structure, access-control rules, quiz grading, and export guards;
- scenario heuristic/LLM fallback and schema refresh after edits.

## Documentation

| Document | Contents |
|---|---|
| [Final report (PDF)](docs/PolicyForge_Final_Report.pdf) | Full design, methodology, evaluation, and results |
| [Final report (DOCX)](docs/PolicyForge_Final_Report.docx) | Editable report source |
| [Report artifacts](docs/report_artifacts/) | Evidence, pytest output, figures, and sample exports |
| [Discussion deck](PolicyForge_Discussion.html) | Presentation/discussion walkthrough |

## Course compliance

- **Tools:** Python, FastAPI, SQLite, vanilla HTML/CSS/JS, pytest, official
  ISO/IEC 27001:2022, NIST CSF 2.0, and Egyptian PDPL references.
- **Data:** all organizations, assets, people, and risks are synthetic; no real
  personal or patient data is included.
- **Secrets:** optional API keys live only in a git-ignored `.env`; never commit
  real keys. The app runs fully offline without any provider key.
- **AI use:** AI is optional and limited to scenario inference, data cleaning,
  and policy wording; all risk, probability, financial, and compliance math is
  deterministic Python and tested locally.

## Limitations

This is an academic teaching aid, not a production GRC platform or legal advice.
It has no authentication (single local user), stores state in a local SQLite
file, and uses fictional controls/costs. Always have a qualified human review
generated policies and mappings before real-world use.
