---
name: ind-technical
description: >-
  Multi-timeframe technical analysis for NSE/BSE stocks: weekly bias (EMA20 weekly), daily setup
  (20-day breakout on volume, or pullback to EMA20 with RSI 40-55 above EMA50), optional intraday
  trigger (above VWAP and the first 15-minute high), plus RSI divergence, Fibonacci retracements and
  extensions, support/resistance clusters, ATR, ADX and a Chandelier trailing stop - all computed by
  script. Use when the user says "chart RELIANCE", "technical view", "is it a breakout", "support and
  resistance", "RSI divergence", "fib levels", or before building a plan.
---

# ind-technical

## Data

The script fetches daily bars itself (cache -> Groww API -> yfinance `.NS`). To use Groww MCP
candles instead, call the MCP candle tool, save the response to `trader/cache/<SYM>_daily.json`
and pass `--file`. For the intraday trigger, save 5-minute bars of the current session and pass
`--intraday`.

```bash
python skills/ind-technical/scripts/mtf.py RELIANCE
python skills/ind-technical/scripts/mtf.py RELIANCE --file trader/cache/RELIANCE_daily.json --intraday trader/cache/RELIANCE_5m.json
```

Writes `trader/outputs/technical.json` keyed by symbol.

## Guardrail: NSE Bhavcopy prices are unadjusted

Historical prices from the NSE Bhavcopy MCP (`nse-bhavcopy`) are **not adjusted for splits or
bonuses**. A 1:1 bonus looks like a 50% crash. Always cross-check the stock's corporate actions
before computing multi-month indicators or backtests from NSE MCP data: adjust the bars, or use an
adjusted source, or do not report the result.

Fetch NSE history with `python -m shared.bhavcopy [SYM ...]`: EQ series only, split/bonus
adjusted, with gaps and drops over 35% flagged. A blocking flag cuts the series to the clean
tail; under 60 clean bars the script refuses. Report any data-quality line it prints.

## Confluence rules (in `shared/technical.py`)

| timeframe | condition |
| --- | --- |
| weekly bias | up = close > EMA20w and EMA20w rising (vs 2 weeks ago) |
| daily setup | `breakout_20d`: close > prior 20-day high, volume >= 1.5x 20-day average, close > EMA50; or `pullback_to_ema20`: close > EMA50, within 2% of EMA20, RSI(14) 40-55 |
| intraday trigger | go = last close > session VWAP and > first-15-minute high |

`aligned` is true only when the weekly bias is up and a daily setup exists (and the trigger is
`go` when intraday bars were given). Long-only by design.

Also reported: last swing low/high (3-bar pivots), Fibonacci levels of that swing, the strongest
support/resistance clusters (1% tolerance), regular RSI divergences in the last 60 bars, ATR(14),
ADX(14) and the 22-period 3x ATR Chandelier stop.

## Report

Say ALIGNED or NOT ALIGNED first, then the three timeframes, then levels. Quote every number from
the output. Never draw a conclusion the rules do not produce ("looks bullish" is not a rule). If
not aligned, the right answer is usually "no trade yet", and say what would change it.
