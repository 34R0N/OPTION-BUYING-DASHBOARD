import asyncio, logging, mimetypes, time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import accounts, api, audit, bus, clock, config, db, strategies, webhooks
from .engine import engine
from .market import market
from .security import valid_session

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
for noisy in ("httpx", "httpx2", "anthropic", "websockets", "uvicorn.access"):      # their lines can hold URLs with tokens
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("main")
mimetypes.add_type("text/javascript", ".js")      # some Windows PCs list .js as plain text, which browsers refuse to run
mimetypes.add_type("text/css", ".css")


async def ticker():
    """Push one full frame a second to every open window."""
    while True:
        t0 = time.monotonic()
        try:
            if bus._subs:
                await bus.publish("frame", await api.frame(), shared=False)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("frame failed")
        await asyncio.sleep(max(0.2, 1 - (time.monotonic() - t0)))


async def note_sim_price(s):
    if market.kind == "SIM" and market.spot:
        await db.put_setting(s, "sim", {"spot": market.spot["ltp"]})
        await s.commit()


async def housekeeping():
    """Scheduled LLM runs, and a note of the simulator's price so a restart continues from it."""
    last = time.monotonic()
    while True:
        await asyncio.sleep(15)
        try:
            async with db.Session() as s:
                await note_sim_price(s)
                c = await db.get_setting(s, "llm")
            if c["auto_minutes"] and time.monotonic() - last >= c["auto_minutes"] * 60 and not market.tradable():
                last = time.monotonic()
                await api.start_analysis(c["auto_mode"], None)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("scheduled analysis skipped: %s", getattr(e, "detail", e))


@asynccontextmanager
async def lifespan(app):
    await db.init()
    async with db.Session() as s:
        await webhooks.seed(s)
        await strategies.seed(s)
        m = await db.get_setting(s, "market")
        for p in await engine.open_positions(s):
            market.pinned.add(p.expiry)
        await s.commit()
    market.on_update, market.expiry = engine.on_market, m["expiry"]
    market.source_key = m["source"]
    for w in accounts.workspaces.values():
        await w.load()
    await accounts.select_source(m["source"])
    tasks = [asyncio.create_task(t()) for t in (ticker, strategies.runner.loop, bus.listen, housekeeping)]
    await audit.record("system", "Started in PAPER mode", source=m["source"])
    yield
    for t in tasks:
        t.cancel()
    async with db.Session() as s:
        await note_sim_price(s)
    await market.stop()


app = FastAPI(title="NIFTY Paper Terminal", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
OPEN = ("/api/auth/", "/api/hooks/", "/api/oauth/callback", "/api/health")


def same_origin(headers) -> bool:
    o = headers.get("origin")
    return not o or urlsplit(o).netloc == headers.get("host")


@app.middleware("http")
async def guard(req: Request, call_next):
    path = req.url.path
    if path.startswith("/api/"):
        if req.method not in ("GET", "HEAD") and not path.startswith("/api/hooks/") and not same_origin(req.headers):
            return JSONResponse({"detail": "Request came from another site"}, 403)
        if not path.startswith(OPEN) and not valid_session(req.cookies.get("nt"), await api.password_hash()):
            return JSONResponse({"detail": "Sign in first"}, 401)
    r = await call_next(req)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "no-referrer"
    if path.startswith("/api/"):
        r.headers["Cache-Control"] = "no-store"
    return r


app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.ALLOWED_HOSTS)
app.include_router(api.router)


@app.websocket("/ws")
async def ws(sock: WebSocket):
    if not same_origin(sock.headers) or not valid_session(sock.cookies.get("nt"), await api.password_hash()):
        await sock.close(4401)
        return
    await sock.accept()
    q = bus.subscribe()

    async def drain():
        while True:
            await sock.receive_text()
    reader = asyncio.create_task(drain())
    try:
        while not reader.done():
            get = asyncio.create_task(q.get())
            done, _ = await asyncio.wait({get, reader}, return_when=asyncio.FIRST_COMPLETED)
            if get in done:
                await sock.send_json(get.result())
            else:
                get.cancel()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.unsubscribe(q)
        reader.cancel()
        await asyncio.gather(reader, return_exceptions=True)


if config.STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=config.STATIC_DIR, html=True), name="ui")
