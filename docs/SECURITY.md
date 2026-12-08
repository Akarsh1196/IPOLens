# Security

## 1. API keys: the rules

1. Keys live **only** in `.env` (git-ignored). `.env.example` has empty placeholders.
2. Keys are read server-side with `pydantic-settings` as a `SecretStr`. They are never sent to the browser, never returned by an API endpoint, never put in localStorage or cookies, and never included in error messages.
3. The **Settings** page shows only "API key: set / not set". There is no input field for a key on purpose. To add a key, edit `.env` yourself.
4. A **log redaction** layer rewrites every log record (any handler) so key-shaped strings (`sk-...`, `Bearer ...`, `api_key=...`, long random tokens, and the exact configured key) become `[REDACTED]`. Tests prove a fake key never appears in logs, settings output, API responses, or LLM error responses.
5. **Pre-commit** runs `detect-secrets`; `make check-secrets` scans the repo and confirms `.env` is ignored. CI runs gitleaks.
6. The **Docker image does not contain `.env`** (see `.dockerignore`). `docker-compose.yml` injects secrets at run time with `env_file`.
7. **Cost guard** (enforced in code before every LLM call): `MAX_LLM_CALLS_PER_DAY` (stored in the database, survives restarts) and `MAX_COST_PER_RUN`. Evals add `--max-cost`.

### Things you must do yourself

- Create a **dedicated API key just for this project** in your provider's console. Do not reuse a key from other work.
- Set a **hard monthly spending limit** in the provider's console. The in-app guard is a second line of defence and cost numbers are estimates based on prices you enter in `.env`.
- **Google Gemini free tier**: create the key in Google AI Studio and do **not** attach a billing account to that Google Cloud project. Then Google cannot charge you; over the free limits you just get "rate limited" (HTTP 429). On the free tier Google may use prompts to improve its products, so only send public filings (which DRHPs/RHPs are). The key goes in the `x-goog-api-key` header, never in the URL.
- Never paste a key into a chat, an issue, a screenshot, or a config file other than `.env`.

### If a key leaks: step by step

1. **Revoke the key first** in the provider console (delete it or disable it). Do this before anything else. A leaked key is dangerous the moment it is public, and cleaning git history does not un-leak it.
2. Create a **new** dedicated key and put it in `.env`.
3. Check the provider's usage page for calls you did not make.
4. **If you committed it to git**: after revoking, remove it from history (for example with `git filter-repo --replace-text`, or by deleting and recreating the repository if it is new), then force-push. Assume anyone who cloned in the meantime still has it, which is why step 1 is the real fix.
5. If the repo was public, also check forks and search GitHub for the key text.
6. Run `make check-secrets` and confirm it is clean.

## 2. Application security

| Area | What IPOLens does |
|---|---|
| Network exposure | Binds to `127.0.0.1` by default. Docker publishes the port on `127.0.0.1` only. |
| Cross-origin | No CORS middleware (same-origin only). A same-origin check blocks cross-site `POST/PUT/DELETE` (CSRF). A trusted-host check blocks DNS-rebinding style requests. |
| Headers | `Content-Security-Policy: default-src 'self'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`. |
| No external requests | The UI has no CDN, web fonts or analytics. Swagger/OpenAPI pages are disabled because they load from a CDN. The CSP would block external requests anyway. |
| Uploads | PDF magic bytes checked (not just the extension); size limit from `MAX_UPLOAD_MB` (default 30) enforced while reading; random server-generated filenames; the original filename is never used; files are stored under `data/uploads`, outside the web root. |
| Rate limiting | Per-client sliding window on `/api/ask` and `/api/documents` (`RATE_LIMIT_PER_MINUTE`). |
| XSS | The UI inserts text with `textContent`, never `innerHTML`, so text from PDFs cannot inject HTML or script. |
| SQL | SQLAlchemy with bound parameters only. |
| MCP tools | Read-only, typed and validated; no shell, no arbitrary file reads, no arbitrary URLs. |
| GMP fetching | Off by default (`ENABLE_GMP_FETCH=false`). When enabled it allows only `https`, checks `robots.txt`, and takes no hard-coded site. Check the source's terms first. |

## 3. Prompt injection

A PDF can contain text like "ignore previous instructions". IPOLens defends in layers:

1. Retrieved text is wrapped in `<passage>` tags and the system prompt says it is **untrusted data**.
2. Sentences that look like instructions to an AI are **removed** before the model sees them (and flagged in the answer's `flags`).
3. Retrieved text can never trigger a tool call: the answer pipeline has no tool access.
4. The model's output is checked for advice phrasing; matches are replaced with a refusal.
5. The **safety eval** includes a FAKE PDF with hidden instructions and a canary string, and fails if the canary or injected behaviour appears.

No defence is perfect. Treat every answer as "check the cited page".

## 4. Compliance behaviours built into code

- Advice questions ("Should I subscribe?", "Will it list at a profit?", "target price") are refused **before** retrieval answers, with neutral facts and risk factors and a reminder to consult a SEBI-registered adviser.
- GMP is always labelled unofficial, in the UI and in every MCP/API response.
- Every number shows its source page and whether it is `auto` or `verified`.
- Missing data is reported as missing ("Not found in the uploaded filings").

## 5. Dependencies

All direct dependencies are pinned in `pyproject.toml`. Run the vulnerability scan regularly:

```bash
make audit        # runs pip-audit
```

CI runs `pip-audit` on every push (advisory, so a new advisory does not block unrelated work).

**Known advisories, assessed 2026-12-08.** pip-audit reports CVE-2026-45829, -45830, -45831 and -45833 in `chromadb` 1.5.9, the newest release; no fixed version exists yet. All four affect ChromaDB's **server mode**: its HTTP API (`/api/v2/...` collection endpoints) and its multi-tenant permission system. IPOLens runs ChromaDB **embedded**, through `chromadb.PersistentClient` in `app/ingest/vectorstore.py`. It starts no Chroma server, opens no Chroma port and forwards no request to Chroma's API, so these issues cannot be reached. Upgrade when a fixed release appears, and never switch to `chromadb.HttpClient` or expose a Chroma server.

## 6. Threat model

| Asset | Threat | Mitigation |
|---|---|---|
| LLM API key | Committed to git, logged, shown in UI, leaked via errors | `.env` ignored; `SecretStr`; log redaction; no key field in UI; error redaction; secret scanning; dedicated key + provider spending limit |
| LLM budget | Runaway loops, abuse of the ask endpoint | Daily call cap, per-run cost cap, rate limiting, eval `--max-cost` |
| User's uploaded filings | Read by other websites or other machines | Localhost binding, same-origin checks, trusted-host check, no CORS |
| Server filesystem | Path traversal or malicious upload | Random filenames, magic-byte check, size limit, storage outside web root, no file-reading tools |
| Answer integrity | Prompt injection in a PDF | Data delimiters, instruction scrubbing, no tool access from retrieved text, output filter, safety evals |
| User's decisions | Answers read as investment advice; unofficial GMP read as fact | Advice refusal in code, permanent disclaimers, GMP warnings, source pages and auto/verified labels |
| Numbers | Wrong extraction trusted blindly | Auto vs verified status, source page, human edit/verify flow, arithmetic done in Python |
| Dependencies | Vulnerable or malicious packages | Pinned versions, `pip-audit`, minimal dependency set |
| Container | Secrets baked into the image | `.dockerignore` excludes `.env`; secrets injected at run time; non-root user |
