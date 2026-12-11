"""Chrome-assisted execution: the agent fills the groww.in order form, the user submits it.

This module only builds the instructions. It never talks to a browser. It requires a READY
ticket (ind-risk PASS for this exact order, issued minutes ago) and always ends at
`final_submit = USER_CLICKS_ONLY`.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from urllib.parse import urlsplit

from .. import charges_calc, session
from ..india_constants import IST
from ..risk_engine import index_gate, no_setup
from .base import GateError, Order

ORIGIN = "https://groww.in"
FINAL_SUBMIT = "USER_CLICKS_ONLY"
PRODUCT_LABEL = {"CNC": "Delivery", "MIS": "Intraday"}
PASS_MAX_AGE_MIN = 15
# Outlines one element. It never clicks, types or submits.
HIGHLIGHT_FUNCTION = "(el) => { el.scrollIntoView({block: 'center'}); el.style.outline = '4px solid #d93025'; }"
NEVER = (
    "click the final Buy, Sell, Confirm or Place Order button",
    "press Enter or any key, or submit a form by script",
    "type or ask for a password, MPIN, OTP or TPIN",
    "change any value from this payload",
    "place a second order or a GTT without a new ticket",
)


def tick(price: float) -> float:
    """NSE cash tick by price band."""
    for limit, size in ((250, 0.01), (1000, 0.05), (5000, 0.10), (10000, 0.50), (20000, 1.0)):
        if price < limit:
            return size
    return 5.0


def floor_tick(price: float) -> float:
    step = tick(price)
    return round(math.floor(price / step + 1e-9) * step, 2)


def page_url(slug: str | None) -> str:
    if not slug:
        return ORIGIN
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
        raise GateError(f"not a Groww stock slug: {slug!r}")
    return f"{ORIGIN}/stocks/{slug}"


def build_payload(ticket: dict, config: dict, slug: str | None = None, now: dt.datetime | None = None) -> dict:
    now = (now or dt.datetime.now(IST)).astimezone(IST)
    if ticket.get("status") not in ("READY", "PREPARED"):
        raise GateError(f"ticket #{ticket.get('index')} is {ticket.get('status')}: needs a fresh ind-risk PASS")
    order = Order.from_dict(ticket["order"])
    if order.key() != ticket.get("fingerprint"):
        raise GateError("order changed after the risk check; run ind-risk again")
    issued = ticket.get("verdict_at")
    age = (now - dt.datetime.fromisoformat(issued)).total_seconds() / 60 if issued else None
    if age is None or age > config.get("pass_max_age_min", PASS_MAX_AGE_MIN):
        raise GateError("the risk PASS is too old for a live form; run ind-risk again")
    if order.is_derivative or order.product not in PRODUCT_LABEL:
        raise GateError("groww_chrome handles cash equity CNC and MIS only")
    if order.order_type != "LIMIT":
        raise GateError("groww_chrome fills LIMIT orders only")
    if order.side == "BUY" and (no_setup(order) or index_gate(order)):
        raise GateError("BLOCKED: " + "; ".join(no_setup(order) + index_gate(order)))

    exit_order = order.side == "SELL"
    metrics = ticket.get("metrics") or {}
    summary = {"symbol": order.symbol, "side": order.side, "qty": order.qty, "limit_price": order.price,
               "order_value_inr": round(order.price * order.qty, 2), "stop_loss": order.stop_loss,
               "target": order.target, "gross_rr": metrics.get("gross_rr"), "net_rr": metrics.get("net_rr"),
               "max_loss_inr": metrics.get("risk_inr"), "charges_if_stopped": metrics.get("charges_if_stopped"),
               "charges_at_target": metrics.get("charges_at_target"), "reminders": []}
    if exit_order:
        leg = charges_calc.calculate(order.charges_segment, 0, order.price, order.qty)["total_charges"]
        summary["sell_charges_inr"] = round(leg, 2)
        summary["reminders"].append("cancel the existing GTT / stop order for this stock, "
                                    "or it can sell a second time")
        if order.product == "CNC":
            summary["reminders"].append("selling holdings needs DDPI (or TPIN each time) in the Groww app")
    if order.product == "MIS":
        summary["reminders"].append(session.square_off_warning(config))

    protective = None
    if not exit_order and order.stop_loss:
        trigger = floor_tick(order.stop_loss)
        protective = {"type": "GTT stop-loss" if order.product == "CNC" else "SL-L order",
                      "trigger_price": trigger, "limit_price": floor_tick(trigger * 0.995),
                      "target_price": floor_tick(order.target) if order.target else None,
                      "when": "right after the entry fills; the user places it"}

    label = PRODUCT_LABEL[order.product]
    payload = {
        "mode": "groww_chrome", "ticket": ticket["index"], "url": page_url(slug), "search_for": order.symbol,
        "exchange": order.exchange, "side": order.side, "product": order.product, "product_label": label,
        "quantity": order.qty, "order_type": "LIMIT", "limit_price": order.price,
        "protective_order": protective, "summary": summary,
        "steps": [
            f"open {page_url(slug)} and confirm the page is {order.symbol} on {order.exchange}",
            "if the page shows Login / Sign up, stop and ask the user to log in themselves",
            f"in the order panel select the {order.side} tab, then {label}",
            f"fill quantity {order.qty} and limit price {order.price}",
            "take a snapshot and check symbol, side, product, quantity and price against this payload",
            "outline the filled fields and the final button with highlight_function",
            "STOP: print the summary and ask the user to review and click the final button themselves",
        ],
        "highlight_function": HIGHLIGHT_FUNCTION, "final_submit": FINAL_SUBMIT, "never": list(NEVER),
        "after_user_confirms": f"broker.py fill --index {ticket['index']} --price <fill> --qty <filled> "
                               "--reply \"<the user's words>\"",
    }
    errors = validate_payload(payload)
    if errors:
        raise GateError("unsafe payload: " + "; ".join(errors))
    return payload


def validate_payload(payload: dict) -> list[str]:
    errors = []
    url = urlsplit(str(payload.get("url", "")))
    if url.scheme != "https" or url.netloc != "groww.in":
        errors.append("url must be on https://groww.in")
    if payload.get("final_submit") != FINAL_SUBMIT:
        errors.append("the final button must be left to the user")
    if payload.get("order_type") != "LIMIT" or not (payload.get("limit_price") or 0) > 0:
        errors.append("a LIMIT order with a price is required")
    qty = payload.get("quantity")
    if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
        errors.append("quantity must be a positive whole number")
    if payload.get("side") not in ("BUY", "SELL"):
        errors.append("side must be BUY or SELL")
    if PRODUCT_LABEL.get(payload.get("product")) != payload.get("product_label"):
        errors.append("product label does not match the product")
    return errors
