#!/usr/bin/env python3
"""Bulk/block deals + SEBI PIT insider disclosures -> accumulation / distribution signal.

  python smartmoney.py --symbol RELIANCE --deals deals.json --insider insider.json [--watch "Fund A,Fund B"]
deals.json   = [{"date","symbol","client","side":"BUY|SELL","qty","price"}]
insider.json = [{"date","symbol","person","category","mode","value_inr"}]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import research, symbols  # noqa: E402
from shared.india_constants import IST, constants_meta  # noqa: E402
from shared.workspace import output_path, read_json, write_json  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--symbol", required=True)
    p.add_argument("--deals", help="bulk/block deals JSON")
    p.add_argument("--insider", help="insider (PIT) disclosures JSON")
    p.add_argument("--as-of", help="YYYY-MM-DD (default today IST)")
    p.add_argument("--lookback", type=int, default=90)
    p.add_argument("--watch", default="", help="comma-separated entity names to highlight")
    p.add_argument("--no-write", action="store_true")
    a = p.parse_args(argv)
    as_of = dt.date.fromisoformat(a.as_of) if a.as_of else dt.datetime.now(IST).date()
    res = research.smart_money(symbols.to_exchange(a.symbol),
                               read_json(a.deals, []) if a.deals else [],
                               read_json(a.insider, []) if a.insider else [],
                               as_of, a.lookback, [w for w in a.watch.split(",") if w])
    res.update(constants_meta())
    if not a.no_write:
        doc = read_json(output_path("smartmoney"), {})
        doc[res["symbol"]] = res
        write_json(output_path("smartmoney"), doc)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
