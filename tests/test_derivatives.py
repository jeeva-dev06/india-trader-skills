import pytest

from shared import charges_calc, derivatives, plan_schema, risk_engine, tickets
from shared.brokers.base import ApprovedTicket, GateError, Order
from shared.brokers.groww_api_adapter import GrowwApiAdapter
from shared.brokers.paper_broker import PaperBroker
from tests.conftest import FIXED_NOW, FIXED_TODAY

OPT = {"symbol": "NIFTY", "side": "BUY", "qty": 130, "lots": 2, "lot_size": 65, "order_type": "LIMIT",
       "price": 120.0, "product": "NRML", "exchange": "NFO", "segment": "OPT", "expiry": "2026-12-29",
       "strike": 24000, "option_type": "CE", "stop_loss": 100.0, "target": 180.0, "setup": "breakout_20d"}
FUT = {**{k: v for k, v in OPT.items() if k not in ("strike", "option_type")}, "segment": "FUT",
       "qty": 65, "lots": 1, "price": 24000.0, "stop_loss": 23900.0, "target": 24300.0}


@pytest.fixture
def fno_cfg(cfg):
    return {**cfg, "allow_fno": True, "capital_inr": 10_000_000, "max_order_inr": 2_000_000}


def check(order, config):
    portfolio = {"cash": config["capital_inr"], "positions": {}}
    res = risk_engine.evaluate([order], config, portfolio, {}, {}, FIXED_NOW)
    return res, res["verdicts"][0]


@pytest.mark.parametrize("order", [OPT, FUT], ids=["opt", "fut"])
def test_fno_blocked_by_default(order, cfg):
    _, v = check(order, cfg)
    assert v["verdict"] == "BLOCK" and derivatives.DISABLED in v["reasons"]


def test_allow_fno_must_be_a_real_true(fno_cfg):
    assert derivatives.DISABLED in check(OPT, {**fno_cfg, "allow_fno": "false"})[1]["reasons"]


@pytest.mark.parametrize("base,change,message", [
    (OPT, {"expiry": None}, "need expiry"),
    (OPT, {"strike": None}, "need a strike"),
    (OPT, {"option_type": None}, "option_type CE or PE"),
    (OPT, {"product": "CNC"}, "never CNC"),
    (FUT, {"product": "CNC"}, "never CNC"),
    (FUT, {"lot_size": None}, "verified lot_size"),
    (FUT, {"lot_size": 50, "qty": 50}, "does not match the verified lot 65"),
    (FUT, {"qty": 66}, "lots x lot_size"),
    (FUT, {"lots": 0}, "whole number >= 1"),
    (FUT, {"exchange": "NSE"}, "NFO or BFO"),
    (FUT, {"expiry": "2026-11-24"}, "expired"),
    (FUT, {"symbol": "RELIANCE"}, "no verified lot size"),
])
def test_malformed_fno_blocked(base, change, message, fno_cfg):
    _, v = check({**base, **change}, fno_cfg)
    assert v["verdict"] == "BLOCK" and any(message in r for r in v["reasons"]), v["reasons"]


def test_stock_lot_verified_by_config(fno_cfg):
    order = Order.from_dict({**FUT, "symbol": "RELIANCE", "lot_size": 500, "qty": 500})
    cfg = {**fno_cfg, "verified_lot_sizes": {"RELIANCE": 500}}
    assert derivatives.gate(order, cfg, FIXED_TODAY) == []


def test_cash_orders_unchanged(good_order):
    o = Order.from_dict({**good_order, "segment": "EQ"})
    assert o.segment == "CASH" and o.validate() == [] and o.contract_id == "RELIANCE"
    assert not set(derivatives.FIELDS) & set(o.to_dict())
    assert o.key() == Order.from_dict(good_order).key()
    mislabeled = Order.from_dict({**good_order, "strike": 2400, "option_type": "CE"})
    assert "derivative fields need segment FUT or OPT" in mislabeled.validate()


def test_fingerprint_covers_contract():
    keys = {Order.from_dict({**OPT, **c}).key()
            for c in ({}, {"strike": 24100}, {"option_type": "PE"}, {"expiry": "2027-01-05"})}
    assert len(keys) == 4


@pytest.mark.parametrize("order,segment", [(OPT, "options"), (FUT, "futures")], ids=["opt", "fut"])
def test_valid_fno_ticket_and_paper_fill(order, segment, fno_cfg):
    res, v = check(order, fno_cfg)
    assert v["verdict"] == "PASS", v["reasons"]
    state = tickets.build(res, "paper", FIXED_TODAY, fno_cfg)
    text = tickets.render(state["tickets"][0], 1)
    assert f"{order['lots']} lot(s) x 65 = {order['qty']}" in text and "NIFTY 2026-12-29" in text
    assert f"(NFO, {order['segment']}, NRML)" in text and "net breakeven" in text
    tickets.approve(1, "yes", FIXED_TODAY, fno_cfg)
    ticket = tickets.approved_ticket(1, FIXED_TODAY, fno_cfg)
    broker = PaperBroker(starting_cash=10_000_000)
    fill = broker.place_order(ticket, ltp=order["price"] - 1, slippage_override_pct=0, today=FIXED_TODAY)
    assert fill.status == "filled"
    px = order["price"] - 1
    bought = charges_calc.calculate(segment, px, 0, order["qty"])
    assert fill.charges == pytest.approx(bought["total_charges"])
    assert bought["stt"] == 0
    cid = ticket.order.contract_id
    assert broker.load()["positions"][cid]["qty"] == order["qty"]

    sell = Order.from_dict({**order, "side": "SELL", "order_type": "MARKET", "price": None})
    out = ApprovedTicket(sell, sell.key(), FIXED_TODAY.isoformat(), "yes", "now")
    closed = broker.place_order(out, ltp=px, slippage_override_pct=0, today=FIXED_TODAY)
    sold = charges_calc.calculate(segment, 0, px, order["qty"])
    assert closed.charges == pytest.approx(sold["total_charges"])
    rate = 0.0015 if segment == "options" else 0.0005       # 2026 STT, sell side
    assert sold["stt"] == pytest.approx(px * order["qty"] * rate)
    assert cid not in broker.load()["positions"]


def test_broker_gate_is_independent_of_the_verdict(fno_cfg, cfg):
    res, _ = check(OPT, fno_cfg)                              # PASS, then F&O is switched off
    assert tickets.build(res, "paper", FIXED_TODAY, cfg)["tickets"][0]["status"] == "BLOCKED"
    tickets.build(res, "paper", FIXED_TODAY, fno_cfg)
    with pytest.raises(GateError, match="disabled in config"):
        tickets.approve(1, "yes", FIXED_TODAY, cfg)
    tickets.approve(1, "yes", FIXED_TODAY, fno_cfg)
    with pytest.raises(GateError, match="disabled in config"):
        tickets.approved_ticket(1, FIXED_TODAY, cfg)
    with pytest.raises(GateError, match="paper mode only"):
        tickets.approved_ticket(1, FIXED_TODAY, {**fno_cfg, "broker_mode": "groww_mcp"})


def test_groww_api_never_sends_fno():
    o = Order.from_dict(OPT)
    ticket = ApprovedTicket(o, o.key(), FIXED_TODAY.isoformat(), "yes", "now")
    with pytest.raises(GateError, match="paper mode only"):
        GrowwApiAdapter(object()).place_order(ticket, today=FIXED_TODAY)


def test_plan_to_derivative_order():
    plan = {"symbol": "sensex", "style": "swing", "segment": "opt", "expiry": "2027-01-07",
            "strike": 80000, "option_type": "pe", "entry": {"price": 300.0}, "stop": {"price": 250.0},
            "targets": [{"price": 420.0}]}
    o = Order.from_dict(plan_schema.plan_to_order(plan, 50, 25))
    assert (o.exchange, o.segment, o.product, o.lots, o.option_type) == ("BFO", "OPT", "NRML", 2, "PE")
    assert o.validate() == []
