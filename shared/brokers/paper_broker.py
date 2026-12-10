"""Paper broker: simulated fills in trader/paper_ledger.json with real Indian charges + slippage.

Fills are deterministic: MARKET fills at ltp +/- slippage; a marketable LIMIT fills at the better
of the limit and the slipped price; a non-marketable LIMIT or any SL order rests as `open`.
"""
from __future__ import annotations

import datetime as dt
import uuid
from pathlib import Path

from .. import charges_calc, derivatives
from ..india_constants import IST, LARGECAP_MIN_MCAP_CR, SLIPPAGE
from ..workspace import home, read_json, write_json
from .base import ApprovedTicket, BrokerAdapter, GateError, OrderResult


def slippage_for(mcap_cr: float | None, segment: str = "CASH", override_pct: float | None = None) -> float:
    if override_pct is not None:
        return override_pct / 100
    if segment in derivatives.SEGMENTS:
        return SLIPPAGE["fno"]
    if mcap_cr is not None and mcap_cr >= LARGECAP_MIN_MCAP_CR:
        return SLIPPAGE["largecap"]
    return SLIPPAGE["midcap"]


class PaperBroker(BrokerAdapter):
    name = "paper"
    live = False

    def __init__(self, ledger_path: Path | str | None = None, starting_cash: float = 500000.0):
        self.path = Path(ledger_path) if ledger_path else home() / "paper_ledger.json"
        self.starting_cash = float(starting_cash)

    def capabilities(self) -> dict:
        return {"quotes": False, "candles": False, "holdings": True, "positions": True,
                "place_order": True, "modify_order": False, "cancel_order": True, "live": False}

    # ------------------------------------------------------------------ ledger
    def load(self) -> dict:
        led = read_json(self.path, None)
        if led is None:
            led = {"created": dt.datetime.now(IST).isoformat(), "starting_cash": self.starting_cash,
                   "cash": self.starting_cash, "positions": {}, "orders": [], "fills": [],
                   "realized": []}
        return led

    def save(self, led: dict) -> None:
        write_json(self.path, led)

    def holdings(self) -> list[dict]:
        return [{"symbol": s, **p} for s, p in self.load()["positions"].items()]

    positions = holdings

    # ------------------------------------------------------------------ orders
    def place_order(self, ticket: ApprovedTicket, ltp: float | None = None, mcap_cr: float | None = None,
                    slippage_override_pct: float | None = None, today: dt.date | None = None) -> OrderResult:
        ticket.verify(today)
        o = ticket.order
        if o.validate():
            raise GateError("malformed order: " + "; ".join(o.validate()))
        if ltp is None or ltp <= 0:
            raise GateError("paper fill needs a current price (ltp)")
        led = self.load()
        oid = "PAPER-" + uuid.uuid4().hex[:10].upper()
        slip = slippage_for(mcap_cr, o.segment, slippage_override_pct)
        slipped = ltp * (1 + slip) if o.side == "BUY" else ltp * (1 - slip)
        fill = None
        if o.order_type == "MARKET":
            fill = slipped
        elif o.order_type == "LIMIT":
            marketable = ltp <= o.price if o.side == "BUY" else ltp >= o.price
            if marketable:
                fill = min(o.price, slipped) if o.side == "BUY" else max(o.price, slipped)
        record = {"order_id": oid, "ticket_index": ticket.index, "order": o.to_dict(),
                  "approval_reply": ticket.approval_reply, "at": dt.datetime.now(IST).isoformat(),
                  "status": "open" if fill is None else "filled"}
        led["orders"].append(record)
        if fill is None:
            self.save(led)
            return OrderResult("open", self.name, oid, message="resting order (not marketable / stop order)")

        buy, sell = (fill, 0.0) if o.side == "BUY" else (0.0, fill)
        ch = charges_calc.calculate(o.charges_segment, buy, sell, o.qty,
                                    exchange=o.charges_exchange)["total_charges"]
        cid = o.contract_id                  # futures are held fully cash-collateralised (no margin)
        pos = led["positions"].get(cid)
        value = fill * o.qty
        if o.side == "BUY":
            if led["cash"] < value + ch:
                led["orders"][-1]["status"] = "rejected"
                self.save(led)
                return OrderResult("rejected", self.name, oid, message="insufficient paper cash")
            led["cash"] -= value + ch
            if pos:
                total = pos["qty"] + o.qty
                pos["avg_price"] = (pos["avg_price"] * pos["qty"] + value) / total
                pos["qty"] = total
            else:
                led["positions"][cid] = {"qty": o.qty, "avg_price": fill, "product": o.product,
                                              "exchange": o.exchange, "sector": o.sector,
                                              "opened": (today or dt.datetime.now(IST).date()).isoformat(),
                                              "stop_loss": o.stop_loss, "target": o.target}
                if o.is_derivative:
                    led["positions"][cid].update({"underlying": o.symbol, "segment": o.segment,
                                                  **{f: getattr(o, f) for f in derivatives.FIELDS
                                                     if f != "lots" and getattr(o, f) is not None}})
        else:
            if not pos or pos["qty"] < o.qty:
                led["orders"][-1]["status"] = "rejected"
                self.save(led)
                return OrderResult("rejected", self.name, oid, message="paper short selling not allowed")
            led["cash"] += value - ch
            pnl = (fill - pos["avg_price"]) * o.qty - ch
            led["realized"].append({"symbol": cid, "qty": o.qty, "buy_avg": pos["avg_price"],
                                    "sell": fill, "net_pnl": pnl, "opened": pos.get("opened"),
                                    "closed": (today or dt.datetime.now(IST).date()).isoformat(),
                                    "product": pos.get("product")})
            pos["qty"] -= o.qty
            if pos["qty"] == 0:
                del led["positions"][cid]
        led["fills"].append({"order_id": oid, "symbol": cid, "side": o.side, "qty": o.qty,
                             "price": round(fill, 4), "charges": round(ch, 4), "slippage": slip,
                             "date": (today or dt.datetime.now(IST).date()).isoformat()})
        self.save(led)
        return OrderResult("filled", self.name, oid, fill_price=fill, filled_qty=o.qty, charges=ch)

    def realized_pnl_since(self, since: dt.date) -> float:
        return sum(r["net_pnl"] for r in self.load()["realized"]
                   if dt.date.fromisoformat(r["closed"]) >= since)
