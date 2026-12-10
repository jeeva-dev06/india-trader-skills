#!/usr/bin/env python3
"""INR position sizing -> outputs/orders.json.

  python size.py plan                      # size outputs/plan.json (risk-based)
  python size.py targets --file targets.json   # portfolio weights -> whole-share buys
Risk per trade is scaled by the regime exposure multiplier when outputs/regime.json is from today.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import derivatives, plan_schema, sizing  # noqa: E402
from shared.brokers.paper_broker import PaperBroker  # noqa: E402
from shared.india_constants import IST, STOCK_LOT_WARNING, constants_meta  # noqa: E402
from shared.workspace import home, load_config, output_path, read_json, write_json  # noqa: E402


def portfolio_state(cfg: dict) -> dict:
    """Paper mode: the paper ledger. Live modes: trader/portfolio.json saved from Groww holdings."""
    if cfg["broker_mode"] == "paper":
        led = PaperBroker(starting_cash=cfg["paper_starting_cash_inr"] or cfg["capital_inr"]).load()
        return {"cash": led["cash"], "positions": led["positions"], "source": "paper_ledger"}
    pf = read_json(home() / "portfolio.json", None)
    if pf is None:
        raise SystemExit("error: live mode needs trader/portfolio.json (cash + positions from Groww)")
    return {**pf, "source": "portfolio.json"}


def fno_lot(plan: dict, cfg: dict) -> int:
    """Lot size for a FUT/OPT plan; 1 for cash plans. Never guesses a stock lot or an expiry."""
    segment = str(plan.get("segment") or "CASH").upper()
    if segment not in derivatives.SEGMENTS:
        if plan.get("fno"):
            raise SystemExit('error: F&O plan needs "segment": "FUT" or "OPT"')
        return 1
    expiry = derivatives.parse_expiry(plan.get("expiry"))
    if expiry is None:
        raise SystemExit("error: F&O plan needs expiry (YYYY-MM-DD): lot sizes depend on the contract")
    sym = plan["symbol"].upper()
    lot = derivatives.verified_lot(sym, expiry, cfg)
    if lot is None:
        raise SystemExit(f"error: add {sym} to verified_lot_sizes in config.json. {STOCK_LOT_WARNING}")
    if plan.get("lot_size") and plan["lot_size"] != lot:
        raise SystemExit(f"error: plan lot_size {plan['lot_size']} does not match the verified lot {lot}")
    return lot


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    t = sub.add_parser("targets")
    t.add_argument("--file", required=True)
    a = p.parse_args(argv)
    cfg = load_config()
    pf = portfolio_state(cfg)
    today = dt.datetime.now(IST).date()

    regime = read_json(output_path("regime"), None)
    mult, regime_note = 1.0, "no regime.json: full risk"
    if regime:
        mtime = dt.datetime.fromtimestamp(output_path("regime").stat().st_mtime, IST).date()
        if mtime == today:
            mult = regime["exposure_multiplier"]
            regime_note = f"{regime['regime']} -> risk x{mult}"
        else:
            regime_note = "regime.json is stale: full risk; re-run ind-regime"
    scaled = {**cfg, "max_risk_pct_per_trade": cfg["max_risk_pct_per_trade"] * mult}

    if a.cmd == "plan":
        plan = read_json(output_path("plan"), None)
        if not plan:
            print("error: no plan.json; run ind-plan", file=sys.stderr)
            return 2
        chk = plan_schema.validate_plan(plan, today)
        if not chk["valid"]:
            print(json.dumps({"error": "plan invalid", **chk}, indent=2))
            return 1
        sym = plan["symbol"]
        lot = fno_lot(plan, cfg)
        fseg = str(plan.get("segment") or "CASH").upper()
        derivative = fseg in derivatives.SEGMENTS
        held_key = derivatives.contract_id(sym, fseg, plan.get("expiry"), plan.get("strike"),
                                           plan.get("option_type"))
        pos = pf["positions"].get(held_key, {})
        pos_val = pos.get("qty", 0) * pos.get("avg_price", 0)
        sec = (plan.get("sector") or "UNKNOWN").upper()
        sec_val = sum(p["qty"] * p["avg_price"] for p in pf["positions"].values()
                      if (p.get("sector") or "UNKNOWN").upper() == sec)
        segment = "intraday" if plan["style"] == "intraday" else "delivery"
        if derivative:
            segment = "futures" if fseg == "FUT" else "options"
        bse = str(plan.get("exchange", "")).upper() in ("BSE", "BFO") or sym in derivatives.BSE_INDICES
        sz = sizing.size_position(plan["entry"]["price"], plan["stop"]["price"], scaled, pf["cash"],
                                  pos_val, sec_val, segment, lot, "BSE" if bse else "NSE",
                                  target=plan["targets"][0]["price"])
        orders = [plan_schema.plan_to_order(plan, sz["qty"], lot)] if sz["qty"] > 0 else []
        out = {"created_by": "ind-budget", "mode": cfg["broker_mode"], "regime": regime_note,
               "sizing": sz, "orders": orders, **constants_meta()}
        for k in ("gross_rr", "net_rr", "charge_drag_pct", "charge_drag_warning"):
            if k in sz:
                out[k] = sz[k]
        if derivative:
            out["lot_warning"] = STOCK_LOT_WARNING
    else:
        targets = read_json(a.file, [])
        orders = sizing.allocate_targets(targets, cfg, pf["cash"])
        out = {"created_by": "ind-budget", "mode": cfg["broker_mode"], "regime": regime_note,
               "orders": orders, **constants_meta()}
    write_json(output_path("orders"), out)
    print(json.dumps(out, indent=2))
    return 0 if out["orders"] else 1


if __name__ == "__main__":
    sys.exit(main())
