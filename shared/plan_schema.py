"""Trade-plan schema (plan.json) and its validator.

A plan is the single artefact ind-plan writes and ind-budget / ind-risk / ind-timemachine read.

{
  "symbol": "RELIANCE", "exchange": "NSE", "side": "BUY", "style": "swing" | "intraday" | "positional",
  "setup": "pullback_to_ema20", "timeframes": {"weekly": "up", "daily": "pullback", "trigger": "15m"},
  "entry": {"type": "LIMIT", "price": 2450.0, "valid_until": "YYYY-MM-DD"},
  "stop": {"price": 2380.0, "rule": "below swing low - 0.5*ATR"},
  "targets": [{"price": 2590.0, "r": 2.0, "exit_pct": 50}, {"price": 2660.0, "r": 3.0, "exit_pct": 50}],
  "trail": {"method": "chandelier", "atr_period": 22, "atr_mult": 3.0, "activate_at_r": 1.0},
  "atr": 35.2, "time_stop_days": 15, "invalidation": "daily close below 2380",
  "event_risk": [], "notes": ""
}
"""
from __future__ import annotations

import datetime as dt

from . import derivatives

STYLES = ("swing", "intraday", "positional")
TRAIL_METHODS = ("none", "chandelier", "atr", "ema", "swing_low")


def validate_plan(plan: dict, today: dt.date | None = None) -> dict:
    """Return {"valid": bool, "errors": [...], "warnings": [...], "derived": {...}}."""
    errors, warnings = [], []
    derived: dict = {}
    for key in ("symbol", "side", "style", "entry", "stop", "targets"):
        if key not in plan:
            errors.append(f"missing {key}")
    if errors:
        return {"valid": False, "errors": errors, "warnings": warnings, "derived": derived}
    if plan["side"] != "BUY":
        errors.append("only long (BUY) plans are supported; shorting needs allow_short and F&O")
    if plan["style"] not in STYLES:
        errors.append(f"style must be one of {STYLES}")
    entry = (plan["entry"] or {}).get("price")
    stop = (plan["stop"] or {}).get("price")
    targets = plan["targets"] or []
    if not isinstance(entry, (int, float)) or entry <= 0:
        errors.append("entry.price must be a positive number")
    if not isinstance(stop, (int, float)) or stop <= 0:
        errors.append("stop.price must be a positive number")
    if not targets:
        errors.append("at least one target is required")
    if errors:
        return {"valid": False, "errors": errors, "warnings": warnings, "derived": derived}
    if stop >= entry:
        errors.append("stop must be below entry for a long plan")
    risk = entry - stop
    total_exit = 0.0
    prev = entry
    for i, t in enumerate(targets, 1):
        px = t.get("price")
        if not isinstance(px, (int, float)) or px <= prev:
            errors.append(f"target {i} must be above entry and the previous target")
            continue
        prev = px
        t_r = (px - entry) / risk if risk > 0 else 0
        if "r" in t and abs(t["r"] - t_r) > 0.05:
            warnings.append(f"target {i}: stated r={t['r']} but price gives r={t_r:.2f}")
        total_exit += float(t.get("exit_pct", 100 / len(targets)))
    if targets and abs(total_exit - 100) > 0.5:
        errors.append(f"target exit_pct must sum to 100 (got {total_exit:g})")
    trail = plan.get("trail") or {"method": "none"}
    if trail.get("method", "none") not in TRAIL_METHODS:
        errors.append(f"trail.method must be one of {TRAIL_METHODS}")
    atr_v = plan.get("atr")
    if atr_v and risk > 0:
        derived["stop_in_atr"] = round(risk / atr_v, 2)
        if risk / atr_v < 0.5:
            warnings.append("stop is tighter than 0.5 ATR: likely to be hit by noise")
        if risk / atr_v > 4:
            warnings.append("stop is wider than 4 ATR: position will be small")
    valid_until = (plan["entry"] or {}).get("valid_until")
    if valid_until and today and dt.date.fromisoformat(valid_until) < today:
        errors.append("entry.valid_until is in the past: re-plan")
    if risk > 0 and targets and isinstance(targets[0].get("price"), (int, float)):
        derived["first_target_r"] = round((targets[0]["price"] - entry) / risk, 2)
        derived["risk_per_share"] = round(risk, 4)
        derived["risk_pct_of_entry"] = round(risk / entry * 100, 3)
    if plan.get("event_risk"):
        warnings.append("event risk inside the holding window: " + ", ".join(map(str, plan["event_risk"])))
    return {"valid": not errors, "errors": errors, "warnings": warnings, "derived": derived}


def plan_to_order(plan: dict, qty: int, lot_size: int = 1) -> dict:
    """The entry order ind-risk checks. Product follows style (intraday -> MIS, else CNC)."""
    order = {"symbol": plan["symbol"].upper(), "exchange": plan.get("exchange", "NSE"), "side": "BUY",
            "qty": int(qty), "order_type": plan["entry"].get("type", "LIMIT"),
            "price": plan["entry"]["price"], "trigger_price": plan["entry"].get("trigger_price"),
            "product": "MIS" if plan["style"] == "intraday" else "CNC",
            "stop_loss": plan["stop"]["price"], "target": plan["targets"][0]["price"],
            "sector": plan.get("sector"), "tag": plan.get("setup"), "setup": plan.get("setup"),
            "study_only": bool(plan.get("unaligned") or plan.get("study_only"))}
    if plan["style"] == "intraday":
        order["index_direction"] = (plan.get("index_direction") or {}).get("direction")
    segment = str(plan.get("segment") or "CASH").upper()
    if segment in derivatives.SEGMENTS:
        bse = str(order["exchange"]).upper() in ("BSE", "BFO") or order["symbol"] in derivatives.BSE_INDICES
        order.update({"segment": segment, "exchange": "BFO" if bse else "NFO",
                      "product": "MIS" if plan["style"] == "intraday" else "NRML",
                      "expiry": plan.get("expiry"), "lot_size": lot_size, "lots": int(qty) // lot_size})
        if segment == "OPT":
            order.update({"strike": plan.get("strike"),
                          "option_type": str(plan.get("option_type") or "").upper() or None})
    return order
