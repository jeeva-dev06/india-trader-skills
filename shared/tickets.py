"""Order tickets: the only bridge from a risk PASS to a broker call.

Three gates for every order, every time:
  1. ind-risk PASSED this exact order today (fingerprint match).
  2. The user typed an explicit yes for THIS ONE order (verbatim reply, checked here).
  3. The agent's own permission prompt for the order tool / execute command (Allow once).

State lives in trader/outputs/tickets.json.
"""
from __future__ import annotations

import datetime as dt
import re

from . import derivatives
from .brokers.base import ApprovedTicket, GateError, Order
from .india_constants import IST
from .risk_engine import index_gate, no_setup
from .workspace import output_path, read_json, write_json

_REJECT_WORDS = re.compile(r"\b(all|every|both|everything|rest|batch|bulk)\b", re.I)
_YES = re.compile(r"^\s*(yes|y|haan|ha)\b(?P<rest>.*)$", re.I)
_HEDGES = re.compile(r"\b(maybe|probably|if|unless|but|not|don'?t|no)\b", re.I)


def is_explicit_yes(reply: str, order: dict, index: int) -> tuple[bool, str]:
    """True only for an unambiguous yes to this single order.

    Accepts "yes", "yes place it", "yes RELIANCE", "yes #2" (when #2 is this ticket).
    Rejects "sure", "ok", "yes to all", hedged replies, or a yes naming another symbol/index.
    """
    if not isinstance(reply, str) or not reply.strip():
        return False, "empty reply"
    m = _YES.match(reply.strip())
    if not m:
        return False, "reply does not start with an explicit yes"
    rest = m.group("rest")
    if _REJECT_WORDS.search(rest):
        return False, "a yes for several orders is not accepted; approve one order at a time"
    if _HEDGES.search(rest):
        return False, "the reply is conditional or hedged"
    sym = str(order.get("symbol", "")).upper()
    for token in re.findall(r"[A-Za-z][A-Za-z0-9&\-]{1,19}", rest):
        t = token.upper()
        if t in {"PLACE", "IT", "THIS", "ORDER", "GO", "AHEAD", "PLEASE", "CONFIRM", "CONFIRMED",
                 "BUY", "SELL", "SEND", "THE", "TICKET", "OK", "OKAY", "SHARES", "QTY", "NUMBER"}:
            continue
        if t != sym:
            return False, f"the reply names {t}, but this ticket is {sym}"
    for num in re.findall(r"#?(\d+)", rest):
        if int(num) not in (index, order.get("qty")):
            return False, f"the reply names {num}, which is neither this ticket (#{index}) nor its qty"
    return True, "explicit yes"


def _state() -> dict:
    return read_json(output_path("tickets"), {"tickets": [], "log": []})


def _save(state: dict) -> None:
    write_json(output_path("tickets"), state)


def fno_blocks(order: dict, config: dict | None, mode: str, today: dt.date) -> list[str]:
    """The broker's own F&O gate, independent of the risk verdict. No config means F&O is off."""
    try:
        o = Order.from_dict(order)
    except TypeError as e:
        return [f"format: {e}"]
    if not o.is_derivative:
        return []
    return derivatives.gate(o, config or {}, today, mode) + [f"format: {e}" for e in o.validate()]


def broker_blocks(order: dict, config: dict | None, mode: str, today: dt.date) -> list[str]:
    """What the broker refuses whatever the verdict file says: F&O rules, BUYs with no setup and
    MIS longs against a BEARISH (or unread) NIFTY."""
    blocks = fno_blocks(order, config, mode, today)
    if str(order.get("side", "")).upper() == "BUY":
        try:
            o = Order.from_dict(order)
            blocks += no_setup(o) + index_gate(o)
        except TypeError as e:
            blocks.append(f"format: {e}")
    return blocks


def plan_context(order: dict) -> dict | None:
    """The plan behind a BUY order, kept with the ticket so the exit monitor has all its levels."""
    plan = read_json(output_path("plan"), None)
    if (not plan or order.get("side") != "BUY" or plan.get("symbol") != order.get("symbol")
            or (plan.get("stop") or {}).get("price") != order.get("stop_loss")):
        return None
    return {k: plan.get(k) for k in ("targets", "atr", "trail", "time_stop_days", "setup", "style")}


def build(verdict_doc: dict, mode: str, today: dt.date | None = None, config: dict | None = None) -> dict:
    """Turn risk_verdict.json into tickets. Only PASS verdicts from today become READY."""
    today = today or dt.datetime.now(IST).date()
    tickets = []
    for v in verdict_doc.get("verdicts", []):
        fresh = verdict_doc.get("date") == today.isoformat()
        status = "READY" if v["verdict"] == "PASS" and fresh else (
            "STALE" if v["verdict"] == "PASS" else "BLOCKED")
        reasons = list(v.get("reasons", []))
        extra = [r for r in broker_blocks(v["order"], config, mode, today) if r not in reasons]
        if extra:
            status, reasons = "BLOCKED", reasons + extra
        tickets.append({"index": v["index"], "order": v["order"], "fingerprint": v["fingerprint"],
                        "verdict_date": verdict_doc.get("date"), "status": status,
                        "reasons": reasons, "warnings": v.get("warnings", []),
                        "metrics": v.get("metrics", {}), "mode": mode,
                        "verdict_at": verdict_doc.get("generated_at"), "plan": plan_context(v["order"])})
    state = _state()
    state["tickets"] = tickets
    state["built_at"] = dt.datetime.now(IST).isoformat()
    _save(state)
    return state


def render(t: dict, total: int) -> str:
    o = t["order"]
    px = f"@ ₹{o['price']:,}" if o.get("price") else "at market"
    if o.get("segment") in derivatives.SEGMENTS:
        what = derivatives.contract_id(o["symbol"], o["segment"], o.get("expiry"), o.get("strike"),
                                       o.get("option_type"))
        head = (f"  {o['side']} {o.get('lots')} lot(s) x {o.get('lot_size')} = {o['qty']} | {what} "
                f"({o['exchange']}, {o['segment']}, {o['product']}) {o['order_type']} {px}")
    else:
        head = (f"  {o['side']} {o['qty']} {o['symbol']} ({o['exchange']}, {o['product']}) "
                f"{o['order_type']} {px}")
    lines = [f"ORDER {t['index']} of {total} | mode: {t['mode'].upper()} | status: {t['status']}", head]
    if o.get("stop_loss"):
        tgt = f"₹{o['target']:,}" if o.get("target") else "-"
        lines.append(f"  planned stop ₹{o['stop_loss']:,}  target {tgt}")
    m = t.get("metrics") or {}
    if "risk_inr" in m:
        lines.append(f"  max loss at stop ₹{m['risk_inr']:,} | net reward:risk {m['reward_risk_net']}")
    if "breakeven" in m:
        lines.append(f"  charges ₹{m['charges_if_stopped']:,} if stopped, ₹{m['charges_at_target']:,} at "
                     f"target | net breakeven ₹{m['breakeven']:,}")
    for w in t.get("warnings", []):
        lines.append(f"  warning: {w}")
    for r in t.get("reasons", []):
        lines.append(f"  BLOCK: {r}")
    if o.get("side") == "SELL" and t["mode"] != "paper":
        lines.append("  note: Groww needs DDPI authorisation to sell holdings via API/MCP")
    return "\n".join(lines)


def approve(index: int, reply: str, today: dt.date | None = None, config: dict | None = None) -> dict:
    today = today or dt.datetime.now(IST).date()
    state = _state()
    t = next((x for x in state["tickets"] if x["index"] == index), None)
    if t is None:
        raise GateError(f"no ticket #{index}")
    if t["status"] != "READY":
        raise GateError(f"ticket #{index} is {t['status']}, not READY; run ind-risk again")
    if t["verdict_date"] != today.isoformat():
        raise GateError("the risk PASS is not from today")
    mode = (config or {}).get("broker_mode", t.get("mode", "paper"))
    blocks = broker_blocks(t["order"], config, mode, today)
    if blocks:
        raise GateError("BLOCKED: " + "; ".join(blocks))
    ok, why = is_explicit_yes(reply, t["order"], index)
    entry = {"at": dt.datetime.now(IST).isoformat(), "index": index, "event": "approve",
             "reply": reply, "accepted": ok, "why": why}
    state["log"].append(entry)
    if ok:
        t["status"] = "APPROVED"
        t["approval_reply"] = reply
        t["approved_at"] = entry["at"]
    _save(state)
    if not ok:
        raise GateError(f"Not recorded: {why}. Ask the user again for this one order.")
    return t


def approved_ticket(index: int, today: dt.date | None = None,
                    config: dict | None = None) -> ApprovedTicket:
    state = _state()
    t = next((x for x in state["tickets"] if x["index"] == index), None)
    if t is None or t["status"] != "APPROVED":
        raise GateError(f"ticket #{index} is not APPROVED")
    mode = (config or {}).get("broker_mode", t.get("mode", "paper"))
    blocks = broker_blocks(t["order"], config, mode, today or dt.datetime.now(IST).date())
    if blocks:
        raise GateError("BLOCKED: " + "; ".join(blocks))
    at = ApprovedTicket(order=Order.from_dict(t["order"]), risk_fingerprint=t["fingerprint"],
                        risk_verdict_date=t["verdict_date"], approval_reply=t["approval_reply"],
                        approved_at=t["approved_at"], index=index)
    at.verify(today)
    return at


def record_result(index: int, status: str, broker_id: str | None = None, note: str = "",
                  fill_price: float | None = None, charges: float | None = None) -> dict:
    state = _state()
    t = next((x for x in state["tickets"] if x["index"] == index), None)
    if t is None:
        raise GateError(f"no ticket #{index}")
    if status not in ("prepared", "placed", "filled", "open", "denied", "failed", "rejected"):
        raise ValueError("bad status")
    t["status"] = status.upper()
    entry = {"at": dt.datetime.now(IST).isoformat(), "index": index, "event": "result",
             "status": status, "broker_id": broker_id, "note": note, "fill_price": fill_price,
             "charges": charges, "order_key": t["fingerprint"]}
    state["log"].append(entry)
    _save(state)
    return entry


_FILLED = re.compile(r"\b(filled|executed|done|bought|sold)\b", re.I)
_NOT_FILLED = re.compile(r"\b(not|no|never|pending|cancell?ed|rejected|failed|partly|yet)\b|n't", re.I)


def get(index: int) -> dict:
    t = next((x for x in _state()["tickets"] if x["index"] == index), None)
    if t is None:
        raise GateError(f"no ticket #{index}; run broker.py show")
    return t


def confirm_fill(index: int, reply: str) -> dict:
    """groww_chrome: the user clicked the button themselves and says the order filled."""
    state = _state()
    t = next((x for x in state["tickets"] if x["index"] == index), None)
    if t is None or t["status"] != "PREPARED":
        raise GateError(f"ticket #{index} is not PREPARED; run broker.py chrome first")
    if not _FILLED.search(reply or "") or _NOT_FILLED.search(reply or ""):
        raise GateError("not recorded: the user's reply does not say plainly that the order filled")
    state["log"].append({"at": dt.datetime.now(IST).isoformat(), "index": index, "event": "approve",
                         "reply": reply, "accepted": True, "why": "user submitted in Chrome"})
    _save(state)
    return t


def placed_today(today: dt.date | None = None) -> list[str]:
    today = (today or dt.datetime.now(IST).date()).isoformat()
    return [e["order_key"] for e in _state()["log"]
            if e.get("event") == "result" and e.get("status") in ("placed", "filled", "open")
            and e["at"][:10] == today]
