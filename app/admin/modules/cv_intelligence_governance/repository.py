from uuid import UUID
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.models.audit import AuditLog
from app.shared.models.candidate import CandidateProfile
from app.shared.models.cv_analysis import CandidateCvAnalysis
from app.shared.models.user import User


class CvIntelligenceGovernanceRepository:
    @staticmethod
    async def get_telemetry_summary(db: AsyncSession) -> dict:
        total_analyzed = (await db.execute(select(func.count(CandidateCvAnalysis.id)))).scalar_one()
        unreadable_count = (
            await db.execute(
                select(func.count(CandidateCvAnalysis.id)).where(CandidateCvAnalysis.is_readable.is_(False))
            )
        ).scalar_one()
        avg_quality = (
            await db.execute(
                select(func.avg(CandidateCvAnalysis.quality_score)).where(
                    CandidateCvAnalysis.is_readable.is_(True)
                )
            )
        ).scalar_one()
        avg_match = (
            await db.execute(
                select(func.avg(CandidateProfile.cv_match_score)).where(
                    CandidateProfile.cv_match_score.is_not(None)
                )
            )
        ).scalar_one()
        sync_commits = (
            await db.execute(
                select(func.count(AuditLog.id)).where(AuditLog.action == "CANDIDATE_CV_SYNC_APPLIED")
            )
        ).scalar_one()

        return {
            "total_analyzed_cvs": total_analyzed,
            "unreadable_cv_count": unreadable_count,
            "average_quality_score": round(float(avg_quality), 2) if avg_quality is not None else None,
            "average_match_percentage": round(float(avg_match), 1) if avg_match is not None else None,
            "total_sync_commits_logged": sync_commits,
        }

    @staticmethod
    async def list_analyses(
        db: AsyncSession,
        is_readable: bool | None = None,
        max_quality: float | None = None,
        max_match: int | None = None,
        search: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[tuple[CandidateCvAnalysis, CandidateProfile, User]], int]:
        filters = []
        if is_readable is not None:
            filters.append(CandidateCvAnalysis.is_readable.is_(is_readable))
        if max_quality is not None:
            filters.append(CandidateCvAnalysis.quality_score <= max_quality)
        if max_match is not None:
            filters.append(CandidateProfile.cv_match_score <= max_match)
        if search:
            term = f"%{search.strip()}%"
            filters.append(
                or_(
                    CandidateProfile.full_name.ilike(term),
                    User.email.ilike(term),
                    CandidateProfile.cv_filename.ilike(term),
                    CandidateCvAnalysis.cv_sha256.ilike(term),
                )
            )

        count_stmt = (
            select(func.count(CandidateCvAnalysis.id))
            .join(CandidateProfile, CandidateProfile.id == CandidateCvAnalysis.candidate_profile_id)
            .join(User, User.id == CandidateProfile.user_id)
            .where(*filters)
        )
        total = (await db.execute(count_stmt)).scalar_one()

        stmt = (
            select(CandidateCvAnalysis, CandidateProfile, User)
            .join(CandidateProfile, CandidateProfile.id == CandidateCvAnalysis.candidate_profile_id)
            .join(User, User.id == CandidateProfile.user_id)
            .where(*filters)
            .order_by(CandidateCvAnalysis.analyzed_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = list((await db.execute(stmt)).all())
        return rows, total

    @staticmethod
    async def get_analysis_by_profile_id(
        db: AsyncSession, profile_id: UUID
    ) -> tuple[CandidateCvAnalysis, CandidateProfile, User] | None:
        stmt = (
            select(CandidateCvAnalysis, CandidateProfile, User)
            .join(CandidateProfile, CandidateProfile.id == CandidateCvAnalysis.candidate_profile_id)
            .join(User, User.id == CandidateProfile.user_id)
            .where(CandidateProfile.id == profile_id)
        )
        row = (await db.execute(stmt)).first()
        return (row[0], row[1], row[2]) if row else None