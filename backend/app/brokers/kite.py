"""Zerodha Kite Connect v3. Docs: https://kite.trade/docs/connect/v3

Kite has no option chain endpoint, so the chain is built from batch quotes. Kite does not send Greeks or the
previous day's OI: Greeks are computed from the traded premium, and change in OI is left empty.
"""
import csv, hashlib, io, json, struct
from datetime import datetime, timedelta
from urllib.parse import quote, urlencode

import websockets

from .. import clock
from .base import Broker, BrokerError, Pace, fill_greeks, leg, num

SPOT, VIX = "NSE:NIFTY 50", "NSE:INDIA VIX"
SPOT_TOKEN, VIX_TOKEN = 256265, 264969


class Kite(Broker):
    slug, name, default_endpoint = "zerodha", "Zerodha Kite", "https://api.kite.trade"
    fields = [("api_key", "API key", False), ("api_secret", "API secret", True), ("access_token", "Access token", True)]
    oauth = market = True
    help = "Set the redirect URL shown below in your Kite Connect app, save the key and secret, then sign in. Tokens last one day."
    chain_every = 2.2

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.pace, self._inst, self._inst_day = Pace(1.05), [], ""

    def headers(self):
        return {"X-Kite-Version": "3",
                "Authorization": f"token {self.creds.get('api_key', '')}:{self.creds.get('access_token', '')}"}

    async def data(self, path, **kw):
        return (await self.call("GET", path, **kw)).get("data")

    async def test(self):
        d = await self.data("/user/profile")
        return f"Signed in as {str(d.get('user_id', ''))[-3:].rjust(6, '•')}"

    async def funds(self):
        e = await self.data("/user/margins/equity")
        return {"balance": num(e["available"].get("opening_balance")), "margin": num(e.get("net")),
                "used": num(e["utilised"].get("debits"))}

    async def positions(self):
        return [{"symbol": p.get("tradingsymbol"), "qty": num(p.get("quantity")) or 0, "product": p.get("product"),
                 "avg": num(p.get("average_price")), "ltp": num(p.get("last_price")),
                 "realized": num(p.get("realised")), "unrealized": num(p.get("unrealised"))}
                for p in (await self.data("/portfolio/positions") or {}).get("net", [])]

    async def orders(self):
        return [{"id": o.get("order_id"), "ts": o.get("order_timestamp"), "symbol": o.get("tradingsymbol"),
                 "side": o.get("transaction_type"), "qty": num(o.get("quantity")), "type": o.get("order_type"),
                 "price": num(o.get("average_price")) or num(o.get("price")), "status": o.get("status")}
                for o in await self.data("/orders") or []]

    async def holdings(self):
        return [{"symbol": h.get("tradingsymbol"), "qty": num(h.get("quantity")), "avg": num(h.get("average_price")),
                 "ltp": num(h.get("last_price"))} for h in await self.data("/portfolio/holdings") or []]

    async def instruments(self):
        if self._inst_day != clock.today():
            r = await self.call("GET", "/instruments/NFO", raw=True)
            rows = [x for x in csv.DictReader(io.StringIO(r.text)) if x["name"] == "NIFTY" and x["expiry"] >= clock.today()]
            if not rows:
                raise BrokerError("Kite returned no NIFTY contracts")
            self._inst, self._inst_day, self.lot_size = rows, clock.today(), int(rows[0]["lot_size"])
            self._fut = min((x for x in rows if x["instrument_type"] == "FUT"), key=lambda x: x["expiry"], default=None)
        return self._inst

    async def _quote(self, keys):
        async with self.pace:
            return await self.data("/quote", params=[("i", k) for k in keys]) or {}

    async def quotes(self):
        await self.instruments()
        fk = "NFO:" + self._fut["tradingsymbol"] if self._fut else None
        d = await self._quote([SPOT, VIX] + ([fk] if fk else []))

        def q(k):
            x = d.get(k)
            return {"ltp": num(x["last_price"]), "prev": num((x.get("ohlc") or {}).get("close"))} if x else None
        f = q(fk) if fk else None
        if f:
            x, dep = d[fk], d[fk].get("depth") or {}
            f.update(symbol=self._fut["tradingsymbol"], volume=num(x.get("volume")), oi=num(x.get("oi")),
                     depth={s: [[num(y["price"]), num(y["quantity"])] for y in dep.get(k, [])[:5]]
                            for s, k in (("bids", "buy"), ("asks", "sell"))})
        return {"spot": q(SPOT), "vix": q(VIX), "fut": f, "warning": None}

    async def expiries(self):
        return sorted({x["expiry"] for x in await self.instruments() if x["instrument_type"] in ("CE", "PE")})

    async def chain(self, expiry, spot):
        inst = [x for x in await self.instruments() if x["expiry"] == expiry and x["instrument_type"] in ("CE", "PE")
                and abs(float(x["strike"]) - spot) <= 1500]
        d = await self._quote(["NFO:" + x["tradingsymbol"] for x in inst[:480]])
        rows: dict[float, dict] = {}
        for x in inst:
            q = d.get("NFO:" + x["tradingsymbol"])
            if not q:
                continue
            dep = q.get("depth") or {}
            b, a = (dep.get("buy") or [{}])[0], (dep.get("sell") or [{}])[0]
            row = rows.setdefault(float(x["strike"]), {"strike": float(x["strike"]), "ce": None, "pe": None})
            row[x["instrument_type"].lower()] = leg(q["last_price"], b.get("price"), a.get("price"), b.get("quantity"),
                                                    a.get("quantity"), q.get("oi"), None, q.get("volume"),
                                                    key=x["instrument_token"])
        for r in rows.values():
            fill_greeks(r, spot, expiry)
        return {"rows": sorted(rows.values(), key=lambda r: r["strike"])}

    async def candles(self):
        await self.instruments()
        now = clock.now()

        async def get(tok):
            d = await self.data(f"/instruments/historical/{tok}/minute", params={
                "from": (now - timedelta(days=5)).strftime("%Y-%m-%d 09:15:00"), "to": now.strftime("%Y-%m-%d %H:%M:%S")})
            return {int(datetime.strptime(c[0], "%Y-%m-%dT%H:%M:%S%z").timestamp()): c for c in d["candles"]}
        spot, vol = await get(SPOT_TOKEN), {}
        if self._fut:
            try:
                vol = await get(self._fut["instrument_token"])
            except BrokerError:
                pass
        return [[t, *map(float, c[1:5]), float(vol[t][5]) if t in vol else 0.0] for t, c in sorted(spot.items())]

    async def ticks(self, on_tick):
        q = urlencode({"api_key": self.creds.get("api_key", ""), "access_token": self.creds.get("access_token", "")})
        async with websockets.connect(f"wss://ws.kite.trade?{q}", open_timeout=10) as ws:
            await ws.send(json.dumps({"a": "subscribe", "v": [SPOT_TOKEN, VIX_TOKEN]}))
            await ws.send(json.dumps({"a": "mode", "v": ["ltp", [SPOT_TOKEN, VIX_TOKEN]]}))
            async for m in ws:
                if not isinstance(m, bytes) or len(m) < 4:
                    continue
                n, at = struct.unpack_from(">H", m)[0], 2
                for _ in range(n):
                    size = struct.unpack_from(">H", m, at)[0]
                    tok, px = struct.unpack_from(">Ii", m, at + 2)
                    at += 2 + size
                    if tok in (SPOT_TOKEN, VIX_TOKEN):
                        await on_tick("spot" if tok == SPOT_TOKEN else "vix", px / 100)

    def login_url(self, redirect, state):
        return ("https://kite.zerodha.com/connect/login?v=3&api_key=" + quote(self.creds.get("api_key", ""))
                + "&redirect_params=" + quote("state=" + state))

    async def exchange(self, params, redirect):
        rt, key, sec = params.get("request_token"), self.creds.get("api_key", ""), self.creds.get("api_secret", "")
        if not rt:
            raise BrokerError("Kite did not return a request token", True)
        d = await self.call("POST", "/session/token", data={
            "api_key": key, "request_token": rt, "checksum": hashlib.sha256((key + rt + sec).encode()).hexdigest()})
        return {"access_token": d["data"]["access_token"]}
