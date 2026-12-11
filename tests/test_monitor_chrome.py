"""Exit monitor statuses and the Chrome-assisted order guardrails."""
import datetime as dt
import json
import os
import subprocess
import sys

import pytest

from shared import journal, position_monitor as pm, tickets, workspace
from shared.brokers import groww_chrome
from shared.brokers.base import GateError, Order
from shared.india_constants import IST
from shared.workspace import DEFAULT_CONFIG
from tests.conftest import ROOT

NOW = dt.datetime(2026, 12, 11, 11, 0, tzinfo=IST)
CFG = dict(DEFAULT_CONFIG)


def trade(**kw):
    base = {"id": "T1", "symbol": "ABC", "product": "CNC", "qty": 10, "initial_qty": 10, "entry_price": 100.0,
            "entry_date": "2026-12-10", "stop": 95.0, "initial_stop": 95.0, "targets": [115.0, 120.0],
            "exit_pcts": [50, 50], "atr": 2.0, "trail": {"method": "chandelier", "atr_mult": 3.0,
            "activate_at_r": 1.0}, "time_stop_days": 15, "highest": 100.0, "mode": "groww_chrome"}
    return {**base, **kw}


@pytest.mark.parametrize("kw,ltp,status,sell", [
    ({}, 101, "HOLD", 0),
    ({}, 94.9, "EXIT_STOP", 10),
    ({}, 108, "TRAIL_STOP", 0),
    ({}, 116, "EXIT_TARGET", 5),
    ({}, 121, "EXIT_TARGET", 10),
    ({"qty": 1, "initial_qty": 1}, 116, "EXIT_TARGET", 1),
    ({"entry_date": "2026-11-12"}, 101, "EXIT_TIME", 10),
    ({"highest": 114.0}, 107, "EXIT_STOP", 10),                  # fell back through the trail
])
def test_statuses(kw, ltp, status, sell):
    r = pm.evaluate(trade(**kw), ltp, NOW, CFG)
    assert (r["status"], r["sell_qty"]) == (status, sell), r["reason"]


def test_trail_only_ratchets_up_and_breakeven_after_target_one():
    r = pm.evaluate(trade(), 108, NOW, CFG)
    assert r["new_stop"] == 102.0                              # 108 - 3 x 2
    assert pm.evaluate(trade(stop=104.0, highest=108.0), 107, NOW, CFG)["status"] == "HOLD"
    booked = pm.evaluate(trade(qty=5, trail={"method": "none"}), 103, NOW, CFG)
    assert booked["status"] == "TRAIL_STOP" and booked["new_stop"] == 100.0


def test_intraday_time_exit_at_1505():
    mis = trade(product="MIS", entry_date="2026-12-11")
    assert pm.evaluate(mis, 101, NOW.replace(hour=15, minute=4), CFG)["status"] == "HOLD"
    assert pm.evaluate(mis, 101, NOW.replace(hour=15, minute=5), CFG)["status"] == "EXIT_TIME"


def open_one(**kw):
    order = {"symbol": "ABC", "product": "CNC", "stop_loss": 95.0, "target": 115.0, **kw}
    return journal.add_open_trade(order, 100.0, 10, "groww_chrome", when=NOW - dt.timedelta(days=1))


def live(ltp=94.0, holdings=None, as_of=NOW):
    return {"as_of": as_of.isoformat(), "quotes": {"ABC": ltp},
            "holdings": {"ABC": 10} if holdings is None else holdings, "positions": {}}


def test_run_writes_sell_order_capped_to_what_the_broker_holds():
    open_one()
    out = pm.run(live(holdings={"ABC": 4}), CFG, NOW)
    assert out["exit_orders"][0]["qty"] == 4 and out["exit_orders"][0]["side"] == "SELL"
    assert any("broker shows 4" in w for w in out["warnings"])
    saved = workspace.read_json(workspace.output_path("orders"))
    assert saved["orders"] == out["exit_orders"]


def test_run_never_sells_what_is_not_held():
    open_one()
    assert pm.run(live(holdings={}), CFG, NOW)["exit_orders"] == []


def test_run_refuses_stale_or_incomplete_snapshot():
    open_one()
    with pytest.raises(pm.MonitorError, match="minutes old"):
        pm.run(live(as_of=NOW - dt.timedelta(minutes=20)), CFG, NOW)
    with pytest.raises(pm.MonitorError, match="holdings"):
        pm.run({"as_of": NOW.isoformat(), "quotes": {"ABC": 94}}, CFG, NOW)


def test_run_saves_the_raised_stop_and_closing_moves_it_to_the_journal():
    t = open_one()
    journal.update_open(t["id"], {"atr": 2.0, "trail": {"method": "chandelier"}})
    pm.run(live(108), CFG, NOW)
    assert journal.open_trades()[0]["stop"] == 102.0
    closed = journal.close_open("ABC", "CNC", 10, 108.0, "groww_chrome", NOW)
    assert closed[0]["net_pnl"] < 80 and journal.open_trades() == []


def ticket(**order):
    o = {"symbol": "LT", "side": "BUY", "qty": 3, "order_type": "LIMIT", "price": 4113.0, "product": "CNC",
         "stop_loss": 4008.16, "target": 4500.0, "setup": "pullback_to_ema20", **order}
    return {"index": 1, "order": o, "fingerprint": Order.from_dict(o).key(), "status": "READY",
            "verdict_at": NOW.isoformat(), "metrics": {}}


def test_payload_stops_before_the_final_button():
    p = groww_chrome.build_payload(ticket(), CFG, "larsen-toubro-ltd", NOW)
    assert p["url"] == "https://groww.in/stocks/larsen-toubro-ltd"
    assert (p["product_label"], p["quantity"], p["limit_price"]) == ("Delivery", 3, 4113.0)
    assert p["final_submit"] == "USER_CLICKS_ONLY" and p["steps"][-1].startswith("STOP")
    assert p["protective_order"]["trigger_price"] == 4008.1
    assert not any(w in p["highlight_function"] for w in ("click", "submit", "dispatch", ".value"))
    assert any("password" in n for n in p["never"])


def test_sell_payload_reminds_about_ddpi_and_the_old_stop():
    p = groww_chrome.build_payload(ticket(side="SELL", stop_loss=None, target=None), CFG, None, NOW)
    text = " ".join(p["summary"]["reminders"])
    assert "DDPI" in text and "cancel the existing GTT" in text and p["protective_order"] is None


@pytest.mark.parametrize("change,why", [
    ({"status": "BLOCKED"}, "fresh ind-risk PASS"),
    ({"verdict_at": (NOW - dt.timedelta(minutes=30)).isoformat()}, "too old"),
    ({"fingerprint": "0" * 16}, "changed after"),
])
def test_payload_needs_a_fresh_pass_for_this_exact_order(change, why):
    with pytest.raises(GateError, match=why):
        groww_chrome.build_payload({**ticket(), **change}, CFG, None, NOW)


def test_payload_refuses_market_orders_and_foreign_pages():
    with pytest.raises(GateError, match="LIMIT"):
        groww_chrome.build_payload(ticket(order_type="MARKET"), CFG, None, NOW)
    with pytest.raises(GateError, match="slug"):
        groww_chrome.build_payload(ticket(), CFG, "../../login", NOW)
    good = groww_chrome.build_payload(ticket(), CFG, None, NOW)
    for bad in ({"url": "https://groww.in.example.com/x"}, {"final_submit": "AGENT"}, {"quantity": 0}):
        assert groww_chrome.validate_payload({**good, **bad})


@pytest.mark.parametrize("reply,ok", [("filled at 4113", True), ("done, bought it", True), ("yes", False),
                                      ("not filled yet", False), ("it didn't get executed", False)])
def test_fill_needs_a_plain_confirmation(reply, ok):
    workspace.write_json(workspace.output_path("tickets"),
                         {"tickets": [{**ticket(), "status": "PREPARED"}], "log": []})
    if ok:
        assert tickets.confirm_fill(1, reply)["index"] == 1
    else:
        with pytest.raises(GateError):
            tickets.confirm_fill(1, reply)


def run_script(*args, env):
    return subprocess.run([sys.executable, *args], capture_output=True, text=True, cwd=ROOT, env=env,
                          encoding="utf-8")


def test_chrome_mode_round_trip_through_the_scripts(tmp_home):
    env = {**os.environ, "INDIA_TRADER_HOME": str(tmp_home), "PYTHONIOENCODING": "utf-8"}
    out = tmp_home / "outputs"
    workspace.write_json(tmp_home / "config.json", {"broker_mode": "groww_chrome", "capital_inr": 500000})
    workspace.write_json(tmp_home / "portfolio.json", {"cash": 500000, "positions": {}})
    workspace.write_json(out / "market_snapshot.json", {"ABC": {"ltp": 500, "prev_close": 500, "mcap_cr": 90000,
                         "avg_traded_value_cr": 300, "sector": "X", "circuit_band_pct": "No Band"}})
    workspace.write_json(out / "plan.json", {"symbol": "ABC", "side": "BUY", "style": "swing", "atr": 8.0,
                         "entry": {"price": 500.0}, "stop": {"price": 480.0}, "session": {"budget_inr": 200000.0},
                         "targets": [{"price": 560.0, "exit_pct": 50}, {"price": 580.0, "exit_pct": 50}],
                         "trail": {"method": "chandelier"}, "time_stop_days": 15, "setup": "pullback"})
    r = run_script("skills/ind-budget/scripts/size.py", "plan", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    sized = json.loads((out / "orders.json").read_text(encoding="utf-8"))
    assert sized["capital_inr"] == 200000 and sized["session"]["budget_inr"] == 200000
    r = run_script("skills/ind-risk/scripts/check.py", env=env)
    assert r.returncode == 0 and "session budget ₹200,000" in r.stdout, r.stdout + r.stderr
    broker = "skills/ind-broker/scripts/broker.py"
    assert run_script(broker, "show", env=env).returncode == 0
    r = run_script(broker, "execute", "--index", "1", env=env)
    assert r.returncode == 1 and "never executes" in r.stderr
    r = run_script(broker, "fill", "--index", "1", "--price", "500", "--qty", "1", "--reply", "filled", env=env)
    assert r.returncode == 1 and "not PREPARED" in r.stderr
    r = run_script(broker, "chrome", "--index", "1", env=env)
    assert r.returncode == 0, r.stderr
    qty = json.loads(r.stdout)["quantity"]
    r = run_script(broker, "fill", "--index", "1", "--price", "500", "--qty", str(qty), "--reply", "filled", env=env)
    assert r.returncode == 0, r.stderr
    saved = json.loads((tmp_home / "journal.json").read_text(encoding="utf-8"))["open"][0]
    assert (saved["stop"], saved["targets"], saved["atr"]) == (480.0, [560.0, 580.0], 8.0)
    r = run_script(broker, "journal", "review", env=env)
    assert json.loads(r.stdout)["rule_breaks"] == []
