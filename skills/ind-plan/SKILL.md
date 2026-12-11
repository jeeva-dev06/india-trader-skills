---
name: ind-plan
description: >-
  Trade planner: turns the technical analysis (and the news event risk) into a validated plan.json
  with entry (limit), stop below the swing low with an ATR buffer, R-multiple targets with partial
  exits, a Chandelier ATR trailing stop, a time stop and an invalidation rule. Validates any plan,
  including one the user writes. Use when the user says "plan a trade on XYZ", "where do I put my
  stop", "set targets", "make a trade plan", or after ind-technical shows an aligned setup.
---

# ind-plan

## Build

```bash
python skills/ind-plan/scripts/plan.py build RELIANCE [--style swing|positional|intraday|auto] [--targets 3,4] [--stop-buffer-atr 0.5]
python skills/ind-plan/scripts/plan.py build RELIANCE --style intraday --intraday trader/cache/RELIANCE_5m.json --index trader/cache/NIFTY_5m.json --budget <inr> [--leverage 5]
```

## Intraday (MIS)

Save today's 5 or 15 minute candles from the Groww historical-candle tool and pass the file with
`--intraday`. The script drops the forming bar, refuses stale bars, and only works between 09:30 and
14:30 IST. It looks for an opening-range breakout (stop at the middle of the range) or a VWAP
pullback (stop below the pullback low). No setup means no plan. Every intraday plan carries the
manual square-off warning: close by 15:05 IST to avoid Groww's ₹50 + GST auto square-off fee.
These intraday setups are **not backtested** (ind-timemachine replays daily bars): say so.

`--index` is required: NIFTY 5-minute candles from Groww (segment INDEX), saved whole so the previous
session warms up the EMAs. `shared.intraday.index_direction` reads it as BULLISH (close above the
session TWAP, EMA9 above EMA21, EMA9 rising, EMA21 not falling), BEARISH (the mirror image), CHOPPY
(mixed) or UNKNOWN (stale, not 5-minute, or fewer than 24 bars). BEARISH or UNKNOWN: no plan.
CHOPPY: the plan is built with a warning. The direction is copied into the plan and the order.

Needs `technical.json` for the symbol (run ind-technical first). It refuses to build when the
timeframes are not aligned; `--allow-unaligned` builds a study plan marked `"unaligned": true`
that you must call out. A study plan can never be traded: ind-risk and ind-broker block it. Events from `events.json` are copied into `event_risk`.

Plan rules (in `shared/technical.py`):

- **Entry**: limit at the last close, valid 3 days.
- **Stop**: min(last swing low, entry - 1 ATR) - 0.5 ATR.
- **Targets**: entry + 3R and + 4R by default, each capped at chart resistance (swing high, 20-day
  high, support/resistance clusters) and never stretched past it; exits split evenly.
- **Reward:risk**: `gross_rr` (price only) and `net_rr` (after Groww + statutory charges).
- **Trail**: Chandelier, 22 periods, 3x ATR, activated at +1R.
- **Time stop**: 15 trading days (swing), 1 (intraday, product MIS).

## Validate (any plan, including hand-written ones)

```bash
python skills/ind-plan/scripts/plan.py validate [--file my_plan.json]
```

Checks: long only, stop < entry < targets in rising order, exit percentages sum to 100, stated R
matches the prices, stop width between 0.5 and 4 ATR (warnings), expiry of the entry, event risk.

## Schema

See the docstring in `shared/plan_schema.py`. Every price is in ₹. ind-budget reads
`entry.price`, `stop.price`, `targets[0].price`, `style` and `sector`.

## Report

Entry, stop, targets, risk per share and stop distance in ATR exactly as printed, plus every
warning and event. Then: next steps are ind-timemachine (does this setup have an edge?) and
ind-budget (how many shares?).
