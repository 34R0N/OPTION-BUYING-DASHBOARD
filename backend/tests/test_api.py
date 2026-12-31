import httpx

from app import api, main
from app.accounts import workspaces
from app.market import market


def client(**kw):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://localhost", **kw)


async def test_auth_buttons_hooks_and_secret_hygiene(book):
    api._pw["hash"] = None
    async with client() as c:
        assert (await c.get("/api/frame")).status_code == 401
        assert (await c.get("/api/frame", headers={"host": "evil.example"})).status_code == 400
        assert (await c.post("/api/auth/setup", json={"password": "correct horse"})).status_code == 200
        assert (await c.post("/api/auth/setup", json={"password": "another one"})).status_code == 409
        assert (await c.post("/api/orders", json={"opt": "CE"}, headers={"origin": "http://evil.example"})).status_code == 403
        f = (await c.get("/api/frame")).json()
        assert f["mode"] == "PAPER" and f["market"]["status"]["label"] == "SIMULATED"

        assert (await c.post("/api/buttons/EXIT_ALL/fire", json={})).status_code == 400
        assert (await c.post("/api/emergency", json={})).status_code == 400
        assert (await c.post("/api/buttons/CALL_ATM/fire", json={"id": "1"})).json()["ok"]

        body = {"name": "Alpha", "enabled": True, "url": "https://hooks.example/abc?key=HOOKSECRET", "inbound": False}
        assert (await c.put("/api/buttons/PUT_ATM", json=body)).status_code == 200
        assert (await c.put("/api/buttons/PUT_ATM", json={**body, "url": "ftp://x"})).status_code == 400
        prm = {"workspace": 1, "lots": 1, "strike_offset": 2}
        assert (await c.put("/api/buttons/CALL_ITM", json={"name": "x", "enabled": True, "params": prm})).status_code == 400
        assert (await c.put("/api/buttons/CALL_OTM", json={"name": "x", "enabled": True, "params": prm})).status_code == 200
        all_b = await c.get("/api/buttons")
        assert "HOOKSECRET" not in all_b.text and "token" not in all_b.text
        path = (await c.get("/api/buttons/PUT_ATM/inbound")).json()["url"].split("8000")[1]

        r = await c.put("/api/brokers/1", json={"broker": "dhan", "secrets": {"client_id": "77", "access_token": "BROKERSECRET"}})
        assert r.status_code == 200
        assert "BROKERSECRET" not in (await c.get("/api/brokers")).text
        # A changed endpoint must not inherit the saved token.
        r = await c.put("/api/brokers/1", json={"broker": "dhan", "endpoint": "https://evil.example", "secrets": {}})
        assert r.status_code == 400
        await c.delete("/api/brokers/1")
        assert workspaces[1].status == "GREY"
        assert "BROKERSECRET" not in (await c.get("/api/logs/audit?limit=500")).text

        s = (await c.get("/api/strategies")).json()
        assert len(s["strategies"]) == 7 and not any(x["enabled"] for x in s["strategies"])
        assert (await c.post("/api/market/source", json={"source": "sim"})).json()["ok"]
        assert (await c.post("/api/market/source", json={"source": "ws2"})).status_code == 400
        assert (await c.get("/api/candles?tf=7")).status_code == 422
        assert (await c.post("/api/llm/analyse", json={"mode": "single"})).status_code == 409
        for p in ("workspaces", "performance", "trades", "settings", "candles?tf=5", "analysis?tf=15", "chain", "llm", "logs/orders", "logs/signals", "trades/1"):
            assert (await c.get("/api/" + p)).status_code == 200, p
    async with client() as anon:                                                  # a hook needs no session, only its token
        assert (await anon.post(path, json={"id": "a"})).status_code == 404       # inbound is off
        async with client() as c2:
            await c2.post("/api/auth/login", json={"password": "correct horse"})
            await c2.put("/api/buttons/PUT_ATM", json={**body, "url": None, "inbound": True})
        assert (await anon.post(path, json={"id": "a"})).json()["mode"] == "PAPER"
        assert (await anon.post("/api/hooks/wrong")).status_code == 404
        for _ in range(5):
            assert (await anon.post("/api/auth/login", json={"password": "wrongwrong"})).status_code == 401
        assert (await anon.post("/api/auth/login", json={"password": "correct horse"})).status_code == 429


async def test_strategy_signal_goes_through_the_engine(book):
    from sqlalchemy import select
    from app.db import Order, Session, Signal, Strategy
    from app.strategies import Config, runner
    async with Session() as s:
        st = Strategy(name="T", enabled=True, config=Config(timeframe=1, entry_call=[{"left": "price", "op": ">", "right": 1}]).model_dump())
        s.add(st)
        await s.commit()
    mk = lambda n: [[60 * i, 24000, 24001, 23999, 24000, 5] for i in range(n)]
    market.candles = mk(30)
    await runner.pass_once()                                                      # first sight of a strategy never trades
    async with Session() as s:
        assert not (await s.scalars(select(Order))).all()
    market.candles = mk(31)
    await runner.pass_once()
    await runner.pass_once()
    async with Session() as s:
        o, g = (await s.scalars(select(Order))).all(), (await s.scalars(select(Signal))).all()
    assert len(o) == len(g) == 1 and o[0].source_name == "T" and g[0].decision == "EXECUTED" and g[0].features["price"] == 24000
