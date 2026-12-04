from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.shared.models.candidate import CandidateProfile


class CandidateRepository:
    @staticmethod
    async def get_profile_by_user_id(db: AsyncSession, user_id: UUID) -> CandidateProfile | None:
        stmt = (
            select(CandidateProfile)
            .options(
                selectinload(CandidateProfile.experiences),
                selectinload(CandidateProfile.projects),
                selectinload(CandidateProfile.educations),
                selectinload(CandidateProfile.skills),
                selectinload(CandidateProfile.certifications),
            )
            .where(CandidateProfile.user_id == user_id)
        )
        return (await db.execute(stmt)).scalar_one_or_none()