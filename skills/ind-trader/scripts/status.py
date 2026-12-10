#!/usr/bin/env python3
"""Pipeline status: config, constants freshness, market session, and which handoff files are current."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import market_calendar  # noqa: E402
from shared.india_constants import IST, freshness_warning  # noqa: E402
from shared.workspace import ConfigError, load_config, outputs_dir  # noqa: E402

PIPELINE = [("regime", "ind-regime"), ("screen", "ind-screener"), ("analysis", "ind-analyst"),
            ("smartmoney", "ind-smartmoney"), ("events", "ind-news"), ("technical", "ind-technical"),
            ("plan", "ind-plan"), ("replay", "ind-timemachine"), ("orders", "ind-budget"),
            ("risk_verdict", "ind-risk"), ("tickets", "ind-broker")]


def main() -> int:
    now = dt.datetime.now(IST)
    try:
        cfg = load_config()
        cfg_note = "ok"
    except ConfigError as e:
        print(json.dumps({"config_error": str(e)}, indent=2))
        return 2
    files = {}
    for name, skill in PIPELINE:
        p = outputs_dir() / f"{name}.json"
        if p.exists():
            mtime = dt.datetime.fromtimestamp(p.stat().st_mtime, IST)
            files[name] = {"skill": skill, "updated": mtime.isoformat(timespec="minutes"),
                           "today": mtime.date() == now.date()}
        else:
            files[name] = {"skill": skill, "updated": None, "today": False}
    nxt = next((v["skill"] for k, v in files.items() if not v["today"] and k not in
                ("analysis", "smartmoney", "replay")), "ind-broker (review tickets)")
    out = {"broker_mode": cfg["broker_mode"], "capital_inr": cfg["capital_inr"], "config": cfg_note,
           "market": market_calendar.market_status(now), "constants_warning": freshness_warning(now.date()),
           "handoff_files": files, "suggested_next_skill": nxt,
           "reminder": "Research and paper trading only. No order is placed without ind-risk PASS "
                       "and the user's explicit yes for that single order."}
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
