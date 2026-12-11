---
name: ind-budget
description: >-
  INR position sizing: converts plan.json into an order with a risk-based share quantity (capital x
  max risk %, net of Groww and statutory charges at the stop), capped by the cash buffer, single-stock
  and sector limits and max order size, scaled by today's market regime, with F&O lot rounding; or
  turns portfolio weights into whole-share buy orders. Writes orders.json for ind-risk. Use when the
  user asks "how many shares", "position size", "how much should I buy", "allocate ₹2 lakh", or after
  a plan is built.
---

# ind-budget

## Run

```bash
python skills/ind-budget/scripts/size.py plan                                  # from trader/outputs/plan.json
python skills/ind-budget/scripts/size.py targets --file trader/cache/targets.json
python skills/ind-budget/scripts/size.py plan --budget <inr> [--leverage 5]    # this trade only
python skills/ind-budget/scripts/size.py affordable --budget <inr> [--style swing|intraday|auto]
```

`--budget` replaces `capital_inr` and caps the cash used; without it, the plan's own session is used.
`--leverage` applies to MIS in liquid stocks (`mis_min_traded_value_cr`) and widens the position room
only: risk at the stop is never levered.

`affordable` lists which analysed stocks fit the budget after charges (quantity, net reward:risk,
charge drag) and why the others do not. When a plan does not fit, `orders.json` carries
`alternatives_that_fit` and `min_budget_for_charges_inr`. Offer those; never raise a limit.

Buys from `targets` name no chart setup, so ind-risk blocks them (`no_setup`): use it to see whole
share quantities, and build a plan for anything you mean to buy.

`targets.json`: `[{"symbol": "TCS", "weight_pct": 30, "price": 4000, "sector": "IT", "stop_loss": 3700, "target": 4600}]`.

## Where the cash comes from

- `paper` mode: `trader/paper_ledger.json` (created with `capital_inr` on first use).
- `groww_mcp` / `groww_api`: `trader/portfolio.json`, which you save from the Groww holdings,
  positions and funds tools: `{"cash": 250000, "positions": {"TCS": {"qty": 10, "avg_price": 3900, "sector": "IT"}},
  "realized_today": 0, "realized_week": 0}`.

## Sizing rules (in `shared/sizing.py`)

1. Risk budget = capital x `max_risk_pct_per_trade` x regime multiplier (1.0 / 0.6 / 0.3, only if
   `regime.json` is from today).
2. qty = floor(risk budget / (entry - stop + charges per share at the stop)), solved iteratively
   because Groww brokerage is capped per order.
3. Capped by: cash minus `cash_buffer_pct`, `max_position_pct` (including what is already held),
   `max_sector_pct`, `max_order_inr`. The binding cap is reported.
4. F&O (off by default, paper only): add `"segment": "FUT"` or `"OPT"` and `expiry` to the plan
   (plus `strike` and `option_type` for options). Entry, stop and target are the contract's own
   prices (the premium for options), never the underlying's. Quantity is rounded down to whole lots.
   Index lots come from `lot_size(symbol, expiry)` in `shared/india_constants.py` (SENSEX is 25 for
   January 2027 expiries onwards). Stock lots are not stored: they revise periodically (36 stocks
   change January 2027), so the user adds the checked value to `verified_lot_sizes` in config.

The order carries `stop_loss`, `target` and `sector`, which ind-risk needs. Product is CNC for
swing/positional and MIS for intraday; F&O orders use NRML or MIS, never CNC.

`orders.json` also carries `gross_rr`, `net_rr` and, when round-trip charges exceed
`charge_drag_warn_pct` (15%) of the gross stop risk, a `charge_drag_warning`.

## Report

Both reward:risk figures, any `charge_drag_warning`, quantity, order value, risk at stop in ₹ and % of capital, the binding limit and the regime note,
as printed. If qty is 0, say the trade does not fit the limits; never suggest raising a limit.
Next: ind-risk.
