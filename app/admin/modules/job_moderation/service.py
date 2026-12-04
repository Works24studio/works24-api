from datetime import datetime, timezone
from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.job_moderation.repository import AdminJobModerationRepository
from app.admin.modules.job_moderation.schemas import AdminJobModerationDecisionRequest
from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.shared.models.job import Job
from app.shared.models.user import User


class AdminJobModerationService:
    @staticmethod
    def serialize_list_item(job: Job) -> dict:
        return {
            "job_id": job.id,
            "slug": job.slug,
            "job_title": job.job_title,
            "status": job.status,
            "hiring_account_type": job.hiring_account_type,
            "company_id": job.company_id,
            "company_name": job.company.name,
            "company_verification_status": job.company.verification_status,
            # Unmasked true client name for Super Admin governance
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
            "created_at": job.created_at,
            "updated_at": job.updated_at,
        }

    @staticmethod
    async def get_job_detail(db: AsyncSession, job_id: UUID) -> dict:
        record = await AdminJobModerationRepository.get_job_with_poster(db, job_id)
        if not record:
            raise ResourceNotFoundError("Job posting not found.")
        job, poster_email = record

        detail = AdminJobModerationService.serialize_list_item(job)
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
            }
        )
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
            raise ResourceNotFoundError("Job posting not found.")
        job, _ = record

        now = datetime.now(timezone.utc)

        if payload.decision == "APPROVE_AND_ACTIVATE":
            if job.status == "DRAFT":
                raise Works24Exception(
                    message="Cannot activate an unsubmitted DRAFT job.",
                    status_code=400,
                    code="CANNOT_ACTIVATE_DRAFT",
                )
            job.status = "PUBLISHED"
            job.moderation_notes = payload.moderation_notes.strip() if payload.moderation_notes else None
            job.reviewed_by_admin_id = admin_user.id
            job.reviewed_at = now
            if not job.published_at:
                job.published_at = now
            audit_action = "ADMIN_JOB_APPROVED_AND_ACTIVATED"

        elif payload.decision == "REJECT":
            job.status = "REJECTED"
            job.moderation_notes = payload.moderation_notes.strip() if payload.moderation_notes else None
            job.reviewed_by_admin_id = admin_user.id
            job.reviewed_at = now
            audit_action = "ADMIN_JOB_REJECTED"

        else:  # SUSPEND
            job.status = "SUSPENDED"
            job.moderation_notes = payload.moderation_notes.strip() if payload.moderation_notes else None
            job.reviewed_by_admin_id = admin_user.id
            job.reviewed_at = now
            audit_action = "ADMIN_JOB_SUSPENDED"

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=audit_action,
            resource_type="JOB",
            resource_id=job.id,
        )
        await db.commit()
        return await AdminJobModerationService.get_job_detail(db, job.id)