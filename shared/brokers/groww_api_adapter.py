"""Optional direct adapter for Groww's official Python SDK (`pip install growwapi`).

Credentials come ONLY from environment variables and are never printed, logged or returned:
  GROWW_AUTH_TOKEN                      a ready access token, or
  GROWW_API_KEY + GROWW_API_SECRET      exchanged via GrowwAPI.get_access_token(...)
  GROWW_STATIC_IP_PROXY                 optional https proxy whose egress IP is whitelisted
  GROWW_ENABLE_LIVE_ORDERS=1            explicit opt-in; without it place_order refuses

SEBI 2026 static-IP rule: API order placement must originate from an IP whitelisted at
groww.in/trade-api/api-keys. Before every order this adapter resolves the outbound IP (through the
proxy when set) and refuses unless it equals `expected_static_ip` in trader/config.json.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import os
import urllib.request
from typing import Callable

from .. import derivatives, symbols
from ..india_constants import IST
from .base import ApprovedTicket, BrokerAdapter, GateError, OrderResult

IP_ECHO_URLS = ("https://api.ipify.org", "https://checkip.amazonaws.com")
_ENV_SECRETS = ("GROWW_AUTH_TOKEN", "GROWW_API_KEY", "GROWW_API_SECRET")


def resolve_outbound_ip(proxy: str | None = None, timeout: float = 8.0) -> str:
    handlers = [urllib.request.ProxyHandler({"https": proxy, "http": proxy})] if proxy else []
    opener = urllib.request.build_opener(*handlers)
    last = None
    for url in IP_ECHO_URLS:
        try:
            with opener.open(url, timeout=timeout) as resp:
                ip = resp.read().decode().strip()
                ipaddress.ip_address(ip)
                return ip
        except Exception as e:  # noqa: BLE001
            last = e
    raise GateError(f"could not resolve outbound IP: {type(last).__name__}")


def static_ip_preflight(expected_ip: str, proxy: str | None = None,
                        resolver: Callable[[str | None], str] = resolve_outbound_ip) -> dict:
    """PASS only when an expected IP is configured and the live egress IP matches it."""
    if not expected_ip:
        raise GateError("expected_static_ip is empty in trader/config.json; whitelist your static IP "
                        "at groww.in/trade-api/api-keys and set it there")
    try:
        ipaddress.ip_address(expected_ip)
    except ValueError:
        raise GateError("expected_static_ip is not a valid IP address") from None
    actual = resolver(proxy)
    if actual != expected_ip:
        raise GateError(f"outbound IP {actual} does not match expected_static_ip {expected_ip}; "
                        "orders from a non-whitelisted IP are rejected (SEBI static-IP rule)")
    return {"static_ip_check": "PASS", "ip": actual, "via_proxy": bool(proxy)}


class GrowwApiAdapter(BrokerAdapter):
    name = "groww_api"
    live = True

    def __init__(self, client, expected_static_ip: str = "", proxy: str | None = None,
                 resolver: Callable[[str | None], str] = resolve_outbound_ip):
        self._client = client
        self.expected_static_ip = expected_static_ip
        self.proxy = proxy
        self._resolver = resolver

    def __repr__(self) -> str:                    # never leak the client or token
        return f"GrowwApiAdapter(static_ip={'set' if self.expected_static_ip else 'unset'})"

    @classmethod
    def from_env(cls, expected_static_ip: str = "") -> "GrowwApiAdapter":
        try:
            from growwapi import GrowwAPI  # optional dependency
        except ImportError as e:
            raise GateError("growwapi not installed (pip install growwapi)") from e
        proxy = os.environ.get("GROWW_STATIC_IP_PROXY") or None
        if proxy:   # the SDK uses `requests`, which honours these variables
            os.environ.setdefault("HTTPS_PROXY", proxy)
            os.environ.setdefault("HTTP_PROXY", proxy)
        token = os.environ.get("GROWW_AUTH_TOKEN")
        if not token:
            key, secret = os.environ.get("GROWW_API_KEY"), os.environ.get("GROWW_API_SECRET")
            if not (key and secret):
                raise GateError("set GROWW_AUTH_TOKEN, or GROWW_API_KEY and GROWW_API_SECRET, "
                                "as environment variables")
            try:
                token = GrowwAPI.get_access_token(api_key=key, secret=secret)
            except Exception as e:  # noqa: BLE001 - do not echo SDK messages that may hold secrets
                raise GateError(f"Groww login failed ({type(e).__name__})") from None
        return cls(GrowwAPI(token), expected_static_ip, proxy)

    def capabilities(self) -> dict:
        return {"quotes": True, "candles": True, "holdings": True, "positions": True,
                "place_order": True, "modify_order": True, "cancel_order": True, "live": True,
                "requires_static_ip": True, "sell_requires_ddpi": True}

    # ------------------------------------------------------------------ read-only
    def get_ltp(self, symbol: str) -> float:
        c = self._client
        key = symbols.to_groww_api(symbol)
        resp = c.get_ltp(segment=c.SEGMENT_CASH, exchange_trading_symbols=key)
        return float(resp[key] if isinstance(resp, dict) and key in resp else resp)

    def get_candles(self, symbol: str, days: int = 365, interval_minutes: int = 1440) -> list:
        c = self._client
        sym, exch = symbols.parse(symbol)
        end = dt.datetime.now(IST)
        start = end - dt.timedelta(days=days)
        resp = c.get_historical_candle_data(
            trading_symbol=sym, exchange=c.EXCHANGE_NSE if exch == "NSE" else c.EXCHANGE_BSE,
            segment=c.SEGMENT_CASH, start_time=start.strftime("%Y-%m-%d %H:%M:%S"),
            end_time=end.strftime("%Y-%m-%d %H:%M:%S"), interval_in_minutes=interval_minutes)
        return resp.get("candles", []) if isinstance(resp, dict) else list(resp or [])

    def holdings(self) -> list[dict]:
        resp = self._holdings_method()()
        return resp.get("holdings", []) if isinstance(resp, dict) else resp

    def _holdings_method(self):
        """The SDK's holdings call. Not live-tested against growwapi, so resolve it safely."""
        names = ("get_holdings_for_user", "get_holdings")
        for name in names:
            method = getattr(self._client, name, None)
            if callable(method):
                return method
        available = sorted(n for n in dir(self._client)
                           if not n.startswith("_") and callable(getattr(self._client, n, None)))
        raise NotImplementedError(f"Groww client has none of {names}; available methods: "
                                  f"{', '.join(available) or 'none'}")

    # ------------------------------------------------------------------ orders
    def preflight(self) -> dict:
        if os.environ.get("GROWW_ENABLE_LIVE_ORDERS") != "1":
            raise GateError("live API orders are disabled; set GROWW_ENABLE_LIVE_ORDERS=1 yourself "
                            "to opt in (the agent never sets it)")
        return static_ip_preflight(self.expected_static_ip, self.proxy, self._resolver)

    def build_payload(self, ticket: ApprovedTicket) -> dict:
        c, o = self._client, ticket.order
        otype = {"LIMIT": c.ORDER_TYPE_LIMIT, "MARKET": c.ORDER_TYPE_MARKET,
                 "SL": c.ORDER_TYPE_STOP_LOSS, "SL-M": c.ORDER_TYPE_STOP_LOSS_MARKET}[o.order_type]
        product = {"CNC": c.PRODUCT_CNC, "MIS": c.PRODUCT_MIS, "NRML": c.PRODUCT_NRML}[o.product]
        payload = {"trading_symbol": symbols.to_exchange(o.symbol), "quantity": o.qty,
                   "validity": c.VALIDITY_DAY,
                   "exchange": c.EXCHANGE_NSE if o.exchange == "NSE" else c.EXCHANGE_BSE,
                   "segment": c.SEGMENT_CASH,
                   "product": product, "order_type": otype,
                   "transaction_type": c.TRANSACTION_TYPE_BUY if o.side == "BUY" else c.TRANSACTION_TYPE_SELL,
                   "order_reference_id": f"IND{ticket.risk_fingerprint[:12]}"}
        if o.price is not None:
            payload["price"] = o.price
        if o.trigger_price is not None:
            payload["trigger_price"] = o.trigger_price
        return payload

    def place_order(self, ticket: ApprovedTicket, today: dt.date | None = None) -> OrderResult:
        ticket.verify(today)
        if ticket.order.is_derivative:
            raise GateError(derivatives.PAPER_ONLY)
        ip = self.preflight()
        payload = self.build_payload(ticket)
        try:
            resp = self._client.place_order(**payload)
        except Exception as e:  # noqa: BLE001
            return OrderResult("rejected", self.name, message=f"Groww rejected: {type(e).__name__}: "
                               f"{str(e)[:200]}", raw={"static_ip": ip})
        oid = resp.get("groww_order_id") if isinstance(resp, dict) else None
        return OrderResult("placed", self.name, oid, message="sent to Groww", raw={"static_ip": ip,
                           "response": resp if isinstance(resp, dict) else str(resp)})


def scrub(text: str) -> str:
    """Remove any credential value present in the environment from `text`."""
    for name in _ENV_SECRETS:
        val = os.environ.get(name)
        if val and len(val) >= 6:
            text = text.replace(val, "***")
    return text
