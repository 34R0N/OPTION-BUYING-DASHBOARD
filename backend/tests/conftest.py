import os, tempfile, time

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ["REDIS_URL"] = ""
import pytest
from sqlalchemy import delete

from app import clock, db, strategies, webhooks
from app.engine import engine
from app.market import market
from app.sim import SimSource


class Book:
    """A hand-driven option chain, so tests decide every price."""
    name, market, lot_size = "Test feed", True, 65
    quote_every = chain_every = 1

    def __init__(self):
        self.spot, self.px, self.expiry = 24000.0, {}, clock.weekly_expiries(1)[0]

    def push(self, age=0):
        rows = []
        for k in range(23500, 24550, 50):
            row = {"strike": float(k)}
            for o in ("ce", "pe"):
                p = self.px.get((k, o), 100.0)
                row[o] = {"ltp": p, "bid": p, "ask": p, "bid_qty": 6500, "ask_qty": 6500, "oi": 1000, "oi_chg": 10, "volume": 5, "iv": 12}
            rows.append(row)
        market.spot, market.expiries, market.expiry = {"ltp": self.spot, "prev": 24000}, [self.expiry], self.expiry
        market.chains = {self.expiry: {"rows": rows, "expiry": self.expiry, "at": time.time() - age, "ts": clock.iso()}}
        market.last_ok = market.last_move = time.time()

    async def close(self): ...


@pytest.fixture
async def book():
    await db.init()
    async with db.Session() as s:
        for t in reversed(db.Base.metadata.sorted_tables):
            await s.execute(delete(t))
        await webhooks.seed(s)
        await strategies.seed(s)
        costs = {**db.DEFAULTS["costs"], "slippage_pct": 0}
        await db.put_setting(s, "costs", costs)
        await s.commit()
    b = Book()
    market._clear()
    market.source, market.source_key, market.kind = b, "sim", "SIM"
    webhooks._last.clear()
    strategies.runner.seen.clear()
    b.push()
    return b


async def set_risk(**kw):
    async with db.Session() as s:
        await db.put_setting(s, "risk", {**db.DEFAULTS["risk"], **kw})
        await s.commit()
