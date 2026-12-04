from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.application_governance.repository import AdminApplicationGovernanceRepository
from app.admin.modules.application_governance.schemas import AdminApplicationOverrideRequest
from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError
from app.core.storage import generate_signed_cv_url
from app.shared.models.application import ApplicationStatusEvent, JobApplication
from app.shared.models.candidate import CandidateProfile
from app.shared.models.user import User


class AdminApplicationGovernanceService:
    @staticmethod
    def serialize_list_item(
        app: JobApplication, profile: CandidateProfile, cand_user: User
    ) -> dict:
        job = app.job
        return {
            "application_id": app.id,
            "status": app.status,
            "ai_match_score": app.ai_match_score,
            "job_id": job.id,
            "job_title": job.job_title,
            "company_id": job.company_id,
            "company_name": job.company.name,
            # Super Admin sees unmasked client name for compliance & dispute governance
            "client_company_name": job.client_company.client_name if job.client_company else None,
            "is_client_confidential": job.is_client_confidential,
            "candidate_profile_id": profile.id,
            "candidate_name": profile.full_name,
            "candidate_email": cand_user.email,
            "applied_at": app.applied_at,
            "updated_at": app.updated_at,
        }

    @staticmethod
    async def get_detail(db: AsyncSession, application_id: UUID) -> dict:
        record = await AdminApplicationGovernanceRepository.get_application_detail(db, application_id)
        if not record:
            raise ResourceNotFoundError("Job application not found.")
        app, profile, cand_user = record

        signed_cv_url = (
            generate_signed_cv_url(app.cv_public_id_snapshot, expires_in_seconds=900)
            if app.cv_public_id_snapshot
            else None
        )

        detail = AdminApplicationGovernanceService.serialize_list_item(app, profile, cand_user)
        detail.update(
            {
                "ai_match_summary": app.ai_match_summary,
                "skill_gap_snapshot": app.skill_gap_snapshot or {},
                "cover_note": app.cover_note,
                "expected_ctc_lpa": float(app.expected_ctc_lpa) if app.expected_ctc_lpa is not None else None,
                "notice_period_days": app.notice_period_days,
                "cv_filename_snapshot": app.cv_filename_snapshot,
                "cv_signed_download_url": signed_cv_url,
                "viewed_at": app.viewed_at,
                "shortlisted_at": app.shortlisted_at,
                "interview_scheduled_at": app.interview_scheduled_at,
                "interview_details": app.interview_details_json or None,
                "rejection_reason": app.rejection_reason,
                "recruiter_internal_notes": app.recruiter_internal_notes,
                "timeline": [
                    {
                        "event_id": str(ev.id),
                        "from_status": ev.from_status,
                        "to_status": ev.to_status,
                        "actor_user_id": str(ev.actor_user_id) if ev.actor_user_id else None,
                        "note": ev.candidate_visible_note,
                        "email_dispatched": ev.email_dispatched,
                        "timestamp": ev.created_at,
                    }
                    for ev in (app.events or [])
                ],
            }
        )
        return detail

    @staticmethod
    async def override_application_status(
        db: AsyncSession,
        application_id: UUID,
        admin_user: User,
        payload: AdminApplicationOverrideRequest,
    ) -> dict:
        record = await AdminApplicationGovernanceRepository.get_application_detail(db, application_id)
        if not record:
            raise ResourceNotFoundError("Job application not found.")
        app, _, _ = record

        prev_status = app.status
        if payload.action == "FORCE_REJECT":
            app.status = "REJECTED"
            app.rejection_reason = f"[Admin Governance] {payload.reason}"
            audit_action = "ADMIN_APPLICATION_FORCE_REJECTED"
            note = "Application closed following platform review."
        else:
            app.status = "APPLIED"
            app.rejection_reason = None
            audit_action = "ADMIN_APPLICATION_REOPENED"
            note = "Application reopened by platform support."

        db.add(
            ApplicationStatusEvent(
                application_id=app.id,
                from_status=prev_status,
                to_status=app.status,
                actor_user_id=admin_user.id,
                candidate_visible_note=note,
                email_dispatched=False,
            )
        )

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=audit_action,
            resource_type="JOB_APPLICATION",
            resource_id=app.id,
        )
        await db.commit()
        return await AdminApplicationGovernanceService.get_detail(db, app.id)