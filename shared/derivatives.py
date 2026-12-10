"""Futures and options rules: field checks, contract identity and the fail-closed F&O gate.

`config["allow_fno"]` must be exactly true. A lot size counts as verified only when it matches the
index table in india_constants, or (stocks) `config["verified_lot_sizes"]`, which only the user edits.
F&O is paper-only: live contract trading symbols are not built or verified.
"""
from __future__ import annotations

import datetime as dt

from . import india_constants as C

SEGMENTS = ("FUT", "OPT")
EXCHANGES = {"NFO": "NSE", "BFO": "BSE"}          # derivative exchange -> cash exchange
PRODUCTS = ("NRML", "MIS")
OPTION_TYPES = ("CE", "PE")
BSE_INDICES = ("SENSEX", "BANKEX")
FIELDS = ("expiry", "lot_size", "lots", "strike", "option_type")
DISABLED = "F&O execution disabled in config; cash equity CNC/MIS only"
PAPER_ONLY = ("F&O live execution is not available: contract trading symbols are not built or "
              "verified; paper mode only")


def parse_expiry(value) -> dt.date | None:
    try:
        return dt.date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _positive_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def field_errors(o) -> list[str]:
    """Structural checks for a FUT / OPT order (no config needed)."""
    errs = []
    if o.exchange not in EXCHANGES:
        errs.append("F&O exchange must be NFO or BFO")
    if o.product not in PRODUCTS:
        errs.append("F&O orders use product NRML or MIS, never CNC")
    if parse_expiry(o.expiry) is None:
        errs.append("F&O orders need expiry (YYYY-MM-DD)")
    if not _positive_int(o.lot_size):
        errs.append("F&O orders need a verified lot_size")
    if not _positive_int(o.lots):
        errs.append("F&O orders need lots (whole number >= 1)")
    if _positive_int(o.lot_size) and _positive_int(o.lots) and o.qty != o.lots * o.lot_size:
        errs.append(f"qty must equal lots x lot_size ({o.lots} x {o.lot_size})")
    if o.segment == "OPT":
        if not isinstance(o.strike, (int, float)) or o.strike <= 0:
            errs.append("option orders need a strike")
        if o.option_type not in OPTION_TYPES:
            errs.append("option orders need option_type CE or PE")
    elif o.strike is not None or o.option_type is not None:
        errs.append("a future has no strike or option_type")
    return errs


def contract_id(symbol: str, segment: str, expiry=None, strike=None, option_type=None) -> str:
    """Position / price key. Cash: the symbol. F&O: the exact contract."""
    if segment == "FUT":
        return f"{symbol} {expiry} FUT"
    if segment == "OPT":
        k = f"{strike:g}" if isinstance(strike, (int, float)) else strike
        return f"{symbol} {expiry} {k} {option_type}"
    return symbol


def verified_lot(symbol: str, expiry: dt.date, config: dict) -> int | None:
    if symbol in C.LOT_SIZES:
        return C.lot_size(symbol, expiry)
    lot = (config.get("verified_lot_sizes") or {}).get(symbol)
    return int(lot) if lot else None


def gate(o, config: dict, today: dt.date, mode: str = "paper") -> list[str]:
    """Reasons to BLOCK a derivative order. Empty for cash orders."""
    if o.segment not in SEGMENTS:
        return []
    reasons = []
    if config.get("allow_fno") is not True:
        reasons.append(DISABLED)
    if mode != "paper":
        reasons.append(PAPER_ONLY)
    expiry = parse_expiry(o.expiry)
    if expiry is None:
        return reasons                              # field_errors reports it
    if expiry < today:
        reasons.append(f"F&O: contract expired on {o.expiry}")
    lot = verified_lot(o.symbol, expiry, config)
    if lot is None:
        reasons.append(f"F&O: no verified lot size for {o.symbol}; check the exchange, then add it "
                       "to verified_lot_sizes in config.json")
    elif o.lot_size != lot:
        reasons.append(f"F&O: lot_size {o.lot_size} does not match the verified lot {lot}")
    if o.symbol in C.LOT_SIZES:
        want = "BFO" if o.symbol in BSE_INDICES else "NFO"
        if o.exchange != want:
            reasons.append(f"F&O: {o.symbol} contracts trade on {want}")
    return reasons
