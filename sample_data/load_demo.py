"""Load the FAKE demo data: two fake filings, IPO details, GMP history, past-IPO backtest rows.

Run:  python -m sample_data.load_demo        (or `make demo`)
Safe to run twice: it skips anything already loaded.
"""

from datetime import date
from pathlib import Path

from app.config import ROOT, get_settings
from app.db.session import init_db
from app.ingest.pipeline import ingest_file
from app.ipo import service as ipo
from app.services import find_company_id
from sample_data.make_demo_pdf import (
    DEMO_COMPANY,
    INJECTION_COMPANY,
    make_demo_filing,
    make_injection_filing,
)


def load_demo(verbose: bool = True) -> dict:
    s = get_settings()
    init_db()
    demo_dir = s.data_dir / "demo"
    log = print if verbose else (lambda *a, **k: None)
    result = {}

    if find_company_id(DEMO_COMPANY) is None:
        log("Generating FAKE demo filing and ingesting it...")
        ingest_file(
            DEMO_COMPANY,
            "drhp",
            "FY2024",
            make_demo_filing(demo_dir / "demotech_drhp_FAKE.pdf"),
            True,
        )
        cid = find_company_id(DEMO_COMPANY)
        # IPO dates are fictional. Price band etc. were already filled from the PDF.
        ipo.upsert_ipo(
            cid,
            {
                "open_date": "2025-03-14",
                "close_date": "2025-03-18",
                "allotment_date": "2025-03-21",
                "listing_date": "2025-03-25",
                "category": "mainboard",
                "status": "upcoming",
            },
        )
        for d, g, note in [
            (date(2025, 3, 6), 28, "fake demo"),
            (date(2025, 3, 10), 35, "fake demo"),
            (date(2025, 3, 13), 42, "fake demo"),
            (date(2025, 3, 17), 38, "fake demo"),
        ]:
            ipo.add_gmp(cid, d, g, "demo data (FAKE)", note)
        result["demotech"] = "loaded"
    else:
        result["demotech"] = "already loaded"

    if find_company_id(INJECTION_COMPANY) is None:
        log("Ingesting the FAKE prompt-injection test filing...")
        ingest_file(
            INJECTION_COMPANY,
            "drhp",
            "FY2024",
            make_injection_filing(demo_dir / "trojan_FAKE.pdf"),
            True,
        )
        result["trojan"] = "loaded"

    if find_company_id("FakeCo Alpha (DEMO)") is None:
        log("Importing FAKE past-IPO rows for the GMP backtest...")
        result["backtest_rows"] = ipo.import_listing_csv(
            (Path(ROOT) / "evals" / "datasets" / "gmp_backtest.csv").read_text(encoding="utf-8")
        )
    log("Demo ready:", result)
    return result


if __name__ == "__main__":
    load_demo()
