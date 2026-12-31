"""Rule-based strategies. Rules read computed features; orders go through the central engine like any other."""
import asyncio, logging, time
from datetime import datetime, time as dtime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select

from . import analytics, audit, bus, clock
from .db import Analysis, Position, Session, Signal, Strategy
from .engine import Intent, Rejected, Rule, engine
from .market import market

log = logging.getLogger("strategies")
LLM_MAX_AGE = 20 * 60


class Condition(BaseModel):
    left: str
    op: Literal[">", "<", ">=", "<=", "is", "is not", "crosses above", "crosses below"]
    right: str | float

    @model_validator(mode="after")
    def check(self):
        if self.left not in analytics.FEATURES:
            raise ValueError(f"Unknown feature {self.left}")
        text = self.left in analytics.TEXT_FEATURES
        if text != (self.op in ("is", "is not")):
            raise ValueError(f"{analytics.FEATURES[self.left]} cannot use '{self.op}'")
        if text and self.right not in ("bull", "bear", "none"):
            raise ValueError("Use bull, bear or none")
        if not text:
            if isinstance(self.right, str) and (self.right not in analytics.FEATURES or self.right in analytics.TEXT_FEATURES):
                try:
                    self.right = float(self.right)
                except ValueError:
                    raise ValueError(f"'{self.right}' is not a number or a feature")
        return self


class Config(BaseModel):
    entry_call: list[Condition] = []
    entry_put: list[Condition] = []
    exit_call: list[Condition] = []
    exit_put: list[Condition] = []
    timeframe: Literal[1, 3, 5, 15] = 5
    session_start: str = "09:20"
    session_end: str = "15:00"
    instrument: Literal["CE and PE", "CE only", "PE only"] = "CE and PE"
    expiry_index: int = Field(0, ge=0, le=3)
    strike_offset: int = Field(0, ge=-10, le=10)
    lots: int = Field(1, ge=1, le=200)
    workspace: Literal[1, 2] = 1
    sl: Rule = Rule(type="pct", value=15)
    target: Rule = Rule(type="pct", value=30)
    trail: Rule = Rule()
    max_trades: int = Field(3, ge=1, le=100)
    max_daily_loss: float = Field(1500, gt=0)
    max_consecutive_losses: int = Field(2, ge=1, le=20)

    @field_validator("session_start", "session_end")
    @classmethod
    def hhmm(cls, v):
        dtime.fromisoformat(v)
        return v


def c(left, op, right):
    return {"left": left, "op": op, "right": right}


TEMPLATES = [
    ("ICT/SMC Strategy", "Trades a fresh break of structure in the trend direction, confirmed by RSI. Leaves on a change of character.",
     dict(entry_call=[c("trend", "is", "bull"), c("bos", "is", "bull"), c("rsi", ">", 50)],
          entry_put=[c("trend", "is", "bear"), c("bos", "is", "bear"), c("rsi", "<", 50)],
          exit_call=[c("choch", "is", "bear")], exit_put=[c("choch", "is", "bull")])),
    ("FVG Strategy", "Enters when price returns into an unfilled fair value gap that agrees with the trend.",
     dict(entry_call=[c("fvg", "is", "bull"), c("trend", "is", "bull")], entry_put=[c("fvg", "is", "bear"), c("trend", "is", "bear")],
          exit_call=[c("trend", "is", "bear")], exit_put=[c("trend", "is", "bull")])),
    ("Liquidity Sweep Strategy", "Fades a stop run: price takes out a swing and closes back inside.",
     dict(entry_call=[c("sweep", "is", "bull"), c("rsi", "<", 60)], entry_put=[c("sweep", "is", "bear"), c("rsi", ">", 40)],
          exit_call=[c("bos", "is", "bear")], exit_put=[c("bos", "is", "bull")])),
    ("EMA + VWAP Strategy", "EMA 9 and 21 crossover, taken only on the right side of VWAP.",
     dict(entry_call=[c("ema9", "crosses above", "ema21"), c("price", ">", "vwap")],
          entry_put=[c("ema9", "crosses below", "ema21"), c("price", "<", "vwap")],
          exit_call=[c("ema9", "crosses below", "ema21")], exit_put=[c("ema9", "crosses above", "ema21")])),
    ("RSI Momentum Strategy", "Joins momentum as RSI crosses 60 or 40 with above-average volume.",
     dict(entry_call=[c("rsi", "crosses above", 60), c("volume_ratio", ">", 1)],
          entry_put=[c("rsi", "crosses below", 40), c("volume_ratio", ">", 1)],
          exit_call=[c("rsi", "<", 50)], exit_put=[c("rsi", ">", 50)])),
    ("OI + PCR Strategy", "Follows option writers: put writing with a high PCR is supportive, call writing with a low PCR is not.",
     dict(entry_call=[c("pcr", ">", 1.1), c("pe_oi_chg", ">", "ce_oi_chg"), c("price", ">", "ema21")],
          entry_put=[c("pcr", "<", 0.85), c("ce_oi_chg", ">", "pe_oi_chg"), c("price", "<", "ema21")],
          exit_call=[c("pcr", "<", 0.95)], exit_put=[c("pcr", ">", 1.0)])),
    ("Multi-LLM Consensus Strategy", "Uses the latest consensus bias as one input, confirmed by price. The rules decide; no model places an order.",
     dict(entry_call=[c("llm_bias", "is", "bull"), c("llm_confidence", ">=", 65), c("price", ">", "ema21")],
          entry_put=[c("llm_bias", "is", "bear"), c("llm_confidence", ">=", 65), c("price", "<", "ema21")],
          exit_call=[c("llm_bias", "is", "bear")], exit_put=[c("llm_bias", "is", "bull")])),
]


def test(cond: dict, now: dict, prev: dict) -> bool | None:
    """True or false, or None when a needed value is not available."""
    l, r, op = now.get(cond["left"]), cond["right"], cond["op"]
    if op in ("is", "is not"):
        return None if l is None else (l == r) == (op == "is")
    r_now, r_prev = (now.get(r), prev.get(r)) if isinstance(r, str) else (r, r)
    if l is None or r_now is None:
        return None
    if op.startswith("crosses"):
        lp = prev.get(cond["left"])
        if lp is None or r_prev is None:
            return None
        return (lp <= r_prev and l > r_now) if op == "crosses above" else (lp >= r_prev and l < r_now)
    return {">": l > r_now, "<": l < r_now, ">=": l >= r_now, "<=": l <= r_now}[op]


class Runner:
    def __init__(self):
        self.seen: dict[int, int] = {}
        self.state: dict[int, dict] = {}

    async def llm_view(self, s) -> dict | None:
        a = await s.scalar(select(Analysis).where(Analysis.status == "DONE", Analysis.kind == market.kind)
                           .order_by(Analysis.id.desc()).limit(1))
        if not a or not a.finished_at:
            return None
        at = a.finished_at if a.finished_at.tzinfo else a.finished_at.replace(tzinfo=clock.ZoneInfo("UTC"))
        v = a.consensus or next((r["analysis"] for r in a.results if r.get("analysis")), None)
        if not v or (clock.now() - at).total_seconds() > LLM_MAX_AGE:
            return None
        return {"bias": {"bullish": "bull", "bearish": "bear"}.get(v["bias"], "none"), "confidence": v["confidence"]}

    async def pass_once(self) -> None:
        if not market.candles or market.tradable():
            return
        async with Session() as s:
            rows = (await s.scalars(select(Strategy).where(Strategy.enabled, ~Strategy.deleted))).all()
            if not rows:
                return
            llm = await self.llm_view(s)
        stats, vix = market.stats(), market.vix["ltp"] if market.vix else None
        frames = {}
        for st in rows:
            tf = st.config["timeframe"]
            if tf not in frames:
                cs = analytics.aggregate(market.candles, tf)[:-1]      # the last bar is still forming
                frames[tf] = (cs[-1][0] if cs else 0, analytics.features(cs, stats, vix, llm),
                              analytics.features(cs[:-1], stats, vix, llm))
            bar, now, prev = frames[tf]
            if self.seen.get(st.id) == bar:
                continue
            first = st.id not in self.seen
            self.seen[st.id] = bar
            if first:                                                   # start on a fresh bar, not on history
                self.state[st.id] = {"at": clock.iso(), "note": "Waiting for the next bar to close"}
                continue
            try:
                await self._evaluate(st, now, prev)
            except Exception:
                log.exception("strategy %s failed", st.id)
                await audit.record("strategy", f"{st.name} failed on this bar and was skipped", "error")

    async def _evaluate(self, st: Strategy, now: dict, prev: dict) -> None:
        cfg = st.config
        async with Session() as s:
            pos = await s.scalar(select(Position).where(Position.strategy_id == st.id, Position.status == "OPEN",
                                                        Position.kind == market.kind))
        checks = {k: [test(x, now, prev) for x in cfg[k]] for k in ("entry_call", "entry_put", "exit_call", "exit_put")}
        missing = sorted({x["left"] for k in ("entry_call", "entry_put") for x, v in zip(cfg[k], checks[k]) if v is None})
        self.state[st.id] = {"at": clock.iso(), "missing": missing, "checks": checks,
                             "note": "Missing data: " + ", ".join(analytics.FEATURES[m] for m in missing) if missing else "Watching"}
        if pos:
            if any(checks["exit_call" if pos.opt == "CE" else "exit_put"]):
                try:
                    o = await engine.exit(pos.id, None, "Strategy exit rule")
                    await self._signal(st, "EXIT", "EXECUTED", "", now, o["id"])
                except Rejected as e:
                    await self._signal(st, "EXIT", "REJECTED", str(e), now, None)
            return
        t = clock.now().strftime("%H:%M")
        if market.kind == "MARKET" and not cfg["session_start"] <= t < cfg["session_end"]:
            self.state[st.id]["note"] = f"Outside its session, {cfg['session_start']} to {cfg['session_end']}"
            return
        for opt, key in (("CE", "entry_call"), ("PE", "entry_put")):
            if cfg["instrument"] not in ("CE and PE", f"{opt} only") or not checks[key] or not all(checks[key]):
                continue
            o = await engine.submit(Intent(
                opt=opt, workspace=cfg["workspace"], lots=cfg["lots"], strike_offset=cfg["strike_offset"],
                expiry_index=cfg["expiry_index"], sl=cfg["sl"], target=cfg["target"], trail=cfg["trail"],
                source="strategy", source_name=st.name, strategy_id=st.id, idem_key=f"st:{market.kind}:{st.id}:{self.seen[st.id]}:{opt}"))
            if not o.get("duplicate"):
                await self._signal(st, f"BUY_{opt}", {"FILLED": "EXECUTED"}.get(o["status"], o["status"]), o["reason"], now, o["id"])
            break

    async def _signal(self, st, action, decision, reason, feats, oid):
        async with Session() as s:
            row = Signal(kind=market.kind, strategy_id=st.id, strategy=st.name, action=action, decision=decision,
                         reason=reason, features=feats, order_id=oid)
            s.add(row)
            await s.commit()
        await bus.publish("signals", row.dict())

    async def loop(self):
        while True:
            try:
                await self.pass_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("strategy pass failed")
            await asyncio.sleep(1)


runner = Runner()


async def seed(s) -> None:
    if not await s.scalar(select(Strategy.id).limit(1)):
        for name, desc, cfg in TEMPLATES:
            s.add(Strategy(name=name, description=desc, config=Config(**cfg).model_dump(), enabled=False))
