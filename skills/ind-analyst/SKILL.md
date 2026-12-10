---
name: ind-analyst
description: >-
  Deep fundamental and forensic red-flag audit of an Indian listed company: promoter holding trend
  and pledge, cash-flow conversion (CFO/PAT), receivables vs sales, leverage, interest cover,
  auditor resignation or qualification, contingent liabilities, related-party sales, valuation vs
  industry median and exchange surveillance. Deterministic verdict clean / caution / avoid. Use when
  the user says "analyse RELIANCE", "is this company clean", "check promoter pledge", "red flags",
  "forensic check", or before planning a positional trade.
---

# ind-analyst

## 1. Gather fundamentals

From screener-mcp (company page, shareholding, cash flow, peers) and the latest annual report /
exchange filings. Save to `trader/cache/fundamentals_<SYMBOL>.json`:

```json
{"symbol": "XYZ", "is_financial": false,
 "promoter_pledge_pct": 12.5, "promoter_holding_history": [55.1, 54.8, 54.0, 52.6],
 "cfo_3y_cr": 820, "pat_3y_cr": 1000, "receivables_growth_3y": 22, "sales_growth_3y": 14,
 "debt_to_equity": 0.6, "interest_coverage": 6.2, "auditor_resigned": false,
 "qualified_opinion": false, "contingent_liabilities_cr": 150, "net_worth_cr": 2400,
 "related_party_sales_pct": 4, "pe": 31, "industry_median_pe": 24, "surveillance": []}
```

`promoter_holding_history` is oldest first, quarterly. Leave out a field you could not source; the
script skips that check and you must say it was not checked.

## 2. Run

```bash
python skills/ind-analyst/scripts/redflags.py --input trader/cache/fundamentals_XYZ.json
```

Exit code 1 when any company is `avoid`. Results merge into `trader/outputs/analysis.json`.

## Rules (in `shared/research.py`)

| check | amber | red |
| --- | --- | --- |
| promoter pledge | > 25% | > 50% |
| promoter holding fall over the window | > 2 pp | |
| CFO / PAT (3y) | < 0.7 | < 0.4 |
| receivables growth vs sales growth | > +15 pp | |
| D/E (non-financials) | > 1.5 | > 2.5 |
| interest coverage | < 2x | < 1.2x |
| auditor resigned / qualified opinion | | any |
| contingent liabilities / net worth | > 50% | |
| related-party sales | > 20% | |
| P/E vs industry median | > 50% premium | |
| exchange surveillance (ASM/GSM...) | | any |

Verdict: any red -> `avoid`; two or more amber -> `caution`; else `clean`.

## Report

The verdict, then each flag with its detail, then which checks were not run for lack of data.
Quote sources (screener page, annual report year). No price targets.
