import copy

import pytest

from shared import risk_engine
from tests.conftest import FIXED_NOW


def run(orders, cfg, market, portfolio=None, history=None, now=FIXED_NOW):
    pf = portfolio or {"cash": cfg["capital_inr"], "positions": {}}
    return risk_engine.evaluate(orders, cfg, pf, market, history or {}, now)


def reasons(res, i=0):
    return " | ".join(res["verdicts"][i]["reasons"])


def test_clean_order_passes(cfg, good_market, good_order):
    res = run([good_order], cfg, good_market)
    v = res["verdicts"][0]
    assert v["verdict"] == "PASS", v["reasons"]
    assert v["metrics"]["reward_risk_net"] >= cfg["min_reward_risk"]
    assert v["fingerprint"] and res["summary"] == {**res["summary"], "passed": 1, "blocked": 0}


@pytest.mark.parametrize("mutate,expect", [
    (lambda o: o.pop("stop_loss"), "stop: every entry needs a stop_loss"),
    (lambda o: o.pop("target"), "target: every entry needs a target"),
    (lambda o: o.update(stop_loss=2500.0), "stop_loss must be below"),
    (lambda o: o.update(qty=0), "qty must be a positive"),
    (lambda o: o.update(side="HOLD"), "side must be"),
    (lambda o: o.update(segment="FUT"), "F&O execution disabled"),
    (lambda o: o.update(price=3000.0), "circuit"),
    (lambda o: o.update(target=2500.0), "reward-risk"),
    (lambda o: o.update(qty=80, stop_loss=2300.0, target=2800.0), "risk:"),
    (lambda o: o.update(symbol="RELI ANCE"), "symbol"),
])
def test_blocks(cfg, good_market, good_order, mutate, expect):
    o = copy.deepcopy(good_order)
    mutate(o)
    res = run([o], cfg, good_market)
    assert res["verdicts"][0]["verdict"] == "BLOCK"
    assert expect in reasons(res)


def test_blocked_symbol_and_surveillance(cfg, good_market, good_order):
    cfg["blocked_symbols"] = ["RELIANCE"]
    assert "blocked" in reasons(run([good_order], cfg, good_market))
    cfg["blocked_symbols"] = []
    good_market["RELIANCE"]["surveillance"] = ["ASM"]
    assert "surveillance: ASM" in reasons(run([good_order], cfg, good_market))


def test_missing_liquidity_data_fails_closed(cfg, good_market, good_order):
    del good_market["RELIANCE"]["mcap_cr"]
    assert "fail closed" in reasons(run([good_order], cfg, good_market))


def test_liquidity_floor(cfg, good_market, good_order):
    good_market["RELIANCE"]["avg_traded_value_cr"] = 2.0
    assert "avg traded value" in reasons(run([good_order], cfg, good_market))


def test_position_cap_and_cash_buffer(cfg, good_market, good_order):
    cfg["max_order_inr"] = 10_000_000
    cfg["max_risk_pct_per_trade"] = 5
    big = {**good_order, "qty": 60}                  # 1,47,000 = 29.4% of 5L
    assert "position:" in reasons(run([big], cfg, good_market))
    poor = {"cash": 100000, "positions": {}}
    assert "cash:" in reasons(run([good_order], cfg, good_market, poor))


def test_batch_is_cumulative(cfg, good_market, good_order):
    cfg["max_position_pct"] = 30
    second = {**good_order, "qty": 30, "price": 2445.0}
    res = run([good_order, second], cfg, good_market)
    assert res["verdicts"][0]["verdict"] == "PASS"
    assert "duplicate" in reasons(res, 1)


def test_sector_cap(cfg, good_market, good_order):
    cfg["max_sector_pct"] = 25
    pf = {"cash": 400000, "positions": {"ONGC": {"qty": 400, "avg_price": 250.0, "sector": "ENERGY"}}}
    assert "sector: ENERGY" in reasons(run([good_order], cfg, good_market, pf))


def test_daily_drawdown_halts_buys(cfg, good_market, good_order):
    res = run([good_order], cfg, good_market, history={"realized_today": -11000})
    assert "daily loss limit" in reasons(res)
    res = run([good_order], cfg, good_market, history={"realized_week": -26000})
    assert "weekly loss limit" in reasons(res)


def test_already_placed_and_daily_limit(cfg, good_market, good_order):
    from shared.brokers.base import Order
    key = Order.from_dict(good_order).key()
    assert "already placed today" in reasons(run([good_order], cfg, good_market,
                                                 history={"placed_today": [key]}))
    assert "orders per day" in reasons(run([good_order], cfg, good_market,
                                           history={"placed_today": ["a", "b", "c", "d", "e"]}))


def test_short_sell_blocked_exit_allowed(cfg, good_market):
    sell = {"symbol": "INFY", "side": "SELL", "qty": 10, "order_type": "LIMIT", "price": 1500.0}
    assert "short:" in reasons(run([sell], cfg, good_market))
    pf = {"cash": 400000, "positions": {"INFY": {"qty": 10, "avg_price": 1400.0, "sector": "IT"}}}
    assert run([sell], cfg, good_market, pf)["verdicts"][0]["verdict"] == "PASS"


def test_mis_after_square_off(cfg, good_market, good_order):
    o = {**good_order, "product": "MIS"}
    late = FIXED_NOW.replace(hour=15, minute=12)
    assert "square-off" in reasons(run([o], cfg, good_market, now=late))
    cfg["allow_intraday"] = False
    assert "MIS disabled" in reasons(run([o], cfg, good_market))


def test_holiday_warns_and_suffix_symbol_normalised(cfg, good_market, good_order):
    import datetime as dt
    from shared.india_constants import IST
    xmas = dt.datetime(2026, 12, 25, 10, 0, tzinfo=IST)
    o = {**good_order, "symbol": "RELIANCE.NS"}
    res = run([o], cfg, good_market, now=xmas)
    assert res["verdicts"][0]["verdict"] == "PASS"
    assert any("market closed" in w for w in res["verdicts"][0]["warnings"])
    assert res["verdicts"][0]["order"]["symbol"] == "RELIANCE"


def test_verdict_is_deterministic(cfg, good_market, good_order):
    a = run([good_order], cfg, good_market)
    b = run([good_order], cfg, good_market)
    assert a["verdicts"] == b["verdicts"]
