from uuid import UUID
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.redis import cache_get_json, cache_set_json
from app.shared.models.application import JobApplication
from app.shared.models.company import Company
from app.shared.models.job import Job
from app.shared.models.user import User

JOB_GOV_TELEMETRY_KEY = "admin:job_gov:telemetry"


class AdminJobModerationRepository:
    @staticmethod
    async def get_telemetry(db: AsyncSession) -> dict:
        cached = await cache_get_json(JOB_GOV_TELEMETRY_KEY)
        if cached is not None:
            return cached

        rows = (
            await db.execute(select(Job.status, func.count(Job.id)).group_by(Job.status))
        ).all()
        counts = {status_val: cnt for status_val, cnt in rows}
        payload = {
            "pending_review_count": counts.get("PENDING_REVIEW", 0),
            "published_live_count": counts.get("PUBLISHED", 0),
            "draft_count": counts.get("DRAFT", 0),
            "rejected_count": counts.get("REJECTED", 0),
            "paused_or_closed_count": counts.get("PAUSED", 0) + counts.get("CLOSED", 0),
            "suspended_count": counts.get("SUSPENDED", 0),
        }
        await cache_set_json(JOB_GOV_TELEMETRY_KEY, payload, ttl_seconds=45)
        return payload

    @staticmethod
    async def list_jobs(
        db: AsyncSession,
        status: str | None = None,
        hiring_account_type: str | None = None,
        company_id: UUID | None = None,
        search: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        filters = []
        if status:
            filters.append(Job.status == status)
        if hiring_account_type:
            filters.append(Job.hiring_account_type == hiring_account_type)
        if company_id:
            filters.append(Job.company_id == company_id)
        if search:
            term = f"%{search.strip()}%"
            filters.append(
                or_(
                    Job.job_title.ilike(term),
                    Job.job_location.ilike(term),
                    Company.name.ilike(term),
                )
            )

        count_stmt = (
            select(func.count(Job.id))
            .join(Company, Company.id == Job.company_id)
            .where(*filters)
        )
        total = (await db.execute(count_stmt)).scalar_one()

        stmt = (
            select(Job)
            .join(Company, Company.id == Job.company_id)
            .options(selectinload(Job.company), selectinload(Job.client_company))
            .where(*filters)
            .order_by(Job.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
        jobs = list((await db.execute(stmt)).scalars().all())
        return jobs, total

    @staticmethod
    async def get_job_with_poster(
        db: AsyncSession, job_id: UUID
    ) -> tuple[Job, str | None] | None:
        stmt = (
            select(Job, User.email)
            .outerjoin(User, User.id == Job.created_by_user_id)
            .options(selectinload(Job.company), selectinload(Job.client_company))
            .where(Job.id == job_id)
        )
        row = (await db.execute(stmt)).first()
        return (row[0], row[1]) if row else None

    @staticmethod
    async def get_job_ats_pipeline_snapshot(db: AsyncSession, job_id: UUID) -> dict:
        rows = (
            await db.execute(
                select(JobApplication.status, func.count(JobApplication.id))
                .where(JobApplication.job_id == job_id)
                .group_by(JobApplication.status)
            )
        ).all()
        counts = {st: cnt for st, cnt in rows}
        avg_match = (
            await db.execute(
                select(func.avg(JobApplication.ai_match_score)).where(JobApplication.job_id == job_id)
            )
        ).scalar_one()

        return {
            "total_applications": sum(counts.values()),
            "applied_count": counts.get("APPLIED", 0),
            "viewed_count": counts.get("VIEWED", 0),
            "shortlisted_count": counts.get("SHORTLISTED", 0),
            "interview_scheduled_count": counts.get("INTERVIEW_SCHEDULED", 0),
            "offered_count": counts.get("OFFERED", 0),
            "hired_count": counts.get("HIRED", 0),
            "rejected_count": counts.get("REJECTED", 0),
            "withdrawn_count": counts.get("WITHDRAWN", 0),
            "average_ai_match_score": round(float(avg_match), 1) if avg_match is not None else None,
        }