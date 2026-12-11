"""Trade journal and tax logger.

Closed trades are appended to trader/journal.json with their income head (STCG / LTCG /
speculative / non-speculative) so the FY tax estimate is computed from the record, not memory.
"""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

from . import charges_calc, tax_rules
from .india_constants import IST
from .workspace import home, read_json, write_json


def journal_path() -> Path:
    return home() / "journal.json"


def add_closed_trade(symbol: str, trade_type: str, qty: int, buy_price: float, sell_price: float,
                     buy_date: str, sell_date: str, charges: float, setup: str = "",
                     notes: str = "", plan_r: float | None = None) -> dict:
    bd, sd = dt.date.fromisoformat(buy_date), dt.date.fromisoformat(sell_date)
    head = tax_rules.classify(trade_type, bd, sd)
    gross = (sell_price - buy_price) * qty
    entry = {"symbol": symbol.upper(), "trade_type": trade_type, "qty": qty,
             "buy_price": buy_price, "sell_price": sell_price, "buy_date": buy_date,
             "sell_date": sell_date, "charges": round(charges, 2), "gross_pnl": round(gross, 2),
             "net_pnl": round(gross - charges, 2), "income_head": head,
             "financial_year": tax_rules.financial_year(sd), "setup": setup, "notes": notes,
             "plan_r": plan_r}
    data = read_json(journal_path(), {"trades": []})
    data["trades"].append(entry)
    write_json(journal_path(), data)
    return entry


def fy_summary(fy: str) -> dict:
    """Net P&L per income head for a financial year, set-off applied, and the CG tax estimate.

    Uses net P&L after all charges. For capital gains STT is not a deductible cost, so this
    slightly understates the taxable gain; the result says so.
    """
    trades = [t for t in read_json(journal_path(), {"trades": []})["trades"] if t["financial_year"] == fy]
    heads: dict[str, float] = {}
    for t in trades:
        heads[t["income_head"]] = heads.get(t["income_head"], 0.0) + t["net_pnl"]
    so = tax_rules.set_off(dict(heads))
    after = so["after_set_off"]
    cg = tax_rules.estimate_capital_gains_tax(after.get("STCG", 0.0), after.get("LTCG", 0.0))
    return {"financial_year": fy, "trades": len(trades), "by_head": heads, "set_off": so,
            "capital_gains_tax_estimate": cg,
            "business_income_note": "Speculative (intraday) and non-speculative (F&O) income are "
                                    "taxed at your slab rate; F&O turnover may need an ITR-3 and audit check.",
            "stt_note": "STT is not deductible from capital gains; add it back for the exact figure.",
            "disclaimer": "Estimate for planning only. Confirm with a tax professional."}


def export_csv(path: str | Path, fy: str | None = None) -> int:
    trades = read_json(journal_path(), {"trades": []})["trades"]
    if fy:
        trades = [t for t in trades if t["financial_year"] == fy]
    if not trades:
        return 0
    with Path(path).open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(trades[0].keys()))
        w.writeheader()
        w.writerows(trades)
    return len(trades)


# ------------------------------------------------------------------ open trades (exit monitor)
def open_trades() -> list[dict]:
    return (read_json(journal_path(), {}) or {}).get("open", [])


def _write_open(rows: list[dict]) -> None:
    data = read_json(journal_path(), {"trades": []})
    data.setdefault("trades", [])
    data["open"] = rows
    write_json(journal_path(), data)


def add_open_trade(order: dict, fill_price: float, qty: int, mode: str, plan: dict | None = None,
                   when: dt.datetime | None = None) -> dict:
    """Record a filled BUY with the plan the monitor will enforce."""
    when = when or dt.datetime.now(IST)
    if not order.get("stop_loss"):
        raise ValueError("an open trade needs a stop_loss")
    if fill_price <= 0 or qty <= 0:
        raise ValueError("fill price and quantity must be positive")
    plan = plan or {}
    targets = plan.get("targets") or ([{"price": order["target"], "exit_pct": 100}] if order.get("target") else [])
    rows = open_trades()
    trade = {"id": f"{order['symbol']}-{when:%Y%m%d-%H%M%S}-{len(rows) + 1}", "symbol": order["symbol"],
             "exchange": order.get("exchange", "NSE"), "product": order.get("product", "CNC"),
             "qty": int(qty), "initial_qty": int(qty), "entry_price": float(fill_price),
             "entry_date": when.date().isoformat(), "stop": order["stop_loss"],
             "initial_stop": order["stop_loss"], "targets": [t["price"] for t in targets],
             "exit_pcts": [t.get("exit_pct", 100) for t in targets], "atr": plan.get("atr"),
             "trail": plan.get("trail") or {"method": "none"}, "time_stop_days": plan.get("time_stop_days"),
             "setup": plan.get("setup") or order.get("tag") or "", "highest": float(fill_price), "mode": mode}
    _write_open(rows + [trade])
    return trade


def update_open(trade_id: str, changes: dict) -> None:
    rows = open_trades()
    for t in rows:
        if t["id"] == trade_id:
            t.update(changes)
    _write_open(rows)


def close_open(symbol: str, product: str, qty: int, price: float, mode: str,
               when: dt.datetime | None = None) -> list[dict]:
    """Apply a filled SELL to the oldest matching open trades and journal the closed part."""
    when = when or dt.datetime.now(IST)
    rows, closed, left = open_trades(), [], int(qty)
    for t in rows:
        if left <= 0 or t["symbol"] != symbol or t["product"] != product or t.get("mode") != mode:
            continue
        n = min(left, t["qty"])
        kind = "intraday" if product == "MIS" else "delivery"
        charges = charges_calc.calculate(kind, t["entry_price"], price, n)["total_charges"]
        t["qty"] -= n
        left -= n
        closed.append((t, n, kind, charges))
    _write_open([t for t in rows if t["qty"] > 0])
    return [add_closed_trade(symbol, kind, n, t["entry_price"], price, t["entry_date"], when.date().isoformat(),
                             charges, t.get("setup", ""), notes=mode) for t, n, kind, charges in closed]
