from uuid import UUID
from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.cv_intelligence_governance.repository import CvIntelligenceGovernanceRepository
from app.admin.modules.cv_intelligence_governance.schemas import (
    AdminBulkReanalyzeRequest,
    AdminCvAnalysisDetailResponse,
    AdminCvAnalysisListItem,
    AdminCvFlagRequest,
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
    items = []
    for analysis, profile, user in rows:
        q_report = analysis.quality_report_json or {}
        q_score = float(analysis.quality_score) if analysis.quality_score is not None else None
        score_100 = q_report.get("overall_score_100")
        if score_100 is None and q_score is not None:
            score_100 = int(round(q_score * 10))

        items.append(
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
                quality_score=q_score,
                overall_score_100=score_100,
                ats_parse_rate=q_report.get("ats_parse_rate"),
                detected_persona=q_report.get("detected_persona"),
                match_percentage=profile.cv_match_score,
                header_badge=(analysis.sync_report_json or {}).get("header_badge"),
                analyzed_at=analysis.analyzed_at,
            )
        )

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": items,
    }


@router.get("/profiles/{profile_id}", response_model=AdminCvAnalysisDetailResponse, status_code=status.HTTP_200_OK)
async def get_candidate_cv_analysis_detail(
    profile_id: UUID,
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CvIntelligenceGovernanceService.get_detail(db=db, profile_id=profile_id)


@router.get("/profiles/{profile_id}/report/download", status_code=status.HTTP_200_OK)
async def download_candidate_pulse_report_pdf(
    profile_id: UUID,
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    pdf_bytes, filename = await CvIntelligenceGovernanceService.download_admin_pulse_pdf(
        db=db, profile_id=profile_id
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/profiles/{profile_id}/reanalyze", response_model=AdminCvAnalysisDetailResponse, status_code=status.HTTP_200_OK)
async def force_reanalyze_candidate_cv(
    profile_id: UUID,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CvIntelligenceGovernanceService.force_reanalyze_candidate_cv(
        db=db, profile_id=profile_id, admin_user=admin_user
    )


@router.post("/bulk-reanalyze", status_code=status.HTTP_200_OK)
async def bulk_reanalyze_candidate_cvs(
    payload: AdminBulkReanalyzeRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CvIntelligenceGovernanceService.bulk_reanalyze_cvs(
        db=db, profile_ids=payload.profile_ids, admin_user=admin_user
    )


@router.patch(
    "/profiles/{profile_id}/readability",
    response_model=AdminCvAnalysisDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def override_candidate_cv_readability(
    profile_id: UUID,
    payload: AdminCvFlagRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CvIntelligenceGovernanceService.override_readability_status(
        db=db,
        profile_id=profile_id,
        is_readable=payload.is_readable,
        admin_note=payload.admin_note,
        admin_user=admin_user,
    )