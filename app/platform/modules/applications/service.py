from datetime import date, datetime, timezone
from uuid import UUID
from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.core.storage import generate_signed_cv_url
from app.platform.modules.applications.notifications import (
    build_candidate_applied_email,
    build_candidate_stage_update_email,
    build_recruiter_new_applicant_email,
    send_transactional_email_bg,
)
from app.platform.modules.applications.repository import ApplicationRepository
from app.platform.modules.applications.schemas import AtsStageTransitionRequest, JobApplyRequest
from app.platform.modules.candidate.repository import CandidateRepository
from app.platform.modules.candidate.tenure_engine import format_tenure_label
from app.platform.modules.engagement.repository import EngagementRepository
from app.platform.modules.jobs.matching_engine import score_job_for_candidate
from app.platform.modules.jobs.repository import JobRepository
from app.platform.modules.jobs.service import JobService
from app.shared.models.application import ApplicationStatusEvent, JobApplication
from app.shared.models.user import User


class ApplicationService:
    @staticmethod
    def serialize_candidate_application(app: JobApplication) -> dict:
        job_card = JobService.serialize_public_job_card(app.job)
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
                "hiring_organisation_display": job_card["hiring_organisation_display"],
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
                for ev in (app.events or [])
            ],
        }

    @staticmethod
    def serialize_ats_applicant(
        app: JobApplication,
        profile,
        candidate_user: User,
        include_full_profile: bool = False,
    ) -> dict:
        signed_cv_url = (
            generate_signed_cv_url(app.cv_public_id_snapshot, expires_in_seconds=900)
            if app.cv_public_id_snapshot
            else None
        )
        latest_exp = profile.experiences[0] if profile.experiences else None

        data = {
            "application_id": app.id,
            "job_id": app.job_id,
            "status": app.status,
            "ai_match_score": app.ai_match_score,
            "ai_match_summary": app.ai_match_summary,
            "skill_gap": app.skill_gap_snapshot,
            "applied_at": app.applied_at,
            "viewed_at": app.viewed_at,
            "shortlisted_at": app.shortlisted_at,
            "interview_scheduled_at": app.interview_scheduled_at,
            "interview_details": app.interview_details_json or None,
            "recruiter_internal_notes": app.recruiter_internal_notes,
            "candidate": {
                "profile_id": profile.id,
                "full_name": profile.full_name,
                "headline": profile.headline,
                "current_city": profile.current_city,
                "experience_mode": profile.experience_mode,
                "total_experience_months": profile.total_experience_months,
                "total_experience_label": format_tenure_label(profile.total_experience_months),
                "latest_role": f"{latest_exp.job_title} at {latest_exp.company_name}" if latest_exp else None,
                "notice_period_days": (
                    app.notice_period_days if app.notice_period_days is not None else profile.notice_period_days
                ),
                "expected_ctc_lpa": float(app.expected_ctc_lpa) if app.expected_ctc_lpa is not None else None,
                "skills": [s.canonical_name for s in profile.skills],
                "cv_filename": app.cv_filename_snapshot,
                "cv_signed_download_url": signed_cv_url,
                "linkedin_url": getattr(profile, "linkedin_url", None),
                "portfolio_url": (
                    getattr(profile, "portfolio_url", None)
                    or getattr(profile, "portfolio_or_github_url", None)
                    or getattr(profile, "github_url", None)
                ),
                "email": candidate_user.email,
                "phone": candidate_user.phone,
            },
        }
        if include_full_profile:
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
                for e in profile.experiences
            ]
            data["candidate"]["educations"] = [
                {
                    "qualification": ed.qualification,
                    "institution": ed.institution,
                    "field_of_study": ed.field_of_study,
                    "graduation_year": ed.graduation_year,
                }
                for ed in profile.educations
            ]
            data["timeline"] = [
                {
                    "from_status": ev.from_status,
                    "to_status": ev.to_status,
                    "note": ev.candidate_visible_note,
                    "timestamp": ev.created_at,
                }
                for ev in (app.events or [])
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
            raise ResourceNotFoundError("Complete your Job Seeker profile before applying to jobs.")

        if profile.completeness_score < 40 and not profile.cv_public_id:
            raise Works24Exception(
                message="Please complete your basic profile details or upload a CV before applying.",
                status_code=400,
                code="PROFILE_INCOMPLETE_FOR_APPLY",
            )

        job = await JobRepository.get_public_job_by_id(db, job_id)
        if not job:
            raise ResourceNotFoundError("Job posting not found or no longer active.")

        if job.application_deadline and job.application_deadline < date.today():
            raise Works24Exception(
                message="The application deadline for this role has passed.",
                status_code=400,
                code="JOB_APPLICATION_DEADLINE_PASSED",
            )

        existing = await ApplicationRepository.get_existing_application(db, job.id, profile.id)
        if existing:
            raise Works24Exception(
                message="You have already applied to this job. Track progress in My Applications.",
                status_code=409,
                code="ALREADY_APPLIED",
            )

        fit = score_job_for_candidate(profile, job)
        expected_lpa = payload.expected_ctc_lpa
        if expected_lpa is None and profile.expected_annual_ctc_min:
            expected_lpa = round(profile.expected_annual_ctc_min / 100000, 2)

        notice_days = (
            payload.notice_period_days
            if payload.notice_period_days is not None
            else (0 if profile.availability_type == "IMMEDIATE" else profile.notice_period_days)
        )

        application = JobApplication(
            job_id=job.id,
            candidate_profile_id=profile.id,
            company_id=job.company_id,
            cv_public_id_snapshot=profile.cv_public_id,
            cv_filename_snapshot=profile.cv_filename,
            cover_note=payload.cover_note.strip() if payload.cover_note else None,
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
                candidate_visible_note="Application submitted to hiring team.",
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

        # Fetch job creator email for instant recruiter notification (suppress if self-actor)
        poster_email = None
        if job.created_by_user_id and job.created_by_user_id != user.id:
            poster_email = (
                await db.execute(select(User.email).where(User.id == job.created_by_user_id))
            ).scalar_one_or_none()

        job_card = JobService.serialize_public_job_card(job)
        cand_name = profile.full_name
        cand_email = user.email
        job_title = job.job_title
        hiring_display = job_card["hiring_organisation_display"]
        match_score = fit["match_score"]
        match_summary = fit["match_explanation"]

        await db.commit()

        # Queue real-time Resend emails in background
        cand_subj, cand_html = build_candidate_applied_email(cand_name, job_title, hiring_display)
        background_tasks.add_task(send_transactional_email_bg, cand_email, cand_subj, cand_html)

        if poster_email:
            rec_subj, rec_html = build_recruiter_new_applicant_email(
                job_title, cand_name, match_score, match_summary
            )
            background_tasks.add_task(send_transactional_email_bg, poster_email, rec_subj, rec_html)

        hydrated = await ApplicationRepository.get_candidate_application_detail(db, application.id, profile.id)
        return {
            "message": "Application submitted successfully!",
            "application": ApplicationService.serialize_candidate_application(hydrated),
        }

    @staticmethod
    async def withdraw_application(
        db: AsyncSession, user: User, application_id: UUID
    ) -> dict:
        profile = await CandidateRepository.get_profile_by_user_id(db, user.id)
        if not profile:
            raise ResourceNotFoundError("Candidate profile not found.")

        app = await ApplicationRepository.get_candidate_application_detail(db, application_id, profile.id)
        if not app:
            raise ResourceNotFoundError("Application not found.")

        if app.status in ("HIRED", "REJECTED", "WITHDRAWN"):
            raise Works24Exception(
                message=f"Cannot withdraw an application that is already {app.status}.",
                status_code=400,
                code="CANNOT_WITHDRAW_APPLICATION",
            )

        prev = app.status
        app.status = "WITHDRAWN"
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
        hydrated = await ApplicationRepository.get_candidate_application_detail(db, app.id, profile.id)
        return ApplicationService.serialize_candidate_application(hydrated)

    @staticmethod
    async def open_applicant_in_ats(
        db: AsyncSession,
        company_id: UUID,
        application_id: UUID,
        actor_user: User,
    ) -> dict:
        """Opens full candidate ATS card; logs recruiter profile view and transitions APPLIED -> VIEWED."""
        record = await ApplicationRepository.get_employer_application_detail(db, application_id, company_id)
        if not record:
            raise ResourceNotFoundError("Application not found in your company ATS.")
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
            db.add(
                ApplicationStatusEvent(
                    application_id=app.id,
                    from_status="APPLIED",
                    to_status="VIEWED",
                    actor_user_id=actor_user.id,
                    candidate_visible_note="Application viewed by hiring team.",
                    email_dispatched=False,
                )
            )

        await db.commit()
        record = await ApplicationRepository.get_employer_application_detail(db, application_id, company_id)
        app, profile, cand_user = record
        return ApplicationService.serialize_ats_applicant(app, profile, cand_user, include_full_profile=True)

    @staticmethod
    async def transition_ats_stage(
        db: AsyncSession,
        company_id: UUID,
        application_id: UUID,
        actor_user: User,
        payload: AtsStageTransitionRequest,
        background_tasks: BackgroundTasks,
    ) -> dict:
        record = await ApplicationRepository.get_employer_application_detail(db, application_id, company_id)
        if not record:
            raise ResourceNotFoundError("Application not found in your company ATS.")
        app, profile, cand_user = record

        if app.status == "WITHDRAWN":
            raise Works24Exception(
                message="Candidate has already withdrawn this application.",
                status_code=400,
                code="APPLICATION_WITHDRAWN",
            )

        now = datetime.now(timezone.utc)
        prev_status = app.status
        app.status = payload.new_status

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
            app.recruiter_internal_notes = payload.recruiter_internal_notes.strip()

        email_pkg = None
        if cand_user.id != actor_user.id:
            job_card = JobService.serialize_public_job_card(app.job)
            email_pkg = build_candidate_stage_update_email(
                candidate_name=profile.full_name,
                job_title=app.job.job_title,
                hiring_display=job_card["hiring_organisation_display"],
                new_status=payload.new_status,
                interview_details=app.interview_details_json,
                candidate_note=payload.candidate_visible_note,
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

        if email_pkg:
            subj, html = email_pkg
            background_tasks.add_task(send_transactional_email_bg, cand_email, subj, html)

        refreshed = await ApplicationRepository.get_employer_application_detail(db, application_id, company_id)
        app, profile, cand_user = refreshed
        return ApplicationService.serialize_ats_applicant(app, profile, cand_user, include_full_profile=True)