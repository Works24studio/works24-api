from datetime import date, datetime, timezone
from uuid import UUID
from fastapi import BackgroundTasks
from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.core.redis import cache_delete_pattern
from app.core.storage import generate_signed_cv_url
from app.platform.modules.applications.notifications import (
    build_candidate_applied_email,
    build_candidate_stage_update_email,
    build_recruiter_new_applicant_email,
    send_transactional_email_bg,
)
from app.platform.modules.applications.repository import ApplicationRepository
from app.platform.modules.applications.schemas import (
    AtsStageTransitionRequest,
    JobApplyRequest,
)
from app.platform.modules.billing.service import PlatformBillingService
from app.platform.modules.candidate.repository import CandidateRepository
from app.platform.modules.candidate.tenure_engine import format_tenure_label
from app.platform.modules.engagement.repository import EngagementRepository
from app.platform.modules.jobs.matching_engine import score_job_for_candidate
from app.platform.modules.jobs.repository import JobRepository
from app.platform.modules.jobs.service import JobService
from app.platform.modules.notifications.service import NotificationService
from app.shared.models.application import ApplicationStatusEvent, JobApplication
from app.shared.models.engagement import CandidateVisibilitySetting
from app.shared.models.user import User

ALLOWED_ATS_TRANSITIONS: dict[str, set[str]] = {
    "APPLIED": {
        "VIEWED",
        "SHORTLISTED",
        "INTERVIEW_SCHEDULED",
        "OFFERED",
        "HIRED",
        "REJECTED",
    },
    "VIEWED": {
        "SHORTLISTED",
        "INTERVIEW_SCHEDULED",
        "OFFERED",
        "HIRED",
        "REJECTED",
    },
    "SHORTLISTED": {
        "VIEWED",
        "INTERVIEW_SCHEDULED",
        "OFFERED",
        "HIRED",
        "REJECTED",
    },
    "INTERVIEW_SCHEDULED": {"SHORTLISTED", "OFFERED", "HIRED", "REJECTED"},
    "OFFERED": {"HIRED", "REJECTED"},
    "HIRED": set(),
    "REJECTED": set(),
    "WITHDRAWN": set(),
}


def _safe_loaded_list(instance, attr_name: str) -> list:
    if instance is None:
        return []
    try:
        state = inspect(instance)
        if attr_name in state.unloaded:
            return []
    except Exception:
        pass
    value = getattr(instance, attr_name, None)
    return list(value) if value else []


class ApplicationService:
    @staticmethod
    async def _invalidate_pipeline_caches(
        company_id: UUID, candidate_profile_id: UUID
    ) -> None:
        await cache_delete_pattern("admin:app_gov:*")
        await cache_delete_pattern(f"employer:jobs:{company_id}:*")
        await cache_delete_pattern(f"candidate:engagement:{candidate_profile_id}*")
        await cache_delete_pattern(f"candidate:home:{candidate_profile_id}*")

    @staticmethod
    def serialize_candidate_application(app: JobApplication) -> dict:
        job_card = JobService.serialize_public_job_card(app.job)
        events = _safe_loaded_list(app, "events")
        return {
            "application_id": app.id,
            "status": app.status,
            "applied_at": app.applied_at,
            "updated_at": app.updated_at,
            "viewed_at": app.viewed_at,
            "shortlisted_at": app.shortlisted_at,
            "interview_scheduled_at": app.interview_scheduled_at,
            "interview_details": app.interview_details_json or None,
            "cv_filename_submitted": app.cv_filename_snapshot,
            "ai_match_score": app.ai_match_score,
            "ai_match_summary": app.ai_match_summary,
            "skill_gap_snapshot": app.skill_gap_snapshot,
            "job": {
                "job_id": job_card["id"],
                "slug": job_card["slug"],
                "job_title": job_card["job_title"],
                "hiring_organisation_display": job_card[
                    "hiring_organisation_display"
                ],
                "workplace_type": job_card["workplace_type"],
                "job_location": job_card["job_location"],
                "salary_min_lpa": job_card["salary_min_lpa"],
                "salary_max_lpa": job_card["salary_max_lpa"],
            },
            "timeline": [
                {
                    "status": ev.to_status,
                    "note": ev.candidate_visible_note,
                    "timestamp": ev.created_at,
                }
                for ev in events
            ],
        }

    @staticmethod
    def serialize_ats_applicant(
        app: JobApplication,
        profile,
        candidate_user: User,
        include_full_profile: bool = False,
        mask_contact_and_cv: bool = False,
    ) -> dict:
        file_ext = (
            (app.cv_filename_snapshot or "").rsplit(".", 1)[-1].lower()
            if app.cv_filename_snapshot
            else None
        )
        signed_cv_url = (
            None
            if mask_contact_and_cv
            else (
                generate_signed_cv_url(
                    app.cv_public_id_snapshot,
                    expires_in_seconds=900,
                    file_ext=file_ext,
                )
                if app.cv_public_id_snapshot
                else None
            )
        )
        raw_exps = _safe_loaded_list(profile, "experiences")
        raw_skills = _safe_loaded_list(profile, "skills")

        sorted_exps = sorted(
            raw_exps,
            key=lambda e: (
                1 if e.is_current else 0,
                e.start_year or 0,
                e.start_month or 0,
            ),
            reverse=True,
        )
        latest_exp = sorted_exps[0] if sorted_exps else None

        data = {
            "application_id": app.id,
            "job_id": app.job_id,
            "status": app.status,
            "contact_locked": mask_contact_and_cv,
            "ai_match_score": app.ai_match_score,
            "ai_match_summary": app.ai_match_summary,
            "skill_gap": app.skill_gap_snapshot,
            "cover_note": app.cover_note,
            "applied_at": app.applied_at,
            "viewed_at": app.viewed_at,
            "shortlisted_at": app.shortlisted_at,
            "interview_scheduled_at": app.interview_scheduled_at,
            "interview_details": app.interview_details_json or None,
            "recruiter_internal_notes": app.recruiter_internal_notes,
            "candidate": {
                "profile_id": profile.id,
                "full_name": profile.full_name,
                "photo_url": getattr(profile, "photo_url", None),
                "headline": profile.headline,
                "current_city": profile.current_city,
                "experience_mode": profile.experience_mode,
                "current_employment_status": getattr(
                    profile, "current_employment_status", None
                ),
                "total_experience_months": profile.total_experience_months,
                "total_experience_label": format_tenure_label(
                    profile.total_experience_months
                ),
                "latest_role": (
                    f"{latest_exp.job_title} at {latest_exp.company_name}"
                    if latest_exp
                    else None
                ),
                "notice_period_days": (
                    app.notice_period_days
                    if app.notice_period_days is not None
                    else profile.notice_period_days
                ),
                "expected_ctc_lpa": (
                    float(app.expected_ctc_lpa)
                    if app.expected_ctc_lpa is not None
                    else None
                ),
                "work_mode": getattr(profile, "work_mode", None),
                "preferred_job_roles": getattr(
                    profile, "preferred_job_roles", None
                )
                or [],
                "preferred_work_locations": getattr(
                    profile, "preferred_work_locations", None
                )
                or [],
                "skills": [s.canonical_name for s in raw_skills],
                "cv_filename": app.cv_filename_snapshot,
                "cv_signed_download_url": signed_cv_url,
                "linkedin_url": (
                    None
                    if mask_contact_and_cv
                    else getattr(profile, "linkedin_url", None)
                ),
                "portfolio_url": (
                    None
                    if mask_contact_and_cv
                    else (
                        getattr(profile, "portfolio_github_url", None)
                        or getattr(profile, "portfolio_url", None)
                        or getattr(profile, "github_url", None)
                    )
                ),
                "email": (
                    "Locked — Activate plan to view"
                    if mask_contact_and_cv
                    else candidate_user.email
                ),
                "phone": None if mask_contact_and_cv else candidate_user.phone,
            },
        }
        if include_full_profile and not mask_contact_and_cv:
            raw_edus = _safe_loaded_list(profile, "educations")
            raw_projects = _safe_loaded_list(profile, "projects")
            raw_certs = _safe_loaded_list(profile, "certifications")
            events = _safe_loaded_list(app, "events")

            data["candidate"]["about_me"] = profile.about_me
            data["candidate"]["experiences"] = [
                {
                    "company_name": e.company_name,
                    "job_title": e.job_title,
                    "employment_type": e.employment_type,
                    "start_month": e.start_month,
                    "start_year": e.start_year,
                    "end_month": e.end_month,
                    "end_year": e.end_year,
                    "is_current": e.is_current,
                    "description": e.description,
                }
                for e in sorted_exps
            ]
            data["candidate"]["educations"] = [
                {
                    "qualification": ed.qualification,
                    "institution": ed.institution,
                    "field_of_study": ed.field_of_study,
                    "graduation_year": ed.graduation_year,
                    "is_currently_studying": getattr(
                        ed, "is_currently_studying", False
                    ),
                }
                for ed in raw_edus
            ]
            data["candidate"]["projects"] = [
                {
                    "project_name": p.project_name,
                    "organisation_name": p.organisation_name,
                    "start_month": p.start_month,
                    "start_year": p.start_year,
                    "end_month": p.end_month,
                    "end_year": p.end_year,
                    "is_ongoing": p.is_ongoing,
                    "description": p.description,
                    "project_url": p.project_url,
                }
                for p in raw_projects
            ]
            data["candidate"]["certifications"] = [
                {
                    "certification_name": c.certification_name,
                    "issuing_organisation": c.issuing_organisation,
                    "issue_year": c.issue_year,
                    "credential_url": c.credential_url,
                }
                for c in raw_certs
            ]
            data["timeline"] = [
                {
                    "from_status": ev.from_status,
                    "to_status": ev.to_status,
                    "note": ev.candidate_visible_note,
                    "timestamp": ev.created_at,
                }
                for ev in events
            ]
        return data

    @staticmethod
    async def apply_to_job(
        db: AsyncSession,
        user: User,
        job_id: UUID,
        payload: JobApplyRequest,
        background_tasks: BackgroundTasks,
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError(
                "Please set up your job seeker profile before applying to roles."
            )

        if profile.completeness_score < 40 and not profile.cv_public_id:
            raise Works24Exception(
                message="Please add a bit more detail to your profile or upload your CV before applying.",
                status_code=400,
                code="PROFILE_INCOMPLETE_FOR_APPLY",
            )

        job = await JobRepository.get_public_job_by_id(db, job_id)
        if not job:
            raise ResourceNotFoundError(
                "This job isn't active right now or may have closed."
            )

        if job.application_deadline and job.application_deadline < date.today():
            raise Works24Exception(
                message="Applications for this role closed on the deadline date.",
                status_code=400,
                code="JOB_APPLICATION_DEADLINE_PASSED",
            )

        existing = await ApplicationRepository.get_existing_application(
            db, job.id, profile.id
        )
        if existing:
            raise Works24Exception(
                message="You've already applied to this role. Check My Applications for live updates.",
                status_code=409,
                code="ALREADY_APPLIED",
            )

        fit = score_job_for_candidate(profile, job)
        expected_lpa = payload.expected_ctc_lpa
        if expected_lpa is None:
            ctc_ref = (
                profile.expected_annual_ctc_min
                or profile.expected_annual_ctc_max
            )
            if ctc_ref is not None:
                expected_lpa = round(ctc_ref / 100000, 2)

        notice_days = (
            payload.notice_period_days
            if payload.notice_period_days is not None
            else (
                0
                if profile.availability_type == "IMMEDIATE"
                else profile.notice_period_days
            )
        )

        application = JobApplication(
            job_id=job.id,
            candidate_profile_id=profile.id,
            company_id=job.company_id,
            cv_public_id_snapshot=profile.cv_public_id,
            cv_filename_snapshot=profile.cv_filename,
            cover_note=(
                payload.cover_note.strip() if payload.cover_note else None
            ),
            expected_ctc_lpa=expected_lpa,
            notice_period_days=notice_days,
            ai_match_score=fit["match_score"],
            ai_match_summary=fit["match_explanation"],
            skill_gap_snapshot=fit["skill_gap"],
            status="APPLIED",
        )
        db.add(application)
        await db.flush()

        db.add(
            ApplicationStatusEvent(
                application_id=application.id,
                from_status=None,
                to_status="APPLIED",
                actor_user_id=user.id,
                candidate_visible_note="Application submitted to the hiring team.",
                email_dispatched=True,
            )
        )

        job.applications_count += 1

        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="CANDIDATE_APPLIED_TO_JOB",
            resource_type="JOB_APPLICATION",
            resource_id=application.id,
        )

        poster_email = None
        if job.created_by_user_id and job.created_by_user_id != user.id:
            poster_email = (
                await db.execute(
                    select(User.email).where(User.id == job.created_by_user_id)
                )
            ).scalar_one_or_none()

            # In-app alert to Recruiter / Employer
            await NotificationService.emit(
                db,
                user_id=job.created_by_user_id,
                company_id=job.company_id,
                category="ATS",
                severity="INFO",
                title=f"New Applicant: {job.job_title}",
                message=f"{profile.full_name} applied ({fit['match_score']}% AI match).",
                action_url=f"/employer/jobs/{job.id}/applicants",
            )

        job_card = JobService.serialize_public_job_card(job)
        cand_name = profile.full_name
        cand_email = user.email
        job_title = job.job_title
        hiring_display = job_card["hiring_organisation_display"]
        match_score = fit["match_score"]
        match_summary = fit["match_explanation"]

        await db.commit()
        await ApplicationService._invalidate_pipeline_caches(
            job.company_id, profile.id
        )

        cand_subj, cand_html = build_candidate_applied_email(
            cand_name, job_title, hiring_display
        )
        background_tasks.add_task(
            send_transactional_email_bg, cand_email, cand_subj, cand_html
        )

        if poster_email:
            rec_subj, rec_html = build_recruiter_new_applicant_email(
                job_title, cand_name, match_score, match_summary
            )
            background_tasks.add_task(
                send_transactional_email_bg, poster_email, rec_subj, rec_html
            )

        hydrated = (
            await ApplicationRepository.get_candidate_application_detail(
                db, application.id, profile.id
            )
        )
        if not hydrated:
            raise ResourceNotFoundError(
                "Application created but could not be reloaded."
            )
        return {
            "message": "Your application has been sent to the hiring team.",
            "application": ApplicationService.serialize_candidate_application(
                hydrated
            ),
        }

    @staticmethod
    async def withdraw_application(
        db: AsyncSession, user: User, application_id: UUID
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError(
                "We couldn't find your candidate profile."
            )

        app = await ApplicationRepository.get_candidate_application_detail(
            db, application_id, profile.id
        )
        if not app:
            raise ResourceNotFoundError("We couldn't find that application.")

        if app.status in ("HIRED", "REJECTED", "WITHDRAWN"):
            raise Works24Exception(
                message=f"This application is already {app.status.lower().replace('_', ' ')} and can't be withdrawn.",
                status_code=400,
                code="CANNOT_WITHDRAW_APPLICATION",
            )

        prev = app.status
        app.status = "WITHDRAWN"
        app.updated_at = datetime.now(timezone.utc)
        db.add(
            ApplicationStatusEvent(
                application_id=app.id,
                from_status=prev,
                to_status="WITHDRAWN",
                actor_user_id=user.id,
                candidate_visible_note="Withdrawn by candidate.",
                email_dispatched=False,
            )
        )
        await log_audit_event(
            db=db,
            actor_user_id=user.id,
            action="CANDIDATE_WITHDREW_APPLICATION",
            resource_type="JOB_APPLICATION",
            resource_id=app.id,
        )
        await db.commit()
        await ApplicationService._invalidate_pipeline_caches(
            app.company_id, profile.id
        )
        hydrated = await ApplicationRepository.get_candidate_application_detail(
            db, app.id, profile.id
        )
        if not hydrated:
            raise ResourceNotFoundError(
                "Application updated but could not be reloaded."
            )
        return ApplicationService.serialize_candidate_application(hydrated)

    @staticmethod
    async def open_applicant_in_ats(
        db: AsyncSession,
        company_id: UUID,
        application_id: UUID,
        actor_user: User,
    ) -> dict:
        await PlatformBillingService.assert_company_entitlement_active(
            db=db, company_id=company_id
        )

        record = await ApplicationRepository.get_employer_application_detail(
            db, application_id, company_id
        )
        if not record:
            raise ResourceNotFoundError(
                "We couldn't find that application in your company pipeline."
            )
        app, profile, cand_user = record

        await EngagementRepository.record_profile_view_dedup(
            db=db,
            candidate_profile_id=profile.id,
            viewer_company_id=company_id,
            viewer_user_id=actor_user.id,
            view_source="ATS_APPLICATION_REVIEW",
        )

        if app.status == "APPLIED":
            now = datetime.now(timezone.utc)
            app.status = "VIEWED"
            app.viewed_at = now
            app.updated_at = now
            db.add(
                ApplicationStatusEvent(
                    application_id=app.id,
                    from_status="APPLIED",
                    to_status="VIEWED",
                    actor_user_id=actor_user.id,
                    candidate_visible_note="Application opened by hiring team.",
                    email_dispatched=False,
                )
            )
            await db.commit()
            await ApplicationService._invalidate_pipeline_caches(
                company_id, profile.id
            )
            refreshed = await ApplicationRepository.get_employer_application_detail(
                db, application_id, company_id
            )
            if refreshed:
                app, profile, cand_user = refreshed
        else:
            await db.commit()

        return ApplicationService.serialize_ats_applicant(
            app,
            profile,
            cand_user,
            include_full_profile=True,
            mask_contact_and_cv=False,
        )

    @staticmethod
    async def transition_ats_stage(
        db: AsyncSession,
        company_id: UUID,
        application_id: UUID,
        actor_user: User,
        payload: AtsStageTransitionRequest,
        background_tasks: BackgroundTasks,
    ) -> dict:
        await PlatformBillingService.assert_company_entitlement_active(
            db=db, company_id=company_id
        )

        record = await ApplicationRepository.get_employer_application_detail(
            db, application_id, company_id
        )
        if not record:
            raise ResourceNotFoundError(
                "We couldn't find that application in your company pipeline."
            )
        app, profile, cand_user = record

        allowed_next = ALLOWED_ATS_TRANSITIONS.get(app.status, set())
        if payload.new_status not in allowed_next:
            raise Works24Exception(
                message=f"Can't move an application from {app.status.replace('_', ' ').lower()} to {payload.new_status.replace('_', ' ').lower()}.",
                status_code=400,
                code="INVALID_ATS_STAGE_TRANSITION",
            )

        now = datetime.now(timezone.utc)
        prev_status = app.status
        app.status = payload.new_status
        app.updated_at = now

        if not app.viewed_at:
            app.viewed_at = now
        if payload.new_status == "SHORTLISTED" and not app.shortlisted_at:
            app.shortlisted_at = now
        if payload.new_status == "INTERVIEW_SCHEDULED" and payload.interview_details:
            app.interview_scheduled_at = now
            app.interview_details_json = payload.interview_details.model_dump()
        if payload.new_status == "REJECTED" and payload.rejection_reason:
            app.rejection_reason = payload.rejection_reason.strip()
        if payload.recruiter_internal_notes is not None:
            app.recruiter_internal_notes = (
                payload.recruiter_internal_notes.strip()
            )

        vis_pref = (
            await db.execute(
                select(
                    CandidateVisibilitySetting.application_status_emails_enabled
                ).where(
                    CandidateVisibilitySetting.candidate_profile_id == profile.id
                )
            )
        ).scalar_one_or_none()
        can_email_candidate = True if vis_pref is None else bool(vis_pref)

        email_pkg = None
        if cand_user.id != actor_user.id and can_email_candidate:
            job_card = JobService.serialize_public_job_card(app.job)
            email_pkg = build_candidate_stage_update_email(
                candidate_name=profile.full_name,
                job_title=app.job.job_title,
                hiring_display=job_card["hiring_organisation_display"],
                new_status=payload.new_status,
                interview_details=app.interview_details_json,
                candidate_note=payload.candidate_visible_note,
            )

        # In-app alert to Candidate on ATS stage update
        if cand_user.id != actor_user.id:
            stage_label = payload.new_status.replace("_", " ").title()
            await NotificationService.emit(
                db,
                user_id=cand_user.id,
                category="ATS",
                severity=(
                    "SUCCESS"
                    if payload.new_status
                    in ("SHORTLISTED", "INTERVIEW_SCHEDULED", "OFFERED", "HIRED")
                    else "INFO"
                ),
                title=f"Application Update: {app.job.job_title}",
                message=f"Your application status moved to {stage_label}.",
                action_url="/candidate/applications",
            )

        db.add(
            ApplicationStatusEvent(
                application_id=app.id,
                from_status=prev_status,
                to_status=payload.new_status,
                actor_user_id=actor_user.id,
                candidate_visible_note=payload.candidate_visible_note,
                email_dispatched=bool(email_pkg),
            )
        )

        await log_audit_event(
            db=db,
            actor_user_id=actor_user.id,
            action=f"ATS_STAGE_{payload.new_status}",
            resource_type="JOB_APPLICATION",
            resource_id=app.id,
        )
        cand_email = cand_user.email
        await db.commit()
        await ApplicationService._invalidate_pipeline_caches(
            company_id, profile.id
        )

        if email_pkg:
            subj, html = email_pkg
            background_tasks.add_task(
                send_transactional_email_bg, cand_email, subj, html
            )

        refreshed = await ApplicationRepository.get_employer_application_detail(
            db, application_id, company_id
        )
        if refreshed:
            app, profile, cand_user = refreshed
        return ApplicationService.serialize_ats_applicant(
            app,
            profile,
            cand_user,
            include_full_profile=True,
            mask_contact_and_cv=False,
        )