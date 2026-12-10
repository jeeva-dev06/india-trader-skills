#!/usr/bin/env python3
"""Fundamental + technical + liquidity screen over rows saved from screener-mcp / Screener.in.

  python screen.py --input trader/cache/universe.json [--rules rules.json]
Writes outputs/screen.json and merges each row's mcap / liquidity / sector / surveillance /
prices into outputs/market_snapshot.json, which ind-risk reads.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import research, symbols  # noqa: E402
from shared.india_constants import constants_meta  # noqa: E402
from shared.workspace import output_path, read_json, write_json  # noqa: E402

SNAPSHOT_KEYS = ("ltp", "close", "prev_close", "circuit_band_pct", "mcap_cr", "avg_traded_value_cr",
                 "sector", "surveillance", "fno_ban")
NUMERIC = ("mcap_cr", "avg_traded_value_cr", "pe", "industry_pe", "roce", "roe", "debt_to_equity",
           "sales_growth_3y", "profit_growth_3y", "promoter_pledge_pct", "promoter_holding", "close",
           "ema200", "ltp", "prev_close", "circuit_band_pct")


def load_rows(path: str) -> list[dict]:
    if path.lower().endswith(".csv"):
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        for r in rows:
            for k in NUMERIC:
                if k == "circuit_band_pct" and str(r.get(k, "")).strip().lower() == "no band":
                    r[k] = "No Band"
                elif r.get(k) not in (None, ""):
                    r[k] = float(r[k])
                else:
                    r.pop(k, None)
            if isinstance(r.get("surveillance"), str):
                r["surveillance"] = [s for s in r["surveillance"].split("|") if s]
            r["is_financial"] = str(r.get("is_financial", "")).lower() in ("1", "true", "yes")
        return rows
    data = read_json(path, [])
    return data["rows"] if isinstance(data, dict) else data


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True)
    p.add_argument("--rules")
    p.add_argument("--no-write", action="store_true")
    a = p.parse_args(argv)
    rows = load_rows(a.input)
    for r in rows:
        r["symbol"] = symbols.to_exchange(r["symbol"])
    res = research.screen(rows, read_json(a.rules, {}) if a.rules else None)
    res.update(constants_meta())
    if not a.no_write:
        write_json(output_path("screen"), res)
        snap = read_json(output_path("market_snapshot"), {})
        for r in rows:
            entry = {k: r[k] for k in SNAPSHOT_KEYS if k in r}
            if "ltp" not in entry and "close" in entry:
                entry["ltp"] = entry["close"]
            snap.setdefault(r["symbol"], {}).update(entry)
        write_json(output_path("market_snapshot"), snap)
    print(json.dumps({"passed": res["passed"], "failed_count": len(res["failed"]),
                      "failed": res["failed"][:20]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
