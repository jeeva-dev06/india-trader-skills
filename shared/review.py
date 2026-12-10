"""Weekly review figures from the records on disk: journal, paper ledger and ticket log.

Closed-trade statistics come from journal.json, slippage and approvals from paper_ledger.json and
outputs/tickets.json. Nothing here changes a record.
"""
from __future__ import annotations

from . import journal, tickets
from .workspace import home, load_config, output_path, read_json

MIN_PAPER_TRADES = 20
_SENT = ("placed", "filled", "open")


def trade_stats(trades: list[dict], capital: float) -> dict:
    pnl = [t["net_pnl"] for t in sorted(trades, key=lambda t: t["sell_date"])]
    wins, losses = [p for p in pnl if p > 0], [p for p in pnl if p <= 0]
    peak = running = drawdown = 0.0
    for p in pnl:
        running += p
        peak = max(peak, running)
        drawdown = max(drawdown, peak - running)
    n = len(pnl)
    return {"closed_trades": n, "net_pnl": round(sum(pnl), 2),
            "win_rate_pct": round(len(wins) / n * 100, 1) if n else None,
            "expectancy_inr": round(sum(pnl) / n, 2) if n else None,
            "avg_win_inr": round(sum(wins) / len(wins), 2) if wins else None,
            "avg_loss_inr": round(sum(losses) / len(losses), 2) if losses else None,
            "max_drawdown_inr": round(drawdown, 2),
            "max_drawdown_pct_of_capital": round(drawdown / capital * 100, 2)}


def slippage_stats(ledger: dict) -> dict:
    """Fill price against the order's limit price (positive = worse), next to the modelled rate."""
    orders = {o["order_id"]: o["order"] for o in ledger.get("orders", [])}
    versus, modelled = [], []
    for f in ledger.get("fills", []):
        modelled.append(f["slippage"] * 100)
        limit = (orders.get(f["order_id"]) or {}).get("price")
        if limit:
            sign = 1 if f["side"] == "BUY" else -1
            versus.append(sign * (f["price"] - limit) / limit * 100)
    avg = lambda xs: round(sum(xs) / len(xs), 4) if xs else None  # noqa: E731
    return {"fills": len(modelled), "modelled_pct": avg(modelled), "fill_vs_limit_pct": avg(versus),
            "note": "Paper fills only. For live trades compare the contract note by hand."}


def rule_breaks(ledger: dict, log: list[dict]) -> list[str]:
    """Orders that reached a broker without an explicit yes on record."""
    breaks = []
    for o in ledger.get("orders", []):
        ok, why = tickets.is_explicit_yes(o.get("approval_reply", ""), o["order"], o.get("ticket_index", 1))
        if not ok:
            breaks.append(f"{o['order_id']}: no valid approval ({why})")
    approved: set[tuple[int, str]] = set()
    for e in log:
        key = (e["index"], e["at"][:10])
        if e.get("event") == "approve" and e.get("accepted"):
            approved.add(key)
        elif e.get("event") == "result" and e.get("status") in _SENT and key not in approved:
            breaks.append(f"ticket #{e['index']} {e['at'][:10]}: {e['status']} without an approval")
    return breaks


def review() -> dict:
    cfg = load_config()
    trades = read_json(journal.journal_path(), {"trades": []})["trades"]
    ledger = read_json(home() / "paper_ledger.json", {}) or {}
    log = read_json(output_path("tickets"), {"log": []}).get("log", [])
    stats = trade_stats(trades, cfg["capital_inr"])
    breaks = rule_breaks(ledger, log)
    return {"stats": stats, "slippage": slippage_stats(ledger), "rule_breaks": breaks,
            "open_positions": ledger.get("positions", {}),
            "promotion_gate": {"min_closed_trades": MIN_PAPER_TRADES,
                               "closed_trades_ok": stats["closed_trades"] >= MIN_PAPER_TRADES,
                               "no_rule_breaks": not breaks,
                               "still_manual": ["charges match Groww contract notes",
                                                "DDPI enabled in the Groww app"]}}
