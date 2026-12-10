import json

from shared import journal, review


def test_trade_stats_expectancy_and_drawdown():
    trades = [{"net_pnl": p, "sell_date": f"2026-12-0{i}"} for i, p in enumerate([1000, -400, -800, 500], 1)]
    s = review.trade_stats(trades, 100000)
    assert (s["closed_trades"], s["net_pnl"], s["win_rate_pct"]) == (4, 300, 50.0)
    assert (s["expectancy_inr"], s["max_drawdown_inr"], s["max_drawdown_pct_of_capital"]) == (75, 1200, 1.2)
    assert review.trade_stats([], 100000)["expectancy_inr"] is None


def test_review_flags_orders_without_approval(tmp_home):
    journal.add_closed_trade("TCS", "delivery", 1, 100, 110, "2026-12-01", "2026-12-08", 1.0)
    order = {"symbol": "TCS", "price": 100.0, "qty": 1}
    ledger = {"orders": [{"order_id": "A", "order": order, "approval_reply": "yes", "ticket_index": 1},
                         {"order_id": "B", "order": order, "approval_reply": "ok", "ticket_index": 1}],
              "fills": [{"order_id": "A", "side": "BUY", "price": 100.1, "slippage": 0.0005}]}
    (tmp_home / "paper_ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    res = review.review()
    assert res["slippage"]["fill_vs_limit_pct"] == 0.1 and res["slippage"]["modelled_pct"] == 0.05
    assert len(res["rule_breaks"]) == 1 and res["rule_breaks"][0].startswith("B:")
    gate = res["promotion_gate"]
    assert not gate["closed_trades_ok"] and not gate["no_rule_breaks"]
    log = [{"event": "result", "status": "filled", "index": 2, "at": "2026-12-10T10:00:00"}]
    assert "without an approval" in review.rule_breaks({}, log)[0]
