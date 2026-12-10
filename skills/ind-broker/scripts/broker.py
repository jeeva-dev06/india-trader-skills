#!/usr/bin/env python3
"""Order tickets, approval, execution (paper / Groww MCP payload / Groww API) and the journal.

  python broker.py show
  python broker.py approve --index 1 --reply "<the user's reply, word for word>"
  python broker.py execute --index 1 [--ltp 2450.5]     # paper fill, or the Groww MCP payload, or growwapi
  python broker.py result  --index 1 --status placed --broker-id ID   # after an MCP call
  python broker.py journal add|review|summary|export ...
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import journal, review, tickets  # noqa: E402
from shared.brokers.base import GateError  # noqa: E402
from shared.brokers.paper_broker import PaperBroker  # noqa: E402
from shared.india_constants import IST  # noqa: E402
from shared.workspace import load_config, output_path, read_json  # noqa: E402


def mcp_payload(t) -> dict:
    """The exact arguments for a Groww MCP order tool. Field names follow the Groww Trade API;
    map them to the tool's schema shown by the MCP client, without changing any value."""
    o = t.order
    p = {"trading_symbol": o.symbol, "exchange": o.exchange, "segment": o.segment,
         "transaction_type": o.side, "quantity": o.qty, "order_type": o.order_type,
         "product": o.product, "validity": o.validity,
         "order_reference_id": f"IND{t.risk_fingerprint[:12]}"}
    if o.price is not None:
        p["price"] = o.price
    if o.trigger_price is not None:
        p["trigger_price"] = o.trigger_price
    return p


def cmd_execute(a, cfg) -> int:
    t = tickets.approved_ticket(a.index, config=cfg)
    mode = cfg["broker_mode"]
    if mode == "paper":
        snap = (read_json(output_path("market_snapshot"), {}) or {}).get(t.order.contract_id, {})
        ltp = a.ltp or snap.get("ltp")
        pb = PaperBroker(starting_cash=cfg["paper_starting_cash_inr"] or cfg["capital_inr"])
        res = pb.place_order(t, ltp=ltp, mcap_cr=snap.get("mcap_cr"),
                             slippage_override_pct=cfg["slippage_override_pct"])
        tickets.record_result(a.index, res.status, res.order_id, res.message, res.fill_price, res.charges)
        print(json.dumps(res.__dict__, indent=2, default=str))
        return 0 if res.status in ("filled", "open") else 1
    if mode == "groww_mcp":
        print(json.dumps({"mode": "groww_mcp", "ticket": a.index, "call_tool_with": mcp_payload(t),
                          "after_call": f"broker.py result --index {a.index} --status placed|denied|failed "
                                        "--broker-id <groww order id>",
                          "reminder": "The MCP order tool must be set to ask / Needs approval."}, indent=2))
        return 0
    from shared.brokers.groww_api_adapter import GrowwApiAdapter, scrub
    try:
        adapter = GrowwApiAdapter.from_env(cfg["expected_static_ip"])
        res = adapter.place_order(t)
    except GateError as e:
        tickets.record_result(a.index, "failed", note=scrub(str(e)))
        print(f"REFUSED: {scrub(str(e))}", file=sys.stderr)
        return 1
    tickets.record_result(a.index, res.status, res.order_id, scrub(res.message))
    print(scrub(json.dumps({k: v for k, v in res.__dict__.items() if k != "raw"}, indent=2, default=str)))
    return 0 if res.status == "placed" else 1


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show")
    ap = sub.add_parser("approve")
    ap.add_argument("--index", type=int, required=True)
    ap.add_argument("--reply", required=True)
    ex = sub.add_parser("execute")
    ex.add_argument("--index", type=int, required=True)
    ex.add_argument("--ltp", type=float)
    rs = sub.add_parser("result")
    rs.add_argument("--index", type=int, required=True)
    rs.add_argument("--status", required=True, choices=["placed", "filled", "open", "denied", "failed", "rejected"])
    rs.add_argument("--broker-id")
    rs.add_argument("--note", default="")
    jr = sub.add_parser("journal")
    jsub = jr.add_subparsers(dest="jcmd", required=True)
    ja = jsub.add_parser("add")
    for f in ("symbol", "trade-type", "buy-date", "sell-date"):
        ja.add_argument(f"--{f}", required=True)
    for f in ("qty",):
        ja.add_argument(f"--{f}", type=int, required=True)
    for f in ("buy-price", "sell-price", "charges"):
        ja.add_argument(f"--{f}", type=float, required=True)
    ja.add_argument("--setup", default="")
    jsub.add_parser("review")
    js = jsub.add_parser("summary")
    js.add_argument("--fy", required=True, help="e.g. FY2026-27")
    je = jsub.add_parser("export")
    je.add_argument("--out", required=True)
    je.add_argument("--fy")
    a = p.parse_args(argv)
    cfg = load_config()
    today = dt.datetime.now(IST).date()
    try:
        if a.cmd == "show":
            verdict = read_json(output_path("risk_verdict"), None)
            if not verdict:
                print("error: no risk_verdict.json; run ind-risk", file=sys.stderr)
                return 2
            state = tickets.build(verdict, cfg["broker_mode"], today, cfg)
            n = len(state["tickets"])
            for t in state["tickets"]:
                print(tickets.render(t, n))
                print()
            ready = sum(t["status"] == "READY" for t in state["tickets"])
            print(f"{ready} READY of {n}. Ask the user about ONE ticket at a time.")
            return 0
        if a.cmd == "approve":
            t = tickets.approve(a.index, a.reply, today, cfg)
            print(f"Recorded your yes for ticket #{a.index}: {t['order']['side']} {t['order']['qty']} "
                  f"{t['order']['symbol']}. Next: broker.py execute --index {a.index}")
            return 0
        if a.cmd == "execute":
            return cmd_execute(a, cfg)
        if a.cmd == "result":
            print(json.dumps(tickets.record_result(a.index, a.status, a.broker_id, a.note), indent=2))
            return 0
        if a.jcmd == "add":
            print(json.dumps(journal.add_closed_trade(a.symbol, a.trade_type, a.qty, a.buy_price, a.sell_price,
                                                      a.buy_date, a.sell_date, a.charges, a.setup), indent=2))
        elif a.jcmd == "review":
            print(json.dumps(review.review(), indent=2))
        elif a.jcmd == "summary":
            print(json.dumps(journal.fy_summary(a.fy), indent=2))
        else:
            print(f"{journal.export_csv(a.out, a.fy)} trades -> {a.out}")
        return 0
    except GateError as e:
        print(str(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
