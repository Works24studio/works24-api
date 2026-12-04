from datetime import date
from uuid import UUID
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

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
    async def get_employer_job(db: AsyncSession, job_id: UUID, company_id: UUID) -> Job | None:
        stmt = (
            select(Job)
            .options(selectinload(Job.company), selectinload(Job.client_company))
            .where(Job.id == job_id, Job.company_id == company_id)
        )
        return (await db.execute(stmt)).scalar_one_or_none()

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

        total = (await db.execute(select(func.count(Job.id)).where(*filters))).scalar_one()
        stmt = (
            select(Job)
            .options(selectinload(Job.company), selectinload(Job.client_company))
            .where(*filters)
            .order_by(Job.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await db.execute(stmt)).scalars().all()), total

    @staticmethod
    async def search_public_published_jobs(
        db: AsyncSession,
        q: str | None = None,
        location: str | None = None,
        workplace_type: str | None = None,
        experience_range: str | None = None,
        department: str | None = None,
        employment_type: str | None = None,
        min_salary_lpa: float | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        today = date.today()
        filters = [
            Job.status == "PUBLISHED",
            or_(Job.application_deadline.is_(None), Job.application_deadline >= today),
        ]
        if q:
            term = f"%{q.strip()}%"
            filters.append(
                or_(
                    Job.job_title.ilike(term),
                    Job.job_description.ilike(term),
                    Job.department.ilike(term),
                )
            )
        if location:
            loc_term = f"%{location.strip()}%"
            filters.append(
                or_(
                    Job.job_location.ilike(loc_term),
                    Job.workplace_type == "REMOTE",
                )
            )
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

        total = (await db.execute(select(func.count(Job.id)).where(*filters))).scalar_one()
        stmt = (
            select(Job)
            .options(selectinload(Job.company), selectinload(Job.client_company))
            .where(*filters)
            .order_by(Job.published_at.desc().nullslast(), Job.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await db.execute(stmt)).scalars().all()), total

    @staticmethod
    async def get_public_job_by_id(db: AsyncSession, job_id: UUID) -> Job | None:
        stmt = (
            select(Job)
            .options(selectinload(Job.company), selectinload(Job.client_company))
            .where(Job.id == job_id, Job.status == "PUBLISHED")
        )
        return (await db.execute(stmt)).scalar_one_or_none()