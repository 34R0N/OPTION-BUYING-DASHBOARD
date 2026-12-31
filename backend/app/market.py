"""Market data service: one active source, honest freshness labels, automatic reconnection.

The service never switches from a broker feed to the simulator by itself. When a feed fails, it says so.
"""
import asyncio, logging, time

from . import analytics, audit, bus, clock
from .brokers.base import BrokerError
from .sim import SimSource

log = logging.getLogger("market")
STALE_AFTER, FROZEN_AFTER = 15, 90


class Market:
    def __init__(self):
        self.source, self.source_key = None, None
        self.kind = "SIM"
        self.on_update = None                       # the engine's price hook
        self.pinned: set[str] = set()               # expiries that open positions need
        self.expiry: str | None = None
        self.tasks: list[asyncio.Task] = []
        self._clear()

    def _clear(self):
        self.spot = self.vix = self.fut = None
        self.chains: dict[str, dict] = {}
        self.expiries: list[str] = []
        self.candles: list = []
        self.error, self.warning = None, None
        self.last_ok = self.last_move = 0.0
        self.last_ts: str | None = None
        self.socket = "off"

    async def use(self, key: str, source) -> None:
        await self.stop()
        self._clear()
        self.source, self.source_key = source, key
        self.kind = "SIM" if key == "sim" else "MARKET"
        if source:
            self.tasks = [asyncio.create_task(self._loop(f)) for f in (self._quotes, self._chains, self._history)]
            self.tasks.append(asyncio.create_task(self._socket()))

    async def stop(self):
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.tasks = []

    # ---- loops -------------------------------------------------------------------------------------------
    async def _loop(self, step):
        delay = 1.0
        while True:
            try:
                wait = await step()
                delay = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as e:
                msg = str(e) if isinstance(e, BrokerError) else f"Unexpected data from {self.source.name} ({type(e).__name__})"
                if not isinstance(e, BrokerError):
                    log.exception("market step failed")
                if self.error != msg:
                    self.error = msg
                    await audit.record("market", msg, "error", source=self.source_key)
                wait, delay = delay, min(delay * 2, 30)
            await asyncio.sleep(wait)

    async def _quotes(self):
        q = await self.source.quotes()
        if not q["spot"]:
            raise BrokerError(f"{self.source.name} sent no NIFTY price")
        self._mark(q["spot"]["ltp"])
        self.spot, self.vix, self.fut, self.warning = q["spot"], q["vix"], q["fut"], q["warning"]
        if self.error:
            self.error = None
            await audit.record("market", f"{self.source.name} data is back", source=self.source_key)
        if self.on_update:
            await self.on_update()
        return self.source.quote_every if clock.session()["state"] != "CLOSED" or self.kind == "SIM" else 15

    async def _chains(self):
        if not self.spot:
            return 0.3
        if not self.expiries or not self.expiries[0] >= clock.today():
            self.expiries = await self.source.expiries()
            if not self.expiries:
                raise BrokerError(f"{self.source.name} sent no NIFTY option expiries")
        if self.expiry not in self.expiries:
            self.expiry = self.expiries[0]
        for e in [self.expiry, *sorted(self.pinned - {self.expiry})]:
            if e not in self.expiries:
                continue
            c = await self.source.chain(e, self.spot["ltp"])
            if not c["rows"]:
                raise BrokerError(f"{self.source.name} sent an empty option chain for {e}")
            self.chains[e] = {**c, "expiry": e, "at": time.time(), "ts": clock.iso()}
        if self.on_update:
            await self.on_update()
        return self.source.chain_every if clock.session()["state"] != "CLOSED" or self.kind == "SIM" else 30

    async def _history(self):
        if self.kind == "SIM" and self.candles:
            self.candles = await self.source.candles()
            return 1
        rows = await self.source.candles()
        if rows:
            self.candles = rows[-2000:]
        return 1 if self.kind == "SIM" else 45

    async def _socket(self):
        delay = 1
        while True:
            try:
                self.socket = "connecting"
                r = await self.source.ticks(self._tick)
                if r is None and self.socket == "connecting":
                    self.socket = "polling"
                    return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.socket = "reconnecting"
                log.info("socket dropped (%s), retrying in %ss", type(e).__name__, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def _tick(self, what: str, px: float):
        self.socket = "streaming"
        tgt = self.spot if what == "spot" else self.vix
        if tgt and px > 0:
            tgt["ltp"] = px
            if what == "spot":
                self._mark(px)

    def _mark(self, px: float):
        now = time.time()
        self.last_ok, self.last_ts = now, clock.iso()
        if not self.spot or self.spot["ltp"] != px:
            self.last_move = now
        if self.kind == "MARKET" and self.candles and clock.session()["state"] == "OPEN":
            t, b = int(now) // 60 * 60, self.candles[-1]
            if b[0] < t:
                self.candles.append([t, px, px, px, px, 0.0])
            elif b[0] == t:
                b[2], b[3], b[4] = max(b[2], px), min(b[3], px), px

    # ---- reads -------------------------------------------------------------------------------------------
    def status(self) -> dict:
        sess = clock.session()
        age = time.time() - self.last_ok if self.last_ok else None
        if self.kind == "SIM":
            label, detail = "SIMULATED", "Invented prices for practice. Not market data."
            sess = {"state": "OPEN", "label": "Simulator runs all day", "calendar_ok": True}
        elif not self.source:
            label, detail = "DOWN", self.error or "No market data source is connected"
        elif age is None:
            label, detail = ("DOWN", self.error) if self.error else ("CONNECTING", "Waiting for the first price")
        elif sess["state"] == "CLOSED":
            label, detail = "CLOSED", "Last received prices. The market is closed."
        elif age > STALE_AFTER:
            label, detail = "DOWN", self.error or f"No price for {int(age)} seconds"
        elif sess["state"] == "OPEN" and time.time() - self.last_move > FROZEN_AFTER:
            label, detail = "DELAYED", "The price has not moved for over 90 seconds. The feed may be delayed."
        else:
            label, detail = "LIVE", "Broker feed"
        return {"label": label, "detail": detail, "kind": self.kind, "source": self.source.name if self.source else None,
                "source_key": self.source_key, "ts": self.last_ts, "age": round(age, 1) if age is not None else None,
                "error": self.error, "warning": self.warning, "transport": self.socket, "session": sess}

    def tradable(self) -> str | None:
        """None when new entries may be priced, else the reason they may not."""
        st = self.status()
        if st["label"] in ("SIMULATED", "LIVE"):
            return None if st["session"]["state"] == "OPEN" else f"Market is not open: {st['session']['label']}"
        return f"Market data is {st['label'].lower()}: {st['detail']}"

    def quote(self, expiry: str, strike: float, opt: str) -> tuple[dict | None, float]:
        """The option's quote and its age in seconds."""
        c = self.chains.get(expiry)
        if not c:
            return None, float("inf")
        row = next((r for r in c["rows"] if r["strike"] == strike), None)
        return (row or {}).get(opt.lower()), time.time() - c["at"]

    @property
    def lot(self) -> int | None:
        return self.source.lot_size if self.source else None

    def stats(self) -> dict:
        return analytics.chain_stats(self.chains.get(self.expiry), self.spot["ltp"] if self.spot else None)

    def frame(self, width: int = 15) -> dict:
        ch, st = self.chains.get(self.expiry), self.stats()
        rows = ch["rows"] if ch else []
        if st["atm"] and rows:
            i = next(n for n, r in enumerate(rows) if r["strike"] == st["atm"])
            rows = rows[max(0, i - width):i + width + 1]
        return {"status": self.status(), "spot": self.spot, "fut": self.fut, "vix": self.vix, "expiry": self.expiry,
                "expiries": self.expiries[:8], "stats": st, "lot": self.lot,
                "chain": {"ts": ch["ts"], "age": round(time.time() - ch["at"], 1), "rows": rows} if ch else None,
                "bar": self.candles[-1] if self.candles else None}


market = Market()
