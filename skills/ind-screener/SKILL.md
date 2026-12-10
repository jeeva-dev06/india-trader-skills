---
name: ind-screener
description: >-
  Fundamental + technical + liquidity screener for NSE/BSE stocks using Screener.in-style data
  (screener-mcp): market cap and traded-value hygiene floors, ASM/GSM surveillance exclusion, P/E vs
  industry, ROCE/ROE, debt, growth, promoter holding and pledge, and price above the 200-day EMA.
  Missing fundamentals are marked unverified; writes the market snapshot ind-risk needs. Use when the user says
  "screen stocks", "find quality midcaps", "shortlist", "stocks with low debt and high ROCE", or
  "build my watchlist".
---

# ind-screener

## 1. Gather the universe

Preferred: the **screener-mcp** server (github.com/LogeshR15/screener-mcp) run a screen or fetch
company ratios, then save rows to `trader/cache/universe.json` (a list) or a CSV. Each row:

```json
{"symbol": "RELIANCE", "sector": "ENERGY", "mcap_cr": 1650000, "avg_traded_value_cr": 1500,
 "pe": 24.1, "industry_pe": 18.0, "roce": 11.2, "roe": 9.1, "debt_to_equity": 0.4,
 "sales_growth_3y": 9.0, "profit_growth_3y": 6.0, "promoter_holding": 50.3, "promoter_pledge_pct": 0,
 "close": 2450, "ema200": 2380, "prev_close": 2440, "circuit_band_pct": 20,
 "surveillance": [], "is_financial": false}
```

- `avg_traded_value_cr`: 20-day average of price x volume, in ₹ Cr (compute it with
  `shared.data_provider` bars, never estimate).
- `ema200`: from `python skills/ind-technical/scripts/mtf.py` or `shared.indicators.ema`.
- `surveillance`: ASM / GSM / ESM / T2T / BE / BZ flags from the NSE surveillance lists.
- `circuit_band_pct`: the stock's price band (2/5/10/20), or `"No Band"` for F&O stocks.
- Symbols: bare exchange symbols. Screener uses `RELIANCE`; never `RELIANCE-NS`.

## 2. Run

```bash
python skills/ind-screener/scripts/screen.py --input trader/cache/universe.json [--rules my_rules.json]
```

Default rules (override any key with `--rules`): mcap >= ₹500 Cr and avg traded value >= ₹5 Cr
(hygiene, always on), P/E <= 1.5x industry, ROCE and ROE >= 12%, D/E <= 1 (skipped for financials),
3-year sales and profit growth >= 8%, pledge <= 25%, promoter holding >= 30%, close above EMA200.

Missing market cap, traded value, close or EMA200 **fails** the row. A missing fundamental (Groww
gives no ROCE or promoter pledge) is `unknown`: it is listed in that row's `unverified`, does not
fail the row and adds nothing to its score. Never assume a value.

Outputs: `trader/outputs/screen.json` (passed, ranked by score; failed, with reasons) and merges
liquidity/sector/surveillance/price fields into `trader/outputs/market_snapshot.json`.

## Report

The passed list with scores and each name's `unverified` fields, then a count of failures grouped by reason. A screen pass is a
starting shortlist, not a buy list: next are ind-analyst, ind-smartmoney, ind-news, ind-technical.
