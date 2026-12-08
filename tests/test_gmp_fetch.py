"""GMP auto-fetch: parsing and safety. No network: pages are FAKE HTML strings."""

import pytest

from app.config import reset_settings_cache
from app.ipo import gmp_fetch
from app.ipo.gmp_fetch import FetchError, match_row, parse_gmp_tables, parse_gmp_value


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


FAKE_PAGE = """
<html><body>
<table><tr><td>menu</td><td>links</td></tr></table>
<table>
  <tr><th>IPO Name</th><th>Price</th><th>GMP (₹)</th><th>Open</th></tr>
  <tr><td><a href="#">Alpha Widgets Ltd IPO</a></td><td>100</td><td>₹45 (45%)</td><td>1 Jan</td></tr>
  <tr><td>Beta Foods Limited</td><td>200</td><td>-12</td><td>2 Jan</td></tr>
  <tr><td>Gamma Steel IPO</td><td>300</td><td>–</td><td>3 Jan</td></tr>
  <tr><td>Alphabet Soup Ltd</td><td>50</td><td>1,250.5</td><td>4 Jan</td></tr>
</table></body></html>
"""


def test_parse_values():
    assert parse_gmp_value("₹45 (45%)") == 45
    assert parse_gmp_value("-12") == -12
    assert parse_gmp_value("−8") == -8
    assert parse_gmp_value("1,250.5") == 1250.5
    assert parse_gmp_value("–") is None and parse_gmp_value("") is None


def test_parse_tables_finds_gmp_column_only():
    rows = parse_gmp_tables(FAKE_PAGE)
    assert [r["name"] for r in rows] == [
        "Alpha Widgets Ltd IPO",
        "Beta Foods Limited",
        "Gamma Steel IPO",
        "Alphabet Soup Ltd",
    ]
    assert rows[0]["gmp"] == 45 and rows[2]["gmp"] is None


def test_name_matching():
    rows = parse_gmp_tables(FAKE_PAGE)
    assert match_row("Alpha Widgets Limited", rows)[0]["gmp"] == 45
    assert match_row("Beta Foods Ltd (FAKE)", rows)[0]["gmp"] == -12
    assert match_row("Delta Motors Limited", rows)[0] is None  # not listed: no wrong guess


def test_disabled_by_default(monkeypatch):
    monkeypatch.setenv("ENABLE_GMP_FETCH", "false")
    reset_settings_cache()
    with pytest.raises(FetchError, match="disabled"):
        gmp_fetch.fetch_text("https://example.com/gmp")


def test_only_https(monkeypatch):
    monkeypatch.setenv("ENABLE_GMP_FETCH", "true")
    reset_settings_cache()
    with pytest.raises(FetchError, match="https"):
        gmp_fetch.fetch_text("http://example.com/gmp")


def test_robots_disallow_blocks(monkeypatch):
    monkeypatch.setenv("ENABLE_GMP_FETCH", "true")
    reset_settings_cache()
    monkeypatch.setattr(gmp_fetch, "_robots_allows", lambda url: False)
    with pytest.raises(FetchError, match="robots.txt"):
        gmp_fetch.fetch_text("https://example.com/gmp")


def test_preview_endpoint_saves_nothing(client, monkeypatch):
    monkeypatch.setenv("ENABLE_GMP_FETCH", "true")
    monkeypatch.setenv("GMP_SOURCE_URL", "https://www.example.com/ipo-gmp")
    reset_settings_cache()
    monkeypatch.setattr(gmp_fetch, "fetch_text", lambda url: FAKE_PAGE)
    from app import services
    from app.db.models import Company
    from app.db.session import session_scope

    with session_scope() as db:
        db.add(Company(name="Alpha Widgets Limited (FAKE)", is_demo=True))
    cid = services.list_companies()[0]["id"]
    r = client.get(f"/api/gmp/{cid}/fetch").json()
    assert r["found"] and r["gmp"] == 45 and r["source"] == "example.com"
    assert client.get(f"/api/gmp/{cid}").json()["latest"] is None  # preview only


def test_preview_without_url_explains(client, monkeypatch):
    monkeypatch.setenv("ENABLE_GMP_FETCH", "true")
    monkeypatch.setenv("GMP_SOURCE_URL", "")
    reset_settings_cache()
    from app.db.models import Company
    from app.db.session import session_scope

    with session_scope() as db:
        db.add(Company(name="Alpha Widgets Limited (FAKE)", is_demo=True))
    r = client.get("/api/gmp/1/fetch")
    assert r.status_code == 400 and "GMP_SOURCE_URL" in r.json()["detail"]


LIST_PAGE = """<table><tr><th>Company</th><th>GMP</th><th>Issue Size</th><th>Issue Price</th><th>Open → Close</th></tr>
<tr data-href="/ipo/{slug}/gmp"><td>{name} Ongoing MAINBOARD</td><td>{gmp}</td><td>₹500 Cr</td><td>₹100 ₹95–100</td>
<td>01 Dec → 03 Dec</td></tr></table>"""
DETAIL_PAGE = """<table><tr><th>Event</th><th>Date</th></tr><tr><td>IPO Open Date</td><td>01 Dec 2030</td></tr>
<tr><td>IPO Close Date</td><td>03 Dec 2030</td></tr><tr><td>Basis of Allotment</td><td>04 Dec 2030</td></tr>
<tr><td>Initiation of Refunds</td><td>05 Dec 2030</td></tr><tr><td>Listing Date</td><td>08 Dec 2030</td></tr></table>
<table><tr><th>Category</th><th>Lots</th><th>Shares</th><th>Amount</th></tr><tr><td>Retail (Min)</td><td>1</td><td>150</td>
<td>₹15,000</td></tr><tr><td>Retail (Max)</td><td>13</td><td>1,950</td><td>₹195,000</td></tr></table>"""


def test_parse_ipo_details_from_fake_pages():
    rows = gmp_fetch.parse_gmp_tables(LIST_PAGE.format(slug="fake-co", name="Fake Co", gmp="₹10"))
    assert rows[0]["link"] == "/ipo/fake-co/gmp"
    assert gmp_fetch.ipo_from_row(rows[0]) == {
        "price_lower": 95,
        "price_upper": 100,
        "issue_size_cr": 500,
        "category": "mainboard",
        "status": "open",
    }
    assert gmp_fetch.parse_ipo_detail(DETAIL_PAGE) == {
        "open_date": "2030-12-01",
        "close_date": "2030-12-03",
        "allotment_date": "2030-12-04",
        "listing_date": "2030-12-08",
        "lot_size": 150,
    }
    assert gmp_fetch.parse_date("Dec 06, 2026") == "2026-12-06" and gmp_fetch.parse_date("03 Dec") is None


def test_ask_auto_fetches_ipo_details_and_gmp(monkeypatch):
    """With fetching switched on, an IPO/GMP question fetches (FAKE pages) and saves details + one GMP row a day."""
    from app import services
    from app.config import reset_settings_cache
    from app.ipo import autofetch
    from app.rag.answer import answer_question
    from sample_data.load_demo import load_demo

    load_demo(verbose=False)
    cid = services.list_companies()[0]["id"]
    name = services.company_name(cid)
    monkeypatch.setenv("ENABLE_GMP_FETCH", "true")
    monkeypatch.setenv("GMP_SOURCE_URL", "https://fake-gmp.example/list")
    monkeypatch.setattr(autofetch, "MIN_GAP_SECONDS", 0)
    reset_settings_cache()
    calls, vals = [], iter(["₹70", "₹77"])

    def fake_fetch(url):
        calls.append(url)
        if url.endswith("/list"):
            return LIST_PAGE.format(slug="fake-co", name=name, gmp=next(vals))
        return DETAIL_PAGE if url.endswith("/ipo/fake-co") else "<p>no tables</p>"

    monkeypatch.setattr(gmp_fetch, "fetch_text", fake_fetch)
    before = len(services.get_gmp(cid, include_history=True)["history"])
    a = answer_question("What is the latest GMP?", company_id=cid)
    answer_question("When does the IPO open?", company_id=cid)
    hist = services.get_gmp(cid, include_history=True)["history"]
    assert len(hist) == before + 1 and hist[-1]["gmp"] == 77 and hist[-1]["source"] == "fake-gmp.example"
    ipo = services.get_ipo_details(cid)
    assert (
        ipo["source"] == "fake-gmp.example" and ipo["lot_size"] == 150 and ipo["listing_date"] == "2030-12-08"
    )
    assert ipo["price_upper"] == 100 and ipo["status"] == "open"
    assert all("fake-gmp.example" in u for u in calls)  # never leaves the configured site
    assert not a.not_found
    monkeypatch.setenv("ENABLE_GMP_FETCH", "false")
    reset_settings_cache()
