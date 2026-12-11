---
name: ind-risk
description: >-
  Hard deterministic risk gatekeeper for Indian equity orders. Checks every proposed order against
  the user's limits and Indian market rules and prints PASS or BLOCK with reasons: order format,
  symbol, holiday/session and MIS square-off, blocked list, F&O and short-selling permissions,
  ASM/GSM surveillance and F&O ban, market-cap and liquidity hygiene, circuit band, mandatory stop
  and target, net reward:risk after charges, max risk per trade, position, sector, cash buffer,
  daily/weekly drawdown halts, duplicates and the daily order limit. Writes risk_verdict.json bound
  to each exact order. Use when the user says "check my order", "is this safe", "risk check", "can I
  place this", and always before ind-broker.
---

# ind-risk

The gate between a proposal and the broker. **A BLOCK is final for that order**: it never goes to
the user for a yes and never reaches the broker. The agent cannot override it.

## Run

```bash
python skills/ind-risk/scripts/check.py            # reads trader/outputs/orders.json
python skills/ind-risk/scripts/check.py --json
python skills/ind-risk/scripts/check.py --no-write # look without recording
```

Exit code 0 = every order PASS, 1 = at least one BLOCK, 2 = missing input or bad config.

## Inputs

| file | why |
| --- | --- |
| `trader/outputs/orders.json` | the proposed orders (from ind-budget) |
| `trader/config.json` | the limits (copy `config.json.example`) |
| `trader/outputs/market_snapshot.json` | ltp, prev close, circuit band, mcap, traded value, sector, surveillance (from ind-screener; add rows by hand from Groww quotes if needed) |
| `trader/paper_ledger.json` or `trader/portfolio.json` | cash, positions, realised P&L |
| `trader/outputs/tickets.json` | what was already placed today |

Missing mcap or traded value for a new cash entry is a BLOCK ("fail closed"), not an assumption.

## Checks (in `shared/risk_engine.py`)

Orders are evaluated in file order as if each earlier PASS had filled, so a batch that breaks a
limit together is caught. Each verdict carries a fingerprint of the exact order.

- **setup**: every new entry must name the chart setup behind it (`setup` on the order). Missing,
  `"none"` or a study-only plan (`--allow-unaligned`) is a `no_setup` BLOCK, however good the
  reward:risk. Exits are not checked. Orders from `size.py targets` name no setup, so their buys block.
- **index** (long MIS entries only): the order's `index_direction` from ind-plan. BEARISH is a
  BLOCK; missing or UNKNOWN is a BLOCK (fail closed); CHOPPY passes with a warning. ind-broker
  repeats this check. CNC entries and exits are not checked.
- format, symbol; MIS disabled / after `mis_square_off` / on a holiday
- `blocked_symbols`; shorts (`allow_short`)
- F&O: blocked unless `allow_fno` is true; needs NFO/BFO, NRML or MIS, `expiry`, a verified
  `lot_size`, `lots`, and `strike` + `option_type` for options
- surveillance flags (`allow_surveillance`); F&O ban for new F&O entries
- mcap >= `min_mcap_cr`, avg traded value >= `min_avg_traded_value_cr`
- limit price inside the circuit band
- stop and target present, stop < entry < target
- risk at stop incl. charges <= `max_risk_pct_per_trade`; net reward:risk >= `min_reward_risk`;
  the target must cover round-trip charges
- order size within `min_order_inr`/`max_order_inr`; position <= `max_position_pct`; sector <=
  `max_sector_pct`; cash after the buy >= `cash_buffer_pct` (no margin)
- realised + open P&L beyond `daily_loss_limit_pct` / `weekly_loss_limit_pct` halts new buys
- duplicates in the batch or already placed today; `max_orders_per_day`

Warnings do not block, but say them: market closed (order would be AMO), unknown circuit band,
holiday list not loaded for the year, price near the upper circuit, unknown sector.

## Steps

1. Make sure `market_snapshot.json` has today's price data for every symbol.
2. Run `check.py`.
3. Tell the user each verdict in plain words. For a BLOCK, give the reason and the honest fix
   (smaller size, a different stock, wait). **Never edit a limit in config.json yourself** and
   never edit an order to squeeze it through.
4. If an order changes in any way, run the check again: ind-broker matches orders to verdicts by
   fingerprint, and a verdict from yesterday is not valid today.

A PASS only means the order may be shown to the user. It is not a recommendation and not a yes.
