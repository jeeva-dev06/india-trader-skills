"""Broker abstraction. Groww is primary; Zerodha Kite MCP can be toggled as secondary.

No adapter accepts a bare order. `place_order` takes an ApprovedTicket, and every adapter
calls `ApprovedTicket.verify()` first, which re-checks the risk PASS fingerprint, that it was
issued today (IST) and that a verbatim human "yes" is attached.
"""
from __future__ import annotations

import abc
import datetime as dt
from dataclasses import asdict, dataclass, field

from .. import derivatives, symbols
from ..india_constants import IST
from ..workspace import fingerprint

SIDES = ("BUY", "SELL")
ORDER_TYPES = ("LIMIT", "MARKET", "SL", "SL-M")
PRODUCTS = ("CNC", "MIS", "NRML")          # delivery / intraday / F&O carry-forward
SEGMENTS = ("CASH",) + derivatives.SEGMENTS    # "EQ" is accepted as a spelling of CASH


class GateError(PermissionError):
    """An order failed a safety gate. Never caught-and-retried automatically."""


@dataclass(frozen=True)
class Order:
    symbol: str
    side: str
    qty: int
    order_type: str = "LIMIT"
    price: float | None = None
    trigger_price: float | None = None
    product: str = "CNC"
    exchange: str = "NSE"
    segment: str = "CASH"
    validity: str = "DAY"
    stop_loss: float | None = None       # planned protective stop (not sent with the entry order)
    target: float | None = None
    sector: str | None = None
    tag: str | None = None
    expiry: str | None = None            # derivative fields: FUT / OPT only
    lot_size: int | None = None
    lots: int | None = None
    strike: float | None = None
    option_type: str | None = None
    setup: str | None = None             # the chart setup behind an entry; ind-risk requires one
    study_only: bool = False             # built to look at numbers (--allow-unaligned), never to trade
    index_direction: str | None = None   # NIFTY intraday direction behind a MIS entry (ind-plan)

    def validate(self) -> list[str]:
        errs = []
        if not self.symbol:
            errs.append("missing symbol")
        if self.side not in SIDES:
            errs.append(f"side must be one of {SIDES}")
        if not isinstance(self.qty, int) or self.qty <= 0:
            errs.append("qty must be a positive whole number")
        if self.order_type not in ORDER_TYPES:
            errs.append(f"order_type must be one of {ORDER_TYPES}")
        if self.order_type in ("LIMIT", "SL") and not self.price:
            errs.append("LIMIT/SL orders need a price")
        if self.order_type in ("SL", "SL-M") and not self.trigger_price:
            errs.append("SL/SL-M orders need a trigger_price")
        if self.product not in PRODUCTS:
            errs.append(f"product must be one of {PRODUCTS}")
        if self.segment not in SEGMENTS:
            errs.append(f"segment must be one of {SEGMENTS}")
        if self.is_derivative:
            return errs + derivatives.field_errors(self)
        if self.exchange not in ("NSE", "BSE"):
            errs.append("exchange must be NSE or BSE")
        if self.product == "NRML":
            errs.append("cash equity orders use CNC or MIS")
        if any(getattr(self, f) is not None for f in derivatives.FIELDS):
            errs.append("derivative fields need segment FUT or OPT")
        return errs

    @property
    def is_derivative(self) -> bool:
        return self.segment in derivatives.SEGMENTS

    @property
    def contract_id(self) -> str:
        return derivatives.contract_id(self.symbol, self.segment, self.expiry, self.strike,
                                       self.option_type)

    @property
    def charges_segment(self) -> str:
        if self.is_derivative:
            return "futures" if self.segment == "FUT" else "options"
        return "intraday" if self.product == "MIS" else "delivery"

    @property
    def charges_exchange(self) -> str:
        return derivatives.EXCHANGES.get(self.exchange, self.exchange)

    def to_dict(self) -> dict:
        """Empty derivative fields are left out, so cash orders and fingerprints are unchanged."""
        out = {k: v for k, v in asdict(self).items() if v is not None or k not in derivatives.FIELDS}
        if out["setup"] is None:
            del out["setup"]
        if not out["study_only"]:
            del out["study_only"]
        if out["index_direction"] is None:
            del out["index_direction"]
        return out

    def key(self) -> str:
        return fingerprint(self.to_dict())

    @classmethod
    def from_dict(cls, d: dict) -> "Order":
        allowed = {f for f in cls.__dataclass_fields__}
        clean = {k: v for k, v in d.items() if k in allowed}
        for k in ("side", "order_type", "product", "exchange", "segment", "validity", "option_type"):
            if isinstance(clean.get(k), str):
                clean[k] = clean[k].upper()
        if clean.get("segment") == "EQ":
            clean["segment"] = "CASH"
        if isinstance(clean.get("strike"), int) and not isinstance(clean["strike"], bool):
            clean["strike"] = float(clean["strike"])
        if isinstance(clean.get("symbol"), str):
            try:   # RELIANCE.NS / NSE:RELIANCE -> RELIANCE; the exchange comes from the suffix
                given = clean.get("exchange") or "NSE"
                sym, exch = symbols.parse(clean["symbol"], derivatives.EXCHANGES.get(given, given))
                clean["symbol"] = sym
                clean["exchange"] = given if given in derivatives.EXCHANGES else exch
            except symbols.SymbolError:
                clean["symbol"] = clean["symbol"].strip().upper()   # validate() / risk reports it
        return cls(**clean)


@dataclass(frozen=True)
class ApprovedTicket:
    order: Order
    risk_fingerprint: str
    risk_verdict_date: str               # YYYY-MM-DD (IST) of the PASS
    approval_reply: str                  # the user's words, verbatim
    approved_at: str
    index: int = 1

    def verify(self, today: dt.date | None = None) -> None:
        today = today or dt.datetime.now(IST).date()
        if self.order.key() != self.risk_fingerprint:
            raise GateError("order changed after the risk check; run ind-risk again")
        if self.risk_verdict_date != today.isoformat():
            raise GateError("risk PASS is not from today; run ind-risk again")
        if not self.approval_reply.strip():
            raise GateError("no human approval recorded")


@dataclass
class OrderResult:
    status: str                          # placed | filled | open | rejected | refused
    broker: str
    order_id: str | None = None
    fill_price: float | None = None
    filled_qty: int = 0
    charges: float = 0.0
    message: str = ""
    raw: dict = field(default_factory=dict)


class BrokerAdapter(abc.ABC):
    name = "base"
    live = False

    @abc.abstractmethod
    def capabilities(self) -> dict:
        """{"quotes": bool, "candles": bool, "holdings": bool, "place_order": bool, ...}"""

    @abc.abstractmethod
    def place_order(self, ticket: ApprovedTicket) -> OrderResult: ...

    def get_ltp(self, symbol: str) -> float:
        raise NotImplementedError(f"{self.name} has no quote capability")

    def get_candles(self, symbol: str, days: int = 365, interval_minutes: int = 1440) -> list:
        raise NotImplementedError(f"{self.name} has no candle capability")

    def holdings(self) -> list[dict]:
        raise NotImplementedError

    def positions(self) -> list[dict]:
        raise NotImplementedError
