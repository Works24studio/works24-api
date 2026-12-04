from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.cv_intelligence_governance.repository import CvIntelligenceGovernanceRepository
from app.admin.modules.cv_intelligence_governance.schemas import (
    AdminCvAnalysisDetailResponse,
    AdminCvAnalysisListItem,
    CvIntelligenceTelemetryResponse,
)
from app.admin.modules.cv_intelligence_governance.service import CvIntelligenceGovernanceService
from app.core.database import get_db
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/cv-intelligence", tags=["Admin CV Intelligence Governance"])


@router.get("/telemetry", response_model=CvIntelligenceTelemetryResponse, status_code=status.HTTP_200_OK)
async def get_cv_intelligence_telemetry(
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CvIntelligenceGovernanceRepository.get_telemetry_summary(db)


@router.get("/analyses", status_code=status.HTTP_200_OK)
async def list_cv_analyses(
    is_readable: bool | None = Query(default=None, description="Filter scanned/unreadable PDFs (false)"),
    max_quality: float | None = Query(default=None, ge=0, le=10),
    max_match: int | None = Query(default=None, ge=0, le=100),
    q: str | None = Query(default=None, description="Search by candidate name, email, filename, or SHA-256"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    rows, total = await CvIntelligenceGovernanceRepository.list_analyses(
        db=db,
        is_readable=is_readable,
        max_quality=max_quality,
        max_match=max_match,
        search=q,
        limit=limit,
        offset=offset,
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            AdminCvAnalysisListItem(
                analysis_id=analysis.id,
                profile_id=profile.id,
                user_id=user.id,
                full_name=profile.full_name,
                email=user.email,
                experience_mode=profile.experience_mode,
                cv_filename=profile.cv_filename,
                file_ext=analysis.file_ext,
                cv_sha256=analysis.cv_sha256,
                is_readable=analysis.is_readable,
                quality_score=float(analysis.quality_score) if analysis.quality_score is not None else None,
                match_percentage=profile.cv_match_score,
                header_badge=(analysis.sync_report_json or {}).get("header_badge"),
                analyzed_at=analysis.analyzed_at,
            )
            for analysis, profile, user in rows
        ],
    }


@router.get("/profiles/{profile_id}", response_model=AdminCvAnalysisDetailResponse, status_code=status.HTTP_200_OK)
async def get_candidate_cv_analysis_detail(
    profile_id: UUID,
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CvIntelligenceGovernanceService.get_detail(db=db, profile_id=profile_id)


@router.post("/profiles/{profile_id}/reanalyze", response_model=AdminCvAnalysisDetailResponse, status_code=status.HTTP_200_OK)
async def force_reanalyze_candidate_cv(
    profile_id: UUID,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CvIntelligenceGovernanceService.force_reanalyze_candidate_cv(
        db=db, profile_id=profile_id, admin_user=admin_user
    )