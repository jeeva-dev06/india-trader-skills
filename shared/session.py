"""Per-chat session overrides: budget, style and intraday leverage.

Nothing is stored globally. The session travels inside the handoff files (plan.json ->
orders.json -> risk_verdict.json), so two chats with different budgets cannot mix.

  budget   replaces capital_inr: every percentage limit is applied to it, and spendable cash is
           capped at it. It never loosens a percentage.
  style    swing (CNC) | intraday (MIS) | positional (CNC) | auto
  leverage 1-5x, only for MIS cash entries in liquid stocks. CNC is always 1x. Risk per trade is
           measured on your own money, never on the leveraged value.
"""
from __future__ import annotations

import datetime as dt

from . import market_calendar
from .india_constants import IST

STYLES = ("swing", "intraday", "positional", "auto")
MAX_LEVERAGE = 5.0


def hhmm(text: str) -> dt.time:
    h, m = str(text).split(":")
    return dt.time(int(h), int(m))


def make(budget: float | None = None, style: str | None = None, leverage: float | None = None,
         base: dict | None = None) -> dict:
    """Merge command-line values over a session read from a handoff file."""
    out = {k: v for k, v in (base or {}).items() if k in ("budget_inr", "style", "leverage")}
    if budget is not None:
        if not budget > 0:
            raise ValueError("--budget must be a positive rupee amount")
        out["budget_inr"] = float(budget)
    if style is not None:
        if style not in STYLES:
            raise ValueError(f"--style must be one of {STYLES}")
        out["style"] = style
    if leverage is not None:
        if not 1.0 <= leverage <= MAX_LEVERAGE:
            raise ValueError(f"--leverage must be between 1 and {MAX_LEVERAGE:g}")
        out["leverage"] = float(leverage)
    return out


def apply(config: dict, sess: dict | None) -> dict:
    sess = sess or {}
    cfg = dict(config)
    if sess.get("budget_inr"):
        cfg["capital_inr"] = float(sess["budget_inr"])
        cfg["session_budget_inr"] = float(sess["budget_inr"])
    cfg["leverage"] = min(float(sess.get("leverage") or 1.0), MAX_LEVERAGE)
    return cfg


def spendable_cash(cash: float, config: dict) -> float:
    budget = config.get("session_budget_inr")
    return min(float(cash), budget) if budget else float(cash)


def leverage_for(product: str, market_row: dict | None, config: dict) -> float:
    """Leverage that applies to one cash order. 1.0 unless it is MIS in a liquid stock."""
    asked = float(config.get("leverage") or 1.0)
    row = market_row or {}
    traded = row.get("avg_traded_value_cr")
    if product != "MIS" or asked <= 1.0 or traded is None or traded < config.get("mis_min_traded_value_cr", 100.0):
        return 1.0
    broker_max = row.get("mis_leverage")          # the broker's own figure for this stock, if saved
    return max(1.0, min(asked, float(broker_max), MAX_LEVERAGE) if broker_max else min(asked, MAX_LEVERAGE))


def in_entry_window(now: dt.datetime, config: dict) -> bool:
    t = now.astimezone(IST).time()
    return hhmm(config.get("mis_entry_start", "09:30")) <= t <= hhmm(config.get("mis_entry_end", "14:30"))


def resolve_style(style: str, config: dict, now: dt.datetime | None = None) -> str:
    """`auto` means intraday only when MIS is allowed and an intraday entry is possible now."""
    if style != "auto":
        return style
    now = (now or dt.datetime.now(IST)).astimezone(IST)
    live = market_calendar.is_trading_day(now.date()) and in_entry_window(now, config)
    return "intraday" if config.get("allow_intraday") and live else "swing"


def square_off_warning(config: dict) -> str:
    return (f"intraday: sell it yourself by {config.get('mis_exit_by', '15:05')} IST; a Groww "
            "auto square-off costs ₹50 + GST per position")
