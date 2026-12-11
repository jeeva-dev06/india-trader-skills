---
name: ind-broker
description: >-
  Order executor and trade journal for Groww (primary) or Zerodha Kite (secondary). Renders a ticket
  for each ind-risk PASS, records the user's explicit yes for ONE order word for word, then either
  fills it in the paper ledger with Indian charges and slippage, prints the exact Groww MCP order
  arguments, sends it through the official growwapi SDK after a SEBI static-IP preflight, or fills the
  groww.in order form in Chrome and leaves the final button to the user. Monitors open trades for
  stop, trailing stop, target and time exits. Also
  guides GTT and SL-L protective orders and logs closed trades with their tax head (STCG/LTCG/
  speculative/F&O) for an FY tax estimate. Use when the user says "check my positions", "should I
  sell", "monitor my holdings", "open it in Chrome", "place the order", "buy it",
  "execute", "paper trade it", "set my stop loss", "GTT", "journal this trade", "my tax this year",
  or after ind-risk passes.
---

# ind-broker

The only skill that can lead to a real order, so it is the strictest. In `groww_chrome` mode the
second and third gates are the user's own click on Groww (see below). In every other mode each order
needs **three gates, every time**:

1. **ind-risk passed this exact order today** (fingerprint match, checked in code).
2. **The user typed an explicit yes for this one order** in the chat (checked in code).
3. **The agent's own permission prompt**: the Groww MCP order tool, or the `broker.py execute`
   command in `groww_api` mode, is set to *ask* / *Needs approval*, and the user clicks Allow once.

A BUY with no setup or from a study-only plan is refused here too (`no_setup`), even if an old
`risk_verdict.json` says PASS. Never add or rename a `setup` to get an order through.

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

## groww_chrome: the agent fills the form, the user submits it

For `broker_mode: "groww_chrome"` (only the user sets it). Needs the `chrome-devtools` MCP server
for the browser and the `groww` MCP server for read-only quotes, holdings, positions and margin.
Without chrome-devtools, give the user the ticket values to type in themselves.

**Hard rule, no exceptions: stop before the final Buy / Sell / Confirm / Place Order button. Never
click it, never press Enter or any other key, never submit by script.** A "yes" or "just do it" in
chat does not change this.

1. ind-risk must have passed this exact order in the last `pass_max_age_min` (15) minutes. Run
   `broker.py show`, then:

   ```bash
   python skills/ind-broker/scripts/broker.py chrome --index 1 [--slug larsen-toubro-ltd]
   ```

   If it refuses, fix the cause (usually: run ind-risk again). Never build the form without it.
2. Follow `steps` in the printed payload with chrome-devtools. Open only `https://groww.in`. Use
   `take_snapshot` before every click and click only elements you can name: the stock search result,
   the Buy or Sell tab, Delivery or Intraday, and the quantity and price fields. The side tab and the
   final button can carry the same word; if you cannot tell them apart, do not click, ask the user.
3. **Logged out** (Login / Sign up shown, or a password, MPIN or OTP prompt): stop and ask the user
   to log in themselves. Never ask for, read or type a password, MPIN, OTP or TPIN.
4. Take a new snapshot and compare symbol, exchange, side, product, quantity and limit price with
   the payload. Any mismatch: say so and stop.
5. Outline the filled fields and the final button by passing `highlight_function` to
   `evaluate_script`. Use that function as printed and run no other script on the page.
6. Print the full summary in chat: quantity, limit price, order value, stop-loss, target, charges,
   gross and net reward:risk, every reminder (DDPI and cancelling the old stop on a sell, the 15:05
   square-off for MIS) and the protective order values. Then ask the user to review and click the
   final button themselves, and wait.
7. After the user says it filled, record their words and the real fill:

   ```bash
   python skills/ind-broker/scripts/broker.py fill --index 1 --price 4112.5 --qty 3 --reply "filled at 4112.5"
   ```

   A filled BUY is saved as an open trade in `trader/journal.json` (entry, quantity, stop, trailing
   rule, targets) and a filled SELL closes it. Never run `fill` without the user saying it filled.
8. For a buy, remind the user to place the protective GTT / SL-L now, with the printed values.

## Monitor open trades and prepare exits

When asked, or whenever the user is watching a position:

1. From the Groww MCP read tools (last traded price, holdings, today's positions) write
   `trader/cache/live.json`, with quantities exactly as Groww reports them:

   ```json
   {"as_of": "2026-12-11T11:00:00+05:30", "quotes": {"TCS": 4012.5},
    "holdings": {"TCS": 10}, "positions": {}}
   ```

2. Run it:

   ```bash
   python -m shared.position_monitor [--live trader/cache/live.json] [--no-write]
   ```

   Each open trade gets `HOLD`, `TRAIL_STOP` (with the new stop: the user moves the GTT),
   `EXIT_TARGET`, `EXIT_STOP` or `EXIT_TIME`. Exit code 1 means there is something to sell, 2 means
   the data was refused (stale or incomplete).
3. Exits are written to `orders.json` as LIMIT sells, never for more than Groww shows. In
   `groww_chrome` mode go straight on: run ind-risk, `broker.py show`, then `broker.py chrome` for
   each READY exit and fill the Sell form as above, without waiting to be asked. A BLOCK is reported
   with its reason. ind-risk needs the symbol's row in `market_snapshot.json`.

The monitor checks only when it is run. It is not a live stop: keep a GTT or SL order at the broker.
In `paper` mode the same monitor uses the paper ledger and the exits go through approve and execute.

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
python skills/ind-broker/scripts/broker.py journal open       # trades the monitor is watching
python skills/ind-broker/scripts/broker.py journal review     # expectancy, drawdown, slippage, rule breaks
python skills/ind-broker/scripts/broker.py journal summary --fy FY2026-27
python skills/ind-broker/scripts/broker.py journal export --out trader/journal_FY2026-27.csv --fy FY2026-27
```

Paper fills and confirmed `groww_chrome` fills are journalled automatically; use `journal add` only
for trades made some other way. Take `--charges` from `python -m shared.charges_calc ... --json` or the contract note. The summary
applies Indian set-off rules (STCL against STCG/LTCG, LTCL only LTCG, speculative loss only
speculative income, F&O loss never against salary) and estimates capital-gains tax (STCG 20%,
LTCG 12.5% above ₹1.25 lakh, 4% cess). Business income is taxed at slab rates and is not estimated.
It is an estimate, not tax advice.

## What it never does

- Never places two orders on one yes, or any order from a scheduled/background task.
- Never clicks a final order button in Chrome, or touches a Groww login, MPIN, OTP or TPIN field.
- Never sets `GROWW_ENABLE_LIVE_ORDERS`, changes `broker_mode`, or switches paper to live.
- Never asks for, reads, prints or stores API keys or tokens.
- Never calls exit-all / cancel-all / square-off-all tools (the capability check lists them as
  dangerous).
