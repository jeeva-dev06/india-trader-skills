"""Shared fixtures. Every test runs against a temporary INDIA_TRADER_HOME, never the real trader/."""
from __future__ import annotations

import datetime as dt
import math
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from shared.india_constants import IST  # noqa: E402

FIXED_NOW = dt.datetime(2026, 12, 10, 10, 30, tzinfo=IST)     # Thursday, a trading day
FIXED_TODAY = FIXED_NOW.date()


@pytest.fixture(autouse=True)
def tmp_home(tmp_path, monkeypatch):
    home = tmp_path / "trader"
    (home / "outputs").mkdir(parents=True)
    monkeypatch.setenv("INDIA_TRADER_HOME", str(home))
    for var in ("GROWW_AUTH_TOKEN", "GROWW_API_KEY", "GROWW_API_SECRET", "GROWW_STATIC_IP_PROXY",
                "GROWW_ENABLE_LIVE_ORDERS"):
        monkeypatch.delenv(var, raising=False)
    return home


def make_bars(n: int = 400, seed: int = 7, start_price: float = 1000.0, drift: float = 0.0008,
              start: dt.date = dt.date(2025, 1, 1)) -> list[dict]:
    """Deterministic daily bars on weekdays: drift + sine cycle + seeded noise."""
    rng = random.Random(seed)
    bars, px, d = [], start_price, start
    while len(bars) < n:
        if d.weekday() < 5:
            i = len(bars)
            ret = drift + 0.012 * math.sin(i / 9) / 9 + rng.gauss(0, 0.011)
            o = px
            c = max(1.0, px * (1 + ret))
            h = max(o, c) * (1 + abs(rng.gauss(0, 0.004)))
            lo = min(o, c) * (1 - abs(rng.gauss(0, 0.004)))
            bars.append({"date": d.isoformat(), "open": round(o, 2), "high": round(h, 2),
                         "low": round(lo, 2), "close": round(c, 2),
                         "volume": float(100000 + rng.randint(0, 50000))})
            px = c
        d += dt.timedelta(days=1)
    return bars


@pytest.fixture
def bars():
    return make_bars()


@pytest.fixture
def cfg():
    from shared.workspace import DEFAULT_CONFIG
    return dict(DEFAULT_CONFIG)


@pytest.fixture
def good_market():
    return {"RELIANCE": {"ltp": 2450.0, "prev_close": 2440.0, "circuit_band_pct": 20,
                         "mcap_cr": 1_650_000, "avg_traded_value_cr": 1500.0, "sector": "ENERGY",
                         "surveillance": []},
            "INFY": {"ltp": 1500.0, "prev_close": 1490.0, "circuit_band_pct": 20, "mcap_cr": 620_000,
                     "avg_traded_value_cr": 900.0, "sector": "IT", "surveillance": []}}


@pytest.fixture
def good_order():
    return {"symbol": "RELIANCE", "side": "BUY", "qty": 40, "order_type": "LIMIT", "price": 2450.0,
            "product": "CNC", "stop_loss": 2380.0, "target": 2600.0, "sector": "ENERGY",
            "setup": "pullback_to_ema20"}
