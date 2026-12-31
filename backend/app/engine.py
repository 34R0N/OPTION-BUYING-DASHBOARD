"""Central risk and paper execution engine.

Every entry from every source goes through submit(). There is no other way to open a position, and nothing in this
file or the broker adapters can reach a real order endpoint. Exits are never blocked by risk rules.
"""
import asyncio, logging, math
from datetime import datetime, time as dtime

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from typing import Literal

from . import audit, bus, charges, clock
from .db import Fill, Order, Position, Session, Strategy, get_setting, put_setting, utcnow
from .market import market

log = logging.getLogger("engine")
QUOTE_MAX_AGE = 15


class Rule(BaseModel):
    type: Literal["none", "pct", "points"] = "none"
    value: float = Field(0, ge=0, le=10000)

    def points(self, entry: float) -> float | None:
        if self.type == "none" or self.value <= 0:
            return None
        return entry * self.value / 100 if self.type == "pct" else self.value


class Intent(BaseModel):
    opt: Literal["CE", "PE"]
    workspace: Literal[1, 2] = 1
    lots: int = Field(1, ge=1, le=200)
    order_type: Literal["MARKET", "LIMIT"] = "MARKET"
    limit_price: float | None = Field(None, gt=0)
    limit_offset: float = Field(0, ge=0, le=500)        # points below the ask, when no limit price is given
    strike: float | None = None
    strike_offset: int = Field(0, ge=-15, le=15)        # +1 is one strike out of the money, -1 one in
    expiry: str | None = None
    expiry_index: int = Field(0, ge=0, le=7)
    sl: Rule = Rule(type="pct", value=15)
    target: Rule = Rule(type="pct", value=30)
    trail: Rule = Rule()
    source: Literal["button", "webhook", "strategy", "manual"] = "manual"
    source_name: str = "Manual ticket"
    strategy_id: int | None = None
    idem_key: str | None = Field(None, max_length=80)


class Rejected(Exception):
    pass


def tick(p: float) -> float:
    return round(max(0.05, round(p / 0.05) * 0.05), 2)


class Engine:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.last_account: dict = {}
        self._halting = False

    # ---- account -----------------------------------------------------------------------------------------
    async def account(self, s, kind: str | None = None) -> dict:
        kind = kind or market.kind
        cfg = (await get_setting(s, "account"))[kind]
        ep, today = cfg["epoch"], clock.today()
        mine = (Fill.kind == kind, Fill.epoch == ep)
        total = await s.scalar(select(func.coalesce(func.sum(Fill.net), 0)).where(*mine))
        day = await s.scalar(select(func.coalesce(func.sum(Fill.net), 0)).where(*mine, Fill.day == today))
        costs = await s.scalar(select(func.coalesce(func.sum(Fill.charges), 0)).where(*mine))
        ws_real = dict((await s.execute(select(Fill.workspace, func.sum(Fill.net)).where(*mine).group_by(Fill.workspace))).all())
        opens = await self.open_positions(s, kind)
        used = sum(p.qty * p.avg_entry for p in opens)
        unreal = sum(p.qty * (p.ltp - p.avg_entry) for p in opens)
        bal = cfg["capital"] + float(total)
        n_today = await s.scalar(select(func.count()).select_from(Position).where(
            Position.kind == kind, Position.epoch == ep, Position.day == today))
        r = charges.r2
        return {"kind": kind, "epoch": ep, "capital": cfg["capital"], "balance": r(bal), "available": r(bal - used),
                "used": r(used), "equity": r(bal + unreal), "realized": r(float(total)), "unrealized": r(unreal),
                "day_pnl": r(float(day) + unreal), "total_pnl": r(float(total) + unreal), "charges": r(float(costs)),
                "open": len(opens), "trades_today": n_today, "loss_streak": await self._streak(s, kind, ep),
                "workspaces": {w: {"realized": r(float(ws_real.get(w, 0) or 0)),
                                   "unrealized": r(sum(p.qty * (p.ltp - p.avg_entry) for p in opens if p.workspace == w)),
                                   "used": r(sum(p.qty * p.avg_entry for p in opens if p.workspace == w)),
                                   "open": sum(p.workspace == w for p in opens)} for w in (1, 2)}}

    async def open_positions(self, s, kind=None):
        q = select(Position).where(Position.status == "OPEN").order_by(Position.id)
        return (await s.scalars(q.where(Position.kind == kind) if kind else q)).all()

    async def _streak(self, s, kind, ep, strategy_id=None) -> int:
        q = select(Position.net).where(Position.kind == kind, Position.epoch == ep, Position.status == "CLOSED",
                                       Position.closed_day == clock.today()).order_by(Position.closed_at.desc())
        n = 0
        for net in await s.scalars(q.where(Position.strategy_id == strategy_id) if strategy_id else q):
            if net >= 0:
                break
            n += 1
        return n

    async def halt_state(self, s) -> dict:
        h = await get_setting(s, "halt")
        if h["active"] and not h["sticky"] and h["day"] != clock.today():
            h = {"active": False, "reason": "", "at": None, "day": None, "sticky": False}
            await put_setting(s, "halt", h)
        return h

    # ---- entry -------------------------------------------------------------------------------------------
    async def submit(self, it: Intent) -> dict:
        """Validate, risk-check and fill or queue one BUY. Always leaves an order row, also when it refuses."""
        async with self.lock, Session() as s:
            if it.idem_key:
                old = await s.scalar(select(Order).where(Order.idem_key == it.idem_key))
                if old:
                    return {**old.dict("intent"), "duplicate": True}
            acct_cfg = (await get_setting(s, "account"))[market.kind]
            o = Order(kind=market.kind, epoch=acct_cfg["epoch"], workspace=it.workspace, side="BUY", order_type=it.order_type,
                      opt=it.opt, status="REJECTED", source=it.source, source_name=it.source_name[:120],
                      strategy_id=it.strategy_id, intent=it.model_dump(), idem_key=it.idem_key)
            s.add(o)
            try:
                q, age = self._resolve(it, o)
                ref = q["ask"] or q["ltp"]
                if it.order_type == "LIMIT":
                    o.limit_price = tick(it.limit_price or ref - it.limit_offset)
                price = min(ref, o.limit_price) if o.limit_price else ref
                await self._risk(s, it, o, price)
                o.ref_price = ref
                if o.limit_price and ref > o.limit_price:
                    o.status, o.reason = "PENDING", "Waiting for the ask to reach the limit"
                else:
                    await self._fill_buy(s, o, it, q)
            except Rejected as e:
                o.reason = str(e)
            await s.commit()
            out = o.dict("intent")
        await audit.record("order", f"{out['source_name']}: BUY {out['symbol'] or out['opt']} x{out['qty']} {out['status']}"
                           + (f", {out['reason']}" if out["reason"] else ""),
                           "warn" if out["status"] == "REJECTED" else "info", order_id=out["id"])
        await bus.publish("orders", out)
        return out

    def _resolve(self, it: Intent, o: Order):
        why = market.tradable()
        if why:
            raise Rejected(why)
        lot = market.lot
        if not lot:
            raise Rejected("The lot size is not known yet from the data source")
        exp = it.expiry or (market.expiries[it.expiry_index] if len(market.expiries) > it.expiry_index else None)
        chain = market.chains.get(exp)
        if not chain:
            if exp in market.expiries:
                market.pinned.add(exp)          # fetched on the next cycle
            raise Rejected(f"No option chain loaded for expiry {exp}. Try again in a few seconds")
        strikes = [r["strike"] for r in chain["rows"]]
        strike = it.strike
        if strike is None:
            i = min(range(len(strikes)), key=lambda n: abs(strikes[n] - market.spot["ltp"]))
            i += it.strike_offset if it.opt == "CE" else -it.strike_offset
            if not 0 <= i < len(strikes):
                raise Rejected("That strike is outside the loaded option chain")
            strike = strikes[i]
        o.expiry, o.strike, o.qty = exp, strike, it.lots * lot
        o.symbol = f"NIFTY {datetime.fromisoformat(exp):%d %b %y} {strike:g} {it.opt}".upper()
        q, age = market.quote(exp, strike, it.opt)
        if not q or not q["ltp"]:
            raise Rejected("No price for that strike")
        if age > QUOTE_MAX_AGE:
            raise Rejected(f"The option price is {int(age)} seconds old")
        return q, age

    async def _risk(self, s, it: Intent, o: Order, price: float) -> None:
        r, costs, a = await get_setting(s, "risk"), await get_setting(s, "costs"), await self.account(s)
        h = await self.halt_state(s)
        if h["active"]:
            raise Rejected(f"Trading is stopped: {h['reason']}")
        if a["day_pnl"] <= -r["max_daily_loss"]:
            raise Rejected("The daily loss limit is reached")
        if a["loss_streak"] >= r["max_consecutive_losses"]:
            raise Rejected(f"{a['loss_streak']} losses in a row today, the limit is {r['max_consecutive_losses']}")
        pend = (await s.scalars(select(Order).where(Order.status == "PENDING", Order.kind == o.kind, Order.id != o.id))).all()
        if a["trades_today"] + len(pend) >= r["max_daily_trades"]:
            raise Rejected(f"The limit of {r['max_daily_trades']} trades a day is reached")
        if a["open"] + len(pend) >= r["max_open_positions"]:
            raise Rejected(f"The limit of {r['max_open_positions']} open positions is reached")
        if self._past_square_off(r) and market.kind == "MARKET":
            raise Rejected(f"No entries after the {r['square_off_time']} square-off")
        cost = price * o.qty
        fee = charges.compute("BUY", price, o.qty, costs)["total"]
        held = sum((p.limit_price or 0) * p.qty for p in pend)
        if cost + fee > a["available"] - held:
            raise Rejected(f"Needs ₹{cost + fee:,.0f}, but ₹{a['available'] - held:,.0f} is available")
        cap = a["equity"] * r["max_exposure_pct"] / 100
        if a["used"] + held + cost > cap:
            raise Rejected(f"Exposure would be ₹{a['used'] + held + cost:,.0f}, above the limit of ₹{cap:,.0f}")
        dist = it.sl.points(price)
        risk = min(dist, price) * o.qty if dist else cost
        risk += fee + charges.compute("SELL", max(price - (dist or price), 0), o.qty, costs)["total"]
        if risk > r["max_loss_per_trade"]:
            hint = "" if dist else " A trade without a stop loss risks the whole premium."
            raise Rejected(f"Risk is ₹{risk:,.0f} with charges, above the limit of ₹{r['max_loss_per_trade']:,.0f} a trade.{hint}")
        if it.strategy_id:
            await self._strategy_limits(s, it.strategy_id, a)

    async def _strategy_limits(self, s, sid: int, a: dict):
        st = await s.get(Strategy, sid)
        if not st or not st.enabled or st.deleted:
            raise Rejected("The strategy is off")
        c, today = st.config, clock.today()
        mine = (Position.strategy_id == sid, Position.kind == a["kind"], Position.epoch == a["epoch"])
        if await s.scalar(select(func.count()).select_from(Position).where(*mine, Position.day == today)) >= c["max_trades"]:
            raise Rejected(f"{st.name} has used its {c['max_trades']} trades for today")
        live = (await s.scalars(select(Position).where(*mine, Position.status == "OPEN"))).all()
        pend = await s.scalar(select(func.count()).select_from(Order).where(Order.strategy_id == sid, Order.status == "PENDING"))
        if live or pend:
            raise Rejected(f"{st.name} already has a trade open")
        net = await s.scalar(select(func.coalesce(func.sum(Fill.net), 0)).where(
            Fill.strategy_id == sid, Fill.kind == a["kind"], Fill.epoch == a["epoch"], Fill.day == today))
        if float(net) <= -c["max_daily_loss"]:
            raise Rejected(f"{st.name} has reached its daily loss limit")
        if await self._streak(s, a["kind"], a["epoch"], sid) >= c["max_consecutive_losses"]:
            raise Rejected(f"{st.name} has reached its limit of losses in a row")

    async def _slip(self, s, price: float, qty: int, depth: float | None) -> float:
        """Base slippage, plus impact when the order is larger than the best quoted quantity."""
        pct = (await get_setting(s, "costs"))["slippage_pct"]
        if depth and qty > depth:
            pct += 0.05 * math.sqrt(qty / depth - 1)
        return price * pct / 100

    async def _fill_buy(self, s, o: Order, it: Intent, q: dict) -> None:
        ref = q["ask"] or q["ltp"]
        px = tick(ref + await self._slip(s, ref, o.qty, q["ask_qty"]))
        if o.limit_price:
            px = min(px, o.limit_price)
        fee = charges.compute("BUY", px, o.qty, await get_setting(s, "costs"))
        sl, tg, tr = it.sl.points(px), it.target.points(px), it.trail.points(px)
        p = Position(kind=o.kind, epoch=o.epoch, data_source=market.source.name, workspace=o.workspace, source=o.source,
                     source_name=o.source_name, strategy_id=o.strategy_id, symbol=o.symbol, expiry=o.expiry, strike=o.strike,
                     opt=o.opt, lot_size=o.qty // it.lots, qty=o.qty, initial_qty=o.qty, avg_entry=px, peak=px, ltp=q["bid"] or q["ltp"],
                     sl=tick(px - sl) if sl and sl < px else None, target=tick(px + tg) if tg else None,
                     trail=round(tr, 2) if tr else None, gross=0, charges=fee["total"], net=-fee["total"], day=clock.today())
        s.add(p)
        await s.flush()
        o.status, o.reason, o.fill_price, o.ref_price, o.position_id = "FILLED", "", px, ref, p.id
        o.slippage, o.charges = round(px - ref, 2), fee["total"]
        await s.flush()
        s.add(Fill(day=clock.today(), kind=o.kind, epoch=o.epoch, workspace=o.workspace, strategy_id=o.strategy_id,
                   position_id=p.id, order_id=o.id, side="BUY", qty=o.qty, price=px, gross=0, charges=fee["total"],
                   net=-fee["total"], breakdown=fee))
        market.pinned.add(o.expiry)

    # ---- exit --------------------------------------------------------------------------------------------
    async def _sell(self, s, p: Position, qty: int, reason: str, ref: float, depth=None, slip=True, stale=False,
                    fee: dict | None = None, source="engine") -> Order:
        costs = await get_setting(s, "costs")
        px = tick(ref - await self._slip(s, ref, qty, depth)) if slip else round(ref, 2)
        fee = fee or charges.compute("SELL", px, qty, costs)
        gross = charges.r2((px - p.avg_entry) * qty)
        net = charges.r2(gross - fee["total"])
        sold = p.initial_qty - p.qty
        p.avg_exit = round(((p.avg_exit or 0) * sold + px * qty) / (sold + qty), 4)
        p.qty -= qty
        p.gross, p.charges, p.net = (charges.r2(a + b) for a, b in ((p.gross, gross), (p.charges, fee["total"]), (p.net, net)))
        p.stale_exit = p.stale_exit or stale
        if p.qty == 0:
            p.status, p.closed_at, p.closed_day, p.exit_reason = "CLOSED", utcnow(), clock.today(), reason
        o = Order(kind=p.kind, epoch=p.epoch, workspace=p.workspace, side="SELL", order_type="MARKET" if slip else "LIMIT",
                  symbol=p.symbol, expiry=p.expiry, strike=p.strike, opt=p.opt, qty=qty, status="FILLED",
                  reason=reason + (" (stale price)" if stale else ""), ref_price=ref, fill_price=px, slippage=round(ref - px, 2),
                  charges=fee["total"], source=p.source, source_name=p.source_name, strategy_id=p.strategy_id, position_id=p.id)
        s.add(o)
        await s.flush()
        s.add(Fill(day=clock.today(), kind=p.kind, epoch=p.epoch, workspace=p.workspace, strategy_id=p.strategy_id,
                   position_id=p.id, order_id=o.id, side="SELL", qty=qty, price=px, gross=gross, charges=fee["total"],
                   net=net, breakdown=fee))
        return o

    def _bid(self, p: Position):
        q, age = market.quote(p.expiry, p.strike, p.opt) if p.kind == market.kind else (None, float("inf"))
        px = (q["bid"] or q["ltp"]) if q else None
        return px, (q or {}).get("bid_qty"), age

    async def exit(self, pid: int, lots: int | None = None, reason: str = "Manual exit") -> dict:
        async with self.lock, Session() as s:
            p = await s.get(Position, pid)
            if not p or p.status != "OPEN":
                raise Rejected("That position is already closed")
            qty = p.qty if lots is None else lots * p.lot_size
            if not 0 < qty <= p.qty:
                raise Rejected(f"Only {p.qty // p.lot_size} lots are open")
            px, dep, age = self._bid(p)
            if not px or age > QUOTE_MAX_AGE:
                raise Rejected("No fresh price for this option. Emergency square-off can close it at the last known price")
            o = await self._sell(s, p, qty, reason, px, dep)
            await s.commit()
            out = o.dict("intent")
        await audit.record("order", f"SELL {out['symbol']} x{out['qty']} at {out['fill_price']}: {reason}", order_id=out["id"])
        await bus.publish("orders", out)
        return out

    async def modify(self, pid: int, sl: float | None, target: float | None, trail: float | None) -> dict:
        async with self.lock, Session() as s:
            p = await s.get(Position, pid)
            if not p or p.status != "OPEN":
                raise Rejected("That position is already closed")
            if sl and sl >= p.ltp:
                raise Rejected(f"The stop must be below the current premium of {p.ltp:.2f}")
            if target and target <= p.ltp:
                raise Rejected(f"The target must be above the current premium of {p.ltp:.2f}")
            p.sl, p.target, p.trail = tick(sl) if sl else None, tick(target) if target else None, trail or None
            p.peak = max(p.ltp, p.avg_entry) if p.trail else p.peak
            await s.commit()
            out = p.dict()
        await audit.record("order", f"{out['symbol']}: stop {out['sl']}, target {out['target']}, trail {out['trail']}")
        return out

    async def cancel(self, oid: int | None = None, reason: str = "Cancelled by you") -> int:
        async with self.lock, Session() as s:
            q = select(Order).where(Order.status == "PENDING")
            rows = (await s.scalars(q.where(Order.id == oid) if oid else q)).all()
            for o in rows:
                o.status, o.reason = "CANCELLED", reason
            await s.commit()
        for o in rows:
            await bus.publish("orders", o.dict("intent"))
        return len(rows)

    async def exit_all(self, reason: str = "Square off all") -> dict:
        """Close every paper position in both workspaces at current prices and cancel waiting orders."""
        cancelled = await self.cancel(None, reason)
        closed, failed = [], []
        async with self.lock, Session() as s:
            for p in await self.open_positions(s):
                px, dep, age = self._bid(p)
                if px and age <= QUOTE_MAX_AGE:
                    o = await self._sell(s, p, p.qty, reason, px, dep)
                    closed.append({"symbol": p.symbol, "qty": o.qty, "price": o.fill_price, "net": p.net, "workspace": p.workspace})
                else:
                    failed.append({"symbol": p.symbol, "workspace": p.workspace, "why": "No fresh price"})
            await s.commit()
        msg = f"{reason}: closed {len(closed)}, cancelled {cancelled}" + (f", {len(failed)} still open (no fresh price)" if failed else "")
        await audit.record("risk", msg, "error" if failed else "warn", closed=closed, failed=failed)
        await bus.publish("orders", None)
        return {"closed": closed, "failed": failed, "cancelled": cancelled, "message": msg}

    async def emergency(self, reason: str = "Emergency square-off") -> dict:
        """Separate path from the square-off button: stop trading first, then close everything, at the last known price if need be."""
        async with Session() as s:
            await put_setting(s, "halt", {"active": True, "reason": reason, "at": clock.iso(), "day": clock.today(), "sticky": True})
            await s.commit()
        closed = []
        async with self.lock, Session() as s:
            for o in await s.scalars(select(Order).where(Order.status == "PENDING")):
                o.status, o.reason = "CANCELLED", reason
            for p in await self.open_positions(s):
                px, dep, age = self._bid(p)
                stale = not px or age > QUOTE_MAX_AGE
                o = await self._sell(s, p, p.qty, reason, p.ltp if stale else px, dep, stale=stale)
                closed.append({"symbol": p.symbol, "qty": o.qty, "price": o.fill_price, "net": p.net, "stale": stale})
            await s.commit()
        stale_n = sum(c["stale"] for c in closed)
        msg = f"{reason}: closed {len(closed)} and stopped trading" + (f". {stale_n} used the last known price" if stale_n else "")
        await audit.record("risk", msg, "error", closed=closed)
        await bus.publish("orders", None)
        return {"closed": closed, "message": msg}

    async def settle(self, pid: int, index_close: float) -> dict:
        """Settle a contract that expired while the app was off, from the official closing index the user enters."""
        async with self.lock, Session() as s:
            p = await s.get(Position, pid)
            if not p or p.status != "OPEN" or p.expiry >= clock.today():
                raise Rejected("Only an open position in an expired contract can be settled")
            iv = max(0.0, index_close - p.strike if p.opt == "CE" else p.strike - index_close)
            fee = charges.compute_expiry(iv, p.qty, await get_setting(s, "costs"))
            await self._sell(s, p, p.qty, f"Expired, index {index_close:g}", iv, slip=False, fee=fee)
            await s.commit()
            out = p.dict()
        await audit.record("order", f"{out['symbol']} settled at {out['avg_exit']}")
        await bus.publish("orders", None)
        return out

    async def resume(self) -> None:
        async with Session() as s:
            await put_setting(s, "halt", {"active": False, "reason": "", "at": None, "day": None, "sticky": False})
            await s.commit()
        await audit.record("risk", "Trading resumed by you", "warn")

    def _past_square_off(self, r: dict) -> bool:
        return r["square_off_enabled"] and clock.now().time() >= dtime.fromisoformat(r["square_off_time"])

    # ---- price updates -----------------------------------------------------------------------------------
    async def on_market(self) -> None:
        if self._halting:
            return
        events, halt = [], None
        async with self.lock, Session() as s:
            for o in (await s.scalars(select(Order).where(Order.status == "PENDING", Order.kind == market.kind))).all():
                q, age = market.quote(o.expiry, o.strike, o.opt)
                if o.expiry < clock.today() or clock.iso(o.ts if o.ts.tzinfo else o.ts.replace(tzinfo=clock.ZoneInfo("UTC")))[:10] != clock.today():
                    o.status, o.reason = "CANCELLED", "Day order expired"
                    events.append(o)
                elif q and age <= QUOTE_MAX_AGE and not market.tradable() and (q["ask"] or q["ltp"]) <= o.limit_price:
                    try:                                    # conditions may have changed since it was placed
                        await self._risk(s, Intent(**o.intent), o, o.limit_price)
                        await self._fill_buy(s, o, Intent(**o.intent), q)
                    except Rejected as e:
                        o.status, o.reason = "CANCELLED", str(e)
                    events.append(o)
            r = await get_setting(s, "risk")
            pinned = set()
            timed = market.kind == "MARKET" and self._past_square_off(r)
            for p in await self.open_positions(s, market.kind):
                pinned.add(p.expiry)
                px, dep, age = self._bid(p)
                if not px or age > QUOTE_MAX_AGE:
                    continue
                p.ltp, p.ltp_ts, p.peak = px, utcnow(), max(p.peak, px)
                if p.trail and p.peak > p.avg_entry and tick(p.peak - p.trail) > (p.sl or 0):
                    p.sl = tick(p.peak - p.trail)
                if clock.session()["state"] != "OPEN" and market.kind == "MARKET":
                    continue
                if p.sl and px <= p.sl:                     # a gap through the stop fills at the bid, not at the stop
                    why = "Trailing stop" if p.trail and p.sl > p.avg_entry - p.trail else "Stop loss"
                    events.append(await self._sell(s, p, p.qty, why, px, dep))
                elif p.target and px >= p.target:
                    events.append(await self._sell(s, p, p.qty, "Target", p.target, slip=False))
                elif timed:
                    events.append(await self._sell(s, p, p.qty, f"{r['square_off_time']} square-off", px, dep))
            market.pinned = pinned
            await s.commit()
            a = self.last_account = await self.account(s)
            h = await self.halt_state(s)
            await s.commit()
            if not h["active"]:
                if a["day_pnl"] <= -r["max_daily_loss"]:
                    halt = f"Daily loss of ₹{-a['day_pnl']:,.0f} reached the ₹{r['max_daily_loss']:,.0f} limit"
                elif a["loss_streak"] >= r["max_consecutive_losses"]:
                    halt = f"{a['loss_streak']} losses in a row"
                if halt:
                    await put_setting(s, "halt", {"active": True, "reason": halt, "at": clock.iso(), "day": clock.today(), "sticky": False})
                    await s.commit()
        for o in events:
            d = o.dict("intent")
            await audit.record("order", f"{d['side']} {d['symbol']} x{d['qty']} {d['status']}"
                               + (f" at {d['fill_price']}" if d["fill_price"] else "") + (f": {d['reason']}" if d["reason"] else ""),
                               order_id=d["id"])
            await bus.publish("orders", d)
        if halt:
            await audit.record("risk", f"Paper trading stopped for today: {halt}", "error")
            if r["square_off_on_halt"] and a["open"]:
                self._halting = True
                try:
                    await self.exit_all("Risk shutdown")
                finally:
                    self._halting = False


engine = Engine()
