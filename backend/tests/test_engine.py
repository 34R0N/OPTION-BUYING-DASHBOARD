import asyncio

import pytest
from sqlalchemy import delete, select

from app import db, reports, webhooks
from app.db import Button, Fill, Order, Position, Session, WebhookLog
from app.engine import Intent, Rejected, Rule, engine
from app.market import market
from conftest import set_risk

CE = dict(opt="CE", strike=24000)


async def pos(pid):
    async with Session() as s:
        return await s.get(Position, pid)


async def acct():
    async with Session() as s:
        return await engine.account(s)


async def test_buy_and_target_exit_reconcile_to_the_paisa(book):
    o = await engine.submit(Intent(**CE))
    assert o["status"] == "FILLED" and o["qty"] == 65 and o["fill_price"] == 100
    a = await acct()
    assert a["available"] == round(100000 - 6500 - o["charges"], 2)
    book.px[(24000, "ce")] = 140.0
    book.push()
    await engine.on_market()
    p = await pos(o["position_id"])
    assert (p.status, p.exit_reason, p.avg_exit) == ("CLOSED", "Target", 130)      # fills at the target, not above it
    assert p.gross == 1950 and p.net == round(p.gross - p.charges, 2)
    a = await acct()
    assert a["balance"] == a["available"] == a["equity"] == round(100000 + p.net, 2)


async def test_stop_gap_fills_at_the_bid(book):
    o = await engine.submit(Intent(**CE))
    book.px[(24000, "ce")] = 70.0
    book.push()
    await engine.on_market()
    p = await pos(o["position_id"])
    assert p.exit_reason == "Stop loss" and p.avg_exit == 70                      # stop was 85


async def test_trailing_stop_only_rises(book):
    o = await engine.submit(Intent(**CE, target=Rule(), trail=Rule(type="points", value=10)))
    for px, sl in ((120, 110), (115, 110), (130, 120)):
        book.px[(24000, "ce")] = float(px)
        book.push()
        await engine.on_market()
        assert (await pos(o["position_id"])).sl == sl
    book.px[(24000, "ce")] = 119.0
    book.push()
    await engine.on_market()
    assert (await pos(o["position_id"])).exit_reason == "Trailing stop"


async def test_partial_exit(book):
    await set_risk(max_loss_per_trade=5000)
    o = await engine.submit(Intent(**CE, lots=3))
    book.px[(24000, "ce")] = 110.0
    book.push()
    await engine.exit(o["position_id"], 1)
    p = await pos(o["position_id"])
    assert p.qty == 130 and p.status == "OPEN" and p.gross == 650
    with pytest.raises(Rejected):
        await engine.exit(p.id, 3)
    book.px[(24000, "ce")] = 120.0
    book.push()
    await engine.exit(p.id)
    p = await pos(p.id)
    assert p.status == "CLOSED" and p.avg_exit == pytest.approx(116.6667, abs=1e-3) and p.gross == 650 + 2600


async def test_limit_order_waits_then_fills_at_the_limit(book):
    o = await engine.submit(Intent(**CE, order_type="LIMIT", limit_price=95))
    assert o["status"] == "PENDING"
    await engine.on_market()
    book.px[(24000, "ce")] = 94.0
    book.push()
    await engine.on_market()
    async with Session() as s:
        r = await s.get(Order, o["id"])
    assert r.status == "FILLED" and r.fill_price == 94 and (await acct())["open"] == 1


@pytest.mark.parametrize("risk,kw,why", [
    (dict(max_loss_per_trade=500), {}, "Risk is"),
    (dict(max_exposure_pct=5), {}, "Exposure"),
    (dict(max_loss_per_trade=9e9), dict(lots=20), "available"),
    ({}, dict(sl=Rule()), "whole premium"),
    ({}, dict(strike=99999.0), "No price"),
])
async def test_risk_rejections(book, risk, kw, why):
    await set_risk(**risk)
    o = await engine.submit(Intent(**{**CE, **kw}))
    assert o["status"] == "REJECTED" and why in o["reason"]
    assert (await acct())["open"] == 0


async def test_position_and_trade_limits(book):
    await set_risk(max_open_positions=1, max_daily_trades=2)
    a = await engine.submit(Intent(**CE))
    assert "open positions" in (await engine.submit(Intent(**CE)))["reason"]
    await engine.exit(a["position_id"])
    b = await engine.submit(Intent(**CE))
    await engine.exit(b["position_id"])
    assert "trades a day" in (await engine.submit(Intent(**CE)))["reason"]


async def test_concurrent_orders_cannot_beat_the_limit(book):
    await set_risk(max_open_positions=1)
    r = await asyncio.gather(*(engine.submit(Intent(**CE)) for _ in range(8)))
    assert sum(o["status"] == "FILLED" for o in r) == 1


async def test_idempotency(book):
    a, b = await asyncio.gather(*(engine.submit(Intent(**CE, idem_key="x")) for _ in range(2)))
    assert a["id"] == b["id"] and (await acct())["open"] == 1


async def test_daily_loss_shuts_down_and_squares_off(book):
    await set_risk(max_daily_loss=1000, max_loss_per_trade=9e9)
    o = await engine.submit(Intent(**CE, sl=Rule()))
    await engine.submit(Intent(opt="PE", strike=24000, workspace=2, sl=Rule()))
    book.px[(24000, "ce")] = 80.0
    book.push()
    await engine.on_market()
    assert (await pos(o["position_id"])).exit_reason == "Risk shutdown" and (await acct())["open"] == 0
    assert "stopped" in (await engine.submit(Intent(**CE)))["reason"]


async def test_consecutive_losses_stop_trading(book):
    await set_risk(max_consecutive_losses=2)
    for _ in range(2):
        o = await engine.submit(Intent(**CE))
        await engine.exit(o["position_id"])                                      # flat price, so charges make it a loss
    await engine.on_market()
    assert "losses in a row" in (await engine.submit(Intent(**CE)))["reason"]


async def test_stale_data_blocks_entry_and_normal_exit_but_not_emergency(book):
    o = await engine.submit(Intent(**CE))
    book.push(age=60)
    assert "seconds old" in (await engine.submit(Intent(**CE)))["reason"]
    r = await engine.exit_all()
    assert r["failed"] and (await acct())["open"] == 1
    r = await engine.emergency()
    assert r["closed"][0]["stale"] and (await acct())["open"] == 0
    assert (await pos(o["position_id"])).stale_exit
    book.push()
    assert "stopped" in (await engine.submit(Intent(**CE)))["reason"]
    await engine.resume()
    assert (await engine.submit(Intent(**CE)))["status"] == "FILLED"


async def test_exit_all_closes_both_workspaces_and_cancels_orders(book):
    await engine.submit(Intent(**CE, workspace=1))
    await engine.submit(Intent(opt="PE", strike=24000, workspace=2))
    await engine.submit(Intent(**CE, order_type="LIMIT", limit_price=50))
    r = await webhooks.fire("EXIT_ALL", "UI")
    assert r["ok"] and (await acct())["open"] == 0
    async with Session() as s:
        assert not (await s.scalars(select(Order).where(Order.status == "PENDING"))).all()


async def test_market_mode_blocks_entries_when_closed_or_down(book, monkeypatch):
    market.kind, market.source_key = "MARKET", "ws1"
    monkeypatch.setattr("app.clock.session", lambda dt=None: {"state": "CLOSED", "label": "Weekend", "calendar_ok": True})
    assert (await engine.submit(Intent(**CE)))["status"] == "REJECTED"
    monkeypatch.setattr("app.clock.session", lambda dt=None: {"state": "OPEN", "label": "", "calendar_ok": True})
    market.last_ok = 0.0
    assert "Market data" in (await engine.submit(Intent(**CE)))["reason"]


async def test_reports_never_mix_simulated_and_market_trades(book):
    o = await engine.submit(Intent(**CE))
    await engine.exit(o["position_id"])
    async with Session() as s:
        sim, mkt = await reports.performance(s, "SIM"), await reports.performance(s, "MARKET")
        fills = (await s.scalars(select(Fill))).all()
    assert sim["trades"] == 1 and mkt["trades"] == 0 and mkt["win_rate"] is None
    assert sim["net"] == round(sum(f.net for f in fills), 2) and sim["sharpe"] is None


async def test_button_cooldown_and_disabled(book):
    assert (await webhooks.fire("CALL_ATM", "UI"))["ok"]
    assert "2 seconds" in (await webhooks.fire("CALL_ATM", "UI"))["message"]
    r = [await webhooks.fire("PUT_ATM", "IN", "alert-1") for _ in range(2)]
    assert r[0]["order"]["id"] == r[1]["order"]["id"]


async def test_each_button_buys_the_strike_on_its_label(book):
    await set_risk(max_open_positions=10, max_exposure_pct=100)
    for slot, strike in {"CALL_ITM": 23950, "CALL_ATM": 24000, "CALL_OTM": 24050, "PUT_ITM": 24050, "PUT_ATM": 24000, "PUT_OTM": 23950}.items():
        o = (await webhooks.fire(slot, "UI"))["order"]
        assert (o["status"], o["strike"], o["opt"]) == ("FILLED", strike, "CE" if slot[0] == "C" else "PE"), o["reason"]
    assert (await webhooks.fire("EXIT_ALL", "UI"))["ok"] and (await acct())["open"] == 0


async def test_five_buttons_from_the_first_release_carry_over(book):
    async with Session() as s:
        await s.execute(delete(Button))
        for i, (slot, (_, name, over)) in enumerate(webhooks.RENAMED.items()):
            opt = "CE" if "CALL" in slot else "PE"
            s.add(Button(slot=slot, pos=i, name=name, token_enc=f"tok{i}", params={**webhooks.BASE, "opt": opt, **over}))
        s.add(Button(slot="EXIT_ALL", pos=4, name="EXIT ALL", token_enc="x", params={}))
        s.add(WebhookLog(slot="BUY_PUT_2", direction="UI", status="OK"))
        await s.flush()
        mine = await s.get(Button, "BUY_PUT_2")
        mine.name, mine.url_enc, mine.enabled, mine.params = "My put", "enc", False, {**mine.params, "lots": 3, "strike_offset": 2}
        await s.commit()
    for _ in range(2):                                                            # the second start must change nothing
        async with Session() as s:
            await webhooks.seed(s)
            await s.commit()
    async with Session() as s:
        b = {x.slot: x for x in await s.scalars(select(Button).order_by(Button.pos))}
        logs = (await s.scalars(select(WebhookLog.slot))).all()
    assert list(b) == [x[0] for x in webhooks.SLOTS] and logs == ["PUT_OTM"]
    assert [b[k].params["strike_offset"] for k in list(b)[:6]] == [-1, 0, 1, -1, 0, 2]
    p = b["PUT_OTM"]
    assert (p.name, p.url_enc, p.enabled, p.token_enc, p.params["lots"], p.params["workspace"]) == ("My put", "enc", False, "tok3", 3, 2)
    assert b["CALL_OTM"].name == "CALL OTM" and b["CALL_OTM"].params["workspace"] == 1 and b["CALL_ATM"].token_enc == "tok0"
    assert b["EXIT_ALL"].name == "SQUARE OFF ALL"
