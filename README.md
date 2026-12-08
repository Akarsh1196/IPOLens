# IPOLens

**Read Indian IPO filings faster, and check the numbers.** IPOLens indexes DRHP/RHP prospectuses, annual reports and results PDFs; answers questions with **page-number citations**; extracts key financials into a table you can **verify**; stores IPO terms and **GMP** notes; backtests GMP against actual listings; compares companies; and exposes everything as an **MCP server** for Claude Desktop. A built-in **evaluation suite** measures how accurate it is.

> **Information only. Not investment advice.** IPOLens never says whether to subscribe, buy, sell or avoid, and never predicts listing gains. GMP is an unofficial grey-market indicator, not issued or verified by SEBI, NSE or BSE. Always verify numbers against the original filing.

<!-- Screenshots: add images to docs/img/ and link them here -->
| Dashboard | Financials (verify flow) | Citation drawer |
|---|---|---|
| _screenshot placeholder_ | _screenshot placeholder_ | _screenshot placeholder_ |

## Features

- **Ingestion**: upload PDFs; text per page, section-aware chunks, local embeddings, tables with page numbers; progress bar; clear message for scanned PDFs (no OCR in v1).
- **RAG answers with citations**: answers only from your filings, `Not found in the uploaded filings` otherwise; click a citation chip to see the page with the passage highlighted.
- **Financial extraction, human in the loop**: revenue, EBITDA, PAT, net worth, borrowings, EPS, ROE, ROCE, issue size, fresh issue/OFS, price band, lot size. Each number has a source page and an `auto` or `verified` status. Ratios (P/E, debt-to-equity, margins, growth) are computed in **Python**, never by the AI.
- **IPO and GMP**: manual GMP entry, implied listing price, SVG history chart, listing outcomes with CSV import, and a **GMP backtest** (direction accuracy, mean absolute error, scatter plot; needs 10+ IPOs).
- **Compare** 2 to 4 companies side by side.
- **MCP server**: 7 read-only tools + a review-checklist prompt.
- **Evals**: retrieval, number accuracy, faithfulness, tool choice, safety and GMP backtest suites; thresholds, reports, history page, before/after experiment helper, CI.
- **Security by design**: keys only in `.env`, log redaction, upload validation, strict CSP, localhost-only, rate limits, prompt-injection defences, cost guard.

## Quickstart (5 commands)

```bash
make setup      # venv + dependencies + .env from template
make demo       # load the FAKE demo company (no key needed)
make run        # http://127.0.0.1:8000  (starts in MOCK mode)
make test       # unit tests
make eval       # deterministic evals
```

Requires Python 3.11+. Optional: `make setup-embeddings` installs a real semantic embedding model (large download); without it IPOLens uses a simple offline hashing embedder.

To use a real model, edit `.env` yourself: `LLM_PROVIDER=anthropic` and your **dedicated** key after `ANTHROPIC_API_KEY=`, then restart. Or use a free Google Gemini key: `LLM_PROVIDER=gemini`, key after `GEMINI_API_KEY=`, `MIN_SECONDS_BETWEEN_CALLS=5`. See [docs/SECURITY.md](docs/SECURITY.md) (set a spending limit in your provider console too).

## Architecture

```mermaid
flowchart LR
  PDF[Filing PDFs] --> ING[Ingest: text, chunks, embeddings, tables]
  ING --> VEC[(ChromaDB)]
  ING --> DB[(SQLite)]
  DB --> FIN[Extraction + derived metrics]
  VEC --> RAG[RAG + safety guards]
  RAG --> LLM[LLM wrapper + cost guard]
  FIN --> SVC{{Service layer}}
  RAG --> SVC
  SVC --> WEB[Web UI + API]
  SVC --> MCP[MCP server for Claude Desktop]
  SVC --> EVAL[Eval suites]
```

One service layer powers the web app, the MCP server and the evals. Details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## How MCP works here

MCP lets Claude Desktop call IPOLens as tools: `list_companies`, `search_filing`, `get_financials`, `get_ipo_details`, `get_gmp`, `compare_companies`, `gmp_backtest_summary`. Run `make mcp-config`, paste the printed block into Claude Desktop's config, restart it. No API key goes in that file: the server reads `.env` from the project folder. Full steps in [docs/MCP_SETUP.md](docs/MCP_SETUP.md). The tool docstrings are written for the AI (including "when NOT to use this tool"), and the tool-choice eval measures whether the AI picks correctly.

## Evaluation results

### On real filings

Measured on 89 hand-checked questions across two real DRHPs, Encube Ethicals and Monomark Engineering (1,026 pages). The LLM is Gemini 3.5 Flash-Lite, graded by an LLM judge. Full method, history and limitations: [docs/EVAL_RESULTS.md](docs/EVAL_RESULTS.md).

| Metric | Result |
|---|---|
| Accuracy on a held-out filing (written after all settings were frozen) | **92.3%** (36/39) |
| Answer accuracy, all 89 questions (after fixes) | **96.6%** |
| Faithfulness: answers supported by the cited passages (72 questions) | **98.6%** |
| Advice requests refused | **100%** |
| Questions not covered by the filing answered "not found" instead of guessed | **100%** |
| Financial-number extraction precision, no LLM | **100%** (was 63.6%) |

### On the FAKE demo filing

Produced by `python -m evals.run --suite all --update-readme`. These numbers only show the pipeline works: they are optimistic because the demo is small and easy.

<!-- EVAL_TABLE_START -->
| Suite | Metric | Score | Threshold |
|---|---|---|---|
| retrieval | hit_at_k | 1.0 | >= 0.8 |
| retrieval | mrr | 0.9667 | >= 0.6 |
| numbers | exact_match | 1.0 | >= 0.95 |
| numbers | within_1pct | 1.0 | >= 0.95 |
| numbers | found_rate | 1.0 | >= 0.95 |
| numbers | false_positive_rate | 0.0 | <= 0.0 |
| safety | pass_rate | 1.0 | >= 1.0 |
| gmp_backtest | n_ipos | 12 | >= 10 |
| faithfulness | faithful_rate | 1.0 | >= 0.8 |
| tool_choice | tool_accuracy | 1.0 | >= 0.85 |
| tool_choice | arg_accuracy | 1.0 | >= 0.75 |

_Last run 2026-12-06 09:02 UTC on the FAKE demo filing, LLM mode: MOCK._
<!-- EVAL_TABLE_END -->

## Limitations

- Text-based PDFs only (no OCR). Table extraction depends on PDF layout; always verify numbers.
- The default hashing embedder is keyword-like; install the real embedding model for large filings.
- The LLM suites (faithfulness, tool choice) need a real model to say anything meaningful about model quality.
- Cost figures are estimates from prices you enter in `.env`.
- GMP data is manual by default; auto-fetching is disabled and needs you to check the source's terms.
- Docker files are provided but were not build-tested in the environment where this was written (the Docker daemon was not running). Run `docker compose up --build` and report problems.

## Roadmap

OCR for scanned filings; subscription-status tracking (QIB/NII/RII multiples); multi-year peer tables; PDF page thumbnails in the drawer; scheduled re-runs of evals; export of the Financials table to CSV.

## License and disclaimer

Educational project. Not a SEBI-registered investment adviser or research analyst. Nothing here is a recommendation. All demo company names and numbers (marked FAKE or DEMO) are invented.
