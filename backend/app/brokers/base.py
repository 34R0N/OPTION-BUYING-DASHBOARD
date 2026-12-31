"""Broker adapter contract.

Adapters are read-only by design: there is no method that places, changes or cancels an order. Adding a broker
means adding one file and one REGISTRY entry in brokers/registry.py.
"""
import asyncio, time

import httpx

from .. import clock, pricing
from ..security import redact


class BrokerError(Exception):
    def __init__(self, message: str, auth: bool = False):
        super().__init__(message)
        self.auth = auth


def num(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def total(items, key):
    vals = [i[key] for i in items if i.get(key) is not None]
    return round(sum(vals), 2) if vals else None


class Broker:
    slug = name = default_endpoint = ""
    fields: list[tuple[str, str, bool]] = []       # key, label, secret
    oauth = False
    market = False                                 # supplies NIFTY market data
    help = ""
    chain_every = 3.0
    quote_every = 1.5

    def __init__(self, endpoint: str, creds: dict, options: dict | None = None):
        self.endpoint = (endpoint or self.default_endpoint).rstrip("/")
        if not self.endpoint.startswith("https://") and not self.endpoint.startswith("http://127.0.0.1"):
            raise BrokerError("The API endpoint must start with https://")
        self.creds, self.options = creds, options or {}
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(12, connect=6), follow_redirects=False)
        self.lot_size: int | None = None
        self._fut: dict | None = None
        self._fut_day = ""

    async def close(self):
        await self.http.aclose()

    def headers(self) -> dict:
        return {}

    async def call(self, method: str, path: str, raw: bool = False, **kw):
        url = path if path.startswith("http") else self.endpoint + path
        own = url.startswith(self.endpoint)        # credentials go only to the configured endpoint
        try:
            r = await self.http.request(method, url, headers=self.headers() if own else {}, **kw)
        except httpx.HTTPError as e:
            raise BrokerError(redact(f"Cannot reach {self.name}: {type(e).__name__}", *self.creds.values()))
        if r.status_code >= 400:
            msg = redact(r.text, *self.creds.values())[:240]
            auth = r.status_code in (401, 403)
            raise BrokerError(f"{self.name} answered HTTP {r.status_code}. {msg}", auth)
        if raw:
            return r
        try:
            return r.json()
        except ValueError:
            raise BrokerError(f"{self.name} sent a reply that is not JSON")

    # Account, all read-only
    async def test(self) -> str: raise NotImplementedError
    async def funds(self) -> dict: raise NotImplementedError
    async def positions(self) -> list: raise NotImplementedError
    async def orders(self) -> list: raise NotImplementedError
    async def holdings(self) -> list: raise NotImplementedError

    async def account(self) -> dict:
        names = ("funds", "positions", "orders", "holdings")
        got = await asyncio.gather(*(getattr(self, n)() for n in names), return_exceptions=True)
        out, errors = {}, {}
        for n, g in zip(names, got):
            if isinstance(g, BaseException):
                errors[n] = str(g) if isinstance(g, BrokerError) else f"Unexpected reply: {type(g).__name__}"
                out[n] = None
            else:
                out[n] = g
        if len(errors) == len(names):
            first = next((g for g in got if isinstance(g, BrokerError)), None)
            raise BrokerError(str(first or errors["funds"]), bool(first and first.auth))
        pos = out["positions"] or []
        return {**out, "errors": errors, "ts": clock.iso(),
                "realized": total(pos, "realized"), "unrealized": total(pos, "unrealized")}

    # Market data
    async def quotes(self) -> dict: raise NotImplementedError
    async def expiries(self) -> list[str]: raise NotImplementedError
    async def chain(self, expiry: str, spot: float) -> dict: raise NotImplementedError
    async def candles(self) -> list: raise NotImplementedError
    async def ticks(self, on_tick) -> None:
        """Stream index ticks until the socket drops. Adapters without a socket feed return at once."""
        return None

    # OAuth
    def login_url(self, redirect: str, state: str) -> str: raise NotImplementedError
    async def exchange(self, params: dict, redirect: str) -> dict: raise NotImplementedError


def leg(ltp, bid=None, ask=None, bid_qty=None, ask_qty=None, oi=None, oi_chg=None, volume=None, iv=None,
        delta=None, gamma=None, theta=None, vega=None, key=None) -> dict:
    return dict(ltp=num(ltp), bid=num(bid) or None, ask=num(ask) or None, bid_qty=num(bid_qty), ask_qty=num(ask_qty),
                oi=num(oi), oi_chg=num(oi_chg), volume=num(volume), iv=num(iv) or None, delta=num(delta),
                gamma=num(gamma), theta=num(theta), vega=num(vega), key=key)


def fill_greeks(row: dict, spot: float, expiry: str) -> None:
    """Compute Greeks from the traded premium when the broker does not send them."""
    t = clock.years_to_expiry(expiry)
    for side, opt in (("ce", "CE"), ("pe", "PE")):
        x = row.get(side)
        if x and x["ltp"] and x["delta"] is None:
            iv = pricing.implied_vol(x["ltp"], spot, row["strike"], t, opt)
            if iv:
                x.update(pricing.greeks(spot, row["strike"], t, iv, opt), iv=round(iv * 100, 2), computed=True)


class Pace:
    """Keep calls to one endpoint at least `gap` seconds apart."""
    def __init__(self, gap: float):
        self.gap, self.next, self.lock = gap, 0.0, asyncio.Lock()

    async def __aenter__(self):
        async with self.lock:
            wait = self.next - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self.next = time.monotonic() + self.gap

    async def __aexit__(self, *_):
        return False
