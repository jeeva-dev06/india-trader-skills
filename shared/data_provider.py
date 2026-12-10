"""Unified OHLCV fetcher: Groww API -> yfinance (.NS/.BO) -> local CSV/JSON.

Bars are dicts {date, open, high, low, close, volume}, oldest first, dates ISO strings.
Groww MCP data is fetched by the agent itself (MCP tools are not callable from Python);
save the MCP response to a JSON file and load it here with `--file`.

    python -m shared.data_provider RELIANCE --period 1y --interval 1d --out trader/cache/RELIANCE.json
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
from pathlib import Path

from . import bhavcopy, symbols
from .workspace import home, write_json

_KEYS = {"date": ("date", "datetime", "timestamp", "time", "Date", "Datetime"),
         "open": ("open", "Open", "o"), "high": ("high", "High", "h"), "low": ("low", "Low", "l"),
         "close": ("close", "Close", "c", "Adj Close"), "volume": ("volume", "Volume", "v")}


class DataError(RuntimeError):
    pass


def _pick(row: dict, field: str):
    for k in _KEYS[field]:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return None


def _norm_date(v) -> str:
    if isinstance(v, (int, float)):
        ts = v / 1000 if v > 1e11 else v
        return dt.datetime.fromtimestamp(ts, dt.timezone(dt.timedelta(hours=5, minutes=30))).isoformat()
    return str(v)


def normalise(rows: list) -> list[dict]:
    """Accept list-of-dicts or Groww-style [[ts, o, h, l, c, v], ...]; drop incomplete bars."""
    bars = []
    for r in rows:
        if isinstance(r, (list, tuple)) and len(r) >= 5:
            r = {"date": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4],
                 "volume": r[5] if len(r) > 5 else 0}
        if not isinstance(r, dict):
            continue
        vals = {f: _pick(r, f) for f in _KEYS}
        if any(vals[f] is None for f in ("date", "open", "high", "low", "close")):
            continue
        try:
            bar = {"date": _norm_date(vals["date"]), "open": float(vals["open"]),
                   "high": float(vals["high"]), "low": float(vals["low"]),
                   "close": float(vals["close"]), "volume": float(vals["volume"] or 0)}
        except (TypeError, ValueError):
            continue
        if bar["high"] < bar["low"]:
            continue
        bars.append(bar)
    bars.sort(key=lambda b: b["date"])
    return bars


def load_file(path: str | Path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        raise DataError(f"no such file: {p}")
    if p.suffix.lower() == ".csv":
        with p.open(newline="", encoding="utf-8") as fh:
            return normalise(list(csv.DictReader(fh)))
    data = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        for key in ("bars", "candles", "data", "payload"):
            if key in data:
                data = data[key]
                if isinstance(data, dict) and "candles" in data:
                    data = data["candles"]
                break
    if not isinstance(data, list):
        raise DataError(f"{p}: expected a list of bars")
    return normalise(data)


def load_checked(path: str | Path) -> list[dict]:
    """load_file plus the quality gate: unadjusted drops and recorded gaps never reach a skill."""
    bars = load_file(path)
    if not bars:
        return bars
    p = Path(path)
    doc = json.loads(p.read_text(encoding="utf-8")) if p.suffix.lower() == ".json" else None
    saved = doc.get("quality") if isinstance(doc, dict) else None
    try:
        usable, quality = bhavcopy.gate(bars, saved)
    except bhavcopy.BhavcopyError as e:
        raise DataError(f"{p.name}: {e}") from e
    if quality["flags"]:
        print(f"data quality {p.name}: {len(quality['flags'])} flag(s), {quality['bars_dropped']} bar(s) "
              f"dropped, using bars from {usable[0]['date']}", file=sys.stderr)
    return usable


def fetch_yfinance(symbol: str, period: str = "1y", interval: str = "1d") -> list[dict]:
    try:
        import yfinance as yf  # optional dependency
    except ImportError as e:
        raise DataError("yfinance not installed (pip install yfinance)") from e
    ysym = symbols.to_yahoo(symbol)
    df = yf.Ticker(ysym).history(period=period, interval=interval, auto_adjust=False)
    if df is None or df.empty:
        raise DataError(f"yfinance returned no data for {ysym}")
    rows = [{"date": idx.isoformat(), "open": r["Open"], "high": r["High"], "low": r["Low"],
             "close": r["Close"], "volume": r["Volume"]} for idx, r in df.iterrows()]
    return normalise(rows)


def fetch_groww_api(symbol: str, days: int = 365, interval_minutes: int = 1440) -> list[dict]:
    from .brokers.groww_api_adapter import GrowwApiAdapter
    adapter = GrowwApiAdapter.from_env()
    return normalise(adapter.get_candles(symbol, days=days, interval_minutes=interval_minutes))


def get_bars(symbol: str, source: str = "auto", file: str | None = None, period: str = "1y",
             interval: str = "1d") -> tuple[list[dict], str]:
    """Return (bars, source_used). `auto` tries file -> cache -> groww_api -> yfinance."""
    if file:
        return load_checked(file), f"file:{file}"
    cache = home() / "cache" / f"{symbols.to_exchange(symbol)}_{interval}.json"
    errors = []
    order = [source] if source != "auto" else ["cache", "groww_api", "yfinance"]
    if "cache" in order and cache.exists():
        # a cached series that fails the gate is an error, never a silent switch of source
        return load_checked(cache), f"cache:{cache.name}"
    for src in order:
        try:
            if src == "cache":
                continue
            if src == "groww_api":
                mins = 1440 if interval == "1d" else int(interval.rstrip("m"))
                bars = fetch_groww_api(symbol, interval_minutes=mins)
            elif src == "yfinance":
                bars = fetch_yfinance(symbol, period, interval)
            else:
                raise DataError(f"unknown source {src}")
            if bars:
                write_json(cache, {"symbol": symbol, "source": src, "bars": bars})
                return load_checked(cache), src
        except Exception as e:  # noqa: BLE001 - every source failure is reported together
            errors.append(f"{src}: {e}")
    raise DataError("no data source worked - " + "; ".join(errors))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch NSE/BSE OHLCV bars")
    p.add_argument("symbol")
    p.add_argument("--source", default="auto", choices=["auto", "cache", "groww_api", "yfinance"])
    p.add_argument("--file", help="CSV/JSON saved from Groww MCP or elsewhere")
    p.add_argument("--period", default="1y")
    p.add_argument("--interval", default="1d")
    p.add_argument("--out")
    a = p.parse_args(argv)
    try:
        bars, src = get_bars(a.symbol, a.source, a.file, a.period, a.interval)
    except (DataError, symbols.SymbolError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    out = {"symbol": symbols.to_exchange(a.symbol), "yahoo": symbols.to_yahoo(a.symbol),
           "source": src, "count": len(bars), "bars": bars}
    if a.out:
        write_json(a.out, out)
        print(f"{len(bars)} bars from {src} -> {a.out}")
    else:
        print(json.dumps({k: v for k, v in out.items() if k != "bars"} | {"last": bars[-1] if bars else None}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
