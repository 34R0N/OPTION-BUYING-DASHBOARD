import asyncio, secrets, time
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, BeforeValidator, Field
from sqlalchemy import select

from . import analytics, audit, bus, clock, config, reports, webhooks
from .accounts import new_state, select_source, take_state, workspaces
from .brokers.base import BrokerError
from .brokers.registry import REGISTRY, catalog
from .db import (Analysis, Audit, BrokerConn, Button, Fill, JournalNote, LLMModel, LLMProvider, Order, Position, Session, Setting,
                 Signal, Strategy, WebhookLog, get_setting, put_setting, recent, utcnow)
from .engine import Intent, Rejected, Rule, engine
from .llm import service as llm
from .llm.adapters import CATALOG, LLMError, adapter
from .market import market
from .security import check_password, decrypt, encrypt, hash_password, new_session, valid_session
from .strategies import Config, runner

router = APIRouter(prefix="/api")
_pw: dict = {"hash": None}
_fails: list[float] = []


def bad(msg: str, code: int = 400):
    raise HTTPException(code, msg)


# ---- sign-in -------------------------------------------------------------------------------------------------
async def password_hash() -> str | None:
    if not _pw["hash"]:
        async with Session() as s:
            row = await s.get(Setting, "password")
            _pw["hash"] = row.value["hash"] if row else None
    return _pw["hash"]


class Password(BaseModel):
    password: str = Field(min_length=8, max_length=200)
    current: str | None = None


def _cookie(resp: Response, h: str):
    resp.set_cookie("nt", new_session(h), httponly=True, samesite="strict", secure=config.PUBLIC_URL.startswith("https://"),
                    max_age=config.SESSION_HOURS * 3600)


@router.get("/health")
async def health():
    return {"ok": True}


@router.get("/auth/state")
async def auth_state(req: Request):
    h = await password_hash()
    return {"setup": h is None, "signed_in": valid_session(req.cookies.get("nt"), h)}


async def _save_password(pw: str) -> str:
    h = await asyncio.to_thread(hash_password, pw)
    async with Session() as s:
        await put_setting(s, "password", {"hash": h})
        await s.commit()
    _pw["hash"] = h
    return h


@router.post("/auth/setup")
async def setup(b: Password, resp: Response):
    if await password_hash():
        bad("A password is already set", 409)
    _cookie(resp, await _save_password(b.password))
    await audit.record("security", "Password created")
    return {"ok": True}


@router.post("/auth/login")
async def login(b: Password, resp: Response):
    now = time.time()
    _fails[:] = [t for t in _fails if t > now - 60]
    if len(_fails) >= 5:
        bad("Too many attempts. Wait a minute", 429)
    h = await password_hash()
    if not h or not await asyncio.to_thread(check_password, b.password, h):
        _fails.append(now)
        await audit.record("security", "Failed sign-in", "warn")
        bad("Wrong password", 401)
    _cookie(resp, h)
    return {"ok": True}


@router.post("/auth/logout")
async def logout(resp: Response):
    resp.delete_cookie("nt")
    return {"ok": True}


@router.post("/password")
async def change_password(b: Password, resp: Response):
    if not b.current or not await asyncio.to_thread(check_password, b.current, await password_hash()):
        bad("The current password is wrong", 403)
    _cookie(resp, await _save_password(b.password))
    await audit.record("security", "Password changed")
    return {"ok": True}


# ---- live frame ----------------------------------------------------------------------------------------------
async def frame() -> dict:
    async with Session() as s:
        acct = await engine.account(s)
        pos = await engine.open_positions(s)
        pend = (await s.scalars(select(Order).where(Order.status == "PENDING").order_by(Order.id))).all()
        halt, risk = await engine.halt_state(s), await get_setting(s, "risk")
        await s.commit()
    return {"mode": "PAPER", "now": clock.iso(), "market": market.frame(), "account": acct, "positions": [p.dict() for p in pos],
            "pending": [o.dict("intent") for o in pend], "halt": halt, "risk": risk,
            "brokers": {n: {k: v for k, v in w.public().items() if k != "account"} for n, w in workspaces.items()},
            "strategies": runner.state, "system": bus.state}


@router.get("/frame")
async def get_frame():
    return await frame()


def _tf(v) -> int:
    if str(v) not in ("1", "3", "5", "15"):
        raise ValueError("Use 1, 3, 5 or 15")
    return int(v)


Timeframe = Annotated[int, BeforeValidator(_tf)]


@router.get("/candles")
async def candles(tf: Timeframe = 5):
    cs = analytics.aggregate(market.candles, tf)
    return {"kind": market.kind, "tf": tf, "candles": cs[-600:], "ema9": analytics.ema_series(cs, 9)[-600:],
            "ema21": analytics.ema_series(cs, 21)[-600:], "vwap": analytics.vwap_series(cs)[-600:]}


@router.get("/analysis")
async def analysis(tf: Timeframe = 5):
    return analytics.summary(market.candles, tf, market.stats(), market.vix["ltp"] if market.vix else None)


@router.get("/chain")
async def chain():
    return {**market.frame(60)}


class Expiry(BaseModel):
    expiry: str


@router.post("/market/expiry")
async def set_expiry(b: Expiry):
    if b.expiry not in market.expiries:
        bad("That expiry is not listed")
    market.expiry = b.expiry
    async with Session() as s:
        await put_setting(s, "market", {**await get_setting(s, "market"), "expiry": b.expiry})
        await s.commit()
    return {"ok": True}


class Source(BaseModel):
    source: Literal["sim", "ws1", "ws2"]


@router.post("/market/source")
async def set_source(b: Source):
    if b.source == market.source_key:
        return {"ok": True}
    if b.source != "sim":
        w = workspaces[int(b.source[-1])]
        if not w.adapter or not w.adapter.market:
            bad(f"Workspace {b.source[-1]} has no broker that supplies market data")
    async with Session() as s:
        live = await engine.open_positions(s)
        if live or await s.scalar(select(Order.id).where(Order.status == "PENDING").limit(1)):
            bad("Close all positions and waiting orders first. They need the current data source for their prices")
    await select_source(b.source)
    await audit.record("market", f"Market data source changed to {market.source.name}", "warn")
    return {"ok": True}


# ---- orders and positions ------------------------------------------------------------------------------------
@router.post("/orders")
async def place(b: Intent):
    b.source, b.source_name, b.strategy_id = "manual", "Manual ticket", None
    return await engine.submit(b)


class ExitBody(BaseModel):
    lots: int | None = Field(None, ge=1)


class Levels(BaseModel):
    sl: float | None = Field(None, gt=0)
    target: float | None = Field(None, gt=0)
    trail: float | None = Field(None, gt=0)


class Settle(BaseModel):
    index_close: float = Field(gt=1000, lt=200000)


async def _guarded(coro):
    try:
        return await coro
    except Rejected as e:
        bad(str(e), 409)


@router.post("/positions/{pid}/exit")
async def exit_position(pid: int, b: ExitBody):
    return await _guarded(engine.exit(pid, b.lots))


@router.post("/positions/{pid}/levels")
async def set_levels(pid: int, b: Levels):
    return await _guarded(engine.modify(pid, b.sl, b.target, b.trail))


@router.post("/positions/{pid}/settle")
async def settle(pid: int, b: Settle):
    return await _guarded(engine.settle(pid, b.index_close))


@router.post("/orders/{oid}/cancel")
async def cancel(oid: int):
    return {"cancelled": await engine.cancel(oid)}


class Confirm(BaseModel):
    confirm: bool = False
    id: str | None = Field(None, max_length=60)


@router.post("/emergency")
async def emergency(b: Confirm):
    if not b.confirm:
        bad("Confirmation is required")
    return await engine.emergency()


@router.post("/resume")
async def resume(b: Confirm):
    if not b.confirm:
        bad("Confirmation is required")
    await engine.resume()
    return {"ok": True}


# ---- buttons and webhooks ------------------------------------------------------------------------------------
class ButtonParams(BaseModel):
    workspace: Literal[1, 2] = 1
    lots: int = Field(1, ge=1, le=200)
    order_type: Literal["MARKET", "LIMIT"] = "MARKET"
    limit_offset: float = Field(0, ge=0, le=500)
    strike_offset: int = Field(0, ge=-15, le=15)
    expiry_index: int = Field(0, ge=0, le=3)
    sl: Rule = Rule()
    target: Rule = Rule()
    trail: Rule = Rule()


class ButtonBody(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    enabled: bool
    deliver: bool = False
    inbound: bool = False
    url: str | None = Field(None, max_length=1000)     # None keeps the stored URL, "" removes it
    params: ButtonParams | None = None


@router.get("/buttons")
async def buttons():
    async with Session() as s:
        rows = (await s.scalars(select(Button).order_by(Button.pos))).all()
    return [{**b.dict(), "has_url": bool(b.url_enc)} for b in rows]


@router.put("/buttons/{slot}")
async def save_button(slot: str, b: ButtonBody):
    async with Session() as s:
        row = await s.get(Button, slot) or bad("Unknown button", 404)
        if b.url is not None:
            if b.url.strip():
                try:
                    url = webhooks.valid_url(b.url)
                except ValueError as e:
                    bad(str(e))
                row.url_enc, row.url_hint, row.hook_status = encrypt(url), webhooks.hint(url), "UNTESTED"
            else:
                row.url_enc, row.url_hint, row.hook_status = None, "", "NOT_SET"
        if b.deliver and not row.url_enc:
            bad("Add a webhook URL before turning on delivery")
        row.name, row.enabled, row.deliver, row.inbound = b.name.strip(), b.enabled, b.deliver, b.inbound
        if slot != "EXIT_ALL" and b.params:
            if webhooks.fit_strike(slot, b.params.strike_offset) != b.params.strike_offset:
                bad(f"That strike does not match this button, which always buys {slot[-3:]}")
            row.params = {**b.params.model_dump(), "opt": row.params["opt"]}
        await s.commit()
    await audit.record("webhook", f"{b.name} settings saved", slot=slot, enabled=b.enabled, deliver=b.deliver, inbound=b.inbound)
    await bus.publish("buttons", None)
    return {"ok": True}


@router.post("/buttons/{slot}/fire")
async def fire(slot: str, b: Confirm):
    if slot == "EXIT_ALL" and not b.confirm:
        bad("Squaring off all trades needs confirmation")
    return await webhooks.fire(slot, "UI", b.id)


@router.post("/buttons/{slot}/test")
async def test_button(slot: str):
    return await webhooks.test(slot)


@router.get("/buttons/{slot}/inbound")
async def inbound_url(slot: str):
    async with Session() as s:
        row = await s.get(Button, slot) or bad("Unknown button", 404)
    return {"url": f"{config.PUBLIC_URL}/api/hooks/{decrypt(row.token_enc)}"}


@router.post("/buttons/{slot}/rotate")
async def rotate(slot: str):
    async with Session() as s:
        row = await s.get(Button, slot) or bad("Unknown button", 404)
        row.token_enc = encrypt(secrets.token_urlsafe(24))
        await s.commit()
    await audit.record("webhook", f"{row.name} trigger address replaced", "warn")
    return await inbound_url(slot)


@router.post("/hooks/{token}")
async def hook(token: str, req: Request):
    """Inbound trigger, for example from a TradingView alert. An optional JSON "id" makes retries safe."""
    async with Session() as s:
        rows = (await s.scalars(select(Button))).all()
    row = next((b for b in rows if secrets.compare_digest(decrypt(b.token_enc).encode(), token.encode())), None)
    if not row or not row.inbound:
        bad("Not found", 404)
    raw, idem = (await req.body())[:4096], None
    try:
        import json
        d = json.loads(raw) if raw else {}
        idem = str(d["id"])[:60] if isinstance(d, dict) and d.get("id") else None
    except ValueError:
        pass
    r = await webhooks.fire(row.slot, "IN", idem)
    return {"ok": r["ok"], "message": r["message"], "mode": "PAPER"}


# ---- brokers -------------------------------------------------------------------------------------------------
class ConnBody(BaseModel):
    broker: str
    label: str = Field("", max_length=60)
    endpoint: str = Field("", max_length=200)
    secrets: dict[str, str] = {}
    options: dict[str, str] = {}
    share_with_llm: bool = False


def _ws(n: int):
    return workspaces.get(n) or bad("Unknown workspace", 404)


@router.get("/brokers")
async def brokers():
    out = []
    async with Session() as s:
        for n, w in workspaces.items():
            c = await s.get(BrokerConn, n)
            saved = {}
            if c and c.secrets_enc:
                try:
                    plain = decrypt(c.secrets_enc)
                    secret = {k: x for k, _, x in REGISTRY[c.broker].fields}
                    saved = {k: "saved" if secret.get(k, True) else v for k, v in plain.items() if v}
                except RuntimeError:
                    pass
            out.append({**w.public(), "config": {**c.dict(), "saved": saved} if c else None})
    return {"catalog": catalog(), "workspaces": out, "redirect_url": f"{config.PUBLIC_URL}/api/oauth/callback"}


@router.put("/brokers/{n}")
async def save_broker(n: int, b: ConnBody):
    w = _ws(n)
    cls = REGISTRY.get(b.broker) or bad("Unknown broker")
    ep = b.endpoint.strip()
    if ep and not ep.startswith("https://"):
        bad("The API endpoint must start with https://")
    if cls.slug == "custom" and not ep:
        bad("Enter the broker's API base URL")
    keys = {k for k, _, _ in cls.fields}
    async with Session() as s:
        c = await s.get(BrokerConn, n)
        old = decrypt(c.secrets_enc) or {} if c and c.broker == b.broker else {}
        if c and c.broker == b.broker and (ep or cls.default_endpoint) != (c.endpoint or cls.default_endpoint):
            old = {}            # never send saved credentials to a new address without them being typed again
        creds = {**old, **{k: v.strip() for k, v in b.secrets.items() if k in keys and v.strip()}}
        if not creds:
            bad("Enter the credentials for this broker")
        if not c:
            c = BrokerConn(workspace=n)
            s.add(c)
        c.broker, c.label, c.endpoint, c.options = b.broker, b.label.strip() or cls.name, ep, b.options
        c.secrets_enc, c.share_with_llm = encrypt(creds), b.share_with_llm
        await s.commit()
    await audit.record("broker", f"Workspace {n}: {cls.name} settings saved", fields=sorted(creds))
    await w.load()
    return {"ok": True}


@router.post("/brokers/{n}/test")
async def test_broker(n: int):
    w = _ws(n)
    if not w.adapter:
        bad(w.detail)
    ok = await w.check()
    return {"ok": ok, "message": w.detail}


@router.delete("/brokers/{n}")
async def drop_broker(n: int):
    w = _ws(n)
    if market.source_key == f"ws{n}":
        bad("This broker supplies the market data. Switch the data source first")
    async with Session() as s:
        c = await s.get(BrokerConn, n)
        if c:
            await s.delete(c)
            await s.commit()
    await w.load()
    await audit.record("broker", f"Workspace {n}: connection and credentials deleted", "warn")
    return {"ok": True}


@router.post("/brokers/{n}/oauth")
async def oauth_start(n: int):
    w = _ws(n)
    async with Session() as s:
        c = await s.get(BrokerConn, n)
    if not c or not REGISTRY[c.broker].oauth:
        bad("This broker does not use sign-in through its website")
    creds = decrypt(c.secrets_enc)
    if not creds.get("api_key") or not creds.get("api_secret"):
        bad("Save the API key and secret first")
    return {"url": w.adapter.login_url(f"{config.PUBLIC_URL}/api/oauth/callback", new_state(n))}


@router.get("/oauth/callback")
async def oauth_done(req: Request):
    n = take_state(req.query_params.get("state", ""))
    msg, ok = "This sign-in link has expired. Start again from Broker Connections.", False
    if n:
        w = workspaces[n]
        try:
            got = await w.adapter.exchange(dict(req.query_params), f"{config.PUBLIC_URL}/api/oauth/callback")
            async with Session() as s:
                c = await s.get(BrokerConn, n)
                c.secrets_enc = encrypt({**decrypt(c.secrets_enc), **got})
                await s.commit()
            await w.load()
            msg, ok = "Signed in. You can close this tab.", True
        except (BrokerError, KeyError, TypeError) as e:
            msg = f"Sign-in failed. {e}" if isinstance(e, BrokerError) else "Sign-in failed. The broker's reply was not understood."
        await audit.record("broker", f"Workspace {n}: {'signed in' if ok else msg}", "info" if ok else "error")
    from html import escape
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>Broker sign-in</title><body style='background:#0e1114;color:#e6e9ec;"
                        f"font:16px system-ui;padding:48px'><p>{escape(msg)}</p><p><a style='color:#6aabf1' href='/brokers/'>Back to the terminal</a></p>")


# ---- LLMs ----------------------------------------------------------------------------------------------------
class ProviderBody(BaseModel):
    kind: Literal["anthropic", "openai", "gemini", "deepseek", "compatible"]
    name: str = Field("", max_length=60)
    base_url: str = Field("", max_length=200)
    api_key: str = Field(min_length=1, max_length=500)


class ModelBody(BaseModel):
    provider_id: int
    model: str = Field(min_length=1, max_length=120)


class ModelPatch(BaseModel):
    enabled: bool | None = None
    is_default: bool | None = None


@router.get("/llm")
async def llm_state():
    async with Session() as s:
        ps = (await s.scalars(select(LLMProvider).order_by(LLMProvider.id))).all()
        ms = (await s.scalars(select(LLMModel).order_by(LLMModel.id))).all()
        cfg = await get_setting(s, "llm")
    return {"catalog": CATALOG, "providers": [p.dict() for p in ps], "models": [m.dict() for m in ms], "settings": cfg}


@router.post("/llm/providers")
async def add_provider(b: ProviderBody):
    if b.kind == "compatible" and not b.base_url:
        bad("Enter the provider's base URL")
    try:
        adapter(b.kind, b.api_key, b.base_url)
    except LLMError as e:
        bad(str(e))
    async with Session() as s:
        p = LLMProvider(kind=b.kind, name=b.name.strip() or next(c["name"] for c in CATALOG if c["kind"] == b.kind),
                        base_url=b.base_url.strip(), key_enc=encrypt(b.api_key.strip()))
        s.add(p)
        await s.commit()
    await audit.record("llm", f"Provider {p.name} added")
    return p.dict()


@router.get("/llm/providers/{pid}/models")
async def provider_models(pid: int):
    """Ask the provider which models this key can use. Doubles as the connection test."""
    async with Session() as s:
        p = await s.get(LLMProvider, pid) or bad("Unknown provider", 404)
        ad = adapter(p.kind, decrypt(p.key_enc), p.base_url)
        try:
            ids = sorted(await ad.models())
            p.status, p.status_detail = "CONNECTED", f"{len(ids)} models available"
        except LLMError as e:
            ids, p.status, p.status_detail = [], "FAILED", str(e)
        finally:
            await ad.close()
        p.tested_at = utcnow()
        await s.commit()
        return {"models": ids, "provider": p.dict()}


@router.delete("/llm/providers/{pid}")
async def drop_provider(pid: int):
    async with Session() as s:
        p = await s.get(LLMProvider, pid) or bad("Unknown provider", 404)
        for m in await s.scalars(select(LLMModel).where(LLMModel.provider_id == pid)):
            await s.delete(m)
        await s.delete(p)
        await s.commit()
    await audit.record("llm", f"Provider {p.name} and its key deleted", "warn")
    return {"ok": True}


@router.post("/llm/models")
async def add_model(b: ModelBody):
    async with Session() as s:
        await s.get(LLMProvider, b.provider_id) or bad("Unknown provider", 404)
        first = not await s.scalar(select(LLMModel.id).limit(1))
        m = LLMModel(provider_id=b.provider_id, model=b.model.strip(), is_default=first)
        s.add(m)
        await s.commit()
    return m.dict()


@router.patch("/llm/models/{mid}")
async def patch_model(mid: int, b: ModelPatch):
    async with Session() as s:
        m = await s.get(LLMModel, mid) or bad("Unknown model", 404)
        if b.enabled is not None:
            m.enabled = b.enabled
        if b.is_default:
            for x in await s.scalars(select(LLMModel)):
                x.is_default = x.id == mid
        await s.commit()
    return m.dict()


@router.delete("/llm/models/{mid}")
async def drop_model(mid: int):
    async with Session() as s:
        m = await s.get(LLMModel, mid) or bad("Unknown model", 404)
        await s.delete(m)
        await s.commit()
    return {"ok": True}


@router.post("/llm/models/{mid}/test")
async def test_model(mid: int):
    async with Session() as s:
        m = await s.get(LLMModel, mid) or bad("Unknown model", 404)
        p = await s.get(LLMProvider, m.provider_id)
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
        ad, t0 = adapter(p.kind, decrypt(p.key_enc), p.base_url), time.time()
        try:
            await ad.complete(m.model, "Reply in JSON.", 'Return {"ok": true} as JSON.', schema)
            m.status, m.status_detail = "CONNECTED", f"Answered in {time.time() - t0:.1f} s"
        except LLMError as e:
            m.status, m.status_detail = "FAILED", str(e)
        finally:
            await ad.close()
        m.tested_at = utcnow()
        await s.commit()
    return m.dict()


class LLMSettings(BaseModel):
    auto_minutes: int = Field(0, ge=0, le=240)
    auto_mode: Literal["single", "multi", "consensus"] = "consensus"


@router.put("/llm/settings")
async def llm_settings(b: LLMSettings):
    async with Session() as s:
        await put_setting(s, "llm", b.model_dump())
        await s.commit()
    await audit.record("llm", f"Scheduled analysis: {'every %d min' % b.auto_minutes if b.auto_minutes else 'off'}")
    return {"ok": True}


async def start_analysis(mode: str, model_id: int | None) -> dict:
    if not market.spot or not market.candles or market.expiry not in market.chains:
        bad("There is no market data to analyse yet", 409)
    async with Session() as s:
        ms = (await s.scalars(select(LLMModel).where(LLMModel.enabled).order_by(LLMModel.id))).all()
        if not ms:
            bad("Add and enable a model on the LLM Management page first", 409)
        primary = next((m for m in ms if m.is_default), ms[0])
        ids = [model_id or primary.id] if mode == "single" else [m.id for m in ms]
        if model_id and mode == "single" and model_id not in [m.id for m in ms]:
            bad("That model is off")
        snap = await llm.build_snapshot(market, {n: w.data for n, w in workspaces.items()})
        a = Analysis(kind=market.kind, mode=mode, model_ids=ids, primary_id=primary.id if mode == "consensus" else None, snapshot=snap)
        s.add(a)
        await s.commit()
    try:
        await llm.enqueue(a.id)
    except Exception:
        async with Session() as s:
            row = await s.get(Analysis, a.id)
            row.status, row.error = "FAILED", "The job queue is not reachable"
            await s.commit()
        bad("The job queue is not reachable, so the analysis did not start", 503)
    await bus.publish("llm", {"id": a.id, "status": "QUEUED"})
    return a.dict("snapshot")


class Analyse(BaseModel):
    mode: Literal["single", "multi", "consensus"]
    model_id: int | None = None


@router.post("/llm/analyse")
async def analyse(b: Analyse):
    return await start_analysis(b.mode, b.model_id)


@router.get("/llm/analyses")
async def analyses(limit: int = 30):
    async with Session() as s:
        return [a.dict("snapshot") for a in await recent(s, Analysis, min(limit, 100))]


@router.get("/llm/analyses/{aid}")
async def one_analysis(aid: int):
    async with Session() as s:
        a = await s.get(Analysis, aid) or bad("Not found", 404)
    return a.dict()


# ---- strategies ----------------------------------------------------------------------------------------------
class StrategyBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field("", max_length=2000)
    config: Config


@router.get("/strategies")
async def list_strategies():
    async with Session() as s:
        rows = (await s.scalars(select(Strategy).where(~Strategy.deleted).order_by(Strategy.id))).all()
        perf = {g["name"]: g for g in (await reports.performance(s, market.kind))["by_source"]}
    return {"features": analytics.FEATURES, "text_features": sorted(analytics.TEXT_FEATURES),
            "strategies": [{**r.dict(), "state": runner.state.get(r.id) if r.enabled else None, "perf": perf.get(r.name)} for r in rows]}


async def _name_free(s, name: str, sid: int | None = None):
    q = select(Strategy.id).where(Strategy.name == name, ~Strategy.deleted)
    if await s.scalar(q.where(Strategy.id != sid) if sid else q):
        bad("Another strategy has that name")


@router.post("/strategies")
async def add_strategy(b: StrategyBody):
    async with Session() as s:
        await _name_free(s, b.name)
        row = Strategy(name=b.name, description=b.description, config=b.config.model_dump())
        s.add(row)
        await s.commit()
    await audit.record("strategy", f"{b.name} created")
    return row.dict()


@router.put("/strategies/{sid}")
async def save_strategy(sid: int, b: StrategyBody):
    async with Session() as s:
        row = await s.get(Strategy, sid) or bad("Unknown strategy", 404)
        await _name_free(s, b.name, sid)
        before = row.config
        row.name, row.description, row.config = b.name, b.description, b.config.model_dump()
        await s.commit()
    await audit.record("strategy", f"{b.name} saved", before=before, after=row.config)
    return row.dict()


@router.post("/strategies/{sid}/toggle")
async def toggle(sid: int):
    async with Session() as s:
        row = await s.get(Strategy, sid) or bad("Unknown strategy", 404)
        if not row.enabled and not (row.config["entry_call"] or row.config["entry_put"]):
            bad("Add at least one entry condition first")
        row.enabled = not row.enabled
        await s.commit()
    runner.seen.pop(sid, None)
    runner.state.pop(sid, None)
    await audit.record("strategy", f"{row.name} turned {'on' if row.enabled else 'off'}")
    return row.dict()


@router.post("/strategies/{sid}/duplicate")
async def duplicate(sid: int):
    async with Session() as s:
        row = await s.get(Strategy, sid) or bad("Unknown strategy", 404)
        names = set((await s.scalars(select(Strategy.name).where(~Strategy.deleted))).all())
        name = next(n for i in range(1, 1000) if (n := f"{row.name[:68]} copy{'' if i == 1 else f' {i}'}") not in names)
        new = Strategy(name=name, description=row.description, config=row.config)
        s.add(new)
        await s.commit()
    return new.dict()


@router.delete("/strategies/{sid}")
async def drop_strategy(sid: int):
    async with Session() as s:
        row = await s.get(Strategy, sid) or bad("Unknown strategy", 404)
        if await s.scalar(select(Position.id).where(Position.strategy_id == sid, Position.status == "OPEN")):
            bad("This strategy has an open trade. Close it first")
        row.deleted, row.enabled = True, False          # kept so old trades still name it
        await s.commit()
    await audit.record("strategy", f"{row.name} deleted", "warn")
    return {"ok": True}


# ---- risk, costs, account ------------------------------------------------------------------------------------
class RiskBody(BaseModel):
    max_daily_loss: float = Field(gt=0)
    max_loss_per_trade: float = Field(gt=0)
    max_open_positions: int = Field(ge=1, le=100)
    max_exposure_pct: float = Field(gt=0, le=100)
    max_daily_trades: int = Field(ge=1, le=1000)
    max_consecutive_losses: int = Field(ge=1, le=100)
    square_off_on_halt: bool
    square_off_time: str = Field(pattern=r"^(09|1[0-5]):[0-5]\d$")
    square_off_enabled: bool


class CostBody(BaseModel):
    brokerage_per_order: float = Field(ge=0, le=1000)
    stt_sell_pct: float = Field(ge=0, le=5)
    stt_exercise_pct: float = Field(ge=0, le=5)
    exchange_pct: float = Field(ge=0, le=5)
    sebi_pct: float = Field(ge=0, le=5)
    stamp_buy_pct: float = Field(ge=0, le=5)
    gst_pct: float = Field(ge=0, le=100)
    slippage_pct: float = Field(ge=0, le=10)


@router.get("/settings")
async def settings():
    async with Session() as s:
        return {k: await get_setting(s, k) for k in ("risk", "costs", "account", "halt", "market")}


async def _put(key: str, value: dict):
    async with Session() as s:
        before = await get_setting(s, key)
        await put_setting(s, key, value)
        await s.commit()
    await audit.record("settings", f"{key.title()} settings saved", "warn",
                       changed={k: [before.get(k), v] for k, v in value.items() if before.get(k) != v})
    return {"ok": True}


@router.put("/settings/risk")
async def put_risk(b: RiskBody):
    return await _put("risk", b.model_dump())


@router.put("/settings/costs")
async def put_costs(b: CostBody):
    return await _put("costs", b.model_dump())


class Reset(BaseModel):
    kind: Literal["SIM", "MARKET"]
    capital: float = Field(ge=1000, le=1e9)
    confirm: bool


@router.post("/account/reset")
async def reset_account(b: Reset):
    """Start a new paper account. Earlier trades stay in the database under their old account number."""
    if not b.confirm:
        bad("Confirmation is required")
    async with engine.lock, Session() as s:
        if await engine.open_positions(s, b.kind):
            bad("Close all open positions first")
        a = await get_setting(s, "account")
        a = {**a, b.kind: {"capital": b.capital, "epoch": a[b.kind]["epoch"] + 1}}
        await put_setting(s, "account", a)
        await s.commit()
    await audit.record("settings", f"New {'simulated-data' if b.kind == 'SIM' else 'market-data'} paper account with ₹{b.capital:,.0f}", "warn")
    return {"ok": True}


# ---- records -------------------------------------------------------------------------------------------------
@router.get("/logs/{what}")
async def logs(what: Literal["orders", "webhooks", "signals", "audit"], limit: int = 100, slot: str | None = None):
    model = {"orders": Order, "webhooks": WebhookLog, "signals": Signal, "audit": Audit}[what]
    where = [WebhookLog.slot == slot] if what == "webhooks" and slot else []
    async with Session() as s:
        return [r.dict("intent") for r in await recent(s, model, min(limit, 500), *where)]


@router.get("/trades")
async def trades(kind: Literal["SIM", "MARKET"] | None = None, day: str | None = None, limit: int = 200):
    async with Session() as s:
        k = kind or market.kind
        ep = (await get_setting(s, "account"))[k]["epoch"]
        where = [Position.kind == k, Position.epoch == ep] + ([Position.day == day] if day else [])
        return [p.dict() for p in await recent(s, Position, min(limit, 1000), *where)]


@router.get("/trades/{pid}")
async def trade(pid: int):
    async with Session() as s:
        p = await s.get(Position, pid) or bad("Not found", 404)
        fills = (await s.scalars(select(Fill).where(Fill.position_id == pid).order_by(Fill.id))).all()
        oids = [f.order_id for f in fills]
        orders = (await s.scalars(select(Order).where(Order.id.in_(oids)).order_by(Order.id))).all()
        sig = await s.scalar(select(Signal).where(Signal.order_id.in_(oids)).order_by(Signal.id).limit(1))
    return {"trade": p.dict(), "fills": [f.dict() for f in fills], "orders": [o.dict("intent") for o in orders],
            "signal": sig.dict() if sig else None}


@router.get("/performance")
async def performance(kind: Literal["SIM", "MARKET"] | None = None):
    async with Session() as s:
        return await reports.performance(s, kind or market.kind)


class Note(BaseModel):
    text: str = Field("", max_length=20000)


@router.get("/journal/{day}")
async def get_note(day: str):
    async with Session() as s:
        n = await s.get(JournalNote, day)
    return {"day": day, "text": n.text if n else ""}


@router.put("/journal/{day}")
async def put_note(day: str, b: Note):
    try:
        clock.date.fromisoformat(day)
    except ValueError:
        bad("Use a date like 2027-01-05")
    async with Session() as s:
        n = await s.get(JournalNote, day)
        if n:
            n.text = b.text
        else:
            s.add(JournalNote(day=day, text=b.text))
        await s.commit()
    return {"ok": True}


# ---- workspaces ----------------------------------------------------------------------------------------------
@router.get("/workspaces")
async def workspace_view():
    async with Session() as s:
        acct, out = await engine.account(s), []
        for n, w in workspaces.items():
            c = await s.get(BrokerConn, n)
            paper = await recent(s, Position, 50, Position.workspace == n, Position.kind == market.kind, Position.epoch == acct["epoch"])
            orders = await recent(s, Order, 50, Order.workspace == n, Order.kind == market.kind, Order.epoch == acct["epoch"])
            out.append({**w.public(), "label": c.label if c else None, "broker": c.broker if c else None,
                        "share_with_llm": bool(c and c.share_with_llm), "paper": acct["workspaces"][n],
                        "paper_positions": [p.dict() for p in paper], "paper_orders": [o.dict("intent") for o in orders]})

    def exposure(w):
        a = w["account"]
        if not a or a["positions"] is None:
            return None
        px = [(abs(p["qty"]), p["ltp"] or p["avg"]) for p in a["positions"] if p["qty"]]
        return round(sum(q * p for q, p in px), 2) if all(p for _, p in px) else None
    cmp = {"available_margin": [((w["account"] or {}).get("funds") or {}).get("margin") for w in out],
           "exposure": [exposure(w) for w in out], "realized": [(w["account"] or {}).get("realized") for w in out],
           "unrealized": [(w["account"] or {}).get("unrealized") for w in out],
           "open_positions": [len([p for p in w["account"]["positions"] or [] if p["qty"]]) if w["account"] else None for w in out],
           "paper_used": [w["paper"]["used"] for w in out], "paper_unrealized": [w["paper"]["unrealized"] for w in out],
           "paper_realized": [w["paper"]["realized"] for w in out], "paper_open": [w["paper"]["open"] for w in out]}
    return {"workspaces": out, "comparison": cmp, "kind": market.kind}
