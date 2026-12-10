import datetime as dt
import json

import pytest

from shared import bhavcopy, charges_calc, data_provider, research, risk_engine, sizing, technical
from shared.brokers import mcp_check


def days(n, start=dt.date(2026, 1, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def bar(date, close=100.0):
    return {"date": date, "open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 1000}


def test_only_eq_rows_survive():
    rows = [{"date": "2026-01-02", "series": "EQ", "close": 100},
            {"date": "2026-01-02", "series": "T0", "close": 101},
            {"date": "2026-01-05", "series": "ND", "close": 1220},
            {"date": "2026-01-06", "series": "BE", "close": 99},
            {"date": "2026-01-07", "close": 98},
            {"date": "2026-01-01", "series": "EQ", "close": 97}]
    assert [(r["date"], r["close"]) for r in bhavcopy.eq_rows(rows)] == [("2026-01-01", 97), ("2026-01-02", 100)]


def test_gap_flagged_and_long_gap_cuts_the_series():
    cal = days(100)
    bars = [bar(d) for i, d in enumerate(cal) if i != 10 and not 20 <= i < 25]
    q = bhavcopy.check_series(bars, cal)
    assert [(f["sessions"], f["blocking"]) for f in q["flags"]] == [(1, False), (5, True)]
    assert q["usable_from"] == cal[25]
    usable, report = bhavcopy.gate(bars, q)
    assert usable[0]["date"] == cal[25] and report["bars_dropped"] == len(bars) - len(usable)


def test_missing_latest_sessions_refused():
    cal = days(100)
    bars = [bar(d) for d in cal[:-4]]
    with pytest.raises(bhavcopy.BhavcopyError, match="latest sessions"):
        bhavcopy.gate(bars, bhavcopy.check_series(bars, cal))


def test_split_drop_flagged_and_adjustment_clears_it():
    cal = days(100)
    raw = [bar(d, 200.0 if i < 70 else 100.0) for i, d in enumerate(cal)]
    q = bhavcopy.check_series(raw, cal)
    assert q["flags"] == [{"type": "drop", "date": cal[70], "pct": -50.0, "blocking": True}]
    with pytest.raises(bhavcopy.BhavcopyError, match="clean bars"):
        bhavcopy.gate(raw)
    fixed, applied = bhavcopy.adjust(raw, [{"exDate": cal[70], "purpose": "Bonus 1:1", "adjustmentFactor": 0.5}],
                                     cal[-1])
    assert applied and not bhavcopy.check_series(fixed, cal)["flags"]
    assert not bhavcopy.check_series([bar("a", 100), bar("b", 66)])["flags"]      # -34% is not flagged


def test_skills_cannot_load_a_split_series(tmp_path):
    p = tmp_path / "X.json"
    p.write_text(json.dumps({"bars": [bar(d, 200.0 if i < 70 else 100.0) for i, d in enumerate(days(100))]}),
                 encoding="utf-8")
    with pytest.raises(data_provider.DataError, match="clean bars"):
        data_provider.get_bars("X", file=str(p))


def test_fetch_writes_eq_only_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("INDIA_TRADER_HOME", str(tmp_path))
    cal = days(70)

    class Fake:
        def call(self, tool, args):
            if tool == "get_corporate_actions":
                return {"actions": []}
            rows = [dict(bar(d), series="EQ", totalTradedValue=1e8, prevClose=100) for d in cal]
            rows.append(dict(bar(cal[-1], 1200), series="ND"))
            return {"data": rows, "next_end_date": "2099-01-01"}

    rep = bhavcopy.fetch(["ABC"], client=Fake(), today=cal[-1])
    assert rep["ABC"]["bars"] == 70 and rep["ABC"]["non_eq_rows_dropped"] == 1
    saved = json.loads((tmp_path / "cache" / "ABC_1d.json").read_text(encoding="utf-8"))
    assert max(b["close"] for b in saved["bars"]) == 100


def test_client_refuses_other_tools():
    with pytest.raises(bhavcopy.BhavcopyError):
        bhavcopy.NseClient.call(object(), "place_order", {})


CFG = {"capital_inr": 100000, "max_risk_pct_per_trade": 1.0, "cash_buffer_pct": 20.0, "max_position_pct": 15.0,
       "max_sector_pct": 30.0, "max_order_inr": 150000, "min_order_inr": 1000, "charge_drag_warn_pct": 15.0}


def test_charge_drag_warning():
    tight = sizing.size_position(1000, 995, CFG, 100000, target=1010)
    assert tight["charge_drag_pct"] > 15 and "charge_drag_warning" in tight
    assert tight["net_rr"] < tight["gross_rr"] == 2.0
    wide = sizing.size_position(1000, 900, CFG, 100000, target=1200)
    assert wide["charge_drag_pct"] < 15 and "charge_drag_warning" not in wide


def test_reward_risk_matches_risk_engine_formula():
    rr = charges_calc.reward_risk("delivery", 1000, 950, 1100, 10)
    win = charges_calc.calculate("delivery", 1000, 1100, 10)["total_charges"]
    loss = charges_calc.calculate("delivery", 1000, 950, 10)["total_charges"]
    assert rr["net_rr"] == round((1000 - win) / (500 + loss), 3)


def test_targets_never_pass_resistance():
    d = {"levels": [{"price": 108.0, "touches": 3}], "last_swing_high": 106.0, "high20": 106.2}
    t = technical.anchored_targets(d, 100.0, 5.0, (2.0, 3.0))
    assert [(x["price"], x["basis"]) for x in t] == [(106.0, "resistance"), (108.0, "resistance")]
    only = technical.anchored_targets({"levels": [], "last_swing_high": 104.0}, 100.0, 5.0, (2.0, 3.0))
    assert [x["price"] for x in only] == [104.0]
    clear = technical.anchored_targets({"levels": []}, 100.0, 5.0, (2.0, 3.0))
    assert [x["price"] for x in clear] == [110.0, 115.0]


@pytest.mark.parametrize("raw,expected", [("No Band", (None, True)), ("20", (20.0, False)), (5, (5.0, False)),
                                          (None, (None, False)), ("-", (None, False))])
def test_parse_band(raw, expected):
    assert risk_engine.parse_band(raw) == expected


def test_groww_inventory_is_read_only():
    rep = mcp_check.report()
    assert rep["tool_count"] == len(set(rep["tools"])) == 31
    assert rep["mode_hint"] == "read_only" and rep["execution"] == "ticket_only"


def test_plan_first_target_is_3r_and_still_capped():
    tech = {"daily": {"close": 100.0, "atr14": 2.0, "last_swing_low": 97.0, "levels": []},
            "weekly": {}, "intraday": {}}
    clear = technical.build_plan("X", tech)
    assert [t["r"] for t in clear["targets"]] == [3.0, 4.0]
    tech["daily"]["last_swing_high"] = 105.0
    capped = technical.build_plan("X", tech)["targets"]
    assert [(t["price"], t["basis"]) for t in capped] == [(105.0, "resistance")]


def test_screen_unknown_fundamentals_do_not_fail_but_market_data_does():
    row = {"symbol": "A", "mcap_cr": 5000, "avg_traded_value_cr": 50, "close": 110, "ema200": 100}
    res = research.screen([row, dict(row, symbol="B", ema200=None), dict(row, symbol="C", close=90),
                           dict(row, symbol="D", avg_traded_value_cr=1), dict(row, symbol="E", roe=2)])
    assert [p["symbol"] for p in res["passed"]] == ["A"]
    assert {"roce", "promoter_pledge_pct", "pe_vs_industry"} <= set(res["passed"][0]["unverified"])
    assert sorted(f["symbol"] for f in res["failed"]) == ["B", "C", "D", "E"]
