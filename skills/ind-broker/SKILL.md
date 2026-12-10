---
name: ind-broker
description: >-
  Order executor and trade journal for Groww (primary) or Zerodha Kite (secondary). Renders a ticket
  for each ind-risk PASS, records the user's explicit yes for ONE order word for word, then either
  fills it in the paper ledger with Indian charges and slippage, prints the exact Groww MCP order
  arguments, or sends it through the official growwapi SDK after a SEBI static-IP preflight. Also
  guides GTT and SL-L protective orders and logs closed trades with their tax head (STCG/LTCG/
  speculative/F&O) for an FY tax estimate. Use when the user says "place the order", "buy it",
  "execute", "paper trade it", "set my stop loss", "GTT", "journal this trade", "my tax this year",
  or after ind-risk passes.
---

# ind-broker

The only skill that can lead to a real order, so it is the strictest. Every order needs **three
gates, every time**:

1. **ind-risk passed this exact order today** (fingerprint match, checked in code).
2. **The user typed an explicit yes for this one order** in the chat (checked in code).
3. **The agent's own permission prompt**: the Groww MCP order tool, or the `broker.py execute`
   command in `groww_api` mode, is set to *ask* / *Needs approval*, and the user clicks Allow once.

## Commands

```bash
python skills/ind-broker/scripts/broker.py show
python skills/ind-broker/scripts/broker.py approve --index 1 --reply "<the user's reply, verbatim>"
python skills/ind-broker/scripts/broker.py execute --index 1 [--ltp 2450.5]
python skills/ind-broker/scripts/broker.py result --index 1 --status placed --broker-id <id>
```

## Steps, one order at a time

1. `show`. Only READY tickets go to the user. STALE or BLOCKED go back to ind-risk.
2. Show ONE ticket and ask: "Place this order? Reply yes or no." Never offer "yes to all".
3. `approve --reply "<their exact words>"`. "Not recorded" means it was not an explicit yes for
   this order ("sure", "ok", "yes to all", "yes but smaller", a yes naming another stock). Ask
   again. Never turn a reply into a yes yourself.
4. `execute`, which depends on `broker_mode`:
   - **paper**: fills in `trader/paper_ledger.json` at ltp ± slippage (0.05% large cap, 0.15%
     mid/small cap) with full Groww and statutory charges. A non-marketable limit rests as open.
   - **groww_mcp**: prints the exact arguments. Call the Groww MCP order tool with exactly those
     values (map field names to the tool's schema, change no value). The client's Allow once / Deny
     prompt appears. Then record `result --status placed|denied|failed --broker-id ...`.
   - **groww_api**: refuses unless `GROWW_ENABLE_LIVE_ORDERS=1` was set by the user, credentials
     are in environment variables, and the outbound IP (through `GROWW_STATIC_IP_PROXY` if set)
     equals `expected_static_ip` in config, which must be whitelisted at
     groww.in/trade-api/api-keys (SEBI static-IP rule for API orders).
5. A failed order is not retried without a new ind-risk check and a new yes.

## Futures and options

The broker repeats the F&O gate at `show`, `approve` and `execute`: blocked while `allow_fno` is
false, and always blocked outside paper mode, because live contract trading symbols are not built or
verified. A paper fill needs the contract's own price: `execute --ltp <premium or futures price>`.
Paper futures are held fully cash-collateralised, and expiry settlement is not simulated: close the
position before expiry.

## Groww specifics

- Groww hosted MCP: `https://mcp.groww.in/mcp`, OAuth, session expires daily. On 10 Dec 2026 it had
  no order tools (read, margin and screener tools only), so give the user the ticket to place in the
  Groww app unless the capability check finds an order tool.
- **Selling holdings needs DDPI** authorisation in the Groww app (or TPIN/eDIS each time).
- Protective stops: after a CNC buy fills, the safest stop is a **GTT** (good-till-triggered)
  SL order set in the Groww app or a GTT tool, at `stop_loss` from the plan. For an MIS trade, place
  an **SL-L** (stop-loss limit): trigger at the stop, limit 0.5-1% below it, so a gap does not leave
  it unfilled at a silly price. Each protective order is a new order: it goes through ind-risk (as a
  SELL of what is held) and needs its own yes.
- Zerodha Kite (secondary): hosted `https://mcp.kite.trade/mcp` excludes regular order placement
  but allows GTT; self-hosting github.com/zerodha/kite-mcp-server gives full order tools.

## Journal and tax

```bash
python skills/ind-broker/scripts/broker.py journal add --symbol TCS --trade-type delivery --qty 10 \
    --buy-price 3900 --sell-price 4200 --buy-date 2026-05-02 --sell-date 2026-09-01 --charges 64.2
python skills/ind-broker/scripts/broker.py journal review     # expectancy, drawdown, slippage, rule breaks
python skills/ind-broker/scripts/broker.py journal summary --fy FY2026-27
python skills/ind-broker/scripts/broker.py journal export --out trader/journal_FY2026-27.csv --fy FY2026-27
```

Take `--charges` from `python -m shared.charges_calc ... --json` or the contract note. The summary
applies Indian set-off rules (STCL against STCG/LTCG, LTCL only LTCG, speculative loss only
speculative income, F&O loss never against salary) and estimates capital-gains tax (STCG 20%,
LTCG 12.5% above ₹1.25 lakh, 4% cess). Business income is taxed at slab rates and is not estimated.
It is an estimate, not tax advice.

## What it never does

- Never places two orders on one yes, or any order from a scheduled/background task.
- Never sets `GROWW_ENABLE_LIVE_ORDERS`, changes `broker_mode`, or switches paper to live.
- Never asks for, reads, prints or stores API keys or tokens.
- Never calls exit-all / cancel-all / square-off-all tools (the capability check lists them as
  dangerous).
