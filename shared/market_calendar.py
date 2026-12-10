"""NSE/BSE trading calendar: trading days, holiday-adjusted expiries, session status, settlement."""
from __future__ import annotations

import calendar
import datetime as dt

from .india_constants import (
    FIXED_DATE_HOLIDAYS, HOLIDAY_YEARS_KNOWN, INDEX_EXCHANGE, IST, MARKET_CLOSE, MARKET_OPEN,
    MONTHLY_EXPIRY_WEEKDAY, NSE_HOLIDAYS, POST_CLOSE_END, PRE_OPEN_ORDER_END, PRE_OPEN_START,
    WEEKLY_EXPIRY_WEEKDAY,
)


def calendar_known(year: int) -> bool:
    """True when the exchange's holiday list for `year` is loaded in india_constants."""
    return year in HOLIDAY_YEARS_KNOWN


def holiday_name(day: dt.date) -> str | None:
    if day in NSE_HOLIDAYS:
        return NSE_HOLIDAYS[day]
    if not calendar_known(day.year) and (day.month, day.day) in FIXED_DATE_HOLIDAYS:
        return "fixed-date national holiday (holiday list for this year not loaded)"
    return None


def is_trading_day(day: dt.date) -> bool:
    return day.weekday() < 5 and holiday_name(day) is None


def previous_trading_day(day: dt.date) -> dt.date:
    d = day - dt.timedelta(days=1)
    while not is_trading_day(d):
        d -= dt.timedelta(days=1)
    return d


def next_trading_day(day: dt.date) -> dt.date:
    d = day + dt.timedelta(days=1)
    while not is_trading_day(d):
        d += dt.timedelta(days=1)
    return d


def on_or_before_trading_day(day: dt.date) -> dt.date:
    return day if is_trading_day(day) else previous_trading_day(day)


def settlement_date(trade_day: dt.date, cycle_days: int = 1) -> dt.date:
    """T+1 by default: the n-th trading day after the trade date."""
    d = trade_day
    for _ in range(cycle_days):
        d = next_trading_day(d)
    return d


def _index_key(index: str) -> str:
    key = index.strip().upper().replace(" ", "")
    if key == "NIFTY50":
        key = "NIFTY"
    if key not in INDEX_EXCHANGE:
        raise ValueError(f"unknown index {index!r}; known: {', '.join(INDEX_EXCHANGE)}")
    return key


def monthly_expiry(index: str, year: int, month: int) -> dt.date:
    """Last Tuesday (NSE) / last Thursday (BSE) of the month, moved back on a holiday."""
    exchange = INDEX_EXCHANGE[_index_key(index)]
    weekday = MONTHLY_EXPIRY_WEEKDAY[exchange]
    last = dt.date(year, month, calendar.monthrange(year, month)[1])
    while last.weekday() != weekday:
        last -= dt.timedelta(days=1)
    return on_or_before_trading_day(last)


def weekly_expiries(index: str, start: dt.date, count: int = 4) -> list[dict]:
    """Next `count` weekly expiries on or after `start` (NIFTY Tuesday, SENSEX Thursday).

    Each item: {"date", "nominal", "shifted", "reason", "calendar_known"}.
    Indices without a weekly contract (BANKNIFTY etc.) fall back to monthly expiries.
    """
    key = _index_key(index)
    out: list[dict] = []
    if key not in WEEKLY_EXPIRY_WEEKDAY:
        y, m = start.year, start.month
        while len(out) < count:
            nominal_last = monthly_expiry(key, y, m)
            if nominal_last >= start:
                out.append({"date": nominal_last.isoformat(), "nominal": nominal_last.isoformat(),
                            "shifted": False, "reason": "monthly contract",
                            "calendar_known": calendar_known(y)})
            m += 1
            if m == 13:
                y, m = y + 1, 1
        return out
    weekday = WEEKLY_EXPIRY_WEEKDAY[key]
    nominal = start + dt.timedelta(days=(weekday - start.weekday()) % 7)
    while len(out) < count:
        actual = on_or_before_trading_day(nominal)
        if actual >= start:
            out.append({"date": actual.isoformat(), "nominal": nominal.isoformat(),
                        "shifted": actual != nominal,
                        "reason": holiday_name(nominal) if actual != nominal else None,
                        "calendar_known": calendar_known(nominal.year)})
        nominal += dt.timedelta(days=7)
    return out


def now_ist() -> dt.datetime:
    return dt.datetime.now(IST)


def market_status(at: dt.datetime | None = None) -> dict:
    """Session phase at `at` (IST). Naive datetimes are treated as IST."""
    at = at or now_ist()
    if at.tzinfo is None:
        at = at.replace(tzinfo=IST)
    at = at.astimezone(IST)
    day, t = at.date(), at.time()
    if not is_trading_day(day):
        phase = "closed_holiday" if day.weekday() < 5 else "closed_weekend"
    elif PRE_OPEN_START <= t < PRE_OPEN_ORDER_END:
        phase = "pre_open_order_entry"
    elif PRE_OPEN_ORDER_END <= t < MARKET_OPEN:
        phase = "pre_open_matching"
    elif MARKET_OPEN <= t < MARKET_CLOSE:
        phase = "open"
    elif MARKET_CLOSE <= t < POST_CLOSE_END:
        phase = "post_close"
    else:
        phase = "closed"
    return {"at": at.isoformat(), "date": day.isoformat(), "phase": phase,
            "is_trading_day": is_trading_day(day), "holiday": holiday_name(day),
            "calendar_known": calendar_known(day.year),
            "next_trading_day": next_trading_day(day).isoformat()}
