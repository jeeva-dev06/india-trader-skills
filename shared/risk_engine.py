"""Hard PASS/BLOCK rule engine. Deterministic; no agent can override it.

`evaluate()` is a pure function. Orders are checked in sequence as if every earlier PASS filled,
so a batch that is fine order-by-order but breaks a limit together is caught. Missing market data
for a new entry is a BLOCK (fail closed), never an assumption.

Inputs
  orders    list of order dicts (see shared.brokers.base.Order)
  config    shared.workspace.load_config()
  portfolio {"cash": float, "positions": {SYM: {"qty", "avg_price", "sector", "ltp"?}}}
  market    {SYM: {"ltp", "prev_close", "circuit_band_pct", "mcap_cr", "avg_traded_value_cr",
                   "sector", "surveillance": [..], "fno_ban": bool}}
  history   {"placed_today": [order keys], "realized_today": float, "realized_week": float,
             "unrealized": float}
"""
from __future__ import annotations

import datetime as dt

from . import charges_calc, derivatives, market_calendar, session, symbols
from .brokers.base import Order
from .india_constants import IST, constants_meta
from .workspace import fingerprint


def _hhmm(s: str) -> dt.time:
    h, m = s.split(":")
    return dt.time(int(h), int(m))


def parse_band(value) -> tuple[float | None, bool]:
    """(band_pct, no_band). NSE shows "No Band" for F&O stocks; unreadable values stay unknown."""
    if value is None:
        return None, False
    if isinstance(value, str):
        if value.strip().lower().replace(" ", "").replace("_", "") == "noband":
            return None, True
        try:
            value = float(value.strip().rstrip("%"))
        except ValueError:
            return None, False
    return float(value), False


def no_setup(o: Order) -> list[str]:
    """Why an entry has no tradeable setup (empty list: it has one). Exits are never checked."""
    if o.study_only:
        return ["no_setup: study-only plan (timeframes not aligned); never tradeable"]
    name = o.setup.strip().lower() if isinstance(o.setup, str) else ""
    if name in ("", "none"):
        return ["no_setup: the order names no chart setup; entries need one from ind-plan"]
    return []


def index_gate(o: Order) -> list[str]:
    """Why a long MIS entry may not trade on NIFTY's intraday direction (empty list: it may).
    BEARISH blocks; a missing or unread direction blocks too (fail closed). Exits are never checked."""
    if o.side != "BUY" or o.product != "MIS" or o.segment != "CASH":
        return []
    d = o.index_direction.strip().upper() if isinstance(o.index_direction, str) else ""
    if d == "BEARISH":
        return ["index: NIFTY intraday direction is BEARISH; long MIS entries are blocked"]
    if d not in ("BULLISH", "CHOPPY"):
        return ["index: NIFTY intraday direction missing or unread (fail closed); "
                "build the plan with --index <NIFTY 5m bars>"]
    return []


def evaluate(orders: list[dict], config: dict, portfolio: dict, market: dict,
             history: dict | None = None, now: dt.datetime | None = None) -> dict:
    now = (now or dt.datetime.now(IST)).astimezone(IST)
    history = history or {}
    cap = float(config["capital_inr"])
    cash = float(portfolio.get("cash", cap))
    positions = {k.upper(): dict(v) for k, v in (portfolio.get("positions") or {}).items()}
    placed_today = list(history.get("placed_today", []))
    seen_batch: set[tuple[str, str]] = set()
    status = market_calendar.market_status(now)

    # Drawdown limits use realised + open (unrealised) P&L, measured against capital.
    day_pnl = float(history.get("realized_today", 0.0)) + float(history.get("unrealized", 0.0))
    week_pnl = float(history.get("realized_week", 0.0)) + float(history.get("unrealized", 0.0))
    day_halt = day_pnl <= -cap * config["daily_loss_limit_pct"] / 100
    week_halt = week_pnl <= -cap * config["weekly_loss_limit_pct"] / 100

    def position_value(sym: str, pos: dict) -> float:
        px = (market.get(sym) or {}).get("ltp") or pos.get("ltp") or pos.get("avg_price", 0)
        return pos["qty"] * float(px)

    verdicts = []
    for idx, raw in enumerate(orders, start=1):
        reasons: list[str] = []
        warnings: list[str] = []
        metrics: dict = {}
        try:
            o = Order.from_dict(raw)
        except TypeError as e:
            verdicts.append({"index": idx, "order": raw, "fingerprint": None, "verdict": "BLOCK",
                             "reasons": [f"format: {e}"], "warnings": [], "metrics": {}})
            continue
        reasons += [f"format: {e}" for e in o.validate()]
        reasons += derivatives.gate(o, config, now.date())
        try:
            sym, _exch = symbols.parse(o.symbol, o.charges_exchange)
        except symbols.SymbolError as e:
            reasons.append(f"symbol: {e}")
            sym = o.symbol
        if reasons:     # a malformed order is blocked before any arithmetic touches it
            verdicts.append({"index": idx, "order": o.to_dict(), "fingerprint": o.key(), "verdict": "BLOCK",
                             "reasons": reasons, "warnings": [], "metrics": {}})
            continue
        cid = o.contract_id.upper()
        m = market.get(cid) or {}
        if o.is_derivative:   # prices are per contract; only flags and sector come from the underlying
            under = market.get(sym) or {}
            m = {**{k: under[k] for k in ("surveillance", "fno_ban", "sector") if k in under}, **m}
        held = positions.get(cid, {}).get("qty", 0)
        is_entry = o.side == "BUY" or (o.side == "SELL" and o.qty > held)
        price = o.price or o.trigger_price or m.get("ltp")
        if not price:
            reasons.append("data: no price (order price or market ltp) to value the order")
            price = 0.0
        value = price * o.qty

        # --- calendar / session
        if not status["is_trading_day"]:
            warnings.append(f"market closed today ({status['holiday'] or 'weekend'}); order would be AMO")
        if not status["calendar_known"]:
            warnings.append("holiday list for this year is not loaded; expiry/holiday checks are partial")
        lev = session.leverage_for(o.product, m, config) if o.side == "BUY" and o.segment == "CASH" else 1.0
        if o.product == "MIS" and is_entry:          # exits are never held back by the intraday rules
            warnings.append(session.square_off_warning(config))
            if o.segment == "CASH" and status["is_trading_day"] and not session.in_entry_window(now, config):
                reasons.append(f"intraday: entries only {config.get('mis_entry_start', '09:30')}-"
                               f"{config.get('mis_entry_end', '14:30')} IST")
            if not config["allow_intraday"]:
                reasons.append("intraday: MIS disabled in config")
            if now.time() >= _hhmm(config["mis_square_off"]):
                reasons.append(f"intraday: past MIS square-off time {config['mis_square_off']}")
            if not status["is_trading_day"]:
                reasons.append("intraday: no MIS orders on a non-trading day")
            reasons += index_gate(o)
            if o.side == "BUY" and str(o.index_direction or "").upper() == "CHOPPY":
                warnings.append("index: NIFTY intraday direction is CHOPPY; the long has no market tailwind")

        if is_entry:                                 # a good reward:risk never replaces a setup
            reasons += no_setup(o)

        # --- permissions
        if sym in config["blocked_symbols"] and is_entry:
            reasons.append("blocked: symbol is on blocked_symbols")
        if o.side == "SELL" and o.qty > held and not config["allow_short"]:
            reasons.append(f"short: selling {o.qty} but holding {held} (allow_short=false)")
        flags = [str(f).upper() for f in m.get("surveillance") or []]
        if flags and is_entry and not config["allow_surveillance"]:
            reasons.append(f"surveillance: {', '.join(flags)} - new entries blocked")
        if m.get("fno_ban") and o.is_derivative and is_entry:
            reasons.append("surveillance: security in F&O ban period (only reducing allowed)")

        # --- hygiene filters for new cash entries
        if is_entry and o.segment == "CASH":
            mcap, atv = m.get("mcap_cr"), m.get("avg_traded_value_cr")
            if mcap is None or atv is None:
                reasons.append("data: mcap_cr / avg_traded_value_cr missing (fail closed)")
            else:
                if mcap < config["min_mcap_cr"]:
                    reasons.append(f"liquidity: mcap ₹{mcap:,.0f} Cr < ₹{config['min_mcap_cr']:,.0f} Cr")
                if atv < config["min_avg_traded_value_cr"]:
                    reasons.append(f"liquidity: avg traded value ₹{atv:,.2f} Cr < "
                                   f"₹{config['min_avg_traded_value_cr']:,.2f} Cr")

        # --- circuit band
        pc = m.get("prev_close")
        band, no_band = parse_band(m.get("circuit_band_pct"))
        if no_band:
            metrics["circuit_range"] = "no_fixed_band"
        elif band and pc and o.price:
            lo, hi = pc * (1 - band / 100), pc * (1 + band / 100)
            metrics["circuit_range"] = [round(lo, 2), round(hi, 2)]
            if not lo <= o.price <= hi:
                reasons.append(f"circuit: price {o.price} outside {band}% band [{lo:.2f}, {hi:.2f}]")
            elif o.side == "BUY" and o.price >= hi * 0.995:
                warnings.append("circuit: price within 0.5% of the upper circuit")
        elif is_entry and o.segment == "CASH" and band is None:
            warnings.append("circuit: band unknown; check the stock's price band before placing")

        # --- stop / reward-risk / risk per trade (long entries)
        if o.side == "BUY" and is_entry:
            stop, target = o.stop_loss, o.target
            if config["require_stop_loss"] and not stop:
                reasons.append("stop: every entry needs a stop_loss")
            if stop and price and stop >= price:
                reasons.append("stop: stop_loss must be below the entry price for a long")
            if not target:
                reasons.append("target: every entry needs a target")
            if stop and target and price and stop < price < target:
                seg, exch = o.charges_segment, o.charges_exchange
                parts = charges_calc.reward_risk(seg, price, stop, target, o.qty, exchange=exch)
                cost_loss, cost_win = parts["charges_at_stop"], parts["charges_at_target"]
                risk_inr = (price - stop) * o.qty + cost_loss
                reward_inr = (target - price) * o.qty - cost_win
                rr = reward_inr / risk_inr if risk_inr > 0 else 0.0
                metrics.update({"risk_inr": round(risk_inr, 2), "reward_inr": round(reward_inr, 2),
                                "reward_risk_net": round(rr, 3), "gross_rr": parts["gross_rr"],
                                "net_rr": parts["net_rr"], "charges_if_stopped": round(cost_loss, 2),
                                "charges_at_target": round(cost_win, 2),
                                "breakeven": round(charges_calc.breakeven_sell(seg, price, o.qty,
                                                                               exchange=exch), 2)})
                max_risk = cap * config["max_risk_pct_per_trade"] / 100
                if risk_inr > max_risk:
                    reasons.append(f"risk: ₹{risk_inr:,.0f} at stop > max ₹{max_risk:,.0f} "
                                   f"({config['max_risk_pct_per_trade']}% of capital)")
                if reward_inr <= 0:
                    reasons.append("charges: target does not cover round-trip charges")
                elif rr < config["min_reward_risk"]:
                    reasons.append(f"reward-risk: net {rr:.2f} < minimum {config['min_reward_risk']}")
            elif stop and target and price and not (stop < price < target):
                reasons.append("plan: need stop < entry < target")

        # --- size, position, sector, cash
        if o.side == "BUY":
            if value < config["min_order_inr"]:
                reasons.append(f"size: ₹{value:,.0f} below min_order_inr ₹{config['min_order_inr']:,}")
            if value > config["max_order_inr"]:
                reasons.append(f"size: ₹{value:,.0f} above max_order_inr ₹{config['max_order_inr']:,}")
            margin = value / lev                              # own money tied up; equals value at 1x
            if lev > 1:
                metrics.update({"leverage": lev, "margin_required": round(margin, 2)})
            new_pos_val = position_value(cid, positions.get(cid, {"qty": 0, "avg_price": price})) + margin
            pos_pct = new_pos_val / cap * 100
            metrics["position_pct_after"] = round(pos_pct, 2)
            if pos_pct > config["max_position_pct"] + 1e-9:
                reasons.append(f"position: {pos_pct:.1f}% of capital > max {config['max_position_pct']}%")
            sector = (o.sector or m.get("sector") or "UNKNOWN").upper()
            if sector == "UNKNOWN":
                warnings.append("sector unknown; sector cap applied to an UNKNOWN bucket")
            sector_val = margin + sum(position_value(s, p) for s, p in positions.items()
                                     if (p.get("sector") or (market.get(s) or {}).get("sector")
                                         or "UNKNOWN").upper() == sector)
            sec_pct = sector_val / cap * 100
            metrics["sector_pct_after"] = round(sec_pct, 2)
            if sec_pct > config["max_sector_pct"] + 1e-9:
                reasons.append(f"sector: {sector} {sec_pct:.1f}% > max {config['max_sector_pct']}%")
            buy_charges = charges_calc.calculate(o.charges_segment, price, 0, o.qty,
                                                 exchange=o.charges_exchange)["total_charges"] if price else 0
            cash_after = cash - margin - buy_charges
            buffer = cap * config["cash_buffer_pct"] / 100
            metrics["cash_after"] = round(cash_after, 2)
            if cash_after < buffer:
                reasons.append(f"cash: ₹{cash_after:,.0f} left < buffer ₹{buffer:,.0f} (no margin)")
            if day_halt:
                reasons.append(f"drawdown: daily loss limit hit (P&L ₹{day_pnl:,.0f}); no new buys today")
            if week_halt:
                reasons.append(f"drawdown: weekly loss limit hit (P&L ₹{week_pnl:,.0f}); no new buys this week")

        # --- duplicates and daily count
        k = (cid, o.side)
        if k in seen_batch:
            reasons.append(f"duplicate: {o.side} {sym} twice in this batch")
        okey = o.key()
        if okey in placed_today:
            reasons.append("duplicate: identical order already placed today")
        n_today = len(placed_today) + sum(1 for v in verdicts if v["verdict"] == "PASS")
        if is_entry and n_today >= config["max_orders_per_day"]:
            reasons.append(f"daily limit: {config['max_orders_per_day']} orders per day reached")

        verdict = "BLOCK" if reasons else "PASS"
        if verdict == "PASS":
            seen_batch.add(k)
            if o.side == "BUY":
                cash -= value / lev + (buy_charges if price else 0)
                pos = positions.setdefault(cid, {"qty": 0, "avg_price": price, "sector": o.sector or m.get("sector")})
                pos["avg_price"] = (pos["avg_price"] * pos["qty"] + value) / (pos["qty"] + o.qty)
                pos["qty"] += o.qty
            else:
                cash += value
                if cid in positions:
                    positions[cid]["qty"] = max(0, positions[cid]["qty"] - o.qty)
        verdicts.append({"index": idx, "order": o.to_dict(), "fingerprint": okey, "verdict": verdict,
                         "reasons": reasons, "warnings": warnings, "metrics": metrics})

    passed = sum(v["verdict"] == "PASS" for v in verdicts)
    return {"date": now.date().isoformat(), "generated_at": now.isoformat(),
            "config_fingerprint": fingerprint(config), "market_phase": status["phase"],
            "summary": {"passed": passed, "blocked": len(verdicts) - passed,
                        "daily_pnl": day_pnl, "weekly_pnl": week_pnl,
                        "cash_after_passed": round(cash, 2)},
            "verdicts": verdicts, **constants_meta(now.date()),
            "disclaimer": "A PASS is a rules check, not a recommendation or the user's approval."}
