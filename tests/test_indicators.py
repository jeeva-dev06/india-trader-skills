import pytest

from shared import indicators as ind


def flat_bars(n=30, price=100.0, rng=2.0):
    return [{"date": f"2026-01-{(i % 28) + 1:02d}", "open": price, "high": price + rng / 2,
             "low": price - rng / 2, "close": price, "volume": 1000.0} for i in range(n)]


def test_sma_and_ema():
    assert ind.sma([1, 2, 3, 4, 5], 3) == [None, None, 2, 3, 4]
    e = ind.ema([1, 2, 3, 4, 5, 6], 3)
    assert e[:2] == [None, None] and e[2] == 2.0
    assert e[3] == pytest.approx(3.0) and e[5] == pytest.approx(5.0)


def test_rsi_extremes():
    up = list(range(1, 40))
    assert ind.rsi(up)[-1] == 100.0
    down = list(range(40, 1, -1))
    assert ind.rsi(down)[-1] == pytest.approx(0.0)
    assert ind.rsi([5.0] * 30)[-1] == 50.0
    assert ind.rsi(up)[13] is None and ind.rsi(up)[14] is not None


def test_rsi_known_value():
    closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03,
              45.61, 46.28, 46.28, 46.00, 46.03, 46.41, 46.22, 45.64]
    r = ind.rsi(closes, 14)
    assert r[14] == pytest.approx(70.46, abs=0.05)        # classic Wilder example


def test_atr_constant_range():
    a = ind.atr(flat_bars(), 14)
    assert a[13] == pytest.approx(2.0) and a[-1] == pytest.approx(2.0)


def test_bollinger_flat_series():
    bb = ind.bollinger([10.0] * 25, 20)
    assert bb["upper"][-1] == bb["lower"][-1] == bb["middle"][-1] == 10.0


def test_macd_lengths():
    m = ind.macd([float(i) for i in range(60)])
    assert len(m["macd"]) == 60 and m["signal"][-1] is not None
    assert m["histogram"][-1] == pytest.approx(0.0, abs=1e-9)   # linear series: macd constant


def test_vwap_resets_per_session():
    bars = [{"date": "2026-12-09T09:15", "high": 11, "low": 9, "close": 10, "volume": 100},
            {"date": "2026-12-09T09:20", "high": 13, "low": 11, "close": 12, "volume": 100},
            {"date": "2026-12-10T09:15", "high": 21, "low": 19, "close": 20, "volume": 50}]
    v = ind.vwap(bars)
    assert v == [10.0, 11.0, 20.0]


def test_fibonacci_levels():
    f = ind.fibonacci(100, 200, "up")
    assert f["retracements"]["0.618"] == pytest.approx(138.2)
    assert f["extensions"]["1.618"] == pytest.approx(261.8)
    with pytest.raises(ValueError):
        ind.fibonacci(200, 100)


def test_adx_trending_up():
    bars = [{"date": str(i), "open": 100 + i, "high": 101 + i, "low": 99.5 + i, "close": 100.8 + i,
             "volume": 1} for i in range(80)]
    out = ind.adx(bars)
    assert out["adx"][-1] > 40 and out["plus_di"][-1] > out["minus_di"][-1]


def test_rsi_bullish_divergence_detected():
    # Price makes a lower low while momentum into the second low is weaker (smaller drop).
    closes = [100 - i * 2 for i in range(15)]                       # 100 -> 72 hard fall
    closes += [72 + i for i in range(1, 8)]                          # bounce to 79
    closes += [79 - i * 1.2 for i in range(1, 8)]                    # gentle drift to ~70.6
    closes += [71 + i for i in range(1, 8)]                          # recovery
    found = ind.rsi_divergence(closes, period=5, left=3, right=3, lookback=60)
    assert any(d["type"] == "bullish" for d in found)


def test_chandelier_and_pivots_and_levels():
    bars = flat_bars(40)
    ch = ind.chandelier_exit(bars, 22, 3.0)
    assert ch[-1] == pytest.approx(101.0 - 6.0)
    assert ind.pivots([1, 2, 5, 2, 1, 2, 1], 2, 2)["highs"] == [2]
    lv = ind.support_resistance([{"high": h, "low": h - 5} for h in [10, 12, 20, 12, 10, 12, 20.1, 12, 10]], 2, 2)
    assert lv[0]["touches"] >= 2


def test_resample_weekly(bars):
    wk = ind.resample(bars, "W")
    assert len(wk) < len(bars) / 4.5
    assert wk[0]["high"] == max(b["high"] for b in bars[:len(bars)] if b["date"] <= wk[0]["date"])
