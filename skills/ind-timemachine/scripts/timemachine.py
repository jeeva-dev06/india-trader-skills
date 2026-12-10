#!/usr/bin/env python3
"""Historical setup replay + Monte Carlo stress test with Groww/statutory costs and slippage.

  python timemachine.py RELIANCE --file daily.json [--stop-atr 1.5 --target-r 2 --time-stop 15]
                       [--runs 10000 --seed 42 --risk-pct 1 --slippage-pct 0.05]
Use --from-plan to take the stop (in ATR) and first target (in R) from outputs/plan.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import replay_engine, symbols  # noqa: E402
from shared.data_provider import DataError, get_bars  # noqa: E402
from shared.india_constants import constants_meta  # noqa: E402
from shared.workspace import load_config, output_path, read_json, write_json  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("symbol")
    p.add_argument("--file")
    p.add_argument("--stop-atr", type=float, default=1.5)
    p.add_argument("--target-r", type=float, default=2.0)
    p.add_argument("--time-stop", type=int, default=15)
    p.add_argument("--slippage-pct", type=float, default=0.05)
    p.add_argument("--runs", type=int, default=replay_engine.DEFAULT_RUNS)
    p.add_argument("--trades-per-run", type=int, default=100)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--risk-pct", type=float)
    p.add_argument("--from-plan", action="store_true")
    p.add_argument("--no-write", action="store_true")
    a = p.parse_args(argv)
    cfg = load_config()
    if a.from_plan:
        plan = read_json(output_path("plan"), None)
        if not plan or not plan.get("atr"):
            print("error: no plan.json with atr", file=sys.stderr)
            return 2
        risk = plan["entry"]["price"] - plan["stop"]["price"]
        a.stop_atr = round(risk / plan["atr"], 3)
        a.target_r = plan["targets"][0]["r"]
        a.time_stop = plan.get("time_stop_days", a.time_stop)
    try:
        bars, src = get_bars(a.symbol, file=a.file, period="5y")
    except (DataError, symbols.SymbolError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    sig = replay_engine.signals_ema_pullback(bars)
    rep = replay_engine.replay(bars, sig, a.stop_atr, a.target_r, a.time_stop, a.slippage_pct / 100)
    out = {"symbol": symbols.to_exchange(a.symbol), "source": src, "bars": len(bars),
           "setup": "ema20/50 uptrend + RSI(14) dip below 45", "signals": len(sig),
           "replay": {"params": rep["params"], "stats": rep["stats"], "trades": rep["trades"][-25:]}}
    rs = [t["r_multiple"] for t in rep["trades"]]
    if len(rs) >= 10:
        out["monte_carlo"] = replay_engine.monte_carlo(
            rs, a.risk_pct or cfg["max_risk_pct_per_trade"], a.trades_per_run, a.runs, a.seed)
        out["verdict"] = ("edge_positive" if out["monte_carlo"]["expectancy_r"] > 0.1
                          and out["monte_carlo"]["risk_of_ruin"] < 0.05 else "edge_unproven")
    else:
        out["monte_carlo"] = None
        out["verdict"] = "insufficient_sample"
        out["note"] = f"only {len(rs)} trades; need >= 10 before trusting any statistic"
    out.update(constants_meta())
    if not a.no_write:
        write_json(output_path("replay"), out)
    print(json.dumps({k: v for k, v in out.items() if k != "replay"} |
                     {"replay_stats": rep["stats"]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
