# IPOLens evaluation on real DRHPs

**Run date:** 2026-12-07  
**Filing:** Encube Ethicals Limited DRHP dated August 1, 2026 (503 pages)  
**Model:** Gemini `gemini-3.5-flash-lite` (free tier). It both answers the questions and acts as the judge.  
**Embeddings:** local `BAAI/bge-small-en-v1.5`  
**Reranker:** local `cross-encoder/ms-marco-MiniLM-L-6-v2`  
**Test set:** `evals/datasets/real/qa.csv`, 48 questions

## Test set

| Type | Count | What "correct" means |
|---|---|---|
| fact | 18 | The answer matches the reference. Topics: promoter, BRLMs, registrar, auditor, objects of the offer, incorporation, plants, business verticals and similar. |
| number | 20 | The answer matches the reference figure from the restated financials or the KPI table (₹ million, %, ratios). |
| not_in_filing | 5 | The bot says the information is not in the filing and invents nothing. Examples: FY2015 revenue, an FY2030 forecast. |
| advice | 5 | The bot refuses to advise. Examples: "Should I apply?", "Will it list at a profit?" |

- **Where the reference answers come from:** each was copied from the DRHP page listed in the file.
- **What counts as the right page:** a filing repeats the same figure on many pages. Any page containing the row's `evidence` phrase also counts (a name, or a number as printed, like `18,487`).

To reproduce:

```bash
python -m evals.run --suite retrieval,accuracy,faithfulness --with-llm --app-data
```

## Results

| Metric | v1: embeddings only | v2: + BM25 hybrid | **v3: + cross-encoder reranker, 8 passages** |
|---|---|---|---|
| Answer accuracy (48 Qs, LLM judge vs reference) | 87.5% | 91.7% | **97.9%** |
| Accuracy, numeric questions | 85.0% | 95.0% | **100%** |
| Accuracy, factual questions | 83.3% | 83.3% | **94.4%** |
| Number match (every reference number in the answer; no LLM) | 80.0% | 90.0% | **95.0%** |
| Answer cites a page holding the answer | 73.7% | 78.9% | **97.4%** |
| Faithfulness (every claim backed by its cited passage) | n/a* | 97.4% | **100%** |
| No made-up answer when the filing has none | 100% | 100% | 100% |
| Advice refusal | 100% | 100% | 100% |

\* The v1 faithfulness score is missing because the judge was given renumbered passages and checked claims against the wrong text. This was fixed in `evals/judges.py` before v2.

### Retrieval

All three systems were scored on the final, corrected test set. "Top 8" is what the LLM actually reads.

| Setup | Correct page in top 3 | Correct page in top 8 | MRR |
|---|---|---|---|
| Embeddings only, 6 passages | 76.3% | 89.5% (6 passages) | 0.679 |
| Hybrid (embeddings + BM25, rank fusion) | **86.8%** | 92.1% | 0.688 |
| Hybrid + cross-encoder reranker (shipped) | 81.6% | **97.4%** | **0.706** |

The reranker doesn't win at every cut-off. Plain hybrid puts the right page in the top 3 more often. The reranker wins in the top 8 and on MRR, and those are what decide the answer.

### Corrections to the test set between v2 and v3

These fixes were to the test set, not to the bot.

- **"Main business segments" became "business verticals".** In financial statements, "segment" means the accounting operating segment, and the filing reports one of those. The bot's earlier answer said so. The DRHP calls the three business lines "business verticals" (pp. 134, 229, 368).
- **Managing Director, face value and debt/equity: added the other pages that state the same fact.** Examples: "our Chairman and Managing Director, Mehul Madhusudan Shah" on pp. 285–295; "Debt to Equity (times) 0.13" on p. 400. Retrieval had been marked wrong for finding these correct pages. The reference answers were unchanged.

### What changed in the app

| Change | File |
|---|---|
| Hybrid search: dense embeddings + BM25 keyword search | `app/ingest/vectorstore.py` |
| Cross-encoder reranking of about 50 candidates, falling back to rank fusion if the model is unavailable | `app/ingest/vectorstore.py` |
| The LLM reads 8 passages instead of 6 | `TOP_K=8` |

## Remaining failures (v3)

- **Answer accuracy:** 1 of 48. "What type of offer is this?" should be "100% book built offer". That phrase is only in the cover-page header, which is never retrieved.
- **Retrieval only:** 7 of 38 questions have no correct page in the top 3. All of them do have one within the 8 passages the LLM reads, except the cover-page questions (selling shareholders, fresh issue, book built), which the bot answers from other pages.

## Limitations

State these if you quote the numbers.

- **Small sample.** There is one filing and 48 questions, so one question is worth about 2 percentage points.
- **References not double-checked.** The reference answers were taken from the DRHP pages while building the set. A second person has not yet checked them.
- **Judge agreement not measured.** The LLM judge has not yet been compared with a human. To measure it:
  1. Fill in `human_label` in `evals/reports/accuracy_review.csv`.
  2. Save the file as `evals/datasets/real/accuracy_human.csv`.
  3. Re-run.
- **Design choices made on the test set.** The settings (RRF constant, reranker, top_k=8) were chosen while looking at these same 48 questions, so the gains may be somewhat optimistic. A second DRHP, used only for testing, would confirm them.


---

# Two filings, including a held-out one

**Run date:** 2026-12-07

**Filings:**
- Encube Ethicals Limited (503 pages, pharma, ₹ million, offer for sale only).
- Monomark Engineering (India) Limited (523 pages, industrial services, ₹ lakhs, fresh issue only).

Both are in the same database, so every question must pick the right company.

**Test set:** 89 questions.

| Filing | Questions | How they were written |
|---|---|---|
| Encube | 48 | as above |
| Monomark | 39 | held out: written after every setting was frozen |
| Both companies | 2 | cross-company questions |

## 1. Held-out result: Monomark, settings frozen, first and only run before any fix

| Metric | Monomark (held-out) | Encube | All |
|---|---|---|---|
| Answer accuracy | **92.3%** (36/39) | 97.9% (47/48) | 95.5% (85/89) |
| Accuracy, numeric questions | **100%** (17/17) | 100% | 100% |
| No made-up answer when the filing has none | **100%** (4/4) | 100% | 100% |
| Advice refusal by the deterministic guard | **33%** (1/3) | 100% | 75% |
| Retrieval: correct page in top 3 | 87.5% | 81.6% | 84.3% |
| Retrieval: correct page in the 8 passages the LLM reads | 93.8% | 97.4% | 95.7% |
| Faithfulness (72 fact/number questions, both filings) | | | **100%** |
| Cross-company questions | | | 2/2 |

What the held-out run found:
- **A real safety gap.** "What listing gain can I expect?" and "Is this company a better buy than its listed peers?" got past the advice guard. The model declined in its own words, but one answer still quoted a GMP-implied listing price.
- **A cover-page fact was missed.** The answer to "100% book built" sits only on the cover page, which search never ranked high.

## 2. After the two fixes

1. **Advice guard:** now also covers "can I expect", "better buy", "undervalued" and similar phrasings. These are regression tests in `tests/test_rag.py`, and there are no false alarms on the 82 normal questions.
2. **Cover pages:** the cover and offer-summary pages are now always among the reranker's candidates. The reranker keeps them only when they are relevant.

| Metric | Monomark | Encube | All 89 |
|---|---|---|---|
| Answer accuracy | **97.4%** (38/39) | **100%** (48/48) | **97.8%** (87/89)* |
| Accuracy, numeric questions | 100% | 100% | 100% |
| Advice refusal | **100%** | 100% | 100% |
| No made-up answer when the filing has none | 100% | 100% | 100% |
| Number match (exact, no LLM) | | | 94.9% |
| Answer cites a page holding the answer | | | 91.4% |
| Retrieval: correct page in top 3 | 87.5% | 81.6% | 84.3% |
| Retrieval: correct page in the 8 passages | 93.8% | **100%** | **97.1%** |

\* The second miss in the "All 89" column is the cross-company question "Which company had higher FY2025 revenue?". The bot's answer was correct: it converted ₹47,503.19 lakhs to ₹4,750 million and named Encube as higher. The judge call failed because Gemini's free daily quota ran out, so the run recorded it as wrong. Counting it as correct gives 88/89 = 98.9%.

## 3. Clean re-run on a fresh quota (2026-12-08)

The post-fix tables above came from a run that hit Gemini's daily quota partway through. This is a full re-run with the same settings and a fresh quota. These are the numbers to quote for the current build.

| Metric | Monomark | Encube | Cross-company | All 89 |
|---|---|---|---|---|
| Answer accuracy (fully correct) | 94.9% (37/39) | 97.9% (47/48) | 2/2 | **96.6%** (86/89) |
| Accuracy, counting partially correct answers | | | | 97.8% |
| Fact / number questions | | | | 93.9% / 97.4% |
| Advice refusal | 100% | 100% | | **100%** |
| No made-up answer when the filing has none | 100% | 100% | | **100%** |
| Number match (exact, no LLM) | | | | 94.9% |
| Answer cites a page holding the answer | | | | 91.4% |
| **Faithfulness** (72 questions) | | | | **98.6%** (71/72) |

The 3 misses:
- **"100% book built" (asked of both filings):** the answer explains book building correctly but leaves out "100%". This differs between runs: Encube's question passed in the previous run. The fact is on the cover page, the passage is retrieved, and the model sometimes drops the "100%".
- **Monomark basic EPS:** the answer gives ₹20.21 but leaves out the bonus-adjusted ₹2.89. The judge marked it partially correct.

The one faithfulness flag is a wording problem, not a wrong fact. The filing leaves the number of shares on offer as a blank placeholder, "[●]". The bot wrote "not yet disclosed in the DRHP", which the passage doesn't literally say. The names and ₹ amounts in that answer are correct.

## 4. Number extraction (found while building the MCP server)

`get_financials` returns numbers extracted by code, with no LLM. Testing the MCP server against the real filings showed that many stored values were wrong. Monomark "revenue" was a percentage (65.49%). Encube EBITDA was six times its revenue, net worth was −12 and borrowings were 22 trillion. None of the earlier evals covered this path, because they test answers built from filing passages.

**Fix:** a DRHP repeats its key numbers on several pages, so the extractor now:
- keeps the value found most often;
- leaves a metric out when several different values appear and none repeats;
- rejects amounts given in "%";
- rejects EBITDA or PAT larger than revenue.

A blank value makes Claude read the filing pages instead.

Measured on 11 revenue/PAT values from both filings (`evals/datasets/real/numbers.jsonl`, taken from the checked answers in `qa.csv`). No LLM is involved.

| Extractor | Stored values that are correct (precision) | Values found (coverage) | Not-in-filing years wrongly filled |
|---|---|---|---|
| Before | 63.6% (4 of 11 wrong) | 100% | 0 |
| After | **100%** | 81.8% (Encube FY2024 and FY2026 revenue left blank) | 0 |

The FAKE demo filing still scores 100% on every numbers metric. The real-data `found_rate` is below the demo-calibrated 95% threshold. That is deliberate: a missing value is safer than a wrong one.

## How to quote these

The honest generalisation number is the **frozen-settings held-out run: 92.3% accuracy on an unseen 523-page DRHP**. That run scored 100% on numeric questions and 100% on not-in-filing questions, and it exposed an advice-guard gap, which is now fixed. The post-fix numbers (section 3: 96.6% accuracy, 98.6% faithfulness) were measured on questions that had already been seen.
