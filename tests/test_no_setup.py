"""An entry with no chart setup is blocked, however good its reward:risk looks."""
import datetime as dt

import pytest

from shared import plan_schema, risk_engine, tickets, workspace
from shared.brokers.base import GateError, Order
from shared.india_constants import IST

NOW = dt.datetime(2026, 12, 10, 10, 30, tzinfo=IST)


def check(order, cfg, market, positions=None):
    return risk_engine.evaluate([order], cfg, {"cash": cfg["capital_inr"], "positions": positions or {}},
                                market, {}, NOW)["verdicts"][0]


@pytest.mark.parametrize("change", [{"setup": None}, {"setup": "none"}, {"setup": " NONE "}, {"setup": ""},
                                    {"setup": "pullback_to_ema20", "study_only": True}])
def test_no_setup_blocks_even_with_reward_risk_above_two(change, cfg, good_order, good_market):
    good = check({**good_order, "target": 2650.0}, cfg, good_market)
    assert good["verdict"] == "PASS" and good["metrics"]["net_rr"] > 2.0
    bad = check({**good_order, "target": 2650.0, **change}, cfg, good_market)
    assert bad["metrics"]["net_rr"] > 2.0
    assert bad["verdict"] == "BLOCK" and len(bad["reasons"]) == 1
    assert bad["reasons"][0].startswith("no_setup:")


def test_study_plan_stays_study_only_in_the_order():
    plan = {"symbol": "TATASTEEL", "style": "swing", "setup": "none", "unaligned": True,
            "entry": {"price": 162.16}, "stop": {"price": 155.69}, "targets": [{"price": 180.98}]}
    order = Order.from_dict(plan_schema.plan_to_order(plan, 92))
    assert order.study_only and order.setup == "none"
    assert order.key() != Order.from_dict({**order.to_dict(), "study_only": False}).key()


def test_exit_needs_no_setup(cfg, good_market):
    sell = {"symbol": "RELIANCE", "side": "SELL", "qty": 10, "order_type": "LIMIT", "price": 2450.0}
    assert check(sell, cfg, good_market, {"RELIANCE": {"qty": 10, "avg_price": 2400}})["verdict"] == "PASS"


def test_broker_refuses_a_pass_that_has_no_setup(cfg, good_order, tmp_home):
    order = {**good_order, "setup": "none"}
    key = Order.from_dict(order).key()
    verdict = {"date": NOW.date().isoformat(), "generated_at": NOW.isoformat(), "verdicts": [
        {"index": 1, "order": order, "fingerprint": key, "verdict": "PASS", "reasons": []}]}
    t = tickets.build(verdict, "paper", NOW.date(), cfg)["tickets"][0]
    assert t["status"] == "BLOCKED" and t["reasons"][0].startswith("no_setup:")
    with pytest.raises(GateError):
        tickets.approve(1, "yes", NOW.date(), cfg)
    # a ticket file written before this rule existed is refused too
    workspace.write_json(workspace.output_path("tickets"), {"log": [], "tickets": [
        {**t, "status": "APPROVED", "approval_reply": "yes", "approved_at": NOW.isoformat()}]})
    with pytest.raises(GateError, match="no_setup"):
        tickets.approved_ticket(1, NOW.date(), cfg)
