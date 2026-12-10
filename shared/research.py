"""Deterministic scorers for the research skills (regime, screener, analyst, smart money, news).

The agent fetches raw data (Groww MCP, screener-mcp, NSE pages, yfinance) and saves it as JSON;
these functions turn that data into verdicts with explicit, reproducible rules. No scoring is
ever done "in the model's head".
"""
from __future__ import annotations

import datetime as dt

from . import indicators

# ============================================================================ regime
def market_regime(nifty_bars: list[dict], vix: float | None = None,
                  fii_net_cr: list[float] | None = None, dii_net_cr: list[float] | None = None,
                  gift_nifty_premium_pct: float | None = None,
                  advances: int | None = None, declines: int | None = None) -> dict:
    """Score -5..+5 from trend, volatility, flows, GIFT Nifty and breadth.

    Exposure multiplier: risk_on 1.0, neutral 0.6, risk_off 0.3 (ind-budget scales risk by it).
    """
    closes = [b["close"] for b in nifty_bars]
    if len(closes) < 200:
        raise ValueError("need at least 200 daily NIFTY bars")
    e50, e200 = indicators.ema(closes, 50), indicators.ema(closes, 200)
    comp: dict[str, dict] = {}
    last, e50l, e200l = closes[-1], e50[-1], e200[-1]
    trend = (1 if last > e50l else -1) + (1 if e50l > e200l else -1)
    comp["trend"] = {"score": trend, "close": last, "ema50": round(e50l, 2), "ema200": round(e200l, 2)}
    if vix is not None:
        v = 1 if vix < 14 else 0 if vix < 20 else -1 if vix < 25 else -2
        comp["india_vix"] = {"score": v, "value": vix}
    if fii_net_cr:
        tot = sum(fii_net_cr[-10:]) + sum((dii_net_cr or [])[-10:])
        f = 1 if tot > 0 else -1
        comp["fii_dii_10d"] = {"score": f, "fii_cr": round(sum(fii_net_cr[-10:]), 2),
                               "dii_cr": round(sum((dii_net_cr or [])[-10:]), 2)}
    if gift_nifty_premium_pct is not None:
        g = 1 if gift_nifty_premium_pct > 0.3 else -1 if gift_nifty_premium_pct < -0.3 else 0
        comp["gift_nifty"] = {"score": g, "premium_pct": gift_nifty_premium_pct}
    if advances is not None and declines:
        ratio = advances / declines
        comp["breadth"] = {"score": 1 if ratio > 1.5 else -1 if ratio < 0.67 else 0, "ad_ratio": round(ratio, 2)}
    score = max(-5, min(5, sum(c["score"] for c in comp.values())))
    regime = "risk_on" if score >= 2 else "risk_off" if score <= -2 else "neutral"
    return {"regime": regime, "score": score, "components": comp,
            "exposure_multiplier": {"risk_on": 1.0, "neutral": 0.6, "risk_off": 0.3}[regime]}


# ============================================================================ screener
DEFAULT_SCREEN = {
    "min_mcap_cr": 500.0, "min_avg_traded_value_cr": 5.0,       # hygiene: always enforced
    "max_pe_vs_industry": 1.5, "min_roce": 12.0, "min_roe": 12.0, "max_debt_to_equity": 1.0,
    "min_sales_growth_3y": 8.0, "min_profit_growth_3y": 8.0, "max_pledge_pct": 25.0,
    "min_promoter_holding": 30.0, "require_above_ema200": True,
}


def screen(rows: list[dict], rules: dict | None = None) -> dict:
    """Filter + rank. Financials skip D/E.

    Market cap, traded value, surveillance and trend fail closed. A fundamental the data source did
    not give is "unknown": listed in the row's `unverified`, neither passed nor failed, and it adds
    nothing to the score.
    """
    r = {**DEFAULT_SCREEN, **(rules or {})}
    passed, failed = [], []
    for row in rows:
        why, unverified = [], []
        g = row.get
        def need(key, ok, msg):
            v = g(key)
            if v is None:
                why.append(f"{key} missing")
            elif not ok(v):
                why.append(msg.format(v=v))
        def check(key, ok, msg):
            if g(key) is None:
                unverified.append(key)
            else:
                need(key, ok, msg)
        need("mcap_cr", lambda v: v >= r["min_mcap_cr"], "mcap ₹{v} Cr below hygiene floor")
        need("avg_traded_value_cr", lambda v: v >= r["min_avg_traded_value_cr"], "traded value ₹{v} Cr below floor")
        if g("surveillance"):
            why.append(f"surveillance: {', '.join(g('surveillance'))}")
        if g("pe") is not None and g("pe") <= 0:
            why.append("negative earnings (P/E <= 0)")
        elif g("pe") is None or not g("industry_pe"):
            unverified.append("pe_vs_industry")
        elif g("pe") / g("industry_pe") > r["max_pe_vs_industry"]:
            why.append(f"P/E {g('pe')} > {r['max_pe_vs_industry']}x industry {g('industry_pe')}")
        check("roce", lambda v: v >= r["min_roce"], "ROCE {v}% low")
        check("roe", lambda v: v >= r["min_roe"], "ROE {v}% low")
        if not g("is_financial"):
            check("debt_to_equity", lambda v: v <= r["max_debt_to_equity"], "D/E {v} high")
        check("sales_growth_3y", lambda v: v >= r["min_sales_growth_3y"], "3y sales growth {v}% low")
        check("profit_growth_3y", lambda v: v >= r["min_profit_growth_3y"], "3y profit growth {v}% low")
        check("promoter_pledge_pct", lambda v: v <= r["max_pledge_pct"], "promoter pledge {v}% high")
        check("promoter_holding", lambda v: v >= r["min_promoter_holding"], "promoter holding {v}% low")
        if r["require_above_ema200"]:
            if g("close") is None or g("ema200") is None:
                why.append("close / ema200 missing")
            elif g("close") < g("ema200"):
                why.append("below 200-day EMA")
        if why:
            failed.append({"symbol": g("symbol"), "reasons": why, "unverified": unverified})
        else:
            capped = lambda key: min(g(key) or 0, 40)
            q = (capped("roce") + capped("roe")) / 2
            gr = (capped("sales_growth_3y") + capped("profit_growth_3y")) / 2
            val = 0.0 if "pe_vs_industry" in unverified else max(0.0, 1.5 - g("pe") / g("industry_pe")) * 20
            passed.append({"symbol": g("symbol"), "score": round(q + gr + val, 2), "sector": g("sector"),
                           "unverified": unverified})
    passed.sort(key=lambda x: (-x["score"], x["symbol"]))
    return {"rules": r, "passed": passed, "failed": failed}


# ============================================================================ analyst red flags
def red_flags(f: dict) -> dict:
    """Forensic checklist on one company's fundamentals. Severity: red > amber."""
    flags = []
    def add(sev, code, msg):
        flags.append({"severity": sev, "code": code, "detail": msg})
    pledge = f.get("promoter_pledge_pct")
    if pledge is not None:
        if pledge > 50:
            add("red", "pledge", f"promoter pledge {pledge}% (>50%)")
        elif pledge > 25:
            add("amber", "pledge", f"promoter pledge {pledge}% (>25%)")
    ph = f.get("promoter_holding_history") or []      # oldest first, last 4+ quarters
    if len(ph) >= 2 and ph[0] - ph[-1] > 2:
        add("amber", "promoter_selling", f"promoter holding fell {ph[0] - ph[-1]:.1f} pp over {len(ph)} quarters")
    cfo, pat = f.get("cfo_3y_cr"), f.get("pat_3y_cr")
    if cfo is not None and pat and pat > 0 and cfo / pat < 0.7:
        add("red" if cfo / pat < 0.4 else "amber", "cash_conversion", f"CFO/PAT {cfo / pat:.2f} over 3 years")
    rg, sg = f.get("receivables_growth_3y"), f.get("sales_growth_3y")
    if rg is not None and sg is not None and rg > sg + 15:
        add("amber", "receivables", f"receivables growth {rg}% vs sales {sg}%")
    de = f.get("debt_to_equity")
    if de is not None and not f.get("is_financial") and de > 1.5:
        add("red" if de > 2.5 else "amber", "leverage", f"D/E {de}")
    ic = f.get("interest_coverage")
    if ic is not None and ic < 2:
        add("red" if ic < 1.2 else "amber", "interest_cover", f"interest coverage {ic}x")
    if f.get("auditor_resigned"):
        add("red", "auditor", "statutory auditor resigned in the last 2 years")
    if f.get("qualified_opinion"):
        add("red", "audit_qualification", "qualified audit opinion")
    cl, nw = f.get("contingent_liabilities_cr"), f.get("net_worth_cr")
    if cl is not None and nw and cl / nw > 0.5:
        add("amber", "contingent", f"contingent liabilities {cl / nw:.0%} of net worth")
    rpt = f.get("related_party_sales_pct")
    if rpt is not None and rpt > 20:
        add("amber", "related_party", f"related-party sales {rpt}% of revenue")
    pe, ipe = f.get("pe"), f.get("industry_median_pe")
    if pe and ipe and pe > 0:
        prem = pe / ipe - 1
        if prem > 0.5:
            add("amber", "valuation", f"P/E {pe} is {prem:.0%} above industry median {ipe}")
    if f.get("surveillance"):
        add("red", "surveillance", f"exchange surveillance: {', '.join(f['surveillance'])}")
    reds = sum(x["severity"] == "red" for x in flags)
    ambers = sum(x["severity"] == "amber" for x in flags)
    verdict = "avoid" if reds else "caution" if ambers >= 2 else "clean"
    return {"symbol": f.get("symbol"), "verdict": verdict, "red": reds, "amber": ambers, "flags": flags}


# ============================================================================ smart money
INSIDER_BUY = ("market purchase", "buy", "acquisition", "preferential offer")
INSIDER_SELL = ("market sale", "sell", "disposal")


def smart_money(symbol: str, deals: list[dict], insider: list[dict], as_of: dt.date,
                lookback_days: int = 90, watch_entities: list[str] | None = None) -> dict:
    """Score bulk/block deals and SEBI PIT insider disclosures for one symbol over a window."""
    start = as_of - dt.timedelta(days=lookback_days)
    sym = symbol.upper()
    watch = [w.lower() for w in watch_entities or []]
    def in_window(d):
        day = dt.date.fromisoformat(str(d)[:10])
        return start <= day <= as_of
    net_deal = 0.0
    notable = []
    for d in deals:
        if str(d.get("symbol", "")).upper() != sym or not in_window(d["date"]):
            continue
        v = float(d["qty"]) * float(d["price"]) / 1e7
        net_deal += v if str(d["side"]).upper().startswith("B") else -v
        if any(w in str(d.get("client", "")).lower() for w in watch):
            notable.append({"date": d["date"], "client": d.get("client"), "side": d["side"], "value_cr": round(v, 2)})
    ins_buy = ins_sell = 0.0
    pledges = 0
    for x in insider:
        if str(x.get("symbol", "")).upper() != sym or not in_window(x["date"]):
            continue
        mode = str(x.get("mode", "")).lower()
        val = float(x.get("value_inr", 0)) / 1e7
        if "pledge" in mode and "revoc" not in mode and "release" not in mode:
            pledges += 1
        elif any(k in mode for k in INSIDER_BUY):
            ins_buy += val
        elif any(k in mode for k in INSIDER_SELL):
            ins_sell += val
    score = 0
    score += 1 if net_deal > 0 else -1 if net_deal < 0 else 0
    score += 2 if ins_buy > ins_sell * 2 and ins_buy > 0 else -2 if ins_sell > ins_buy * 2 and ins_sell > 0 else 0
    score -= 2 * min(pledges, 1)
    score += 1 if notable and all(str(n["side"]).upper().startswith("B") for n in notable) else 0
    signal = "accumulation" if score >= 2 else "distribution" if score <= -2 else "neutral"
    return {"symbol": sym, "window": [start.isoformat(), as_of.isoformat()], "signal": signal,
            "score": score, "net_bulk_block_cr": round(net_deal, 2), "insider_buy_cr": round(ins_buy, 2),
            "insider_sell_cr": round(ins_sell, 2), "new_pledges": pledges, "watched_entities": notable,
            "caveat": "Disclosures lag trades by up to 2 trading days (PIT) and deals are end-of-day."}


# ============================================================================ news / event risk
HIGH_IMPACT = ("financial result", "results", "board meeting", "fund rais", "qip", "rights issue",
               "credit rating", "auditor", "resignation", "sebi", "insolvency", "default", "pledge",
               "merger", "demerger", "buyback", "delisting", "fraud", "search", "raid")


def event_risk(announcements: list[dict], events: list[dict], symbol: str, today: dt.date,
               horizon_days: int = 15) -> dict:
    """Flag high-impact announcements (last 7 days) and scheduled events inside the holding window."""
    sym = symbol.upper()
    recent, upcoming = [], []
    for a in announcements:
        if str(a.get("symbol", "")).upper() != sym:
            continue
        day = dt.date.fromisoformat(str(a["date"])[:10])
        text = f"{a.get('category', '')} {a.get('subject', '')}".lower()
        if 0 <= (today - day).days <= 7 and any(k in text for k in HIGH_IMPACT):
            recent.append({"date": day.isoformat(), "subject": a.get("subject") or a.get("category")})
    for e in events:
        if str(e.get("symbol", "")).upper() not in (sym, "*", "MARKET"):
            continue
        day = dt.date.fromisoformat(str(e["date"])[:10])
        if today <= day <= today + dt.timedelta(days=horizon_days):
            upcoming.append({"date": day.isoformat(), "event": e.get("event"), "scope": e.get("symbol")})
    level = "high" if any("result" in str(u["event"]).lower() for u in upcoming) or recent else (
        "medium" if upcoming else "low")
    return {"symbol": sym, "event_risk": level, "recent_high_impact": recent, "upcoming": upcoming,
            "horizon_days": horizon_days,
            "guidance": {"high": "avoid new entries or size down 50% until after the event",
                         "medium": "note the date; tighten stops before it",
                         "low": "no scheduled event in the window"}[level]}
