"""Symbol normalisation between Yahoo Finance (.NS/.BO), Groww/NSE and Screener.

Rules (strict):
  * A Yahoo symbol keeps its `.NS` / `.BO` suffix. Dots are never converted to dashes.
  * Exchange symbols keep their own characters: `BAJAJ-AUTO`, `M&M`, `NAM-INDIA` are valid
    NSE symbols and are passed through unchanged.
  * Groww MCP / Screener want the bare exchange symbol (`RELIANCE`), Groww API LTP calls
    want `NSE_RELIANCE`.
"""
from __future__ import annotations

import re

from .india_constants import EXCHANGES, INDEX_YAHOO, YAHOO_SUFFIX

_VALID = re.compile(r"^[A-Z0-9][A-Z0-9&\-]{0,19}$")
_SUFFIX_TO_EXCHANGE = {v: k for k, v in YAHOO_SUFFIX.items()}


class SymbolError(ValueError):
    """Raised for a symbol that cannot be normalised safely."""


def parse(symbol: str, default_exchange: str = "NSE") -> tuple[str, str]:
    """Return (exchange_symbol, exchange) for any accepted spelling.

    Accepts `RELIANCE`, `reliance`, `RELIANCE.NS`, `500325.BO`, `NSE:RELIANCE`, `NSE_RELIANCE`.
    """
    if not isinstance(symbol, str) or not symbol.strip():
        raise SymbolError("empty symbol")
    s = symbol.strip().upper()
    exchange = default_exchange.upper()
    if exchange not in EXCHANGES:
        raise SymbolError(f"unknown exchange {default_exchange!r}")
    for sep in (":", "_"):
        head, found, tail = s.partition(sep)
        if found and head in EXCHANGES:
            s, exchange = tail, head
            break
    for suffix, exch in _SUFFIX_TO_EXCHANGE.items():
        if s.endswith(suffix):
            s, exchange = s[: -len(suffix)], exch
            break
    if not _VALID.match(s):
        raise SymbolError(f"invalid exchange symbol {symbol!r}")
    return s, exchange


def to_yahoo(symbol: str, default_exchange: str = "NSE") -> str:
    """`RELIANCE` -> `RELIANCE.NS`; `NIFTY` -> `^NSEI`. Never touches inner characters."""
    raw = symbol.strip().upper() if isinstance(symbol, str) else symbol
    if isinstance(raw, str) and raw in INDEX_YAHOO:
        return INDEX_YAHOO[raw]
    s, exchange = parse(symbol, default_exchange)
    return s + YAHOO_SUFFIX[exchange]


def to_exchange(symbol: str, default_exchange: str = "NSE") -> str:
    """Bare exchange symbol for Groww MCP and Screener: `RELIANCE.NS` -> `RELIANCE`."""
    return parse(symbol, default_exchange)[0]


def to_groww_api(symbol: str, default_exchange: str = "NSE") -> str:
    """`RELIANCE.NS` -> `NSE_RELIANCE` (the growwapi `exchange_trading_symbols` format)."""
    s, exchange = parse(symbol, default_exchange)
    return f"{exchange}_{s}"
