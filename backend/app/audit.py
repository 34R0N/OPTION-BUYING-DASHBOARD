import logging
from . import bus
from .db import Audit, Session

log = logging.getLogger("audit")


async def record(category: str, message: str, level: str = "info", **detail) -> None:
    async with Session() as s:
        row = Audit(category=category, message=message, level=level, detail=detail or None)
        s.add(row)
        await s.commit()
    getattr(log, "error" if level == "error" else "info")("%s: %s", category, message)
    await bus.publish("audit", row.dict())
