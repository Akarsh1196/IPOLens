import pytest

from app import services
from app.ipo import service as ipo
from sample_data.load_demo import load_demo
from sample_data.make_demo_pdf import DEMO_COMPANY


@pytest.fixture
def demo():
    load_demo(verbose=False)
    return services.find_company_id(DEMO_COMPANY)


def test_financials_have_page_and_status(demo):
    r = services.get_financials(demo, "revenue", "FY2024")
    row = r["rows"][0]
    assert row["value"] == pytest.approx(196820.75) and row["status"] == "auto" and row["source_page"] == 6
    assert "lakh" in row["display"] and "crore" in row["display"]
    assert "1,96,820.75" in row["display"]  # Indian digit grouping


def test_verify_and_edit_flow(demo):
    fid = services.get_financials(demo, "pat", "FY2024")["rows"][0]["id"]
    out = services.update_financial(fid, value=19999.0)
    assert out["status"] == "verified" and out["value"] == 19999.0
    assert services.get_financials(demo, "pat", "FY2024")["rows"][0]["status"] == "verified"


def test_derived_metrics_computed_in_python(demo):
    d = {x["name"]: x for x in services.derived_metrics(demo)}
    assert d["P/E at upper price band"]["value"] == pytest.approx(205 / 9.94, abs=0.01)
    assert d["Debt-to-equity"]["value"] == pytest.approx(12750 / 86225.75, abs=0.01)
    assert d["Revenue growth"]["value"] == pytest.approx((196820.75 - 158730.40) / 158730.40 * 100, abs=0.01)
    assert "/" in d["PAT margin"]["formula"]


def test_unknown_inputs_return_helpful_errors():
    assert "error" in services.get_financials(999)
    load_demo(verbose=False)
    assert "error" in services.get_financials(1, "not_a_metric")


def test_ipo_and_gmp(demo):
    d = services.get_ipo_details(demo)
    assert d["price_upper"] == 205 and d["lot_size"] == 73
    g = services.get_gmp(demo, include_history=True)
    assert g["latest"]["gmp"] == 38 and g["latest"]["implied_listing_price"] == 243
    assert g["latest"]["implied_pct"] == pytest.approx(18.54, abs=0.01)
    assert "not issued or verified by SEBI" in g["warning"]
    assert len(g["history"]) == 4


def test_backtest_needs_ten_ipos():
    r = ipo.compute_backtest([{"name": "a", "upper": 100, "gmp": 10, "listing_price": 112}] * 3)
    assert r["status"] == "need_more_data" and r["direction_accuracy"] is None


def test_backtest_numbers_hand_checked():
    rows = [
        {"name": str(i), "upper": 100, "gmp": g, "listing_price": 100 + a}
        for i, (g, a) in enumerate(
            [
                (10, 12),
                (20, 15),
                (-5, 3),
                (0, 0),
                (8, 10),
                (30, 25),
                (-10, -8),
                (5, -2),
                (12, 14),
                (15, 15),
            ]
        )
    ]
    r = ipo.compute_backtest(rows)
    # directions wrong for (-5,+3) and (5,-2) -> 8/10 correct
    assert r["status"] == "ok" and r["direction_accuracy"] == 0.8
    # abs errors: 2,5,8,0,2,5,2,7,2,0 = 33 -> MAE 3.3
    assert r["mae_pp"] == pytest.approx(3.3)


def test_demo_backtest_loaded(demo):
    r = services.gmp_backtest_summary()
    assert r["status"] == "ok" and r["n"] == 12


def test_csv_import_reports_bad_rows():
    res = ipo.import_listing_csv(
        "company,upper_price,gmp,listing_price,day1_close,listing_date\nX,abc,1,2,,2024-01-01\n"
    )
    assert res["imported"] == 0 and len(res["errors"]) == 1


def test_compare(demo):
    r = services.compare_companies(
        [demo, services.find_company_id("Trojan Labs Limited (FAKE)")],
        ["revenue", "pe_at_upper", "price_band_upper"],
    )
    assert r["rows"][0]["values"][str(demo)]["fiscal_year"] == "FY2024"
    assert r["rows"][1]["values"][str(demo)]["status"] == "computed"


def test_evals_never_touch_app_data(tmp_path, monkeypatch):
    """Regression: the eval runner used to load the FAKE demo into the real database."""
    import evals.run as er
    from app import services
    from app.config import get_settings
    from evals.run import run

    monkeypatch.setattr(er, "REPORTS", tmp_path / "reports")

    run(["safety"], with_llm=False, max_cost=0.0, k=3, yes=True, save=True)
    assert services.list_companies() == []  # app data untouched
    assert (get_settings().data_dir / "eval_workspace" / "ipolens.db").exists()
    from app.db.models import EvalRun
    from app.db.session import session_scope

    with session_scope() as db:
        assert db.query(EvalRun).count() == 1  # summary saved for the Evals page
