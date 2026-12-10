"""Historical setup replay (walk-forward) and Monte Carlo stress test with Indian costs.

Replay: walk bars forward from each signal date, entering at the next bar's open plus slippage,
exiting at stop / target / time stop with gap-through handling (a gap below the stop fills at
the open, not the stop). Every trade's P&L includes Groww + statutory charges.

Monte Carlo: bootstrap the per-trade R multiples (net of charges) N times (default 10,000) with a
fixed seed, and report expectancy, drawdown percentiles and risk of ruin.
"""
from __future__ import annotations

import random
import statistics

from . import charges_calc, indicators

DEFAULT_RUNS = 10_000


def simulate_trade(bars: list[dict], start: int, stop_atr: float, target_r: float,
                   time_stop: int, slippage: float, atr_series: list, qty: int = 100,
                   segment: str = "delivery") -> dict | None:
    """Enter at bars[start] open. Stop = entry - stop_atr*ATR(signal bar). Target = entry + target_r*risk."""
    if start >= len(bars) or atr_series[start - 1] is None:
        return None
    entry = bars[start]["open"] * (1 + slippage)
    risk = stop_atr * atr_series[start - 1]
    if risk <= 0:
        return None
    stop, target = entry - risk, entry + target_r * risk
    exit_px, reason, exit_i = None, None, None
    for i in range(start, min(len(bars), start + time_stop)):
        b = bars[i]
        if b["open"] <= stop and i > start:            # gap through the stop
            exit_px, reason, exit_i = b["open"], "gap_stop", i
            break
        if b["low"] <= stop:                           # stop first when both touch (conservative)
            exit_px, reason, exit_i = stop, "stop", i
            break
        if b["open"] >= target and i > start:
            exit_px, reason, exit_i = b["open"], "gap_target", i
            break
        if b["high"] >= target:
            exit_px, reason, exit_i = target, "target", i
            break
    if exit_px is None:
        exit_i = min(len(bars), start + time_stop) - 1
        exit_px, reason = bars[exit_i]["close"], "time_stop"
    exit_px *= (1 - slippage)
    ch = charges_calc.calculate(segment, entry, exit_px, qty)["total_charges"]
    net = (exit_px - entry) * qty - ch
    return {"entry_date": bars[start]["date"], "exit_date": bars[exit_i]["date"], "entry": entry,
            "exit": exit_px, "reason": reason, "bars_held": exit_i - start + 1,
            "charges": ch, "net_pnl": net, "r_multiple": net / (risk * qty)}


def signals_ema_pullback(bars: list[dict], fast: int = 20, slow: int = 50, rsi_max: float = 45.0) -> list[int]:
    """Built-in demo setup: uptrend (EMA fast > slow, close > slow) and RSI(14) dips below rsi_max."""
    closes = [b["close"] for b in bars]
    ef, es, r = indicators.ema(closes, fast), indicators.ema(closes, slow), indicators.rsi(closes)
    out = []
    for i in range(1, len(bars)):
        if None in (ef[i], es[i], r[i], r[i - 1]):
            continue
        if ef[i] > es[i] and closes[i] > es[i] and r[i] < rsi_max <= r[i - 1]:
            out.append(i)
    return out


def replay(bars: list[dict], signal_idx: list[int], stop_atr: float = 1.5, target_r: float = 2.0,
           time_stop: int = 15, slippage: float = 0.0005, qty: int = 100, segment: str = "delivery",
           atr_period: int = 14) -> dict:
    a = indicators.atr(bars, atr_period)
    trades, busy_until = [], -1
    for s in signal_idx:
        if s + 1 <= busy_until:          # one position at a time
            continue
        t = simulate_trade(bars, s + 1, stop_atr, target_r, time_stop, slippage, a, qty, segment)
        if t:
            trades.append(t)
            busy_until = s + t["bars_held"]
    return {"params": {"stop_atr": stop_atr, "target_r": target_r, "time_stop": time_stop,
                       "slippage": slippage, "qty": qty, "segment": segment},
            "trades": trades, "stats": trade_stats(trades)}


def trade_stats(trades: list[dict]) -> dict:
    if not trades:
        return {"n": 0}
    rs = [t["r_multiple"] for t in trades]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    gp, gl = sum(wins), -sum(losses)
    return {"n": len(rs), "win_rate": len(wins) / len(rs), "avg_r": statistics.fmean(rs),
            "avg_win_r": statistics.fmean(wins) if wins else 0.0,
            "avg_loss_r": statistics.fmean(losses) if losses else 0.0,
            "profit_factor": gp / gl if gl else None,
            "total_net_pnl": sum(t["net_pnl"] for t in trades),
            "total_charges": sum(t["charges"] for t in trades),
            "exit_reasons": {k: sum(t["reason"] == k for t in trades)
                             for k in sorted({t["reason"] for t in trades})}}


def _pct(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * q
    f = int(k)
    c = min(f + 1, len(sorted_vals) - 1)
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def monte_carlo(r_multiples: list[float], risk_pct: float = 1.0, trades_per_run: int = 100,
                runs: int = DEFAULT_RUNS, seed: int = 42, ruin_drawdown_pct: float = 30.0,
                extra_cost_r: float = 0.0) -> dict:
    """Bootstrap R multiples into equity curves (fixed-fractional risk_pct per trade).

    extra_cost_r subtracts a further cost (e.g. extra slippage) from every trade, in R.
    """
    if not r_multiples:
        raise ValueError("need at least one R multiple")
    if runs <= 0 or trades_per_run <= 0:
        raise ValueError("runs and trades_per_run must be > 0")
    rng = random.Random(seed)
    f = risk_pct / 100
    finals, max_dds, ruined = [], [], 0
    for _ in range(runs):
        eq, peak, mdd = 1.0, 1.0, 0.0
        for _ in range(trades_per_run):
            r = rng.choice(r_multiples) - extra_cost_r
            eq *= max(0.0, 1 + f * r)
            peak = max(peak, eq)
            mdd = max(mdd, (peak - eq) / peak if peak else 1.0)
        finals.append(eq)
        max_dds.append(mdd * 100)
        if mdd * 100 >= ruin_drawdown_pct:
            ruined += 1
    finals.sort()
    max_dds.sort()
    return {"runs": runs, "trades_per_run": trades_per_run, "seed": seed, "risk_pct": risk_pct,
            "expectancy_r": statistics.fmean(r_multiples) - extra_cost_r,
            "final_equity_multiple": {"p5": _pct(finals, .05), "p50": _pct(finals, .5), "p95": _pct(finals, .95)},
            "max_drawdown_pct": {"p50": _pct(max_dds, .5), "p95": _pct(max_dds, .95), "p99": _pct(max_dds, .99)},
            "risk_of_ruin": ruined / runs, "ruin_threshold_drawdown_pct": ruin_drawdown_pct,
            "prob_loss_after_run": sum(1 for x in finals if x < 1.0) / runs}
