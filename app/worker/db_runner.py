import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from typing import TypeVar

import redis.asyncio as aioredis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings

logger = logging.getLogger(__name__)
T = TypeVar("T")

MAX_QUEUE_DEPTH = 5000  # Anti-overload ceiling per Celery Redis queue


def run_async_task(coro_factory: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """
    Executes an async database coroutine inside a synchronous Celery worker process
    using a dedicated NullPool AsyncEngine (prevents cross-event-loop connection errors).
    """

    async def _runner() -> T:
        engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool, future=True, echo=False,
    pool_pre_ping=True,
    pool_recycle=300,
    pool_size=5,
    max_overflow=10,)
        session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with session_factory() as session:
                return await coro_factory(session)
        finally:
            await engine.dispose()

    return asyncio.run(_runner())


@asynccontextmanager
async def redis_distributed_lock(lock_name: str, ttl_seconds: int = 300):
    """
    Acquires an atomic Redis SET NX lock so periodic Celery Beat jobs
    never run concurrently across multiple worker replicas.
    """
    client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    token = str(uuid.uuid4())
    key = f"lock:celery:{lock_name}"
    acquired = False
    try:
        acquired = bool(await client.set(key, token, nx=True, ex=ttl_seconds))
        yield acquired
    finally:
        if acquired:
            # Release only if we still own the lock token
            lua_release = """
            if redis.call("get", KEYS[1]) == ARGV[1] then
                return redis.call("del", KEYS[1])
            else
                return 0
            end
            """
            try:
                await client.eval(lua_release, 1, key, token)
            except Exception:
                pass
        await client.aclose()


async def check_queue_backpressure(queue_name: str = "notifications") -> bool:
    """Returns True if queue depth is safe; False if overloaded (> MAX_QUEUE_DEPTH)."""
    client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        depth = await client.llen(queue_name)
        if depth >= MAX_QUEUE_DEPTH:
            logger.error("Queue '%s' overloaded (depth=%s >= %s). Shedding load.", queue_name, depth, MAX_QUEUE_DEPTH)
            return False
        return True
    except Exception:
        return True
    finally:
        await client.aclose()