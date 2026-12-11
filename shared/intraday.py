"""Intraday (MIS) long setups on completed 5- or 15-minute bars of the current session.

  orb            first completed close above the 09:15-09:30 high, above VWAP, on 1.5x volume,
                 not more than half the opening range beyond it. Stop = middle of the range.
  vwap_pullback  trend held above VWAP, one of the last 3 bars touched it, and the last close
                 took out the prior bar's high. Stop = pullback low - 0.25 ATR.

Entries only 09:30-14:30 IST, only on fresh bars. These rules have not been backtested:
ind-timemachine replays daily bars only.

Also here:
  index_direction            NIFTY's intraday direction (BULLISH / BEARISH / CHOPPY) from 5-minute
                             bars: session TWAP and the 9/21 EMA slope. ind-plan and ind-risk block
                             long MIS entries when it is BEARISH, or when it cannot be read (UNKNOWN).
  rank_intraday_candidates   picks the 4-5 strongest watchlist names from live quotes, so 5-minute
                             candles are fetched only for those.
  quote_age / feed_delay     how old a quote is against the system clock; over 15 s is stale for
                             intraday pricing.

    python -m shared.intraday direction trader/cache/NIFTY_5m.json
    python -m shared.intraday rank quotes.json [--top 5] [--all]
    python -m shared.intraday feed quotes.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

from . import indicators, session, technical
from .india_constants import IST

OPEN_RANGE_END = dt.time(9, 30)
DIRECTIONS = ("BULLISH", "BEARISH", "CHOPPY")
EMA_FAST, EMA_SLOW, SLOPE_BARS = 9, 21, 3
INTRADAY_QUOTE_MAX_AGE_S = 15.0
MAX_CANDIDATES = 5
MIN_RANGE_POS_PCT = 50.0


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


# ------------------------------------------------------------------ NIFTY intraday direction
def index_direction(bars: list[dict], config: dict | None = None, now: dt.datetime | None = None) -> dict:
    """BULLISH: last close > session TWAP, EMA9 > EMA21, EMA9 rising, EMA21 not falling.
    BEARISH: the mirror image. CHOPPY: anything in between. UNKNOWN: the bars cannot be read
    (not 5-minute, stale, or too few to measure the slope); callers treat it as a block.

    TWAP (mean typical price) stands in for VWAP because index bars carry no volume. Bars from
    earlier sessions only warm up the EMAs, so pass the whole Groww response (it includes yesterday)."""
    now = (now or dt.datetime.now(IST)).astimezone(IST)
    config = config or {}
    unknown = lambda why: {"direction": "UNKNOWN", "reason": why}  # noqa: E731
    done, minutes = completed_session(bars, now)
    if minutes != 5:
        return unknown("need 5-minute index bars of today's session")
    if not done:
        return unknown("no completed index bar yet")
    age = (now - bar_time(done[-1])).total_seconds() / 60 - minutes
    if age > max(minutes, config.get("quote_max_age_min", 5)):
        return unknown(f"stale index data: the last completed bar ended {age:.0f} minutes ago")
    history = [b for b in bars if bar_time(b).date() < now.date()] + done
    need = EMA_SLOW + SLOPE_BARS
    if len(history) < need:
        return unknown(f"need {need} 5-minute bars to read the 9/21 EMA slope, have {len(history)}; "
                       "include the previous session's bars")
    closes = [b["close"] for b in history]
    fast, slow = indicators.ema(closes, EMA_FAST), indicators.ema(closes, EMA_SLOW)
    close = done[-1]["close"]
    twap = sum((b["high"] + b["low"] + b["close"]) / 3 for b in done) / len(done)
    f_slope, s_slope = fast[-1] - fast[-1 - SLOPE_BARS], slow[-1] - slow[-1 - SLOPE_BARS]
    if close > twap and fast[-1] > slow[-1] and f_slope > 0 and s_slope >= 0:
        direction = "BULLISH"
    elif close < twap and fast[-1] < slow[-1] and f_slope < 0 and s_slope <= 0:
        direction = "BEARISH"
    else:
        direction = "CHOPPY"
    return {"direction": direction, "close": close, "twap": round(twap, 2),
            "ema9": round(fast[-1], 2), "ema21": round(slow[-1], 2),
            "ema9_slope": round(f_slope, 2), "ema21_slope": round(s_slope, 2),
            "slope_bars": SLOPE_BARS, "as_of": done[-1]["date"],
            "reason": f"close {'above' if close > twap else 'below'} TWAP, EMA9 "
                      f"{'above' if fast[-1] > slow[-1] else 'below'} EMA21, EMA9 "
                      f"{'rising' if f_slope > 0 else 'falling' if f_slope < 0 else 'flat'}"}


# ------------------------------------------------------------------ watchlist pre-ranker
_QUOTE_KEYS = {"ltp": ("ltp", "lastTradedPrice", "last_price"), "open": ("open", "openPrice"),
               "high": ("high", "highPrice"), "low": ("low", "lowPrice"),
               "prev_close": ("prev_close", "preClosePrice", "close"),
               "value": ("value", "traded_value_cr", "totalTradedValue")}


def normalise_quote(q: dict) -> dict:
    """One quote from Groww get_ltp, NSE cm_get_stock_quote ({"stock": {...}}) or a plain dict."""
    q = q.get("stock", q) if isinstance(q, dict) else {}
    out = {"symbol": str(q.get("symbol") or q.get("trading_symbol") or "").upper()}
    for field, keys in _QUOTE_KEYS.items():
        out[field] = next((q[k] for k in keys if isinstance(q.get(k), (int, float))), None)
    return out


def quotes_from_groww_ltp(doc: dict, symbols: list[str] | None = None) -> list[dict]:
    """NSE rows of a saved Groww get_ltp response, optionally only `symbols` (get_ltp also returns
    look-alike names: a RELIANCE query brings RPOWER and RELINFRA)."""
    rows = ((doc.get("result") or doc).get("ltp_results") or {}) if isinstance(doc, dict) else {}
    wanted = {s.upper() for s in symbols} if symbols else None
    out = []
    for key, q in rows.items():
        if not key.startswith("NSE-") or not isinstance(q, dict):
            continue
        n = normalise_quote(q)
        if n["symbol"] and (wanted is None or n["symbol"] in wanted):
            out.append(n)
    return out


def rank_intraday_candidates(quotes: list[dict], top_n: int = MAX_CANDIDATES,
                             min_range_pos: float = MIN_RANGE_POS_PCT) -> dict:
    """Rank long candidates by % from open and position in the day's range (rank sum, lower is
    better; ties go to the larger traded value). Only names above their open and in the upper
    part of the range qualify. At most `top_n` (1-5) are selected for candle fetches."""
    if not isinstance(top_n, int) or not 1 <= top_n <= MAX_CANDIDATES:
        raise ValueError(f"top_n must be 1-{MAX_CANDIDATES}")
    rows, excluded = [], []
    for raw in quotes:
        q = normalise_quote(raw)
        if not q["symbol"] or any(q[k] is None for k in ("ltp", "open", "high", "low")) or q["open"] <= 0:
            excluded.append({"symbol": q["symbol"] or "?", "reason": "data: ltp/open/high/low missing"})
            continue
        span = q["high"] - q["low"]
        pos = (q["ltp"] - q["low"]) / span * 100 if span > 0 else 0.0
        row = {**q, "pct_from_open": round((q["ltp"] / q["open"] - 1) * 100, 3), "range_pos_pct": round(pos, 1)}
        if q["ltp"] <= q["open"]:
            excluded.append({"symbol": q["symbol"], "reason": f"not above the open ({row['pct_from_open']}%)",
                             **{k: row[k] for k in ("ltp", "pct_from_open", "range_pos_pct")}})
        elif pos < min_range_pos:
            excluded.append({"symbol": q["symbol"], "reason": f"in the lower part of the day range "
                             f"({row['range_pos_pct']}% < {min_range_pos}%)",
                             **{k: row[k] for k in ("ltp", "pct_from_open", "range_pos_pct")}})
        else:
            rows.append(row)
    for field in ("pct_from_open", "range_pos_pct"):
        for i, r in enumerate(sorted(rows, key=lambda r: -r[field]), start=1):
            r[f"rank_{field}"] = i
    for r in rows:
        r["score"] = r["rank_pct_from_open"] + r["rank_range_pos_pct"]
    rows.sort(key=lambda r: (r["score"], -(r["value"] or 0), r["symbol"]))
    return {"selected": [r["symbol"] for r in rows[:top_n]], "ranked": rows, "excluded": excluded,
            "rule": f"above the open and >= {min_range_pos}% of the day range; rank sum of % from open "
                    f"and range position; top {top_n}"}


# ------------------------------------------------------------------ feed delay
def _parse_ts(ts) -> dt.datetime | None:
    if isinstance(ts, bool):
        return None
    if isinstance(ts, (int, float)):
        return dt.datetime.fromtimestamp(ts / 1000 if ts > 1e11 else ts, IST)   # Groww tsInMillis is seconds
    if isinstance(ts, str) and ts.strip():
        try:
            t = dt.datetime.fromisoformat(ts.strip().replace("Z", "+00:00").replace(" ", "T", 1))
        except ValueError:
            return None
        return t.replace(tzinfo=IST) if t.tzinfo is None else t.astimezone(IST)    # naive = IST (NSE)
    return None


def quote_age(ts, now: dt.datetime | None = None, max_age_s: float = INTRADAY_QUOTE_MAX_AGE_S) -> dict:
    """Age of one quote timestamp against the system clock. Unreadable or ahead of the clock by
    more than 2 s counts as stale (fail closed)."""
    now = (now or dt.datetime.now(IST)).astimezone(IST)
    t = _parse_ts(ts)
    if t is None:
        return {"age_s": None, "stale": True, "reason": f"unreadable timestamp {ts!r}"}
    age = round((now - t).total_seconds(), 1)
    if age < -2:
        return {"age_s": age, "stale": True, "reason": "timestamp is ahead of the system clock; check the clock"}
    stale = age > max_age_s
    return {"age_s": age, "stale": stale, "quote_time": t.isoformat(),
            "reason": f"{age:.1f} s old {'>' if stale else '<='} {max_age_s:g} s"}


def feed_delay(quotes: list[dict], now: dt.datetime | None = None,
               max_age_s: float = INTRADAY_QUOTE_MAX_AGE_S) -> dict:
    """quotes = [{"source", "symbol", "ts"}]. Measure feeds by their own timestamps, never by the
    order the tool calls ran in."""
    rows = [{"source": q.get("source"), "symbol": q.get("symbol"), **quote_age(q.get("ts"), now, max_age_s)}
            for q in quotes]
    return {"max_age_s": max_age_s, "rows": rows, "any_stale": any(r["stale"] for r in rows),
            "usable_for_intraday_pricing": bool(rows) and not any(r["stale"] for r in rows)}


# ------------------------------------------------------------------ CLI
def main(argv=None) -> int:
    from .data_provider import load_file
    from .workspace import load_config, read_json
    p = argparse.ArgumentParser(prog="python -m shared.intraday")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("direction", help="NIFTY intraday direction from saved 5m bars")
    d.add_argument("file")
    r = sub.add_parser("rank", help="pre-rank watchlist names from saved live quotes")
    r.add_argument("file", help="saved Groww get_ltp response, or a JSON list of quotes")
    r.add_argument("--top", type=int, default=MAX_CANDIDATES)
    r.add_argument("--all", action="store_true", help="do not filter to trader/watchlist.json")
    f = sub.add_parser("feed", help="quote age vs the system clock")
    f.add_argument("file", help='JSON list of {"source", "symbol", "ts"}')
    a = p.parse_args(argv)
    cfg = load_config()
    if a.cmd == "direction":
        out = index_direction(load_file(a.file), cfg)
    elif a.cmd == "rank":
        doc = json.loads(open(a.file, encoding="utf-8").read())
        watch = None if a.all else (read_json(_watchlist_path(), {}) or {}).get("symbols")
        quotes = doc if isinstance(doc, list) else quotes_from_groww_ltp(doc, watch)
        if isinstance(doc, list) and watch:
            quotes = [q for q in doc if normalise_quote(q)["symbol"] in {s.upper() for s in watch}]
        try:
            out = rank_intraday_candidates(quotes, a.top)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
    else:
        out = feed_delay(json.loads(open(a.file, encoding="utf-8").read()),
                         max_age_s=float(cfg.get("intraday_quote_max_age_s", INTRADAY_QUOTE_MAX_AGE_S)))
    print(json.dumps(out, indent=2))
    return 0


def _watchlist_path():
    from .workspace import home
    return home() / "watchlist.json"


if __name__ == "__main__":
    sys.exit(main())
