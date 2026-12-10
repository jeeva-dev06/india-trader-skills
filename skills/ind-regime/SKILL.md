---
name: ind-regime
description: >-
  Indian market regime check: NIFTY trend (EMA 50/200), India VIX, FII/DII cash flows, GIFT Nifty
  premium and advance/decline breadth, scored by a deterministic script into risk_on / neutral /
  risk_off with an exposure multiplier that ind-budget applies to position risk. Use when the user
  asks "how is the market", "is it a good time to buy", "market mood", "FII selling", "VIX", or at
  the start of a trading day before any new entry.
---

# ind-regime

## Data to gather first (the agent fetches, the script scores)

| input | where | flag |
| --- | --- | --- |
| NIFTY 50 daily bars, 1-2 years | Groww MCP candles for NIFTY, or `^NSEI` via yfinance (automatic) | `--nifty FILE` (optional) |
| India VIX close | Groww MCP quote `INDIAVIX`, NSE website | `--vix 13.4` |
| FII / DII net cash (₹ Cr, last 10 sessions) | NSE "FII/DII trading activity" page | `--flows flows.json` |
| GIFT Nifty premium vs last NIFTY close, % | NSE IX quote | `--gift-premium 0.25` |
| Advances / declines | NSE market breadth | `--advances --declines` |

Save MCP or web data to `trader/cache/` as JSON first. `flows.json` is
`{"fii": [..daily net ₹ Cr, oldest first..], "dii": [...]}`.

## Run

```bash
python skills/ind-regime/scripts/regime.py --vix 13.4 --flows trader/cache/flows.json --gift-premium 0.2
```

Writes `trader/outputs/regime.json`:
`{"regime": "risk_on|neutral|risk_off", "score": -5..5, "components": {...}, "exposure_multiplier": 1.0|0.6|0.3}`.

## Scoring (fixed in `shared/research.py`)

- Trend: close vs EMA50 (+1/-1), EMA50 vs EMA200 (+1/-1)
- VIX: <14 +1, 14-20 0, 20-25 -1, >=25 -2
- FII+DII 10-day net: positive +1, negative -1
- GIFT Nifty premium: >0.3% +1, < -0.3% -1
- Breadth A/D: >1.5 +1, <0.67 -1
- Score >= 2 risk_on, <= -2 risk_off, else neutral.

Missing inputs are simply left out of the score; say which were missing. A regime file from an
earlier day is ignored by ind-budget, so re-run each trading day.

## Report

State the regime, the score, and each component's value and sign exactly as printed. Do not add a
forecast. In risk_off, say plainly that ind-budget will size new trades at 30% of normal risk.
