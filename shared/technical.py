"""Multi-timeframe confluence (weekly bias -> daily setup -> intraday trigger) and plan building.

Every number in technical.json and plan.json is computed here, never estimated by the agent.
"""
from __future__ import annotations

import datetime as dt

from . import indicators as ind


def _last(series):
    return next((v for v in reversed(series) if v is not None), None)


def weekly_bias(daily: list[dict]) -> dict:
    wk = ind.resample(daily, "W")
    closes = [b["close"] for b in wk]
    e20 = ind.ema(closes, 20)
    if len(closes) < 22 or e20[-1] is None or e20[-3] is None:
        return {"bias": "unknown", "reason": "need at least 22 weekly bars"}
    rising = e20[-1] > e20[-3]
    bias = "up" if closes[-1] > e20[-1] and rising else "down" if closes[-1] < e20[-1] and not rising else "sideways"
    return {"bias": bias, "close": closes[-1], "ema20w": round(e20[-1], 2), "ema20w_rising": rising}


def daily_setup(daily: list[dict]) -> dict:
    closes = [b["close"] for b in daily]
    vols = [b["volume"] for b in daily]
    if len(closes) < 60:
        return {"setup": "none", "reason": "need at least 60 daily bars"}
    e20, e50 = ind.ema(closes, 20), ind.ema(closes, 50)
    r = ind.rsi(closes)
    a = ind.atr(daily)
    adx = ind.adx(daily)["adx"]
    hi20 = max(b["high"] for b in daily[-21:-1])
    avg_vol = sum(vols[-21:-1]) / 20
    c = closes[-1]
    out = {"close": c, "ema20": round(e20[-1], 2), "ema50": round(e50[-1], 2), "rsi14": round(r[-1], 2),
           "atr14": round(a[-1], 4), "adx14": round(_last(adx) or 0, 2), "high20": hi20,
           "volume_ratio": round(vols[-1] / avg_vol, 2) if avg_vol else None}
    near_e20 = abs(c - e20[-1]) / e20[-1] <= 0.02
    if c > hi20 and avg_vol and vols[-1] >= 1.5 * avg_vol and c > e50[-1]:
        out["setup"] = "breakout_20d"
    elif c > e50[-1] and near_e20 and 40 <= r[-1] <= 55:
        out["setup"] = "pullback_to_ema20"
    else:
        out["setup"] = "none"
    piv = ind.pivots([b["low"] for b in daily], 3, 3)["lows"]
    out["last_swing_low"] = daily[piv[-1]]["low"] if piv else min(b["low"] for b in daily[-20:])
    hp = ind.pivots([b["high"] for b in daily], 3, 3)["highs"]
    out["last_swing_high"] = daily[hp[-1]]["high"] if hp else hi20
    out["divergence"] = ind.rsi_divergence(closes)
    out["levels"] = ind.support_resistance(daily[-120:])
    lo, hi = out["last_swing_low"], max(out["last_swing_high"], out["last_swing_low"] * 1.0001)
    out["fibonacci"] = ind.fibonacci(lo, hi, "up") if hi > lo else None
    ch = ind.chandelier_exit(daily)
    out["chandelier_long"] = round(_last(ch), 2) if _last(ch) else None
    return out


def intraday_trigger(intraday: list[dict] | None) -> dict:
    """Trigger on the latest session: price above VWAP and above the first 15-minute high."""
    if not intraday:
        return {"trigger": "not_checked"}
    day = str(intraday[-1]["date"])[:10]
    session = [b for b in intraday if str(b["date"])[:10] == day]
    vw = ind.vwap(session)
    first = session[:3] if len(session) >= 3 else session[:1]   # 3 x 5m = 15 minutes
    orh = max(b["high"] for b in first)
    c = session[-1]["close"]
    ok = c > vw[-1] and c > orh
    return {"trigger": "go" if ok else "wait", "close": c, "vwap": round(vw[-1], 2),
            "opening_range_high": orh}


def confluence(daily: list[dict], intraday: list[dict] | None = None) -> dict:
    w, d, t = weekly_bias(daily), daily_setup(daily), intraday_trigger(intraday)
    aligned = w.get("bias") == "up" and d.get("setup") in ("breakout_20d", "pullback_to_ema20")
    if intraday:
        aligned = aligned and t["trigger"] == "go"
    return {"weekly": w, "daily": d, "intraday": t, "aligned": aligned,
            "summary": ("ALIGNED: weekly up, daily " + d.get("setup", "none") +
                        (", intraday go" if intraday else "")) if aligned else "NOT ALIGNED"}


def anchored_targets(daily: dict, entry: float, risk: float, targets_r: tuple[float, ...]) -> list[dict]:
    """R-multiple targets, each capped at chart resistance (never stretched past it).

    Target n is capped at the n-th resistance above entry (or the last one there is). Targets that
    land on the same price are merged. With no resistance overhead the R multiple stands.
    """
    seen = [lv["price"] for lv in daily.get("levels") or []]
    seen += [daily.get("last_swing_high"), daily.get("high20")]
    ceilings: list[float] = []
    for px in sorted(round(p, 2) for p in seen if p and round(p, 2) > entry):
        if not ceilings or px > ceilings[-1] * 1.005:          # within 0.5% is the same level
            ceilings.append(px)
    out: list[dict] = []
    for i, r in enumerate(targets_r):
        price, basis = round(entry + r * risk, 2), "r_multiple"
        if ceilings:
            cap = ceilings[min(i, len(ceilings) - 1)]
            if cap < price:
                price, basis = cap, "resistance"
        if not out or price > out[-1]["price"]:
            out.append({"price": price, "r": round((price - entry) / risk, 3), "basis": basis})
    return out


def build_plan(symbol: str, tech: dict, style: str = "swing", stop_atr_buffer: float = 0.5,
               targets_r: tuple[float, ...] = (2.0, 3.0), exchange: str = "NSE",
               sector: str | None = None, event_risk: list | None = None,
               today: dt.date | None = None, valid_days: int = 3) -> dict:
    """Plan from technical.json: entry at the last close (limit), stop = swing low - buffer*ATR."""
    d = tech["daily"]
    entry = round(d["close"], 2)
    a = d["atr14"]
    stop = round(min(d["last_swing_low"], entry - a) - stop_atr_buffer * a, 2)
    if stop >= entry:
        stop = round(entry - 1.5 * a, 2)
    risk = entry - stop
    targets = anchored_targets(d, entry, risk, targets_r)
    n = len(targets)
    for t in targets:
        t["exit_pct"] = round(100 / n, 4)
    targets[-1]["exit_pct"] = round(100 - sum(t["exit_pct"] for t in targets[:-1]), 4)
    today = today or dt.date.today()
    return {
        "symbol": symbol.upper(), "exchange": exchange, "side": "BUY", "style": style,
        "setup": d.get("setup"), "sector": sector,
        "timeframes": {"weekly": tech["weekly"].get("bias"), "daily": d.get("setup"),
                       "trigger": tech["intraday"].get("trigger")},
        "entry": {"type": "LIMIT", "price": entry, "valid_until": (today + dt.timedelta(days=valid_days)).isoformat()},
        "stop": {"price": stop, "rule": f"min(swing low, entry-1ATR) - {stop_atr_buffer} ATR"},
        "targets": targets,
        "trail": {"method": "chandelier", "atr_period": 22, "atr_mult": 3.0, "activate_at_r": 1.0},
        "atr": a, "time_stop_days": 15 if style == "swing" else 1,
        "invalidation": f"daily close below {stop}", "event_risk": event_risk or [],
        "confluence": tech.get("summary"),
    }
