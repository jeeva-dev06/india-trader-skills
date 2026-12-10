"""NSE Bhavcopy daily history: EQ series only, split/bonus adjusted, quality-checked.

The NSE history tool returns about one row per date, and that row is sometimes a bond/NCD
(N*), warrant (W*), block-deal (BL) or T+0 (T0) row. Only `series == "EQ"` is a usable equity
bar; a date that traded without one is a gap, and is reported as a gap.

Flags
  gap   exchange sessions with no EQ bar. A run of MAX_GAP_SESSIONS or more blocks.
  drop  a close more than MAX_DROP_PCT below the previous one (unadjusted split/bonus,
        demerger, bad row). Always blocks.
A blocking flag cuts the series: only bars after the last one (`usable_from`) reach
ind-technical and ind-timemachine, and fewer than MIN_USABLE_BARS of them is an error.

    python -m shared.bhavcopy                    # watchlist + NIFTY -> trader/cache/
    python -m shared.bhavcopy RELIANCE NTPC
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import urllib.request

from . import symbols
from .india_constants import IST
from .workspace import home, read_json, write_json

URL = "https://mcp.nseindia.in/bhavcopy/cm/mcp"
READ_TOOLS = ("get_stock_history", "get_index_history", "get_corporate_actions")
MAX_GAP_SESSIONS = 3
MAX_DROP_PCT = 35.0
MIN_USABLE_BARS = 60
BAR_KEYS = ("date", "open", "high", "low", "close", "volume")


class BhavcopyError(RuntimeError):
    pass


# ------------------------------------------------------------------ pure functions
def eq_rows(rows: list[dict]) -> list[dict]:
    """Rows with series == "EQ", one per date, oldest first."""
    by_date = {r["date"]: r for r in rows if r.get("series") == "EQ"}
    return [by_date[d] for d in sorted(by_date)]


def adjust(bars: list[dict], actions: list[dict], as_of: str) -> tuple[list[dict], list[str]]:
    """Back-adjust bars for every corporate action with an adjustment factor and exDate <= as_of."""
    out = [dict(b) for b in bars]
    applied = []
    for a in actions:
        f = a.get("adjustmentFactor") or 1.0
        if f == 1.0 or a["exDate"] > as_of:
            continue
        applied.append(f"{a['exDate']} {a['purpose']} x{f}")
        for b in out:
            if b["date"] < a["exDate"]:
                for k in ("open", "high", "low", "close"):
                    b[k] = round(b[k] * f, 4)
                b["volume"] = b["volume"] / f
    return out, applied


def check_series(bars: list[dict], calendar: list[str] | None = None,
                 max_gap: int = MAX_GAP_SESSIONS, max_drop_pct: float = MAX_DROP_PCT) -> dict:
    """Return {"flags": [...], "usable_from": date}. `calendar` = every date the exchange traded;
    without it only drops are checked (weekday holidays cannot be told apart from holes)."""
    flags: list[dict] = []
    usable_from = bars[0]["date"] if bars else None
    sessions = sorted(set(calendar or ()))
    for prev, cur in zip(bars, bars[1:]):
        missing = [d for d in sessions if prev["date"] < d < cur["date"]]
        if missing:
            blocking = len(missing) >= max_gap
            flags.append({"type": "gap", "date": cur["date"], "sessions": len(missing),
                          "from": missing[0], "to": missing[-1], "blocking": blocking})
            if blocking:
                usable_from = cur["date"]
        change = (cur["close"] / prev["close"] - 1) * 100 if prev["close"] else 0.0
        if change < -max_drop_pct:
            flags.append({"type": "drop", "date": cur["date"], "pct": round(change, 2), "blocking": True})
            usable_from = cur["date"]
    if sessions and bars:
        tail = [d for d in sessions if d > bars[-1]["date"]]
        if tail:
            flags.append({"type": "gap", "date": tail[-1], "sessions": len(tail), "from": tail[0],
                          "to": tail[-1], "blocking": len(tail) >= max_gap})
    return {"flags": flags, "usable_from": usable_from}


def gate(bars: list[dict], saved: dict | None = None, min_bars: int = MIN_USABLE_BARS) -> tuple[list[dict], dict]:
    """The bars a skill may use, plus the quality record. Raises BhavcopyError when too few remain.

    Drops are re-checked on every load, whatever the source; `saved` carries the gap check made
    at fetch time (it needs the exchange calendar).
    """
    fresh = check_series(bars)
    saved = saved or {}
    flags = list(saved.get("flags") or [])
    seen = {(f["type"], str(f["date"])) for f in flags}
    flags += [f for f in fresh["flags"] if (f["type"], str(f["date"])) not in seen]
    start = max((str(x) for x in (saved.get("usable_from"), fresh["usable_from"]) if x), default="")
    usable = [b for b in bars if str(b["date"]) >= start]
    if any(f["blocking"] and f["type"] == "gap" and str(f["date"]) > str(bars[-1]["date"]) for f in flags):
        raise BhavcopyError(f"series ends {bars[-1]['date']}: the latest sessions are missing")
    if len(usable) < len(bars) and len(usable) < min_bars:
        raise BhavcopyError(f"only {len(usable)} clean bars after {start}; need {min_bars}. "
                            "Gaps or unadjusted splits make the series unusable.")
    return usable, {"flags": flags, "usable_from": start or None, "bars_dropped": len(bars) - len(usable)}


# ------------------------------------------------------------------ read-only MCP client
class NseClient:
    def __init__(self, url: str = URL, timeout: int = 45):
        self.url, self.timeout, self.session = url, timeout, None
        self._post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "mcp-client", "version": "1.0"}}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _post(self, body: dict) -> dict:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "User-Agent": "mcp-client/1.0"}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        req = urllib.request.Request(self.url, json.dumps(body).encode(), headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            text = r.read().decode("utf-8", "replace")
            self.session = r.headers.get("Mcp-Session-Id") or self.session
            if "text/event-stream" in r.headers.get("Content-Type", ""):
                data = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
                text = data[-1] if data else ""
        return json.loads(text) if text.strip() else {}

    def call(self, tool: str, args: dict) -> dict:
        if tool not in READ_TOOLS:
            raise BhavcopyError(f"{tool} is not an allowed read tool")
        res = self._post({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": tool, "arguments": args}})
        try:
            out = json.loads(res["result"]["content"][0]["text"])
        except (KeyError, IndexError, ValueError) as e:
            raise BhavcopyError(f"{tool}: unreadable response") from e
        if isinstance(out, dict) and out.get("error"):
            raise BhavcopyError(f"{tool} {args}: {out['error']}")
        return out


def history(client, tool: str, key: str, name: str, months: int, calls: int, today: str) -> list[dict]:
    rows: list[dict] = []
    end = today
    for _ in range(calls):
        out = client.call(tool, {key: name, "months": months, "endDate": end})
        data = out.get("data") or []
        if not data:
            break
        rows += data
        nxt = out.get("next_end_date") or (
            dt.date.fromisoformat(min(r["date"] for r in data)) - dt.timedelta(days=1)).isoformat()
        if nxt >= end:
            break
        end = nxt
    return rows


def fetch(symbol_list: list[str], client=None, today: str | None = None, calls: int = 22) -> dict:
    """Write trader/cache/{SYM}_1d.json (+ NIFTY) and fetch_report.json. Returns the report."""
    client = client or NseClient()
    today = today or dt.datetime.now(IST).date().isoformat()
    cache = home() / "cache"
    index = history(client, "get_index_history", "indexName", "NIFTY 50", 12, 3, today)
    raw = {s: history(client, "get_stock_history", "symbol", s, 3, calls, today) for s in symbol_list}
    calendar = sorted({r["date"] for rows in (index, *raw.values()) for r in rows})

    nifty = sorted(({k: r.get(k) or 0 for k in BAR_KEYS} for r in index), key=lambda b: b["date"])
    write_json(cache / "NIFTY_1d.json", {"symbol": "NIFTY", "source": "nse_bhavcopy_index", "bars": nifty,
                                         "quality": check_series(nifty, [d for d in calendar if nifty
                                                                         and d >= nifty[0]["date"]])})
    report: dict = {}
    for sym, rows in raw.items():
        eq = eq_rows(rows)
        if not eq:
            report[sym] = {"error": "no EQ rows"}
            continue
        acts = client.call("get_corporate_actions", {
            "symbol": sym, "fromDate": eq[0]["date"],
            "toDate": (dt.date.fromisoformat(today) + dt.timedelta(days=120)).isoformat()})
        actions = acts.get("actions") or []
        bars, applied = adjust([{k: r[k] for k in BAR_KEYS} for r in eq], actions, today)
        quality = check_series(bars, calendar)
        write_json(cache / f"{sym}_1d.json",
                   {"symbol": sym, "source": "nse_bhavcopy_eq", "bars": bars, "quality": quality})
        last20 = eq[-20:]
        try:
            usable = len(gate(bars, quality)[0])
        except BhavcopyError:
            usable = 0
        report[sym] = {
            "bars": len(bars), "usable_bars": usable, "to": bars[-1]["date"], "close": bars[-1]["close"],
            "prev_close": eq[-1].get("prevClose"),
            "avg_traded_value_cr": round(sum(r["totalTradedValue"] for r in last20) / len(last20) / 1e7, 1),
            "non_eq_rows_dropped": len(rows) - sum(r.get("series") == "EQ" for r in rows),
            "adjusted_for": applied,
            "not_adjusted": [f"{a['exDate']} {a['purpose']}" for a in actions
                             if a.get("actionType") == "OTHER" and (a.get("adjustmentFactor") or 1.0) == 1.0],
            "upcoming": [f"{a['exDate']} {a['purpose']}" for a in actions if a["exDate"] > today],
            "corporate_actions_warning": acts.get("warning"),
            "usable_from": quality["usable_from"], "flags": quality["flags"]}
    write_json(cache / "fetch_report.json", report)
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch EQ-only adjusted NSE Bhavcopy history")
    p.add_argument("symbols", nargs="*", help="default: trader/watchlist.json")
    a = p.parse_args(argv)
    names = a.symbols or (read_json(home() / "watchlist.json", {}) or {}).get("symbols", [])
    if not names:
        print("error: no symbols and no trader/watchlist.json", file=sys.stderr)
        return 2
    try:
        report = fetch([symbols.to_exchange(s) for s in names])
    except (BhavcopyError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for sym, r in report.items():
        if "error" in r:
            print(f"{sym:<12} ERROR {r['error']}")
            continue
        blocking = sum(f["blocking"] for f in r["flags"])
        print(f"{sym:<12} {r['usable_bars']:>5}/{r['bars']:<5} bars  to {r['to']}  close {r['close']}  "
              f"flags {len(r['flags'])} ({blocking} blocking)  usable_from {r['usable_from']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
