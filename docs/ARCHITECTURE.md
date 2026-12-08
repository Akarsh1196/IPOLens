# Architecture

## The big picture

```mermaid
flowchart LR
  subgraph Inputs
    PDF[Filing PDFs]
    Manual[Manual entry: IPO terms, GMP, listing outcomes]
  end
  subgraph Ingest
    EX[PyMuPDF text + pdfplumber tables]
    CH[Chunker: page + section aware]
    EM[Embeddings: local model or hash fallback]
  end
  subgraph Stores
    SQL[(SQLite: companies, pages, tables, financials, ipo, gmp, evals)]
    VEC[(ChromaDB vectors)]
  end
  subgraph Services
    RAG[RAG answer + safety guards]
    FIN[Extraction + derived metrics in Python]
    IPO[IPO / GMP / backtest]
  end
  PDF --> EX --> CH --> EM --> VEC
  EX --> SQL
  Manual --> SQL
  SQL --> FIN
  VEC --> RAG
  RAG --> LLM[LLM wrapper: provider + cost guard]
  Services{{app/services.py}}
  RAG --> Services
  FIN --> Services
  IPO --> Services
  Services --> API[FastAPI + web UI]
  Services --> MCP[MCP server: 7 read-only tools]
  Services --> EV[Eval suites]
```

**One service layer, two front doors.** `app/services.py` holds every feature. The web app (`app/main.py`) and the MCP server (`app/mcp_server/server.py`) are thin wrappers around it. The eval suites call the same functions. There is no duplicated logic.

## Folder map

| Path | Role |
|---|---|
| `app/config.py` | settings from `.env` (`SecretStr` for the key) |
| `app/security.py` | redaction, upload validation, rate limit, security headers |
| `app/llm/` | provider-agnostic LLM wrapper: `mock.py`, `anthropic_provider.py`, `guard.py` (cost guard) |
| `app/ingest/` | `pdf_extract.py`, `chunker.py`, `embeddings.py`, `vectorstore.py`, `pipeline.py` |
| `app/rag/` | `answer.py` (retrieve, prompt, cite), `safety.py` (advice and injection guards) |
| `app/finance/` | `extract.py` (deterministic metric extraction), `derived.py` (ratios), `numbers.py` (parsing, Indian formatting) |
| `app/ipo/` | `service.py` (IPO, GMP, listing, backtest), `gmp_fetch.py` (optional, off) |
| `app/mcp_server/` | FastMCP tools and prompt |
| `app/db/` | SQLAlchemy models and sessions |
| `app/web/` | the dark UI: `index.html`, `style.css`, `app.js` (no build step) |
| `evals/` | datasets, suites, runner, compare helper, thresholds |
| `sample_data/` | FAKE demo filing generator and loader |

## What happens when you upload a PDF

1. The upload is validated (magic bytes, size) and saved under a random name in `data/uploads/`.
2. A background task runs `ingest_document`: it writes progress (0 to 100) to the `documents` table; the UI polls it.
3. **Pages**: PyMuPDF extracts text per page. If there is almost no text, the document fails with a clear "scanned PDF, no OCR in v1" message. Full page text is stored in SQLite so the UI can show cited pages.
4. **Chunks**: running headers and footers (lines repeated across pages) are removed, then each page is cut into chunks of about `CHUNK_TOKENS` with overlap. Chunks never cross a page, so every chunk has an exact page number, plus the nearest section heading.
5. **Embeddings**: each chunk becomes a vector (local `sentence-transformers` model if installed, otherwise a deterministic hashing embedder). Vectors go into ChromaDB with metadata (company, document, page, section).
6. **Tables**: pdfplumber extracts tables from finance-looking pages (to save time on 500-page filings) and stores rows with page numbers.
7. **Numbers**: the extractor reads table rows (header years, then labelled rows), falls back to text lines, and pulls price band, lot size and issue size with text patterns. Restated-section pages win ties. Results are saved with `source_page` and `status = auto`.

## What happens when you ask a question

1. **Advice guard**: if the question asks for buy/sell/subscribe advice or a listing prediction, return a refusal with neutral facts and risk-factor passages. No opinion is generated.
2. **Retrieve**: embed the question, fetch the top-k chunks (optionally filtered by company or document).
3. **Relevance gate**: if the passages share no meaningful word with the question, answer "Not found in the uploaded filings." without calling the LLM.
4. **Scrub**: sentences that look like instructions to an AI are removed from the passages.
5. **Generate**: the LLM receives the passages inside `<passage>` tags labelled as untrusted data and must cite `[1]`, `[2]`. It is told not to do arithmetic.
6. **Output guard**: advice-like output is replaced by a refusal.
7. **Cite**: only the passages the answer references are returned as citation chips; clicking one opens the page with the passage highlighted.

## Key design decisions

| Decision | Why |
|---|---|
| Numbers come from a deterministic extractor, not the LLM | Reproducible, testable (number-accuracy eval), no hallucinated figures |
| All arithmetic is in Python (`derived.py`) | LLMs are unreliable at maths; formulas are shown in the UI |
| Human-in-the-loop `auto` vs `verified` | Extraction from real PDFs is imperfect; users must be able to check and fix |
| Mock LLM provider | The whole app, tests and CI run with no key and no cost |
| Hash embedder fallback | Tests and CI need no model download; real semantic embeddings are one `make setup-embeddings` away |
| Compliance in code, not only in prompts | A prompt can be ignored; a regex guard and tests cannot |
| One service layer for web, MCP and evals | One implementation, one set of tests |
| `mcp<2` (FastMCP) | The brief asks for FastMCP; MCP SDK 2.x renamed it. Pinned `mcp==1.30.0` |

## Data model (SQLite)

`companies`, `documents`, `pages`, `table_rows`, `financials` (metric, fiscal_year, value, unit, source_page, status), `ipo_details`, `gmp_history`, `listing_outcomes`, `eval_runs`, `llm_usage` (daily call counter for the cost guard). Amounts keep their **original unit** (for example "INR lakh") and are converted only for display.

## Known limitations

- No OCR: scanned PDFs are rejected.
- Table extraction works best on PDFs with real tables. Messy layouts fall back to text lines and may miss values; that is why numbers start as `auto`.
- Chunks do not cross pages, so a passage that spans two pages is split.
- The hash embedder is keyword-like, not semantic. Install the real embedding model for better retrieval on large filings.
- The demo filing is small and easy, so demo eval scores are optimistic. Add real cases (see EVALS.md).
