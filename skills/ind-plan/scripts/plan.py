#!/usr/bin/env python3
"""Build and validate plan.json from technical.json (+ events.json event risk).

  python plan.py build RELIANCE [--style swing] [--targets 2,3] [--allow-unaligned]
  python plan.py validate [--file trader/outputs/plan.json]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import plan_schema, sizing, symbols, technical  # noqa: E402
from shared.india_constants import IST, constants_meta  # noqa: E402
from shared.workspace import load_config, output_path, read_json, write_json  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("symbol")
    b.add_argument("--style", default="swing", choices=plan_schema.STYLES)
    b.add_argument("--targets", default="2,3", help="R multiples, comma-separated")
    b.add_argument("--stop-buffer-atr", type=float, default=0.5)
    b.add_argument("--allow-unaligned", action="store_true",
                   help="build even when timeframes are not aligned (marked in the plan)")
    v = sub.add_parser("validate")
    v.add_argument("--file")
    a = p.parse_args(argv)
    today = dt.datetime.now(IST).date()

    if a.cmd == "validate":
        plan = read_json(a.file or output_path("plan"), None)
        if plan is None:
            print("error: no plan.json", file=sys.stderr)
            return 2
        res = plan_schema.validate_plan(plan, today)
        print(json.dumps(res, indent=2))
        return 0 if res["valid"] else 1

    sym = symbols.to_exchange(a.symbol)
    tech = (read_json(output_path("technical"), {}) or {}).get(sym)
    if not tech:
        print(f"error: no technical analysis for {sym}; run ind-technical first", file=sys.stderr)
        return 2
    if not tech["aligned"] and not a.allow_unaligned:
        print(json.dumps({"symbol": sym, "built": False, "reason": tech["summary"],
                          "hint": "no aligned setup; wait, or pass --allow-unaligned to study it"}, indent=2))
        return 1
    ev = (read_json(output_path("events"), {}) or {}).get(sym, {})
    event_list = [f"{u['date']} {u['event']}" for u in ev.get("upcoming", []) if u.get("scope") != "MARKET"]
    event_list += [f"{r['date']} {r['subject']}" for r in ev.get("recent_high_impact", [])]
    sector = ((read_json(output_path("market_snapshot"), {}) or {}).get(sym) or {}).get("sector")
    plan = technical.build_plan(sym, tech, a.style, a.stop_buffer_atr,
                                tuple(float(x) for x in a.targets.split(",")),
                                sector=sector, event_risk=event_list, today=today)
    if not tech["aligned"]:
        plan["unaligned"] = True
    check = plan_schema.validate_plan(plan, today)
    plan["validation"] = check
    if check["valid"]:
        sizing.annotate_reward_risk(plan, load_config())
    plan.update(constants_meta())
    write_json(output_path("plan"), plan)
    print(json.dumps(plan, indent=2))
    return 0 if check["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
