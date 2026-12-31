"""Performance figures. Simulated-data and market-data trades are never mixed."""
import math
from collections import defaultdict
from datetime import date

from sqlalchemy import select

from . import clock
from .db import Fill, Position, get_setting

MIN_DAYS = 5


async def performance(s, kind: str) -> dict:
    cfg = (await get_setting(s, "account"))[kind]
    rows = (await s.scalars(select(Position).where(Position.kind == kind, Position.epoch == cfg["epoch"],
                                                   Position.status == "CLOSED").order_by(Position.closed_at))).all()
    fills = (await s.execute(select(Fill.day, Fill.net).where(Fill.kind == kind, Fill.epoch == cfg["epoch"]).order_by(Fill.id))).all()
    wins, losses = [p.net for p in rows if p.net > 0], [p.net for p in rows if p.net < 0]
    eq = peak = cfg["capital"]
    dd, curve = 0.0, []
    for p in rows:
        eq += p.net
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
        curve.append({"t": p.dict()["closed_at"], "equity": round(eq, 2)})
    daily: dict[str, float] = defaultdict(float)
    for d, n in fills:
        daily[d] += n
    base, rets = cfg["capital"], []
    for d in sorted(daily):
        rets.append(daily[d] / base)
        base += daily[d]
    sharpe = None
    if len(rets) >= MIN_DAYS:
        m = sum(rets) / len(rets)
        sd = math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1))
        sharpe = round(m / sd * math.sqrt(252), 2) if sd else None
    groups: dict[str, dict] = {}
    for p in rows:
        g = groups.setdefault(p.source_name, {"name": p.source_name, "trades": 0, "wins": 0, "net": 0.0, "charges": 0.0})
        g["trades"] += 1
        g["wins"] += p.net > 0
        g["net"] = round(g["net"] + p.net, 2)
        g["charges"] = round(g["charges"] + p.charges, 2)
    return {
        "kind": kind, "trades": len(rows), "wins": len(wins), "losses": len(losses),
        "win_rate": round(100 * len(wins) / len(rows), 1) if rows else None,
        "profit_factor": round(sum(wins) / -sum(losses), 2) if losses and wins else 0.0 if losses else None,
        "max_drawdown": round(dd, 2) if rows else None, "max_drawdown_pct": round(100 * dd / peak, 2) if rows else None,
        "sharpe": sharpe, "sharpe_days": len(rets), "sharpe_min_days": MIN_DAYS,
        "net": round(sum(p.net for p in rows), 2), "charges": round(sum(p.charges for p in rows), 2),
        "avg_win": round(sum(wins) / len(wins), 2) if wins else None,
        "avg_loss": round(sum(losses) / len(losses), 2) if losses else None,
        "stale_exits": sum(p.stale_exit for p in rows), "curve": curve[-500:],
        "daily": [{"day": d, "net": round(daily[d], 2)} for d in sorted(daily)][-60:], "by_source": sorted(groups.values(), key=lambda g: -g["net"]),
    }
