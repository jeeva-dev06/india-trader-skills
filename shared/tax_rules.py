"""Indian tax classification and estimates for traders (Income-tax Act 2025 rules).

Education only: an estimate, not tax advice. Surcharge, rebate, grandfathering of pre-2018
holdings and audit thresholds are out of scope and are flagged, not computed.
"""
from __future__ import annotations

import datetime as dt

from .india_constants import INCOME_HEADS, NEVER_SET_OFF_AGAINST, SET_OFF_ALLOWED, TAX


def _add_months(day: dt.date, months: int) -> dt.date:
    y, m = divmod(day.month - 1 + months, 12)
    year, month = day.year + y, m + 1
    for d in (day.day, 30, 29, 28):
        try:
            return dt.date(year, month, d)
        except ValueError:
            continue
    raise ValueError("bad date")


def classify(trade_type: str, buy_date: dt.date | None = None,
             sell_date: dt.date | None = None) -> str:
    """Income head for a closed trade.

    trade_type: "delivery" | "intraday" | "futures" | "options".
    Delivery held MORE than 12 months is long term.
    """
    if trade_type == "intraday":
        return INCOME_HEADS["intraday"]
    if trade_type in ("futures", "options"):
        return INCOME_HEADS["fno"]
    if trade_type != "delivery":
        raise ValueError(f"unknown trade_type {trade_type!r}")
    if buy_date is None or sell_date is None:
        raise ValueError("delivery trades need buy_date and sell_date")
    if sell_date < buy_date:
        raise ValueError("sell_date before buy_date")
    long_term = sell_date > _add_months(buy_date, TAX["ltcg_holding_months"])
    return INCOME_HEADS["delivery_long" if long_term else "delivery_short"]


def financial_year(day: dt.date) -> str:
    start = day.year if day.month >= 4 else day.year - 1
    return f"FY{start}-{str(start + 1)[-2:]}"


def estimate_capital_gains_tax(stcg: float, ltcg: float, include_cess: bool = True) -> dict:
    """Tax on net STCG/LTCG for one financial year (after set-off). Losses pass as negatives."""
    stcg_tax = max(stcg, 0.0) * TAX["stcg_rate"]
    taxable_ltcg = max(ltcg - TAX["ltcg_exemption"], 0.0)
    ltcg_tax = taxable_ltcg * TAX["ltcg_rate"]
    base = stcg_tax + ltcg_tax
    cess = base * TAX["cess"] if include_cess else 0.0
    return {"stcg": stcg, "ltcg": ltcg, "ltcg_exempt_used": min(max(ltcg, 0.0), TAX["ltcg_exemption"]),
            "taxable_ltcg": taxable_ltcg, "stcg_tax": stcg_tax, "ltcg_tax": ltcg_tax,
            "cess": cess, "total_tax": base + cess,
            "note": "Excludes surcharge, 87A rebate and slab-rate business income."}


def set_off(incomes: dict[str, float]) -> dict:
    """Apply intra-year set-off for trading heads in a fixed, conservative order.

    `incomes` maps head -> net amount (negative = loss), heads from INCOME_HEADS values plus
    "SALARY", "HOUSE_PROPERTY", "OTHER_SOURCES". Returns remaining amounts, carry-forwards and
    an audit trail. A non-speculative (F&O) loss is NEVER set off against salary.
    """
    remaining = {k: float(v) for k, v in incomes.items()}
    trail: list[str] = []
    loss_map = {"STCG": "STCL", "LTCG": "LTCL", "SPECULATIVE_BUSINESS": "SPECULATIVE_LOSS",
                "NON_SPECULATIVE_BUSINESS": "NON_SPECULATIVE_LOSS"}
    for head, loss_kind in loss_map.items():
        loss = -remaining.get(head, 0.0)
        if loss <= 0:
            continue
        remaining[head] = 0.0
        for target in SET_OFF_ALLOWED[loss_kind]:
            if target == head or loss <= 0:
                continue
            if target in NEVER_SET_OFF_AGAINST.get(loss_kind, ()):
                continue
            avail = remaining.get(target, 0.0)
            if avail > 0:
                used = min(avail, loss)
                remaining[target] = avail - used
                loss -= used
                trail.append(f"{loss_kind} {used:.2f} set off against {target}")
        if loss > 0:
            remaining[head] = -loss
    carry = {}
    years = {"STCG": TAX["capital_loss_carry_years"], "LTCG": TAX["capital_loss_carry_years"],
             "SPECULATIVE_BUSINESS": TAX["speculative_loss_carry_years"],
             "NON_SPECULATIVE_BUSINESS": TAX["non_speculative_loss_carry_years"]}
    for head, yrs in years.items():
        if remaining.get(head, 0.0) < 0:
            carry[head] = {"amount": -remaining[head], "years": yrs}
    return {"after_set_off": remaining, "carry_forward": carry, "trail": trail,
            "rule": "F&O (non-speculative) loss is never set off against salary; "
                    "speculative loss only against speculative income."}
