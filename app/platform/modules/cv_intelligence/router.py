from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.cv_intelligence.schemas import CvQualityScoreResponse, CvSyncApplyRequest
from app.platform.modules.cv_intelligence.service import CvQualityService, CvSyncService
from app.shared.guards.platform_guard import require_candidate_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/cv-tools", tags=["Works24 Pulse — CV Intelligence"])


@router.get("/quality", response_model=CvQualityScoreResponse, status_code=status.HTTP_200_OK)
async def get_cv_quality_score(
    force_reparse: bool = Query(default=False, description="Force re-download and deep re-parse of CV"),
    job_id: UUID | None = Query(default=None, description="Optional target job ID to tailor Pulse scoring"),
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CvQualityService.evaluate_cv_quality(
        db=db,
        user=current_user,
        force_reparse=force_reparse,
        job_id=job_id,
    )


@router.get("/report/download", status_code=status.HTTP_200_OK)
async def download_pulse_audit_report(
    format: Literal["pdf", "json"] = Query(default="pdf", description="Downloadable report format (pdf or json)"),
    job_id: UUID | None = Query(default=None, description="Optional target job ID for tailored audit export"),
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    pdf_bytes, filename, json_bundle = await CvQualityService.generate_downloadable_report(
        db=db,
        user=current_user,
        job_id=job_id,
    )
    if format == "json":
        return json_bundle

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/sync", status_code=status.HTTP_200_OK)
async def get_cv_profile_sync_diff(
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CvSyncService.get_sync_comparison(db=db, user=current_user)


@router.post("/sync/apply", status_code=status.HTTP_200_OK)
async def apply_cv_profile_sync_updates(
    payload: CvSyncApplyRequest,
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await CvSyncService.apply_sync_changes(db=db, user=current_user, payload=payload)