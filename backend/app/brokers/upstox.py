"""Upstox API v2/v3. Docs: https://upstox.com/developer/api-documentation"""
import gzip, json
from datetime import datetime, timedelta
from urllib.parse import quote, urlencode

from .. import clock
from .base import Broker, BrokerError, leg, num

SPOT, VIX = "NSE_INDEX|Nifty 50", "NSE_INDEX|India VIX"
MASTER = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"


class Upstox(Broker):
    slug, name, default_endpoint = "upstox", "Upstox", "https://api.upstox.com"
    fields = [("api_key", "API key", False), ("api_secret", "API secret", True), ("access_token", "Access token", True)]
    oauth = market = True
    help = "Add the redirect URL shown below to your Upstox app, save the key and secret, then sign in. Tokens end at 03:30 IST."
    chain_every = 2.0

    def headers(self):
        return {"Authorization": f"Bearer {self.creds.get('access_token', '')}", "Accept": "application/json"}

    async def data(self, path, **kw):
        return (await self.call("GET", path, **kw)).get("data")

    async def test(self):
        d = await self.data("/v2/user/profile")
        return f"Signed in as {str(d.get('user_id', ''))[-3:].rjust(6, '•')}"

    async def funds(self):
        a = (await self.data("/v3/user/get-funds-and-margin"))["available_to_trade"]
        cash = a.get("cash_available_to_trade") or {}
        return {"balance": num((cash.get("cash") or {}).get("opening_balance")), "margin": num(a.get("total")),
                "used": num((cash.get("margin_used") or {}).get("total"))}

    async def positions(self):
        return [{"symbol": p.get("trading_symbol"), "qty": num(p.get("quantity")) or 0, "product": p.get("product"),
                 "avg": num(p.get("average_price")) or num(p.get("buy_price")), "ltp": num(p.get("last_price")),
                 "realized": num(p.get("realised")), "unrealized": num(p.get("unrealised"))}
                for p in await self.data("/v2/portfolio/short-term-positions") or []]

    async def orders(self):
        return [{"id": o.get("order_id"), "ts": o.get("order_timestamp"), "symbol": o.get("trading_symbol"),
                 "side": o.get("transaction_type"), "qty": num(o.get("quantity")), "type": o.get("order_type"),
                 "price": num(o.get("average_price")) or num(o.get("price")), "status": str(o.get("status", "")).upper()}
                for o in await self.data("/v2/order/retrieve-all") or []]

    async def holdings(self):
        return [{"symbol": h.get("trading_symbol"), "qty": num(h.get("quantity")), "avg": num(h.get("average_price")),
                 "ltp": num(h.get("last_price"))} for h in await self.data("/v2/portfolio/long-term-holdings") or []]

    async def _future(self):
        if self._fut and self._fut_day == clock.today():
            return self._fut
        raw = (await self.call("GET", MASTER, raw=True)).content
        rows = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
        best = None
        for x in rows:
            if x.get("segment") == "NSE_FO" and x.get("instrument_type") == "FUT" and x.get("underlying_symbol") == "NIFTY":
                exp = datetime.fromtimestamp(x["expiry"] / 1000, clock.IST).date().isoformat()
                if exp >= clock.today() and (not best or exp < best["expiry"]):
                    best = {"id": x["instrument_key"], "expiry": exp, "symbol": x.get("trading_symbol")}
        if best:
            self._fut, self._fut_day = best, clock.today()
        return best

    async def quotes(self):
        fut, warn = None, None
        try:
            fut = await self._future()
        except (BrokerError, KeyError, ValueError) as e:
            warn = f"Futures price unavailable: {e}"
        keys = [SPOT, VIX] + ([fut["id"]] if fut else [])
        d = await self.data("/v2/market-quote/quotes", params={"instrument_key": ",".join(keys)}) or {}
        by = {v.get("instrument_token"): v for v in d.values()}

        def q(k):
            x = by.get(k)
            if not x or not num(x.get("last_price")):
                return None
            ltp, chg = num(x["last_price"]), num(x.get("net_change"))
            return {"ltp": ltp, "prev": ltp - chg if chg is not None else None}
        f = q(fut["id"]) if fut else None
        if f:
            x = by[fut["id"]]
            dep = x.get("depth") or {}
            f.update(symbol=fut["symbol"], volume=num(x.get("volume")), oi=num(x.get("oi")),
                     depth={s: [[num(y.get("price")), num(y.get("quantity"))] for y in dep.get(k, [])[:5]]
                            for s, k in (("bids", "buy"), ("asks", "sell"))})
        return {"spot": q(SPOT), "vix": q(VIX), "fut": f, "warning": warn}

    async def expiries(self):
        d = await self.data("/v2/option/contract", params={"instrument_key": SPOT}) or []
        if d:
            self.lot_size = int(d[0]["lot_size"])
        return sorted({x["expiry"] for x in d if x["expiry"] >= clock.today()})

    async def chain(self, expiry, spot):
        d = await self.data("/v2/option/chain", params={"instrument_key": SPOT, "expiry_date": expiry}) or []

        def mk(x):
            if not x:
                return None
            m, g = x.get("market_data") or {}, x.get("option_greeks") or {}
            oi, prev = num(m.get("oi")), num(m.get("prev_oi"))
            return leg(m.get("ltp"), m.get("bid_price"), m.get("ask_price"), m.get("bid_qty"), m.get("ask_qty"), oi,
                       oi - prev if None not in (oi, prev) else None, m.get("volume"), g.get("iv"), g.get("delta"),
                       g.get("gamma"), g.get("theta"), g.get("vega"), x.get("instrument_key"))
        return {"rows": sorted(({"strike": float(x["strike_price"]), "ce": mk(x.get("call_options")),
                                 "pe": mk(x.get("put_options"))} for x in d), key=lambda r: r["strike"])}

    async def candles(self):
        async def get(key):
            k = quote(key, safe="")
            to = clock.now().date()
            old = await self.data(f"/v3/historical-candle/{k}/minutes/1/{to}/{to - timedelta(days=5)}")
            new = await self.data(f"/v3/historical-candle/intraday/{k}/minutes/1")
            rows = {}
            for c in (old or {}).get("candles", []) + (new or {}).get("candles", []):
                rows[int(datetime.fromisoformat(c[0]).timestamp())] = c
            return rows
        spot, vol = await get(SPOT), {}
        if self._fut:
            try:
                vol = await get(self._fut["id"])
            except BrokerError:
                pass
        return [[t, *map(float, c[1:5]), float(vol[t][5]) if t in vol else 0.0] for t, c in sorted(spot.items())]

    def login_url(self, redirect, state):
        return "https://api.upstox.com/v2/login/authorization/dialog?" + urlencode(
            {"response_type": "code", "client_id": self.creds.get("api_key", ""), "redirect_uri": redirect, "state": state})

    async def exchange(self, params, redirect):
        if not params.get("code"):
            raise BrokerError("Upstox did not return a login code", True)
        d = await self.call("POST", "/v2/login/authorization/token", data={
            "code": params["code"], "client_id": self.creds.get("api_key"), "client_secret": self.creds.get("api_secret"),
            "redirect_uri": redirect, "grant_type": "authorization_code"})
        return {"access_token": d["access_token"]}
