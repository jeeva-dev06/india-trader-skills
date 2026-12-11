"""Broker capability check: map the MCP tool names an agent can see to what skills may do.

MCP tools are not callable from Python, so the agent lists its connected tool names and passes
them here. The result (trader/outputs/capabilities.json) tells every skill which path to take:
read-only data, ticket-only (user places the order in the app), or MCP order placement.

    python -m shared.brokers.capabilities --tools "mcp__groww__get_holdings,mcp__groww__place_order"
"""
from __future__ import annotations

import argparse
import json
import re
import sys

from ..workspace import load_config, output_path, write_json

RULES = {
    "quotes": (r"ltp|quote|price|ohlc|market_data",),
    "candles": (r"candle|historical|stock_history|index_history|chart",),
    "holdings": (r"holding|portfolio",),
    "positions": (r"position",),
    "funds": (r"margin|fund|balance",),
    "orders_read": (r"get_orders?|order_book|order_list|order_status|order_history|trades",),
    "place_order": (r"place_.*order|create_.*order|^.*__buy|^.*__sell|new_order",),
    "modify_order": (r"modify.*order|update.*order",),
    "cancel_order": (r"cancel.*order|delete.*order",),
    "gtt": (r"gtt",),
    "fundamentals": (r"screener|fundamental|financial|ratio|peer|shareholding",),
    "announcements": (r"announcement|corporate|filing|insider|bulk|block_deal",),
}
DANGEROUS = (r"close_all|cancel_all|exit_all|square_off_all|force_gc",)


def server_of(tool: str) -> str:
    parts = tool.split("__")
    return parts[1] if len(parts) >= 3 and parts[0] == "mcp" else "unknown"


def classify(tools: list[str]) -> dict:
    tools = sorted({t.strip() for t in tools if t and t.strip()})
    caps: dict[str, list[str]] = {k: [] for k in RULES}
    dangerous = []
    for t in tools:
        low = t.lower()
        if any(re.search(p, low) for p in DANGEROUS):
            dangerous.append(t)
            continue
        for cap, pats in RULES.items():
            if any(re.search(p, low) for p in pats):
                caps[cap].append(t)
    servers = sorted({server_of(t) for t in tools})
    can_place = bool(caps["place_order"])
    return {
        "servers": servers,
        "tools": caps,
        "dangerous_tools_never_call": dangerous,
        "mode_hint": "mcp_orders" if can_place else ("read_only" if tools else "no_broker_tools"),
        "execution_path": ("MCP order tool, set to ask/Needs approval, after ind-risk PASS and a verbatim yes"
                           if can_place else "ticket only: the user places the order in the Groww app"),
        "notes": ["Groww: selling holdings needs DDPI authorisation in the Groww app.",
                  "Groww MCP sessions expire daily; re-authenticate each morning.",
                  "Never set an order tool to always-allow."],
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Classify available broker MCP tools")
    p.add_argument("--tools", default="", help="comma-separated MCP tool names")
    p.add_argument("--tools-file", help="file with one tool name per line")
    p.add_argument("--no-write", action="store_true")
    a = p.parse_args(argv)
    tools = [t for t in a.tools.split(",") if t]
    if a.tools_file:
        with open(a.tools_file, encoding="utf-8") as fh:
            tools += [ln.strip() for ln in fh if ln.strip()]
    result = classify(tools)
    result["broker_mode"] = load_config()["broker_mode"]
    if result["broker_mode"] == "groww_chrome" and not result["tools"]["place_order"]:
        result["execution_path"] = ("Chrome-assisted: broker.py chrome fills the groww.in form, "
                                    "the user clicks the final button")
    if not a.no_write:
        write_json(output_path("capabilities"), result)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
