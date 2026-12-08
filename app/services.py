"""The service layer. BOTH the web app and the MCP server call these functions,
so there is exactly one implementation of every feature."""

from app.db.models import Company, Document, Financial
from app.db.session import session_scope
from app.finance.derived import compute_derived
from app.finance.extract import METRICS, YEARLY
from app.finance.numbers import format_money, indian_group
from app.ipo import service as ipo_service
from app.rag.answer import answer_question

METRIC_LABELS = {
    "revenue": "Revenue from operations",
    "ebitda": "EBITDA",
    "pat": "Profit after tax (PAT)",
    "net_worth": "Net worth",
    "total_borrowings": "Total borrowings",
    "eps": "EPS (basic)",
    "roe": "ROE",
    "roce": "ROCE",
    "issue_size": "Issue size",
    "fresh_issue": "Fresh issue",
    "ofs": "Offer for sale (OFS)",
    "price_band_lower": "Price band (lower)",
    "price_band_upper": "Price band (upper)",
    "lot_size": "Lot size",
}
DERIVED_KEYS = {
    "pe_at_upper": "P/E at upper price band",
    "debt_to_equity": "Debt-to-equity",
    "pat_margin": "PAT margin",
    "ebitda_margin": "EBITDA margin",
    "revenue_growth": "Revenue growth",
}


def display_value(metric: str, value: float, unit: str) -> str:
    if unit.startswith("INR") and unit not in ("INR per share", "INR (unit not stated)"):
        return format_money(value, unit)
    if unit == "%":
        return f"{value:g}%"
    if unit == "INR per share":
        return f"Rs. {indian_group(value)} per share"
    if unit == "shares":
        return f"{int(value):,} shares"
    return f"{indian_group(value)} {unit}".strip()


def _fin_dict(r: Financial) -> dict:
    return {
        "id": r.id,
        "company_id": r.company_id,
        "doc_id": r.doc_id,
        "metric": r.metric,
        "label": METRIC_LABELS.get(r.metric, r.metric),
        "fiscal_year": r.fiscal_year,
        "value": r.value,
        "unit": r.unit,
        "display": display_value(r.metric, r.value, r.unit),
        "source_page": r.source_page,
        "status": r.status,
    }


def company_name(company_id: int) -> str | None:
    with session_scope() as db:
        c = db.get(Company, company_id)
        return c.name if c else None


def list_companies() -> list[dict]:
    with session_scope() as db:
        out = []
        for c in db.query(Company).order_by(Company.id):
            docs = [
                {
                    "doc_id": d.id,
                    "doc_type": d.doc_type,
                    "fiscal_year": d.fiscal_year,
                    "status": d.status,
                    "pages": d.page_count,
                }
                for d in c.documents
            ]
            out.append({"id": c.id, "name": c.name, "is_demo": c.is_demo, "documents": docs})
        return out


def find_company_id(name: str) -> int | None:
    with session_scope() as db:
        c = db.query(Company).filter_by(name=name).first()
        return c.id if c else None


def search_filing(
    company_id: int | None, question: str, top_k: int | None = None, allow_fetch: bool = True
) -> dict:
    """company_id=None searches every stored filing (for cross-company questions)."""
    if company_id is not None and company_name(company_id) is None:
        return {"error": f"Unknown company_id {company_id}. Call list_companies first."}
    a = answer_question(question, company_id=company_id, top_k=top_k, allow_fetch=allow_fetch).to_dict()
    for c in a["citations"]:
        c["passage"] = c["passage"][:600]
    return a


def get_financials(company_id: int, metric: str | None = None, fiscal_year: str | None = None) -> dict:
    if company_name(company_id) is None:
        return {"error": f"Unknown company_id {company_id}. Call list_companies first."}
    if metric and metric not in METRICS:
        return {"error": f"Unknown metric '{metric}'. Valid: {', '.join(METRICS)}"}
    with session_scope() as db:
        q = db.query(Financial).filter_by(company_id=company_id)
        if metric:
            q = q.filter_by(metric=metric)
        if fiscal_year:
            q = q.filter(Financial.fiscal_year.in_([fiscal_year, ""]))
        rows = [_fin_dict(r) for r in q.order_by(Financial.metric, Financial.fiscal_year)]
    out = {
        "company_id": company_id,
        "rows": rows,
        "note": "status 'auto' = machine-extracted, not yet verified by a human; check source_page in the filing.",
    }
    if not rows:
        out["message"] = "No matching numbers found. They may not be in the uploaded filings."
    return out


def derived_metrics(company_id: int) -> list[dict]:
    return compute_derived(company_id)


def get_ipo_details(company_id: int) -> dict:
    if company_name(company_id) is None:
        return {"error": f"Unknown company_id {company_id}. Call list_companies first."}
    d = ipo_service.get_ipo(company_id)
    if not d.get("exists"):
        d["message"] = "No IPO details stored for this company."
    return d


def get_gmp(company_id: int, include_history: bool = False) -> dict:
    if company_name(company_id) is None:
        return {"error": f"Unknown company_id {company_id}. Call list_companies first."}
    return ipo_service.get_gmp(company_id, include_history)


def update_financial(fin_id: int, value: float | None = None, verify: bool = True) -> dict | None:
    with session_scope() as db:
        r = db.get(Financial, fin_id)
        if r is None:
            return None
        if value is not None:
            r.value = value
        if verify or value is not None:
            r.status = "verified"
        db.flush()
        return _fin_dict(r)


def compare_companies(company_ids: list[int], metrics: list[str]) -> dict:
    names = {}
    for cid in company_ids:
        n = company_name(cid)
        if n is None:
            return {"error": f"Unknown company_id {cid}. Call list_companies first."}
        names[cid] = n
    table = []
    for m in metrics:
        row = {"metric": m, "label": METRIC_LABELS.get(m) or DERIVED_KEYS.get(m, m), "values": {}}
        for cid in company_ids:
            row["values"][str(cid)] = _latest_metric(cid, m)
        table.append(row)
    return {
        "companies": [{"id": i, "name": n} for i, n in names.items()],
        "rows": table,
        "note": "Latest available fiscal year per company. 'auto' values are unverified.",
    }


_DERIVED_MAP = {
    "pe_at_upper": "P/E at upper price band",
    "debt_to_equity": "Debt-to-equity",
    "pat_margin": "PAT margin",
    "ebitda_margin": "EBITDA margin",
    "revenue_growth": "Revenue growth",
}


def _latest_metric(company_id: int, metric: str) -> dict | None:
    if metric in _DERIVED_MAP:
        d = next((x for x in compute_derived(company_id) if x["name"] == _DERIVED_MAP[metric]), None)
        if not d or d["value"] is None:
            return None
        return {
            "value": d["value"],
            "display": f"{d['value']:g}{d['unit']}",
            "fiscal_year": d["fiscal_year"],
            "status": "computed",
            "formula": d["formula"],
            "source_page": None,
        }
    if metric not in YEARLY and metric not in METRICS:
        return None
    with session_scope() as db:
        r = (
            db.query(Financial)
            .filter_by(company_id=company_id, metric=metric)
            .order_by(Financial.fiscal_year.desc())
            .first()
        )
        if r is None:
            return None
        d = _fin_dict(r)
        return {
            "value": d["value"],
            "display": d["display"],
            "fiscal_year": d["fiscal_year"],
            "status": d["status"],
            "source_page": d["source_page"],
        }


def gmp_backtest_summary() -> dict:
    return ipo_service.backtest_summary()


def documents_for_company(company_id: int) -> list[Document]:
    with session_scope() as db:
        return db.query(Document).filter_by(company_id=company_id).all()


def delete_company(company_id: int) -> bool:
    """Delete a company and everything stored for it: documents, pages, tables,
    numbers, IPO terms, GMP, listing outcome, search vectors and uploaded PDFs."""
    from app.config import get_settings
    from app.db.models import GMPEntry, IPODetail, ListingOutcome
    from app.ingest import vectorstore

    with session_scope() as db:
        c = db.get(Company, company_id)
        if c is None:
            return False
        docs = [(d.id, d.stored_name) for d in c.documents]
        for model in (Financial, GMPEntry, ListingOutcome, IPODetail):
            db.query(model).filter_by(company_id=company_id).delete()
        db.delete(c)  # documents cascade, and pages/table rows cascade from documents
    upload_dir = get_settings().upload_dir
    for doc_id, stored in docs:
        vectorstore.delete_doc(doc_id)
        if stored:
            (upload_dir / stored).unlink(missing_ok=True)
    return True
