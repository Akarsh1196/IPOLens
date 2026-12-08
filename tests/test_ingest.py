import pytest

from app.db.models import Document, Financial, Page, TableRow
from app.db.session import session_scope
from app.finance.numbers import indian_group, normalize_fy, parse_number
from app.ingest import vectorstore
from app.ingest.chunker import chunk_pages
from app.ingest.pipeline import create_document, ingest_document, ingest_file
from sample_data.make_demo_pdf import DEMO_COMPANY, DEMO_FACTS, make_demo_filing


@pytest.fixture
def demo_doc(tmp_path):
    pdf = make_demo_filing(tmp_path / "demo.pdf")
    return ingest_file(DEMO_COMPANY, "drhp", "FY2024", pdf, is_demo=True)


def test_number_parsing():
    assert parse_number("1,20,450.25") == 120450.25
    assert parse_number("(1,234)") == -1234
    assert parse_number("-") is None and parse_number("abc") is None
    assert indian_group(12045025.5) == "1,20,45,025.50"
    assert indian_group(999) == "999.00"


@pytest.mark.parametrize(
    "tok,exp",
    [
        ("Fiscal 2024", "FY2024"),
        ("As at March 31, 2023", "FY2023"),
        ("FY 2023-24", "FY2024"),
        ("2022-23", "FY2023"),
        ("FY24", "FY2024"),
        ("31 March 2022", "FY2022"),
        ("Particulars", None),
    ],
)
def test_fy_normalisation(tok, exp):
    assert normalize_fy(tok) == exp


def test_chunker_keeps_pages_and_sections():
    pages = [(1, "RISK FACTORS\n" + "word " * 500), (2, "more text here " * 20)]
    chunks = chunk_pages(pages, chunk_tokens=100, overlap_tokens=10)
    assert len(chunks) > 4
    assert {c.page for c in chunks} == {1, 2}
    assert chunks[0].section == "RISK FACTORS"


def test_ingestion_end_to_end(demo_doc):
    with session_scope() as db:
        doc = db.get(Document, demo_doc)
        assert doc.status == "done", doc.message
        assert doc.page_count == 8 and doc.chunk_count >= 8
        assert db.query(Page).filter_by(doc_id=demo_doc).count() == 8
        assert db.query(TableRow).filter_by(doc_id=demo_doc).count() >= 10
    hits = vectorstore.search("What is the price band?", k=3)
    assert hits and hits[0].page == 3


def test_financial_extraction_matches_ground_truth(demo_doc):
    with session_scope() as db:
        rows = {(r.metric, r.fiscal_year): r for r in db.query(Financial)}
    for metric in (
        "revenue",
        "ebitda",
        "pat",
        "net_worth",
        "total_borrowings",
        "eps",
        "roe",
        "roce",
    ):
        for fy, truth in DEMO_FACTS[metric].items():
            r = rows[(metric, fy)]
            assert r.value == pytest.approx(truth), (metric, fy)
            assert r.status == "auto" and r.source_page in (6, 7)
    assert rows[("revenue", "FY2024")].unit == "INR lakh"
    assert rows[("price_band_upper", "")].value == 205
    assert rows[("lot_size", "")].value == 73
    assert rows[("issue_size", "")].value == 1200 and rows[("fresh_issue", "")].value == 800


def test_scanned_pdf_gets_clear_message(tmp_path):
    import pymupdf as fitz

    d = fitz.open()
    d.new_page()
    p = tmp_path / "blank.pdf"
    d.save(str(p))
    doc_id = create_document("Blank Co", "drhp", "FY2024", p.read_bytes())
    ingest_document(doc_id)
    with session_scope() as db:
        doc = db.get(Document, doc_id)
        assert doc.status == "failed" and "OCR is not supported" in doc.message
