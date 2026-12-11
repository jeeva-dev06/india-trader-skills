---
name: ind-trader
description: >-
  Master orchestrator for Indian stock market (NSE/BSE) research and paper trading with Groww as
  the primary broker. Runs the pipeline regime -> screener -> analyst/smart money/news -> technical
  -> plan -> timemachine -> budget -> risk -> broker, one deterministic script per step, and keeps
  every number out of the model's head. Use when the user says "/ind-trader", "find me a trade",
  "run the pipeline", "what should I look at today on NSE", "start my trading day", or asks how the
  pack works.
argument-hint: "[symbol or 'scan'] [₹ budget] [swing|intraday|auto]"
---

# ind-trader — the orchestrator

This pack is for **personal research, deterministic risk control, paper trading and human-confirmed
execution** on NSE/BSE. It is not investment advice and it never places a live order on its own.

## This chat's budget and style

Take the amount, style and leverage from what the user says in this chat. Never assume an amount or a
holding period; if no amount was given for a new buy, ask. Pass them to the scripts:

```bash
python skills/ind-trader/scripts/status.py --budget <inr> --style auto
python skills/ind-plan/scripts/plan.py build SYM --budget <inr> --style swing
```

- `--budget` replaces `capital_inr` for this trade and caps the cash used. Percentage limits stay.
- `--style swing` is CNC delivery held for days, on daily/weekly bars. `intraday` is MIS on 5 or
  15 minute bars. `auto` picks intraday only inside the 09:30-14:30 IST entry window with
  `allow_intraday` on, otherwise swing.
- `--leverage` (1 to 5) applies to MIS in liquid stocks only; CNC is always 1x. Say that leverage
  magnifies losses.
- The values travel with the trade: plan.json -> orders.json -> risk_verdict.json.
- If a stock does not fit the budget or charges eat the edge, run
  `python skills/ind-budget/scripts/size.py affordable --budget <inr>`. It checks the stocks
  ind-technical has already analysed, so analyse a few liquid names first.

All commands run from the repository root. Every step writes one JSON file to `trader/outputs/`,
and the next step reads it. If a file is missing or stale, run the step that writes it.

## Intraday scan (MIS)

Start the session in the repository root, or the NSE `cm-market` server in `.mcp.json` does not load.

1. Save one Groww `get_ltp` response for the watchlist, then pre-rank it. Fetch 5-minute candles only
   for the names it selects (at most 5): `python -m shared.intraday rank quotes.json`
2. Save NIFTY 5-minute candles (segment INDEX) and read the direction:
   `python -m shared.intraday direction trader/cache/NIFTY_5m.json`
3. Build with `plan.py build SYM --style intraday --intraday <SYM 5m> --index <NIFTY 5m>`.
4. Before quoting a price as live, check its age by the feed's own timestamp, never by the order the
   tool calls ran in: `python -m shared.intraday feed ages.json` (list of `{source, symbol, ts}`).
   Over 15 s (`intraday_quote_max_age_s`) is stale for intraday pricing. Groww `tsInMillis` is in
   seconds; NSE `latestTimestamp` is IST.

## Golden rules (apply to every skill in the pack)

1. **Zero mental math.** Every indicator, size, charge, R multiple, probability and tax figure comes
   from a script in this repo. If no script computes a number, do not state the number.
2. **INR only, Indian symbols only.** `RELIANCE`, `RELIANCE.NS` (Yahoo), `500325.BO`. Never turn a
   `.` into `-`. Scripts normalise symbols; pass what the user typed.
3. **ind-risk is final.** A BLOCK cannot be argued with, edited around or overridden. Never change
   a limit in `trader/config.json`; only the user does that.
4. **One order, one yes.** Only ind-broker leads to an order, only for a READY ticket, only after the
   user's explicit yes for that single order, recorded verbatim.
5. **Paper by default.** `broker_mode` is `paper` unless the user changed it themselves.
6. **Never handle secrets.** API keys live in environment variables. Never ask for, read, print or
   store them. If the user pastes one, tell them to revoke it at groww.in/trade-api/api-keys.

## Start of every session

```bash
python skills/ind-trader/scripts/status.py
```

It prints the broker mode, whether the market is open (IST, holiday-aware), the constants
freshness warning (re-verify rates if shown), which handoff files are from today, and the next
skill to run. If a broker MCP is connected, run the capability check once per session:

```bash
python -m shared.brokers.capabilities --tools "<comma-separated MCP tool names you can see>"
```

## The pipeline

| step | skill | writes | needs |
| --- | --- | --- | --- |
| 1 | ind-regime | regime.json | NIFTY bars, India VIX, FII/DII flows |
| 2 | ind-screener | screen.json, market_snapshot.json | universe rows from screener-mcp |
| 3 | ind-analyst | analysis.json | fundamentals for shortlisted names |
| 4 | ind-smartmoney | smartmoney.json | bulk/block deals, SEBI PIT disclosures |
| 5 | ind-news | events.json | NSE/BSE announcements, results dates |
| 6 | ind-technical | technical.json | daily (+ optional 5m) bars |
| 7 | ind-plan | plan.json | technical.json, events.json |
| 8 | ind-timemachine | replay.json | 3-5 years of daily bars |
| 9 | ind-budget | orders.json | plan.json, regime.json, portfolio |
| 10 | ind-risk | risk_verdict.json | orders.json, market_snapshot.json |
| 11 | ind-broker | tickets.json, journal.json | risk_verdict.json, user's yes |

Open trades are checked with `python -m shared.position_monitor` (see ind-broker).

Short paths: a single symbol the user already likes can start at step 6. A held position the user
wants to exit goes straight to ind-budget (as a SELL order) -> ind-risk -> ind-broker.

## How to report

Lead with the verdict (aligned or not, PASS or BLOCK), then the numbers exactly as the scripts
printed them, then what would change the verdict. Say which data source and date each number came
from. Flag `constants_warning` whenever a script returns one.

## What it never does

- Never places, modifies or cancels an order outside ind-broker.
- Never runs the broker step from a scheduled or background task: nobody is there to say yes.
- Never promises returns or calls a trade "safe". A PASS is a rules check, not advice.
