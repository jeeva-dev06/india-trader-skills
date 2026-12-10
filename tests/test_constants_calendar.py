import datetime as dt

import pytest

from shared import india_constants as C
from shared import market_calendar as mc
from shared import symbols
from tests.conftest import FIXED_NOW


# ------------------------------------------------------------------ constants
def test_statutory_rates_2026():
    assert C.STT["delivery"] == {"buy": 0.001, "sell": 0.001}
    assert C.STT["intraday"]["sell"] == 0.00025
    assert C.STT["futures"]["sell"] == 0.0005
    assert C.STT["options"]["sell"] == 0.0015
    totals = {k: v + C.IPFT["NSE"] for k, v in C.EXCHANGE_TXN["NSE"].items()}
    assert totals == pytest.approx({"delivery": 0.0000307, "intraday": 0.0000307,
                                    "futures": 0.0000183, "options": 0.0003553})
    assert C.STAMP_DUTY_BUY == {"delivery": 0.00015, "intraday": 0.00003, "futures": 0.00002,
                                "options": 0.00003}
    assert C.SEBI_TURNOVER_FEE * C.CRORE == pytest.approx(10.0)
    assert C.GST_RATE == 0.18


def test_constants_are_read_only():
    with pytest.raises(TypeError):
        C.STT["delivery"] = {}


def test_freshness_warning():
    assert C.freshness_warning(C.LAST_VERIFIED_DATE) is None
    stale = C.LAST_VERIFIED_DATE + dt.timedelta(days=C.STALE_AFTER_DAYS + 1)
    assert "WARNING" in C.freshness_warning(stale)


def test_all_2026_weekday_holidays():
    expected = ["01-15", "01-26", "03-03", "03-26", "03-31", "04-03", "04-14", "05-01", "05-28",
                "06-26", "09-14", "10-02", "10-20", "11-10", "11-24", "12-25"]
    assert sorted(d.isoformat() for d in C.NSE_HOLIDAYS) == [f"2026-{x}" for x in expected]
    assert all(d.weekday() < 5 for d in C.NSE_HOLIDAYS)
    assert C.NSE_HOLIDAYS[dt.date(2026, 1, 15)].startswith("Maharashtra municipal")


def test_index_lot_sizes():
    assert dict(C.LOT_SIZES) == {"NIFTY": 65, "BANKNIFTY": 30, "FINNIFTY": 60, "MIDCPNIFTY": 120,
                                 "NIFTYNXT50": 25, "SENSEX": 20, "BANKEX": 30}
    assert C.lot_size("sensex", dt.date(2026, 12, 31)) == 20
    assert C.lot_size("SENSEX", dt.date(2027, 1, 7)) == 25
    assert C.lot_size("NIFTY", dt.date(2027, 1, 5)) == 65
    with pytest.raises(KeyError, match="36 stocks"):
        C.lot_size("RELIANCE", dt.date(2026, 12, 29))
    assert C.LAST_VERIFIED_DATE == dt.date(2026, 12, 10)


# ------------------------------------------------------------------ symbols
@pytest.mark.parametrize("raw,yahoo,exch", [
    ("RELIANCE", "RELIANCE.NS", "RELIANCE"),
    ("reliance.ns", "RELIANCE.NS", "RELIANCE"),
    ("500325.BO", "500325.BO", "500325"),
    ("NSE:HDFCBANK", "HDFCBANK.NS", "HDFCBANK"),
    ("BAJAJ-AUTO", "BAJAJ-AUTO.NS", "BAJAJ-AUTO"),
    ("M&M.NS", "M&M.NS", "M&M"),
    ("BSE_TCS", "TCS.BO", "TCS"),
])
def test_symbol_round_trip(raw, yahoo, exch):
    assert symbols.to_yahoo(raw) == yahoo
    assert symbols.to_exchange(raw) == exch


def test_dots_never_become_dashes():
    assert "-" not in symbols.to_yahoo("RELIANCE.NS")
    assert symbols.to_yahoo("RELIANCE.BO") == "RELIANCE.BO"


def test_index_and_groww_api_symbols():
    assert symbols.to_yahoo("NIFTY") == "^NSEI"
    assert symbols.to_groww_api("RELIANCE.NS") == "NSE_RELIANCE"


@pytest.mark.parametrize("bad", ["", "  ", "RELI ANCE", "$$$", "A" * 25])
def test_invalid_symbols(bad):
    with pytest.raises(symbols.SymbolError):
        symbols.parse(bad)


# ------------------------------------------------------------------ calendar
def test_holidays_and_trading_days():
    assert not mc.is_trading_day(dt.date(2026, 1, 15))       # municipal elections
    assert not mc.is_trading_day(dt.date(2026, 12, 25))
    assert not mc.is_trading_day(dt.date(2026, 12, 12))      # Saturday
    assert mc.is_trading_day(dt.date(2026, 12, 10))
    assert len(C.NSE_HOLIDAYS) == 16


def test_nifty_weekly_expiry_shifts_back_on_holiday():
    # Holi on Tue 3 Mar 2026 -> NIFTY weekly expiry on Mon 2 Mar
    e = mc.weekly_expiries("NIFTY", dt.date(2026, 3, 1), 1)[0]
    assert e["date"] == "2026-03-02" and e["shifted"] and e["reason"] == "Holi"


def test_sensex_weekly_expiry_thursday_shift():
    e = mc.weekly_expiries("SENSEX", dt.date(2026, 1, 12), 1)[0]
    assert e["nominal"] == "2026-01-15" and e["date"] == "2026-01-14"
    assert mc.weekly_expiries("SENSEX", dt.date(2026, 12, 7), 1)[0]["date"] == "2026-12-10"


def test_monthly_expiry_last_tuesday_holiday():
    assert mc.monthly_expiry("NIFTY", 2026, 3) == dt.date(2026, 3, 30)   # 31 Mar is Mahavir Jayanti
    assert mc.monthly_expiry("BANKNIFTY", 2026, 12) == dt.date(2026, 12, 29)
    assert mc.monthly_expiry("SENSEX", 2026, 12) == dt.date(2026, 12, 31)


def test_banknifty_has_monthly_only():
    out = mc.weekly_expiries("BANKNIFTY", dt.date(2026, 12, 1), 2)
    # last Tue of Jan 2027 is 26 Jan (Republic Day, fixed-date holiday) -> Monday 25 Jan
    assert [e["date"] for e in out] == ["2026-12-29", "2027-01-25"]
    assert out[0]["reason"] == "monthly contract"
    assert out[1]["calendar_known"] is False


def test_unknown_year_flagged():
    e = mc.weekly_expiries("NIFTY", dt.date(2027, 1, 25), 1)[0]
    assert e["calendar_known"] is False
    assert e["date"] == "2027-01-25"     # Tue 26 Jan 2027 Republic Day (fixed date) -> Monday


def test_settlement_t_plus_1_skips_holiday_and_weekend():
    assert mc.settlement_date(dt.date(2026, 12, 24)) == dt.date(2026, 12, 28)


def test_market_status_phases():
    assert mc.market_status(FIXED_NOW)["phase"] == "open"
    assert mc.market_status(FIXED_NOW.replace(hour=9, minute=5))["phase"] == "pre_open_order_entry"
    assert mc.market_status(FIXED_NOW.replace(hour=15, minute=45))["phase"] == "post_close"
    assert mc.market_status(dt.datetime(2026, 12, 25, 11, 0))["phase"] == "closed_holiday"
