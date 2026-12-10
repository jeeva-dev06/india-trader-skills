"""Deterministic technical indicators (stdlib only).

Series are plain lists of floats, oldest first. Values that are undefined during the warm-up
period are None, so every output list has the same length as its input.
Bars are dicts with keys: date, open, high, low, close, volume.
"""
from __future__ import annotations

from typing import Sequence

Series = list


def sma(values: Sequence[float], period: int) -> Series:
    out: list = [None] * len(values)
    if period <= 0:
        raise ValueError("period must be > 0")
    run = 0.0
    for i, v in enumerate(values):
        run += v
        if i >= period:
            run -= values[i - period]
        if i >= period - 1:
            out[i] = run / period
    return out


def ema(values: Sequence[float], period: int) -> Series:
    """EMA seeded with the SMA of the first `period` values."""
    out: list = [None] * len(values)
    if len(values) < period:
        return out
    k = 2 / (period + 1)
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def _wilder(values: Sequence[float], period: int, start: int = 0) -> Series:
    """Wilder smoothing (RMA) over values[start:], seeded with a simple average."""
    out: list = [None] * len(values)
    if len(values) - start < period:
        return out
    prev = sum(values[start:start + period]) / period
    out[start + period - 1] = prev
    for i in range(start + period, len(values)):
        prev = (prev * (period - 1) + values[i]) / period
        out[i] = prev
    return out


def rsi(closes: Sequence[float], period: int = 14) -> Series:
    """Wilder RSI. All-gain windows give 100, all-loss windows give 0."""
    out: list = [None] * len(closes)
    if len(closes) <= period:
        return out
    gains = [0.0] + [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [0.0] + [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    ag, al = _wilder(gains, period, 1), _wilder(losses, period, 1)
    for i in range(len(closes)):
        if ag[i] is None:
            continue
        if al[i] == 0:
            out[i] = 100.0 if ag[i] > 0 else 50.0
        else:
            out[i] = 100 - 100 / (1 + ag[i] / al[i])
    return out


def macd(closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9) -> dict:
    f, s = ema(closes, fast), ema(closes, slow)
    line = [a - b if a is not None and b is not None else None for a, b in zip(f, s)]
    first = next((i for i, v in enumerate(line) if v is not None), None)
    sig: list = [None] * len(closes)
    if first is not None:
        tail = ema([v for v in line[first:]], signal)
        sig[first:] = tail
    hist = [a - b if a is not None and b is not None else None for a, b in zip(line, sig)]
    return {"macd": line, "signal": sig, "histogram": hist}


def true_range(bars: Sequence[dict]) -> Series:
    out = []
    for i, b in enumerate(bars):
        if i == 0:
            out.append(b["high"] - b["low"])
        else:
            pc = bars[i - 1]["close"]
            out.append(max(b["high"] - b["low"], abs(b["high"] - pc), abs(b["low"] - pc)))
    return out


def atr(bars: Sequence[dict], period: int = 14) -> Series:
    return _wilder(true_range(bars), period)


def adx(bars: Sequence[dict], period: int = 14) -> dict:
    n = len(bars)
    plus_dm, minus_dm = [0.0] * n, [0.0] * n
    for i in range(1, n):
        up = bars[i]["high"] - bars[i - 1]["high"]
        down = bars[i - 1]["low"] - bars[i]["low"]
        plus_dm[i] = up if up > down and up > 0 else 0.0
        minus_dm[i] = down if down > up and down > 0 else 0.0
    tr = true_range(bars)
    str_, sp, sm = _wilder(tr, period, 1), _wilder(plus_dm, period, 1), _wilder(minus_dm, period, 1)
    pdi: list = [None] * n
    mdi: list = [None] * n
    dx: list = [None] * n
    for i in range(n):
        if str_[i]:
            pdi[i] = 100 * sp[i] / str_[i]
            mdi[i] = 100 * sm[i] / str_[i]
            tot = pdi[i] + mdi[i]
            dx[i] = 100 * abs(pdi[i] - mdi[i]) / tot if tot else 0.0
    first = next((i for i, v in enumerate(dx) if v is not None), None)
    adx_line: list = [None] * n
    if first is not None:
        adx_line[first:] = _wilder([v for v in dx[first:]], period)
    return {"adx": adx_line, "plus_di": pdi, "minus_di": mdi}


def bollinger(closes: Sequence[float], period: int = 20, k: float = 2.0) -> dict:
    mid = sma(closes, period)
    upper: list = [None] * len(closes)
    lower: list = [None] * len(closes)
    for i, m in enumerate(mid):
        if m is None:
            continue
        window = closes[i - period + 1:i + 1]
        sd = (sum((x - m) ** 2 for x in window) / period) ** 0.5   # population SD (standard BB)
        upper[i], lower[i] = m + k * sd, m - k * sd
    return {"middle": mid, "upper": upper, "lower": lower}


def vwap(bars: Sequence[dict], session_key: str = "date") -> Series:
    """Cumulative VWAP that resets whenever bar[session_key][:10] (the day) changes."""
    out, pv, vol, day = [], 0.0, 0.0, None
    for b in bars:
        d = str(b.get(session_key, ""))[:10]
        if d != day:
            pv, vol, day = 0.0, 0.0, d
        typical = (b["high"] + b["low"] + b["close"]) / 3
        pv += typical * b["volume"]
        vol += b["volume"]
        out.append(pv / vol if vol else None)
    return out


FIB_RATIOS = (0.236, 0.382, 0.5, 0.618, 0.786)
FIB_EXTENSIONS = (1.272, 1.618)


def fibonacci(swing_low: float, swing_high: float, trend: str = "up") -> dict:
    """Retracement and extension levels. trend="up": pullback levels below swing_high."""
    if swing_high <= swing_low:
        raise ValueError("swing_high must exceed swing_low")
    rng = swing_high - swing_low
    if trend == "up":
        ret = {f"{r:.3f}": swing_high - r * rng for r in FIB_RATIOS}
        ext = {f"{r:.3f}": swing_low + r * rng for r in FIB_EXTENSIONS}
    elif trend == "down":
        ret = {f"{r:.3f}": swing_low + r * rng for r in FIB_RATIOS}
        ext = {f"{r:.3f}": swing_high - r * rng for r in FIB_EXTENSIONS}
    else:
        raise ValueError("trend must be 'up' or 'down'")
    return {"swing_low": swing_low, "swing_high": swing_high, "trend": trend,
            "retracements": ret, "extensions": ext}


def pivots(values: Sequence[float], left: int = 3, right: int = 3) -> dict:
    """Indices of swing highs/lows: a strict extreme over `left` bars before and `right` after."""
    highs, lows = [], []
    for i in range(left, len(values) - right):
        window = values[i - left:i + right + 1]
        v = values[i]
        if v == max(window) and window.count(v) == 1:
            highs.append(i)
        if v == min(window) and window.count(v) == 1:
            lows.append(i)
    return {"highs": highs, "lows": lows}


def rsi_divergence(closes: Sequence[float], period: int = 14, left: int = 3, right: int = 3,
                   lookback: int = 60) -> list[dict]:
    """Regular divergences between the last two price pivots within `lookback` bars.

    bullish: price lower low, RSI higher low.  bearish: price higher high, RSI lower high.
    """
    r = rsi(closes, period)
    pv = pivots(list(closes), left, right)
    start = max(0, len(closes) - lookback)
    found = []
    for kind, idxs, worse in (("bullish", pv["lows"], lambda a, b: a < b),
                              ("bearish", pv["highs"], lambda a, b: a > b)):
        idxs = [i for i in idxs if i >= start and r[i] is not None]
        if len(idxs) < 2:
            continue
        a, b = idxs[-2], idxs[-1]
        price_new_extreme = worse(closes[b], closes[a])
        rsi_disagrees = r[b] > r[a] if kind == "bullish" else r[b] < r[a]
        if price_new_extreme and rsi_disagrees:
            found.append({"type": kind, "pivot_a": a, "pivot_b": b,
                          "price_a": closes[a], "price_b": closes[b], "rsi_a": r[a], "rsi_b": r[b]})
    return found


def chandelier_exit(bars: Sequence[dict], period: int = 22, mult: float = 3.0,
                    side: str = "long") -> Series:
    """Chandelier trailing stop: highest high - mult*ATR (long) / lowest low + mult*ATR (short)."""
    a = atr(bars, period)
    out: list = [None] * len(bars)
    for i in range(len(bars)):
        if a[i] is None or i < period - 1:
            continue
        window = bars[i - period + 1:i + 1]
        if side == "long":
            out[i] = max(b["high"] for b in window) - mult * a[i]
        else:
            out[i] = min(b["low"] for b in window) + mult * a[i]
    return out


def support_resistance(bars: Sequence[dict], left: int = 3, right: int = 3,
                       tolerance_pct: float = 1.0, max_levels: int = 6) -> list[dict]:
    """Cluster swing-pivot prices within tolerance_pct into levels, strongest (most touches) first."""
    highs = [b["high"] for b in bars]
    lows = [b["low"] for b in bars]
    prices = [highs[i] for i in pivots(highs, left, right)["highs"]]
    prices += [lows[i] for i in pivots(lows, left, right)["lows"]]
    levels: list[dict] = []
    for p in sorted(prices):
        if levels and abs(p - levels[-1]["price"]) / levels[-1]["price"] * 100 <= tolerance_pct:
            lv = levels[-1]
            lv["touches"] += 1
            lv["price"] += (p - lv["price"]) / lv["touches"]
        else:
            levels.append({"price": p, "touches": 1})
    levels.sort(key=lambda x: (-x["touches"], x["price"]))
    return levels[:max_levels]


def resample(bars: Sequence[dict], rule: str = "W") -> list[dict]:
    """Daily -> weekly ("W", ISO week) or monthly ("M") bars. Dates are 'YYYY-MM-DD' strings."""
    import datetime as dt
    out: list[dict] = []
    key_prev = None
    for b in bars:
        d = dt.date.fromisoformat(str(b["date"])[:10])
        key = d.isocalendar()[:2] if rule == "W" else (d.year, d.month)
        if key != key_prev:
            out.append({"date": str(b["date"])[:10], "open": b["open"], "high": b["high"],
                        "low": b["low"], "close": b["close"], "volume": b.get("volume", 0)})
            key_prev = key
        else:
            cur = out[-1]
            cur["high"] = max(cur["high"], b["high"])
            cur["low"] = min(cur["low"], b["low"])
            cur["close"] = b["close"]
            cur["volume"] += b.get("volume", 0)
            cur["date"] = str(b["date"])[:10]
    return out
