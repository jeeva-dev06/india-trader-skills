import pytest

from shared import journal, research, workspace
from tests.conftest import FIXED_TODAY, make_bars

GOOD_ROW = {"symbol": "GOODCO", "mcap_cr": 5000, "avg_traded_value_cr": 20, "pe": 20, "industry_pe": 25,
            "roce": 22, "roe": 18, "debt_to_equity": 0.3, "sales_growth_3y": 15, "profit_growth_3y": 18,
            "promoter_pledge_pct": 0, "promoter_holding": 55, "close": 500, "ema200": 450, "sector": "FMCG"}


def test_regime_risk_on_and_off():
    up = make_bars(260, drift=0.002)
    r = research.market_regime(up, vix=12, fii_net_cr=[500] * 10, gift_nifty_premium_pct=0.5)
    assert r["regime"] == "risk_on" and r["exposure_multiplier"] == 1.0
    down = make_bars(260, drift=-0.003)
    r2 = research.market_regime(down, vix=26, fii_net_cr=[-900] * 10)
    assert r2["regime"] == "risk_off" and r2["exposure_multiplier"] == 0.3
    with pytest.raises(ValueError):
        research.market_regime(up[:50])


def test_screen_hygiene_and_unknown_fundamentals():
    tiny = {**GOOD_ROW, "symbol": "TINY", "mcap_cr": 300}
    pledged = {**GOOD_ROW, "symbol": "PLEDGE", "promoter_pledge_pct": 40}
    missing = {k: v for k, v in GOOD_ROW.items() if k != "roce"} | {"symbol": "NOROCE"}
    asm = {**GOOD_ROW, "symbol": "ASMCO", "surveillance": ["ASM"]}
    bank = {**GOOD_ROW, "symbol": "BANKCO", "debt_to_equity": 8, "is_financial": True}
    res = research.screen([GOOD_ROW, tiny, pledged, missing, asm, bank])
    assert [p["symbol"] for p in res["passed"]] == sorted(["BANKCO", "GOODCO", "NOROCE"])
    failed = {f["symbol"]: " ".join(f["reasons"]) for f in res["failed"]}
    assert "hygiene" in failed["TINY"] and "pledge" in failed["PLEDGE"]
    assert "surveillance" in failed["ASMCO"]
    assert next(p for p in res["passed"] if p["symbol"] == "NOROCE")["unverified"] == ["roce"]


def test_red_flags():
    clean = research.red_flags({"symbol": "OK", "promoter_pledge_pct": 0, "cfo_3y_cr": 900, "pat_3y_cr": 1000,
                                "debt_to_equity": 0.2, "interest_coverage": 9})
    assert clean["verdict"] == "clean"
    bad = research.red_flags({"symbol": "BAD", "promoter_pledge_pct": 60, "auditor_resigned": True,
                              "promoter_holding_history": [60, 58, 55], "cfo_3y_cr": 200, "pat_3y_cr": 1000})
    assert bad["verdict"] == "avoid" and bad["red"] >= 3


def test_smart_money():
    deals = [{"date": "2026-11-20", "symbol": "XYZ", "client": "Big Fund MF", "side": "BUY", "qty": 1e6, "price": 100},
             {"date": "2025-01-01", "symbol": "XYZ", "client": "Old", "side": "SELL", "qty": 1e9, "price": 100}]
    insider = [{"date": "2026-11-25", "symbol": "XYZ", "mode": "Market Purchase", "value_inr": 5e7}]
    r = research.smart_money("xyz", deals, insider, FIXED_TODAY, watch_entities=["big fund"])
    assert r["signal"] == "accumulation" and r["net_bulk_block_cr"] == pytest.approx(10.0)
    assert r["watched_entities"][0]["client"] == "Big Fund MF"
    p = research.smart_money("XYZ", [], [{"date": "2026-12-01", "symbol": "XYZ", "mode": "Pledge creation",
                                          "value_inr": 0}], FIXED_TODAY)
    assert p["new_pledges"] == 1 and p["signal"] == "distribution"


def test_event_risk():
    ann = [{"date": "2026-12-08", "symbol": "XYZ", "category": "Credit Rating", "subject": "Downgrade"}]
    ev = [{"date": "2026-12-15", "symbol": "XYZ", "event": "Financial Results Q3"}]
    r = research.event_risk(ann, ev, "XYZ", FIXED_TODAY)
    assert r["event_risk"] == "high" and r["recent_high_impact"] and r["upcoming"]
    assert research.event_risk([], [], "XYZ", FIXED_TODAY)["event_risk"] == "low"


def test_journal_and_fy_summary():
    journal.add_closed_trade("abc", "delivery", 10, 100, 150, "2026-05-01", "2026-06-01", 50)
    journal.add_closed_trade("abc", "intraday", 10, 100, 90, "2026-06-02", "2026-06-02", 10)
    journal.add_closed_trade("def", "delivery", 10, 100, 120, "2025-01-01", "2026-07-01", 20)
    s = journal.fy_summary("FY2026-27")
    assert s["trades"] == 3
    assert s["by_head"]["STCG"] == pytest.approx(450) and s["by_head"]["LTCG"] == pytest.approx(180)
    assert s["by_head"]["SPECULATIVE_BUSINESS"] == pytest.approx(-110)
    assert s["set_off"]["after_set_off"]["STCG"] == pytest.approx(450)      # speculative loss not offset
    assert s["capital_gains_tax_estimate"]["ltcg_tax"] == 0


def test_config_validation(tmp_home):
    assert workspace.load_config()["broker_mode"] == "paper"
    workspace.write_json(tmp_home / "config.json", {"broker_mode": "yolo"})
    with pytest.raises(workspace.ConfigError):
        workspace.load_config()
    workspace.write_json(tmp_home / "config.json", {"groww_api_key": "x"})
    with pytest.raises(workspace.ConfigError, match="credentials"):
        workspace.load_config()
    workspace.write_json(tmp_home / "config.json", {"max_risk_pct_per_trade": 9})
    with pytest.raises(workspace.ConfigError):
        workspace.load_config()


def test_fingerprint_stable():
    assert workspace.fingerprint({"a": 1, "b": 2}) == workspace.fingerprint({"b": 2, "a": 1})
