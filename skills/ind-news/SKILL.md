---
name: ind-news
description: >-
  NSE/BSE corporate announcements, earnings dates and event risk for a stock: flags high-impact
  filings from the last 7 days (results, fund raising, credit rating, auditor/KMP resignation, SEBI
  orders, pledges, M&A, buybacks) and every scheduled event inside the planned holding window, plus
  market-wide dates (holiday-adjusted NIFTY/SENSEX weekly expiries, trading holidays). Use when the
  user asks "any news on XYZ", "when are results", "is there an event before I buy", "earnings
  risk", or before any plan is built.
---

# ind-news

## 1. Gather

- **Announcements**: NSE "Corporate Announcements" / BSE "Corporate Filings" for the symbol, or
  screener-mcp's announcements tool. Save `trader/cache/ann_<SYMBOL>.json`:
  `[{"date": "2026-12-08", "symbol": "XYZ", "category": "Credit Rating", "subject": "..."}]`
- **Scheduled events**: board meetings (results), record/ex-dates, AGMs, splits, from the exchange
  "Corporate Actions" and "Board Meetings" pages. Save `trader/cache/events_<SYMBOL>.json`:
  `[{"date": "2026-12-15", "symbol": "XYZ", "event": "Board meeting - financial results Q3"}]`
- Macro dates you know of (RBI policy, Budget) can be added with `"symbol": "MARKET"`.

## 2. Run

```bash
python skills/ind-news/scripts/events.py --symbol XYZ --announcements trader/cache/ann_XYZ.json \
    --events trader/cache/events_XYZ.json --horizon 15
```

The script adds NIFTY (Tuesday) and SENSEX (Thursday) weekly expiries, moved to the previous
trading day on holidays, and NSE holidays inside the window. Output merges into
`trader/outputs/events.json`; ind-plan copies the stock's events into `plan.event_risk`.

## Levels

- **high**: results inside the window, or a high-impact filing in the last 7 days -> avoid new
  entries or size down 50% until after the event.
- **medium**: other scheduled events -> note the date; tighten stops before it.
- **low**: nothing scheduled.

## Report

List each event with its date, and the level. Summarise filings in one line each; quote at most a
short phrase from any filing and link the exchange page. Do not predict the outcome of results.
