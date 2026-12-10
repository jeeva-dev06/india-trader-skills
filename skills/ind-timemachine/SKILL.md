---
name: ind-timemachine
description: >-
  Historical replay and Monte Carlo stress test for an NSE setup: walks years of daily bars
  forward, enters on the next open with slippage, exits on stop / target / time stop with
  gap-through handling, charges every trade the real Groww + STT + exchange + stamp + GST + DP
  costs, then bootstraps the R multiples 10,000 times (seeded) for expectancy, drawdown percentiles
  and risk of ruin. Use when the user asks "does this setup work", "backtest", "replay", "what is my
  edge", "worst drawdown", "Monte Carlo", or before risking money on a new plan.
---

# ind-timemachine

## Run

```bash
python skills/ind-timemachine/scripts/timemachine.py RELIANCE --file trader/cache/RELIANCE_5y.json
python skills/ind-timemachine/scripts/timemachine.py RELIANCE --from-plan        # stop/target/time stop from plan.json
```

Options: `--stop-atr 1.5 --target-r 2 --time-stop 15 --slippage-pct 0.05 --runs 10000
--trades-per-run 100 --seed 42 --risk-pct 1`. Use `--slippage-pct 0.15` for mid and small caps.
Fetches 5 years of bars when `--file` is not given.

The built-in setup is the EMA20/50 uptrend + RSI(14) dip below 45 (the same family as
ind-technical's pullback). One position at a time; signals while in a trade are skipped.

## Guardrail: NSE Bhavcopy prices are unadjusted

Historical prices from the NSE Bhavcopy MCP (`nse-bhavcopy`) are **not adjusted for splits or
bonuses**. A 1:1 bonus looks like a 50% crash. Always cross-check the stock's corporate actions
before computing multi-month indicators or backtests from NSE MCP data: adjust the bars, or use an
adjusted source, or do not report the result.

## Engine rules (in `shared/replay_engine.py`)

- Entry: next bar open x (1 + slippage). Exit fills x (1 - slippage).
- If a bar opens below the stop, the fill is the open (gap risk is real on NSE).
- When one bar touches both stop and target, the stop is assumed first (conservative).
- R multiple = net P&L after all charges / (initial risk x qty).
- Monte Carlo: fixed-fractional `risk_pct` per trade; ruin = drawdown >= 30%.

## Verdicts

- `insufficient_sample` under 10 trades: no statistic is meaningful, say so.
- `edge_positive`: expectancy > 0.1R and risk of ruin < 5%.
- `edge_unproven`: anything else.

## Report

Trades, win rate, average R, profit factor, total charges, exit reasons, then the Monte Carlo
p5/p50/p95 equity multiple, p50/p95/p99 max drawdown and risk of ruin, exactly as printed. Always
add: past replay is not a forecast, the sample is one stock, and survivorship and look-ahead in
your data can inflate results.
