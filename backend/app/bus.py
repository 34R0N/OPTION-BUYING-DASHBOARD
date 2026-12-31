"""Event fan-out. Redis carries events and LLM jobs between processes; without it, one process does both."""
import asyncio, json, logging, uuid

import redis.asyncio as aioredis

from . import config

log = logging.getLogger("bus")
ORIGIN = uuid.uuid4().hex
CHANNEL, JOBS = "nt:events", "nt:llm-jobs"
_subs: set[asyncio.Queue] = set()
_redis: aioredis.Redis | None = None
state = {"redis": "off" if not config.REDIS_URL else "connecting"}


def redis() -> aioredis.Redis | None:
    global _redis
    if config.REDIS_URL and _redis is None:
        _redis = aioredis.from_url(config.REDIS_URL, decode_responses=True, socket_timeout=None, socket_connect_timeout=3)
    return _redis


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=200)
    _subs.add(q)
    return q


def unsubscribe(q) -> None:
    _subs.discard(q)


def _local(msg: dict) -> None:
    for q in list(_subs):
        if q.full():
            q.get_nowait()      # a slow browser loses old frames, never blocks trading
        q.put_nowait(msg)


async def publish(topic: str, data=None, shared: bool = True) -> None:
    msg = {"topic": topic, "data": data}
    _local(msg)
    r = redis()
    if r and shared:
        try:
            await asyncio.wait_for(r.publish(CHANNEL, json.dumps({**msg, "origin": ORIGIN}, default=str)), 1)
        except Exception as e:
            log.warning("redis publish failed: %s", e)


async def listen() -> None:
    if not redis():
        return
    delay = 1
    while True:
        try:
            async with redis().pubsub() as ps:
                await ps.subscribe(CHANNEL)
                state["redis"], delay = "ok", 1
                async for m in ps.listen():
                    if m["type"] == "message":
                        msg = json.loads(m["data"])
                        if msg.pop("origin", None) != ORIGIN:
                            _local(msg)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            state["redis"] = "down"
            log.warning("redis listener down, retrying in %ss: %s", delay, e)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)
