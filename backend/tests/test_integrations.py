"""Broker and LLM adapters against replies in the providers' documented format. No real account is used."""
import base64, json, struct

import httpx
import pytest
from sqlalchemy import select

from app import clock, db, security
from app.brokers.base import BrokerError
from app.brokers.custom import Custom
from app.brokers.dhan import Dhan
from app.brokers.kite import Kite
from app.brokers.upstox import Upstox
from app.llm import service
from app.llm.adapters import Gemini, LLMError, OpenAICompatible
from app.market import market

EXP = clock.weekly_expiries(1)[0]


def wire(ad, routes, seen=None):
    def h(req):
        if seen is not None:
            seen.append(req)
        for (m, path), body in routes.items():
            if req.method == m and req.url.path == path:
                if isinstance(body, tuple):
                    return httpx.Response(body[0], json=body[1])
                return httpx.Response(200, text=body) if isinstance(body, str) else httpx.Response(200, json=body)
        return httpx.Response(404, json={"no": req.url.path})
    ad.http = httpx.AsyncClient(transport=httpx.MockTransport(h))
    return ad


async def test_dhan():
    seen = []
    master = ("SEM_EXM_EXCH_ID,SEM_SMST_SECURITY_ID,SEM_INSTRUMENT_NAME,SEM_TRADING_SYMBOL,SEM_LOT_UNITS,SEM_EXPIRY_DATE\n"
              f"NSE,555,FUTIDX,NIFTY-Jan2027-FUT,65.0,{EXP} 14:30:00\nNSE,556,FUTIDX,BANKNIFTY-Jan2027-FUT,30.0,{EXP} 14:30:00\n")
    ad = wire(Dhan("", {"client_id": "1000001234", "access_token": "SECRETTOKEN"}), {
        ("GET", "/v2/fundlimit"): {"availabelBalance": 98440.0, "sodLimit": 113642, "utilizedAmount": 15202.0},
        ("GET", "/v2/positions"): [{"tradingSymbol": "X", "netQty": 65, "buyAvg": 100, "costPrice": 100, "realizedProfit": 5, "unrealizedProfit": -7}],
        ("GET", "/v2/orders"): [], ("GET", "/v2/holdings"): [],
        ("GET", "/api-data/api-scrip-master.csv"): master,
        ("POST", "/v2/marketfeed/quote"): {"data": {"IDX_I": {"13": {"last_price": 24010.5, "net_change": 10.5}, "21": {"last_price": 13.1}},
                                                    "NSE_FNO": {"555": {"last_price": 24050, "oi": 9, "volume": 8, "depth": {"buy": [{"price": 1, "quantity": 2}], "sell": []}}}}},
        ("POST", "/v2/optionchain"): {"data": {"last_price": 24010, "oc": {"24000.000000": {
            "ce": {"last_price": 120, "top_bid_price": 119.9, "top_ask_price": 120.1, "oi": 100, "previous_oi": 80, "volume": 5,
                   "implied_volatility": 12, "greeks": {"delta": .5, "gamma": .001, "theta": -9, "vega": 8}}, "pe": {}}}}},
        ("POST", "/v2/optionchain/expirylist"): {"data": ["2020-01-01", EXP]},
        ("POST", "/v2/charts/intraday"): {"timestamp": [60, 120], "open": [1, 2], "high": [2, 3], "low": [1, 1], "close": [2, 2], "volume": [7, 9]},
    }, seen)
    a = await ad.account()
    assert a["funds"] == {"balance": 113642, "margin": 98440, "used": 15202} and a["unrealized"] == -7 and not a["errors"]
    q = await ad.quotes()
    assert q["spot"] == {"ltp": 24010.5, "prev": 24000} and q["fut"]["ltp"] == 24050 and ad.lot_size == 65
    assert await ad.expiries() == [EXP]
    r = (await ad.chain(EXP, 24010))["rows"][0]
    assert r["ce"]["oi_chg"] == 20 and r["ce"]["delta"] == .5 and r["pe"] is None
    assert (await ad.candles())[1] == [120, 2, 3, 1, 2, 9]
    # The token goes to the broker's API only, never to the public instrument file host.
    assert all("access-token" not in x.headers for x in seen if x.url.host != "api.dhan.co")


async def test_upstox():
    side = {"instrument_key": "NSE_FO|1", "market_data": {"ltp": 50, "bid_price": 49, "ask_price": 51, "oi": 10, "prev_oi": 4, "volume": 3},
            "option_greeks": {"iv": 11, "delta": .4}}
    import gzip
    ad = Upstox("", {"api_key": "k", "api_secret": "s", "access_token": "t"})
    fut = [{"segment": "NSE_FO", "instrument_type": "FUT", "underlying_symbol": "NIFTY", "expiry": 1_830_000_000_000,
            "instrument_key": "NSE_FO|9", "trading_symbol": "NIFTY FUT"}]
    wire(ad, {
        ("GET", "/v3/user/get-funds-and-margin"): {"data": {"available_to_trade": {"total": 500.5, "cash_available_to_trade": {"cash": {"opening_balance": 600}, "margin_used": {"total": 99.5}}}}},
        ("GET", "/v2/portfolio/short-term-positions"): {"data": []}, ("GET", "/v2/order/retrieve-all"): (500, {"e": "t is down"}),
        ("GET", "/v2/portfolio/long-term-holdings"): {"data": []},
        ("GET", "/market-quote/instruments/exchange/NSE.json.gz"): fut,
        ("GET", "/v2/market-quote/quotes"): {"data": {"a": {"instrument_token": "NSE_INDEX|Nifty 50", "last_price": 24000, "net_change": -100}}},
        ("GET", "/v2/option/contract"): {"data": [{"lot_size": 65, "expiry": EXP}]},
        ("GET", "/v2/option/chain"): {"data": [{"strike_price": 24000, "call_options": side, "put_options": side}]},
    })
    a = await ad.account()
    assert a["funds"]["margin"] == 500.5 and list(a["errors"]) == ["orders"]            # partial, so the workspace shows yellow
    q = await ad.quotes()
    assert q["spot"]["prev"] == 24100 and q["vix"] is None and q["fut"] is None          # missing stays missing
    assert await ad.expiries() == [EXP] and ad.lot_size == 65
    assert (await ad.chain(EXP, 24000))["rows"][0]["pe"]["oi_chg"] == 6
    assert "client_id=k" in ad.login_url("http://localhost:8000/cb", "st") and "secret" not in ad.login_url("x", "y")


async def test_kite_chain_computes_greeks_and_leaves_oi_change_empty():
    csvt = ("instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
            f"1,1,NIFTYFUT,NIFTY,0,{EXP},0,0.05,65,FUT,NFO-FUT,NFO\n2,2,NIFTY24000CE,NIFTY,0,{EXP},24000,0.05,65,CE,NFO-OPT,NFO\n")
    ad = wire(Kite("", {"api_key": "k", "api_secret": "s", "access_token": "t"}), {
        ("GET", "/instruments/NFO"): csvt,
        ("GET", "/quote"): {"data": {"NFO:NIFTY24000CE": {"last_price": 150, "oi": 5, "volume": 1, "depth": {"buy": [{"price": 149, "quantity": 65}], "sell": [{"price": 151, "quantity": 65}]}},
                                     "NSE:NIFTY 50": {"last_price": 24010, "ohlc": {"close": 23900}}}},
    })
    c = (await ad.chain(EXP, 24010))["rows"][0]["ce"]
    assert c["oi_chg"] is None and 0.3 < c["delta"] < 0.8 and c["computed"] and ad.lot_size == 65
    assert (await ad.quotes())["spot"]["prev"] == 23900


async def test_kite_and_dhan_socket_frames(monkeypatch):
    got = []

    async def tick(w, p): got.append((w, p))

    class WS:
        def __init__(self, frames): self.f = frames
        async def __aenter__(self): return self
        async def __aexit__(self, *a): ...
        async def send(self, m): ...
        async def __aiter__(self):
            for x in self.f:
                yield x
    k = struct.pack(">H", 2) + struct.pack(">HIi", 8, 256265, 2401050) + struct.pack(">HIi", 8, 264969, 1310)
    monkeypatch.setattr("app.brokers.kite.websockets.connect", lambda *a, **kw: WS([b"\x00", k]))
    await Kite("", {}).ticks(tick)
    d = struct.pack("<BHBIfi", 2, 16, 0, 13, 24011.25, 0)
    monkeypatch.setattr("app.brokers.dhan.websockets.connect", lambda *a, **kw: WS([d]))
    await Dhan("", {}).ticks(tick)
    assert got == [("spot", 24010.5), ("vix", 13.1), ("spot", 24011.25)]


async def test_errors_hide_secrets_and_flag_auth():
    ad = wire(Dhan("", {"client_id": "c", "access_token": "SECRETTOKEN"}), {("GET", "/v2/fundlimit"): (401, {"bad": "SECRETTOKEN"})})
    with pytest.raises(BrokerError) as e:
        await ad.test()
    assert e.value.auth and "SECRETTOKEN" not in str(e.value)
    with pytest.raises(BrokerError):
        Custom("http://evil.example", {})


def test_no_adapter_can_write_orders():
    import inspect, re
    from app.brokers import base, custom, dhan, kite, upstox
    posts = {p for m in (base, custom, dhan, kite, upstox) for p in re.findall(r'"(?:POST|PUT|DELETE)", f?"([^"]+)"', inspect.getsource(m))}
    assert posts == {"/marketfeed/quote", "/optionchain", "/optionchain/expirylist", "/charts/intraday", "/v2/login/authorization/token", "/session/token"}


SNAP = {"expiry": EXP, "stats": {"pcr": 1.2, "ce_oi_chg": None}, "option_chain": [{"strike": 24000.0, "ce": {"ltp": 100, "ask": 101}, "pe": None}]}
GOOD = dict(bias="bullish", action="BUY_CE", strike=24000, expiry=EXP, entry=101, stop_loss=80, target=143, confidence=70, reasoning="r",
            key_levels=[], data_used=["stats.pcr"], portfolio="")


def test_llm_answers_are_checked_against_the_snapshot():
    d, w = service.check(service.Answer(**GOOD), SNAP)
    assert d["risk_reward"] == 2.0 and not w
    for change, word in ((dict(strike=25000), "not in the option chain"), (dict(stop_loss=120), "wrong order"), (dict(entry=300, target=400), "far from")):
        d, w = service.check(service.Answer(**{**GOOD, **change}), SNAP)
        assert d["action"] == "NO_TRADE" and d["entry"] is None and word in w[0]
    _, w = service.check(service.Answer(**{**GOOD, "data_used": ["stats.ce_oi_chg", "news.rbi"]}), SNAP)
    assert "stats.ce_oi_chg" in w[0] and "news.rbi" in w[0]


async def test_llm_adapters_parse_documented_replies():
    o = wire(OpenAICompatible("k", "https://x"), {("POST", "/chat/completions"): {"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 2}}})
    assert await o.complete("m", "s", "p", {}) == ("{}", {"input": 1, "output": 2})
    g = wire(Gemini("k", "https://x"), {("POST", "/models/m:generateContent"): {"candidates": [{"content": {"parts": [{"text": "hm", "thought": True}, {"text": "{}"}]}}]}})
    assert (await g.complete("m", "s", "p", {}))[0] == "{}"
    bad = wire(OpenAICompatible("KEY123", "https://x"), {("GET", "/models"): (400, {"m": "KEY123"})})
    with pytest.raises(LLMError) as e:
        await bad.models()
    assert "KEY123" not in str(e.value)


async def test_consensus_run_and_snapshot_privacy(book, monkeypatch):
    from app.db import Analysis, BrokerConn, LLMModel, LLMProvider, Session
    async with Session() as s:
        s.add(LLMProvider(id=1, kind="openai", name="P", key_enc=security.encrypt("LLMKEY")))
        for i, m in enumerate(("a", "b", "broken"), 1):
            s.add(LLMModel(id=i, provider_id=1, model=m))
        s.add(BrokerConn(workspace=1, broker="dhan", secrets_enc=security.encrypt({"access_token": "BROKERSECRET"}), share_with_llm=True))
        s.add(BrokerConn(workspace=2, broker="dhan", secrets_enc=security.encrypt({"access_token": "BROKERSECRET"}), share_with_llm=False))
        await s.commit()
    data = {"ts": "t", "funds": {"margin": 1}, "realized": 0, "unrealized": 0, "positions": [], "orders": [{"id": "ORDERID", "status": "OPEN"}]}
    snap = await service.build_snapshot(market, {1: data, 2: data})
    assert list(snap["broker_accounts"]) == ["workspace_1"]
    assert not any(x in json.dumps(snap) for x in ("BROKERSECRET", "LLMKEY", "ORDERID"))

    class Fake:
        async def complete(self, model, system, prompt, schema):
            assert "BROKERSECRET" not in prompt
            if model == "broken":
                raise LLMError("down")
            return json.dumps({**GOOD, "expiry": market.expiry, "data_used": ["stats.pcr"]}), {}
        async def close(self): ...
    monkeypatch.setattr(service, "adapter", lambda *a: Fake())
    async with Session() as s:
        a = Analysis(kind="SIM", mode="consensus", model_ids=[1, 2, 3], primary_id=1, snapshot=snap)
        s.add(a)
        await s.commit()
    await service.run(a.id)
    async with Session() as s:
        a = await s.get(Analysis, a.id)
    assert a.status == "DONE" and a.consensus["votes"]["bullish"] == 2 and a.results[2]["error"] == "down"
    async with Session() as s:
        assert not (await s.scalars(select(db.Order))).all()                      # an analysis never creates an order


async def test_broker_feed_end_to_end(book, monkeypatch):
    """A Dhan-format feed drives the market service, a MARKET-kind trade fills, then an outage blocks entries."""
    import asyncio
    from app.accounts import workspaces
    from app.engine import Intent, engine
    state, real = {"up": True}, httpx.AsyncClient
    leg_ = {"last_price": 100, "top_bid_price": 99.5, "top_ask_price": 100.5, "top_ask_quantity": 6500, "oi": 10, "previous_oi": 5, "volume": 1, "implied_volatility": 12}

    def h(req):
        if not state["up"]:
            return httpx.Response(503, text="maintenance")
        p = req.url.path
        body = {"/v2/fundlimit": {"availabelBalance": 1, "sodLimit": 2}, "/v2/positions": [], "/v2/orders": [], "/v2/holdings": [],
                "/v2/marketfeed/quote": {"data": {"IDX_I": {"13": {"last_price": 24010, "net_change": 10}}}},
                "/v2/optionchain/expirylist": {"data": [EXP]}, "/v2/charts/intraday": {},
                "/v2/optionchain": {"data": {"oc": {"24000.0": {"ce": leg_, "pe": leg_}}}}}.get(p)
        if p.endswith(".csv"):
            return httpx.Response(200, text="SEM_EXM_EXCH_ID,SEM_SMST_SECURITY_ID,SEM_INSTRUMENT_NAME,SEM_TRADING_SYMBOL,SEM_LOT_UNITS,SEM_EXPIRY_DATE\n"
                                             f"NSE,5,FUTIDX,NIFTY-X-FUT,65,{EXP}\n")
        return httpx.Response(200, json=body)
    monkeypatch.setattr("app.brokers.base.httpx.AsyncClient", lambda **k: real(transport=httpx.MockTransport(h)))
    monkeypatch.setattr("app.clock.session", lambda dt=None: {"state": "OPEN", "label": "Open", "calendar_ok": True})
    monkeypatch.setattr("app.engine.Engine._past_square_off", lambda self, r: False)

    async def no_ticks(self, cb): return None
    monkeypatch.setattr(Dhan, "ticks", no_ticks)
    async with db.Session() as s:
        s.add(db.BrokerConn(workspace=2, broker="dhan", secrets_enc=security.encrypt({"client_id": "c", "access_token": "t"})))
        await s.commit()
    w = workspaces[2]
    await w.load()
    market.on_update = engine.on_market
    try:
        await market.use("ws2", w.adapter)
        for _ in range(60):
            await asyncio.sleep(0.1)
            if market.chains and w.status == "GREEN":
                break
        assert w.status == "GREEN" and market.status()["label"] == "LIVE" and market.lot == 65
        o = await engine.submit(Intent(opt="CE", strike=24000))
        assert o["status"] == "FILLED" and o["kind"] == "MARKET" and o["ref_price"] == 100.5
        state["up"] = False
        for _ in range(40):
            await asyncio.sleep(0.1)
            if market.error:
                break
        assert "503" in market.error
        market.last_ok -= 60                                                       # the outage has lasted a minute
        assert market.status()["label"] == "DOWN" and market.kind == "MARKET"      # no quiet switch to the simulator
        assert (await engine.submit(Intent(opt="CE", strike=24000)))["status"] == "REJECTED"
        assert not await w.check() and w.status == "RED"
    finally:
        await market.stop()
        market.on_update = None
        w.task.cancel()
