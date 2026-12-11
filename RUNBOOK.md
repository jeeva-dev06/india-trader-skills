# Daily runbook (NSE cash equity, paper first)

All times IST. Run commands from the repo root. `SYM` is a bare NSE symbol. Lines starting with
**Ask:** are prompts for your agent; the rest are shell commands. Numbers come from script output,
never from mental arithmetic.

## Pre-market (08:45 to 09:15)

```bash
python skills/ind-trader/scripts/status.py
python skills/ind-regime/scripts/regime.py --vix <india_vix> --flows trader/cache/flows.json
python skills/ind-news/scripts/events.py --symbol SYM --announcements trader/cache/ann_SYM.json --events trader/cache/events_SYM.json
```

- Run `events.py` once for every open position and every watchlist name.
- **Ask:** "Run ind-regime with today's India VIX and FII/DII flows, then ind-news on my open
  positions and watchlist. List anything that blocks a new entry or threatens a stop."
- If your Groww MCP session has expired, authenticate again.

## Scan and plan (09:30 to 15:00)

**Ask:** "Run /ind-trader on my watchlist. Stop at the ticket and wait for my yes."

```bash
python -m shared.bhavcopy
python skills/ind-screener/scripts/screen.py --input trader/cache/universe.json
python skills/ind-analyst/scripts/redflags.py --input trader/cache/fundamentals_SYM.json
python skills/ind-smartmoney/scripts/smartmoney.py --symbol SYM --deals trader/cache/deals.json --insider trader/cache/insider.json
python skills/ind-technical/scripts/mtf.py SYM
python skills/ind-plan/scripts/plan.py build SYM
python skills/ind-timemachine/scripts/timemachine.py SYM --from-plan
python skills/ind-budget/scripts/size.py plan
python skills/ind-risk/scripts/check.py
python skills/ind-broker/scripts/broker.py show
python skills/ind-broker/scripts/broker.py approve --index 1 --reply "<your reply, word for word>"
python skills/ind-broker/scripts/broker.py execute --index 1 --ltp <current_price>
```

- Stop on `edge_unproven`, `insufficient_sample` or any `BLOCK` unless you have a reason you can
  write down. A BLOCK is never overridden.
- One ticket, one yes.
- NSE Bhavcopy prices are not adjusted for splits or bonuses: check corporate actions before
  using them for indicators or replays.

## Chrome-assisted orders (`groww_chrome`)

Use this instead of `approve` and `execute` once you have switched modes yourself.

1. Log in to groww.in in Chrome. Turn on remote debugging (`chrome://inspect/#remote-debugging`).
2. **Ask:** "I have ₹<amount>. Analyse, run ind-risk, and fill the order in Chrome."
3. Within 15 minutes of the PASS: `python skills/ind-broker/scripts/broker.py chrome --index 1`.
4. Check every value on screen against the summary. **You** click Buy or Sell.
5. Say "filled at <price>"; the agent records it with `broker.py fill`.
6. Place the GTT (CNC) or SL-L (MIS) stop it printed.

`groww_api` is the other live route: paid Trade API subscription and a SEBI-whitelisted static IP.

## While positions are open

**Ask:** "Check my positions." The agent saves Groww prices, holdings and positions to
`trader/cache/live.json`, then runs:

```bash
python -m shared.position_monitor
```

- `TRAIL_STOP`: move your GTT to the new stop. `EXIT_*`: ind-risk, then sell.
- Cancel the old GTT when you sell, or it can sell a second time.
- Intraday: exit by 15:05; later, Groww squares off and charges ₹50 + GST.
- The monitor runs only when you ask. Keep a stop order at the broker.

## Post-market (15:45)

1. **Positions.** Paper: read `trader/paper_ledger.json`. Live: refresh `trader/portfolio.json`
   from Groww holdings, positions and funds.
2. **Stops.** For every open position, compare the day's low with its `stop_loss`.
   - The paper broker does **not** trigger stops or fill resting orders by itself. If a stop was
     hit, put the SELL through `ind-risk` and `ind-broker` like any other order.
   - Live: confirm a GTT or SL order exists in the Groww app for every holding.
3. **Journal.** Paper fills and confirmed Chrome fills are recorded automatically. Add by hand only
   trades made another way (charges from `python -m shared.charges_calc` or the contract note):

```bash
python -m shared.charges_calc --segment delivery --buy 1000 --sell 1100 --qty 10 --json
python skills/ind-broker/scripts/broker.py journal add --symbol SYM --trade-type delivery --qty 10 \
    --buy-price 1000 --sell-price 1100 --buy-date 2026-12-01 --sell-date 2026-12-10 --charges 55.2
```

## Weekly review (weekend)

```bash
python skills/ind-broker/scripts/broker.py journal review
python skills/ind-broker/scripts/broker.py journal summary --fy FY2026-27
python skills/ind-broker/scripts/broker.py journal export --out trader/journal_FY2026-27.csv --fy FY2026-27
```

- **Expectancy and drawdown:** `journal review`. Expectancy at or below zero means stop adding risk
  and review the setup.
- **Slippage:** `fill_vs_limit_pct` against `modelled_pct`.
- **Tax:** `journal summary` splits STCG, LTCG, speculative and F&O. It is an estimate.
- **Rule breaks:** `rule_breaks` must be empty. Also ask yourself: any limit edited mid-week? Any
  order placed in the Groww app that skipped `ind-risk`? The script cannot see those.

## Promotion gate: paper to live

All must be true. Only you change `broker_mode`.

- [ ] At least 20 closed paper trades in the journal (`closed_trades_ok`).
- [ ] Zero risk-engine bypasses (`no_rule_breaks`, plus your own check of the Groww app).
- [ ] Expectancy after charges is positive.
- [ ] Charges from `charges_calc` match actual Groww contract notes (check at least one small
      manual delivery buy and sell).
- [ ] DDPI is enabled on Groww, so holdings can be sold.
- [ ] Every Groww order, modify, cancel and GTT tool is under `ask` in your agent's settings file.
- [ ] Constants are fresh (`status.py` shows no warning) and next year's holiday list is loaded.

F&O stays paper-only: the broker refuses live derivative orders.
