"""Per-chat budget and leverage, intraday setups and the intraday risk rules."""
import datetime as dt

import pytest

from shared import affordability, intraday, risk_engine, session, sizing
from shared.india_constants import IST
from shared.workspace import DEFAULT_CONFIG

NOW = dt.datetime(2026, 12, 11, 10, 0, 30, tzinfo=IST)          # Friday, inside the entry window
LIQUID = {"avg_traded_value_cr": 900.0, "mcap_cr": 500000, "prev_close": 100, "sector": "X", "surveillance": []}


def config(**kw):
    return {**DEFAULT_CONFIG, "capital_inr": 100000, **kw}


def test_budget_replaces_capital_and_scales_every_size():
    small = session.apply(config(), session.make(budget=40000))
    large = session.apply(config(), session.make(budget=400000))
    assert small["capital_inr"] == 40000 and session.spendable_cash(900000, small) == 40000
    a = sizing.size_position(500, 485, small, session.spendable_cash(900000, small))
    b = sizing.size_position(500, 485, large, session.spendable_cash(900000, large))
    assert 0 < a["qty"] < b["qty"] and a["order_value"] <= 40000 * 0.20
    assert small["max_risk_pct_per_trade"] == DEFAULT_CONFIG["max_risk_pct_per_trade"]


@pytest.mark.parametrize("bad", [{"budget": 0}, {"budget": -5}, {"leverage": 6}, {"leverage": 0.5}, {"style": "x"}])
def test_bad_session_values_refused(bad):
    with pytest.raises(ValueError):
        session.make(**bad)


def test_leverage_only_for_liquid_mis():
    cfg = session.apply(config(), session.make(leverage=5))
    assert session.leverage_for("MIS", LIQUID, cfg) == 5
    assert session.leverage_for("CNC", LIQUID, cfg) == 1
    assert session.leverage_for("MIS", {"avg_traded_value_cr": 20}, cfg) == 1
    assert session.leverage_for("MIS", None, cfg) == 1
    assert session.leverage_for("MIS", {**LIQUID, "mis_leverage": 3.5}, cfg) == 3.5


def test_leverage_widens_position_room_but_not_risk():
    cfg = config()
    plain = sizing.size_position(100, 99, cfg, 100000, segment="intraday")
    levered = sizing.size_position(100, 99, cfg, 100000, segment="intraday", leverage=5)
    assert levered["qty"] > plain["qty"]
    assert levered["risk_at_stop_inr"] <= 100000 * cfg["max_risk_pct_per_trade"] / 100


def mis_order(**kw):
    return {"symbol": "RELIANCE", "side": "BUY", "qty": 200, "order_type": "LIMIT", "price": 100.0,
            "product": "MIS", "stop_loss": 98.0, "target": 108.0, "setup": "orb", "index_direction": "BULLISH",
            **kw}


def check(order, cfg, now=NOW, positions=None, history=None):
    return risk_engine.evaluate([order], cfg, {"cash": 100000, "positions": positions or {}},
                                {"RELIANCE": LIQUID}, history or {}, now)["verdicts"][0]


def test_mis_entry_window():
    cfg = config()
    assert check(mis_order(), cfg)["verdict"] == "PASS"
    for hh, mm in ((9, 20), (14, 45)):
        v = check(mis_order(), cfg, NOW.replace(hour=hh, minute=mm))
        assert any("entries only 09:30-14:30" in r for r in v["reasons"])


def test_risk_gate_uses_margin_for_levered_mis():
    big = mis_order(qty=450)                                   # ₹45,000 on ₹1,00,000
    assert any(r.startswith("position") for r in check(big, config())["reasons"])
    v = check(big, session.apply(config(), session.make(leverage=5)))
    assert v["verdict"] == "PASS" and v["metrics"]["margin_required"] == 9000


def test_exit_is_never_held_back_by_intraday_or_order_count_rules():
    cfg = config(allow_intraday=False, max_orders_per_day=1, blocked_symbols=["RELIANCE"])
    sell = {"symbol": "RELIANCE", "side": "SELL", "qty": 10, "order_type": "LIMIT", "price": 99.9, "product": "MIS"}
    v = check(sell, cfg, NOW.replace(hour=15, minute=20), {"RELIANCE": {"qty": 10, "avg_price": 100}},
              {"placed_today": ["a", "b"]})
    assert v["verdict"] == "PASS", v["reasons"]


def bar(minute, close, volume=1000, high=None, low=None):
    t = dt.datetime(2026, 12, 11, 9, 15, tzinfo=IST) + dt.timedelta(minutes=minute)
    return {"date": t.isoformat(), "open": close, "high": high or close + 0.3, "low": low or close - 0.3,
            "close": close, "volume": volume}


def orb_bars():
    # opening range 99.7-101.3, then quiet, then a breakout close at 101.8 on volume
    return [bar(0, 100), bar(5, 101), bar(10, 100.5), bar(15, 100.6), bar(20, 100.7), bar(25, 100.8),
            bar(30, 100.9), bar(35, 101.0), bar(40, 101.8, volume=3000)]


def test_orb_setup_and_plan():
    found = intraday.find_setup(orb_bars(), config(), NOW)
    assert found["setup"] == "orb" and found["stop"] < found["entry"] == 101.8
    plan = intraday.build_plan("RELIANCE", found, config(), now=NOW)
    assert plan["style"] == "intraday" and plan["exit_by"] == "15:05"
    assert any("auto square-off" in w for w in plan["warnings"])


def test_intraday_refuses_outside_window_stale_or_forming_bar():
    cfg = config()
    assert "window" in intraday.find_setup(orb_bars(), cfg, NOW.replace(hour=14, minute=40))["reason"]
    assert "stale" in intraday.find_setup(orb_bars(), cfg, NOW.replace(minute=30))["reason"]
    assert intraday.find_setup(orb_bars(), cfg, NOW.replace(hour=9, minute=57))["setup"] == "none"  # still forming


def test_vwap_pullback_setup():
    closes = [100, 100.4, 100.8, 101.2, 101.6, 102, 102.4, 102.8, 103, 102.2]
    bars = [bar(i * 5, c) for i, c in enumerate(closes)]
    bars[-1]["low"] = 101.0                                    # touches VWAP
    bars.append(bar(50, 103.2, high=103.4, low=102.4))
    found = intraday.find_setup(bars, config(), NOW.replace(hour=10, minute=10, second=30))
    assert found["setup"] == "vwap_pullback" and found["stop"] < 101.0


def test_auto_style():
    cfg = config()
    assert session.resolve_style("auto", cfg, NOW) == "intraday"
    assert session.resolve_style("auto", cfg, NOW.replace(hour=18)) == "swing"
    assert session.resolve_style("auto", config(allow_intraday=False), NOW) == "swing"


def test_affordability_filters_for_the_budget():
    cfg = config(capital_inr=60000)
    plan = lambda s, e: {"symbol": s, "style": "swing", "entry": {"price": e}, "stop": {"price": e * 0.9},  # noqa: E731
                         "targets": [{"price": e * 1.4}]}
    res = affordability.scan([plan("CHEAP", 200), plan("DEAR", 15000), plan("THIN", 200)], cfg, 60000,
                             {"CHEAP": LIQUID, "DEAR": LIQUID, "THIN": {"avg_traded_value_cr": 1}})
    assert [r["symbol"] for r in res["viable"]] == ["CHEAP"]
    assert {r["symbol"] for r in res["rejected"]} == {"DEAR", "THIN"}
    assert affordability.min_budget(cfg) > affordability.min_budget(cfg, stop_pct=10)
