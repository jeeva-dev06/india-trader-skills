"""The hosted Groww MCP server's tools, as discovered on 10 Dec 2026.

The server is read-only / ticket-only: it exposes no place, modify or cancel order tool (its
consent screen mentions orders, the tool list does not). Orders are placed by the user in the
Groww app from an approved ticket. Re-run the discovery if the server changes.

    python -m shared.brokers.mcp_check
"""
from __future__ import annotations

import json
import sys

from .capabilities import classify

SERVER = "groww"
ACCESS = "read_only"
EXECUTION = "ticket_only"
DISCOVERED = "2026-12-10"

GROWW_TOOLS = (
    "calculate_equity_margin",
    "calculate_fno_margin",
    "calculator",
    "curate_symbols",
    "fetch_curated_fno",
    "fetch_etf_screener",
    "fetch_fundamentals_screener",
    "fetch_historical_candle_data",
    "fetch_ipo_details",
    "fetch_ipo_listings",
    "fetch_market_movers_and_trending_stocks_funds",
    "fetch_stocks_fundamental_data",
    "fetch_technical_screener",
    "fno_mcx_contracts_search_tool",
    "get_atm_straddle_chart",
    "get_available_margin_details",
    "get_budget_announcement",
    "get_equity_portfolio_holdings",
    "get_greeks_for_fno_contract",
    "get_greeks_for_fno_symbol",
    "get_historical_candlestick_patterns",
    "get_historical_technical_indicators",
    "get_ltp",
    "get_mutualfund_details",
    "get_my_trading_positions_today",
    "get_open_interest_analysis",
    "get_order_details",
    "get_payoff_chart_steps",
    "get_quotes_and_depth",
    "get_specific_stock_position",
    "resolve_market_time_and_calendar",
)


def tool_names(prefix: str = f"mcp__{SERVER}__") -> list[str]:
    return [prefix + t for t in GROWW_TOOLS]


def report() -> dict:
    caps = classify(tool_names())
    return {"server": SERVER, "access": ACCESS, "execution": EXECUTION, "discovered": DISCOVERED,
            "tool_count": len(GROWW_TOOLS), "tools": list(GROWW_TOOLS), "mode_hint": caps["mode_hint"]}


def main() -> int:
    print(json.dumps(report(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
