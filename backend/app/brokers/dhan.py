"""DhanHQ v2. Docs: https://docs.dhanhq.co"""
import asyncio, csv, io, json, struct
from datetime import timedelta
from urllib.parse import urlencode

import websockets

from .. import clock
from .base import Broker, BrokerError, Pace, leg, num

SPOT, VIX = 13, 21
MASTER = "https://images.dhan.co/api-data/api-scrip-master.csv"


class Dhan(Broker):
    slug, name, default_endpoint = "dhan", "Dhan", "https://api.dhan.co/v2"
    fields = [("client_id", "Client ID", False), ("access_token", "Access token", True)]
    market = True
    help = ("Create the access token on web.dhan.co under Profile, then Trading and Data APIs. "
            "Market data also needs an active Dhan Data API subscription.")
    chain_every = 3.1

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.quote_pace, self.chain_pace = Pace(1.1), Pace(3.1)

    def headers(self):
        return {"access-token": self.creds.get("access_token", ""), "client-id": self.creds.get("client_id", ""),
                "Accept": "application/json"}

    async def test(self):
        await self.funds()
        return f"Signed in as client {self.creds.get('client_id', '')[-4:].rjust(8, '•')}"

    async def funds(self):
        d = await self.call("GET", "/fundlimit")
        # Dhan spells this field "availabelBalance".
        avail = num(d.get("availabelBalance", d.get("availableBalance")))
        return {"balance": num(d.get("sodLimit")), "margin": avail, "used": num(d.get("utilizedAmount"))}

    async def positions(self):
        return [{"symbol": p.get("tradingSymbol"), "qty": num(p.get("netQty")) or 0, "product": p.get("productType"),
                 "avg": num(p.get("costPrice")) or num(p.get("buyAvg")), "ltp": None,
                 "realized": num(p.get("realizedProfit")), "unrealized": num(p.get("unrealizedProfit"))}
                for p in await self.call("GET", "/positions") or []]

    async def orders(self):
        return [{"id": o.get("orderId"), "ts": o.get("createTime"), "symbol": o.get("tradingSymbol"),
                 "side": o.get("transactionType"), "qty": num(o.get("quantity")), "type": o.get("orderType"),
                 "price": num(o.get("averageTradedPrice")) or num(o.get("price")), "status": o.get("orderStatus")}
                for o in await self.call("GET", "/orders") or []]

    async def holdings(self):
        try:
            rows = await self.call("GET", "/holdings")
        except BrokerError as e:
            if "holding" in str(e).lower() and not e.auth:      # Dhan answers with an error when there are none
                return []
            raise
        return [{"symbol": h.get("tradingSymbol"), "qty": num(h.get("totalQty")), "avg": num(h.get("avgCostPrice")),
                 "ltp": num(h.get("lastTradedPrice"))} for h in rows or []]

    async def _future(self):
        if self._fut and self._fut_day == clock.today():
            return self._fut
        r = await self.call("GET", MASTER, raw=True)
        best = None
        for row in csv.DictReader(io.StringIO(r.text)):
            if (row.get("SEM_INSTRUMENT_NAME") == "FUTIDX" and row.get("SEM_EXM_EXCH_ID") == "NSE"
                    and (row.get("SEM_TRADING_SYMBOL") or "").startswith("NIFTY-")):
                exp = (row.get("SEM_EXPIRY_DATE") or "")[:10]
                if exp >= clock.today() and (not best or exp < best["expiry"]):
                    best = {"id": int(row["SEM_SMST_SECURITY_ID"]), "expiry": exp,
                            "lot": int(float(row["SEM_LOT_UNITS"])), "symbol": row["SEM_TRADING_SYMBOL"]}
        if best:
            self._fut, self._fut_day, self.lot_size = best, clock.today(), best["lot"]
        return best

    async def quotes(self):
        fut, warn = None, None
        try:
            fut = await self._future()
        except BrokerError as e:
            warn = f"Futures and lot size unavailable: {e}"
        body = {"IDX_I": [SPOT, VIX]}
        if fut:
            body["NSE_FNO"] = [fut["id"]]
        async with self.quote_pace:
            d = (await self.call("POST", "/marketfeed/quote", json=body)).get("data", {})
        idx = d.get("IDX_I", {})

        def q(x):
            if not x or not num(x.get("last_price")):
                return None
            ltp, chg = num(x["last_price"]), num(x.get("net_change"))
            return {"ltp": ltp, "prev": ltp - chg if chg is not None else num((x.get("ohlc") or {}).get("close"))}
        f = q((d.get("NSE_FNO") or {}).get(str(fut["id"]))) if fut else None
        if f:
            raw = d["NSE_FNO"][str(fut["id"])]
            dep = raw.get("depth") or {}
            f.update(symbol=fut["symbol"], volume=num(raw.get("volume")), oi=num(raw.get("oi")),
                     depth={s: [[num(x.get("price")), num(x.get("quantity"))] for x in dep.get(k, [])[:5]]
                            for s, k in (("bids", "buy"), ("asks", "sell"))})
        return {"spot": q(idx.get(str(SPOT))), "vix": q(idx.get(str(VIX))), "fut": f, "warning": warn}

    async def expiries(self):
        async with self.chain_pace:
            d = await self.call("POST", "/optionchain/expirylist", json={"UnderlyingScrip": SPOT, "UnderlyingSeg": "IDX_I"})
        return [e for e in d.get("data", []) if e >= clock.today()]

    async def chain(self, expiry, spot):
        async with self.chain_pace:
            d = await self.call("POST", "/optionchain",
                                json={"UnderlyingScrip": SPOT, "UnderlyingSeg": "IDX_I", "Expiry": expiry})

        def mk(x):
            if not x:
                return None
            g, oi, prev = x.get("greeks") or {}, num(x.get("oi")), num(x.get("previous_oi"))
            return leg(x.get("last_price"), x.get("top_bid_price"), x.get("top_ask_price"), x.get("top_bid_quantity"),
                       x.get("top_ask_quantity"), oi, oi - prev if None not in (oi, prev) else None, x.get("volume"),
                       x.get("implied_volatility"), g.get("delta"), g.get("gamma"), g.get("theta"), g.get("vega"),
                       x.get("security_id"))
        rows = [{"strike": float(k), "ce": mk(v.get("ce")), "pe": mk(v.get("pe"))}
                for k, v in (d.get("data", {}).get("oc") or {}).items()]
        return {"rows": sorted(rows, key=lambda r: r["strike"])}

    async def candles(self):
        now = clock.now().date()

        async def get(sid, seg, inst):
            d = await self.call("POST", "/charts/intraday", json={
                "securityId": str(sid), "exchangeSegment": seg, "instrument": inst, "interval": "1", "oi": False,
                "fromDate": (now - timedelta(days=5)).isoformat(), "toDate": (now + timedelta(days=1)).isoformat()})
            return list(zip(d.get("timestamp", []), d.get("open", []), d.get("high", []), d.get("low", []),
                            d.get("close", []), d.get("volume", [])))
        rows = await get(SPOT, "IDX_I", "INDEX")
        vol = {}
        if self._fut:
            try:
                vol = {int(r[0]): r[5] for r in await get(self._fut["id"], "NSE_FNO", "FUTIDX")}
            except BrokerError:
                pass
        return [[int(r[0]), *map(float, r[1:5]), float(vol.get(int(r[0]), 0))] for r in rows]

    async def ticks(self, on_tick):
        q = urlencode({"version": 2, "token": self.creds.get("access_token", ""),
                       "clientId": self.creds.get("client_id", ""), "authType": 2})
        async with websockets.connect(f"wss://api-feed.dhan.co?{q}", open_timeout=10) as ws:
            await ws.send(json.dumps({"RequestCode": 15, "InstrumentCount": 2, "InstrumentList": [
                {"ExchangeSegment": "IDX_I", "SecurityId": str(i)} for i in (SPOT, VIX)]}))
            async for m in ws:
                if isinstance(m, bytes) and len(m) >= 12:
                    code, _, _, sid = struct.unpack_from("<BHBI", m)
                    if code == 50:
                        raise BrokerError("Dhan closed the live feed")
                    if code in (1, 2, 4) and sid in (SPOT, VIX):
                        await on_tick("spot" if sid == SPOT else "vix", round(struct.unpack_from("<f", m, 8)[0], 2))
