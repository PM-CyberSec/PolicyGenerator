"""FastAPI application for the AI Security Policy Generator & Risk Pipeline.

Run with:  python run.py   (or)   uvicorn backend.main:app --reload
Opens the 6-tab pipeline UI at http://127.0.0.1:8000. No login, no auth.

Endpoints are grouped by pipeline stage:
  Scenario /api/scenario, /api/scenario/apply, /api/scenario/examples
  Stage 1  /api/upload, /api/clean, /api/schema, /api/schema/approve, /api/review
  Stage 2  /api/analyze, /api/budget
  Stage 3  /api/compliance
  Stage 4  /api/policy, /api/policy/{id}/status
  Stage 5  /api/access, /api/access/matrix, /api/incident, /api/quiz, /api/quiz/submit
  Export   /api/export/{kind}/{fmt}
  State    /api/state, /api/samples, /api/meta, /api/ai/status, /api/health
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException, Request
from fastapi.responses import JSONResponse, Response, HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import config, database as db
from .ai.cleaner import clean_files, normalize_schema
from .ai import schema as schema_mod
from .ai import provider as ai_provider
from .ai.scenario import intuit_scenario, scenario_examples
from .pipeline import service as pipeline_service
from .pipeline import exports as export_engine
from .pipeline import policy as policy_stage
from .pipeline import access as access_stage
from .risk_engine.validation import RiskInputError

logger = logging.getLogger("policy_generator")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(
    title=config.APP_NAME,
    version=config.APP_VERSION,
    description="AI-Powered Security Policy Generator & Risk Pipeline "
                "(ISO 27001 / NIST CSF 2.0 / Egyptian PDPL).",
    lifespan=lifespan,
)


@app.exception_handler(RiskInputError)
async def _risk_input_handler(request, exc: RiskInputError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request, exc: Exception):
    """Ensure even unhandled 500s return JSON (never an HTML error page)."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "error": str(exc)},
    )


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    else:
        # HTML and static assets must revalidate (ETag/Last-Modified) so
        # restyled CSS/JS is picked up immediately during local development.
        response.headers.setdefault("Cache-Control", "no-cache, must-revalidate")
    return response


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
CURRENT_ORG = "current"
_DOWNSTREAM_KEYS = ("risk", "compliance", "policy", "access")


def _load_state() -> dict:
    return db.load_state(CURRENT_ORG)


def _save_state(state: dict) -> None:
    db.save_state(CURRENT_ORG, state)


def _require_state() -> dict:
    state = _load_state()
    if not state or "schema" not in state:
        raise HTTPException(400, "No pipeline data yet. Upload, describe a scenario, or clean data first.")
    return state


def _require_stage(stage: str) -> dict:
    state = _require_state()
    if stage not in state:
        raise HTTPException(400, f"Stage '{stage}' has not been run yet.")
    return state


def _clear_downstream(state: dict) -> None:
    for key in _DOWNSTREAM_KEYS:
        state.pop(key, None)


def _validate_budget(value) -> float:
    if value is None or value == "":
        raise HTTPException(400, "budget_egp is required")
    if isinstance(value, bool):
        raise HTTPException(400, "budget_egp must be a number")
    try:
        budget = float(value)
    except (TypeError, ValueError):
        raise HTTPException(400, "budget_egp must be a number")
    if not math.isfinite(budget):
        raise HTTPException(400, "budget_egp must be a finite number")
    if budget < 0:
        raise HTTPException(400, "budget_egp must be >= 0")
    if budget > config.MAX_BUDGET_EGP:
        raise HTTPException(
            400,
            f"budget_egp must be <= {config.MAX_BUDGET_EGP:,} EGP",
        )
    return budget


def _safe_filename(value: str) -> str:
    """Return a header-safe ASCII filename stem (prevents header injection)."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or ""))
    cleaned = cleaned.strip("._-")
    return cleaned[:80] or "pipeline"


def _scenario_clean_meta(result: dict) -> dict:
    return {
        "provider": result.get("provider", "local"),
        "source": result.get("source", "scenario"),
        "scenario": str(result.get("scenario") or "")[:config.SCENARIO_MAX_CHARS],
        "assumptions": result.get("assumptions") or [],
        "warnings": result.get("warnings") or [],
        "problems": result.get("problems") or [],
        "files": [],
        "log": [],
    }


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
        "max_budget_egp": config.MAX_BUDGET_EGP,
        "ai": {
            "provider": config.AI_PROVIDER,
            "enabled": config.AI_ENABLED,
            "description": "AI (optional) cleans/structures data, intuits assets from a "
                           "scenario, and drafts policy text. Risk, probability, financial "
                           "and compliance math is always deterministic Python.",
            "cleaning": ai_provider.provider_status(),
            "scenario": ai_provider.scenario_provider_status(),
            "available": ai_provider.available_providers(),
        },
        "scenario_examples": scenario_examples(),
        "limits": {
            "max_upload_bytes": config.MAX_UPLOAD_BYTES,
            "scenario_max_chars": config.SCENARIO_MAX_CHARS,
            "scenario_min_chars": config.SCENARIO_MIN_CHARS,
            "max_budget_egp": config.MAX_BUDGET_EGP,
        },
        "stages": [
            "1. Data Upload & AI Cleaning",
            "2. Risk & Probability Engine",
            "3. Compliance Mapping",
            "4. Policy Pack Generator",
            "5. Access Tests, Incident & Export",
        ],
    }


@app.get("/api/ai/status")
def ai_status():
    return {
        "cleaning": ai_provider.provider_status(),
        "scenario": ai_provider.scenario_provider_status(),
        "available": ai_provider.available_providers(),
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
# Scenario intake (LLM + deterministic fallback)
# --------------------------------------------------------------------------
@app.get("/api/scenario/examples")
def get_scenario_examples():
    return {"examples": scenario_examples()}


@app.post("/api/scenario")
async def scenario(payload: dict):
    """Infer assets, risks, roles and flows from a plain-language scenario.

    The inference runs an LLM when configured and always falls back to the
    deterministic heuristic. Pass ``apply: true`` to store the result as the
    Stage-1 schema (it is saved as unapproved so the human still reviews it).
    """
    if not isinstance(payload, dict):
        raise HTTPException(400, "Request body must be an object")
    scenario_text = str(payload.get("scenario") or "").strip()
    if len(scenario_text) < config.SCENARIO_MIN_CHARS:
        raise HTTPException(
            400,
            f"Scenario must be at least {config.SCENARIO_MIN_CHARS} characters.",
        )
    if len(scenario_text) > config.SCENARIO_MAX_CHARS:
        raise HTTPException(
            413,
            f"Scenario exceeds {config.SCENARIO_MAX_CHARS:,} characters.",
        )

    org_hint = payload.get("org_hint")
    if org_hint is not None:
        org_hint = str(org_hint).strip()[:120] or None
    budget = payload.get("budget_egp")
    if budget is not None:
        budget = _validate_budget(budget)

    result = await run_in_threadpool(
        intuit_scenario,
        scenario_text,
        org_hint=org_hint,
        budget_egp=budget,
    )

    applied = False
    if payload.get("apply"):
        state = _load_state()
        state["schema"] = result["schema"]
        state["schema_reviewed"] = False
        state["clean"] = _scenario_clean_meta(result)
        _clear_downstream(state)
        _save_state(state)
        applied = True
    result["applied"] = applied
    return result


@app.post("/api/scenario/apply")
def apply_scenario(payload: dict):
    """Store a previously previewed scenario inventory without re-running the LLM."""
    if not isinstance(payload, dict):
        raise HTTPException(400, "Request body must be an object")
    incoming = payload.get("schema")
    if not isinstance(incoming, dict):
        raise HTTPException(400, "schema must be an object")
    normalized = normalize_schema(incoming, org_hint=payload.get("org_hint"))
    budget = _validate_budget((normalized.get("budget") or {}).get("total_egp"))
    normalized.setdefault("budget", {})["total_egp"] = budget
    normalized.setdefault("budget", {})["currency"] = "EGP"
    normalized.setdefault("organization", {})["budget_egp"] = budget
    problems = schema_mod.validate_schema(normalized)
    if problems:
        raise HTTPException(400, f"Scenario schema has unresolved issues: {problems}")
    state = _load_state()
    state["schema"] = normalized
    state["schema_reviewed"] = False
    state["clean"] = _scenario_clean_meta({
        "provider": payload.get("provider", "local"),
        "source": payload.get("source", "scenario"),
        "scenario": payload.get("scenario", ""),
        "assumptions": payload.get("assumptions") if isinstance(payload.get("assumptions"), list) else [],
        "warnings": payload.get("warnings") if isinstance(payload.get("warnings"), list) else [],
        "problems": problems,
    })
    _clear_downstream(state)
    _save_state(state)
    return {"applied": True, "schema": normalized, "problems": problems}


# --------------------------------------------------------------------------
# Stage 1: Upload & AI cleaning
# --------------------------------------------------------------------------
@app.post("/api/upload")
async def upload(files: list[UploadFile] = File(...)):
    """Stage 1a: upload raw files, extract, clean and structure into the schema."""
    if not files:
        raise HTTPException(400, "No files were uploaded")
    uploads = []
    for f in files:
        if f.size is not None and f.size > config.MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"File '{f.filename}' exceeds "
                                     f"{config.MAX_UPLOAD_BYTES // (1024 * 1024)}MB limit")
        raw = await f.read()
        if len(raw) > config.MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"File '{f.filename}' exceeds "
                                     f"{config.MAX_UPLOAD_BYTES // (1024 * 1024)}MB limit")
        safe_name = Path(f.filename or "").name
        if not safe_name or safe_name.startswith("."):
            raise HTTPException(400, f"Invalid filename: {f.filename}")
        uploads.append((safe_name, raw))
        sha = hashlib.sha256(raw).hexdigest()
        db.record_upload(safe_name, safe_name.rsplit(".", 1)[-1] if "." in safe_name else "",
                         len(raw), sha)

    clean_result = await run_in_threadpool(clean_files, uploads)
    # Persist a partial state so the UI can review before running Stage 2.
    state = _load_state()
    state["clean"] = {
        "provider": clean_result.get("provider"),
        "source": "upload",
        "problems": clean_result.get("problems", []),
        "warnings": clean_result.get("warnings", []),
        "log": clean_result.get("log", []),
        "files": [name for name, _ in uploads],
    }
    state["schema"] = clean_result["schema"]
    state["schema_reviewed"] = False
    # Downstream stages are cleared until the schema is approved.
    _clear_downstream(state)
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
    if not isinstance(payload, dict):
        raise HTTPException(400, "Request body must be an object")
    state = _require_state()
    incoming = payload["schema"] if "schema" in payload else payload
    if not isinstance(incoming, dict):
        raise HTTPException(400, "schema must be an object")
    existing_org = (state.get("schema") or {}).get("organization") or {}
    org_hint = ((incoming.get("organization") or {}).get("name")
                if isinstance(incoming.get("organization"), dict) else None) \
        or existing_org.get("name")
    merged = normalize_schema(incoming, org_hint=org_hint)
    budget = _validate_budget((merged.get("budget") or {}).get("total_egp"))
    merged.setdefault("budget", {})["total_egp"] = budget
    merged.setdefault("budget", {})["currency"] = "EGP"
    merged.setdefault("organization", {})["budget_egp"] = budget
    problems = schema_mod.validate_schema(merged)
    state["schema"] = merged
    state["schema_reviewed"] = bool(payload.get("reviewed", False))
    clean = state.setdefault("clean", {})
    clean["problems"] = problems
    clean.setdefault("warnings", [])
    # Editing the schema invalidates downstream stages.
    _clear_downstream(state)
    _save_state(state)
    return {"saved": True, "schema": merged, "problems": problems}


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


@app.post("/api/review")
def review_schema(payload: dict | None = None):
    """Alias for /api/schema/approve (kept for API compatibility)."""
    return approve_schema()


# --------------------------------------------------------------------------
# Stage 2: Risk & probability engine
# --------------------------------------------------------------------------
@app.post("/api/analyze")
async def analyze():
    """Stage 2: run the risk, probability and budget engine (and downstream)."""
    state = _require_state()
    if not state.get("schema_reviewed"):
        raise HTTPException(400, "Approve the cleaned schema (Stage 1) first.")
    full = await run_in_threadpool(
        pipeline_service.run_downstream_stages,
        state["schema"],
        state.get("clean", {}),
    )
    state.update(full)
    _save_state(state)
    return {
        "risk": state["risk"],
        "compliance_total": state["compliance"]["total_mappings"],
        "policy_documents": state["policy"]["document_count"],
    }


@app.post("/api/budget")
async def set_budget(payload: dict):
    """Update the control-selection budget and re-run Stage 2."""
    if not isinstance(payload, dict):
        raise HTTPException(400, "Request body must be an object")
    state = _require_state()
    if not state.get("schema_reviewed"):
        raise HTTPException(400, "Approve the cleaned schema (Stage 1) first.")
    budget = _validate_budget(payload.get("budget_egp", config.DEFAULT_BUDGET_EGP))
    state["schema"].setdefault("budget", {})["total_egp"] = budget
    state["schema"].setdefault("organization", {})["budget_egp"] = budget
    full = await run_in_threadpool(
        pipeline_service.run_downstream_stages,
        state["schema"],
        state.get("clean", {}),
    )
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
    if not isinstance(payload, dict):
        raise HTTPException(400, "Request body must be an object")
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
    if not isinstance(payload, dict):
        raise HTTPException(400, "Request body must be an object")
    state = _require_stage("access")
    try:
        matrix = access_stage.validate_matrix(payload.get("matrix"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    tests = access_stage.run_tests(matrix)
    state["access"]["matrix"] = matrix
    state["access"]["tests"] = tests
    state["access"]["tests_passed"] = sum(1 for t in tests if t["passed"])
    _save_state(state)
    return {"matrix": matrix, "tests": tests, "tests_passed": state["access"]["tests_passed"]}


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
    if not isinstance(payload, dict):
        raise HTTPException(400, "Request body must be an object")
    _require_stage("access")
    answers = payload.get("answers", {})
    if not isinstance(answers, dict):
        raise HTTPException(400, "answers must be an object")
    return access_stage.grade_quiz(answers)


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
    except KeyError as e:
        raise HTTPException(400, f"Missing pipeline stage for export: {e}")
    except Exception as e:
        raise HTTPException(500, f"Export failed: {e}")
    org = state.get("schema", {}).get("organization", {}).get("name", "pipeline")
    filename = f"{_safe_filename(f'{org}_{kind}')}.{_safe_filename(ext)}"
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
