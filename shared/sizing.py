"""INR position sizing: risk-based quantity with cash-buffer, position, sector and lot constraints.

qty = floor(risk_budget / (entry - stop + charges_per_share)), then capped by every limit.
Each cap that bound the size is reported, so the user sees *why* a size is what it is.
"""
from __future__ import annotations

from . import charges_calc


def size_position(entry: float, stop: float, config: dict, cash: float,
                  existing_position_value: float = 0.0, existing_sector_value: float = 0.0,
                  segment: str = "delivery", lot_size: int = 1, exchange: str = "NSE",
                  target: float | None = None, leverage: float = 1.0) -> dict:
    if entry <= 0 or stop <= 0:
        raise ValueError("entry and stop must be > 0")
    if stop >= entry:
        raise ValueError("long sizing needs stop < entry")
    cap = float(config["capital_inr"])
    risk_budget = cap * config["max_risk_pct_per_trade"] / 100
    per_share_risk = entry - stop

    def cost_ps(q: int) -> float:
        return charges_calc.calculate(segment, entry, stop, q, exchange=exchange)["total_charges"] / q

    # Charges per share depend on qty (flat brokerage), so iterate to a fixed point.
    qty = max(1, int(risk_budget // per_share_risk))
    for _ in range(20):
        new_qty = int(risk_budget // (per_share_risk + cost_ps(max(qty, 1))))
        if new_qty == qty:
            break
        qty = max(new_qty, 0)
    caps = {"risk": qty}
    buffer = cap * config["cash_buffer_pct"] / 100
    spendable = max(0.0, cash - buffer)
    leverage = max(1.0, float(leverage))                              # position room only, never risk
    caps["cash_buffer"] = int(spendable * leverage // (entry * 1.002))  # small headroom for buy charges
    caps["max_position_pct"] = int(max(0.0, cap * config["max_position_pct"] / 100
                                       - existing_position_value) * leverage // entry)
    caps["max_sector_pct"] = int(max(0.0, cap * config["max_sector_pct"] / 100
                                     - existing_sector_value) * leverage // entry)
    caps["max_order_inr"] = int(config["max_order_inr"] // entry)
    final = min(caps.values())
    if lot_size > 1:
        final = (final // lot_size) * lot_size
    binding = sorted(k for k, v in caps.items() if v == min(caps.values()))
    value = final * entry
    out = {"qty": final, "lots": final // lot_size if lot_size > 1 else None, "entry": entry,
           "stop": stop, "order_value": round(value, 2), "caps": caps, "binding_limit": binding,
           "risk_budget_inr": round(risk_budget, 2), "leverage": leverage,
           "margin_required_inr": round(value / leverage, 2)}
    if final > 0:
        loss = charges_calc.calculate(segment, entry, stop, final, exchange=exchange)
        out["risk_at_stop_inr"] = round(per_share_risk * final + loss["total_charges"], 2)
        out["risk_pct_of_capital"] = round(out["risk_at_stop_inr"] / cap * 100, 3)
        drag = loss["total_charges"] / (per_share_risk * final) * 100
        limit = config.get("charge_drag_warn_pct", 15.0)
        out["charge_drag_pct"] = round(drag, 2)
        if drag > limit:
            out["charge_drag_warning"] = (
                f"round-trip charges ₹{loss['total_charges']:,.2f} are {drag:.1f}% of the "
                f"₹{per_share_risk * final:,.2f} gross stop risk (warning above {limit:g}%)")
        if target:
            rr = charges_calc.reward_risk(segment, entry, stop, target, final, exchange=exchange)
            out["gross_rr"], out["net_rr"] = rr["gross_rr"], rr["net_rr"]
    else:
        out["risk_at_stop_inr"] = 0.0
        out["note"] = "size rounds to zero under the current limits; skip this trade"
    if value and value < config["min_order_inr"]:
        out["note"] = f"order value below min_order_inr ₹{config['min_order_inr']:,}"
    return out


def annotate_reward_risk(plan: dict, config: dict, leverage: float = 1.0) -> dict:
    """Add gross_rr / net_rr to every target and to the plan (first target, which ind-risk gates).

    Charges depend on quantity, so net_rr is priced at the risk-based size on full capital;
    ind-budget recomputes it for the real order. F&O plans get gross_rr only.
    """
    entry, stop = plan["entry"]["price"], plan["stop"]["price"]
    cash_plan = str(plan.get("segment") or "CASH").upper() == "CASH"
    segment = "intraday" if plan["style"] == "intraday" else "delivery"
    qty = (size_position(entry, stop, config, float(config["capital_inr"]), segment=segment,
                         leverage=leverage)["qty"] if cash_plan else 0)
    for t in plan["targets"]:
        t["gross_rr"] = round((t["price"] - entry) / (entry - stop), 3)
        t["net_rr"] = (charges_calc.reward_risk(segment, entry, stop, t["price"], qty)["net_rr"]
                       if qty else None)
    first = plan["targets"][0]
    plan["gross_rr"], plan["net_rr"], plan["net_rr_qty"] = first["gross_rr"], first["net_rr"], qty or None
    return plan


def allocate_targets(targets: list[dict], config: dict, cash: float) -> list[dict]:
    """Portfolio-style allocation: targets [{"symbol", "weight_pct", "price"}] -> buy orders.

    Weights are of investable capital (capital minus cash buffer), each capped at max_position_pct.
    Whole shares only.
    """
    cap = float(config["capital_inr"])
    investable = min(cash, cap) - cap * config["cash_buffer_pct"] / 100
    total_w = sum(float(t["weight_pct"]) for t in targets)
    if total_w <= 0:
        raise ValueError("weights must sum to > 0")
    orders = []
    for t in targets:
        w = min(float(t["weight_pct"]) / total_w * 100, config["max_position_pct"])
        amount = max(0.0, investable) * w / 100
        qty = int(amount // float(t["price"]))
        if qty <= 0:
            continue
        orders.append({"symbol": t["symbol"].upper(), "side": "BUY", "qty": qty,
                       "order_type": "LIMIT", "price": float(t["price"]), "product": "CNC",
                       "sector": t.get("sector"), "stop_loss": t.get("stop_loss"),
                       "target": t.get("target"), "weight_pct": round(w, 2)})
    return orders
