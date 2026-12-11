#!/usr/bin/env python3
"""Build and validate plan.json from technical.json (+ events.json event risk).

  python plan.py build RELIANCE [--style swing|positional|intraday|auto] [--targets 3,4] [--allow-unaligned]
                      [--budget INR] [--leverage 1-5] [--intraday 5m.json --index NIFTY_5m.json]
  python plan.py validate [--file trader/outputs/plan.json]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import intraday, plan_schema, session, sizing, symbols, technical  # noqa: E402
from shared.data_provider import DataError, load_file  # noqa: E402
from shared.india_constants import IST, constants_meta  # noqa: E402
from shared.workspace import load_config, output_path, read_json, write_json  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("symbol")
    b.add_argument("--style", default="swing", choices=session.STYLES)
    b.add_argument("--budget", type=float, help="rupees for this trade; replaces capital_inr")
    b.add_argument("--leverage", type=float, help="1-5, MIS only")
    b.add_argument("--intraday", help="today's 5m/15m bars saved from Groww (intraday style)")
    b.add_argument("--index", help="NIFTY 5m bars saved from Groww, with the previous session (intraday)")
    b.add_argument("--targets", default="3,4", help="R multiples, comma-separated")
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
    try:
        sess = session.make(a.budget, a.style, a.leverage)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    cfg = session.apply(load_config(), sess)
    a.style = session.resolve_style(a.style, cfg)
    tech = (read_json(output_path("technical"), {}) or {}).get(sym)
    snapshot = (read_json(output_path("market_snapshot"), {}) or {}).get(sym) or {}
    targets_r = tuple(float(x) for x in a.targets.split(","))
    if a.style == "intraday":
        if not a.intraday or not a.index:
            print("error: intraday needs --intraday <today's 5m bars from Groww> and "
                  "--index <NIFTY 5m bars from Groww>", file=sys.stderr)
            return 2
        try:
            bars, index_bars = load_file(a.intraday), load_file(a.index)
        except DataError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        found = intraday.find_setup(bars, cfg)
        direction = intraday.index_direction(index_bars, cfg)
        blocks = [] if found["setup"] != "none" else [found["reason"]]
        if direction["direction"] not in ("BULLISH", "CHOPPY"):
            blocks.append(f"NIFTY intraday direction {direction['direction']}: {direction['reason']}; "
                          "long MIS entries are blocked")
        if blocks:
            print(json.dumps({"symbol": sym, "built": False, "reason": "; ".join(blocks),
                              "index_direction": direction}, indent=2))
            return 1
        daily = (tech or {}).get("daily", {})
        plan = intraday.build_plan(sym, found, cfg, {"levels": daily.get("levels"),
                                   "prev_day_high": daily.get("high20")}, targets_r, snapshot.get("sector"))
        plan["index_direction"] = direction
        if direction["direction"] == "CHOPPY":
            plan["warnings"].append("NIFTY intraday direction is CHOPPY: the long has no market tailwind")
        return finish(plan, cfg, sess, today)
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
    plan = technical.build_plan(sym, tech, a.style, a.stop_buffer_atr, targets_r,
                                sector=snapshot.get("sector"), event_risk=event_list, today=today)
    if not tech["aligned"]:
        plan["unaligned"] = True
    return finish(plan, cfg, sess, today)


def finish(plan: dict, cfg: dict, sess: dict, today: dt.date) -> int:
    check = plan_schema.validate_plan(plan, today)
    plan["validation"] = check
    plan["session"] = {**sess, "style": plan["style"]}
    if check["valid"]:
        row = (read_json(output_path("market_snapshot"), {}) or {}).get(plan["symbol"])
        product = "MIS" if plan["style"] == "intraday" else "CNC"
        sizing.annotate_reward_risk(plan, cfg, session.leverage_for(product, row, cfg))
    plan.update(constants_meta())
    write_json(output_path("plan"), plan)
    print(json.dumps(plan, indent=2))
    return 0 if check["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
