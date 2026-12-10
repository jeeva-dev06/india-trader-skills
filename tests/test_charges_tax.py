import datetime as dt

import pytest

from shared import charges_calc as cc
from shared import tax_rules as tr


def test_delivery_round_trip_exact():
    r = cc.calculate("delivery", 1000, 1100, 100)
    assert r["brokerage"] == pytest.approx(40.0)            # ₹20 cap each side
    assert r["stt"] == pytest.approx(210.0)                 # 0.1% of 2,10,000
    assert r["exchange_txn"] + r["ipft"] == pytest.approx(6.447)
    assert r["sebi_fee"] == pytest.approx(0.21)
    assert r["stamp_duty"] == pytest.approx(15.0)
    assert r["dp_charges"] == pytest.approx(20.0)
    assert r["gst"] == pytest.approx(0.18 * (40 + 6.447 + 0.21 + 20))
    assert r["total_charges"] == pytest.approx(303.65526)
    assert r["net_pnl"] == pytest.approx(10000 - 303.65526)


@pytest.mark.parametrize("segment", ["delivery", "intraday"])
@pytest.mark.parametrize("value,expected", [(1000, 5.0), (4999, 5.0), (12000, 12.0),
                                            (20000, 20.0), (500000, 20.0)])
def test_groww_equity_brokerage_floor_and_cap(segment, value, expected):
    assert cc.order_brokerage(segment, value) == pytest.approx(expected)


def test_regulatory_cap_beats_floor_on_tiny_orders():
    assert cc.order_brokerage("delivery", 100) == pytest.approx(2.5)     # 2.5% of contract value


@pytest.mark.parametrize("segment,total_pct", [("delivery", 0.00307), ("intraday", 0.00307),
                                               ("futures", 0.00183), ("options", 0.03553)])
def test_nse_ipft_billed_once_and_in_gst_base(segment, total_pct):
    r = cc.calculate(segment, 1000, 1000, 10000)                         # turnover 2 crore
    assert r["ipft"] == pytest.approx(0.02)                              # ₹0.01 per crore
    assert r["exchange_txn"] + r["ipft"] == pytest.approx(r["turnover"] * total_pct / 100)
    gst_base = r["brokerage"] + r["exchange_txn"] + r["ipft"] + r["sebi_fee"] + r["dp_charges"]
    assert r["gst"] == pytest.approx(0.18 * gst_base)
    assert cc.calculate(segment, 1000, 1000, 10, exchange="BSE")["ipft"] == 0


def test_intraday_minimum_brokerage():
    r = cc.calculate("intraday", 100, 101, 10)
    assert r["brokerage"] == pytest.approx(10.0)            # ₹5 minimum each side
    assert r["dp_charges"] == 0
    assert r["total_charges"] == pytest.approx(12.1576866, rel=1e-6)


def test_options_premium_turnover():
    r = cc.calculate("options", 120, 150, 130)
    assert r["stt"] == pytest.approx(29.25)                 # 0.15% of sell premium
    assert r["exchange_txn"] + r["ipft"] == pytest.approx(12.47103)
    assert r["total_charges"] == pytest.approx(91.6752334, rel=1e-7)


def test_futures_flat_brokerage_and_stt():
    r = cc.calculate("futures", 25000, 25100, 65)
    assert r["brokerage"] == 40.0
    assert r["stt"] == pytest.approx(25100 * 65 * 0.0005)


def test_dp_free_below_100_and_buy_only_leg():
    assert cc.calculate("delivery", 10, 9, 5)["dp_charges"] == 0      # sell value ₹45
    r = cc.calculate("delivery", 1000, 0, 10)
    assert r["dp_charges"] == 0 and r["gross_pnl"] == 0


def test_breakeven_nets_zero():
    be = cc.breakeven_sell("delivery", 1000, 100)
    assert cc.calculate("delivery", 1000, be, 100)["net_pnl"] == pytest.approx(0, abs=1e-3)
    assert be > 1000
    bb = cc.breakeven_buyback("intraday", 1000, 50)
    assert cc.calculate("intraday", bb, 1000, 50)["net_pnl"] == pytest.approx(0, abs=1e-3)


def test_round_statutory():
    r = cc.calculate("delivery", 1000.5, 1100.25, 101, round_statutory=True)
    assert r["stt"] == float(round(r["stt"]))


@pytest.mark.parametrize("args", [("crypto", 1, 1, 1), ("delivery", -1, 1, 1), ("delivery", 1, 1, 0)])
def test_bad_inputs(args):
    with pytest.raises(ValueError):
        cc.calculate(*args)


def test_inr_grouping():
    assert cc.inr(1234567.5) == "₹12,34,567.50"
    assert cc.inr(-999) == "-₹999.00"


# ------------------------------------------------------------------ tax
def test_holding_period_boundary():
    assert tr.classify("delivery", dt.date(2025, 1, 10), dt.date(2026, 1, 10)) == "STCG"
    assert tr.classify("delivery", dt.date(2025, 1, 10), dt.date(2026, 1, 11)) == "LTCG"
    assert tr.classify("intraday") == "SPECULATIVE_BUSINESS"
    assert tr.classify("options") == "NON_SPECULATIVE_BUSINESS"


def test_capital_gains_tax_estimate():
    r = tr.estimate_capital_gains_tax(100000, 200000)
    assert r["stcg_tax"] == pytest.approx(20000)
    assert r["taxable_ltcg"] == pytest.approx(75000)
    assert r["ltcg_tax"] == pytest.approx(9375)
    assert r["total_tax"] == pytest.approx(30550)


def test_fno_loss_never_against_salary():
    r = tr.set_off({"NON_SPECULATIVE_BUSINESS": -50000, "SALARY": 1_000_000, "STCG": 20000})
    assert r["after_set_off"]["SALARY"] == 1_000_000
    assert r["after_set_off"]["STCG"] == 0
    assert r["carry_forward"]["NON_SPECULATIVE_BUSINESS"] == {"amount": 30000, "years": 8}


def test_speculative_loss_only_against_speculative():
    r = tr.set_off({"SPECULATIVE_BUSINESS": -10000, "STCG": 50000})
    assert r["after_set_off"]["STCG"] == 50000
    assert r["carry_forward"]["SPECULATIVE_BUSINESS"]["years"] == 4


def test_ltcl_only_against_ltcg_stcl_against_both():
    r = tr.set_off({"LTCG": -5000, "STCG": 8000})
    assert r["after_set_off"]["STCG"] == 8000
    r2 = tr.set_off({"STCG": -5000, "LTCG": 8000})
    assert r2["after_set_off"]["LTCG"] == 3000


def test_financial_year():
    assert tr.financial_year(dt.date(2026, 3, 31)) == "FY2025-26"
    assert tr.financial_year(dt.date(2026, 4, 1)) == "FY2026-27"
