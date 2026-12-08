"""Read text (PyMuPDF) and tables (pdfplumber) from a PDF, page by page."""

import re
from collections.abc import Callable

import pdfplumber
import pymupdf as fitz

# Only scan pages for tables if they look financial (pdfplumber is slow on big PDFs).
_FIN_HINT = re.compile(
    r"restated|revenue|profit|net worth|borrowings|earnings per share|ratio|particulars|balance sheet|"
    r"return on|ebitda|price band",
    re.I,
)


class ScannedPDFError(ValueError):
    pass


def extract_pages(path: str) -> list[tuple[int, str]]:
    """Return [(page_number starting at 1, text)]."""
    pages = []
    with fitz.open(path) as doc:
        if doc.needs_pass:
            raise ValueError("This PDF is password protected.")
        for i, page in enumerate(doc, start=1):
            pages.append((i, page.get_text("text")))
    total = sum(len(t.strip()) for _, t in pages)
    if not pages or total < 25 * len(pages):  # under ~25 characters per page on average
        raise ScannedPDFError(
            "This PDF has almost no extractable text. It is probably a scanned/image-only PDF. "
            "OCR is not supported in v1: please upload a text-based PDF."
        )
    return pages


def extract_tables(path: str, pages: list[tuple[int, str]], progress: Callable[[float], None] | None = None):
    """Return [(page, table_idx, [[cell,...], ...])] for finance-looking pages."""
    out = []
    wanted = [p for p, t in pages if _FIN_HINT.search(t)]
    if not wanted:
        return out
    with pdfplumber.open(path) as pdf:
        for n, page_no in enumerate(wanted):
            try:
                tables = pdf.pages[page_no - 1].extract_tables()
            except Exception:  # one weird page must not kill the whole ingestion
                tables = []
            for t_idx, table in enumerate(tables):
                rows = [[(c or "").replace("\n", " ").strip() for c in row] for row in table if any(row)]
                if rows:
                    out.append((page_no, t_idx, rows))
            if progress:
                progress((n + 1) / len(wanted))
    return out
