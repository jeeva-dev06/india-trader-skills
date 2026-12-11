"""Deterministic exit monitor for the open trades in trader/journal.json.

The agent saves a fresh snapshot of Groww MCP data (this script cannot call MCP tools):

  trader/cache/live.json
  {"as_of": "2026-12-11T10:42:00+05:30",
   "quotes": {"LT": 4150.5},                     # or {"ltp": .., "day_high": ..}
   "holdings": {"LT": 3}, "positions": {}}      # quantities Groww shows (needed for live trades)

    python -m shared.position_monitor [--live FILE] [--no-write]

Statuses, checked in this order: EXIT_STOP, EXIT_TIME, EXIT_TARGET, TRAIL_STOP, HOLD.
Exits are written to outputs/orders.json as SELL orders; they still go through ind-risk.
This is a check, not a live stop: keep a GTT / SL order at the broker.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from . import journal, market_calendar, session
from .brokers.groww_chrome import floor_tick
from .brokers.paper_broker import PaperBroker
from .india_constants import IST
from .workspace import home, load_config, output_path, read_json, write_json

EXITS = ("EXIT_STOP", "EXIT_TIME", "EXIT_TARGET")


class MonitorError(RuntimeError):
    pass


def sessions_held(entry_date: str, today: dt.date) -> int:
    day, n = dt.date.fromisoformat(entry_date), 0
    while day < today:
        day = market_calendar.next_trading_day(day)
        n += 1
    return n


def evaluate(trade: dict, ltp: float, now: dt.datetime, config: dict, day_high: float | None = None) -> dict:
    """Pure: one open trade and one price -> status, quantity to sell and any new stop."""
    now = now.astimezone(IST)
    qty, entry, stop = trade["qty"], trade["entry_price"], trade["stop"]
    initial = trade.get("initial_qty", qty)
    out = {"id": trade["id"], "symbol": trade["symbol"], "product": trade["product"], "qty": qty,
           "ltp": ltp, "entry": entry, "stop": stop, "sell_qty": 0, "new_stop": None}
    seen = [trade.get("highest") or entry, ltp]
    if day_high and trade["entry_date"] < now.date().isoformat():   # entry-day high may predate the buy
        seen.append(day_high)
    out["highest"] = max(seen)

    def done(status: str, why: str, sell: int = 0) -> dict:
        return {**out, "status": status, "reason": why, "sell_qty": sell}

    if ltp <= stop:
        return done("EXIT_STOP", f"price {ltp} at or below the stop {stop}", qty)
    if trade["product"] == "MIS":
        exit_by = config.get("mis_exit_by", "15:05")
        if trade["entry_date"] < now.date().isoformat() or now.time() >= session.hhmm(exit_by):
            return done("EXIT_TIME", f"intraday position past {exit_by} IST", qty)
    elif trade.get("time_stop_days") and sessions_held(trade["entry_date"], now.date()) >= trade["time_stop_days"]:
        return done("EXIT_TIME", f"time stop: {trade['time_stop_days']} sessions held", qty)

    targets = trade.get("targets") or []
    booked_first = qty < initial
    if targets and ltp >= targets[-1]:
        return done("EXIT_TARGET", f"final target {targets[-1]} reached", qty)
    if len(targets) > 1 and ltp >= targets[0] and not booked_first:
        part = int(initial * (trade.get("exit_pcts") or [50])[0] / 100)
        return done("EXIT_TARGET", f"target 1 {targets[0]} reached", part if 0 < part < qty else qty)

    trail = trade.get("trail") or {}
    risk = entry - trade.get("initial_stop", stop)
    candidate = stop
    if (trail.get("method", "none") != "none" and trade.get("atr") and risk > 0
            and out["highest"] >= entry + trail.get("activate_at_r", 1.0) * risk):
        candidate = floor_tick(out["highest"] - trail.get("atr_mult", 3.0) * trade["atr"])
    if booked_first:
        candidate = max(candidate, floor_tick(entry))             # target 1 booked: no losing trade
    if candidate > stop:
        if ltp <= candidate:
            return done("EXIT_STOP", f"price {ltp} at or below the trailing stop {candidate}", qty)
        out["new_stop"] = candidate
        return done("TRAIL_STOP", f"raise the stop from {stop} to {candidate}")
    return done("HOLD", "no exit rule met")


def broker_quantities(trades: list[dict], live: dict, config: dict) -> dict[str, int]:
    """Quantity the broker actually holds for each trade id (never sell more than this)."""
    paper = PaperBroker(starting_cash=config["paper_starting_cash_inr"] or config["capital_inr"]).load()
    used: dict[tuple, int] = {}
    out = {}
    for t in trades:
        sym = t["symbol"]
        if t.get("mode") == "paper":
            have = (paper["positions"].get(sym) or {}).get("qty", 0)
            key = ("paper", sym)
        else:
            if "holdings" not in live or "positions" not in live:
                raise MonitorError("live.json needs Groww 'holdings' and 'positions' for live trades")
            have = live["positions"].get(sym, 0)
            if t["product"] == "CNC":
                have += live["holdings"].get(sym, 0)
            key = (t["product"], sym)
        out[t["id"]] = max(0, min(t["qty"], int(have) - used.get(key, 0)))
        used[key] = used.get(key, 0) + out[t["id"]]
    return out


def run(live: dict, config: dict, now: dt.datetime | None = None, write: bool = True) -> dict:
    now = (now or dt.datetime.now(IST)).astimezone(IST)
    trades = journal.open_trades()
    status = market_calendar.market_status(now)
    try:
        as_of = dt.datetime.fromisoformat(live["as_of"]).astimezone(IST)
    except (KeyError, ValueError, TypeError) as e:
        raise MonitorError("live.json needs an ISO 'as_of' time") from e
    age = (now - as_of).total_seconds() / 60
    warnings = []
    if status["phase"] == "open" and not -1 <= age <= config.get("quote_max_age_min", 5):
        raise MonitorError(f"quotes are {age:.0f} minutes old; fetch fresh Groww prices")
    if status["phase"] != "open":
        warnings.append("market is not open: prices are not live and orders cannot fill now")
    held = broker_quantities(trades, live, config)
    results, orders = [], []
    for t in trades:
        quote = (live.get("quotes") or {}).get(t["symbol"])
        quote = quote if isinstance(quote, dict) else {"ltp": quote}
        if not quote.get("ltp"):
            warnings.append(f"{t['symbol']}: no price in live.json, not checked")
            continue
        r = evaluate(t, float(quote["ltp"]), now, config, quote.get("day_high"))
        r["broker_qty"] = held[t["id"]]
        if held[t["id"]] < t["qty"]:
            warnings.append(f"{t['symbol']}: journal says {t['qty']}, broker shows {held[t['id']]}; "
                            "check for a triggered stop or an unrecorded sale")
        r["sell_qty"] = min(r["sell_qty"], held[t["id"]])
        if r["status"] in EXITS and r["sell_qty"] > 0:
            orders.append({"symbol": t["symbol"], "exchange": t.get("exchange", "NSE"), "side": "SELL",
                           "qty": r["sell_qty"], "order_type": "LIMIT", "product": t["product"],
                           "price": floor_tick(r["ltp"] * 0.999), "tag": r["status"].lower()})
        results.append(r)
        if write:
            changes = {"highest": r["highest"]}
            if r["new_stop"]:
                changes["stop"] = r["new_stop"]
            journal.update_open(t["id"], changes)
    if write and orders:
        write_json(output_path("orders"), {"created_by": "position-monitor",
                                           "mode": config["broker_mode"], "orders": orders})
    return {"checked_at": now.isoformat(timespec="seconds"), "results": results, "exit_orders": orders,
            "warnings": warnings,
            "next": ("run ind-risk, then broker.py show, then broker.py chrome for each PASS"
                     if orders else "nothing to sell")}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Check open trades against stops, targets and time limits")
    p.add_argument("--live", help="Groww snapshot (default trader/cache/live.json)")
    p.add_argument("--no-write", action="store_true")
    a = p.parse_args(argv)
    live = read_json(Path(a.live) if a.live else home() / "cache" / "live.json", None)
    if not journal.open_trades():
        print(json.dumps({"results": [], "next": "no open trades in journal.json"}, indent=2))
        return 0
    if live is None:
        print("error: no live.json; save Groww quotes, holdings and positions first", file=sys.stderr)
        return 2
    try:
        out = run(live, load_config(), write=not a.no_write)
    except MonitorError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2))
    return 1 if out["exit_orders"] else 0


if __name__ == "__main__":
    sys.exit(main())
