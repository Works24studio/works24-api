import asyncio
import logging
from datetime import datetime, timezone
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.job_moderation.repository import (
    JOB_GOV_TELEMETRY_KEY,
    AdminJobModerationRepository,
)
from app.admin.modules.job_moderation.schemas import AdminJobModerationDecisionRequest
from app.core.audit import log_audit_event
from app.core.config import settings
from app.core.email import send_email
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.core.redis import cache_delete, cache_delete_pattern, cache_get_json, cache_set_json
from app.platform.modules.notifications.service import NotificationService
from app.shared.models.candidate import CandidateProfile
from app.shared.models.job import Job
from app.shared.models.user import User

logger = logging.getLogger(__name__)


def _job_detail_cache_key(job_id: UUID) -> str:
    return f"admin:job_gov:detail:{job_id}"


def _fire_and_forget_email(to_email: str | None, subject: str, html_body: str) -> None:
    if not to_email:
        return
    task = asyncio.create_task(send_email(to_email=to_email, subject=subject, html_body=html_body))

    def _on_done(t: asyncio.Task) -> None:
        if not t.cancelled() and t.exception():
            logger.warning("Job moderation notification email failed for %s: %s", to_email, t.exception())

    task.add_done_callback(_on_done)


class AdminJobModerationService:
    @staticmethod
    async def _invalidate_job_pipeline_caches(job: Job) -> None:
        await cache_delete(JOB_GOV_TELEMETRY_KEY, _job_detail_cache_key(job.id))
        await cache_delete_pattern("public:jobs:*")
        await cache_delete_pattern("candidate:ai_match:*")
        await cache_delete_pattern(f"employer:jobs:{job.company_id}:*")

    @staticmethod
    def serialize_list_item(job: Job, ats_summary: dict | None = None) -> dict:
        return {
            "job_id": job.id,
            "slug": job.slug,
            "job_title": job.job_title,
            "status": job.status,
            "hiring_account_type": job.hiring_account_type,
            "company_id": job.company_id,
            "company_name": job.company.name,
            "company_verification_status": job.company.verification_status,
            "client_company_name": job.client_company.client_name if job.client_company else None,
            "is_client_confidential": job.is_client_confidential,
            "department": job.department,
            "workplace_type": job.workplace_type,
            "job_location": job.job_location,
            "experience_range": job.experience_range,
            "salary_min_lpa": float(job.salary_min_lpa) if job.salary_min_lpa is not None else None,
            "salary_max_lpa": float(job.salary_max_lpa) if job.salary_max_lpa is not None else None,
            "application_deadline": job.application_deadline,
            "views_count": job.views_count,
            "applications_count": job.applications_count,
            "ats_summary": ats_summary,
            "created_at": job.created_at,
            "updated_at": job.updated_at,
        }

    @staticmethod
    async def get_job_detail(db: AsyncSession, job_id: UUID) -> dict:
        cache_key = _job_detail_cache_key(job_id)
        cached = await cache_get_json(cache_key)
        if cached is not None:
            return cached

        record = await AdminJobModerationRepository.get_job_with_poster(db, job_id)
        if not record:
            raise ResourceNotFoundError("We couldn't find that job posting.")
        job, poster_email = record

        ats_pipeline = await AdminJobModerationRepository.get_job_ats_pipeline_snapshot(db, job.id)
        detail = AdminJobModerationService.serialize_list_item(job, ats_summary=ats_pipeline)
        detail.update(
            {
                "workforce_track": job.workforce_track,
                "number_of_openings": job.number_of_openings,
                "employment_type": job.employment_type,
                "remote_location_restriction": job.remote_location_restriction,
                "job_description": job.job_description,
                "target_skills": job.target_skills or [],
                "educational_qualification": job.educational_qualification,
                "max_notice_period": job.max_notice_period,
                "required_languages": job.required_languages or [],
                "industry_experience": job.industry_experience or [],
                "travel_required": job.travel_required,
                "working_days": job.working_days,
                "work_shift": job.work_shift,
                "benefits_and_perks": job.benefits_and_perks or [],
                "moderation_notes": job.moderation_notes,
                "reviewed_by_admin_id": job.reviewed_by_admin_id,
                "reviewed_at": job.reviewed_at,
                "published_at": job.published_at,
                "posted_by_email": poster_email,
                "ats_pipeline": ats_pipeline,
            }
        )
        await cache_set_json(cache_key, detail, ttl_seconds=30)
        return detail

    @staticmethod
    async def moderate_job(
        db: AsyncSession,
        job_id: UUID,
        admin_user: User,
        payload: AdminJobModerationDecisionRequest,
    ) -> dict:
        record = await AdminJobModerationRepository.get_job_with_poster(db, job_id)
        if not record:
            raise ResourceNotFoundError("We couldn't find that job posting.")
        job, poster_email = record

        now = datetime.now(timezone.utc)
        notes = payload.moderation_notes.strip() if payload.moderation_notes else None
        note_display = notes or "Please review and update your job details."
        portal_jobs_url = f"{settings.EMPLOYER_PORTAL_URL.rstrip('/')}/employer/jobs"

        notif_severity = "INFO"
        notif_title = f"Job Update: {job.job_title}"
        notif_message = note_display

        if payload.decision == "APPROVE_AND_ACTIVATE":
            if job.status == "DRAFT":
                raise Works24Exception(
                    message="This job is still a private draft—ask the employer to submit it for review first.",
                    status_code=400,
                    code="CANNOT_ACTIVATE_DRAFT",
                )
            job.status = "PUBLISHED"
            job.moderation_notes = notes
            job.reviewed_by_admin_id = admin_user.id
            job.reviewed_at = now
            if not job.published_at:
                job.published_at = now
            audit_action = "ADMIN_JOB_APPROVED_AND_ACTIVATED"
            notif_severity = "SUCCESS"
            notif_title = f"Job Live: {job.job_title}"
            notif_message = "Your job posting has been approved and is now live for candidates."
            email_subject = f"Live on Works24: {job.job_title} is now published"
            email_body = (
                f"<p>Hi {job.company.name} team,</p>"
                f"<p>Your job listing <strong>{job.job_title}</strong> has been approved and is now <strong>PUBLISHED</strong> for candidates.</p>"
                f"<p><a href='{portal_jobs_url}'>Manage Job &amp; Applicants</a></p>"
            )

        elif payload.decision == "REJECT":
            if job.status == "DRAFT":
                raise Works24Exception(
                    message="Cannot reject a private draft job.",
                    status_code=400,
                    code="CANNOT_REJECT_DRAFT",
                )
            job.status = "REJECTED"
            job.moderation_notes = notes
            job.reviewed_by_admin_id = admin_user.id
            job.reviewed_at = now
            audit_action = "ADMIN_JOB_REJECTED"
            notif_severity = "WARNING"
            notif_title = f"Updates Needed: {job.job_title}"
            notif_message = f"Your job posting was not approved yet. Note: {note_display}"
            email_subject = f"Updates needed for your job posting: {job.job_title}"
            email_body = (
                f"<p>Hi {job.company.name} team,</p>"
                f"<p>Your job listing <strong>{job.job_title}</strong> wasn't approved for publishing yet.</p>"
                f"<p><strong>Review note:</strong> {note_display}</p>"
                "<p>Your job posting credit for this listing is preserved—you will not be charged again when you edit and resubmit.</p>"
                f"<p><a href='{portal_jobs_url}'>Edit &amp; Resubmit</a></p>"
            )

        elif payload.decision == "SUSPEND":
            job.status = "SUSPENDED"
            job.moderation_notes = notes
            job.reviewed_by_admin_id = admin_user.id
            job.reviewed_at = now
            audit_action = "ADMIN_JOB_SUSPENDED"
            notif_severity = "URGENT"
            notif_title = f"Job Suspended: {job.job_title}"
            notif_message = f"Your job listing was paused by moderation. Reason: {note_display}"
            email_subject = f"Listing paused by Works24 moderation: {job.job_title}"
            email_body = (
                f"<p>Hi {job.company.name} team,</p>"
                f"<p>Your listing <strong>{job.job_title}</strong> has been temporarily <strong>SUSPENDED</strong> from public discovery.</p>"
                f"<p><strong>Reason:</strong> {note_display}</p>"
            )

        elif payload.decision == "CLOSE":
            job.status = "CLOSED"
            job.moderation_notes = notes
            job.reviewed_by_admin_id = admin_user.id
            job.reviewed_at = now
            audit_action = "ADMIN_JOB_CLOSED"
            notif_severity = "INFO"
            notif_title = f"Job Closed: {job.job_title}"
            notif_message = f"Your job listing has been marked as closed. {note_display}"
            email_subject = f"Job listing closed: {job.job_title}"
            email_body = (
                f"<p>Hi {job.company.name} team,</p>"
                f"<p>The listing <strong>{job.job_title}</strong> has been marked as <strong>CLOSED</strong>.</p>"
                f"<p><strong>Note:</strong> {note_display}</p>"
            )

        else:  # REOPEN_REVIEW
            job.status = "PENDING_REVIEW"
            job.moderation_notes = notes
            job.reviewed_by_admin_id = admin_user.id
            job.reviewed_at = now
            audit_action = "ADMIN_JOB_REOPENED_FOR_REVIEW"
            notif_severity = "INFO"
            notif_title = f"Job Reopened for Review: {job.job_title}"
            notif_message = "Your job listing has been moved back to Pending Review."
            email_subject = f"Job reopened for review: {job.job_title}"
            email_body = (
                f"<p>Hi {job.company.name} team,</p>"
                f"<p>Your listing <strong>{job.job_title}</strong> has been moved back to <strong>PENDING REVIEW</strong>.</p>"
            )

        # In-app alert to Employer who posted the job
        if job.created_by_user_id:
            await NotificationService.emit(
                db,
                user_id=job.created_by_user_id,
                company_id=job.company_id,
                category="JOB",
                severity=notif_severity,
                title=notif_title,
                message=notif_message,
                action_url="/employer/jobs",
            )

        # When a new job goes live, alert active candidates (capped to 100 for fast commits)
        if payload.decision == "APPROVE_AND_ACTIVATE":
            candidate_user_ids = list(
                (
                    await db.execute(
                        select(CandidateProfile.user_id)
                        .where(CandidateProfile.profile_status == "ACTIVE")
                        .limit(100)
                    )
                )
                .scalars()
                .all()
            )
            if candidate_user_ids:
                loc_str = f" in {job.job_location}" if job.job_location else ""
                await NotificationService.emit_bulk(
                    db,
                    user_ids=[uid for uid in candidate_user_ids if uid != job.created_by_user_id],
                    category="JOB",
                    severity="INFO",
                    title=f"New Job Posted: {job.job_title}",
                    message=f"{job.company.name} is hiring for {job.job_title}{loc_str}. Check your fit and apply now.",
                    action_url=f"/jobs?job={job.id}",
                )

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=audit_action,
            resource_type="JOB",
            resource_id=job.id,
        )
        await db.commit()
        await AdminJobModerationService._invalidate_job_pipeline_caches(job)
        _fire_and_forget_email(poster_email or job.company.work_email, email_subject, email_body)
        return await AdminJobModerationService.get_job_detail(db, job.id)