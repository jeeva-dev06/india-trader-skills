"""Which liquid stocks fit a budget once charges are counted.

A flat minimum brokerage and the ₹20 + GST DP charge make very small positions uneconomical.
This runs each candidate plan through the same sizing and reward:risk maths the risk gate uses.
Fitting the budget is not a setup and not a recommendation.
"""
from __future__ import annotations

from . import charges_calc, session, sizing


def assess(plan: dict, config: dict, cash: float, market_row: dict | None = None) -> dict:
    row = market_row or {}
    mis = plan["style"] == "intraday"
    product, segment = ("MIS", "intraday") if mis else ("CNC", "delivery")
    entry, stop, target = plan["entry"]["price"], plan["stop"]["price"], plan["targets"][0]["price"]
    floor = config.get("mis_min_traded_value_cr", 100.0) if mis else config["min_avg_traded_value_cr"]
    traded = row.get("avg_traded_value_cr")
    leverage = session.leverage_for(product, row, config)
    size = sizing.size_position(entry, stop, config, cash, segment=segment, target=target, leverage=leverage)
    why = []
    if traded is None or traded < floor:
        why.append(f"not liquid enough (traded value below ₹{floor:g} Cr or unknown)")
    if size["qty"] < 1:
        why.append("not even one share fits the limits")
    elif size["order_value"] < config["min_order_inr"]:
        why.append(f"order below min_order_inr ₹{config['min_order_inr']:,}")
    if "charge_drag_warning" in size:
        why.append(f"charges are {size['charge_drag_pct']}% of the stop risk")
    if size["qty"] >= 1 and size["net_rr"] < config["min_reward_risk"]:
        why.append(f"net reward:risk {size['net_rr']} < {config['min_reward_risk']}")
    return {"symbol": plan["symbol"], "price": entry, "qty": size["qty"], "order_value": size["order_value"],
            "net_rr": size.get("net_rr"), "charge_drag_pct": size.get("charge_drag_pct"),
            "viable": not why, "why": why}


def scan(plans: list[dict], config: dict, cash: float, market: dict | None = None) -> dict:
    rows = [assess(p, config, cash, (market or {}).get(p["symbol"])) for p in plans]
    rows.sort(key=lambda r: (not r["viable"], -(r["net_rr"] or 0), r["symbol"]))
    return {"capital_inr": config["capital_inr"], "viable": [r for r in rows if r["viable"]],
            "rejected": [r for r in rows if not r["viable"]],
            "note": "Fits the budget and the charge test only. It still needs a setup and an ind-risk PASS."}


def min_budget(config: dict, segment: str = "delivery", stop_pct: float = 2.5) -> float | None:
    """Smallest capital at which a position capped at max_position_pct keeps charges within the
    charge-drag limit, for a stop `stop_pct` below entry. None if no size ever does."""
    limit = config.get("charge_drag_warn_pct", 15.0) / 100
    entry = 100.0

    def drag(value: float) -> float:
        qty = value / entry
        stop = entry * (1 - stop_pct / 100)
        return charges_calc.calculate(segment, entry, stop, qty)["total_charges"] / ((entry - stop) * qty)

    lo, hi = 100.0, 1e8
    if drag(hi) > limit:
        return None
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if drag(mid) > limit else (lo, mid)
    return float(round(hi / (config["max_position_pct"] / 100), -2))
