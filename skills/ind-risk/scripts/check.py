#!/usr/bin/env python3
"""Hard risk gate: outputs/orders.json -> outputs/risk_verdict.json. Exit 0 = all PASS, 1 = any BLOCK.

  python check.py [--orders FILE] [--no-write] [--json]
Never edits an order and never loosens a limit. A PASS is not the user's approval.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import risk_engine, session, tickets  # noqa: E402
from shared.brokers.paper_broker import PaperBroker  # noqa: E402
from shared.india_constants import IST  # noqa: E402
from shared.workspace import ConfigError, home, load_config, output_path, read_json, write_json  # noqa: E402


def history_and_portfolio(cfg: dict, market: dict, today: dt.date) -> tuple[dict, dict]:
    monday = today - dt.timedelta(days=today.weekday())
    if cfg["broker_mode"] == "paper":
        pb = PaperBroker(starting_cash=cfg["paper_starting_cash_inr"] or cfg["capital_inr"])
        led = pb.load()
        portfolio = {"cash": led["cash"], "positions": led["positions"]}
        realized_today = pb.realized_pnl_since(today)
        realized_week = pb.realized_pnl_since(monday)
    else:
        pf = read_json(home() / "portfolio.json", None)
        if pf is None:
            raise SystemExit("error: live mode needs trader/portfolio.json (cash + positions)")
        portfolio = pf
        realized_today = float(pf.get("realized_today", 0.0))
        realized_week = float(pf.get("realized_week", 0.0))
    unreal = 0.0
    for sym, pos in portfolio["positions"].items():
        ltp = (market.get(sym) or {}).get("ltp")
        if ltp:
            unreal += (ltp - pos["avg_price"]) * pos["qty"]
    return ({"placed_today": tickets.placed_today(today), "realized_today": realized_today,
             "realized_week": realized_week, "unrealized": unreal}, portfolio)


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--orders")
    p.add_argument("--no-write", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        cfg = load_config()
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 2
    doc = read_json(a.orders or output_path("orders"), None)
    if not doc:
        print("error: no orders.json; run ind-budget", file=sys.stderr)
        return 2
    orders = doc["orders"] if isinstance(doc, dict) else doc
    try:
        sess = session.make(base=doc.get("session") if isinstance(doc, dict) else None)
    except ValueError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 2
    cfg = session.apply(cfg, sess)
    market = read_json(output_path("market_snapshot"), {}) or {}
    now = dt.datetime.now(IST)
    history, portfolio = history_and_portfolio(cfg, market, now.date())
    portfolio = {**portfolio, "cash": session.spendable_cash(portfolio.get("cash", cfg["capital_inr"]), cfg)}
    res = risk_engine.evaluate(orders, cfg, portfolio, market, history, now)
    res["session"], res["capital_inr"] = sess, cfg["capital_inr"]
    if not a.no_write:
        write_json(output_path("risk_verdict"), res)
    if a.json:
        print(json.dumps(res, indent=2))
    else:
        for v in res["verdicts"]:
            o = v["order"]
            print(f"{v['verdict']:<5} #{v['index']} {o.get('side')} {o.get('qty')} {o.get('symbol')} "
                  f"@ {o.get('price') or 'MKT'}")
            for r in v["reasons"]:
                print(f"        BLOCK  {r}")
            for w in v["warnings"]:
                print(f"        warn   {w}")
        s = res["summary"]
        if sess.get("budget_inr"):
            print(f"Limits applied to the session budget ₹{cfg['capital_inr']:,.0f}.")
        print(f"{s['passed']} passed, {s['blocked']} blocked. Cash after passed orders: "
              f"₹{s['cash_after_passed']:,.0f}. Market: {res['market_phase']}.")
        if res.get("constants_warning"):
            print(res["constants_warning"])
    return 0 if res["summary"]["blocked"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
