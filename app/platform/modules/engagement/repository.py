from datetime import date, datetime, timedelta, timezone
from uuid import UUID
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.platform.modules.jobs.constants import EXPERIENCE_RANGE_MONTH_BOUNDS
from app.shared.models.application import JobApplication
from app.shared.models.engagement import (
    CandidateJobAlert,
    CandidateProfileView,
    CandidateVisibilitySetting,
    SavedJob,
)
from app.shared.models.job import Job


def _matching_experience_ranges(
    min_years: float | None, max_years: float | None
) -> list[str]:
    if min_years is None and max_years is None:
        return []
    min_m = int(round((min_years if min_years is not None else 0.0) * 12))
    max_m = int(round((max_years if max_years is not None else 50.0) * 12))
    matched_keys: list[str] = []
    for key, (b_min, b_max) in EXPERIENCE_RANGE_MONTH_BOUNDS.items():
        if max(min_m, b_min) <= min(max_m, b_max):
            matched_keys.append(key)
    return matched_keys


class EngagementRepository:
    @staticmethod
    async def list_saved_jobs(
        db: AsyncSession, profile_id: UUID, limit: int = 25, offset: int = 0
    ) -> tuple[list[SavedJob], set[UUID], int]:
        total = (
            await db.execute(
                select(func.count(SavedJob.id)).where(SavedJob.candidate_profile_id == profile_id)
            )
        ).scalar_one()

        stmt = (
            select(SavedJob)
            .options(
                selectinload(SavedJob.job).selectinload(Job.company),
                selectinload(SavedJob.job).selectinload(Job.client_company),
            )
            .where(SavedJob.candidate_profile_id == profile_id)
            .order_by(SavedJob.saved_at.desc())
            .limit(limit)
            .offset(offset)
        )
        saved_items = list((await db.execute(stmt)).scalars().all())

        job_ids = [s.job_id for s in saved_items]
        applied_ids: set[UUID] = set()
        if job_ids:
            applied_ids = set(
                (
                    await db.execute(
                        select(JobApplication.job_id).where(
                            JobApplication.candidate_profile_id == profile_id,
                            JobApplication.job_id.in_(job_ids),
                        )
                    )
                )
                .scalars()
                .all()
            )
        return saved_items, applied_ids, total

    @staticmethod
    async def match_jobs_for_alert(
        db: AsyncSession,
        alert: CandidateJobAlert,
        published_since: datetime | None = None,
        limit: int = 25,
    ) -> list[Job]:
        today = date.today()
        filters = [
            Job.status == "PUBLISHED",
            or_(Job.application_deadline.is_(None), Job.application_deadline >= today),
        ]
        if published_since is not None:
            filters.append(Job.published_at >= published_since)
        if alert.work_modes:
            filters.append(Job.workplace_type.in_(alert.work_modes))
        if alert.employment_types:
            filters.append(Job.employment_type.in_(alert.employment_types))
        if alert.min_ctc_lpa is not None:
            filters.append(or_(Job.salary_max_lpa.is_(None), Job.salary_max_lpa >= alert.min_ctc_lpa))

        exp_ranges = _matching_experience_ranges(
            float(alert.min_experience_years) if alert.min_experience_years is not None else None,
            float(alert.max_experience_years) if alert.max_experience_years is not None else None,
        )
        if exp_ranges:
            filters.append(Job.experience_range.in_(exp_ranges))

        if alert.preferred_cities:
            city_clauses = [Job.job_location.ilike(f"%{c}%") for c in alert.preferred_cities]
            if "REMOTE" in (alert.work_modes or []):
                city_clauses.append(Job.workplace_type == "REMOTE")
            filters.append(or_(*city_clauses))

        kw_terms = [*(alert.keywords or []), *(alert.skills or [])]
        if kw_terms:
            kw_clauses = [Job.job_title.ilike(f"%{kw}%") for kw in kw_terms[:10]]
            filters.append(or_(*kw_clauses))

        stmt = (
            select(Job)
            .options(selectinload(Job.company), selectinload(Job.client_company))
            .where(*filters)
            .order_by(Job.published_at.desc().nullslast(), Job.created_at.desc())
            .limit(limit)
        )
        return list((await db.execute(stmt)).scalars().all())

    @staticmethod
    async def get_or_create_visibility_settings(
        db: AsyncSession, profile_id: UUID
    ) -> CandidateVisibilitySetting:
        setting = (
            await db.execute(
                select(CandidateVisibilitySetting).where(
                    CandidateVisibilitySetting.candidate_profile_id == profile_id
                )
            )
        ).scalar_one_or_none()
        if not setting:
            setting = CandidateVisibilitySetting(candidate_profile_id=profile_id)
            db.add(setting)
            await db.flush()
        return setting

    @staticmethod
    async def record_profile_view_dedup(
        db: AsyncSession,
        candidate_profile_id: UUID,
        viewer_company_id: UUID | None,
        viewer_user_id: UUID | None,
        view_source: str = "ATS_APPLICATION_REVIEW",
    ) -> None:
        since = datetime.now(timezone.utc) - timedelta(hours=24)
        filters = [
            CandidateProfileView.candidate_profile_id == candidate_profile_id,
            CandidateProfileView.viewed_at >= since,
        ]
        if viewer_company_id:
            filters.append(CandidateProfileView.viewer_company_id == viewer_company_id)
        existing = (
            await db.execute(select(CandidateProfileView.id).where(and_(*filters)).limit(1))
        ).scalar_one_or_none()
        if not existing:
            db.add(
                CandidateProfileView(
                    candidate_profile_id=candidate_profile_id,
                    viewer_company_id=viewer_company_id,
                    viewer_user_id=viewer_user_id,
                    view_source=view_source,
                )
            )