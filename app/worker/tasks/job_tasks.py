from datetime import date, datetime, timezone
import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.celery_app import celery_app
from app.core.audit import log_audit_event
from app.core.redis import cache_delete_pattern
from app.shared.models.job import Job
from app.worker.db_runner import redis_distributed_lock, run_async_task

logger = logging.getLogger(__name__)


async def _expire_jobs_coro(db: AsyncSession) -> dict:
    async with redis_distributed_lock("auto_expire_past_deadline_jobs", ttl_seconds=600) as acquired:
        if not acquired:
            return {"status": "skipped_locked"}

        today = date.today()
        stmt = (
            select(Job)
            .where(
                Job.status == "PUBLISHED",
                Job.application_deadline.is_not(None),
                Job.application_deadline < today,
            )
            .limit(500)
        )
        expired_jobs = list((await db.execute(stmt)).scalars().all())
        if not expired_jobs:
            return {"status": "ok", "expired_count": 0}

        now = datetime.now(timezone.utc)
        affected_companies = set()
        for job in expired_jobs:
            job.status = "CLOSED"
            job.updated_at = now
            affected_companies.add(job.company_id)
            await log_audit_event(
                db=db,
                actor_user_id=None,
                action="SYSTEM_JOB_AUTO_EXPIRED",
                resource_type="JOB",
                resource_id=job.id,
            )

        await db.commit()

        await cache_delete_pattern("public:jobs:*")
        await cache_delete_pattern("candidate:ai_match:*")
        await cache_delete_pattern("admin:job_gov:*")
        for cid in affected_companies:
            await cache_delete_pattern(f"employer:jobs:{cid}:*")

        logger.info("Auto-expired %s past-deadline jobs.", len(expired_jobs))
        return {"status": "ok", "expired_count": len(expired_jobs)}


@celery_app.task(name="app.worker.tasks.job_tasks.auto_expire_past_deadline_jobs")
def auto_expire_past_deadline_jobs() -> dict:
    return run_async_task(_expire_jobs_coro)