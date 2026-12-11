"""Intraday (MIS) long setups on completed 5- or 15-minute bars of the current session.

  orb            first completed close above the 09:15-09:30 high, above VWAP, on 1.5x volume,
                 not more than half the opening range beyond it. Stop = middle of the range.
  vwap_pullback  trend held above VWAP, one of the last 3 bars touched it, and the last close
                 took out the prior bar's high. Stop = pullback low - 0.25 ATR.

Entries only 09:30-14:30 IST, only on fresh bars. These rules have not been backtested:
ind-timemachine replays daily bars only.
"""
from __future__ import annotations

import datetime as dt

from . import indicators, session, technical
from .india_constants import IST

OPEN_RANGE_END = dt.time(9, 30)


def bar_time(bar: dict) -> dt.datetime:
    t = dt.datetime.fromisoformat(str(bar["date"]).replace("Z", "+00:00"))
    return t.replace(tzinfo=IST) if t.tzinfo is None else t.astimezone(IST)


def completed_session(bars: list[dict], now: dt.datetime) -> tuple[list[dict], int]:
    """Today's finished bars and the bar length in minutes. The forming bar is dropped."""
    today = [b for b in bars if bar_time(b).date() == now.date()]
    if len(today) < 2:
        return [], 0
    steps = [int((bar_time(b) - bar_time(a)).total_seconds() // 60) for a, b in zip(today, today[1:])]
    minutes = min(s for s in steps if s > 0)
    return [b for b in today if bar_time(b) + dt.timedelta(minutes=minutes) <= now], minutes


def find_setup(bars: list[dict], config: dict, now: dt.datetime | None = None) -> dict:
    now = (now or dt.datetime.now(IST)).astimezone(IST)
    none = lambda why: {"setup": "none", "reason": why}  # noqa: E731
    if not session.in_entry_window(now, config):
        return none(f"outside the {config.get('mis_entry_start', '09:30')}-"
                    f"{config.get('mis_entry_end', '14:30')} IST entry window")
    done, minutes = completed_session(bars, now)
    if minutes not in (5, 15):
        return none("need 5- or 15-minute bars of today's session")
    if not done:
        return none("no completed bar yet")
    age = (now - bar_time(done[-1])).total_seconds() / 60 - minutes
    if age > max(minutes, config.get("quote_max_age_min", 5)):
        return none(f"stale data: the last completed bar ended {age:.0f} minutes ago")
    opening = [b for b in done if bar_time(b).time() < OPEN_RANGE_END]
    after = done[len(opening):]
    if not opening or bar_time(opening[0]).time() > dt.time(9, 15) or not after:
        return none("need bars from 09:15 and at least one after 09:30")

    vwap = indicators.vwap(done)
    last, prev = done[-1], done[-2]
    close = last["close"]
    orh, orl = max(b["high"] for b in opening), min(b["low"] for b in opening)
    atr = sum(max(b["high"] - b["low"], 0) for b in done[-14:]) / len(done[-14:])
    base = {"entry": close, "atr": round(atr, 4), "vwap": round(vwap[-1], 2), "opening_range": [orl, orh],
            "session_high": max(b["high"] for b in done), "bar_minutes": minutes, "as_of": last["date"]}
    avg_volume = sum(b["volume"] for b in done[:-1]) / (len(done) - 1)
    if (close > orh >= prev["close"] and close > vwap[-1] and avg_volume
            and last["volume"] >= 1.5 * avg_volume and close - orh <= 0.5 * (orh - orl)):
        return {**base, "setup": "orb", "stop": round((orh + orl) / 2, 2)}
    if len(after) >= 6:
        earlier = list(zip(done, vwap))[len(opening):-3]
        trend = sum(b["close"] > v for b, v in earlier) >= 0.7 * len(earlier)
        recent = list(zip(done, vwap))[-3:]
        touched = any(b["low"] <= v * 1.002 for b, v in recent)
        if trend and touched and close > vwap[-1] and close > prev["high"]:
            stop = round(min(b["low"] for b, _ in recent) - 0.25 * atr, 2)
            if stop < close:
                return {**base, "setup": "vwap_pullback", "stop": stop}
    return none("no opening-range breakout or VWAP pullback on the last completed bar")


def build_plan(symbol: str, found: dict, config: dict, daily: dict | None = None,
               targets_r: tuple[float, ...] = (3.0, 4.0), sector: str | None = None,
               now: dt.datetime | None = None) -> dict:
    """plan.json for an intraday setup. `daily` = {"levels", "prev_day_high"} caps the targets."""
    now = (now or dt.datetime.now(IST)).astimezone(IST)
    entry, stop = round(found["entry"], 2), found["stop"]
    daily = daily or {}
    ceilings = {"levels": daily.get("levels") or [], "high20": daily.get("prev_day_high"),
                "last_swing_high": found["session_high"] if found["setup"] == "vwap_pullback" else None}
    targets = technical.anchored_targets(ceilings, entry, entry - stop, targets_r)
    for t in targets:
        t["exit_pct"] = round(100 / len(targets), 4)
    targets[-1]["exit_pct"] = round(100 - sum(t["exit_pct"] for t in targets[:-1]), 4)
    return {"symbol": symbol.upper(), "exchange": "NSE", "side": "BUY", "style": "intraday",
            "setup": found["setup"], "sector": sector,
            "timeframes": {"trigger": f"{found['bar_minutes']}m", "as_of": found["as_of"]},
            "entry": {"type": "LIMIT", "price": entry, "valid_until": now.date().isoformat()},
            "stop": {"price": stop, "rule": found["setup"]}, "targets": targets,
            "trail": {"method": "chandelier", "atr_period": 14, "atr_mult": 3.0, "activate_at_r": 1.0},
            "atr": found["atr"], "time_stop_days": 1, "exit_by": config.get("mis_exit_by", "15:05"),
            "invalidation": f"{found['bar_minutes']}m close below {stop}",
            "event_risk": [], "warnings": [session.square_off_warning(config),
                                           "intraday setups are not backtested"]}
