from datetime import datetime, timedelta, timezone
import logging
from sqlalchemy import delete, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.celery_app import celery_app
from app.shared.models.user import RefreshToken
from app.worker.db_runner import redis_distributed_lock, run_async_task
from app.shared.models.notification import UserNotification
logger = logging.getLogger(__name__)


async def _purge_tokens_coro(db: AsyncSession) -> dict:
    async with redis_distributed_lock("purge_expired_refresh_tokens", ttl_seconds=600) as acquired:
        if not acquired:
            return {"status": "skipped_locked"}

        cutoff = datetime.now(timezone.utc) - timedelta(days=30)
        stmt = delete(RefreshToken).where(
            or_(
                RefreshToken.expires_at < cutoff,
                or_(
                    RefreshToken.revoked_at.is_not(None),
                    RefreshToken.revoked_at < cutoff,
                ),
            )
        )
        res = await db.execute(stmt)
        await db.commit()
        deleted = int(res.rowcount or 0)
        logger.info("Purged %s expired/revoked refresh tokens older than 30 days.", deleted)
        return {"status": "ok", "deleted_tokens": deleted}

async def _purge_old_notifications_coro(db: AsyncSession) -> dict:
    async with redis_distributed_lock("purge_old_notifications", ttl_seconds=600) as acquired:
        if not acquired:
            return {"status": "skipped_locked"}

        now = datetime.now(timezone.utc)
        read_cutoff = now - timedelta(days=30)
        unread_cutoff = now - timedelta(days=90)

        stmt = delete(UserNotification).where(
            or_(
                (UserNotification.is_read.is_(True)) & (UserNotification.created_at < read_cutoff),
                UserNotification.created_at < unread_cutoff,
            )
        )
        res = await db.execute(stmt)
        await db.commit()
        deleted = res.rowcount or 0
        logger.info("Purged %s stale user notifications.", deleted)
        return {"status": "ok", "deleted_notifications": deleted}

@celery_app.task(name="app.worker.tasks.cleanup_tasks.purge_expired_refresh_tokens")
def purge_expired_refresh_tokens() -> dict:
    return run_async_task(_purge_tokens_coro)

def purge_old_notifications() -> dict:
    return run_async_task(_purge_old_notifications_coro)