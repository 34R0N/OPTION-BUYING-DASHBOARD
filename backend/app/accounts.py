"""The two independent broker workspaces: connection state, read-only account polling, reconnection."""
import asyncio, logging, secrets, time

from . import audit, bus, clock
from .brokers.base import BrokerError
from .brokers.registry import REGISTRY
from .db import BrokerConn, Session, get_setting, put_setting
from .market import market
from .security import decrypt
from .sim import SimSource

log = logging.getLogger("accounts")
POLL = 10


class Workspace:
    def __init__(self, n: int):
        self.n, self.adapter, self.task = n, None, None
        self.status, self.detail, self.data, self.checked = "GREY", "Not configured", None, None

    def public(self) -> dict:
        return {"workspace": self.n, "status": self.status, "detail": self.detail, "checked": self.checked, "account": self.data}

    async def _set(self, status, detail):
        changed = (status, detail) != (self.status, self.detail)
        self.status, self.detail = status, detail
        if changed:
            await audit.record("broker", f"Workspace {self.n}: {detail}", "error" if status == "RED" else "info")
        await bus.publish("broker", self.public(), shared=False)

    async def load(self) -> None:
        """(Re)build the adapter from stored settings and start polling."""
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        old, self.adapter, self.data, self.task = self.adapter, None, None, None
        async with Session() as s:
            c = await s.get(BrokerConn, self.n)
        if not c or not c.broker or not c.secrets_enc:
            await self._set("GREY", "Not configured")
        else:
            cls = REGISTRY[c.broker]
            try:
                creds = decrypt(c.secrets_enc)
                self.adapter = cls(c.endpoint, creds, c.options)
            except (BrokerError, RuntimeError) as e:
                await self._set("RED", str(e))
            else:
                missing = [l for k, l, _ in cls.fields if k in ("access_token", "client_id") and not creds.get(k)]
                if missing and cls.slug != "custom":
                    await self._set("YELLOW", f"{cls.name} needs: {', '.join(missing)}")
                else:
                    await self._set("YELLOW", f"Connecting to {cls.name}")
                    self.task = asyncio.create_task(self._poll())
        if market.source_key == f"ws{self.n}":
            await market.use(f"ws{self.n}", self.adapter if self.adapter and self.adapter.market else None)
        if old:
            await old.close()

    async def check(self) -> bool:
        try:
            who = await self.adapter.test()
            self.data = await self.adapter.account()
        except BrokerError as e:
            self.data, self.checked = None, clock.iso()
            await self._set("RED", ("Sign-in failed: " if e.auth else "") + str(e))
            return False
        except Exception as e:
            log.exception("broker poll failed")
            self.data = None
            await self._set("RED", f"Unexpected reply from the broker ({type(e).__name__})")
            return False
        self.checked = clock.iso()
        errs = self.data["errors"]
        await self._set("YELLOW" if errs else "GREEN", f"Partly connected. Failed: {', '.join(errs)}" if errs else who)
        return True

    async def _poll(self):
        delay = POLL
        while True:
            ok = await self.check()
            delay = POLL if ok else min(delay * 2, 300)
            await asyncio.sleep(delay)


workspaces = {1: Workspace(1), 2: Workspace(2)}
_states: dict[str, tuple[int, float]] = {}


def new_state(ws: int) -> str:
    now = time.time()
    for k in [k for k, v in _states.items() if v[1] < now]:
        del _states[k]
    st = secrets.token_urlsafe(24)
    _states[st] = (ws, now + 600)
    return st


def take_state(st: str) -> int | None:
    v = _states.pop(st, None)
    return v[0] if v and v[1] > time.time() else None


async def select_source(key: str) -> None:
    async with Session() as s:
        m = await get_setting(s, "market")
        await put_setting(s, "market", {**m, "source": key})
        last = (await get_setting(s, "sim")).get("spot")
        await s.commit()
    if key == "sim":
        await market.use("sim", SimSource(end=last))
    else:
        a = workspaces[int(key[-1])].adapter
        await market.use(key, a if a and a.market else None)
