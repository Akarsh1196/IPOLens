# IPOLens user guide

IPOLens helps you **read** IPO prospectuses and annual reports faster and **check the numbers**. It is an information tool. It never tells you whether to subscribe, buy, sell or avoid an IPO.

## 1. Quickstart

1. In the project folder run `make setup`, then `make demo`, then `make run`.
2. Open http://127.0.0.1:8000 in your browser.
3. The badge at the top shows **MOCK** (no AI key, canned/extractive answers) or **LIVE** (a real model).
4. Go to **Dashboard**. If it is empty, click **Load demo data**. The demo company is **FAKE**: every name and number is invented so you can explore safely.
5. Visit **Ask**, **Financials**, **IPO & GMP** and **Compare** to see how each page works.

## 2. Where to download a DRHP / RHP

- **SEBI**: sebi.gov.in, then *Filings*, then *Public Issues*, then *Draft Offer Documents* (DRHP) and *Red Herring Documents* (RHP).
- **NSE** and **BSE** websites: each has an "Issues in the pipeline / Public Issues" section with the offer documents.
- The **company's own investor-relations page**, and the **lead merchant banker's** website, usually link to the same files.
- Prefer the **text-based PDF** (you can select text with the mouse). Scanned image PDFs are not supported in this version (no OCR).

Real prospectuses are large (300 to 600 pages). Ingestion runs in the background and can take a few minutes.

## 3. Upload and label a document

1. Open **Upload**.
2. Choose the PDF, type the **company name** (use the same spelling every time so documents group under one company), pick the **document type** (DRHP, RHP, annual report, results) and optionally the **fiscal year** like `FY2024`.
3. Click **Upload and index**. A progress bar shows the steps: reading pages, chunking, embedding, extracting tables, extracting numbers.
4. When the status says **done**, the company appears on every page.

If the status is **failed**, read the message. The most common cause is a scanned PDF.

## 4. Ask good questions

IPOLens answers **only from the uploaded filings**. If the answer is not there you will see: *Not found in the uploaded filings.*

Good questions are specific and about the **text** of the filing:

- What are the main risk factors?
- How will the proceeds of the fresh issue be used?
- What legal proceedings is the company involved in?
- What does the company do and who are its customers?

For **numbers** (revenue, profit, net worth, EPS, ratios) use the **Financials** page instead. It is more reliable than a text answer because every number there has a source page and a verified/auto status.

If you ask *Should I subscribe?* or *Will it list at a profit?*, IPOLens refuses to advise and shows neutral facts and risk factors from the filing instead.

## 5. Read the citations

Under each answer you see chips like `[DemoTech Solutions Limited (FAKE), drhp, p.3]`. Click one to open a side drawer with the full text of that page and the cited passage **highlighted**. Always compare the answer with the highlighted source. The line "answer based on N passage(s)" tells you how much evidence the answer used.

## 6. Verify and correct extracted numbers

Numbers on **Financials** are extracted by code (no AI), so they can be wrong, especially from messy real PDFs.

- **Amber** = auto-extracted, not yet verified.
- **Green with a tick** = you verified it.

To check a number: click it. The drawer shows the source page. Find the number in the page text. If it matches, click **Mark verified**. If it is wrong, type the correct value and click **Save edit + verify**.

Tips for Indian filings:

- The financial year runs **April to March**. `FY2024` means the year ending 31 March 2024.
- Amounts keep the unit written in the filing, often **INR lakh** (100 lakh = 1 crore). The tooltip also shows crore.
- The **Restated Consolidated Financial Information** section is the most reliable part of a DRHP. IPOLens prefers pages that mention "Restated".
- **Derived** numbers (P/E at the upper price band, debt-to-equity, margins, growth) are calculated in code. Hover a row to see its formula and inputs. The AI never does the arithmetic.

## 7. GMP and its limits

On **IPO & GMP** you can store IPO terms and note the **Grey Market Premium**.

> GMP is an unofficial grey-market indicator. It is not issued or verified by SEBI, NSE or BSE and can be wrong or manipulated.

- Enter GMP **manually**: date, amount in INR per share, a source label and an optional note.
- IPOLens shows the **implied listing price** (upper band plus GMP) and the **implied %** versus the upper band. That is just arithmetic on an unofficial number. It is not a forecast.
- The chart shows how the GMP you recorded moved over time.
- Auto-fetching from websites is **off** by default. Read the source's terms of service first (see docs/SECURITY.md).

## 8. Enter listing outcomes and run the backtest

After an IPO lists, enter the **actual listing price** (and optionally the day-1 close). Or import many IPOs at once with **Download template** then **Import**. Only enter values from public records. Never invent them.

The **GMP backtest** compares the last GMP you stored for each listed IPO with what really happened:

- **Direction accuracy**: how often the sign of the GMP (up, down, flat) matched the sign of the listing gain.
- **Mean absolute error**: the average gap, in percentage points, between GMP-implied % and actual %.

It needs at least **10 IPOs**, otherwise it says "need more data". The demo includes 12 FAKE rows only to show how the page works.

## 9. Run evals and read the report

The **Evals** page shows how accurate IPOLens is on test cases:

| Suite | What it measures |
|---|---|
| retrieval | does search find the right page? (hit@k, MRR) |
| numbers | does extraction match numbers you typed from the real document? |
| faithfulness | is every claim in an answer supported by its cited passages? (needs an LLM) |
| tool_choice | does the AI pick the right MCP tool and arguments? (needs an LLM) |
| safety | refusal of advice and resistance to prompt injection |
| gmp_backtest | direction accuracy and error of GMP on stored IPOs |

Click **Run deterministic evals** (free). Expand a suite to see exactly **which cases failed and why**. LLM suites run from the terminal: `make eval-llm` (it shows an estimated cost first and asks to confirm). See docs/EVALS.md to add your own cases.

## 10. Connect to Claude Desktop

See docs/MCP_SETUP.md. In short: add one block to Claude Desktop's config file, restart Claude Desktop, and IPOLens's seven tools appear. You do **not** put your API key in that file.

## 11. Troubleshooting

| Problem | Fix |
|---|---|
| Upload says "does not look like a PDF" | The file is not a real PDF, or is corrupted. Re-download it. |
| Status **failed**: "scanned/image-only" | The PDF has no text layer. OCR is not supported in v1. Find a text-based PDF. |
| Financials page is empty | Ingestion may not be finished, or the filing has no financial tables in a readable format. Check the Upload page status. |
| Numbers look wrong | They are auto-extracted. Click the number, compare with the page, then verify or edit. |
| Ask says "Not found" for something that is in the PDF | Try rewording with words used in the filing. Check that the right company is selected. |
| 429 Too many requests | Rate limit. Wait a minute. |
| 503 with an LLM error | Check `.env` (provider, key set), your provider's billing/limits, or the daily call limit. |
| "Gemini free-tier rate limit reached" | Free Gemini keys allow only a few requests per minute and a daily cap. Set `MIN_SECONDS_BETWEEN_CALLS=5` in `.env`, wait a minute, or try tomorrow. |
| Port 8000 is busy | Set `PORT=8001` in `.env`. |
| Searches stopped finding old documents | You changed `EMBEDDING_BACKEND`. Re-upload documents (or run `python -c "from app.ingest.pipeline import reindex_all; reindex_all()"`). |

## 12. FAQ

**Does IPOLens tell me whether an IPO is good?** No. It surfaces facts and risks from the filing and refuses to give buy/sell/subscribe advice.

**Is my data sent anywhere?** In MOCK mode nothing leaves your computer. In LIVE mode, the question and the retrieved passages are sent to your LLM provider. PDFs, the database and embeddings stay local.

**Can the AI be tricked by text inside a PDF?** IPOLens treats document text as data, removes sentences that look like instructions, and tests this in the safety evals. No defence is perfect, so always check the cited source.

**Can I use it for free?** Yes: set `LLM_PROVIDER=gemini` in `.env` and put a free key from Google AI Studio after `GEMINI_API_KEY=`. Don't add billing to that Google project and it can never cost money.

**Why can't Ask tell me the GMP?** GMP is unofficial grey-market data. It is never in a DRHP or RHP, so IPOLens only knows the GMP values you enter on the **IPO & GMP** page (with a source label). Once entered, Ask answers GMP, price band, lot size and date questions from that data and cites it as "IPO & GMP data". You can also fetch it: set `ENABLE_GMP_FETCH=true` and `GMP_SOURCE_URL=<an https page that lists GMPs in a table>` in `.env`, restart, then click **Fetch GMP from source** on the IPO & GMP page. IPOLens shows what it found and saves it only when you click **Save**, labelled with the site's name. It has no built-in site: pick one whose terms allow automated reading (it also obeys the site's robots.txt). Pages that draw their table with JavaScript cannot be read. While fetching is on, IPOLens also fills the IPO details (price band, lot size, issue size, open/close/allotment/listing dates, category, status) and the GMP from that site automatically: when you open the IPO & GMP page and when you ask an IPO or GMP question, at most once every 5 minutes per company (the "Refresh now" button skips the wait). It follows the company's link on the list page (same site only) to read the dates and lot size. Fetched values overwrite the fields the site provides and are labelled with the site's name; GMP keeps one row per day. If the site cannot be reached, it uses what is already saved.

**What is the amber "not yet disclosed" tag?** A DRHP leaves the price band, share count and some amounts blank, printed as [●], because they are fixed later. They appear in the RHP. Upload the RHP when it is filed, or type the terms on the IPO & GMP page.

**How do I remove a company?** Upload page, Companies list, **Delete**. It removes its filings, numbers, IPO terms and GMP. It cannot be undone.

**Why do I see MOCK?** No API key is configured. The mock answers by picking the sentences that best match your question. It is useful for trying the app and for tests.

## 13. Glossary

| Term | Meaning |
|---|---|
| **DRHP** | Draft Red Herring Prospectus. The draft offer document filed with SEBI before the IPO. |
| **RHP** | Red Herring Prospectus. The near-final offer document, which includes the price band. |
| **GMP** | Grey Market Premium. An unofficial, unregulated estimate of the premium the shares trade at before listing. |
| **OFS** | Offer for Sale. Existing shareholders sell shares. The company gets none of that money. |
| **Fresh issue** | New shares issued by the company. The company receives the money. |
| **QIB** | Qualified Institutional Buyer (large institutions such as mutual funds). |
| **NII** | Non-Institutional Investor (applicants above Rs. 2 lakh who are not QIBs). |
| **RII** | Retail Individual Investor (applicants up to Rs. 2 lakh). |
| **EPS** | Earnings Per Share. Profit divided by number of shares. |
| **PAT** | Profit After Tax. |
| **EBITDA** | Earnings Before Interest, Taxes, Depreciation and Amortisation. A rough measure of operating profit. |
| **P/E** | Price-to-Earnings ratio. Share price divided by EPS. |
| **ROE** | Return on Equity. Profit divided by shareholders' equity. |
| **ROCE** | Return on Capital Employed. Operating profit relative to the capital used. |
| **Net worth** | Shareholders' funds: share capital plus reserves. |
| **Price band** | The lowest and highest price at which you can bid. |
| **Lot size** | The minimum number of shares you must bid for, in multiples of this number. |
| **Anchor investors** | Large institutions who are allotted shares a day before the issue opens, at the issue price. |
| **Restated financials** | Past financial statements re-presented on a consistent basis for the offer document. |
