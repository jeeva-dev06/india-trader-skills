"""Paths, config loading and atomic JSON I/O for the `trader/` runtime workspace.

The workspace root is `$INDIA_TRADER_HOME` if set, else `<repo>/trader`. Every skill writes its
handoff artefact to `trader/outputs/<name>.json` and nothing else.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

BROKER_MODES = ("paper", "groww_mcp", "groww_api", "groww_chrome")

DEFAULT_CONFIG: dict = {
    "capital_inr": 500000,
    "broker_mode": "paper",
    "secondary_broker": None,            # e.g. "kite_mcp"
    "max_risk_pct_per_trade": 1.0,       # of capital, entry-to-stop loss incl. charges
    "max_position_pct": 20.0,            # of capital, single stock after the fill
    "max_sector_pct": 35.0,
    "cash_buffer_pct": 10.0,
    "daily_loss_limit_pct": 2.0,
    "weekly_loss_limit_pct": 5.0,
    "max_orders_per_day": 5,
    "min_reward_risk": 1.5,
    "charge_drag_warn_pct": 15.0,        # warn when round-trip charges exceed this % of gross stop risk
    "min_order_inr": 1000,
    "max_order_inr": 150000,
    "allow_fno": False,
    "verified_lot_sizes": {},            # stock F&O only, e.g. {"SYMBOL": 500}; you verify each one
    "allow_short": False,
    "allow_intraday": True,
    "allow_surveillance": False,          # ASM/GSM/ESM/T2T names blocked unless true
    "require_stop_loss": True,
    "min_mcap_cr": 500.0,
    "min_avg_traded_value_cr": 5.0,
    "mis_square_off": "15:10",
    "mis_entry_start": "09:30",           # no new MIS entries outside this window
    "mis_entry_end": "14:30",
    "mis_exit_by": "15:05",               # sell MIS yourself by now: broker auto square-off is charged
    "mis_min_traded_value_cr": 100.0,     # leverage applies only to stocks at least this liquid
    "quote_max_age_min": 5,
    "intraday_quote_max_age_s": 15,     # a quote older than this is stale for intraday pricing
    "pass_max_age_min": 15,               # groww_chrome: how old a risk PASS may be
    "slippage_override_pct": None,
    "blocked_symbols": [],
    "expected_static_ip": "",
    "paper_starting_cash_inr": None,     # defaults to capital_inr
}


def home() -> Path:
    env = os.environ.get("INDIA_TRADER_HOME")
    return Path(env).expanduser().resolve() if env else REPO_ROOT / "trader"


def outputs_dir() -> Path:
    d = home() / "outputs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def output_path(name: str) -> Path:
    if not name.endswith(".json"):
        name += ".json"
    return outputs_dir() / name


def read_json(path: Path | str, default=None):
    p = Path(path)
    if not p.exists():
        return copy.deepcopy(default)
    with p.open(encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: Path | str, data) -> Path:
    """Atomic write: temp file in the same directory, then replace."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=p.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False, default=str)
            fh.write("\n")
        os.replace(tmp, p)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return p


class ConfigError(ValueError):
    pass


def load_config(path: Path | str | None = None) -> dict:
    """trader/config.json merged over DEFAULT_CONFIG and validated. Missing file = defaults."""
    p = Path(path) if path else home() / "config.json"
    user = read_json(p, {}) or {}
    if not isinstance(user, dict):
        raise ConfigError("config.json must be a JSON object")
    secretish = [k for k in user if any(w in k.lower() for w in ("secret", "token", "password", "api_key"))]
    if secretish:
        raise ConfigError(f"config.json must not hold credentials ({', '.join(secretish)}); "
                          "use environment variables")
    cfg = {**DEFAULT_CONFIG, **{k: v for k, v in user.items() if not k.startswith("_")}}
    if cfg["broker_mode"] not in BROKER_MODES:
        raise ConfigError(f"broker_mode must be one of {BROKER_MODES}")
    for key in ("capital_inr", "max_risk_pct_per_trade", "max_position_pct", "cash_buffer_pct",
                "daily_loss_limit_pct", "weekly_loss_limit_pct", "min_reward_risk"):
        if not isinstance(cfg[key], (int, float)) or cfg[key] < 0:
            raise ConfigError(f"{key} must be a non-negative number")
    if cfg["capital_inr"] <= 0:
        raise ConfigError("capital_inr must be > 0")
    if cfg["max_risk_pct_per_trade"] > 5:
        raise ConfigError("max_risk_pct_per_trade above 5% is refused")
    cfg["blocked_symbols"] = [str(s).upper() for s in cfg.get("blocked_symbols") or []]
    return cfg


def fingerprint(obj) -> str:
    """Stable SHA-256 of a JSON-serialisable object (used to bind verdicts to exact orders)."""
    canon = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]
