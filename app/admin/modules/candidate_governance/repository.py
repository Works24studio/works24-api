from uuid import UUID
from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.shared.models.audit import AuditLog
from app.shared.models.candidate import CandidateProfile, CandidateSkill
from app.shared.models.cv_analysis import CandidateCvAnalysis
from app.shared.models.user import User


class CandidateGovernanceRepository:
    @staticmethod
    async def list_candidates(
        db: AsyncSession,
        profile_status: str | None = None,
        experience_mode: str | None = None,
        account_status: str | None = None,
        city: str | None = None,
        min_completeness: int | None = None,
        has_cv: bool | None = None,
        search: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[tuple[CandidateProfile, User]], int]:
        filters = []
        if profile_status:
            filters.append(CandidateProfile.profile_status == profile_status)
        if experience_mode:
            filters.append(CandidateProfile.experience_mode == experience_mode)
        if account_status:
            filters.append(User.account_status == account_status)
        if city:
            filters.append(CandidateProfile.current_city.ilike(f"%{city.strip()}%"))
        if min_completeness is not None:
            filters.append(CandidateProfile.completeness_score >= min_completeness)
        if has_cv is True:
            filters.append(CandidateProfile.cv_public_id.is_not(None))
        elif has_cv is False:
            filters.append(CandidateProfile.cv_public_id.is_(None))

        if search:
            term = f"%{search.strip()}%"
            skill_exists = exists(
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
                    User.email.ilike(term),
                    User.phone.ilike(term),
                    CandidateProfile.headline.ilike(term),
                    skill_exists,
                )
            )

        total_stmt = (
            select(func.count(CandidateProfile.id))
            .join(User, User.id == CandidateProfile.user_id)
            .where(*filters)
        )
        total = (await db.execute(total_stmt)).scalar_one()

        stmt = (
            select(CandidateProfile, User)
            .join(User, User.id == CandidateProfile.user_id)
            .where(*filters)
            .order_by(CandidateProfile.profile_updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = list((await db.execute(stmt)).all())
        return rows, total

    @staticmethod
    async def get_candidate_with_user(
        db: AsyncSession, profile_id: UUID
    ) -> tuple[CandidateProfile, User] | None:
        stmt = (
            select(CandidateProfile, User)
            .join(User, User.id == CandidateProfile.user_id)
            .options(
                selectinload(CandidateProfile.experiences),
                selectinload(CandidateProfile.projects),
                selectinload(CandidateProfile.educations),
                selectinload(CandidateProfile.skills),
                selectinload(CandidateProfile.certifications),
            )
            .where(CandidateProfile.id == profile_id)
        )
        row = (await db.execute(stmt)).first()
        return (row[0], row[1]) if row else None

    @staticmethod
    async def get_latest_cv_analysis(
        db: AsyncSession, profile_id: UUID
    ) -> CandidateCvAnalysis | None:
        stmt = select(CandidateCvAnalysis).where(
            CandidateCvAnalysis.candidate_profile_id == profile_id
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def list_candidate_audit_actions(
        db: AsyncSession, profile_id: UUID, user_id: UUID, limit: int = 20
    ) -> list[AuditLog]:
        stmt = (
            select(AuditLog)
            .where(
                or_(
                    AuditLog.resource_id == profile_id,
                    AuditLog.resource_id == user_id,
                )
            )
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
        )
        return list((await db.execute(stmt)).scalars().all())