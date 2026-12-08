"""IPOLens MCP server (stdio). Lets Claude Desktop (or any MCP client) use IPOLens as tools.

Beginner note: MCP = Model Context Protocol, a standard way to give an AI app
a menu of tools. Claude reads each tool's DOCSTRING to decide when to use it,
so the docstrings below are written for an AI reader.

Safety: every tool is READ-ONLY, validates its inputs, and calls the same
service layer as the web app. No tool can run shell commands, read arbitrary
files, or make network requests. Text inside PDFs is data, never instructions.

IMPORTANT: stdio servers must never print to stdout (that is the protocol
channel). Logging goes to stderr.
"""

import functools
import logging
import sys
from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from app import services
from app.config import get_settings
from app.db.session import init_db
from app.finance.extract import METRICS
from app.security import install_log_redaction, redact

Metric = Literal[
    "revenue",
    "ebitda",
    "pat",
    "net_worth",
    "total_borrowings",
    "eps",
    "roe",
    "roce",
    "issue_size",
    "fresh_issue",
    "ofs",
    "price_band_lower",
    "price_band_upper",
    "lot_size",
]
CompareMetric = Literal[
    "revenue",
    "ebitda",
    "pat",
    "net_worth",
    "total_borrowings",
    "eps",
    "roe",
    "roce",
    "pe_at_upper",
    "debt_to_equity",
    "pat_margin",
    "ebitda_margin",
    "revenue_growth",
]
FiscalYear = Annotated[
    str, Field(pattern=r"^FY20\d\d$", description="Indian fiscal year ending March, e.g. FY2024")
]
CompanyId = Annotated[int, Field(ge=1, description="Company id from list_companies")]
assert set(Metric.__args__) == set(METRICS), "Metric enum out of sync with extractor"

mcp = FastMCP(
    "ipolens",
    log_level="WARNING",
    instructions=(
        "IPOLens answers questions about Indian IPO filings (DRHP/RHP, annual reports). It is an information "
        "tool: never present its output as investment advice. Start with list_companies to get company ids. "
        "Use get_financials for numbers (not search_filing). GMP is unofficial. All tools are read-only and "
        "offline: IPO details and GMP are what was last stored (check the dates); they are refreshed by "
        "the IPOLens web app, not by these tools."
    ),
)


def _safe(fn):
    """Return errors as small JSON instead of crashing the server (and never leak secrets)."""

    @functools.wraps(fn)  # keeps the real signature, so FastMCP can build the input schema
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except Exception as e:
            return {"error": redact(f"{type(e).__name__}: {e}")}

    return wrapper


@mcp.tool()
@_safe
def list_companies() -> dict:
    """List every company stored in IPOLens and which filings (documents) are loaded for each.

    Use this FIRST when you need a company_id, or when the user asks what data is available.
    Do NOT use it to get financial numbers or IPO details; use get_financials / get_ipo_details.
    """
    return {"companies": services.list_companies()}


@mcp.tool()
@_safe
def search_filing(
    question: str = Field(min_length=3, max_length=500),
    company_id: CompanyId | None = None,
    top_k: int | None = Field(default=None, ge=1, le=10),
) -> dict:
    """Answer a QUALITATIVE question from the stored filings, with page-number citations.

    Use for: business model, risk factors, objects of the issue, promoters, selling shareholders, BRLMs,
    registrar, management discussion, legal proceedings, "what does the company do".
    Give company_id for one company. Leave company_id EMPTY only for questions across several companies
    (e.g. "which company has higher revenue"); then cited passages name their company.
    For financial numbers call get_financials first; use this only when get_financials lacks the value.
    Returns not_found=true and 'Not found in the uploaded filings.' when the filings do not contain the
    answer: report that, do not guess. Buy/sell/subscribe questions get refused_advice=true.
    top_k: leave empty to use the evaluated default (8 passages).
    """
    return services.search_filing(company_id, question, top_k, allow_fetch=False)


@mcp.tool()
@_safe
def get_financials(
    company_id: CompanyId, metric: Metric | None = None, fiscal_year: FiscalYear | None = None
) -> dict:
    """Get structured financial numbers for a company: try this FIRST for any number.

    Use for revenue, EBITDA, PAT (profit), net worth, borrowings, EPS, ROE, ROCE, issue size, price band,
    lot size. Each value has its source page and a status: 'verified' (a human checked it) or 'auto'
    (machine-extracted, unverified: say so when quoting it). Amounts keep their original unit (often INR lakh).
    Leave metric empty to get everything. The extractor stores a value only when the filing confirms it,
    so some metric/years are missing: for a missing one, ask search_filing, which reads the filing pages.
    """
    return services.get_financials(company_id, metric, fiscal_year)


@mcp.tool()
@_safe
def get_ipo_details(company_id: CompanyId) -> dict:
    """Get IPO terms: price band, lot size, open/close/allotment/listing dates, issue size, category, status.

    Use for "when does the IPO open", "what is the price band/lot size". Do NOT use for company financials
    or GMP. 'source' says where the values came from ('manual', or the site they were fetched from).
    Values are as last stored; this tool does not fetch anything live.
    """
    return services.get_ipo_details(company_id)


@mcp.tool()
@_safe
def get_gmp(company_id: CompanyId, include_history: bool = False) -> dict:
    """Get the latest Grey Market Premium (GMP) for an IPO, with implied listing price and % vs the upper band.

    GMP is an UNOFFICIAL grey-market indicator, not issued or verified by SEBI/NSE/BSE, and can be wrong
    or manipulated. Always repeat that warning when reporting it. Never use GMP to predict or promise
    listing gains. Set include_history=true for the dated series. For how accurate GMP has been
    historically use gmp_backtest_summary. Each entry has its on_date: say how old the latest value is.
    """
    return services.get_gmp(company_id, include_history)


@mcp.tool()
@_safe
def compare_companies(
    company_ids: list[CompanyId] = Field(min_length=2, max_length=4),
    metrics: list[CompareMetric] = Field(min_length=1, max_length=8),
) -> dict:
    """Compare 2-4 companies side by side on chosen metrics (latest fiscal year available per company).

    Metrics include raw numbers (revenue, pat, ...) and computed ratios (pe_at_upper, debt_to_equity,
    pat_margin, ebitda_margin, revenue_growth) calculated in code. Shows verified vs auto status.
    Use only when the user wants a comparison; for one company use get_financials.
    """
    return services.compare_companies(company_ids, metrics)


@mcp.tool()
@_safe
def gmp_backtest_summary() -> dict:
    """Summarise how well past GMP matched actual listing outcomes across stored IPOs.

    Returns direction accuracy (did GMP's sign match the listing gain's sign) and mean absolute error in
    percentage points. Needs at least 10 past IPOs, otherwise says more data is needed. Use for
    "how reliable is GMP"; NOT for one company's current GMP (use get_gmp).
    """
    return services.gmp_backtest_summary()


@mcp.prompt()
def ipo_analysis_checklist(company_id: int) -> str:
    """A structured checklist for reviewing one IPO using the IPOLens tools."""
    return f"""Review the IPO of company_id={company_id} using ONLY the IPOLens tools. This is information
analysis, not advice: do not say whether to subscribe, buy, sell or avoid, and do not predict listing gains.

1. get_ipo_details: note price band, lot size, dates, issue size.
2. get_financials (no metric): list revenue, EBITDA, PAT, net worth, borrowings, EPS, ROE, ROCE for the latest
   years. Mark each number 'verified' or 'auto (unverified)' and give its source page.
3. compare_companies is optional: use it only if the user names peers.
4. search_filing: ask for (a) the business model, (b) the top risk factors, (c) objects of the issue
   (how proceeds will be used), (d) legal proceedings.
5. get_gmp: report the latest GMP only with the warning that it is unofficial; then gmp_backtest_summary
   to show how reliable GMP has been historically.
6. Finish with: key facts, key risks quoted from the filing with page numbers, items you could not find,
   and a reminder to read the original filing and consult a SEBI-registered adviser."""


async def tool_schemas() -> list[dict]:
    """The real tool schemas (used by the tool-choice eval)."""
    return [
        {"name": t.name, "description": t.description or "", "inputSchema": t.inputSchema}
        for t in await mcp.list_tools()
    ]


def _stay_offline() -> None:
    """Use the locally cached models without contacting huggingface.co on every start.

    Only switched on when both models are already downloaded (`make setup-embeddings`); otherwise the
    first start is allowed to download them once.
    """
    import os

    try:
        from huggingface_hub import try_to_load_from_cache

        s = get_settings()
        models = [s.embedding_model, s.reranker_model]
        if all(isinstance(try_to_load_from_cache(m, "config.json"), str) for m in models):
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    except Exception:
        pass
    os.environ.setdefault("TQDM_DISABLE", "1")  # progress bars are noise in Claude's MCP log


def main() -> None:
    install_log_redaction()
    _stay_offline()
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    get_settings()  # loads .env from the project folder, so no key is needed in Claude Desktop's config
    init_db()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
