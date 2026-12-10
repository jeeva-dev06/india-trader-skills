#!/usr/bin/env python3
"""Market regime from NIFTY bars, India VIX, FII/DII flows, GIFT Nifty premium and breadth.

  python regime.py --nifty trader/cache/NIFTY_1d.json --vix 13.4 --flows flows.json --gift-premium 0.2
  flows.json = {"fii": [-1200.5, 830.0, ...], "dii": [900.1, ...]}   (net ₹ Cr per day, oldest first)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import research  # noqa: E402
from shared.data_provider import DataError, get_bars  # noqa: E402
from shared.india_constants import constants_meta  # noqa: E402
from shared.workspace import output_path, read_json, write_json  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--nifty", help="NIFTY daily bars file (CSV/JSON); default fetches ^NSEI")
    p.add_argument("--vix", type=float)
    p.add_argument("--flows", help="JSON with fii/dii daily net ₹ Cr lists")
    p.add_argument("--gift-premium", type=float, help="GIFT Nifty premium vs NIFTY close, %%")
    p.add_argument("--advances", type=int)
    p.add_argument("--declines", type=int)
    p.add_argument("--no-write", action="store_true")
    a = p.parse_args(argv)
    try:
        bars, src = get_bars("NIFTY", file=a.nifty, period="2y")
    except DataError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    flows = read_json(a.flows, {}) if a.flows else {}
    try:
        res = research.market_regime(bars, a.vix, flows.get("fii"), flows.get("dii"),
                                     a.gift_premium, a.advances, a.declines)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    res.update({"source": src, "as_of": bars[-1]["date"], **constants_meta()})
    if not a.no_write:
        write_json(output_path("regime"), res)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
