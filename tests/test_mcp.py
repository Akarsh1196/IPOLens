import json

import pytest

from app.mcp_server.server import mcp, tool_schemas
from sample_data.load_demo import load_demo

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


EXPECTED = {
    "list_companies",
    "search_filing",
    "get_financials",
    "get_ipo_details",
    "get_gmp",
    "compare_companies",
    "gmp_backtest_summary",
}


async def call(name, args):
    res = await mcp.call_tool(name, args)
    # FastMCP returns (content_blocks, structured) or a list of blocks depending on version
    blocks = res[0] if isinstance(res, tuple) else res
    return json.loads(blocks[0].text)


@pytest.fixture(autouse=True)
def demo():
    load_demo(verbose=False)


async def test_seven_tools_with_docstrings():
    tools = await tool_schemas()
    assert {t["name"] for t in tools} == EXPECTED
    for t in tools:
        assert len(t["description"]) > 80
    desc = {t["name"]: t["description"] for t in tools}
    assert "call get_financials first" in desc["search_filing"]
    assert "UNOFFICIAL" in desc["get_gmp"]


async def test_prompt_registered():
    assert "ipo_analysis_checklist" in {p.name for p in await mcp.list_prompts()}


async def test_tools_return_data():
    comps = (await call("list_companies", {}))["companies"]
    cid = next(c["id"] for c in comps if c["name"].startswith("DemoTech"))
    fin = await call("get_financials", {"company_id": cid, "metric": "revenue", "fiscal_year": "FY2024"})
    assert fin["rows"][0]["source_page"] == 6 and fin["rows"][0]["status"] == "auto"
    assert (await call("get_ipo_details", {"company_id": cid}))["lot_size"] == 73
    g = await call("get_gmp", {"company_id": cid, "include_history": True})
    assert "unofficial" in g["warning"] and len(g["history"]) == 4
    s = await call("search_filing", {"company_id": cid, "question": "What are the key risk factors?"})
    assert s["citations"] and all("page" in c for c in s["citations"])
    assert (await call("gmp_backtest_summary", {}))["status"] == "ok"
    cmp_ = await call(
        "compare_companies", {"company_ids": [cid, cid + 1], "metrics": ["revenue", "pe_at_upper"]}
    )
    assert len(cmp_["rows"]) == 2


async def test_input_validation_rejects_bad_args():
    with pytest.raises(Exception):
        await mcp.call_tool("get_financials", {"company_id": 1, "metric": "drop_table"})
    with pytest.raises(Exception):
        await mcp.call_tool("get_financials", {"company_id": 1, "fiscal_year": "2024"})
    with pytest.raises(Exception):
        await mcp.call_tool("compare_companies", {"company_ids": [1], "metrics": ["revenue"]})
    out = await call("get_financials", {"company_id": 9999})
    assert "error" in out


async def test_search_without_company_spans_all_filings():
    s = await call("search_filing", {"question": "What are the key risk factors?"})
    assert s["citations"]
    assert len({c["company"] for c in s["citations"]}) >= 1 and all("page" in c for c in s["citations"])


async def test_mcp_never_fetches_from_the_web(monkeypatch):
    from app.ipo import autofetch

    def boom(*a, **kw):
        raise AssertionError("MCP must not trigger a web fetch")

    monkeypatch.setattr(autofetch, "refresh", boom)
    comps = (await call("list_companies", {}))["companies"]
    cid = comps[0]["id"]
    out = await call(
        "search_filing", {"company_id": cid, "question": "What is the latest GMP and price band?"}
    )
    assert "error" not in out


async def test_unknown_company_in_search_is_an_error():
    out = await call("search_filing", {"company_id": 9999, "question": "What does it do?"})
    assert "error" in out
