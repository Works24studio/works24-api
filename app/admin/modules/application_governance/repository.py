from uuid import UUID
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.redis import cache_get_json, cache_set_json
from app.shared.models.application import JobApplication
from app.shared.models.candidate import CandidateProfile
from app.shared.models.company import Company
from app.shared.models.job import Job
from app.shared.models.user import User

TELEMETRY_CACHE_KEY = "admin:app_gov:telemetry"


class AdminApplicationGovernanceRepository:
    @staticmethod
    async def get_telemetry(db: AsyncSession) -> dict:
        cached = await cache_get_json(TELEMETRY_CACHE_KEY)
        if cached is not None:
            return cached

        rows = (
            await db.execute(
                select(JobApplication.status, func.count(JobApplication.id)).group_by(JobApplication.status)
            )
        ).all()
        counts = {st: cnt for st, cnt in rows}
        total = sum(counts.values())

        avg_match = (await db.execute(select(func.avg(JobApplication.ai_match_score)))).scalar_one()

        payload = {
            "total_applications": total,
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
        await cache_set_json(TELEMETRY_CACHE_KEY, payload, ttl_seconds=60)
        return payload

    @staticmethod
    async def list_applications(
        db: AsyncSession,
        status: str | None = None,
        company_id: UUID | None = None,
        job_id: UUID | None = None,
        min_match_score: int | None = None,
        search: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[tuple[JobApplication, CandidateProfile, User]], int]:
        filters = []
        if status:
            filters.append(JobApplication.status == status)
        if company_id:
            filters.append(JobApplication.company_id == company_id)
        if job_id:
            filters.append(JobApplication.job_id == job_id)
        if min_match_score is not None:
            filters.append(JobApplication.ai_match_score >= min_match_score)
        if search:
            term = f"%{search.strip()}%"
            filters.append(
                or_(
                    CandidateProfile.full_name.ilike(term),
                    User.email.ilike(term),
                    Job.job_title.ilike(term),
                    Company.name.ilike(term),
                )
            )

        count_stmt = (
            select(func.count(JobApplication.id))
            .join(Job, Job.id == JobApplication.job_id)
            .join(Company, Company.id == JobApplication.company_id)
            .join(CandidateProfile, CandidateProfile.id == JobApplication.candidate_profile_id)
            .join(User, User.id == CandidateProfile.user_id)
            .where(*filters)
        )
        total = (await db.execute(count_stmt)).scalar_one()

        stmt = (
            select(JobApplication, CandidateProfile, User)
            .join(Job, Job.id == JobApplication.job_id)
            .join(Company, Company.id == JobApplication.company_id)
            .join(CandidateProfile, CandidateProfile.id == JobApplication.candidate_profile_id)
            .join(User, User.id == CandidateProfile.user_id)
            .options(
                selectinload(JobApplication.job).selectinload(Job.company),
                selectinload(JobApplication.job).selectinload(Job.client_company),
            )
            .where(*filters)
            .order_by(JobApplication.applied_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = list((await db.execute(stmt)).all())
        return [(r[0], r[1], r[2]) for r in rows], total

    @staticmethod
    async def get_application_detail(
        db: AsyncSession, application_id: UUID
    ) -> tuple[JobApplication, CandidateProfile, User] | None:
        stmt = (
            select(JobApplication, CandidateProfile, User)
            .join(CandidateProfile, CandidateProfile.id == JobApplication.candidate_profile_id)
            .join(User, User.id == CandidateProfile.user_id)
            .options(
                selectinload(JobApplication.job).selectinload(Job.company),
                selectinload(JobApplication.job).selectinload(Job.client_company),
                selectinload(JobApplication.events),
            )
            .where(JobApplication.id == application_id)
        )
        row = (await db.execute(stmt)).first()
        return (row[0], row[1], row[2]) if row else None