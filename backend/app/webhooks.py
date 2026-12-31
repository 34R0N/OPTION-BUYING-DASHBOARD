"""The seven execution buttons, their inbound trigger URLs and their optional outbound notification.

A press always runs through the paper engine first. The outbound call is a labelled notification sent afterwards; it is
off until the user turns it on, and its failure never affects the paper trade.
"""
import asyncio, secrets, time
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select, update

from . import audit, bus, clock
from .db import Button, Session, WebhookLog, utcnow
from .engine import Intent, engine
from .market import market
from .security import decrypt, encrypt, redact

BASE = {"workspace": 1, "lots": 1, "order_type": "MARKET", "limit_offset": 0, "strike_offset": 0, "expiry_index": 0,
        "sl": {"type": "pct", "value": 15}, "target": {"type": "pct", "value": 30}, "trail": {"type": "none", "value": 0}}
SLOTS = [("CALL_ITM", "CALL ITM", "CE", -1), ("CALL_ATM", "CALL ATM", "CE", 0), ("CALL_OTM", "CALL OTM", "CE", 1),
         ("PUT_ITM", "PUT ITM", "PE", -1), ("PUT_ATM", "PUT ATM", "PE", 0), ("PUT_OTM", "PUT OTM", "PE", 1),
         ("EXIT_ALL", "SQUARE OFF ALL", None, 0)]
# The first release had five buttons. Old slot: (new slot, old default name, old default params that differ from BASE).
RENAMED = {"BUY_CALL_1": ("CALL_ATM", "BUY CALL 1", {}), "BUY_PUT_1": ("PUT_ATM", "BUY PUT 1", {}),
           "BUY_CALL_2": ("CALL_OTM", "BUY CALL 2", {"workspace": 2, "strike_offset": 1}),
           "BUY_PUT_2": ("PUT_OTM", "BUY PUT 2", {"workspace": 2, "strike_offset": 1})}
COOLDOWN = 2.0
_last: dict[str, float] = {}
_tasks: set = set()


def fit_strike(slot: str, offset: int) -> int:
    """Keep the strike true to the button's label: ITM is at least one strike in, ATM is exact, OTM at least one out."""
    return min(offset, -1) if slot.endswith("_ITM") else max(offset, 1) if slot.endswith("_OTM") else 0


async def seed(s) -> None:
    """Create missing buttons, and move the first release's five over with their URLs, triggers, settings and history."""
    rows = {b.slot: b for b in await s.scalars(select(Button))}
    for old, (new, old_name, over) in RENAMED.items():
        b = rows.pop(old, None)
        if not b or new in rows:
            continue
        opt = b.params["opt"]
        untouched = b.params == {**BASE, "opt": opt, **over}
        b.slot, b.name = new, new.replace("_", " ") if b.name == old_name else b.name
        b.params = {**b.params, "workspace": 1 if untouched else b.params["workspace"],
                    "strike_offset": fit_strike(new, b.params["strike_offset"])}
        await s.execute(update(WebhookLog).where(WebhookLog.slot == old).values(slot=new))
        rows[new] = b
    for i, (slot, name, opt, offset) in enumerate(SLOTS):
        b = rows.get(slot)
        if not b:
            s.add(Button(slot=slot, pos=i, name=name, token_enc=encrypt(secrets.token_urlsafe(24)),
                         params={} if opt is None else {**BASE, "opt": opt, "strike_offset": offset}))
        else:
            b.pos = i
            if slot == "EXIT_ALL" and b.name == "EXIT ALL":
                b.name = name


def hint(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.hostname}{':' + str(p.port) if p.port else ''}/…" if p.path.strip("/") or p.query else f"{p.scheme}://{p.netloc}"


def valid_url(url: str) -> str:
    p = urlsplit(url.strip())
    if p.scheme not in ("http", "https") or not p.hostname or p.username:
        raise ValueError("Enter a full http:// or https:// address")
    return url.strip()


async def _log(slot, direction, status, message="", **kw) -> None:
    async with Session() as s:
        row = WebhookLog(slot=slot, direction=direction, status=status, message=message[:1000], **kw)
        s.add(row)
        await s.commit()
    await bus.publish("webhooks", row.dict())


async def fire(slot: str, direction: str, idem: str | None = None) -> dict:
    async with Session() as s:
        b = await s.get(Button, slot)
    if not b:
        return {"ok": False, "message": "Unknown button"}
    if not b.enabled:
        await _log(slot, direction, "REJECTED", "The button is off")
        return {"ok": False, "message": f"{b.name} is off"}
    now = time.monotonic()
    if slot != "EXIT_ALL" and not idem and now - _last.get(slot, -99) < COOLDOWN:
        await _log(slot, direction, "DUPLICATE", "Repeated within 2 seconds, ignored")
        return {"ok": False, "message": "Ignored: repeated within 2 seconds"}
    _last[slot] = now
    t0 = time.perf_counter()
    if slot == "EXIT_ALL":
        r = await engine.exit_all()
        ok, msg, order, body = not r["failed"], r["message"], None, {"closed": r["closed"], "failed": r["failed"]}
    else:
        order = await engine.submit(Intent(**b.params, source="webhook" if direction == "IN" else "button", source_name=b.name,
                                           idem_key=f"{slot}:{idem}"[:80] if idem else None))
        if order.get("duplicate"):
            await _log(slot, direction, "DUPLICATE", "Already received", order_id=order["id"])
            return {"ok": True, "message": "Already received", "order": order}
        ok = order["status"] != "REJECTED"
        msg = (f"{order['symbol']} x{order['qty']} filled at {order['fill_price']:.2f}" if order["status"] == "FILLED"
               else order["reason"])
        body = {k: order[k] for k in ("id", "side", "symbol", "expiry", "strike", "opt", "qty", "status", "reason", "fill_price")}
    ms = int((time.perf_counter() - t0) * 1000)
    async with Session() as s:
        b = await s.get(Button, slot)
        b.last_at, b.last_response = utcnow(), msg
        await s.commit()
    await _log(slot, direction, "OK" if ok else "REJECTED", msg, order_id=order["id"] if order else None, latency_ms=ms)
    if ok and b.deliver and b.url_enc:
        t = asyncio.create_task(deliver(slot, decrypt(b.url_enc), {
            "event": "EXIT_ALL" if slot == "EXIT_ALL" else "ORDER", "mode": "PAPER", "button": slot, "name": b.name,
            "data_label": market.status()["label"], "ts": clock.iso(), "result": body}))
        _tasks.add(t)
        t.add_done_callback(_tasks.discard)
    await bus.publish("buttons", None)
    return {"ok": ok, "message": msg, "order": order}


async def deliver(slot: str, url: str, payload: dict) -> None:
    t0, code = time.perf_counter(), None
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=False) as c:
            r = await c.post(url, json=payload, headers={"X-Trading-Mode": "PAPER"})
        code, msg = r.status_code, redact(r.text[:300], url)
        st = "OK" if r.is_success else "FAILED"
    except httpx.HTTPError as e:
        st, msg = "FAILED", f"Not delivered: {type(e).__name__}"
    await _log(slot, "OUT", st, msg, http_status=code, latency_ms=int((time.perf_counter() - t0) * 1000), payload=payload)
    await _status(slot, "CONNECTED" if st == "OK" else "FAILED")


async def _status(slot, st):
    async with Session() as s:
        (await s.get(Button, slot)).hook_status = st
        await s.commit()
    await bus.publish("buttons", None)


async def test(slot: str) -> dict:
    """HEAD request only. A POST could make a bridge at the other end place an order."""
    async with Session() as s:
        b = await s.get(Button, slot)
    if not b or not b.url_enc:
        return {"ok": False, "message": "No webhook URL is set"}
    t0, code = time.perf_counter(), None
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=False) as c:
            code = (await c.head(decrypt(b.url_enc))).status_code
        ok, msg = code < 500, f"Reachable, answered HTTP {code}" if code < 500 else f"The server answered HTTP {code}"
    except httpx.HTTPError as e:
        ok, msg = False, f"Not reachable: {type(e).__name__}"
    await _log(slot, "OUT", "TEST OK" if ok else "FAILED", msg, http_status=code, latency_ms=int((time.perf_counter() - t0) * 1000))
    await _status(slot, "CONNECTED" if ok else "FAILED")
    await audit.record("webhook", f"{b.name} webhook test: {msg}")
    return {"ok": ok, "message": msg}
