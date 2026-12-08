"""Ingestion pipeline: PDF -> pages -> chunks -> vectors -> tables -> numbers.

Runs in a background task. Progress (0-100) and a message are written to the
`documents` table so the UI can show a progress bar.
"""

import logging
from pathlib import Path

from app.config import get_settings
from app.db.models import Company, Document, Page, TableRow
from app.db.session import session_scope
from app.finance.extract import extract_and_store
from app.ingest import vectorstore
from app.ingest.chunker import chunk_pages, strip_running_lines
from app.ingest.pdf_extract import ScannedPDFError, extract_pages, extract_tables
from app.security import redact, safe_stored_name

log = logging.getLogger("ipolens.ingest")

DOC_TYPES = {"drhp", "rhp", "annual_report", "results"}


def create_document(
    company_name: str, doc_type: str, fiscal_year: str, pdf_bytes: bytes, is_demo: bool = False
) -> int:
    """Save the PDF under a random name (outside the web root) and register it. Returns doc id."""
    s = get_settings()
    s.ensure_dirs()
    stored = safe_stored_name()
    (s.upload_dir / stored).write_bytes(pdf_bytes)
    with session_scope() as db:
        company = db.query(Company).filter_by(name=company_name).first()
        if company is None:
            company = Company(name=company_name, is_demo=is_demo)
            db.add(company)
            db.flush()
        doc = Document(company_id=company.id, doc_type=doc_type, fiscal_year=fiscal_year, stored_name=stored)
        db.add(doc)
        db.flush()
        return doc.id


def _update(doc_id: int, **fields) -> None:
    with session_scope() as db:
        doc = db.get(Document, doc_id)
        for k, v in fields.items():
            setattr(doc, k, v)


def ingest_document(doc_id: int) -> None:
    """Never raises: failures are stored on the document so the UI can show them."""
    s = get_settings()
    try:
        _update(doc_id, status="running", progress=2, message="Reading pages")
        with session_scope() as db:
            doc = db.get(Document, doc_id)
            path = str(s.upload_dir / doc.stored_name)
            meta = dict(
                company_id=doc.company_id,
                doc_type=doc.doc_type,
                fiscal_year=doc.fiscal_year,
                company_name=doc.company.name,
            )
            db.query(Page).filter_by(doc_id=doc_id).delete()
            db.query(TableRow).filter_by(doc_id=doc_id).delete()
        vectorstore.delete_doc(doc_id)

        pages = extract_pages(path)
        with session_scope() as db:
            db.add_all(Page(doc_id=doc_id, page=n, text=t) for n, t in pages)
        _update(doc_id, progress=25, page_count=len(pages), message="Chunking text")

        chunks = chunk_pages(strip_running_lines(pages), s.chunk_tokens, s.chunk_overlap_tokens)
        records = []
        for i, c in enumerate(chunks):
            records.append(
                {
                    "id": f"{doc_id}-{c.page}-{i}",
                    "text": c.text,
                    "embed_text": f"{c.section}. {c.text}" if c.section else c.text,
                    "meta": {**meta, "doc_id": doc_id, "page": c.page, "section": c.section[:200]},
                }
            )
        _update(doc_id, progress=40, message=f"Embedding {len(records)} chunks")
        vectorstore.add_chunks(records)
        _update(doc_id, progress=65, chunk_count=len(records), message="Extracting tables")

        tables = extract_tables(path, pages)
        with session_scope() as db:
            for page_no, t_idx, rows in tables:
                for r_idx, cells in enumerate(rows):
                    db.add(TableRow(doc_id=doc_id, page=page_no, table_idx=t_idx, row_idx=r_idx, cells=cells))
        _update(doc_id, progress=85, message="Extracting financial numbers")

        n = extract_and_store(doc_id)
        _update(
            doc_id,
            status="done",
            progress=100,
            message=f"Done: {len(pages)} pages, {len(records)} chunks, {len(tables)} tables, {n} numbers found",
        )
    except ScannedPDFError as e:
        _update(doc_id, status="failed", message=str(e))
    except Exception as e:  # keep the app alive; show a safe message
        log.exception("ingestion failed for doc %s", doc_id)
        _update(
            doc_id,
            status="failed",
            message=redact(f"Ingestion failed: {type(e).__name__}: {e}")[:500],
        )


def ingest_file(company_name: str, doc_type: str, fiscal_year: str, path: Path, is_demo: bool = False) -> int:
    """Convenience for scripts/tests: register + ingest synchronously."""
    assert path.exists(), f"{path} not found"
    doc_id = create_document(company_name, doc_type, fiscal_year, path.read_bytes(), is_demo)
    ingest_document(doc_id)
    return doc_id


def reindex_all() -> None:
    """Re-embed every stored page (use after changing EMBEDDING_BACKEND / CHUNK_TOKENS)."""
    with session_scope() as db:
        ids = [d.id for d in db.query(Document).all()]
    for i in ids:
        ingest_document(i)
