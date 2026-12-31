"""LLM worker process. A slow or failing provider can never hold up the trading process."""
import asyncio, logging

from sqlalchemy import select, update

from . import bus, db
from .db import Analysis, Session
from .llm.service import run

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
for noisy in ("httpx", "httpx2", "anthropic", "websockets"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("worker")


async def main():
    await db.init()
    async with Session() as s:
        await s.execute(update(Analysis).where(Analysis.status == "RUNNING").values(status="FAILED", error="The worker restarted during this run"))
        await s.commit()
    sem, live = asyncio.Semaphore(3), set()

    async def one(aid):
        async with sem:
            try:
                await run(aid)
            except Exception:
                log.exception("analysis %s failed", aid)
    log.info("worker ready")
    while True:
        try:
            job = await bus.redis().brpop(bus.JOBS, timeout=2)
            if job:
                t = asyncio.create_task(one(int(job[1])))
                live.add(t)
                t.add_done_callback(live.discard)
        except Exception as e:
            log.warning("queue unavailable: %s", e)
            await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main())
