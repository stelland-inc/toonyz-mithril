"""Audit P2.1 (PERF-18, PERF-09): distributed, fair, atomic provider limits for RC3.

The existing ``distributed_rate_limit`` counts its slots and then adds one, in two calls. Two workers
can both see a free slot and both take it. It also evicts any slot older than five minutes, which a
long Seedance render outlives, and it serves whoever polls first.

Here one Lua script does the whole acquire atomically:
- **expiry:** expired holders are dropped (a holder's score is its expiry; a heartbeat refreshes it);
- **fairness:** the caller joins the waiters, ranked first by how many slots its project was served
  this hour, then by when it joined. It takes a slot only when it is among the first ``free``
  waiters, so projects take turns;
- **stale waiters:** a waiter that stopped asking for 30 s is dropped.

Limits are named. ``seedance.inflight`` counts clips rendering at Seedance. A clip waiting for a
slot is shown as ``queued_for_provider``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable

logger = logging.getLogger(__name__)

PREFIX = "mithril:rc3:limit"
WAITER_STALE_SEC = 30

_ACQUIRE = """
local holders, waiters, seen, served = KEYS[1], KEYS[2], KEYS[3], KEYS[4]
local limit, holder, project = tonumber(ARGV[1]), ARGV[2], ARGV[3]
local now, ttl, stale = tonumber(ARGV[4]), tonumber(ARGV[5]), tonumber(ARGV[6])
redis.call('ZREMRANGEBYSCORE', holders, '-inf', now)
if redis.call('ZSCORE', holders, holder) then
  redis.call('ZADD', holders, now + ttl, holder)
  return 1
end
local old = redis.call('ZRANGEBYSCORE', seen, '-inf', now - stale)
for _, w in ipairs(old) do
  redis.call('ZREM', waiters, w)
  redis.call('ZREM', seen, w)
end
if not redis.call('ZSCORE', waiters, holder) then
  local count = tonumber(redis.call('HGET', served, project) or '0')
  redis.call('ZADD', waiters, count * 10000000000 + now, holder)
end
redis.call('ZADD', seen, now, holder)
local free = limit - redis.call('ZCARD', holders)
if free <= 0 then return 0 end
local rank = redis.call('ZRANK', waiters, holder)
if rank and rank < free then
  redis.call('ZADD', holders, now + ttl, holder)
  redis.call('ZREM', waiters, holder)
  redis.call('ZREM', seen, holder)
  redis.call('HINCRBY', served, project, 1)
  redis.call('EXPIRE', served, 3600)
  return 1
end
return 0
"""

_RELEASE = """
redis.call('ZREM', KEYS[1], ARGV[1])
redis.call('ZREM', KEYS[2], ARGV[1])
redis.call('ZREM', KEYS[3], ARGV[1])
return 1
"""

_HEARTBEAT = """
if redis.call('ZSCORE', KEYS[1], ARGV[1]) then
  redis.call('ZADD', KEYS[1], tonumber(ARGV[2]), ARGV[1])
  return 1
end
return 0
"""


def keys(name: str) -> list[str]:
    base = f"{PREFIX}:{name}"
    return [f"{base}:holders", f"{base}:waiters", f"{base}:seen", f"{base}:served"]


async def acquire(redis, name: str, limit: int, holder: str, project: str, ttl: float, now: float | None = None) -> bool:
    """One atomic attempt: True when ``holder`` now holds a slot of ``name``."""
    now = time.time() if now is None else now
    result = await redis.eval(_ACQUIRE, 4, *keys(name), limit, holder, project, now, ttl, WAITER_STALE_SEC)
    return int(result) == 1


async def release(redis, name: str, holder: str) -> None:
    await redis.eval(_RELEASE, 3, *keys(name)[:3], holder)


async def heartbeat(redis, name: str, holder: str, ttl: float, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    return int(await redis.eval(_HEARTBEAT, 1, keys(name)[0], holder, now + ttl)) == 1


async def holders(redis, name: str) -> int:
    return int(await redis.zcount(keys(name)[0], time.time(), "+inf"))


@contextlib.asynccontextmanager
async def slot(
    name: str, limit: int, holder: str, project: str, *, ttl: float = 120.0, poll: float = 2.0,
    on_wait: Callable[[], Awaitable[None]] | None = None, redis=None,
) -> AsyncIterator[None]:
    """Hold one slot of ``name`` while the body runs: wait fairly, keep it alive, release it.

    ``on_wait`` runs once, the first time the caller has to wait (to show ``queued_for_provider``).
    A Redis outage never blocks the work: it runs without the slot and the failure is logged.
    """
    if redis is None:
        from app.core.rate_limiter import get_redis

        redis = get_redis()
    try:
        waited = False
        while not await acquire(redis, name, limit, holder, project, ttl):
            if not waited and on_wait is not None:
                waited = True
                await on_wait()
            await asyncio.sleep(poll)
    except Exception:
        logger.warning("[LIMITS] could not take a %s slot for %s; running without it", name, holder, exc_info=True)
        yield
        return

    stop = asyncio.Event()

    async def beat() -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), ttl / 3)
            except TimeoutError:
                with contextlib.suppress(Exception):
                    await heartbeat(redis, name, holder, ttl)

    task = asyncio.create_task(beat())
    try:
        yield
    finally:
        stop.set()
        with contextlib.suppress(Exception):
            await task
        try:
            await release(redis, name, holder)
        except Exception:
            logger.warning("[LIMITS] could not release the %s slot of %s (it expires)", name, holder, exc_info=True)
