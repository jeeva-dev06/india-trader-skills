"""NIFTY intraday direction gate, the watchlist pre-ranker and the feed-delay check."""
import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from shared import intraday, plan_schema, risk_engine, tickets
from shared.brokers.base import Order
from shared.india_constants import IST
from shared.workspace import DEFAULT_CONFIG

ROOT = Path(__file__).resolve().parents[1]
NOW = dt.datetime(2026, 12, 11, 11, 0, 30, tzinfo=IST)           # Friday, inside the entry window
LIQUID = {"avg_traded_value_cr": 900.0, "mcap_cr": 500000, "prev_close": 100, "sector": "X", "surveillance": []}


def config(**kw):
    return {**DEFAULT_CONFIG, "capital_inr": 100000, **kw}


def index_bars(yesterday, today):
    """5-minute bars: `yesterday` closes from 14:00 on 10 Dec, `today` closes from 09:15 on 11 Dec."""
    out = []
    for start, closes in ((dt.datetime(2026, 12, 10, 14, 0, tzinfo=IST), yesterday),
                          (dt.datetime(2026, 12, 11, 9, 15, tzinfo=IST), today)):
        for i, c in enumerate(closes):
            t = start + dt.timedelta(minutes=5 * i)
            out.append({"date": t.isoformat(), "open": c, "high": c + 2, "low": c - 2, "close": c, "volume": 0})
    return out


RISING = [25000 + 5 * i for i in range(20)]
TODAY_UP = [25100 + 6 * i for i in range(21)]                    # 09:15-10:55: 21 completed bars at 11:00


# ------------------------------------------------------------------ direction
def test_bullish_when_above_twap_and_emas_rise():
    d = intraday.index_direction(index_bars(RISING, TODAY_UP), config(), NOW)
    assert d["direction"] == "BULLISH", d
    assert d["close"] > d["twap"] and d["ema9"] > d["ema21"] and d["ema9_slope"] > 0


def test_bearish_when_below_twap_and_emas_fall():
    d = intraday.index_direction(index_bars(RISING[::-1], [25000 - 6 * i for i in range(21)]), config(), NOW)
    assert d["direction"] == "BEARISH", d
    assert d["close"] < d["twap"] and d["ema9"] < d["ema21"] and d["ema9_slope"] < 0


def test_choppy_when_signals_disagree():
    today = TODAY_UP[:-1] + [TODAY_UP[0] + 5]                    # uptrend, then the last bar falls below TWAP
    d = intraday.index_direction(index_bars(RISING, today), config(), NOW)
    assert d["direction"] == "CHOPPY", d
    assert d["close"] < d["twap"] and d["ema9"] > d["ema21"]


def test_unknown_without_enough_bars_stale_data_or_15m_bars():
    only_today = intraday.index_direction(index_bars([], TODAY_UP), config(), NOW)
    assert only_today["direction"] == "UNKNOWN" and "previous session" in only_today["reason"]
    stale = intraday.index_direction(index_bars(RISING, TODAY_UP), config(), NOW + dt.timedelta(minutes=30))
    assert stale["direction"] == "UNKNOWN" and "stale" in stale["reason"]
    fifteen = [b for i, b in enumerate(index_bars(RISING, TODAY_UP)) if i % 3 == 0]
    assert intraday.index_direction(fifteen, config(), NOW)["direction"] == "UNKNOWN"


# ------------------------------------------------------------------ risk + broker gates
def mis(**kw):
    return {"symbol": "RELIANCE", "side": "BUY", "qty": 200, "order_type": "LIMIT", "price": 100.0,
            "product": "MIS", "stop_loss": 98.0, "target": 108.0, "setup": "orb", **kw}


def verdict(order, now=NOW.replace(hour=10)):
    return risk_engine.evaluate([order], config(), {"cash": 100000, "positions": {}},
                                {"RELIANCE": LIQUID}, {}, now)["verdicts"][0]


@pytest.mark.parametrize("direction", ["BEARISH", "UNKNOWN", None])
def test_long_mis_blocked_when_nifty_bearish_or_unread(direction):
    v = verdict(mis(index_direction=direction) if direction else mis())
    assert v["verdict"] == "BLOCK" and any(r.startswith("index:") for r in v["reasons"]), v["reasons"]


def test_long_mis_passes_when_bullish_and_warns_when_choppy():
    assert verdict(mis(index_direction="BULLISH"))["verdict"] == "PASS"
    v = verdict(mis(index_direction="CHOPPY"))
    assert v["verdict"] == "PASS" and any("CHOPPY" in w for w in v["warnings"])


def test_direction_gate_leaves_cnc_and_exits_alone():
    assert risk_engine.index_gate(Order.from_dict(mis(product="CNC"))) == []
    sell = {"symbol": "RELIANCE", "side": "SELL", "qty": 10, "order_type": "LIMIT", "price": 99.0, "product": "MIS"}
    v = risk_engine.evaluate([sell], config(), {"cash": 0, "positions": {"RELIANCE": {"qty": 10, "avg_price": 100}}},
                             {"RELIANCE": LIQUID}, {}, NOW.replace(hour=10))["verdicts"][0]
    assert v["verdict"] == "PASS", v["reasons"]


def test_broker_refuses_a_bearish_mis_long_whatever_the_verdict():
    blocks = tickets.broker_blocks(mis(index_direction="BEARISH"), config(), "paper", NOW.date())
    assert any("BEARISH" in b for b in blocks)


def test_direction_travels_from_plan_to_order_and_cash_orders_are_unchanged():
    plan = {"symbol": "RELIANCE", "style": "intraday", "entry": {"price": 100.0}, "stop": {"price": 98.0},
            "targets": [{"price": 108.0}], "setup": "orb", "index_direction": {"direction": "BULLISH"}}
    assert plan_schema.plan_to_order(plan, 10)["index_direction"] == "BULLISH"
    swing = Order.from_dict(plan_schema.plan_to_order({**plan, "style": "swing"}, 10))
    assert "index_direction" not in swing.to_dict()             # fingerprints of swing orders do not move


def _plan_module():
    spec = importlib.util.spec_from_file_location("plan_cli", ROOT / "skills/ind-plan/scripts/plan.py")
    mod = importlib.util.module_from_spec(spec)
    keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True     # no __pycache__ inside skills/
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = keep
    return mod


@pytest.mark.parametrize("direction, built", [("BEARISH", False), ("BULLISH", True)])
def test_plan_build_refuses_a_long_against_bearish_nifty(direction, built, tmp_path, monkeypatch, capsys):
    plan_cli = _plan_module()
    found = {"setup": "orb", "entry": 101.8, "stop": 100.5, "atr": 0.6, "vwap": 100.9,
             "opening_range": [99.7, 101.3], "session_high": 101.8, "bar_minutes": 5, "as_of": NOW.isoformat()}
    monkeypatch.setattr(plan_cli.intraday, "find_setup", lambda bars, cfg: found)
    monkeypatch.setattr(plan_cli.intraday, "index_direction",
                        lambda bars, cfg: {"direction": direction, "reason": "test"})
    bars = tmp_path / "bars.json"
    bars.write_text(json.dumps(index_bars([], TODAY_UP)), encoding="utf-8")
    code = plan_cli.main(["build", "RELIANCE", "--style", "intraday", "--intraday", str(bars), "--index", str(bars)])
    out = json.loads(capsys.readouterr().out)
    if built:
        assert out["index_direction"]["direction"] == "BULLISH" and out["style"] == "intraday"
    else:
        assert code == 1 and out["built"] is False and "BEARISH" in out["reason"]


def test_plan_build_needs_the_index_file(tmp_path):
    bars = tmp_path / "bars.json"
    bars.write_text("[]", encoding="utf-8")
    assert _plan_module().main(["build", "RELIANCE", "--style", "intraday", "--intraday", str(bars)]) == 2


# ------------------------------------------------------------------ pre-ranker
# NSE quotes of 11 Dec 2026 10:50 IST (ltp, open, high, low)
QUOTES = [{"symbol": s, "ltp": p, "open": o, "high": h, "low": lo} for s, p, o, h, lo in (
    ("NTPC", 320.75, 313.55, 321.9, 312.35), ("M&M", 3415.0, 3388.9, 3462.6, 3368.8),
    ("HDFCBANK", 853.3, 849.0, 856.95, 848.0), ("ICICIBANK", 1652.1, 1651.9, 1654.9, 1645.3),
    ("TITAN", 4724.4, 4780.0, 4790.0, 4675.0), ("BEL", 419.05, 417.45, 421.0, 417.5),
    ("SUNPHARMA", 1914.8, 1914.8, 1930.0, 1912.0))]


def test_ranker_keeps_strong_names_and_says_why_others_are_out():
    res = intraday.rank_intraday_candidates(QUOTES)
    assert res["selected"][0] == "NTPC"
    assert set(res["selected"]) == {"NTPC", "HDFCBANK", "ICICIBANK"}
    out = {e["symbol"]: e["reason"] for e in res["excluded"]}
    assert "not above the open" in out["TITAN"] and "not above the open" in out["SUNPHARMA"]
    assert "lower part" in out["M&M"]


def test_ranker_caps_the_selection_and_rejects_bad_sizes():
    many = [{"symbol": f"S{i}", "ltp": 110 + i, "open": 100, "high": 112 + i, "low": 99} for i in range(9)]
    res = intraday.rank_intraday_candidates(many)
    assert len(res["selected"]) == 5 and len(res["ranked"]) == 9
    assert len(intraday.rank_intraday_candidates(many, top_n=4)["selected"]) == 4
    for bad in (0, 6):
        with pytest.raises(ValueError):
            intraday.rank_intraday_candidates(many, top_n=bad)
    missing = intraday.rank_intraday_candidates([{"symbol": "X", "ltp": 10}])
    assert missing["selected"] == [] and "missing" in missing["excluded"][0]["reason"]


def test_groww_ltp_response_is_filtered_to_nse_watchlist_names():
    doc = {"result": {"ltp_results": {
        "NSE-Reliance Industries": {"symbol": "RELIANCE", "ltp": 1278.2, "open": 1274, "high": 1289.6, "low": 1269},
        "BSE-Reliance Industries": {"symbol": "500325", "ltp": 1278, "open": 1277.75, "high": 1289.2, "low": 1268.85},
        "NSE-Reliance Power": {"symbol": "RPOWER", "ltp": 16.56, "open": 16.52, "high": 16.61, "low": 16.26}}}}
    assert [q["symbol"] for q in intraday.quotes_from_groww_ltp(doc, ["RELIANCE"])] == ["RELIANCE"]
    nse_quote = intraday.normalise_quote({"stock": {"symbol": "ITC", "lastTradedPrice": 300.4, "openPrice": 301.0,
                                                     "highPrice": 304.5, "lowPrice": 299.35}})
    assert nse_quote["ltp"] == 300.4 and nse_quote["open"] == 301.0


# ------------------------------------------------------------------ feed delay
CLOCK = dt.datetime(2026, 12, 11, 10, 49, 38, tzinfo=IST)


def test_quote_age_reads_groww_seconds_millis_nse_and_iso_timestamps():
    groww_s = int(dt.datetime(2026, 12, 11, 10, 49, 31, tzinfo=IST).timestamp())     # Groww tsInMillis is seconds
    g = intraday.quote_age(groww_s, CLOCK)
    assert g["age_s"] == 7.0 and g["stale"] is False
    assert intraday.quote_age(groww_s * 1000, CLOCK)["age_s"] == 7.0
    nse = intraday.quote_age("2026-12-11 10:48:21", CLOCK)                             # naive NSE time is IST
    assert nse["age_s"] == 77.0 and nse["stale"] is True
    assert intraday.quote_age("2026-12-11T05:19:30Z", CLOCK)["age_s"] == 8.0


def test_quote_age_threshold_and_fail_closed_cases():
    assert intraday.quote_age((CLOCK - dt.timedelta(seconds=15)).isoformat(), CLOCK)["stale"] is False
    assert intraday.quote_age((CLOCK - dt.timedelta(seconds=15.5)).isoformat(), CLOCK)["stale"] is True
    assert intraday.quote_age((CLOCK + dt.timedelta(seconds=30)).isoformat(), CLOCK)["stale"] is True
    for junk in (None, "", "yesterday", True):
        assert intraday.quote_age(junk, CLOCK)["stale"] is True


def test_feed_delay_flags_the_stale_feed():
    res = intraday.feed_delay([{"source": "groww", "symbol": "HDFCBANK", "ts": "2026-12-11 10:49:31"},
                               {"source": "nse", "symbol": "HDFCBANK", "ts": "2026-12-11 10:48:21"}], CLOCK)
    assert [r["stale"] for r in res["rows"]] == [False, True]
    assert res["any_stale"] is True and res["usable_for_intraday_pricing"] is False
    assert intraday.feed_delay([], CLOCK)["usable_for_intraday_pricing"] is False


def test_candle_cache_is_never_tracked():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "trader/cache/" in lines
