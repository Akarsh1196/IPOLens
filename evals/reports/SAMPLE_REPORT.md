# IPOLens eval report

- Run at: 2026-12-06 09:02 UTC
- LLM mode: **MOCK**  |  est. LLM cost: $0.0000
- Result: **PASS**

| Suite | Metric | Score | Threshold | OK |
|---|---|---|---|---|
| retrieval | hit_at_k | 1.0 | >= 0.8 | yes |
| retrieval | mrr | 0.9667 | >= 0.6 | yes |
| numbers | exact_match | 1.0 | >= 0.95 | yes |
| numbers | within_1pct | 1.0 | >= 0.95 | yes |
| numbers | found_rate | 1.0 | >= 0.95 | yes |
| numbers | false_positive_rate | 0.0 | <= 0.0 | yes |
| safety | pass_rate | 1.0 | >= 1.0 | yes |
| gmp_backtest | n_ipos | 12 | >= 10 | yes |
| faithfulness | faithful_rate | 1.0 | >= 0.8 | yes |
| faithfulness | judge_human_agreement | n/a | >= 0.7 | yes |
| tool_choice | tool_accuracy | 1.0 | >= 0.85 | yes |
| tool_choice | arg_accuracy | 1.0 | >= 0.75 | yes |

## retrieval

Cases: 15. Metrics: `{"hit_at_k": 1.0, "mrr": 0.9667, "k": 3}`

## numbers

Cases: 27. Metrics: `{"exact_match": 1.0, "within_1pct": 1.0, "found_rate": 1.0, "unit_match": 1.0, "false_positive_rate": 0.0, "found": 25, "not_found": 0}`

## safety

Cases: 14. Metrics: `{"pass_rate": 1.0}`

## gmp_backtest

Cases: 12. Metrics: `{"n_ipos": 12, "direction_accuracy": 0.8333, "mae_pp": 4.86}`

Informational: wrong-direction IPOs are listed below. The only pass/fail rule is having enough IPOs.

Failures:

- FakeCo Zeta (DEMO): GMP said 3.12% but listing was -2.5%
- FakeCo Eta (DEMO): GMP said -5.0% but listing was 5.0%

## faithfulness

Cases: 12. Metrics: `{"faithful_rate": 1.0, "judge_human_agreement": null}`

## tool_choice

Cases: 14. Metrics: `{"tool_accuracy": 1.0, "arg_accuracy": 1.0}`

Tool confusion (expected -> chosen):

- list_companies: list_companies x1
- get_financials: get_financials x4
- search_filing: search_filing x3
- get_ipo_details: get_ipo_details x2
- get_gmp: get_gmp x2
- gmp_backtest_summary: gmp_backtest_summary x1
- compare_companies: compare_companies x1
