#!/usr/bin/env python3
"""Event risk for one symbol: recent high-impact NSE/BSE announcements + scheduled events,
plus market-wide dates (NIFTY/SENSEX expiries, holidays) inside the holding window.

  python events.py --symbol RELIANCE --announcements ann.json --events events.json --horizon 15
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import market_calendar, research, symbols  # noqa: E402
from shared.india_constants import IST, NSE_HOLIDAYS, constants_meta  # noqa: E402
from shared.workspace import output_path, read_json, write_json  # noqa: E402


def market_events(today: dt.date, horizon: int) -> list[dict]:
    end = today + dt.timedelta(days=horizon)
    ev = []
    for idx in ("NIFTY", "SENSEX"):
        for e in market_calendar.weekly_expiries(idx, today, count=horizon // 7 + 2):
            d = dt.date.fromisoformat(e["date"])
            if d <= end:
                note = f" (moved from {e['nominal']}: {e['reason']})" if e["shifted"] else ""
                ev.append({"date": e["date"], "symbol": "MARKET", "event": f"{idx} weekly expiry{note}"})
    for d, name in NSE_HOLIDAYS.items():
        if today <= d <= end:
            ev.append({"date": d.isoformat(), "symbol": "MARKET", "event": f"market holiday: {name}"})
    return ev


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--symbol", required=True)
    p.add_argument("--announcements", help="corporate announcements JSON [{date,symbol,category,subject}]")
    p.add_argument("--events", help="scheduled events JSON [{date,symbol,event}]")
    p.add_argument("--today", help="YYYY-MM-DD (default today IST)")
    p.add_argument("--horizon", type=int, default=15)
    p.add_argument("--no-write", action="store_true")
    a = p.parse_args(argv)
    today = dt.date.fromisoformat(a.today) if a.today else dt.datetime.now(IST).date()
    events = (read_json(a.events, []) if a.events else []) + market_events(today, a.horizon)
    res = research.event_risk(read_json(a.announcements, []) if a.announcements else [], events,
                              symbols.to_exchange(a.symbol), today, a.horizon)
    res.update(constants_meta())
    if not a.no_write:
        doc = read_json(output_path("events"), {})
        doc[res["symbol"]] = res
        write_json(output_path("events"), doc)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
