---
name: ind-smartmoney
description: >-
  India "follow the smart money" layer: NSE/BSE bulk and block deals, SEBI PIT insider-trading
  disclosures (promoter, director, KMP buys and sells), and new promoter pledges, scored into an
  accumulation / distribution / neutral signal over a lookback window, with optional watch-list of
  funds or investors to highlight. Use when the user asks "who is buying XYZ", "insider buying",
  "promoter buying", "bulk deals", "block deals", "is a big fund accumulating", or wants to copy a
  well-known investor's disclosed trades.
---

# ind-smartmoney

## 1. Gather disclosures

- **Bulk / block deals**: NSE "Bulk Deals" and "Block Deals" archives (and BSE equivalents), or
  screener-mcp's announcements / deals tools. Save as `trader/cache/deals.json`:
  `[{"date": "2026-11-20", "symbol": "XYZ", "client": "ABC Mutual Fund", "side": "BUY", "qty": 1000000, "price": 100.5}]`
- **Insider trades (SEBI PIT Reg. 7)**: NSE "Insider Trading" disclosures. Save as
  `trader/cache/insider.json`:
  `[{"date": "2026-11-25", "symbol": "XYZ", "person": "...", "category": "Promoter", "mode": "Market Purchase", "value_inr": 50000000}]`
  Keep the exchange's `mode` text (Market Purchase, Market Sale, Pledge Creation, Revocation...).

## 2. Run

```bash
python skills/ind-smartmoney/scripts/smartmoney.py --symbol XYZ --deals trader/cache/deals.json \
    --insider trader/cache/insider.json --lookback 90 --watch "ABC Mutual Fund,Famous Investor"
```

Merges into `trader/outputs/smartmoney.json` keyed by symbol.

## Scoring (in `shared/research.py`)

- Net bulk/block value in the window: buy +1 / sell -1
- Insider buys > 2x sells: +2; sells > 2x buys: -2
- Any new promoter pledge: -2 (revocations and releases do not count)
- Every watched-entity deal is a buy: +1
- Score >= 2 accumulation, <= -2 distribution, else neutral

## Report and caveats

Give the signal, the ₹ Cr figures and the named entities as printed. Say plainly:
disclosures lag the trade (PIT filings within 2 trading days; deals are end-of-day), a single
block deal is often a stake transfer, not conviction, and copying a disclosed trade means buying
after the price may already have moved. This is a research input for ind-plan, never a signal to
trade on its own.
