from uuid import UUID
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.shared.models.application import JobApplication
from app.shared.models.candidate import CandidateProfile
from app.shared.models.job import Job
from app.shared.models.user import User


class ApplicationRepository:
    @staticmethod
    async def get_existing_application(
        db: AsyncSession, job_id: UUID, candidate_profile_id: UUID
    ) -> JobApplication | None:
        stmt = select(JobApplication).where(
            JobApplication.job_id == job_id,
            JobApplication.candidate_profile_id == candidate_profile_id,
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def list_candidate_applications(
        db: AsyncSession,
        candidate_profile_id: UUID,
        status: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[JobApplication], int]:
        filters = [JobApplication.candidate_profile_id == candidate_profile_id]
        if status:
            filters.append(JobApplication.status == status)

        total = (
            await db.execute(select(func.count(JobApplication.id)).where(*filters))
        ).scalar_one()
        stmt = (
            select(JobApplication)
            .options(
                selectinload(JobApplication.job).selectinload(Job.company),
                selectinload(JobApplication.job).selectinload(Job.client_company),
                selectinload(JobApplication.events),
            )
            .where(*filters)
            .order_by(JobApplication.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await db.execute(stmt)).scalars().all()), total

    @staticmethod
    async def get_candidate_application_detail(
        db: AsyncSession, application_id: UUID, candidate_profile_id: UUID
    ) -> JobApplication | None:
        stmt = (
            select(JobApplication)
            .options(
                selectinload(JobApplication.job).selectinload(Job.company),
                selectinload(JobApplication.job).selectinload(Job.client_company),
                selectinload(JobApplication.events),
            )
            .where(
                JobApplication.id == application_id,
                JobApplication.candidate_profile_id == candidate_profile_id,
            )
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def list_job_applicants_for_employer(
        db: AsyncSession,
        job_id: UUID,
        company_id: UUID,
        status: str | None = None,
        sort_by: str = "ai_match_score",
        limit: int = 25,
        offset: int = 0,
        include_full_profile: bool = False,
    ) -> tuple[list[tuple[JobApplication, CandidateProfile, User]], int]:
        filters = [
            JobApplication.job_id == job_id,
            JobApplication.company_id == company_id,
        ]
        if status:
            filters.append(JobApplication.status == status)

        total = (
            await db.execute(select(func.count(JobApplication.id)).where(*filters))
        ).scalar_one()

        order_col = (
            JobApplication.ai_match_score.desc()
            if sort_by == "ai_match_score"
            else JobApplication.applied_at.desc()
        )
        profile_options = [
            selectinload(CandidateProfile.skills),
            selectinload(CandidateProfile.experiences),
        ]
        if include_full_profile:
            profile_options.append(selectinload(CandidateProfile.educations))

        stmt = (
            select(JobApplication, CandidateProfile, User)
            .join(
                CandidateProfile,
                CandidateProfile.id == JobApplication.candidate_profile_id,
            )
            .join(User, User.id == CandidateProfile.user_id)
            .options(*profile_options)
            .where(*filters)
            .order_by(order_col, JobApplication.applied_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = list((await db.execute(stmt)).all())
        return [(r[0], r[1], r[2]) for r in rows], total

    @staticmethod
    async def get_employer_application_detail(
        db: AsyncSession, application_id: UUID, company_id: UUID
    ) -> tuple[JobApplication, CandidateProfile, User] | None:
        stmt = (
            select(JobApplication, CandidateProfile, User)
            .join(
                CandidateProfile,
                CandidateProfile.id == JobApplication.candidate_profile_id,
            )
            .join(User, User.id == CandidateProfile.user_id)
            .options(
                selectinload(JobApplication.job).selectinload(Job.company),
                selectinload(JobApplication.job).selectinload(Job.client_company),
                selectinload(JobApplication.events),
                selectinload(CandidateProfile.skills),
                selectinload(CandidateProfile.experiences),
                selectinload(CandidateProfile.educations),
            )
            .where(
                JobApplication.id == application_id,
                JobApplication.company_id == company_id,
            )
        )
        row = (await db.execute(stmt)).first()
        return (row[0], row[1], row[2]) if row else None