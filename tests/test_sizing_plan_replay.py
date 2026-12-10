import datetime as dt

import pytest

from shared import charges_calc, plan_schema, replay_engine, sizing, technical
from tests.conftest import FIXED_TODAY, make_bars


# ------------------------------------------------------------------ sizing
def test_risk_based_size_respects_budget(cfg):
    out = sizing.size_position(2450, 2380, cfg, cash=500000)
    assert out["qty"] > 0
    assert out["risk_at_stop_inr"] <= cfg["capital_inr"] * cfg["max_risk_pct_per_trade"] / 100
    one_more = charges_calc.calculate("delivery", 2450, 2380, out["qty"] + 1)["total_charges"]
    if "risk" in out["binding_limit"]:
        assert (out["qty"] + 1) * 70 + one_more > 5000


def test_binding_limit_reported(cfg):
    out = sizing.size_position(100, 99.5, cfg, cash=500000)      # tiny stop -> huge risk qty
    assert "risk" not in out["binding_limit"]
    assert out["order_value"] <= cfg["max_order_inr"]


def test_cash_buffer_and_lots(cfg):
    out = sizing.size_position(1000, 950, cfg, cash=60000)
    assert out["binding_limit"] == ["cash_buffer"] and out["qty"] == 9
    lots = sizing.size_position(200, 190, cfg, cash=500000, lot_size=65)
    assert lots["qty"] % 65 == 0


def test_size_rejects_bad_stop(cfg):
    with pytest.raises(ValueError):
        sizing.size_position(100, 105, cfg, cash=1000)


def test_allocate_targets(cfg):
    orders = sizing.allocate_targets([{"symbol": "tcs", "weight_pct": 60, "price": 4000},
                                      {"symbol": "INFY", "weight_pct": 40, "price": 1500}], cfg, 500000)
    assert orders[0]["weight_pct"] == cfg["max_position_pct"]      # capped at 20%
    assert orders[0]["symbol"] == "TCS" and orders[0]["qty"] == int(450000 * 0.2 // 4000)


# ------------------------------------------------------------------ plan
GOOD_PLAN = {"symbol": "RELIANCE", "side": "BUY", "style": "swing",
             "entry": {"type": "LIMIT", "price": 2450.0}, "stop": {"price": 2380.0},
             "targets": [{"price": 2590.0, "r": 2.0, "exit_pct": 50}, {"price": 2660.0, "r": 3.0, "exit_pct": 50}],
             "trail": {"method": "chandelier"}, "atr": 35.0}


def test_valid_plan():
    res = plan_schema.validate_plan(GOOD_PLAN, FIXED_TODAY)
    assert res["valid"], res
    assert res["derived"]["first_target_r"] == 2.0 and res["derived"]["stop_in_atr"] == 2.0


@pytest.mark.parametrize("patch,msg", [
    ({"side": "SELL"}, "only long"),
    ({"stop": {"price": 2500.0}}, "stop must be below"),
    ({"targets": [{"price": 2400.0, "exit_pct": 100}]}, "target 1"),
    ({"targets": [{"price": 2600.0, "exit_pct": 60}]}, "sum to 100"),
    ({"style": "scalp"}, "style"),
    ({"entry": {"price": 2450.0, "valid_until": "2026-01-01"}}, "valid_until"),
])
def test_invalid_plans(patch, msg):
    res = plan_schema.validate_plan({**GOOD_PLAN, **patch}, FIXED_TODAY)
    assert not res["valid"] and any(msg in e for e in res["errors"])


def test_plan_to_order_product():
    assert plan_schema.plan_to_order(GOOD_PLAN, 10)["product"] == "CNC"
    assert plan_schema.plan_to_order({**GOOD_PLAN, "style": "intraday"}, 10)["product"] == "MIS"


def test_build_plan_from_technical(bars):
    tech = technical.confluence(bars)
    plan = technical.build_plan("RELIANCE", tech, today=FIXED_TODAY)
    res = plan_schema.validate_plan(plan, FIXED_TODAY)
    assert res["valid"], res
    assert plan["stop"]["price"] < plan["entry"]["price"] < plan["targets"][0]["price"]
    assert sum(t["exit_pct"] for t in plan["targets"]) == pytest.approx(100)


# ------------------------------------------------------------------ replay / monte carlo
def test_gap_through_stop_fills_at_open():
    bars = [{"date": "d0", "open": 100, "high": 101, "low": 99, "close": 100},
            {"date": "d1", "open": 100, "high": 101, "low": 99, "close": 100},
            {"date": "d2", "open": 90, "high": 91, "low": 89, "close": 90}]
    atr = [2.0, 2.0, 2.0]
    t = replay_engine.simulate_trade(bars, 1, 1.5, 2.0, 10, 0.0, atr, qty=10)
    assert t["reason"] == "gap_stop" and t["exit"] == 90
    assert t["r_multiple"] < -1          # gap loss + charges exceed 1R


def test_target_hit_and_charges_included():
    bars = [{"date": "d0", "open": 100, "high": 101, "low": 99, "close": 100},
            {"date": "d1", "open": 100, "high": 107, "low": 99.5, "close": 106}]
    t = replay_engine.simulate_trade(bars, 1, 1.5, 2.0, 10, 0.0, [2.0, 2.0], qty=100)
    assert t["reason"] == "target" and t["exit"] == pytest.approx(106)
    assert t["net_pnl"] == pytest.approx(600 - t["charges"])


def test_replay_on_synthetic(bars):
    sig = replay_engine.signals_ema_pullback(bars)
    rep = replay_engine.replay(bars, sig)
    assert rep["stats"]["n"] == len(rep["trades"])
    for a, b in zip(rep["trades"], rep["trades"][1:]):
        assert a["exit_date"] <= b["entry_date"]          # one position at a time


def test_monte_carlo_deterministic_and_sane():
    rs = [2.0, -1.0, -1.0, 1.5, -1.0, 3.0, -1.0, 0.5, -1.0, 2.0]
    a = replay_engine.monte_carlo(rs, runs=2000, seed=1)
    b = replay_engine.monte_carlo(rs, runs=2000, seed=1)
    assert a == b
    assert a["expectancy_r"] == pytest.approx(0.4)          # sum 4.0 over 10 trades
    assert a["max_drawdown_pct"]["p50"] <= a["max_drawdown_pct"]["p95"] <= a["max_drawdown_pct"]["p99"]
    losing = replay_engine.monte_carlo([-1.0] * 5 + [0.5] * 5, runs=500, risk_pct=2, seed=3)
    assert losing["risk_of_ruin"] > 0.9 and losing["prob_loss_after_run"] == 1.0


def test_monte_carlo_default_runs():
    assert replay_engine.DEFAULT_RUNS == 10_000
    with pytest.raises(ValueError):
        replay_engine.monte_carlo([])


def test_unknown_calendar_dates_do_not_break_bars():
    b = make_bars(50, start=dt.date(2027, 1, 1))
    assert len(b) == 50
