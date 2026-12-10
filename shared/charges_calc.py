"""Exact Groww + statutory charges, net P&L and breakeven for NSE/BSE trades.

Deterministic and stdlib-only. Every rate comes from shared.india_constants.

    python -m shared.charges_calc --segment delivery --buy 1000 --sell 1100 --qty 100
    python -m shared.charges_calc --segment options --buy 120 --sell 150 --qty 130 --json
"""
from __future__ import annotations

import argparse
import json
import sys

from . import india_constants as C


def inr(x: float, decimals: int = 2) -> str:
    """Indian digit grouping: 1234567.5 -> ₹12,34,567.50."""
    neg = x < 0
    whole, _, frac = f"{abs(x):.{decimals}f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return ("-" if neg else "") + C.CURRENCY_SYMBOL + whole + ("." + frac if frac else "")


def order_brokerage(segment: str, order_value: float, schedule: dict | None = None) -> float:
    """Brokerage for ONE executed order of `order_value` under the Groww schedule."""
    if order_value <= 0:
        return 0.0
    profile = (schedule or C.GROWW_BROKERAGE)[segment]
    if "flat" in profile:
        b = float(profile["flat"])
    else:
        b = order_value * profile.get("pct", 0.0)
        if "cap" in profile:
            b = min(b, profile["cap"])
        if "min" in profile:
            b = max(b, profile["min"])
    if segment in ("delivery", "intraday"):
        b = min(b, order_value * C.BROKERAGE_CAP_CASH)
    return b


def calculate(segment: str, buy: float, sell: float, qty: float, exchange: str = "NSE",
              orders_per_side: int = 1, dp_scrips: int = 1, schedule: dict | None = None,
              round_statutory: bool = False) -> dict:
    """Every charge for a round trip. Pass buy=0 or sell=0 to price a single leg.

    Options: buy/sell are premiums per unit; qty is units (lots x lot size).
    round_statutory=True rounds STT and stamp duty to the rupee, as contract notes do.
    """
    if segment not in C.SEGMENTS:
        raise ValueError(f"segment must be one of {C.SEGMENTS}")
    exchange = exchange.upper()
    if exchange not in C.EXCHANGE_TXN:
        raise ValueError("exchange must be NSE or BSE")
    if buy < 0 or sell < 0 or qty <= 0:
        raise ValueError("prices must be >= 0 and qty > 0")
    n = max(1, int(orders_per_side))
    buy_value, sell_value = buy * qty, sell * qty
    turnover = buy_value + sell_value

    brokerage = sum(n * order_brokerage(segment, v / n, schedule)
                    for v in (buy_value, sell_value) if v > 0)
    stt = buy_value * C.STT[segment]["buy"] + sell_value * C.STT[segment]["sell"]
    stamp = buy_value * C.STAMP_DUTY_BUY[segment]
    if round_statutory:
        stt, stamp = float(round(stt)), float(round(stamp))
    exch = turnover * C.EXCHANGE_TXN[exchange][segment]
    ipft = turnover * C.IPFT[exchange]
    sebi = turnover * C.SEBI_TURNOVER_FEE
    dp = 0.0
    if segment == "delivery" and sell_value >= C.GROWW_DP_FREE_BELOW:
        dp = C.GROWW_DP_CHARGE * max(1, dp_scrips)
    gst = C.GST_RATE * (brokerage + exch + ipft + sebi + dp)
    total = brokerage + stt + exch + ipft + sebi + stamp + gst + dp
    gross = (sell - buy) * qty if buy > 0 and sell > 0 else 0.0
    return {
        "segment": segment, "exchange": exchange, "broker": "groww",
        "buy": buy, "sell": sell, "qty": qty,
        "buy_value": buy_value, "sell_value": sell_value, "turnover": turnover,
        "brokerage": brokerage, "stt": stt, "exchange_txn": exch, "ipft": ipft, "sebi_fee": sebi,
        "stamp_duty": stamp, "dp_charges": dp, "gst": gst, "total_charges": total,
        "gross_pnl": gross, "net_pnl": gross - total,
        "charges_pct_of_turnover": total / turnover * 100 if turnover else 0.0,
        **C.constants_meta(),
    }


def breakeven_sell(segment: str, buy: float, qty: float, **kw) -> float:
    """Sell price at which a long round trip nets exactly zero (bisection, to 1e-6)."""
    def net(px: float) -> float:
        return calculate(segment, buy, px, qty, **kw)["net_pnl"]
    lo, hi = buy, buy * 1.01 + 1.0
    while net(hi) < 0:
        lo, hi = hi, hi * 2
        if hi > buy * 1e6:
            raise ValueError("no finite breakeven")
    for _ in range(200):
        mid = (lo + hi) / 2
        if net(mid) < 0:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-6:
            break
    return hi


def breakeven_buyback(segment: str, sell: float, qty: float, **kw) -> float | None:
    """Buy-back price at which a short round trip nets zero; None if never reachable."""
    def net(px: float) -> float:
        return calculate(segment, px, sell, qty, **kw)["net_pnl"]
    if net(sell * 1e-6) < 0:
        return None
    lo, hi = 0.0, sell
    for _ in range(200):
        mid = (lo + hi) / 2
        if net(mid) < 0:
            hi = mid
        else:
            lo = mid
    return lo


def round_trip_cost_per_share(segment: str, entry: float, exit_price: float, qty: float,
                              exchange: str = "NSE") -> float:
    """Total charges for the round trip divided by qty (used by sizing and risk)."""
    r = calculate(segment, entry, exit_price, qty, exchange=exchange)
    return r["total_charges"] / qty


def reward_risk(segment: str, entry: float, stop: float, target: float, qty: float,
                exchange: str = "NSE") -> dict:
    """Gross (price only) and net (after round-trip charges) reward:risk for a long trade."""
    risk, reward = (entry - stop) * qty, (target - entry) * qty
    at_stop = calculate(segment, entry, stop, qty, exchange=exchange)["total_charges"]
    at_target = calculate(segment, entry, target, qty, exchange=exchange)["total_charges"]
    return {"gross_rr": round(reward / risk, 3), "net_rr": round((reward - at_target) / (risk + at_stop), 3),
            "gross_risk_inr": round(risk, 2), "charges_at_stop": round(at_stop, 2),
            "charges_at_target": round(at_target, 2), "charge_drag_pct": round(at_stop / risk * 100, 2)}


ROWS = (("Brokerage", "brokerage"), ("STT", "stt"), ("Exchange txn", "exchange_txn"), ("NSE IPFT", "ipft"),
        ("SEBI fee", "sebi_fee"), ("Stamp duty", "stamp_duty"), ("DP charges", "dp_charges"),
        ("GST (18%)", "gst"))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Groww + statutory charges calculator (NSE/BSE)")
    p.add_argument("--segment", required=True, choices=C.SEGMENTS)
    p.add_argument("--buy", type=float, default=0.0)
    p.add_argument("--sell", type=float, default=0.0)
    p.add_argument("--qty", type=float, required=True)
    p.add_argument("--exchange", default="NSE", choices=["NSE", "BSE"])
    p.add_argument("--orders", type=int, default=1, help="executed orders per side")
    p.add_argument("--round", action="store_true", help="round STT/stamp to the rupee")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        r = calculate(a.segment, a.buy, a.sell, a.qty, exchange=a.exchange,
                      orders_per_side=a.orders, round_statutory=a.round)
        if a.buy > 0:
            r["breakeven_sell"] = breakeven_sell(a.segment, a.buy, a.qty, exchange=a.exchange)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(r, indent=2))
        return 0
    print(f"Groww | {a.segment.upper()} | {a.exchange}  turnover {inr(r['turnover'])}")
    for label, key in ROWS:
        print(f"  {label:<14}{inr(r[key]):>18}")
    print(f"  {'Total':<14}{inr(r['total_charges']):>18}")
    print(f"  {'Gross P&L':<14}{inr(r['gross_pnl']):>18}")
    print(f"  {'Net P&L':<14}{inr(r['net_pnl']):>18}")
    if "breakeven_sell" in r:
        print(f"  Breakeven sell: {inr(r['breakeven_sell'], 4)}")
    if r["constants_warning"]:
        print(r["constants_warning"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
