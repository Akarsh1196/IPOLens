"""FastAPI web app: JSON API under /api plus the static UI.

Start with:  python -m app.main   (or `make run`). Binds to 127.0.0.1 only by default.
"""

import logging
import re
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import services
from app.config import ROOT, get_settings
from app.db.models import Document, EvalRun, Financial, Page
from app.db.session import init_db, session_scope
from app.finance.extract import METRICS
from app.ingest.pipeline import DOC_TYPES, create_document, ingest_document
from app.ipo import service as ipo
from app.llm import LLMError, guard
from app.rag.answer import answer_question
from app.security import (
    SameOriginMiddleware,
    SecurityHeadersMiddleware,
    UploadError,
    install_log_redaction,
    rate_limit,
    redact,
    validate_pdf_bytes,
)
from app.textutil import split_sentences  # noqa: F401  (re-exported for tests)

log = logging.getLogger("ipolens")
WEB = Path(__file__).parent / "web"


@asynccontextmanager
async def lifespan(_app):
    install_log_redaction()
    logging.basicConfig(level=logging.INFO)
    init_db()
    yield


app = FastAPI(
    title="IPOLens", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
)  # Swagger UI needs a CDN: off
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(SameOriginMiddleware)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"])
# No CORS middleware on purpose: browsers then only allow same-origin requests.


@app.exception_handler(LLMError)
async def _llm_error(_, exc: LLMError):
    from fastapi.responses import JSONResponse

    return JSONResponse({"detail": redact(str(exc))}, status_code=503)


def _company_or_404(company_id: int) -> str:
    name = services.company_name(company_id)
    if name is None:
        raise HTTPException(404, "Unknown company")
    return name


# ------------------------------------------------------------------ status
@app.get("/api/status")
def status() -> dict:
    s = get_settings()
    with session_scope() as db:
        counts = {
            "companies": len(services.list_companies()),
            "documents": db.query(Document).count(),
            "numbers_auto": db.query(Financial).filter_by(status="auto").count(),
            "numbers_verified": db.query(Financial).filter_by(status="verified").count(),
        }
        last = db.query(EvalRun).order_by(EvalRun.id.desc()).first()
        last_eval = (
            None if last is None else {"created_at": last.created_at.isoformat(), "passed": last.passed}
        )
    return {
        "llm_mode": "LIVE" if s.llm_provider != "mock" else "MOCK",
        "llm_model": s.effective_model,
        "api_key_set": s.api_key_set,
        "counts": counts,
        "last_eval": last_eval,
    }


@app.get("/api/settings")
def settings_view() -> dict:
    s = get_settings()
    return {
        "llm_provider": s.llm_provider,
        "llm_model": s.effective_model,
        "api_key_set": s.api_key_set,
        "max_llm_calls_per_day": s.max_llm_calls_per_day,
        "llm_calls_today": guard.calls_today(),
        "max_cost_per_run": s.max_cost_per_run,
        "embedding_backend": s.embedding_backend,
        "chunk_tokens": s.chunk_tokens,
        "top_k": s.top_k,
        "max_upload_mb": s.max_upload_mb,
        "rate_limit_per_minute": s.rate_limit_per_minute,
        "enable_gmp_fetch": s.enable_gmp_fetch,
        "gmp_source": (s.gmp_source_url.split("/")[2] if s.gmp_source_url.startswith("https://") else ""),
        "host": s.host,
        "port": s.port,
    }


@app.post("/api/demo/load")
def demo_load() -> dict:
    from sample_data.load_demo import load_demo

    return load_demo(verbose=False)


@app.get("/api/companies")
def companies() -> list[dict]:
    return services.list_companies()


@app.delete("/api/companies/{company_id}")
def delete_company(company_id: int) -> dict:
    """Remove a company and everything stored for it (cannot be undone)."""
    if not services.delete_company(company_id):
        raise HTTPException(404, "Unknown company")
    return {"deleted": company_id}


# --------------------------------------------------------------- documents
@app.post("/api/documents", dependencies=[Depends(rate_limit("ingest"))])
async def upload_document(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    company_name: str = Form(..., min_length=1, max_length=200),
    doc_type: str = Form(...),
    fiscal_year: str = Form(""),
) -> dict:
    if doc_type not in DOC_TYPES:
        raise HTTPException(422, f"doc_type must be one of {sorted(DOC_TYPES)}")
    if fiscal_year and not re.fullmatch(r"FY20\d\d", fiscal_year):
        raise HTTPException(422, "fiscal_year must look like FY2024 (or be empty)")
    s = get_settings()
    data = await file.read(s.max_upload_mb * 1024 * 1024 + 1)  # never read more than the limit
    try:
        validate_pdf_bytes(data, s.max_upload_mb)
    except UploadError as e:
        raise HTTPException(400, str(e)) from None
    doc_id = create_document(
        company_name.strip(), doc_type, fiscal_year, data
    )  # original filename is ignored
    background.add_task(ingest_document, doc_id)
    return {"doc_id": doc_id, "status": "queued"}


def _doc_dict(d: Document) -> dict:
    return {
        "id": d.id,
        "company_id": d.company_id,
        "company": d.company.name,
        "doc_type": d.doc_type,
        "fiscal_year": d.fiscal_year,
        "status": d.status,
        "progress": d.progress,
        "message": d.message,
        "pages": d.page_count,
        "chunks": d.chunk_count,
    }


@app.get("/api/documents")
def documents() -> list[dict]:
    with session_scope() as db:
        return [_doc_dict(d) for d in db.query(Document).order_by(Document.id.desc())]


@app.get("/api/documents/{doc_id}")
def document(doc_id: int) -> dict:
    with session_scope() as db:
        d = db.get(Document, doc_id)
        if d is None:
            raise HTTPException(404, "Unknown document")
        return _doc_dict(d)


class SourceRequest(BaseModel):
    doc_id: int
    page: int = Field(ge=1)
    passage: str = Field(default="", max_length=5000)


@app.post("/api/source")
def source(req: SourceRequest) -> dict:
    """Page text for the side drawer, split so the cited passage can be highlighted."""
    with session_scope() as db:
        row = db.query(Page).filter_by(doc_id=req.doc_id, page=req.page).first()
        doc = db.get(Document, req.doc_id)
        if row is None or doc is None:
            raise HTTPException(404, "Unknown page")
        text, company = re.sub(r"[ \t]+", " ", row.text).strip(), doc.company.name
    flat = re.sub(r"\s+", " ", text)
    needle = re.sub(r"\s+", " ", req.passage).strip()
    i = flat.find(needle) if needle else -1
    if i < 0:
        return {"company": company, "page": req.page, "before": flat, "match": "", "after": ""}
    return {
        "company": company,
        "page": req.page,
        "before": flat[:i],
        "match": needle,
        "after": flat[i + len(needle) :],
    }


# --------------------------------------------------------------------- ask
class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    company_id: int | None = None
    doc_id: int | None = None
    top_k: int | None = Field(default=None, ge=1, le=12)


@app.post("/api/ask", dependencies=[Depends(rate_limit("ask"))])
def ask(req: AskRequest) -> dict:
    return answer_question(req.question, req.company_id, req.doc_id, req.top_k).to_dict()


# -------------------------------------------------------------- financials
@app.get("/api/financials")
def financials(company_id: int) -> dict:
    _company_or_404(company_id)
    return {
        **services.get_financials(company_id),
        "derived": services.derived_metrics(company_id),
        "metrics": METRICS,
    }


class FinancialUpdate(BaseModel):
    value: float | None = None


@app.post("/api/financials/{fin_id}/verify")
def verify_financial(fin_id: int) -> dict:
    r = services.update_financial(fin_id, None, verify=True)
    if r is None:
        raise HTTPException(404, "Unknown number")
    return r


@app.put("/api/financials/{fin_id}")
def edit_financial(fin_id: int, body: FinancialUpdate) -> dict:
    if body.value is None:
        raise HTTPException(422, "value is required")
    r = services.update_financial(fin_id, body.value)
    if r is None:
        raise HTTPException(404, "Unknown number")
    return r


# --------------------------------------------------------------- IPO + GMP
class IPOBody(BaseModel):
    price_lower: float | None = Field(default=None, gt=0)
    price_upper: float | None = Field(default=None, gt=0)
    lot_size: int | None = Field(default=None, gt=0)
    open_date: date | None = None
    close_date: date | None = None
    allotment_date: date | None = None
    listing_date: date | None = None
    issue_size_cr: float | None = Field(default=None, gt=0)
    category: Literal["mainboard", "sme"] = "mainboard"
    status: Literal["upcoming", "open", "closed", "listed"] = "upcoming"


@app.get("/api/ipo/{company_id}")
def get_ipo(company_id: int) -> dict:
    _company_or_404(company_id)
    return ipo.get_ipo(company_id)


@app.put("/api/ipo/{company_id}")
def put_ipo(company_id: int, body: IPOBody) -> dict:
    _company_or_404(company_id)
    data = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in body.model_dump().items()}
    return ipo.upsert_ipo(company_id, {**data, "source": "manual"})


@app.post("/api/ipo/{company_id}/refresh", dependencies=[Depends(rate_limit("gmp_fetch"))])
def refresh_ipo(company_id: int, force: bool = False) -> dict:
    """Fetch IPO details + GMP from GMP_SOURCE_URL (.env) and save them. The URL never comes from the browser."""
    from app.ipo import autofetch

    name = services.company_name(company_id)
    if name is None:
        raise HTTPException(404, "Unknown company")
    return autofetch.refresh(company_id, name, force=force)


class GMPBody(BaseModel):
    on_date: date
    gmp: float = Field(ge=-100000, le=100000)
    source: str = Field(default="manual", max_length=100)
    note: str = Field(default="", max_length=500)


@app.get("/api/gmp/{company_id}")
def get_gmp(company_id: int) -> dict:
    _company_or_404(company_id)
    return ipo.get_gmp(company_id, True)


@app.post("/api/gmp/{company_id}")
def post_gmp(company_id: int, body: GMPBody) -> dict:
    _company_or_404(company_id)
    return ipo.add_gmp(company_id, body.on_date, body.gmp, body.source, body.note)


@app.get("/api/gmp/{company_id}/fetch", dependencies=[Depends(rate_limit("gmp_fetch"))])
def fetch_gmp_preview(company_id: int) -> dict:
    """Read the GMP for this company from GMP_SOURCE_URL (.env). Preview only: saves nothing."""
    from app.ipo import gmp_fetch

    name = services.company_name(company_id)
    if name is None:
        raise HTTPException(404, "Unknown company")
    try:
        return gmp_fetch.preview_gmp(name)
    except gmp_fetch.FetchError as e:
        raise HTTPException(400, str(e)) from None


@app.delete("/api/gmp/entry/{entry_id}")
def del_gmp(entry_id: int) -> dict:
    ipo.delete_gmp(entry_id)
    return {"ok": True}


class ListingBody(BaseModel):
    listing_price: float = Field(gt=0)
    day1_close: float | None = Field(default=None, gt=0)


@app.get("/api/listing/template")
def listing_template() -> PlainTextResponse:
    return PlainTextResponse(
        ipo.LISTING_TEMPLATE,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=ipolens_listing_template.csv"},
    )


@app.post("/api/listing/import")
async def listing_import(file: UploadFile = File(...)) -> dict:
    raw = await file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise HTTPException(400, "CSV too large (2 MB max).")
    try:
        return ipo.import_listing_csv(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise HTTPException(400, "CSV must be UTF-8 text.") from None


@app.get("/api/listing/{company_id}")
def get_listing(company_id: int) -> dict:
    _company_or_404(company_id)
    return ipo.get_listing(company_id) or {}


@app.put("/api/listing/{company_id}")
def put_listing(company_id: int, body: ListingBody) -> dict:
    _company_or_404(company_id)
    return ipo.set_listing(company_id, body.listing_price, body.day1_close)


@app.get("/api/backtest")
def backtest() -> dict:
    return ipo.backtest_summary()


# ----------------------------------------------------------------- compare
@app.get("/api/compare")
def compare(company_ids: str, metrics: str) -> dict:
    try:
        ids = [int(x) for x in company_ids.split(",") if x]
    except ValueError:
        raise HTTPException(422, "company_ids must be comma-separated numbers") from None
    ms = [m for m in metrics.split(",") if m]
    if not 2 <= len(ids) <= 4 or not 1 <= len(ms) <= 8:
        raise HTTPException(422, "Choose 2-4 companies and 1-8 metrics.")
    return services.compare_companies(ids, ms)


# ------------------------------------------------------------------- evals
_eval_proc: subprocess.Popen | None = None


@app.post("/api/evals/run")
def run_evals() -> dict:
    """Run the deterministic (free) suites in a separate process so they cannot affect live answers."""
    global _eval_proc
    if _eval_proc is not None and _eval_proc.poll() is None:
        return {"status": "already_running"}
    _eval_proc = subprocess.Popen(
        [sys.executable, "-m", "evals.run", "--suite", "all", "--yes"],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {"status": "started"}


@app.get("/api/evals/state")
def eval_state() -> dict:
    return {"running": _eval_proc is not None and _eval_proc.poll() is None}


@app.get("/api/evals/latest")
def evals_latest() -> dict:
    with session_scope() as db:
        r = db.query(EvalRun).order_by(EvalRun.id.desc()).first()
        return {} if r is None else {"id": r.id, **r.report}


@app.get("/api/evals/history")
def evals_history() -> list[dict]:
    with session_scope() as db:
        return [
            {
                "id": r.id,
                "created_at": r.created_at.isoformat(),
                "passed": r.passed,
                "summary": r.summary,
                "cost_usd": r.cost_usd,
            }
            for r in db.query(EvalRun).order_by(EvalRun.id.desc()).limit(30)
        ]


@app.get("/api/guide")
def guide() -> PlainTextResponse:
    p = ROOT / "docs" / "USER_GUIDE.md"
    return PlainTextResponse(p.read_text(encoding="utf-8") if p.exists() else "Guide not found.")


# ------------------------------------------------------------------ static
@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB / "index.html")


app.mount("/", StaticFiles(directory=WEB), name="web")


def main() -> None:
    import uvicorn

    s = get_settings()
    uvicorn.run("app.main:app", host=s.host, port=s.port, log_level="info")


if __name__ == "__main__":
    main()
