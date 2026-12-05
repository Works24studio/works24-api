import asyncio
import logging
from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.candidate_governance.repository import CandidateGovernanceRepository
from app.admin.modules.candidate_governance.schemas import CandidateProfileModerationRequest
from app.core.audit import log_audit_event
from app.core.config import settings
from app.core.email import send_email
from app.core.exceptions import ResourceNotFoundError
from app.core.redis import cache_delete, cache_get_json, cache_set_json
from app.core.storage import generate_signed_resume_url
from app.platform.modules.candidate.completeness import calculate_profile_completeness
from app.platform.modules.candidate.tenure_engine import format_tenure_label
from app.shared.models.user import User

logger = logging.getLogger(__name__)


def _detail_cache_key(profile_id: UUID) -> str:
    return f"admin:cand_gov:detail:{profile_id}"


def _fire_and_forget_moderation_email(to_email: str, subject: str, html_body: str) -> None:
    task = asyncio.create_task(send_email(to_email=to_email, subject=subject, html_body=html_body))

    def _on_done(t: asyncio.Task) -> None:
        if not t.cancelled() and t.exception():
            logger.warning("Candidate moderation email failed for %s: %s", to_email, t.exception())

    task.add_done_callback(_on_done)


class CandidateGovernanceService:
    @staticmethod
    async def invalidate_candidate_cache(profile_id: UUID) -> None:
        await cache_delete(_detail_cache_key(profile_id), f"admin:cv_gov:detail:{profile_id}")

    @staticmethod
    async def get_candidate_detail(db: AsyncSession, profile_id: UUID) -> dict:
        cache_key = _detail_cache_key(profile_id)
        cached = await cache_get_json(cache_key)
        if cached:
            # Always refresh the 15-minute signed CV URL on read
            cv_public_id = cached.pop("_cv_public_id", None)
            file_ext = cached.get("cv_analysis", {}).get("file_ext")
            fresh_url = (
                generate_signed_resume_url(cv_public_id, expires_in_seconds=900, file_ext=file_ext)
                if cv_public_id
                else None
            )
            cached["cv_signed_view_url"] = fresh_url
            if isinstance(cached.get("cv_analysis"), dict):
                cached["cv_analysis"]["cv_signed_view_url"] = fresh_url
            return cached

        record = await CandidateGovernanceRepository.get_candidate_with_user(db, profile_id)
        if not record:
            raise ResourceNotFoundError("We couldn't find that candidate profile.")

        profile, user = record
        cv_analysis = await CandidateGovernanceRepository.get_latest_cv_analysis(db, profile.id)
        audit_rows = await CandidateGovernanceRepository.list_candidate_audit_actions(
            db=db, profile_id=profile.id, user_id=user.id, limit=20
        )

        completeness = calculate_profile_completeness(profile, user_is_verified=user.is_verified)

        sorted_exps = sorted(
            profile.experiences or [],
            key=lambda e: (
                1 if e.is_current else 0,
                e.start_year or 0,
                e.start_month or 0,
            ),
            reverse=True,
        )
        latest_exp = sorted_exps[0] if sorted_exps else None

        file_ext = (
            cv_analysis.file_ext
            if cv_analysis and cv_analysis.file_ext
            else ((profile.cv_filename or "").rsplit(".", 1)[-1].lower() if profile.cv_filename else None)
        )
        signed_cv_url = (
            generate_signed_resume_url(profile.cv_public_id, expires_in_seconds=900, file_ext=file_ext)
            if profile.cv_public_id
            else None
        )

        cv_quality_val = float(profile.cv_quality_score) if profile.cv_quality_score is not None else None
        sync_badge = (
            (cv_analysis.sync_report_json or {}).get("header_badge")
            if cv_analysis and isinstance(cv_analysis.sync_report_json, dict)
            else None
        )

        cv_snapshot = {
            "has_cv": bool(profile.cv_public_id),
            "cv_filename": profile.cv_filename,
            "cv_uploaded_at": profile.cv_uploaded_at,
            "cv_signed_view_url": signed_cv_url,
            "file_ext": file_ext,
            "cv_sha256": cv_analysis.cv_sha256 if cv_analysis else None,
            "is_readable": cv_analysis.is_readable if cv_analysis else None,
            "cv_quality_score": cv_quality_val,
            "cv_match_score": profile.cv_match_score,
            "sync_badge": sync_badge,
            "analyzed_at": cv_analysis.analyzed_at if cv_analysis else None,
        }

        payload = {
            "_cv_public_id": profile.cv_public_id,
            "profile_id": profile.id,
            "user_id": user.id,
            "email": user.email,
            "phone": user.phone,
            "account_status": user.account_status,
            "is_verified": user.is_verified,
            "profile_status": profile.profile_status,
            "experience_mode": profile.experience_mode,
            "current_employment_status": profile.current_employment_status,
            "full_name": profile.full_name,
            "current_city": profile.current_city,
            "headline": profile.headline,
            "about_me": profile.about_me,
            "date_of_birth": profile.date_of_birth,
            "latest_job_title": latest_exp.job_title if latest_exp else None,
            "latest_employer": latest_exp.company_name if latest_exp else None,
            "total_experience_months": profile.total_experience_months,
            "total_experience_label": format_tenure_label(profile.total_experience_months),
            "completeness_score": completeness["completeness_score"],
            "missing_items": completeness["missing_items"],
            "cv_quality_score": cv_quality_val,
            "cv_match_score": profile.cv_match_score,
            "cv_filename": profile.cv_filename,
            "cv_uploaded_at": profile.cv_uploaded_at,
            "cv_signed_view_url": signed_cv_url,
            "cv_analysis": cv_snapshot,
            "linkedin_url": profile.linkedin_url,
            "portfolio_github_url": profile.portfolio_github_url,
            "preferred_job_roles": profile.preferred_job_roles or [],
            "preferred_industries": profile.preferred_industries or [],
            "preferred_employment_types": profile.preferred_employment_types or [],
            "work_mode": profile.work_mode,
            "preferred_work_locations": profile.preferred_work_locations or [],
            "expected_annual_ctc_min": (
                float(profile.expected_annual_ctc_min)
                if profile.expected_annual_ctc_min is not None
                else None
            ),
            "expected_annual_ctc_max": (
                float(profile.expected_annual_ctc_max)
                if profile.expected_annual_ctc_max is not None
                else None
            ),
            "availability_type": profile.availability_type,
            "notice_period_days": profile.notice_period_days,
            "available_from_date": profile.available_from_date,
            "experiences": [
                {
                    "id": e.id,
                    "company_name": e.company_name,
                    "job_title": e.job_title,
                    "employment_type": e.employment_type,
                    "start_month": e.start_month,
                    "start_year": e.start_year,
                    "end_month": e.end_month,
                    "end_year": e.end_year,
                    "is_current": e.is_current,
                    "description": e.description,
                    "salary_amount": float(e.salary_amount) if e.salary_amount is not None else None,
                    "salary_frequency": e.salary_frequency,
                }
                for e in sorted_exps
            ],
            "projects": [
                {
                    "id": p.id,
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
                for p in (profile.projects or [])
            ],
            "educations": [
                {
                    "id": ed.id,
                    "qualification": ed.qualification,
                    "institution": ed.institution,
                    "field_of_study": ed.field_of_study,
                    "graduation_year": ed.graduation_year,
                    "is_currently_studying": ed.is_currently_studying,
                }
                for ed in (profile.educations or [])
            ],
            "skills": [
                {
                    "id": s.id,
                    "raw_name": s.raw_name,
                    "canonical_name": s.canonical_name,
                    "is_pinned": s.is_pinned,
                }
                for s in (profile.skills or [])
            ],
            "certifications": [
                {
                    "id": c.id,
                    "certification_name": c.certification_name,
                    "issuing_organisation": c.issuing_organisation,
                    "issue_year": c.issue_year,
                    "credential_url": c.credential_url,
                }
                for c in (profile.certifications or [])
            ],
            "recent_admin_actions": [
                {
                    "id": log.id,
                    "actor_user_id": log.actor_user_id,
                    "action": log.action,
                    "resource_type": log.resource_type,
                    "resource_id": log.resource_id,
                    "ip_address": getattr(log, "ip_address", None),
                    "created_at": log.created_at,
                }
                for log in audit_rows
            ],
            "terms_accepted_at": profile.terms_accepted_at,
            "profile_updated_at": profile.profile_updated_at,
            "created_at": profile.created_at,
        }

        await cache_set_json(cache_key, payload, ttl_seconds=30)
        return {k: v for k, v in payload.items() if k != "_cv_public_id"}

    @staticmethod
    async def list_candidate_actions(db: AsyncSession, profile_id: UUID) -> list[dict]:
        record = await CandidateGovernanceRepository.get_candidate_with_user(db, profile_id)
        if not record:
            raise ResourceNotFoundError("We couldn't find that candidate profile.")
        profile, user = record
        rows = await CandidateGovernanceRepository.list_candidate_audit_actions(
            db=db, profile_id=profile.id, user_id=user.id, limit=50
        )
        return [
            {
                "id": log.id,
                "actor_user_id": log.actor_user_id,
                "action": log.action,
                "resource_type": log.resource_type,
                "resource_id": log.resource_id,
                "ip_address": getattr(log, "ip_address", None),
                "created_at": log.created_at,
            }
            for log in rows
        ]

    @staticmethod
    async def moderate_candidate_profile(
        db: AsyncSession,
        profile_id: UUID,
        admin_user: User,
        payload: CandidateProfileModerationRequest,
    ) -> dict:
        record = await CandidateGovernanceRepository.get_candidate_with_user(db, profile_id)
        if not record:
            raise ResourceNotFoundError("We couldn't find that candidate profile.")

        profile, user = record
        profile.profile_status = payload.profile_status

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"CANDIDATE_PROFILE_SET_{payload.profile_status}",
            resource_type="CANDIDATE_PROFILE",
            resource_id=profile.id,
        )
        await db.commit()
        await CandidateGovernanceService.invalidate_candidate_cache(profile.id)

        if payload.profile_status == "DRAFT" and payload.reason:
            _fire_and_forget_moderation_email(
                to_email=user.email,
                subject="Update on Your Works24 Candidate Profile",
                html_body=(
                    f"<p>Hi {profile.full_name},</p>"
                    f"<p>Your Works24 profile has been moved back to <strong>Draft</strong> mode by our review team.</p>"
                    f"<p><strong>Note:</strong> {payload.reason.strip()}</p>"
                    f"<p>You can review and publish your profile anytime on <a href='{settings.CANDIDATE_PORTAL_URL}'>Works24</a>.</p>"
                ),
            )

        return await CandidateGovernanceService.get_candidate_detail(db, profile.id)