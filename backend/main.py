"""FastAPI application for the AI Security Policy Generator & Risk Pipeline.

Run with:  python run.py   (or)   uvicorn backend.main:app --reload
Opens the 6-tab pipeline UI at http://127.0.0.1:8000. No login, no auth.

Endpoints are grouped by pipeline stage:
  Stage 1  /api/upload, /api/clean, /api/schema, /api/review
  Stage 2  /api/analyze, /api/budget
  Stage 3  /api/compliance
  Stage 4  /api/policy, /api/policy/{id}/status
  Stage 5  /api/access, /api/access/test, /api/incident, /api/quiz, /api/quiz/submit
  Export   /api/export/{kind}/{fmt}
  State    /api/state, /api/samples, /api/meta
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import JSONResponse, Response, HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import config, database as db
from .ai.cleaner import clean_files
from .ai import schema as schema_mod
from .pipeline import service as pipeline_service
from .pipeline import exports as export_engine
from .pipeline import policy as policy_stage
from .pipeline import access as access_stage
from .risk_engine.validation import RiskInputError

app = FastAPI(
    title=config.APP_NAME,
    version=config.APP_VERSION,
    description="AI-Powered Security Policy Generator & Risk Pipeline "
                "(ISO 27001 / NIST CSF 2.0 / Egyptian PDPL).",
)


@app.exception_handler(RiskInputError)
async def _risk_input_handler(request, exc: RiskInputError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request, exc: Exception):
    """Ensure even unhandled 500s return JSON (never an HTML error page)."""
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "error": str(exc)},
    )


@app.on_event("startup")
def _startup():
    db.init_db()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
CURRENT_ORG = "current"


def _load_state() -> dict:
    return db.load_state(CURRENT_ORG)


def _save_state(state: dict) -> None:
    db.save_state(CURRENT_ORG, state)


def _require_state() -> dict:
    state = _load_state()
    if not state or "schema" not in state:
        raise HTTPException(400, "No pipeline data yet. Upload and clean data first.")
    return state


def _require_stage(stage: str) -> dict:
    state = _require_state()
    if stage not in state:
        raise HTTPException(400, f"Stage '{stage}' has not been run yet.")
    return state


# --------------------------------------------------------------------------
# Meta & samples
# --------------------------------------------------------------------------
@app.get("/api/meta")
def meta():
    return {
        "app": config.APP_NAME,
        "version": config.APP_VERSION,
        "actor": config.DEFAULT_ACTOR,
        "currency": config.CURRENCY,
        "frameworks": list(config.FRAMEWORKS.values()),
        "likelihood_scale": config.LIKELIHOOD_SCALE,
        "impact_scale": config.IMPACT_SCALE,
        "risk_bands": config.RISK_BANDS,
        "budget_egp": config.DEFAULT_BUDGET_EGP,
        "ai": {
            "provider": config.AI_PROVIDER,
            "enabled": config.AI_ENABLED,
            "description": "AI (optional) cleans/structures data and drafts policy text. "
                           "Risk, probability, financial and compliance math is always "
                           "deterministic Python.",
        },
        "stages": [
            "1. Data Upload & AI Cleaning",
            "2. Risk & Probability Engine",
            "3. Compliance Mapping",
            "4. Policy Pack Generator",
            "5. Access Tests, Incident & Export",
        ],
    }


@app.get("/api/samples")
def samples():
    """List the ready-to-upload sample files with their content."""
    out = []
    for p in sorted(config.SAMPLE_DIR.glob("*")):
        if p.is_file():
            raw = p.read_bytes()
            out.append({
                "name": p.name,
                "size": len(raw),
                "type": p.suffix.lstrip("."),
                "content": raw.decode("utf-8", errors="replace"),
            })
    return out


# --------------------------------------------------------------------------
# Stage 1: Upload & AI cleaning
# --------------------------------------------------------------------------
@app.post("/api/upload")
async def upload(files: list[UploadFile] = File(...)):
    """Stage 1a: upload raw files, extract, clean and structure into the schema."""
    uploads = []
    for f in files:
        raw = await f.read()
        if len(raw) > config.MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"File '{f.filename}' exceeds "
                                     f"{config.MAX_UPLOAD_BYTES // (1024 * 1024)}MB limit")
        safe_name = Path(f.filename).name
        if not safe_name or safe_name.startswith("."):
            raise HTTPException(400, f"Invalid filename: {f.filename}")
        uploads.append((safe_name, raw))
        sha = hashlib.sha256(raw).hexdigest()
        db.record_upload(safe_name, safe_name.rsplit(".", 1)[-1] if "." in safe_name else "",
                         len(raw), sha)

    clean_result = clean_files(uploads)
    # Persist a partial state so the UI can review before running Stage 2.
    state = _load_state()
    state["clean"] = {
        "provider": clean_result.get("provider"),
        "problems": clean_result.get("problems", []),
        "warnings": clean_result.get("warnings", []),
        "log": clean_result.get("log", []),
        "files": [f.filename for f in files],
    }
    state["schema"] = clean_result["schema"]
    state["schema_reviewed"] = False
    # Downstream stages are cleared until the schema is approved.
    for k in ("risk", "compliance", "policy", "access"):
        state.pop(k, None)
    _save_state(state)
    return {
        "provider": clean_result["provider"],
        "schema": clean_result["schema"],
        "problems": clean_result["problems"],
        "warnings": clean_result["warnings"],
        "log": clean_result["log"],
        "files": state["clean"]["files"],
    }


@app.post("/api/clean")
async def clean(files: list[UploadFile] = File(...)):
    """Alias for /api/upload (Stage 1 cleaning)."""
    return await upload(files)


@app.get("/api/schema")
def get_schema():
    """Return the current cleaned schema (Stage 1 output)."""
    return _require_state().get("schema", {})


@app.put("/api/schema")
def update_schema(payload: dict):
    """Replace/merge the cleaned schema (used by the human review editor)."""
    state = _require_state()
    incoming = payload.get("schema") or payload
    if not isinstance(incoming, dict):
        raise HTTPException(400, "schema must be an object")
    # Merge into a valid schema shape.
    merged = schema_mod.empty_schema()
    for k in ("organization", "assets", "data_flows", "roles", "risks", "budget"):
        if k in incoming:
            merged[k] = incoming[k]
    state["schema"] = merged
    state["schema_reviewed"] = payload.get("reviewed", False)
    # Editing the schema invalidates downstream stages.
    for k in ("risk", "compliance", "policy", "access"):
        state.pop(k, None)
    _save_state(state)
    return {"saved": True, "schema": merged}


@app.post("/api/schema/approve")
def approve_schema():
    """Mark the cleaned schema as human-approved (gate to Stage 2)."""
    state = _require_state()
    problems = schema_mod.validate_schema(state["schema"])
    if problems:
        raise HTTPException(400, f"Schema has unresolved issues: {problems}")
    state["schema_reviewed"] = True
    _save_state(state)
    return {"approved": True, "organization": state["schema"]["organization"].get("name")}


# --------------------------------------------------------------------------
# Stage 2: Risk & probability engine
# --------------------------------------------------------------------------
@app.post("/api/analyze")
def analyze():
    """Stage 2: run the risk, probability and budget engine (and downstream)."""
    state = _require_state()
    if not state.get("schema_reviewed"):
        raise HTTPException(400, "Approve the cleaned schema (Stage 1) first.")
    full = pipeline_service.run_downstream_stages(state["schema"], state.get("clean", {}))
    state.update(full)
    _save_state(state)
    return {
        "risk": state["risk"],
        "compliance_total": state["compliance"]["total_mappings"],
        "policy_documents": state["policy"]["document_count"],
    }


@app.post("/api/budget")
def set_budget(payload: dict):
    """Update the control-selection budget and re-run Stage 2."""
    state = _require_state()
    if not state.get("schema_reviewed"):
        raise HTTPException(400, "Approve the cleaned schema (Stage 1) first.")
    try:
        budget = float(payload.get("budget_egp", config.DEFAULT_BUDGET_EGP))
    except (TypeError, ValueError):
        raise HTTPException(400, "budget_egp must be a number")
    if budget < 0:
        raise HTTPException(400, "budget_egp must be >= 0")
    state["schema"].setdefault("budget", {})["total_egp"] = budget
    full = pipeline_service.run_downstream_stages(state["schema"], state.get("clean", {}))
    state.update(full)
    _save_state(state)
    return {"budget_egp": budget, "control_selection": state["risk"]["control_selection"]}


# --------------------------------------------------------------------------
# Stage 3: Compliance mapping
# --------------------------------------------------------------------------
@app.get("/api/compliance")
def compliance():
    state = _require_stage("compliance")
    return state["compliance"]


# --------------------------------------------------------------------------
# Stage 4: Policy pack
# --------------------------------------------------------------------------
@app.get("/api/policy")
def policy_pack():
    state = _require_stage("policy")
    return state["policy"]


@app.put("/api/policy/{document_id}/status")
def set_policy_status(document_id: str, payload: dict):
    state = _require_stage("policy")
    status = payload.get("status")
    try:
        policy_stage.set_review_status(state["policy"], document_id, status)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _save_state(state)
    return {"updated": document_id, "status": status,
            "review_summary": state["policy"]["review_summary"]}


# --------------------------------------------------------------------------
# Stage 5: Access tests, incident & quiz
# --------------------------------------------------------------------------
@app.get("/api/access")
def access():
    state = _require_stage("access")
    return state["access"]


@app.put("/api/access/matrix")
def update_access_matrix(payload: dict):
    """Replace the access matrix and re-run the 6 tests."""
    state = _require_stage("access")
    matrix = payload.get("matrix")
    if not isinstance(matrix, dict):
        raise HTTPException(400, "matrix must be an object")
    tests = access_stage.run_tests(matrix)
    state["access"]["matrix"] = matrix
    state["access"]["tests"] = tests
    state["access"]["tests_passed"] = sum(1 for t in tests if t["passed"])
    _save_state(state)
    return {"tests": tests, "tests_passed": state["access"]["tests_passed"]}


@app.get("/api/incident")
def incident():
    state = _require_stage("access")
    return state["access"]["incident"]


@app.get("/api/quiz")
def quiz():
    state = _require_stage("access")
    return state["access"]["quiz"]


@app.post("/api/quiz/submit")
def submit_quiz(payload: dict):
    state = _require_stage("access")
    return access_stage.grade_quiz(payload.get("answers", {}))


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------
@app.get("/api/export/{kind}/{fmt}")
def export(kind: str, fmt: str):
    state = _load_state()
    if not state or "risk" not in state:
        raise HTTPException(400, "Run the pipeline (Stages 1-5) before exporting.")
    try:
        data, media, ext = export_engine.export(kind, fmt, state)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Export failed: {e}")
    org = state.get("schema", {}).get("organization", {}).get("name", "pipeline")
    filename = f"{org.replace(' ', '_')}_{kind}.{ext}"
    return Response(content=data, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# --------------------------------------------------------------------------
# State & reset
# --------------------------------------------------------------------------
@app.get("/api/state")
def get_state():
    """Return the full pipeline state (or empty)."""
    return _load_state()


@app.post("/api/reset")
def reset():
    """Reset the pipeline state (keep uploaded docs)."""
    db.save_state(CURRENT_ORG, {})
    return {"reset": True}


# --------------------------------------------------------------------------
# Frontend static files
# --------------------------------------------------------------------------
frontend_dir = Path(__file__).resolve().parent.parent / "frontend"
if frontend_dir.exists():
    app.mount("/assets", StaticFiles(directory=str(frontend_dir / "assets")), name="assets")


@app.get("/", response_class=HTMLResponse)
def index():
    index_path = frontend_dir / "index.html"
    if index_path.exists():
        return index_path.read_text(encoding="utf-8")
    return HTMLResponse("<h1>AI Security Policy Generator</h1>")


@app.get("/api/health")
def health():
    return {"status": "ok", "app": config.APP_NAME, "version": config.APP_VERSION}