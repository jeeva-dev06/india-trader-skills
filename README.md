# india-trader-skills

Twelve agent skills (`SKILL.md` + deterministic Python + tests) for **NSE/BSE research,
deterministic risk control, paper trading and human-confirmed execution**, with **Groww** as the
primary broker. Works with any agent that reads the `SKILL.md` convention (terminal or editor agents).

> **Not investment advice.** This is personal research tooling, used at your own risk. It is not a
> SEBI-registered adviser or research analyst. It never places a live order on its own: every order
> needs a risk PASS, your explicit yes for that single order, and your Allow on the agent's
> permission prompt.

## Quickstart (paper mode, 2 minutes)

```bash
git clone <this repo> && cd india-trader-skills
python -m pip install -r requirements.txt         # yfinance + pytest; the core is stdlib-only
cp trader/config.json.example trader/config.json  # set capital_inr and your limits
python -m pytest                                  # 160+ tests, all offline
python skills/ind-trader/scripts/status.py        # market session, constants freshness, next step
```

Then ask your agent: **"/ind-trader RELIANCE"**, or run the steps yourself:

```bash
python skills/ind-technical/scripts/mtf.py RELIANCE          # weekly -> daily -> intraday confluence
python skills/ind-plan/scripts/plan.py build RELIANCE         # entry, ATR stop, R targets, trail
python skills/ind-timemachine/scripts/timemachine.py RELIANCE --from-plan   # replay + 10,000-run Monte Carlo
python skills/ind-budget/scripts/size.py plan                 # INR sizing -> orders.json
python skills/ind-risk/scripts/check.py                       # hard PASS / BLOCK
python skills/ind-broker/scripts/broker.py show               # tickets; approve one; execute (paper)
```

`ind-risk` needs `trader/outputs/market_snapshot.json` (price, circuit band, market cap, traded
value, sector, surveillance). `ind-screener` writes it, or add the rows yourself from Groww quotes.
Missing liquidity data is a BLOCK, by design.

The day-to-day routine and the paper-to-live checklist are in [RUNBOOK.md](RUNBOOK.md).

## Any amount, any chat

State the amount and style in the chat ("I have ₹40,000, find me a swing trade"), or pass them:

```bash
python skills/ind-plan/scripts/plan.py build SYM --budget 40000 --style swing
python skills/ind-budget/scripts/size.py affordable --budget 40000     # which analysed stocks fit
python -m shared.position_monitor                                      # HOLD / TRAIL_STOP / EXIT_*
```

Intraday (MIS) needs `allow_intraday: true`, today's 5m bars (`--style intraday --intraday FILE`) and
is limited to entries between 09:30 and 14:30 IST. Small amounts often fail the charge test: Groww's
minimum brokerage and the DP fee on delivery sells are fixed costs.

## Placing orders: two live routes

| | `groww_chrome` | `groww_api` |
| --- | --- | --- |
| cost | free | paid Groww Trade API subscription |
| needs | Chrome + `chrome-devtools` MCP | API keys + a SEBI-whitelisted static IP |
| who submits | **you click the final Buy / Sell** | the script, after your yes and Allow |

`groww_chrome`: the agent opens the stock on groww.in, fills side, product, quantity and limit price,
outlines the form, prints the summary and stops. You review and click. It never handles your
password, MPIN or OTP. The stop before the final button is a rule the agent follows, backed by your
permission prompts; the code cannot intercept a browser click, so read each prompt. Check that your
use of browser automation is allowed by Groww's terms.

## Connect Groww (MCP, recommended)

```bash
cp .mcp.json.example .mcp.json                   # Groww hosted MCP: https://mcp.groww.in/mcp
# merge agent-settings.json.example into your agent's project settings so order tools always ask
```

In your MCP client's menu (usually `/mcp`), choose **groww**, **Authenticate** (OAuth in the browser; the session
lasts a day). Set `"broker_mode": "groww_mcp"` in `trader/config.json`. Then once per session:

```bash
python -m shared.brokers.capabilities --tools "<the MCP tool names your agent lists>"
```

so the skills know whether they can place orders through MCP or should hand you a ticket to place in
the Groww app. **Selling holdings needs DDPI** enabled in the Groww app.

### First Live MCP Discovery (do this before any order)

On 10 Dec 2026 the hosted Groww server listed 31 tools and **none that place, modify or cancel an
order**, although its consent screen asks for order access. Expect ticket-only execution: you place
the order in the Groww app. Check your own list, because Groww can add tools.

Command-line sign-in to the Groww server failed that day with "Invalid redirect URL". Adding it as a
custom connector in your assistant app worked; remove any local `groww` entry first, since it hides a
connector with the same address.

1. Connect `https://mcp.groww.in/mcp` first, on its own, and authenticate.
2. List the discovered Groww tool names (your agent's MCP menu shows them).
3. Update your agent's settings file so **every** discovered order, modify and cancel tool (including
   GTT and exit/square-off tools) is pinned under `permissions.ask`, never `allow`.
4. Run `python -m shared.brokers.capabilities --tools "<the names>"` and compare: any tool that can
   change an order and is not under `ask` means do not trade yet.

`.mcp.json.example` also lists NSE's two official servers (no auth): `nse-bhavcopy` (end-of-day,
**unadjusted** for splits and bonuses) and `cm-market` (cash quotes delayed 1-3 minutes).

### Chrome-assisted orders (`groww_chrome`)

1. `.mcp.json.example` includes `chrome-devtools` with `--autoConnect`. It needs Node and Chrome 144+.
2. In Chrome, turn on remote debugging at `chrome://inspect/#remote-debugging` and Allow the prompt
   when the agent connects. Use a Chrome profile that holds only Groww.
3. Merge `agent-settings.json.example`, log in to groww.in yourself, and set
   `"broker_mode": "groww_chrome"` in `trader/config.json`.

### Optional: direct API (`growwapi`)

`"broker_mode": "groww_api"` uses Groww's official Python SDK (`pip install growwapi`) and needs a
paid Trade API subscription.
Credentials come only from environment variables (`GROWW_AUTH_TOKEN`, or `GROWW_API_KEY` +
`GROWW_API_SECRET`; optional `GROWW_STATIC_IP_PROXY`), never from files or chat. Before any order
the adapter checks your outbound IP against `expected_static_ip` in config (the SEBI static-IP
rule: whitelist it at groww.in/trade-api/api-keys) and refuses on a mismatch. You must also set
`GROWW_ENABLE_LIVE_ORDERS=1` yourself; the agent never sets it.

## Skills

| # | skill | does | writes |
| --- | --- | --- | --- |
| 01 | `ind-trader` | orchestrator, rules, status | - |
| 02 | `ind-regime` | NIFTY trend, India VIX, FII/DII, GIFT Nifty, breadth -> exposure multiplier | regime.json |
| 03 | `ind-screener` | Screener.in fundamentals + liquidity hygiene + surveillance exclusion | screen.json, market_snapshot.json |
| 04 | `ind-analyst` | forensic red flags: pledge, CFO/PAT, leverage, auditor, valuation | analysis.json |
| 05 | `ind-smartmoney` | bulk/block deals, SEBI PIT insider trades, pledges | smartmoney.json |
| 06 | `ind-news` | NSE/BSE announcements, results dates, expiries, holidays | events.json |
| 07 | `ind-technical` | MTF confluence, RSI divergence, Fibonacci, S/R, ATR, ADX, Chandelier | technical.json |
| 08 | `ind-plan` | validated plan.json: entry, stop, targets, ATR trail, time stop | plan.json |
| 09 | `ind-timemachine` | walk-forward replay with Indian costs + seeded Monte Carlo | replay.json |
| 10 | `ind-budget` | INR sizing, cash buffer, position/sector caps, lots | orders.json |
| 11 | `ind-risk` | hard deterministic gate | risk_verdict.json |
| 12 | `ind-broker` | tickets, paper/MCP/API/Chrome-assisted execution, exit monitor, GTT/SL-L guide, journal + tax | tickets.json, journal.json |

## Layout

```text
shared/india_constants.py   every rate, charge, tax rule, holiday, lot size and filter (LAST_VERIFIED_DATE + 120-day warning)
shared/charges_calc.py      Groww + STT + exchange + SEBI + stamp + GST + DP, net P&L, breakeven
shared/market_calendar.py   trading days, T+1, holiday-shifted NIFTY (Tue) / SENSEX (Thu) expiries, session phase
shared/symbols.py           .NS/.BO <-> exchange <-> NSE_SYMBOL, dots never become dashes
shared/indicators.py        RSI, MACD, EMA/SMA, ATR, ADX, Bollinger, VWAP, Fibonacci, divergence, Chandelier, S/R
shared/risk_engine.py       PASS/BLOCK rules        shared/replay_engine.py   replay + Monte Carlo
shared/derivatives.py       F&O order fields and the fail-closed gate (paper only)
shared/review.py            weekly review figures
shared/sizing.py            position sizing         shared/plan_schema.py     plan.json schema
shared/research.py          regime, screen, red flags, smart money, event risk scorers
shared/technical.py         MTF confluence + plan builder
shared/tickets.py           three-gate tickets      shared/journal.py         journal + FY tax estimate
shared/tax_rules.py         STCG/LTCG/speculative/F&O heads and set-off rules
shared/data_provider.py     Groww API -> yfinance (.NS/.BO) -> CSV/JSON (incl. saved Groww MCP candles)
shared/session.py           per-chat budget, style, leverage      shared/affordability.py   what fits a budget
shared/intraday.py          ORB and VWAP pullback setups
shared/position_monitor.py  stop / trail / target / time exits for open trades
shared/brokers/             base (Order, ApprovedTicket), paper_broker, groww_api_adapter, groww_chrome, capabilities
skills/<name>/SKILL.md + scripts/   trader/ (gitignored runtime state)   tests/
```

## Keeping the rulebook current

All market numbers live in `shared/india_constants.py`, last verified **10 Dec 2026**. Every script
output carries `constants_warning` once they are more than 120 days old. Re-verify STT, NSE/BSE
transaction charges, Groww pricing, lot sizes and the holiday list (NSE publishes the next year's
list in December; until it is added, 2027 dates only know fixed national holidays and are flagged
`calendar_known: false`).

## Credits

Built on ideas, rules and some adapted code from six MIT projects; see [CREDITS.md](CREDITS.md).
MIT licensed, see [LICENSE](LICENSE).
