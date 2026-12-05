from datetime import datetime, timezone
from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.cv_intelligence_governance.repository import CvIntelligenceGovernanceRepository
from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError
from app.core.redis import cache_delete, cache_get_json, cache_set_json
from app.core.storage import generate_signed_cv_url
from app.platform.modules.cv_intelligence.report_generator import build_pulse_audit_pdf
from app.platform.modules.cv_intelligence.service import CvQualityService, CvSyncService
from app.shared.models.user import User


class CvIntelligenceGovernanceService:
    @staticmethod
    def _detail_cache_key(profile_id: UUID) -> str:
        return f"admin:cv_gov:detail:{profile_id}"

    @staticmethod
    def _format_structured_cv(parsed_cv: dict) -> dict:
        return {
            "detected_name": parsed_cv.get("detected_name"),
            "detected_headline": parsed_cv.get("detected_headline"),
            "detected_city": parsed_cv.get("detected_city"),
            "emails": parsed_cv.get("emails", []),
            "phones": parsed_cv.get("phones", []),
            "linkedin_urls": parsed_cv.get("linkedin_urls", []),
            "portfolio_urls": parsed_cv.get("portfolio_urls", []),
            "word_count": parsed_cv.get("word_count", 0),
            "page_count": parsed_cv.get("page_count", 1),
            "ats_parse_rate": parsed_cv.get("ats_parse_rate", 0),
            "sections_present": parsed_cv.get("sections_present", {}),
            "experiences": parsed_cv.get("experiences", []),
            "educations": parsed_cv.get("educations", []),
            "extracted_skills": parsed_cv.get("extracted_skills", []),
            "quantified_metrics": parsed_cv.get("quantified_metrics", []),
            "detected_soft_skills": parsed_cv.get("detected_soft_skills", []),
            "leadership_hits": parsed_cv.get("leadership_hits", []),
            "bias_triggers": parsed_cv.get("bias_triggers", []),
            "typos_found": parsed_cv.get("typos_found", []),
        }

    @staticmethod
    async def get_detail(db: AsyncSession, profile_id: UUID) -> dict:
        cache_key = CvIntelligenceGovernanceService._detail_cache_key(profile_id)
        cached = await cache_get_json(cache_key)
        if cached:
            # Always mint a fresh 15-minute signed resume URL even on cached metadata hits
            if cached.get("_cv_public_id"):
                cached["cv_signed_view_url"] = generate_signed_cv_url(
                    cached["_cv_public_id"],
                    expires_in_seconds=900,
                    file_ext=cached.get("file_ext"),
                )
            return cached

        record = await CvIntelligenceGovernanceRepository.get_analysis_by_profile_id(db, profile_id)
        if not record:
            raise ResourceNotFoundError("No CV intelligence record was found for this candidate profile.")

        analysis, profile, user = record
        parsed_cv = analysis.parsed_cv_json or {}
        quality_report = analysis.quality_report_json or {}
        sync_report = analysis.sync_report_json or {}

        signed_url = (
            generate_signed_cv_url(
                profile.cv_public_id,
                expires_in_seconds=900,
                file_ext=analysis.file_ext,
            )
            if profile.cv_public_id
            else None
        )

        q_score = float(analysis.quality_score) if analysis.quality_score is not None else None
        score_100 = quality_report.get("overall_score_100")
        if score_100 is None and q_score is not None:
            score_100 = int(round(q_score * 10))

        payload = {
            "_cv_public_id": profile.cv_public_id,
            "analysis_id": analysis.id,
            "profile_id": profile.id,
            "user_id": user.id,
            "full_name": profile.full_name,
            "email": user.email,
            "phone": user.phone,
            "experience_mode": profile.experience_mode,
            "cv_filename": profile.cv_filename,
            "cv_sha256": analysis.cv_sha256,
            "file_ext": analysis.file_ext,
            "is_readable": analysis.is_readable,
            "cv_signed_view_url": signed_url,
            "quality_score": q_score,
            "overall_score_100": score_100,
            "ats_parse_rate": quality_report.get("ats_parse_rate") or parsed_cv.get("ats_parse_rate"),
            "detected_persona": quality_report.get("detected_persona"),
            "peer_benchmark": quality_report.get("peer_benchmark"),
            "headline_feedback": quality_report.get("headline_feedback"),
            "formatted_cv": CvIntelligenceGovernanceService._format_structured_cv(parsed_cv),
            "pillars": quality_report.get("pillars", []),
            "bullet_rewrites": quality_report.get("bullet_rewrites", []),
            "quality_report_json": quality_report,
            "match_percentage": profile.cv_match_score,
            "sync_report_json": sync_report,
            "parsed_cv_json": parsed_cv,
            "raw_text_preview": analysis.raw_text_preview,
            "analyzed_at": analysis.analyzed_at,
        }
        await cache_set_json(cache_key, payload, ttl_seconds=90)
        return payload

    @staticmethod
    async def force_reanalyze_candidate_cv(
        db: AsyncSession, profile_id: UUID, admin_user: User
    ) -> dict:
        record = await CvIntelligenceGovernanceRepository.get_analysis_by_profile_id(db, profile_id)
        if not record:
            raise ResourceNotFoundError("Candidate profile or CV analysis record not found.")

        _, profile, candidate_user = record
        await CvQualityService.evaluate_cv_quality(db=db, user=candidate_user, force_reparse=True)
        await CvSyncService.get_sync_comparison(db=db, user=candidate_user)

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action="ADMIN_FORCED_CV_REANALYSIS",
            resource_type="CANDIDATE_PROFILE",
            resource_id=profile.id,
        )
        await db.commit()

        await cache_delete(CvIntelligenceGovernanceService._detail_cache_key(profile.id))
        await CvIntelligenceGovernanceRepository.invalidate_telemetry_cache()
        return await CvIntelligenceGovernanceService.get_detail(db, profile.id)

    @staticmethod
    async def bulk_reanalyze_cvs(
        db: AsyncSession, profile_ids: list[UUID], admin_user: User
    ) -> dict:
        succeeded = 0
        failed: list[str] = []
        for pid in profile_ids:
            try:
                await CvIntelligenceGovernanceService.force_reanalyze_candidate_cv(
                    db=db, profile_id=pid, admin_user=admin_user
                )
                succeeded += 1
            except Exception as exc:
                failed.append(f"{pid}: {exc}")
        return {
            "requested": len(profile_ids),
            "succeeded": succeeded,
            "failed_count": len(failed),
            "errors": failed,
        }

    @staticmethod
    async def override_readability_status(
        db: AsyncSession,
        profile_id: UUID,
        is_readable: bool,
        admin_note: str,
        admin_user: User,
    ) -> dict:
        record = await CvIntelligenceGovernanceRepository.get_analysis_by_profile_id(db, profile_id)
        if not record:
            raise ResourceNotFoundError("Candidate CV analysis record not found.")

        analysis, profile, _ = record
        analysis.is_readable = is_readable
        analysis.analyzed_at = datetime.now(timezone.utc)
        if not is_readable:
            analysis.quality_score = 0.0
            profile.cv_quality_score = 0.0

        await log_audit_event(
            db=db,
            actor_user_id=admin_user.id,
            action=f"ADMIN_CV_READABILITY_SET_{'READABLE' if is_readable else 'UNREADABLE'}",
            resource_type="CANDIDATE_PROFILE",
            resource_id=profile.id,
        )
        await db.commit()

        await cache_delete(CvIntelligenceGovernanceService._detail_cache_key(profile.id))
        await CvIntelligenceGovernanceRepository.invalidate_telemetry_cache()
        return await CvIntelligenceGovernanceService.get_detail(db, profile.id)

    @staticmethod
    async def download_admin_pulse_pdf(db: AsyncSession, profile_id: UUID) -> tuple[bytes, str]:
        detail = await CvIntelligenceGovernanceService.get_detail(db, profile_id)
        pdf_bytes = build_pulse_audit_pdf(
            candidate_name=detail["full_name"] or "Candidate",
            cv_filename=detail["cv_filename"] or "Resume.pdf",
            quality_report=detail["quality_report_json"],
            sync_report=detail["sync_report_json"],
        )
        safe_name = "".join(c if c.isalnum() else "_" for c in (detail["full_name"] or "Candidate")).strip("_")
        return pdf_bytes, f"Works24_Admin_Pulse_Audit_{safe_name or 'Candidate'}.pdf"