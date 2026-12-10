#!/usr/bin/env python3
"""Multi-timeframe confluence: weekly bias -> daily setup -> intraday trigger, with RSI divergence,
Fibonacci, support/resistance, ATR, ADX and a Chandelier stop.

  python mtf.py RELIANCE [--file daily.json] [--intraday 5m.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import symbols, technical  # noqa: E402
from shared.data_provider import DataError, get_bars, load_file  # noqa: E402
from shared.india_constants import constants_meta  # noqa: E402
from shared.workspace import output_path, read_json, write_json  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("symbol")
    p.add_argument("--file", help="daily bars CSV/JSON")
    p.add_argument("--intraday", help="intraday (5m) bars CSV/JSON for the trigger")
    p.add_argument("--no-write", action="store_true")
    a = p.parse_args(argv)
    try:
        sym = symbols.to_exchange(a.symbol)
        daily, src = get_bars(a.symbol, file=a.file, period="2y")
        intra = load_file(a.intraday) if a.intraday else None
    except (DataError, symbols.SymbolError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    res = technical.confluence(daily, intra)
    res.update({"symbol": sym, "source": src, "as_of": daily[-1]["date"], **constants_meta()})
    if not a.no_write:
        doc = read_json(output_path("technical"), {})
        doc[sym] = res
        write_json(output_path("technical"), doc)
    brief = {k: res[k] for k in ("symbol", "summary", "aligned", "weekly", "intraday")}
    brief["daily"] = {k: v for k, v in res["daily"].items() if k not in ("levels",)}
    print(json.dumps(brief, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
