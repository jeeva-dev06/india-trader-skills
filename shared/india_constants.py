"""Single source of truth for Indian market constants (NSE/BSE, 2026 rulebook).

Every rate, charge, tax rule, calendar date and safety threshold used anywhere in
this repository lives here. Nothing else hard-codes a market number.

Rates change. Check them against the sources below before relying on any output,
and update LAST_VERIFIED_DATE when you do. `freshness_warning()` starts warning
once the constants are more than STALE_AFTER_DAYS old.

Sources checked for LAST_VERIFIED_DATE:
  * STT (Finance Act 2026, F&O hike effective 1 Apr 2026): NSE circular FATAX73524.
  * NSE transaction charges (revision effective 1 Mar 2026): NSE circular NSE/FA/73061.
  * Groww brokerage and DP charge: groww.in/pricing (help-centre rate card).
  * 2026 trading holidays: NSE circular FAOP71777 plus the 15 Jan 2026 special holiday.
  * Tax: Income-tax Act 2025 (in force 1 Apr 2026); rates carried over from Finance (No. 2) Act 2024.
"""
from __future__ import annotations

import datetime as _dt
from types import MappingProxyType

LAST_VERIFIED_DATE = _dt.date(2026, 12, 10)
STALE_AFTER_DAYS = 120

CURRENCY = "INR"
CURRENCY_SYMBOL = "₹"
CRORE = 10_000_000
LAKH = 100_000

# --------------------------------------------------------------------------- symbols
EXCHANGES = ("NSE", "BSE")
YAHOO_SUFFIX = MappingProxyType({"NSE": ".NS", "BSE": ".BO"})
INDEX_YAHOO = MappingProxyType({
    "NIFTY": "^NSEI", "NIFTY50": "^NSEI", "BANKNIFTY": "^NSEBANK", "SENSEX": "^BSESN",
    "INDIAVIX": "^INDIAVIX", "FINNIFTY": "NIFTY_FIN_SERVICE.NS", "MIDCPNIFTY": "NIFTY_MID_SELECT.NS",
})

# --------------------------------------------------------------------------- market hours (IST)
IST = _dt.timezone(_dt.timedelta(hours=5, minutes=30), "IST")
PRE_OPEN_START = _dt.time(9, 0)
PRE_OPEN_ORDER_END = _dt.time(9, 8)      # order entry closes; 09:08-09:12 matching, 09:12-09:15 buffer
MARKET_OPEN = _dt.time(9, 15)
MARKET_CLOSE = _dt.time(15, 30)
POST_CLOSE_END = _dt.time(16, 0)         # closing session 15:40-16:00 (trades at closing price)
DEFAULT_MIS_SQUARE_OFF = _dt.time(15, 10)  # broker-specific; override in trader/config.json
SETTLEMENT_CYCLE = "T+1"                 # optional T+0 exists for a limited list of scrips

# --------------------------------------------------------------------------- 2026 holidays
# Weekday closures for the equity and equity-derivative segments (NSE and BSE).
NSE_HOLIDAYS = MappingProxyType({
    _dt.date(2026, 1, 15): "Maharashtra municipal corporation elections",
    _dt.date(2026, 1, 26): "Republic Day",
    _dt.date(2026, 3, 3): "Holi",
    _dt.date(2026, 3, 26): "Shri Ram Navami",
    _dt.date(2026, 3, 31): "Shri Mahavir Jayanti",
    _dt.date(2026, 4, 3): "Good Friday",
    _dt.date(2026, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
    _dt.date(2026, 5, 1): "Maharashtra Day",
    _dt.date(2026, 5, 28): "Bakri Id",
    _dt.date(2026, 6, 26): "Muharram",
    _dt.date(2026, 9, 14): "Ganesh Chaturthi",
    _dt.date(2026, 10, 2): "Mahatma Gandhi Jayanti",
    _dt.date(2026, 10, 20): "Dussehra",
    _dt.date(2026, 11, 10): "Diwali Balipratipada",
    _dt.date(2026, 11, 24): "Prakash Gurpurb Sri Guru Nanak Dev",
    _dt.date(2026, 12, 25): "Christmas",
})
HOLIDAY_YEARS_KNOWN = frozenset({2026})
# Fixed-date national holidays applied (and flagged) for years whose list is not published yet.
FIXED_DATE_HOLIDAYS = ((1, 26), (5, 1), (8, 15), (10, 2), (12, 25))
SPECIAL_SESSIONS = MappingProxyType({
    _dt.date(2026, 2, 1): "Union Budget special session (Sunday)",
    _dt.date(2026, 11, 8): "Muhurat trading (Diwali Laxmi Pujan, Sunday) - timings by circular",
})

# --------------------------------------------------------------------------- derivatives
# Weekday numbers: Monday=0 ... Sunday=6.
WEEKLY_EXPIRY_WEEKDAY = MappingProxyType({"NIFTY": 1, "SENSEX": 3})        # Tue / Thu
MONTHLY_EXPIRY_WEEKDAY = MappingProxyType({"NSE": 1, "BSE": 3})            # last Tue / last Thu
INDEX_EXCHANGE = MappingProxyType({
    "NIFTY": "NSE", "BANKNIFTY": "NSE", "FINNIFTY": "NSE", "MIDCPNIFTY": "NSE", "NIFTYNXT50": "NSE",
    "SENSEX": "BSE", "BANKEX": "BSE",
})
# Index lot sizes in force in December 2026.
LOT_SIZES = MappingProxyType({
    "NIFTY": 65, "BANKNIFTY": 30, "FINNIFTY": 60, "MIDCPNIFTY": 120, "NIFTYNXT50": 25,
    "SENSEX": 20, "BANKEX": 30,
})
# Announced revisions, keyed by CONTRACT EXPIRY (not trade date): (first expiry affected, new lot).
# SENSEX 20 -> 25 for contracts expiring January 2027 onwards.
LOT_SIZE_REVISIONS = MappingProxyType({"SENSEX": ((_dt.date(2027, 1, 1), 25),)})
# STOCK F&O lot sizes are NOT stored here. Exchanges revise them periodically (36 stocks change
# for January 2027): verify the lot on the exchange or broker before any live F&O sizing.
STOCK_LOT_WARNING = ("Stock F&O lot sizes revise periodically (36 stocks change January 2027); "
                     "verify the lot with the exchange or broker before live F&O sizing.")

# --------------------------------------------------------------------------- statutory charges
# All values are fractions of turnover. Options charges apply to PREMIUM turnover.
SEGMENTS = ("delivery", "intraday", "futures", "options")

STT = MappingProxyType({
    "delivery": {"buy": 0.001, "sell": 0.001},     # 0.1% both sides
    "intraday": {"buy": 0.0, "sell": 0.00025},     # 0.025% sell
    "futures": {"buy": 0.0, "sell": 0.0005},       # 0.05% sell (0.02% until 31 Mar 2026)
    "options": {"buy": 0.0, "sell": 0.0015},       # 0.15% of premium, sell (0.1% until 31 Mar 2026)
})
STT_OPTIONS_EXERCISED = 0.0015                     # of intrinsic value, on exercise

# Exchange transaction charges, EXCLUDING the IPFT contribution (billed separately below).
# NSE/FA/73061 (from 1 Mar 2026), per crore each side: cash 306.99 + 0.01 IPFT = 307 (0.00307%),
# futures 182.99 + 0.01 = 183 (0.00183%), options 3552.99 + 0.01 = 3553 (0.03553% of premium).
# Before that date the IPFT part was ₹10 per crore (0.0001%) in cash; the total did not change.
EXCHANGE_TXN = MappingProxyType({
    "NSE": {"delivery": 30699 / 1e9, "intraday": 30699 / 1e9, "futures": 18299 / 1e9, "options": 355299 / 1e9},
    # BSE cash rate is for A/B group scrips; other groups are higher. BSE futures carry no charge.
    "BSE": {"delivery": 0.0000375, "intraday": 0.0000375, "futures": 0.0, "options": 0.000325},
})

STAMP_DUTY_BUY = MappingProxyType({
    "delivery": 0.00015, "intraday": 0.00003, "futures": 0.00002, "options": 0.00003,
})

# NSE Investor Protection Fund Trust contribution, both sides, all segments: ₹0.01 per crore.
IPFT = MappingProxyType({"NSE": 0.01 / CRORE, "BSE": 0.0})

SEBI_TURNOVER_FEE = 10 / CRORE        # ₹10 per crore
GST_RATE = 0.18                       # on brokerage + exchange txn + IPFT + SEBI fee (+ DP charge)
BROKERAGE_CAP_CASH = 0.025            # exchange cap: 2.5% of contract value (cash segment)

# --------------------------------------------------------------------------- Groww schedule
GROWW_BROKERAGE = MappingProxyType({
    "delivery": {"pct": 0.001, "cap": 20.0, "min": 5.0},   # lower of ₹20 or 0.1%, min ₹5
    "intraday": {"pct": 0.001, "cap": 20.0, "min": 5.0},
    "futures": {"flat": 20.0},                              # ₹20 per executed order
    "options": {"flat": 20.0},
})
# Per scrip per sell day, before GST (₹16.5 Groww + ₹3.5 CDSL; the depository part can be ₹3.25
# for some account holders - the default keeps the ₹20 total).
GROWW_DP_CHARGE = 20.0
GROWW_DP_FREE_BELOW = 100.0          # no DP charge when the debit value is under ₹100

# --------------------------------------------------------------------------- slippage defaults
SLIPPAGE = MappingProxyType({"largecap": 0.0005, "midcap": 0.0015, "smallcap": 0.0015, "fno": 0.0005})
LARGECAP_MIN_MCAP_CR = 20_000        # SEBI/AMFI top-100 boundary is roughly here; used for slippage only

# --------------------------------------------------------------------------- tax (Income-tax Act 2025)
TAX = MappingProxyType({
    "stcg_rate": 0.20,               # listed equity / equity MF held <= 12 months (STT paid)
    "ltcg_rate": 0.125,              # held > 12 months
    "ltcg_exemption": 125_000.0,     # per financial year, on aggregate LTCG
    "ltcg_holding_months": 12,
    "cess": 0.04,                    # health and education cess on tax
    "speculative_loss_carry_years": 4,
    "non_speculative_loss_carry_years": 8,
    "capital_loss_carry_years": 8,
})
INCOME_HEADS = MappingProxyType({
    "delivery_short": "STCG",
    "delivery_long": "LTCG",
    "intraday": "SPECULATIVE_BUSINESS",
    "fno": "NON_SPECULATIVE_BUSINESS",
})
# Which loss may be set off against which income in the same year.
SET_OFF_ALLOWED = MappingProxyType({
    "STCL": ("STCG", "LTCG"),
    "LTCL": ("LTCG",),
    "SPECULATIVE_LOSS": ("SPECULATIVE_BUSINESS",),
    # Non-speculative business loss: any head EXCEPT salary (and not against speculative carry-forward rules).
    "NON_SPECULATIVE_LOSS": ("NON_SPECULATIVE_BUSINESS", "SPECULATIVE_BUSINESS", "STCG", "LTCG",
                             "HOUSE_PROPERTY", "OTHER_SOURCES"),
})
NEVER_SET_OFF_AGAINST = MappingProxyType({"NON_SPECULATIVE_LOSS": ("SALARY",)})

# --------------------------------------------------------------------------- safety filters
CIRCUIT_BANDS_PCT = (2, 5, 10, 20)
SURVEILLANCE_FLAGS = ("ASM", "GSM", "ESM", "T2T", "BE", "BZ", "F&O_BAN")
SWING_MIN_MCAP_CR = 500.0
SWING_MIN_AVG_TRADED_VALUE_CR = 5.0


def freshness_warning(today: _dt.date | None = None) -> str | None:
    """Return a warning string when the constants are older than STALE_AFTER_DAYS."""
    today = today or _dt.datetime.now(IST).date()
    age = (today - LAST_VERIFIED_DATE).days
    if age > STALE_AFTER_DAYS:
        return (f"WARNING: india_constants last verified {LAST_VERIFIED_DATE.isoformat()} "
                f"({age} days ago). Re-check STT, exchange charges, Groww pricing and holidays.")
    return None


def lot_size(index: str, expiry: _dt.date) -> int:
    """Index lot size for a contract expiring on `expiry`. Unknown symbols (stocks) raise."""
    key = index.strip().upper()
    if key not in LOT_SIZES:
        raise KeyError(f"no lot size for {index!r}. {STOCK_LOT_WARNING}")
    size = LOT_SIZES[key]
    for first_expiry, new_size in LOT_SIZE_REVISIONS.get(key, ()):
        if expiry >= first_expiry:
            size = new_size
    return size


def constants_meta(today: _dt.date | None = None) -> dict:
    """Small dict every script embeds in its JSON output."""
    return {"constants_verified": LAST_VERIFIED_DATE.isoformat(),
            "constants_warning": freshness_warning(today)}
