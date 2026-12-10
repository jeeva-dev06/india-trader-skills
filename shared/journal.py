"""Trade journal and tax logger.

Closed trades are appended to trader/journal.json with their income head (STCG / LTCG /
speculative / non-speculative) so the FY tax estimate is computed from the record, not memory.
"""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

from . import tax_rules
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
