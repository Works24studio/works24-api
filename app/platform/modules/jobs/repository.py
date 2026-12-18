from datetime import date
from uuid import UUID
from sqlalchemy import String, case, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.platform.modules.jobs.locations import expand_location_terms
from app.shared.models.application import JobApplication
from app.shared.models.company import Company
from app.shared.models.engagement import SavedJob
from app.shared.models.job import AgencyClientCompany, Job


class JobRepository:
    @staticmethod
    async def list_agency_clients(db: AsyncSession, agency_company_id: UUID) -> list[AgencyClientCompany]:
        stmt = (
            select(AgencyClientCompany)
            .where(
                AgencyClientCompany.agency_company_id == agency_company_id,
                AgencyClientCompany.is_active.is_(True),
            )
            .order_by(AgencyClientCompany.client_name.asc())
        )
        return list((await db.execute(stmt)).scalars().all())

    @staticmethod
    async def get_active_agency_client(
        db: AsyncSession, client_id: UUID, agency_company_id: UUID
    ) -> AgencyClientCompany | None:
        stmt = select(AgencyClientCompany).where(
            AgencyClientCompany.id == client_id,
            AgencyClientCompany.agency_company_id == agency_company_id,
            AgencyClientCompany.is_active.is_(True),
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_employer_job(db: AsyncSession, job_id: UUID, company_id: UUID) -> Job | None:
        stmt = (
            select(Job)
            .options(selectinload(Job.company), selectinload(Job.client_company))
            .where(Job.id == job_id, Job.company_id == company_id)
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_employer_job_status_counts(db: AsyncSession, company_id: UUID) -> dict[str, int]:
        rows = (
            await db.execute(
                select(Job.status, func.count(Job.id))
                .where(Job.company_id == company_id)
                .group_by(Job.status)
            )
        ).all()
        counts = {
            "DRAFT": 0,
            "PENDING_REVIEW": 0,
            "PUBLISHED": 0,
            "REJECTED": 0,
            "PAUSED": 0,
            "CLOSED": 0,
        }
        for st, cnt in rows:
            counts[st] = int(cnt)
        return counts

    @staticmethod
    async def list_employer_jobs(
        db: AsyncSession,
        company_id: UUID,
        status: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        filters = [Job.company_id == company_id]
        if status:
            filters.append(Job.status == status)

        total_expr = func.count(Job.id).over().label("total_count")
        stmt = (
            select(Job, total_expr)
            .options(selectinload(Job.company), selectinload(Job.client_company))
            .where(*filters)
            .order_by(Job.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = (await db.execute(stmt)).all()
        if not rows:
            return [], 0
        total = int(rows[0][1])
        return [r[0] for r in rows], total

    @staticmethod
    async def search_public_published_jobs(
        db: AsyncSession,
        q: str | None = None,
        location: str | None = None,
        state: str | None = None,
        workplace_type: str | None = None,
        experience_range: str | None = None,
        department: str | None = None,
        employment_type: str | None = None,
        min_salary_lpa: float | None = None,
        sort_by: str = "relevance",
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        today = date.today()
        filters = [
            Job.status == "PUBLISHED",
            or_(Job.application_deadline.is_(None), Job.application_deadline >= today),
        ]

        q_clean = (q or "").strip()
        if q_clean:
            term = f"%{q_clean}%"
            filters.append(
                or_(
                    Job.job_title.ilike(term),
                    Job.department.ilike(term),
                    cast(Job.target_skills, String).ilike(term),
                    Company.name.ilike(term),
                    Job.job_description.ilike(term),
                )
            )

        loc_clean = (location or "").strip()
        if loc_clean.lower() == "remote":
            filters.append(Job.workplace_type == "REMOTE")
        else:
            expanded_terms = expand_location_terms(location=loc_clean or None, state=state)
            if expanded_terms:
                loc_clauses = [Job.job_location.ilike(f"%{t}%") for t in expanded_terms]
                if workplace_type != "ONSITE":
                    loc_clauses.append(Job.workplace_type == "REMOTE")
                filters.append(or_(*loc_clauses))

        if workplace_type:
            filters.append(Job.workplace_type == workplace_type)
        if experience_range:
            filters.append(Job.experience_range == experience_range)
        if department:
            filters.append(Job.department == department)
        if employment_type:
            filters.append(Job.employment_type == employment_type)
        if min_salary_lpa is not None:
            filters.append(Job.salary_max_lpa >= min_salary_lpa)

        order_clauses = []
        if sort_by == "salary_high":
            order_clauses.append(Job.salary_max_lpa.desc().nullslast())
        elif sort_by == "relevance" and q_clean:
            term = f"%{q_clean}%"
            relevance_rank = case(
                (Job.job_title.ilike(term), 3),
                (cast(Job.target_skills, String).ilike(term), 2),
                (Company.name.ilike(term), 1),
                else_=0,
            )
            order_clauses.append(relevance_rank.desc())

        order_clauses.extend([Job.published_at.desc().nullslast(), Job.created_at.desc()])

        total_expr = func.count(Job.id).over().label("total_count")
        stmt = (
            select(Job, total_expr)
            .join(Company, Company.id == Job.company_id)
            .options(selectinload(Job.company), selectinload(Job.client_company))
            .where(*filters)
            .order_by(*order_clauses)
            .limit(limit)
            .offset(offset)
        )
        rows = (await db.execute(stmt)).all()
        if not rows:
            return [], 0
        total = int(rows[0][1])
        return [r[0] for r in rows], total

    @staticmethod
    async def get_public_job_by_id(db: AsyncSession, job_id: UUID) -> Job | None:
        today = date.today()
        stmt = (
            select(Job)
            .options(selectinload(Job.company), selectinload(Job.client_company))
            .where(
                Job.id == job_id,
                Job.status == "PUBLISHED",
                or_(Job.application_deadline.is_(None), Job.application_deadline >= today),
            )
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_candidate_job_flags(
        db: AsyncSession, candidate_profile_id: UUID, job_ids: list[UUID]
    ) -> tuple[set[UUID], set[UUID]]:
        if not job_ids:
            return set(), set()

        saved_ids = set(
            (
                await db.execute(
                    select(SavedJob.job_id).where(
                        SavedJob.candidate_profile_id == candidate_profile_id,
                        SavedJob.job_id.in_(job_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        applied_ids = set(
            (
                await db.execute(
                    select(JobApplication.job_id).where(
                        JobApplication.candidate_profile_id == candidate_profile_id,
                        JobApplication.job_id.in_(job_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        return saved_ids, applied_ids