from uuid import UUID
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import cache_delete, cache_get_json, cache_set_json
from app.shared.models.audit import AuditLog
from app.shared.models.candidate import CandidateProfile
from app.shared.models.cv_analysis import CandidateCvAnalysis
from app.shared.models.user import User

TELEMETRY_CACHE_KEY = "admin:cv_gov:telemetry"


class CvIntelligenceGovernanceRepository:
    @staticmethod
    async def invalidate_telemetry_cache() -> None:
        await cache_delete(TELEMETRY_CACHE_KEY)

    @staticmethod
    async def get_telemetry_summary(db: AsyncSession) -> dict:
        cached = await cache_get_json(TELEMETRY_CACHE_KEY)
        if cached:
            return cached

        # Single-pass aggregation across CandidateCvAnalysis + CandidateProfile
        agg_stmt = (
            select(
                func.count(CandidateCvAnalysis.id).label("total_analyzed"),
                func.coalesce(
                    func.sum(case((CandidateCvAnalysis.is_readable.is_(False), 1), else_=0)),
                    0,
                ).label("unreadable_count"),
                func.avg(
                    case(
                        (CandidateCvAnalysis.is_readable.is_(True), CandidateCvAnalysis.quality_score),
                        else_=None,
                    )
                ).label("avg_quality"),
                func.avg(CandidateProfile.cv_match_score).label("avg_match"),
            )
            .select_from(CandidateCvAnalysis)
            .join(CandidateProfile, CandidateProfile.id == CandidateCvAnalysis.candidate_profile_id)
        )
        agg_row = (await db.execute(agg_stmt)).one()

        sync_commits = (
            await db.execute(
                select(func.count(AuditLog.id)).where(AuditLog.action == "CANDIDATE_CV_SYNC_APPLIED")
            )
        ).scalar_one()

        avg_q = round(float(agg_row.avg_quality), 2) if agg_row.avg_quality is not None else None
        payload = {
            "total_analyzed_cvs": int(agg_row.total_analyzed or 0),
            "unreadable_cv_count": int(agg_row.unreadable_count or 0),
            "average_quality_score": avg_q,
            "average_pulse_score_100": int(round(avg_q * 10)) if avg_q is not None else None,
            "average_match_percentage": (
                round(float(agg_row.avg_match), 1) if agg_row.avg_match is not None else None
            ),
            "total_sync_commits_logged": int(sync_commits or 0),
        }
        await cache_set_json(TELEMETRY_CACHE_KEY, payload, ttl_seconds=60)
        return payload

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