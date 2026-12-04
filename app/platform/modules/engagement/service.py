from datetime import date, datetime, timedelta, timezone
from uuid import UUID
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.platform.modules.candidate.repository import CandidateRepository
from app.platform.modules.engagement.repository import EngagementRepository
from app.platform.modules.engagement.schemas import (
    CandidateVisibilityUpdateRequest,
    JobAlertCreateRequest,
    JobAlertUpdateRequest,
    SaveJobRequest,
)
from app.platform.modules.jobs.matching_engine import score_job_for_candidate
from app.platform.modules.jobs.repository import JobRepository
from app.platform.modules.jobs.service import JobService
from app.shared.models.application import JobApplication
from app.shared.models.engagement import CandidateJobAlert, CandidateProfileView, SavedJob
from app.shared.models.job import Job
from app.shared.models.user import User

MAX_ALERTS_PER_CANDIDATE = 5


class EngagementService:
    @staticmethod
    async def save_job(
        db: AsyncSession, user: User, job_id: UUID, payload: SaveJobRequest
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Complete your Job Seeker profile first.")

        job = await JobRepository.get_public_job_by_id(db, job_id)
        if not job:
            raise ResourceNotFoundError("Job posting not found or no longer active.")

        existing = (
            await db.execute(
                select(SavedJob).where(
                    SavedJob.candidate_profile_id == profile.id,
                    SavedJob.job_id == job.id,
                )
            )
        ).scalar_one_or_none()

        if existing:
            if payload.personal_note is not None:
                existing.personal_note = payload.personal_note.strip() or None
            await db.commit()
            return {"message": "Saved job updated.", "saved_job_id": existing.id, "job_id": job.id}

        bookmark = SavedJob(
            candidate_profile_id=profile.id,
            job_id=job.id,
            personal_note=payload.personal_note.strip() if payload.personal_note else None,
        )
        db.add(bookmark)
        await db.commit()
        return {"message": "Job saved to your bookmarks.", "saved_job_id": bookmark.id, "job_id": job.id}

    @staticmethod
    async def unsave_job(db: AsyncSession, user: User, job_id: UUID) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Candidate profile not found.")

        bookmark = (
            await db.execute(
                select(SavedJob).where(
                    SavedJob.candidate_profile_id == profile.id,
                    SavedJob.job_id == job_id,
                )
            )
        ).scalar_one_or_none()
        if not bookmark:
            raise ResourceNotFoundError("Saved job not found.")

        await db.delete(bookmark)
        await db.commit()
        return {"message": "Job removed from saved bookmarks.", "job_id": job_id}

    @staticmethod
    async def list_saved_jobs_enriched(
        db: AsyncSession, user: User, limit: int = 25, offset: int = 0
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Candidate profile not found.")

        saved_items, applied_ids, total = await EngagementRepository.list_saved_jobs(
            db, profile.id, limit=limit, offset=offset
        )
        today = date.today()
        enriched = []
        for s in saved_items:
            job = s.job
            card = JobService.serialize_public_job_card(job)
            fit = score_job_for_candidate(profile, job)
            is_open = job.status == "PUBLISHED" and (
                job.application_deadline is None or job.application_deadline >= today
            )
            enriched.append(
                {
                    "saved_job_id": s.id,
                    "saved_at": s.saved_at,
                    "personal_note": s.personal_note,
                    "is_still_accepting_applications": is_open,
                    "has_already_applied": job.id in applied_ids,
                    "ai_match_score": fit["match_score"],
                    "job": card,
                }
            )
        return {"total": total, "limit": limit, "offset": offset, "items": enriched}

    @staticmethod
    async def create_job_alert(
        db: AsyncSession, user: User, payload: JobAlertCreateRequest
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Complete your Job Seeker profile before creating job alerts.")

        existing_count = (
            await db.execute(
                select(func.count(CandidateJobAlert.id)).where(
                    CandidateJobAlert.candidate_profile_id == profile.id
                )
            )
        ).scalar_one()
        if existing_count >= MAX_ALERTS_PER_CANDIDATE:
            raise Works24Exception(
                message=f"You can maintain up to {MAX_ALERTS_PER_CANDIDATE} custom job alerts. Edit or delete an existing alert.",
                status_code=400,
                code="MAX_JOB_ALERTS_REACHED",
            )

        alert = CandidateJobAlert(
            candidate_profile_id=profile.id,
            alert_name=payload.alert_name.strip(),
            keywords=payload.keywords,
            skills=payload.skills,
            preferred_cities=payload.preferred_cities,
            work_modes=payload.work_modes,
            employment_types=payload.employment_types,
            min_ctc_lpa=payload.min_ctc_lpa,
            min_experience_years=payload.min_experience_years,
            max_experience_years=payload.max_experience_years,
            frequency=payload.frequency,
            is_active=payload.frequency != "PAUSED",
        )
        db.add(alert)
        await db.commit()
        await db.refresh(alert)
        matching_jobs = await EngagementRepository.match_jobs_for_alert(db, alert, limit=25)
        return EngagementService._serialize_alert(alert, len(matching_jobs))

    @staticmethod
    def _serialize_alert(alert: CandidateJobAlert, current_matches_count: int) -> dict:
        return {
            "id": alert.id,
            "alert_name": alert.alert_name,
            "keywords": alert.keywords or [],
            "skills": alert.skills or [],
            "preferred_cities": alert.preferred_cities or [],
            "work_modes": alert.work_modes or [],
            "employment_types": alert.employment_types or [],
            "min_ctc_lpa": float(alert.min_ctc_lpa) if alert.min_ctc_lpa is not None else None,
            "min_experience_years": float(alert.min_experience_years) if alert.min_experience_years is not None else None,
            "max_experience_years": float(alert.max_experience_years) if alert.max_experience_years is not None else None,
            "frequency": alert.frequency,
            "is_active": alert.is_active,
            "current_matching_jobs_count": current_matches_count,
            "last_sent_at": alert.last_sent_at,
            "created_at": alert.created_at,
        }

    @staticmethod
    async def list_my_alerts(db: AsyncSession, user: User) -> list[dict]:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Candidate profile not found.")

        alerts = list(
            (
                await db.execute(
                    select(CandidateJobAlert)
                    .where(CandidateJobAlert.candidate_profile_id == profile.id)
                    .order_by(CandidateJobAlert.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        results = []
        for al in alerts:
            matches = await EngagementRepository.match_jobs_for_alert(db, al, limit=25)
            results.append(EngagementService._serialize_alert(al, len(matches)))
        return results

    @staticmethod
    async def preview_alert_jobs(db: AsyncSession, user: User, alert_id: UUID) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Candidate profile not found.")

        alert = (
            await db.execute(
                select(CandidateJobAlert).where(
                    CandidateJobAlert.id == alert_id,
                    CandidateJobAlert.candidate_profile_id == profile.id,
                )
            )
        ).scalar_one_or_none()
        if not alert:
            raise ResourceNotFoundError("Job alert not found.")

        jobs = await EngagementRepository.match_jobs_for_alert(db, alert, limit=25)
        items = []
        for job in jobs:
            card = JobService.serialize_public_job_card(job)
            fit = score_job_for_candidate(profile, job)
            card["ai_match_score"] = fit["match_score"]
            items.append(card)
        items.sort(key=lambda x: x["ai_match_score"], reverse=True)
        return {
            "alert": EngagementService._serialize_alert(alert, len(items)),
            "matching_jobs": items,
        }

    @staticmethod
    async def update_job_alert(
        db: AsyncSession, user: User, alert_id: UUID, payload: JobAlertUpdateRequest
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Candidate profile not found.")

        alert = (
            await db.execute(
                select(CandidateJobAlert).where(
                    CandidateJobAlert.id == alert_id,
                    CandidateJobAlert.candidate_profile_id == profile.id,
                )
            )
        ).scalar_one_or_none()
        if not alert:
            raise ResourceNotFoundError("Job alert not found.")

        updates = payload.model_dump(exclude_unset=True)
        for field, val in updates.items():
            setattr(alert, field, val)
        if "frequency" in updates:
            alert.is_active = updates["frequency"] != "PAUSED"

        await db.commit()
        await db.refresh(alert)
        matches = await EngagementRepository.match_jobs_for_alert(db, alert, limit=25)
        return EngagementService._serialize_alert(alert, len(matches))

    @staticmethod
    async def delete_job_alert(db: AsyncSession, user: User, alert_id: UUID) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Candidate profile not found.")

        alert = (
            await db.execute(
                select(CandidateJobAlert).where(
                    CandidateJobAlert.id == alert_id,
                    CandidateJobAlert.candidate_profile_id == profile.id,
                )
            )
        ).scalar_one_or_none()
        if not alert:
            raise ResourceNotFoundError("Job alert not found.")

        await db.delete(alert)
        await db.commit()
        return {"message": "Custom job alert deleted."}

    @staticmethod
    async def get_visibility_settings(db: AsyncSession, user: User) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Candidate profile not found.")
        setting = await EngagementRepository.get_or_create_visibility_settings(db, profile.id)
        await db.commit()
        return {
            "visibility_mode": setting.visibility_mode,
            "blocked_company_domains": setting.blocked_company_domains or [],
            "daily_ai_digest_enabled": setting.daily_ai_digest_enabled,
            "application_status_emails_enabled": setting.application_status_emails_enabled,
            "updated_at": setting.updated_at,
        }

    @staticmethod
    async def update_visibility_settings(
        db: AsyncSession, user: User, payload: CandidateVisibilityUpdateRequest
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Candidate profile not found.")
        setting = await EngagementRepository.get_or_create_visibility_settings(db, profile.id)
        setting.visibility_mode = payload.visibility_mode
        setting.blocked_company_domains = payload.blocked_company_domains
        setting.daily_ai_digest_enabled = payload.daily_ai_digest_enabled
        setting.application_status_emails_enabled = payload.application_status_emails_enabled
        await db.commit()
        await db.refresh(setting)
        return {
            "visibility_mode": setting.visibility_mode,
            "blocked_company_domains": setting.blocked_company_domains or [],
            "daily_ai_digest_enabled": setting.daily_ai_digest_enabled,
            "application_status_emails_enabled": setting.application_status_emails_enabled,
            "updated_at": setting.updated_at,
        }

    @staticmethod
    async def get_candidate_engagement_summary(db: AsyncSession, user: User) -> dict:
        """Naukri-style Career Home Telemetry: Recruiter Views, Saved Jobs, Alerts & Funnel Stats."""
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Candidate profile not found.")

        since_30d = datetime.now(timezone.utc) - timedelta(days=30)
        views_30d = (
            await db.execute(
                select(func.count(CandidateProfileView.id)).where(
                    CandidateProfileView.candidate_profile_id == profile.id,
                    CandidateProfileView.viewed_at >= since_30d,
                )
            )
        ).scalar_one()

        recent_views = (
            await db.execute(
                select(CandidateProfileView)
                .options(selectinload(CandidateProfileView.viewer_company))
                .where(CandidateProfileView.candidate_profile_id == profile.id)
                .order_by(CandidateProfileView.viewed_at.desc())
                .limit(10)
            )
        ).scalars().all()

        saved_count = (
            await db.execute(
                select(func.count(SavedJob.id)).where(SavedJob.candidate_profile_id == profile.id)
            )
        ).scalar_one()

        active_alerts_count = (
            await db.execute(
                select(func.count(CandidateJobAlert.id)).where(
                    CandidateJobAlert.candidate_profile_id == profile.id,
                    CandidateJobAlert.is_active.is_(True),
                )
            )
        ).scalar_one()

        app_rows = (
            await db.execute(
                select(JobApplication.status, func.count(JobApplication.id))
                .where(JobApplication.candidate_profile_id == profile.id)
                .group_by(JobApplication.status)
            )
        ).all()
        app_counts = {st: cnt for st, cnt in app_rows}
        setting = await EngagementRepository.get_or_create_visibility_settings(db, profile.id)
        await db.commit()

        return {
            "profile_completeness_score": profile.completeness_score,
            "visibility_mode": setting.visibility_mode,
            "recruiter_activity": {
                "profile_views_last_30_days": views_30d,
                "recent_views": [
                    {
                        "company_name": v.viewer_company.name if v.viewer_company else "Verified Recruiter",
                        "source": v.view_source,
                        "viewed_at": v.viewed_at,
                    }
                    for v in recent_views
                ],
            },
            "discovery_stats": {
                "saved_jobs_count": saved_count,
                "active_job_alerts_count": active_alerts_count,
                "max_job_alerts_allowed": MAX_ALERTS_PER_CANDIDATE,
            },
            "applications_funnel": {
                "total_applied": sum(app_counts.values()),
                "viewed_by_recruiter": app_counts.get("VIEWED", 0)
                + app_counts.get("SHORTLISTED", 0)
                + app_counts.get("INTERVIEW_SCHEDULED", 0)
                + app_counts.get("OFFERED", 0)
                + app_counts.get("HIRED", 0),
                "shortlisted": app_counts.get("SHORTLISTED", 0),
                "interviews_scheduled": app_counts.get("INTERVIEW_SCHEDULED", 0),
                "offers": app_counts.get("OFFERED", 0) + app_counts.get("HIRED", 0),
            },
        }

    @staticmethod
    async def get_similar_public_jobs(db: AsyncSession, job_id: UUID, limit: int = 6) -> list[dict]:
        base_job = await JobRepository.get_public_job_by_id(db, job_id)
        if not base_job:
            raise ResourceNotFoundError("Job posting not found.")

        title_words = [w for w in base_job.job_title.split() if len(w) >= 3][:3]
        clauses = [Job.job_title.ilike(f"%{w}%") for w in title_words]
        if base_job.job_location:
            clauses.append(Job.job_location.ilike(f"%{base_job.job_location}%"))

        stmt = (
            select(Job)
            .options(selectinload(Job.company), selectinload(Job.client_company))
            .where(
                Job.status == "PUBLISHED",
                Job.id != base_job.id,
                or_(*clauses) if clauses else True,
            )
            .order_by(Job.published_at.desc())
            .limit(limit)
        )
        similar = list((await db.execute(stmt)).scalars().all())
        return [JobService.serialize_public_job_card(j) for j in similar]