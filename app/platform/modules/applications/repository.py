from uuid import UUID
from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.shared.models.application import JobApplication
from app.shared.models.candidate import CandidateProfile, CandidateSkill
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
    async def list_company_applicants_talent_pool(
        db: AsyncSession,
        company_id: UUID,
        job_id: UUID | None = None,
        status: str | None = None,
        experience_mode: str | None = None,
        city: str | None = None,
        min_match_score: int | None = None,
        q: str | None = None,
        sort_by: str = "ai_match_score",
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[tuple[JobApplication, CandidateProfile, User, Job]], int, dict[str, int]]:
        """
        Cross-job Talent & Applicant Search for Recruiters:
        Searches all applicants across the company's jobs with full profile summaries and stage counts.
        """
        base_filters = [JobApplication.company_id == company_id]
        if job_id:
            base_filters.append(JobApplication.job_id == job_id)

        # Stage counts across the selected job or entire company
        stage_rows = (
            await db.execute(
                select(JobApplication.status, func.count(JobApplication.id))
                .where(*base_filters)
                .group_by(JobApplication.status)
            )
        ).all()
        stage_counts = {
            "APPLIED": 0,
            "VIEWED": 0,
            "SHORTLISTED": 0,
            "INTERVIEW_SCHEDULED": 0,
            "OFFERED": 0,
            "HIRED": 0,
            "REJECTED": 0,
            "WITHDRAWN": 0,
        }
        for st, cnt in stage_rows:
            stage_counts[st] = int(cnt)

        filters = list(base_filters)
        if status:
            filters.append(JobApplication.status == status)
        if experience_mode:
            filters.append(CandidateProfile.experience_mode == experience_mode)
        if city:
            filters.append(CandidateProfile.current_city.ilike(f"%{city.strip()}%"))
        if min_match_score is not None:
            filters.append(JobApplication.ai_match_score >= min_match_score)
        if q:
            term = f"%{q.strip()}%"
            skill_match = exists(
                select(CandidateSkill.id).where(
                    CandidateSkill.candidate_profile_id == CandidateProfile.id,
                    or_(
                        CandidateSkill.canonical_name.ilike(term),
                        CandidateSkill.raw_name.ilike(term),
                    ),
                )
            )
            filters.append(
                or_(
                    CandidateProfile.full_name.ilike(term),
                    CandidateProfile.headline.ilike(term),
                    CandidateProfile.current_city.ilike(term),
                    User.email.ilike(term),
                    Job.job_title.ilike(term),
                    skill_match,
                )
            )

        total_expr = func.count(JobApplication.id).over().label("total_count")
        order_col = (
            JobApplication.ai_match_score.desc()
            if sort_by == "ai_match_score"
            else JobApplication.applied_at.desc()
        )

        stmt = (
            select(JobApplication, CandidateProfile, User, Job, total_expr)
            .join(CandidateProfile, CandidateProfile.id == JobApplication.candidate_profile_id)
            .join(User, User.id == CandidateProfile.user_id)
            .join(Job, Job.id == JobApplication.job_id)
            .options(
                selectinload(CandidateProfile.skills),
                selectinload(CandidateProfile.experiences),
                selectinload(CandidateProfile.educations),
            )
            .where(*filters)
            .order_by(order_col, JobApplication.applied_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = (await db.execute(stmt)).all()
        if not rows:
            return [], 0, stage_counts
        total = int(rows[0][4])
        return [(r[0], r[1], r[2], r[3]) for r in rows], total, stage_counts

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
            profile_options.extend(
                [
                    selectinload(CandidateProfile.educations),
                    selectinload(CandidateProfile.projects),
                    selectinload(CandidateProfile.certifications),
                ]
            )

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
                selectinload(CandidateProfile.projects),
                selectinload(CandidateProfile.certifications),
            )
            .where(
                JobApplication.id == application_id,
                JobApplication.company_id == company_id,
            )
        )
        row = (await db.execute(stmt)).first()
        return (row[0], row[1], row[2]) if row else None