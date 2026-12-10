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
python skills/ind-plan/scripts/plan.py build RELIANCE [--style swing|positional|intraday] [--targets 3,4] [--stop-buffer-atr 0.5]
```

Needs `technical.json` for the symbol (run ind-technical first). It refuses to build when the
timeframes are not aligned; `--allow-unaligned` builds a study plan marked `"unaligned": true`
that you must call out. Events from `events.json` are copied into `event_risk`.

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
