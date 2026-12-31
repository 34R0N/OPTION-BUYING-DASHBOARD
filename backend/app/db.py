"""Schema and sessions. Runs on PostgreSQL in Docker and on SQLite for tests and quick local use."""
from datetime import datetime
from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, Numeric, String, Text, UniqueConstraint, event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column as col

from . import clock, config

engine = create_async_engine(config.DATABASE_URL, pool_pre_ping=True)
Session = async_sessionmaker(engine, expire_on_commit=False)
Money = Numeric(16, 2, asdecimal=False)

if config.DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine.sync_engine, "connect")
    def _pragmas(conn, _):
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()


class Base(DeclarativeBase):
    def dict(self, *skip: str) -> dict:
        out = {}
        for c in self.__table__.columns:
            if c.name in skip or c.name.endswith("_enc"):
                continue
            v = getattr(self, c.name)
            if isinstance(v, datetime):
                v = clock.iso(v if v.tzinfo else v.replace(tzinfo=clock.ZoneInfo("UTC")))
            out[c.name] = v
        return out


def utcnow() -> datetime:
    return datetime.now(clock.ZoneInfo("UTC"))


TS = DateTime(timezone=True)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = col(String(64), primary_key=True)
    value: Mapped[dict] = col(JSON)


class Audit(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = col(primary_key=True)
    ts: Mapped[datetime] = col(TS, default=utcnow, index=True)
    category: Mapped[str] = col(String(32), index=True)
    level: Mapped[str] = col(String(8), default="info")
    message: Mapped[str] = col(Text)
    detail: Mapped[dict | None] = col(JSON, nullable=True)


class Position(Base):
    __tablename__ = "positions"
    id: Mapped[int] = col(primary_key=True)
    kind: Mapped[str] = col(String(8), index=True)      # SIM or MARKET: which data priced it
    epoch: Mapped[int] = col(Integer, default=1)        # bumped by an account reset; old records are kept
    data_source: Mapped[str] = col(String(64))
    workspace: Mapped[int] = col(Integer)
    source: Mapped[str] = col(String(16))               # button, webhook, strategy, manual
    source_name: Mapped[str] = col(String(120))
    strategy_id: Mapped[int | None] = col(Integer, nullable=True, index=True)
    symbol: Mapped[str] = col(String(64))
    expiry: Mapped[str] = col(String(10))
    strike: Mapped[float] = col(Float)
    opt: Mapped[str] = col(String(2))
    lot_size: Mapped[int] = col(Integer)
    qty: Mapped[int] = col(Integer)
    initial_qty: Mapped[int] = col(Integer)
    avg_entry: Mapped[float] = col(Float)
    avg_exit: Mapped[float | None] = col(Float, nullable=True)
    sl: Mapped[float | None] = col(Float, nullable=True)
    target: Mapped[float | None] = col(Float, nullable=True)
    trail: Mapped[float | None] = col(Float, nullable=True)   # distance in premium points
    peak: Mapped[float] = col(Float)
    ltp: Mapped[float] = col(Float)
    ltp_ts: Mapped[datetime] = col(TS, default=utcnow)
    gross: Mapped[float] = col(Money, default=0)
    charges: Mapped[float] = col(Money, default=0)
    net: Mapped[float] = col(Money, default=0)
    status: Mapped[str] = col(String(8), default="OPEN", index=True)
    exit_reason: Mapped[str | None] = col(String(64), nullable=True)
    stale_exit: Mapped[bool] = col(Boolean, default=False)
    opened_at: Mapped[datetime] = col(TS, default=utcnow)
    closed_at: Mapped[datetime | None] = col(TS, nullable=True)
    day: Mapped[str] = col(String(10), index=True)
    closed_day: Mapped[str | None] = col(String(10), nullable=True, index=True)
    note: Mapped[str] = col(Text, default="")


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("idem_key"),)
    id: Mapped[int] = col(primary_key=True)
    ts: Mapped[datetime] = col(TS, default=utcnow, index=True)
    updated_at: Mapped[datetime] = col(TS, default=utcnow, onupdate=utcnow)
    kind: Mapped[str] = col(String(8))
    epoch: Mapped[int] = col(Integer, default=1)
    workspace: Mapped[int] = col(Integer)
    side: Mapped[str] = col(String(4))
    order_type: Mapped[str] = col(String(8))
    symbol: Mapped[str] = col(String(64), default="")
    expiry: Mapped[str] = col(String(10), default="")
    strike: Mapped[float] = col(Float, default=0)
    opt: Mapped[str] = col(String(2), default="")
    qty: Mapped[int] = col(Integer, default=0)
    limit_price: Mapped[float | None] = col(Float, nullable=True)
    status: Mapped[str] = col(String(10), index=True)
    reason: Mapped[str] = col(Text, default="")
    ref_price: Mapped[float | None] = col(Float, nullable=True)
    fill_price: Mapped[float | None] = col(Float, nullable=True)
    slippage: Mapped[float | None] = col(Float, nullable=True)
    charges: Mapped[float | None] = col(Money, nullable=True)
    source: Mapped[str] = col(String(16))
    source_name: Mapped[str] = col(String(120))
    strategy_id: Mapped[int | None] = col(Integer, nullable=True)
    position_id: Mapped[int | None] = col(Integer, nullable=True)
    intent: Mapped[dict | None] = col(JSON, nullable=True)
    idem_key: Mapped[str | None] = col(String(80), nullable=True)


class Fill(Base):
    """One row per execution. Account balance is always capital plus the sum of `net`."""
    __tablename__ = "fills"
    id: Mapped[int] = col(primary_key=True)
    ts: Mapped[datetime] = col(TS, default=utcnow)
    day: Mapped[str] = col(String(10), index=True)
    kind: Mapped[str] = col(String(8), index=True)
    epoch: Mapped[int] = col(Integer, default=1)
    workspace: Mapped[int] = col(Integer)
    strategy_id: Mapped[int | None] = col(Integer, nullable=True)
    position_id: Mapped[int] = col(Integer, index=True)
    order_id: Mapped[int] = col(Integer)
    side: Mapped[str] = col(String(4))
    qty: Mapped[int] = col(Integer)
    price: Mapped[float] = col(Float)
    gross: Mapped[float] = col(Money)
    charges: Mapped[float] = col(Money)
    net: Mapped[float] = col(Money)
    breakdown: Mapped[dict] = col(JSON)


class Button(Base):
    __tablename__ = "buttons"
    slot: Mapped[str] = col(String(16), primary_key=True)
    pos: Mapped[int] = col(Integer)
    name: Mapped[str] = col(String(40))
    enabled: Mapped[bool] = col(Boolean, default=True)
    params: Mapped[dict] = col(JSON)
    url_enc: Mapped[str | None] = col(Text, nullable=True)
    url_hint: Mapped[str] = col(String(120), default="")
    deliver: Mapped[bool] = col(Boolean, default=False)
    inbound: Mapped[bool] = col(Boolean, default=False)
    token_enc: Mapped[str] = col(Text)
    hook_status: Mapped[str] = col(String(16), default="NOT_SET")
    last_at: Mapped[datetime | None] = col(TS, nullable=True)
    last_response: Mapped[str] = col(Text, default="")


class WebhookLog(Base):
    __tablename__ = "webhook_logs"
    id: Mapped[int] = col(primary_key=True)
    ts: Mapped[datetime] = col(TS, default=utcnow)
    slot: Mapped[str] = col(String(16))
    direction: Mapped[str] = col(String(4))      # IN, OUT, UI
    status: Mapped[str] = col(String(16))
    http_status: Mapped[int | None] = col(Integer, nullable=True)
    latency_ms: Mapped[int | None] = col(Integer, nullable=True)
    order_id: Mapped[int | None] = col(Integer, nullable=True)
    message: Mapped[str] = col(Text, default="")
    payload: Mapped[dict | None] = col(JSON, nullable=True)


class Strategy(Base):
    __tablename__ = "strategies"
    id: Mapped[int] = col(primary_key=True)
    name: Mapped[str] = col(String(80))
    description: Mapped[str] = col(Text, default="")
    enabled: Mapped[bool] = col(Boolean, default=False)
    config: Mapped[dict] = col(JSON)
    created_at: Mapped[datetime] = col(TS, default=utcnow)
    deleted: Mapped[bool] = col(Boolean, default=False)


class Signal(Base):
    __tablename__ = "signals"
    id: Mapped[int] = col(primary_key=True)
    ts: Mapped[datetime] = col(TS, default=utcnow)
    kind: Mapped[str] = col(String(8))
    strategy_id: Mapped[int] = col(Integer)
    strategy: Mapped[str] = col(String(80))
    action: Mapped[str] = col(String(12))        # BUY_CE, BUY_PE, EXIT
    decision: Mapped[str] = col(String(12))      # EXECUTED, PENDING, REJECTED
    reason: Mapped[str] = col(Text, default="")
    features: Mapped[dict] = col(JSON)
    order_id: Mapped[int | None] = col(Integer, nullable=True)


class BrokerConn(Base):
    __tablename__ = "broker_connections"
    workspace: Mapped[int] = col(Integer, primary_key=True)
    broker: Mapped[str] = col(String(16), default="")
    label: Mapped[str] = col(String(60), default="")
    endpoint: Mapped[str] = col(String(200), default="")
    secrets_enc: Mapped[str | None] = col(Text, nullable=True)
    options: Mapped[dict] = col(JSON, default=dict)
    share_with_llm: Mapped[bool] = col(Boolean, default=False)


class LLMProvider(Base):
    __tablename__ = "llm_providers"
    id: Mapped[int] = col(primary_key=True)
    kind: Mapped[str] = col(String(16))          # anthropic, openai, gemini, deepseek, compatible
    name: Mapped[str] = col(String(60))
    base_url: Mapped[str] = col(String(200), default="")
    key_enc: Mapped[str] = col(Text)
    status: Mapped[str] = col(String(12), default="UNTESTED")
    status_detail: Mapped[str] = col(Text, default="")
    tested_at: Mapped[datetime | None] = col(TS, nullable=True)


class LLMModel(Base):
    __tablename__ = "llm_models"
    id: Mapped[int] = col(primary_key=True)
    provider_id: Mapped[int] = col(Integer)
    model: Mapped[str] = col(String(120))
    enabled: Mapped[bool] = col(Boolean, default=True)
    is_default: Mapped[bool] = col(Boolean, default=False)
    status: Mapped[str] = col(String(12), default="UNTESTED")
    status_detail: Mapped[str] = col(Text, default="")
    tested_at: Mapped[datetime | None] = col(TS, nullable=True)


class Analysis(Base):
    __tablename__ = "analyses"
    id: Mapped[int] = col(primary_key=True)
    ts: Mapped[datetime] = col(TS, default=utcnow)
    kind: Mapped[str] = col(String(8))
    mode: Mapped[str] = col(String(12))
    status: Mapped[str] = col(String(10), default="QUEUED")
    model_ids: Mapped[list] = col(JSON)
    primary_id: Mapped[int | None] = col(Integer, nullable=True)
    snapshot: Mapped[dict] = col(JSON)
    results: Mapped[list] = col(JSON, default=list)
    consensus: Mapped[dict | None] = col(JSON, nullable=True)
    error: Mapped[str] = col(Text, default="")
    finished_at: Mapped[datetime | None] = col(TS, nullable=True)


class JournalNote(Base):
    __tablename__ = "journal_notes"
    day: Mapped[str] = col(String(10), primary_key=True)
    text: Mapped[str] = col(Text, default="")


DEFAULTS: dict[str, dict] = {
    "market": {"source": "sim", "expiry": None},
    "account": {"SIM": {"capital": 100000.0, "epoch": 1}, "MARKET": {"capital": 100000.0, "epoch": 1}},
    "risk": {
        "max_daily_loss": 3000.0, "max_loss_per_trade": 2000.0, "max_open_positions": 4,
        "max_exposure_pct": 50.0, "max_daily_trades": 10, "max_consecutive_losses": 3,
        "square_off_on_halt": True, "square_off_time": "15:20", "square_off_enabled": True,
    },
    "halt": {"active": False, "reason": "", "at": None, "day": None, "sticky": False},
    # Rates effective 1 April 2026 (STT) and 1 March 2026 (NSE, IPFT included). Percent of premium turnover.
    "costs": {
        "brokerage_per_order": 20.0, "stt_sell_pct": 0.15, "stt_exercise_pct": 0.15, "exchange_pct": 0.03553,
        "sebi_pct": 0.0001, "stamp_buy_pct": 0.003, "gst_pct": 18.0, "slippage_pct": 0.1,
    },
    "llm": {"auto_minutes": 0, "auto_mode": "consensus"},
}


async def get_setting(s, key: str) -> dict:
    row = await s.get(Setting, key)
    return {**DEFAULTS.get(key, {}), **(row.value if row else {})}


async def put_setting(s, key: str, value: dict) -> None:
    row = await s.get(Setting, key)
    if row:
        row.value = value
    else:
        s.add(Setting(key=key, value=value))


async def init() -> None:
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.create_all)


async def recent(s, model, limit: int = 100, *where):
    return (await s.scalars(select(model).where(*where).order_by(model.id.desc()).limit(limit))).all()
