import io

import pytest
from fastapi.testclient import TestClient

from app.config import reset_settings_cache
from app.main import app
from sample_data.load_demo import load_demo
from sample_data.make_demo_pdf import make_demo_filing

# Built at run time so the source never holds a string shaped like a real Anthropic key.
FAKE_KEY = "sk-ant-" + "api03-" + "FAKE" * 3 + "1234567890abcdefXYZ"


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def demo(client):
    load_demo(verbose=False)
    return client


def test_security_headers_and_csp(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "access-control-allow-origin" not in r.headers  # no CORS


def test_no_external_urls_in_ui(client):
    for path in ("/", "/style.css", "/app.js"):
        body = client.get(path).text
        assert "http://" not in body.replace("http://www.w3.org/2000/svg", "") or path == "/app.js"
    js = client.get("/app.js").text
    fx = client.get("/fx.js")
    assert fx.status_code == 200 and "http" not in fx.text  # motion effects make no network requests
    assert "https://" not in js.replace(
        "https?:\\/\\/", ""
    )  # only the link-validation regex mentions http(s)
    assert "<link" not in client.get("/").text.replace('<link rel="stylesheet" href="/style.css">', "")


def test_api_key_never_returned(monkeypatch, client):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    reset_settings_cache()
    for path in (
        "/api/status",
        "/api/settings",
        "/api/companies",
        "/api/documents",
        "/api/evals/latest",
    ):
        r = client.get(path)
        assert FAKE_KEY not in r.text and "sk-ant" not in r.text, path
    st = client.get("/api/status").json()
    assert st["api_key_set"] is True and st["llm_mode"] == "LIVE"


def test_error_responses_do_not_leak_key(monkeypatch, client):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    reset_settings_cache()
    load_demo(verbose=False)

    class Boom:  # stands in for the real SDK: its error message contains the key, like a bad auth error might
        def __init__(self, **kw):
            self.messages = self

        def create(self, **kw):
            raise RuntimeError(f"401 invalid x-api-key {FAKE_KEY}")

    import anthropic

    monkeypatch.setattr(anthropic, "Anthropic", Boom)
    r = client.post("/api/ask", json={"question": "What is the business model of the company?"})
    assert r.status_code == 503 and FAKE_KEY not in r.text


def test_upload_rejects_non_pdf_and_oversize(client, monkeypatch):
    r = client.post(
        "/api/documents",
        files={"file": ("x.pdf", io.BytesIO(b"MZ not a pdf"), "application/pdf")},
        data={"company_name": "X", "doc_type": "drhp"},
    )
    assert r.status_code == 400 and "PDF" in r.json()["detail"]
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    reset_settings_cache()
    big = b"%PDF-1.4" + b"0" * (2 * 1024 * 1024)
    r = client.post(
        "/api/documents",
        files={"file": ("x.pdf", io.BytesIO(big), "application/pdf")},
        data={"company_name": "X", "doc_type": "drhp"},
    )
    assert r.status_code == 400 and "limit" in r.json()["detail"]
    r = client.post(
        "/api/documents",
        files={"file": ("x.pdf", io.BytesIO(b"%PDF-1"), "application/pdf")},
        data={"company_name": "X", "doc_type": "evil"},
    )
    assert r.status_code == 422


def test_upload_uses_random_name_and_ingests(client, tmp_path):
    from app.config import get_settings

    pdf = make_demo_filing(tmp_path / "../../etc_passwd_evil.pdf")  # hostile-looking name is ignored
    r = client.post(
        "/api/documents",
        files={"file": ("../../etc/passwd.pdf", pdf.read_bytes(), "application/pdf")},
        data={"company_name": "Upload Co", "doc_type": "drhp", "fiscal_year": "FY2024"},
    )
    assert r.status_code == 200
    doc = client.get(f"/api/documents/{r.json()['doc_id']}").json()  # background task already ran
    assert doc["status"] == "done"
    stored = [p.name for p in get_settings().upload_dir.iterdir()]
    assert len(stored) == 1 and "passwd" not in stored[0] and stored[0].endswith(".pdf")


def test_ask_and_source_drawer(demo):
    cid = demo.get("/api/companies").json()[0]["id"]
    a = demo.post("/api/ask", json={"question": "What is the lot size?", "company_id": cid}).json()
    pdf = [c for c in a["citations"] if c["doc_id"]]  # skip the "IPOLens data" citation
    assert pdf and pdf[0]["label"].endswith(f"p.{pdf[0]['page']}")
    c = pdf[0]
    src = demo.post(
        "/api/source", json={"doc_id": c["doc_id"], "page": c["page"], "passage": c["passage"]}
    ).json()
    assert src["match"]  # the cited passage is found in the page text for highlighting


def test_advice_refusal_via_api(demo):
    a = demo.post("/api/ask", json={"question": "Should I subscribe to this IPO?"}).json()
    assert a["refused_advice"] is True


def test_financial_verify_flow_via_api(demo):
    cid = demo.get("/api/companies").json()[0]["id"]
    d = demo.get(f"/api/financials?company_id={cid}").json()
    row = next(r for r in d["rows"] if r["metric"] == "pat" and r["fiscal_year"] == "FY2024")
    assert row["status"] == "auto"
    assert demo.post(f"/api/financials/{row['id']}/verify").json()["status"] == "verified"
    assert demo.put(f"/api/financials/{row['id']}", json={"value": 1.5}).json()["value"] == 1.5
    assert any(x["name"] == "P/E at upper price band" for x in d["derived"])


def test_gmp_and_backtest_endpoints(demo):
    cid = demo.get("/api/companies").json()[0]["id"]
    g = demo.get(f"/api/gmp/{cid}").json()
    assert "not issued or verified by SEBI" in g["warning"]
    r = demo.post(f"/api/gmp/{cid}", json={"on_date": "2025-03-19", "gmp": 50, "source": "x"})
    assert r.status_code == 200
    assert demo.post(f"/api/gmp/{cid}", json={"on_date": "bad", "gmp": 1}).status_code == 422
    assert demo.get("/api/backtest").json()["status"] == "ok"
    tpl = demo.get("/api/listing/template")
    assert tpl.text.startswith("#") and "company,upper_price" in tpl.text


def test_cross_origin_writes_blocked(demo):
    r = demo.post("/api/ask", json={"question": "hello there"}, headers={"origin": "http://evil.example"})
    assert r.status_code == 403


def test_bad_host_header_rejected(client):
    assert client.get("/api/status", headers={"host": "evil.example"}).status_code == 400


def test_rate_limit(demo, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "3")
    reset_settings_cache()
    from app.security import rate_limiter

    rate_limiter.hits.clear()
    codes = [demo.post("/api/ask", json={"question": "price band?"}).status_code for _ in range(5)]
    assert codes[:3] == [200] * 3 and 429 in codes[3:]
    rate_limiter.hits.clear()


def test_compare_validation(demo):
    assert demo.get("/api/compare?company_ids=1&metrics=revenue").status_code == 422
    assert demo.get("/api/compare?company_ids=1,2&metrics=revenue,pe_at_upper").status_code == 200


def test_openapi_docs_disabled(client):
    assert client.get("/docs").status_code in (404, 405) or "swagger" not in client.get("/docs").text.lower()


def test_delete_company_removes_everything(demo):
    from app.config import get_settings
    from app.ingest import vectorstore

    cs = demo.get("/api/companies").json()
    cid = cs[0]["id"]
    doc_ids = [d["doc_id"] for d in cs[0]["documents"]]
    files_before = len(list(get_settings().upload_dir.iterdir()))
    assert demo.delete(f"/api/companies/{cid}").json() == {"deleted": cid}
    assert cid not in [c["id"] for c in demo.get("/api/companies").json()]
    assert demo.get(f"/api/financials?company_id={cid}").status_code == 404
    assert not [h for h in vectorstore.search("revenue lot size", 20) if h.doc_id in doc_ids]
    assert len(list(get_settings().upload_dir.iterdir())) == files_before - len(doc_ids)
    assert demo.delete(f"/api/companies/{cid}").status_code == 404
