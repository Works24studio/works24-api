from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.cv_intelligence_governance.repository import CvIntelligenceGovernanceRepository
from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError
from app.core.storage import generate_signed_cv_url
from app.platform.modules.cv_intelligence.service import CvQualityService, CvSyncService
from app.shared.models.user import User


class CvIntelligenceGovernanceService:
    @staticmethod
    async def get_detail(db: AsyncSession, profile_id: UUID) -> dict:
        record = await CvIntelligenceGovernanceRepository.get_analysis_by_profile_id(db, profile_id)
        if not record:
            raise ResourceNotFoundError("No CV analysis record found for this candidate profile.")

        analysis, profile, user = record
        signed_url = (
            generate_signed_cv_url(profile.cv_public_id, expires_in_seconds=900)
            if profile.cv_public_id
            else None
        )

        return {
            "analysis_id": analysis.id,
            "profile_id": profile.id,
            "user_id": user.id,
            "full_name": profile.full_name,
            "email": user.email,
            "experience_mode": profile.experience_mode,
            "cv_filename": profile.cv_filename,
            "cv_sha256": analysis.cv_sha256,
            "file_ext": analysis.file_ext,
            "is_readable": analysis.is_readable,
            "cv_signed_view_url": signed_url,
            "quality_score": float(analysis.quality_score) if analysis.quality_score is not None else None,
            "quality_report_json": analysis.quality_report_json or {},
            "match_percentage": profile.cv_match_score,
            "sync_report_json": analysis.sync_report_json or {},
            "parsed_cv_json": analysis.parsed_cv_json or {},
            "raw_text_preview": analysis.raw_text_preview,
            "analyzed_at": analysis.analyzed_at,
        }

    @staticmethod
    async def force_reanalyze_candidate_cv(
        db: AsyncSession, profile_id: UUID, admin_user: User
    ) -> dict:
        record = await CvIntelligenceGovernanceRepository.get_analysis_by_profile_id(db, profile_id)
        if not record:
            raise ResourceNotFoundError("Candidate profile or CV analysis not found.")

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
        return await CvIntelligenceGovernanceService.get_detail(db, profile.id)